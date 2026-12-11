import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.styles import Font

from core.models import Menu
from core.permissions import menu_requis
from core.signals import journaliser
from personnel.models import Collaborateur

from . import moteur
from .forms import AbsenceForm, AcompteForm, ElementForm, ImportVariablesForm, PeriodeForm
from .models import Absence, Acompte, Bulletin, ElementPaie, PeriodePaie, Rubrique, dernier_jour, premier_jour


def _mois(request):
    try:
        y, m = map(int, request.GET.get("mois", "").split("-"))
        return date(y, m, 1)
    except ValueError:
        return date.today().replace(day=1)


def _periode_verrouillee(contrat, jour):
    p = PeriodePaie.objects.filter(societe=contrat.societe, mois=premier_jour(jour)).first()
    return p is not None and not p.modifiable


# --- Consignes ------------------------------------------------------------------
@menu_requis(Menu.CONSIGNES_PAIE)
def consignes(request):
    h, mois = request.hab, _mois(request)
    elements = h.filtrer_contrats(ElementPaie.objects.select_related("contrat__collaborateur", "rubrique"), "contrat__")
    elements = [e for e in elements if e.actif_pour(mois)]
    absences = h.filtrer_contrats(Absence.objects.select_related("contrat__collaborateur", "type_absence"), "contrat__") \
        .filter(date_debut__lte=dernier_jour(mois), date_fin__gte=mois)
    acomptes = h.filtrer_contrats(Acompte.objects.select_related("contrat__collaborateur"), "contrat__").filter(periode=mois)
    recap = {}
    for e in elements:
        r = recap.setdefault(e.rubrique.code, {"libelle": e.rubrique.libelle, "n": 0, "nombre": Decimal(0), "montant": Decimal(0)})
        r["n"] += 1
        r["nombre"] += e.nombre or 0
        r["montant"] += e.montant or 0
    form_kw = {"hab": h}
    return render(request, "paie/consignes.html", {
        "mois": mois, "elements": elements, "absences": absences, "acomptes": acomptes, "recap": sorted(recap.items()),
        "element_form": ElementForm(**form_kw, initial={"periode": mois}), "absence_form": AbsenceForm(**form_kw),
        "acompte_form": AcompteForm(**form_kw, initial={"periode": mois}), "import_form": ImportVariablesForm(),
    })


def _saisie(request, form_cls, libelle):
    form = form_cls(request.POST, request.FILES, hab=request.hab)
    if form.is_valid():
        obj = form.save(commit=False)
        jour = getattr(obj, "periode", None) or getattr(obj, "date_debut", None) or date.today()
        if _periode_verrouillee(obj.contrat, jour):
            messages.error(request, "La paie de ce mois est validée ou clôturée : saisie impossible.")
        else:
            if hasattr(obj, "saisi_par_id"):
                obj.saisi_par = request.user
            obj.save()
            messages.success(request, f"{libelle} enregistré(e) pour {obj.contrat.collaborateur.nom_complet} "
                                      f"(contrat {obj.contrat.numero}).")
    else:
        for champ, errs in form.errors.items():
            messages.error(request, f"{form.fields[champ].label if champ in form.fields else ''} : {' '.join(errs)}")
    return redirect(request.POST.get("retour") or "paie:consignes")


@menu_requis(Menu.CONSIGNES_PAIE, ecriture=True)
@require_POST
def saisir_element(request):
    return _saisie(request, ElementForm, "Élément de paie")


@menu_requis(Menu.CONSIGNES_PAIE, ecriture=True)
@require_POST
def saisir_absence(request):
    return _saisie(request, AbsenceForm, "Absence")


@menu_requis(Menu.CONSIGNES_PAIE, ecriture=True)
@require_POST
def saisir_acompte(request):
    return _saisie(request, AcompteForm, "Acompte")


@menu_requis(Menu.CONSIGNES_PAIE, ecriture=True)
@require_POST
def supprimer_consigne(request, type_, pk):
    model = {"element": ElementPaie, "absence": Absence, "acompte": Acompte}[type_]
    obj = get_object_or_404(request.hab.filtrer_contrats(model.objects.all(), "contrat__"), pk=pk)
    jour = getattr(obj, "periode", None) or getattr(obj, "date_debut", None)
    if _periode_verrouillee(obj.contrat, jour) or getattr(obj, "verrouillee", False) or getattr(obj, "paye", False):
        messages.error(request, "Élément déjà intégré dans une paie validée : suppression impossible.")
    else:
        obj.delete()
        messages.success(request, "Élément supprimé.")
    return redirect(request.POST.get("retour") or "paie:consignes")


