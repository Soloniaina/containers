import mimetypes

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.models import Menu
from core.permissions import Habilitation, menu_requis
from core.signals import journaliser

from .forms import (
    CollaborateurForm, CompteFormSet, ContactFormSet, ContratForm, DemandeMaterielForm, DocumentForm, EnfantFormSet,
    EvaluationForm, RechercheCollaborateurForm, RenouvellementForm, SanctionForm,
)
from .models import Collaborateur, Contrat, DocumentCollaborateur, Sanction


def _collaborateur(request, pk):
    qs = Habilitation(request.user).filtrer_collaborateurs(Collaborateur.objects.all())
    return get_object_or_404(qs, pk=pk)


def _contrat(request, pk):
    qs = Habilitation(request.user).filtrer_contrats(Contrat.objects.select_related("collaborateur", "societe"))
    return get_object_or_404(qs, pk=pk)


@menu_requis(Menu.COLLABORATEURS)
def liste(request):
    h = request.hab
    form = RechercheCollaborateurForm(request.GET or None, societes=h.societes())
    qs = h.filtrer_collaborateurs(Collaborateur.objects.all()).prefetch_related("contrats__societe")
    if form.is_valid():
        d = form.cleaned_data
        if d["matricule"]:
            qs = qs.filter(matricule__startswith=d["matricule"].strip())
        if d["nom"]:
            qs = qs.filter(nom__icontains=d["nom"].strip())
        if d["prenoms"]:
            qs = qs.filter(prenoms__icontains=d["prenoms"].strip())
        if d["societe"]:
            qs = qs.filter(contrats__societe=d["societe"]).distinct()
        if d["numero_contrat"]:
            qs = qs.filter(contrats__numero=d["numero_contrat"].strip())
        if d["actif"] in ("0", "1"):
            qs = qs.filter(actif=d["actif"] == "1")
    page = Paginator(qs.order_by("nom", "prenoms"), 25).get_page(request.GET.get("page"))
    return render(request, "personnel/liste.html", {"form": form, "page": page})


def _formsets(request, instance):
    data = request.POST if request.method == "POST" else None
    files = request.FILES if request.method == "POST" else None
    return (EnfantFormSet(data, instance=instance, prefix="enfants"),
            ContactFormSet(data, instance=instance, prefix="contacts"),
            CompteFormSet(data, instance=instance, prefix="comptes", files=files))


@menu_requis(Menu.COLLABORATEURS, ecriture=True)
def creer(request):
    return _editer(request, Collaborateur())


@menu_requis(Menu.COLLABORATEURS, ecriture=True)
def modifier(request, pk):
    col = _collaborateur(request, pk)
    if not col.actif:
        messages.error(request, "Collaborateur désactivé : lecture seule.")
        return redirect("personnel:detail", pk=pk)
    return _editer(request, col)


def _editer(request, col):
    creation = col.pk is None
    form = CollaborateurForm(request.POST or None, request.FILES or None, instance=col)
    enfants, contacts, comptes = _formsets(request, col)
    if request.method == "POST":
        if form.is_valid() and enfants.is_valid() and contacts.is_valid() and comptes.is_valid():
            changes = form.changed_data
            with transaction.atomic():
                col = form.save()
                for fs in (enfants, contacts, comptes):
                    fs.instance = col
                    fs.save()
            if creation:
                messages.success(request, f"Collaborateur créé. Numéro matricule : {col.matricule}")
                return redirect("personnel:contrat_creer", collaborateur_pk=col.pk)
            messages.success(request, "Modifications enregistrées : " + (", ".join(form[f].label for f in changes) or "détails"))
            return redirect("personnel:detail", pk=col.pk)
        messages.error(request, "Le formulaire contient des erreurs : voir les champs signalés.")
    return render(request, "personnel/form.html", {
        "form": form, "enfants": enfants, "contacts": contacts, "comptes": comptes, "col": col, "creation": creation})