@menu_requis(Menu.CONSIGNES_PAIE, ecriture=True)
@require_POST
def importer_variables(request):
    """Import tout-ou-rien : la moindre ligne en erreur annule l'import et la liste des erreurs est affichée."""
    form = ImportVariablesForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Fichier manquant.")
        return redirect("paie:consignes")
    f = form.cleaned_data["fichier"]
    if f.size > 2 * 1024 * 1024:
        messages.error(request, "Fichier trop volumineux (2 Mo max).")
        return redirect("paie:consignes")
    texte = f.read().decode("utf-8-sig", errors="replace")
    erreurs, a_creer = [], []
    rubriques = {r.code: r for r in Rubrique.objects.filter(actif=True, usage=Rubrique.Usage.VARIABLE)}
    for i, row in enumerate(csv.reader(io.StringIO(texte), delimiter=";"), start=1):
        if not row or (i == 1 and row[0].lower().startswith("matricule")):
            continue
        try:
            mat, code, per, nb, mt = (row + [""] * 5)[:5]
            y, m = map(int, per.strip()[:7].split("-"))
            mois = date(y, m, 1)
            r = rubriques.get(code.strip())
            if not r:
                raise ValueError(f"rubrique « {code} » inconnue ou non saisissable en variable")
            col = Collaborateur.objects.filter(matricule=mat.strip()).first()
            c = col.contrat_valide(mois) if col else None
            if not c:
                raise ValueError("pas de contrat valide (clôturé, en proposition ou matricule inconnu)")
            if not request.hab.filtrer_contrats(type(c).objects.filter(pk=c.pk)).exists():
                raise ValueError("contrat hors de votre périmètre")
            if _periode_verrouillee(c, mois):
                raise ValueError("paie du mois validée ou clôturée")
            e = ElementPaie(contrat=c, rubrique=r, periode=mois, saisi_par=request.user,
                            nombre=Decimal(nb.replace(",", ".")) if nb.strip() else None,
                            montant=Decimal(mt.replace(",", ".")) if mt.strip() else None)
            e.full_clean(exclude=["saisi_par"])
            a_creer.append(e)
        except (ValueError, InvalidOperation, ValidationError) as ex:
            msg = " ".join(ex.messages) if isinstance(ex, ValidationError) else str(ex)
            erreurs.append(f"Ligne {i} : {msg}")
    if erreurs:
        for e in erreurs[:30]:
            messages.error(request, e)
        messages.error(request, f"Import annulé : {len(erreurs)} ligne(s) en erreur, aucune donnée importée.")
    else:
        with transaction.atomic():
            ElementPaie.objects.bulk_create(a_creer)
        journaliser(request, "IMPORT_VARIABLES", f"{len(a_creer)} lignes")
        messages.success(request, f"{len(a_creer)} variable(s) importée(s).")
    return redirect("paie:consignes")


# --- Périodes et traitement --------------------------------------------------------
@menu_requis(Menu.TRAITEMENT_PAIE)
def periodes(request):
    h = request.hab
    form = PeriodeForm(request.POST or None, societes=h.societes())
    if request.method == "POST":
        if not h.peut_ecrire(Menu.TRAITEMENT_PAIE):
            messages.error(request, "Droit d'écriture requis.")
        elif form.is_valid():
            p, cree = PeriodePaie.objects.get_or_create(societe=form.cleaned_data["societe"], mois=form.cleaned_data["mois"])
            messages.success(request, "Période ouverte." if cree else "Cette période existe déjà.")
            return redirect("paie:periode", pk=p.pk)
    qs = PeriodePaie.objects.filter(societe__in=h.societes()).select_related("societe").annotate(
        nb=Count("bulletins"), masse=Sum("bulletins__brut"), net=Sum("bulletins__net_a_payer"))
    return render(request, "paie/periodes.html", {"periodes": qs, "form": form})


def _periode(request, pk):
    return get_object_or_404(PeriodePaie.objects.filter(societe__in=request.hab.societes()), pk=pk)


@menu_requis(Menu.TRAITEMENT_PAIE)
def periode(request, pk):
    p = _periode(request, pk)
    bulletins = request.hab.filtrer_contrats(p.bulletins.select_related("contrat__collaborateur", "contrat__categorie"), "contrat__")
    totaux = bulletins.aggregate(brut=Sum("brut"), cot=Sum("cotisations_salariales"), pat=Sum("cotisations_patronales"),
                                 irsa=Sum("irsa"), net=Sum("net_a_payer"), cout=Sum("cout_total"), etp=Sum("etp"))
    a_traiter = moteur.contrats_de_la_periode(p).count()
    return render(request, "paie/periode.html", {"p": p, "bulletins": bulletins, "totaux": totaux, "a_traiter": a_traiter})


def _action(request, pk, fn, ok):
    p = _periode(request, pk)
    try:
        res = fn(p, request.user)
        messages.success(request, ok.format(res=res))
        journaliser(request, f"PAIE_{fn.__name__.upper()}", str(p))
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("paie:periode", pk=pk)