@menu_requis(Menu.COLLABORATEURS)
def detail(request, pk):
    col = _collaborateur(request, pk)
    contrats = request.hab.filtrer_contrats(col.contrats.select_related("societe", "poste", "categorie", "affectation"))
    historique = []
    for h in col.history.select_related("history_user").order_by("-history_date")[:50]:
        prev = h.prev_record
        champs = [Collaborateur._meta.get_field(ch.field).verbose_name for ch in h.diff_against(prev).changes] if prev else []
        historique.append((h.history_date, h.history_user, h.get_history_type_display(), ", ".join(champs)))
    hist_contrats = []
    for c in contrats:
        for h in c.history.select_related("history_user").order_by("-history_date")[:30]:
            prev = h.prev_record
            if prev:
                delta = h.diff_against(prev)
                for ch in delta.changes:
                    hist_contrats.append((h.history_date, h.history_user, c.numero, ch.field, ch.old, ch.new))
    journaliser(request, "CONSULTATION_DOSSIER", col.matricule)
    return render(request, "personnel/detail.html", {
        "col": col, "contrats": contrats, "historique": historique, "hist_contrats": hist_contrats[:80],
        "doc_form": DocumentForm(), "sanction_form": SanctionForm(), "materiel_form": DemandeMaterielForm(),
        "manquants": col.documents_manquants(),
    })


@menu_requis(Menu.COLLABORATEURS, ecriture=True)
@require_POST
def desactiver(request, pk):
    col = _collaborateur(request, pk)
    if col.contrats.exclude(statut=Contrat.Statut.CLOTURE).exists():
        messages.error(request, "Impossible : tous les contrats doivent être clôturés.")
    else:
        col.actif = False
        col.save()
        messages.success(request, "Collaborateur désactivé (lecture seule).")
    return redirect("personnel:detail", pk=pk)


@menu_requis(Menu.DOCUMENTS, ecriture=True)
@require_POST
def ajouter_document(request, pk):
    col = _collaborateur(request, pk)
    form = DocumentForm(request.POST, request.FILES)
    if form.is_valid():
        doc = form.save(commit=False)
        doc.collaborateur, doc.ajoute_par = col, request.user
        doc.save()
        messages.success(request, "Document ajouté.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("personnel:detail", pk=pk)


@menu_requis(Menu.DOCUMENTS)
def telecharger_document(request, doc_pk):
    doc = get_object_or_404(DocumentCollaborateur, pk=doc_pk)
    _collaborateur(request, doc.collaborateur_id)  # contrôle du périmètre
    journaliser(request, "TELECHARGEMENT", f"{doc.collaborateur.matricule} {doc.get_type_document_display()}")
    try:
        f = doc.fichier.open("rb")
    except FileNotFoundError:
        raise Http404
    ctype = mimetypes.guess_type(doc.fichier.name)[0] or "application/octet-stream"
    return FileResponse(f, as_attachment=True, filename=doc.fichier.name.rsplit("/", 1)[-1], content_type=ctype)


@menu_requis(Menu.COLLABORATEURS, ecriture=True)
@require_POST
def ajouter_sanction(request, pk):
    col = _collaborateur(request, pk)
    form = SanctionForm(request.POST, request.FILES, instance=Sanction(collaborateur=col))
    if form.is_valid():
        s = form.save()
        if s.sanction == Sanction.Type.MISE_A_PIED:
            _absence_mise_a_pied(col, s)
        messages.success(request, "Sanction enregistrée.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("personnel:detail", pk=pk)


def _absence_mise_a_pied(col, sanction):
    """Une mise à pied saisie en sanction génère automatiquement l'absence ABS_MAP."""
    from paie.models import Absence, TypeAbsence

    contrat = col.contrat_valide(sanction.mise_a_pied_debut)
    t = TypeAbsence.objects.filter(code="ABS_MAP").first()
    if contrat and t:
        Absence.objects.create(contrat=contrat, type_absence=t, date_debut=sanction.mise_a_pied_debut,
                               date_fin=sanction.mise_a_pied_fin, motif=f"Sanction du {sanction.date_sanction:%d/%m/%Y}")


@menu_requis(Menu.AUTRES_DISPOSITIONS, ecriture=True)
@require_POST
def demande_materiel(request, pk):
    col = _collaborateur(request, pk)
    form = DemandeMaterielForm(request.POST)
    form.instance.collaborateur = col
    if form.is_valid():
        form.save()
        messages.success(request, "Demande de matériel transmise à la DSI.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("personnel:detail", pk=pk)


# --- Contrats -------------------------------------------------------------------
@menu_requis(Menu.CONTRATS, ecriture=True)
def contrat_creer(request, collaborateur_pk):
    col = _collaborateur(request, collaborateur_pk)
    initial = {"essai_debut": None, "statut": Contrat.Statut.VALIDE}
    form = ContratForm(request.POST or None, request.FILES or None, societes=request.hab.societes(),
                       collaborateur=col, initial=initial)
    if request.method == "POST" and form.is_valid():
        c = form.save()
        for autre in c.contrats_chevauchants():
            messages.warning(request, f"Attention : contrat {autre.numero} encore valide sur la période "
                                      f"({autre.societe.libelle}, {autre.poste.libelle}, "
                                      f"{autre.date_debut:%d/%m/%Y} → {autre.date_fin or '…'}).")
        messages.success(request, f"Contrat créé. Numéro de contrat : {c.numero}")
        return redirect("personnel:contrat_detail", pk=c.pk)
    return render(request, "personnel/contrat_form.html", {"form": form, "col": col, "creation": True})


@menu_requis(Menu.CONTRATS, ecriture=True)
def contrat_modifier(request, pk):
    c = _contrat(request, pk)
    if c.bulletins.exists() and request.method == "POST" and "date_debut" in request.POST:
        ancien = c.date_debut.isoformat()
        if request.POST["date_debut"] != ancien:
            messages.error(request, "La date de début ne peut plus changer : une paie a déjà été générée.")
            return redirect("personnel:contrat_modifier", pk=pk)
    form = ContratForm(request.POST or None, request.FILES or None, instance=c, societes=request.hab.societes())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Contrat modifié : " + ", ".join(form[f].label for f in form.changed_data))
        return redirect("personnel:contrat_detail", pk=pk)
    return render(request, "personnel/contrat_form.html", {"form": form, "col": c.collaborateur, "contrat": c})


@menu_requis(Menu.CONTRATS)
def contrat_detail(request, pk):
    c = _contrat(request, pk)
    return render(request, "personnel/contrat_detail.html", {
        "c": c, "renouv_form": RenouvellementForm(), "eval_form": EvaluationForm(),
        "bulletins": c.bulletins.select_related("periode").order_by("-periode__mois"),
        "elements": c.elements_paie.select_related("rubrique").order_by("-id")[:30],
        "chevauchements": c.contrats_chevauchants(),
    })


@menu_requis(Menu.CONTRATS, ecriture=True)
@require_POST
def contrat_renouveler(request, pk):
    c = _contrat(request, pk)
    form = RenouvellementForm(request.POST)
    if form.is_valid():
        try:
            c.renouveler(form.cleaned_data["date_debut"], form.cleaned_data["date_fin"])
            messages.success(request, f"Contrat renouvelé jusqu'au {c.date_fin:%d/%m/%Y}.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    return redirect("personnel:contrat_detail", pk=pk)


@menu_requis(Menu.CONTRATS, ecriture=True)
@require_POST
def contrat_evaluation(request, pk):
    c = _contrat(request, pk)
    form = EvaluationForm(request.POST)
    form.instance.contrat = c
    if form.is_valid():
        form.save()
        messages.success(request, "Évaluation enregistrée.")
    else:
        messages.error(request, "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("personnel:contrat_detail", pk=pk)


def interdit(request):
    raise PermissionDenied