@menu_requis(Menu.TRAITEMENT_PAIE, ecriture=True)
@require_POST
def lancer(request, pk):
    def fn(p, u):
        return moteur.calculer_periode(p, u, colleges=request.hab.colleges())
    fn.__name__ = "calcul"
    return _action(request, pk, fn, "Traitement terminé : {res} bulletin(s) calculé(s).")


@menu_requis(Menu.VALIDATION_PAIE, ecriture=True)
@require_POST
def valider(request, pk):
    return _action(request, pk, moteur.valider_periode, "Paie validée.")


@menu_requis(Menu.VALIDATION_PAIE, ecriture=True)
@require_POST
def devalider(request, pk):
    return _action(request, pk, moteur.devalider_periode, "Paie dévalidée : elle peut de nouveau être traitée.")


@menu_requis(Menu.CLOTURE, ecriture=True)
@require_POST
def cloturer(request, pk):
    return _action(request, pk, moteur.cloturer_periode, "Paie clôturée : plus aucune modification possible sur ce mois.")


@menu_requis(Menu.TRAITEMENT_PAIE)
def bulletin(request, pk):
    b = get_object_or_404(request.hab.filtrer_contrats(Bulletin.objects.select_related(
        "periode__societe", "contrat__collaborateur", "contrat__poste", "contrat__categorie"), "contrat__"), pk=pk)
    if b.periode.societe not in request.hab.societes():
        return redirect("paie:periodes")
    journaliser(request, "CONSULTATION_BULLETIN", b.nom_fichier)
    return render(request, "paie/bulletin.html", {"b": b, "lignes": b.lignes.all()})


@menu_requis(Menu.TRAITEMENT_PAIE)
def export_livre(request, pk):
    """Livre de paie détaillé (une ligne par rubrique et par collaborateur) au format Excel."""
    p = _periode(request, pk)
    bulletins = request.hab.filtrer_contrats(p.bulletins.select_related("contrat__collaborateur", "contrat__affectation"), "contrat__")
    wb = Workbook()
    ws = wb.active
    ws.title = "Livre de paie détaillé"
    entete = ["Matricule", "Contrat", "Période", "Collège", "Nom et prénoms", "Société", "Domaine", "Catégorie",
              "Rubrique", "Libellé", "Nombre", "Base", "Taux salarial", "Montant salarial", "Taux patronal",
              "Montant patronal", "Affectation", "Analytique"]
    ws.append(entete)
    for c in ws[1]:
        c.font = Font(bold=True)
    for b in bulletins:
        k = b.contrat
        for l in b.lignes.all():
            ws.append([k.collaborateur.matricule, k.numero, f"{p.mois:%m/%Y}", k.get_college_display(),
                       k.collaborateur.nom_complet, p.societe.code, l.domaine, l.categorie, l.code, l.libelle,
                       l.nombre, l.base, l.taux_salarial, l.montant_salarial, l.taux_patronal, l.montant_patronal,
                       k.affectation.libelle, k.axe_analytique])
    ws2 = wb.create_sheet("Livre consolidé")
    ws2.append(["Rubrique", "Libellé", "Domaine", "Nombre", "Montant salarial", "Montant patronal"])
    from .models import LigneBulletin
    agg = (LigneBulletin.objects.filter(bulletin__in=bulletins).values("code", "libelle", "domaine")
           .annotate(n=Sum("nombre"), s=Sum("montant_salarial"), pt=Sum("montant_patronal")).order_by("code"))
    for a in agg:
        ws2.append([a["code"], a["libelle"], a["domaine"], a["n"], a["s"], a["pt"]])
    t = bulletins.aggregate(brut=Sum("brut"), cot=Sum("cotisations_salariales"), irsa=Sum("irsa"),
                            ns=Sum("non_soumises"), net=Sum("net_a_payer"), base=Sum("base_imposable"),
                            pat=Sum("cotisations_patronales"), cout=Sum("cout_total"), etp=Sum("etp"),
                            jours=Sum("jours_travailles"), heures=Sum("heures_travaillees"))
    ws2.append([])
    for lib, k in [("Total BRUT", "brut"), ("Total COTISATION salariale", "cot"), ("IRSA", "irsa"),
                   ("Total NON SOUMISE", "ns"), ("Net à payer", "net"), ("Base imposable", "base"),
                   ("Charges patronales", "pat"), ("Coût total", "cout"), ("ETP", "etp"),
                   ("Présence en jours", "jours"), ("Présence en heures", "heures")]:
        ws2.append([lib, "", "", "", t[k]])
    buf = io.BytesIO()
    wb.save(buf)
    journaliser(request, "EXPORT_LIVRE_PAIE", str(p))
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="livre_paie_{p.societe.code}_{p.mois:%Y%m}.xlsx"'
    return resp
