"""Moteur de calcul de paie (droit malgache).

Tous les taux, plafonds et barèmes proviennent de `core.Parametre` et `core.TrancheIRSA`
(datés) : une évolution légale se paramètre sans changer ce code.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import College, Parametre, SecteurActivite, TrancheIRSA
from personnel.models import Contrat

from .models import (
    Absence, Acompte, Bulletin, ElementPaie, LigneBulletin, PeriodePaie, Rubrique, TypeAbsence,
    dernier_jour, premier_jour,
)

D0 = Decimal("0")
CENT = Decimal("100")


def ar(x):
    """Arrondi à l'ariary."""
    return Decimal(x).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def arrondi_conges(valeur, regime, acquis_mensuel):
    """Tables d'arrondi du prorata de congés acquis (cahier des charges, § Calcul du solde)."""
    v = Decimal(valeur)
    if regime == Contrat.Decompte.JOUR:
        for borne, res in ((Decimal("0.47"), "0"), (Decimal("0.93"), "0.5"), (Decimal("1.4"), "1"),
                           (Decimal("1.87"), "1.5")):
            if v < borne:
                return Decimal(res)
        return min(Decimal("2"), acquis_mensuel) if v < acquis_mensuel else acquis_mensuel
    # QUART : arrondi à la demi-journée inférieure, plafonné à l'acquis mensuel
    return min((v * 2).to_integral_value(rounding=ROUND_DOWN) / 2, acquis_mensuel)


def calcul_irsa(base_imposable, enfants, jour):
    """IRSA mensuel par tranches, minimum de perception et réduction pour charge de famille."""
    debut = TrancheIRSA.objects.filter(date_effet__lte=jour).order_by("-date_effet").values_list("date_effet", flat=True).first()
    if debut is None:
        raise ValidationError(f"Aucun barème IRSA en vigueur au {jour:%d/%m/%Y}.")
    tranches = TrancheIRSA.objects.filter(date_effet=debut).order_by("borne_inferieure")
    impot = D0
    for t in tranches:
        haut = t.borne_superieure if t.borne_superieure is not None else base_imposable
        if base_imposable > t.borne_inferieure:
            impot += (min(base_imposable, haut) - t.borne_inferieure) * t.taux / CENT
    seuil = tranches.first().borne_superieure if tranches and tranches.first().taux == 0 else D0
    if base_imposable <= (seuil or D0):
        return D0
    minimum = Parametre.valeur_au("IRSA_MINIMUM", jour)
    reduction = Parametre.valeur_au("IRSA_REDUCTION_ENFANT", jour) * enfants
    return ar(max(minimum, impot - reduction))


@dataclass
class Calcul:
    contrat: Contrat
    mois: date
    lignes: list = field(default_factory=list)
    ordre: int = 0

    def ajouter(self, code, libelle, domaine, montant_sal=D0, montant_pat=D0, nombre=None, base=None,
                taux_sal=None, taux_pat=None, categorie=""):
        self.ordre += 10
        self.lignes.append(dict(code=code, libelle=libelle, domaine=domaine, nombre=nombre, base=base,
                                taux_salarial=taux_sal, montant_salarial=ar(montant_sal),
                                taux_patronal=taux_pat, montant_patronal=ar(montant_pat),
                                categorie=categorie, ordre=self.ordre))

    def total(self, domaine, cle="montant_salarial"):
        return sum((l[cle] for l in self.lignes if l["domaine"] == domaine), D0)


def jours_presence(contrat, mois):
    """Nombre de jours payables dans le mois (base 30), selon les dates du contrat."""
    d0, d1 = premier_jour(mois), dernier_jour(mois)
    debut = max(contrat.date_debut, d0)
    fin = min(contrat.date_fin or d1, d1)
    if fin < debut:
        return D0
    if debut == d0 and fin == d1:
        return Decimal("30")
    return Decimal(min((fin - debut).days + 1, 30))


def moyenne_brut_12_mois(contrat, mois):
    qs = Bulletin.objects.filter(contrat__collaborateur=contrat.collaborateur, periode__mois__lt=mois,
                                 periode__mois__gte=date(mois.year - 1, mois.month, 1))
    vals = list(qs.values_list("brut", flat=True))
    return sum(vals, D0) / len(vals) if vals else None


def calculer_bulletin(contrat, periode):
    mois = periode.mois
    c = Calcul(contrat, mois)
    stagiaire = contrat.college == College.STAGIAIRE
    agricole = contrat.secteur == SecteurActivite.AGRICOLE
    duree_legale = contrat.duree_legale_mensuelle
    base_mensuelle = contrat.salaire_base_recalcule
    jours = jours_presence(contrat, mois)
    taux_jour = base_mensuelle / 30
    taux_horaire = base_mensuelle / duree_legale
    prorata = jours / 30

    # 1. Salaire de base au prorata
    c.ajouter("1000", "Salaire de base", Rubrique.Domaine.BRUT, base_mensuelle * prorata,
              nombre=jours, base=base_mensuelle, categorie="1000")

    # 2. Composants contractuels et variables
    heures_sup = D0
    elements = ElementPaie.objects.filter(contrat=contrat).select_related("rubrique").filter(
        Q(periode=premier_jour(mois)) | Q(date_debut__lte=dernier_jour(mois))
    )
    non_soumises = []
    for e in elements:
        r = e.rubrique
        if not r.actif or r.date_effet > dernier_jour(mois) or not e.actif_pour(mois):
            continue
        if r.usage == Rubrique.Usage.OPERATION:
            non_soumises.append((r, e.montant, None))
            continue
        nb = e.nombre or D0
        if r.mode_calcul == Rubrique.Mode.MONTANT:
            montant = e.montant
        elif r.mode_calcul == Rubrique.Mode.NOMBRE_X_TAUX_HORAIRE:
            montant = nb * taux_horaire * (1 + r.majoration / CENT)
        elif r.mode_calcul == Rubrique.Mode.NOMBRE_X_TAUX_JOURNALIER:
            montant = nb * taux_jour
        elif r.mode_calcul == Rubrique.Mode.POURCENTAGE_BASE:
            montant = base_mensuelle * (e.montant or nb) / CENT
        else:
            montant = nb * (e.montant or D0)
        if r.est_fixe:
            montant = montant * prorata
        if r.plafond is not None:
            montant = min(montant, r.plafond)
        if r.sens == Rubrique.Sens.RETENUE:
            montant = -abs(montant)
        if r.est_heures_sup:
            heures_sup += nb
        if r.domaine == Rubrique.Domaine.NON_SOUMISE:
            non_soumises.append((r, montant, nb or None))
        else:
            c.ajouter(r.code, r.libelle, r.domaine, montant, nombre=e.nombre,
                      base=taux_horaire if r.mode_calcul == Rubrique.Mode.NOMBRE_X_TAUX_HORAIRE else None,
                      categorie=r.categorie)

    # 3. Absences : retenue proportionnelle puis allocation / indemnité
    d0, d1 = premier_jour(mois), dernier_jour(mois)
    absences = Absence.objects.filter(contrat=contrat, date_debut__lte=d1, date_fin__gte=d0).select_related("type_absence")
    jours_abs_retenue = D0
    conges_pris = D0
    moyenne = None
    for a in absences:
        t = a.type_absence
        nb = a.jours_decomptes(d0, d1)
        if nb == 0:
            continue
        if t.deduit_conges:
            conges_pris += nb
        if not t.retenue:
            continue
        jours_abs_retenue += nb
        retenue = taux_jour * nb
        c.ajouter(f"A{t.code[:9]}", f"Retenue absence {t.libelle}", Rubrique.Domaine.BRUT, -retenue,
                  nombre=nb, base=taux_jour, categorie="1500")
        if t.indemnisation == TypeAbsence.Indemnisation.INDEMNITE:
            c.ajouter(f"I{t.code[:9]}", f"Indemnité {t.libelle}", Rubrique.Domaine.BRUT, retenue,
                      nombre=nb, base=taux_jour, categorie="1600")
        elif t.indemnisation == TypeAbsence.Indemnisation.ALLOCATION:
            if moyenne is None:
                moyenne = moyenne_brut_12_mois(contrat, mois) or base_mensuelle
            allocation = max(moyenne / 30 * nb, retenue)  # jamais inférieure à la retenue
            c.ajouter("1610", f"Allocation {t.libelle}", Rubrique.Domaine.BRUT, allocation,
                      nombre=nb, base=moyenne / 30, categorie="1600")

    brut = c.total(Rubrique.Domaine.BRUT)
    exoneres = set(Rubrique.objects.filter(exonere_irsa=True).values_list("code", flat=True))
    brut_exonere = sum((l["montant_salarial"] for l in c.lignes
                        if l["domaine"] == Rubrique.Domaine.BRUT and l["code"] in exoneres), D0)

    # 4. Cotisations sociales (plafond = 8 × SME)
    cot_sal = cot_pat = D0
    if not stagiaire:
        sme = Parametre.valeur_au("SME_AGRICOLE" if agricole else "SME_NON_AGRICOLE", mois)
        plafond = sme * Parametre.valeur_au("PLAFOND_COTISATION_MULTIPLE_SME", mois)
        assiette = min(brut, plafond)
        t_cnaps_sal = Parametre.valeur_au("CNAPS_SALARIAL", mois)
        t_cnaps_pat = Parametre.valeur_au("CNAPS_PATRONAL_AGRICOLE" if agricole else "CNAPS_PATRONAL", mois)
        osie = contrat.osie
        for code, lib, ts, tp in (
            ("5000", "CNaPS", t_cnaps_sal, t_cnaps_pat),
            ("5100", f"OSIE {osie.code}", osie.taux_salarial, osie.taux_patronal),
        ):
            c.ajouter(code, lib, Rubrique.Domaine.COTISATION, assiette * ts / CENT, assiette * tp / CENT,
                      base=assiette, taux_sal=ts, taux_pat=tp, categorie="5000")
        cot_sal = c.total(Rubrique.Domaine.COTISATION)
        cot_pat = c.total(Rubrique.Domaine.COTISATION, "montant_patronal")

    # 5. IRSA (non applicable aux stagiaires : ISI déclaré à part)
    base_imposable = max(brut - brut_exonere - cot_sal, D0)
    base_imposable = (base_imposable / CENT).to_integral_value(rounding=ROUND_DOWN) * CENT
    irsa = D0
    if not stagiaire:
        irsa = calcul_irsa(base_imposable, contrat.collaborateur.nb_enfants_a_charge, mois)
        c.ajouter("6000", "IRSA", Rubrique.Domaine.COTISATION, irsa, base=base_imposable, categorie="6000")

    # 6. Non soumises : opérations, acomptes
    for r, montant, nb in non_soumises:
        m = -abs(montant) if r.sens == Rubrique.Sens.RETENUE or r.usage == Rubrique.Usage.OPERATION else montant
        c.ajouter(r.code, r.libelle if r.usage != Rubrique.Usage.OPERATION else f"Remboursement {r.libelle}",
                  Rubrique.Domaine.NON_SOUMISE, m, nombre=nb, categorie=r.categorie)
    libelles = dict(Acompte.Type.choices)
    for a in Acompte.objects.filter(contrat=contrat, periode=premier_jour(mois)):
        c.ajouter(f"8{a.type_acompte[:3]}", f"Retenue {libelles[a.type_acompte].lower()}",
                  Rubrique.Domaine.NON_SOUMISE, -a.montant, categorie="8000")

    total_ns = c.total(Rubrique.Domaine.NON_SOUMISE)
    net = brut - cot_sal - irsa + total_ns

    # 7. Congés
    if jours == 30:
        acquis = contrat.jours_acquis_mois
    else:
        acquis = arrondi_conges(contrat.jours_acquis_mois * jours / 30, contrat.type_decompte, contrat.jours_acquis_mois)
    prec = (Bulletin.objects.filter(contrat=contrat, periode__mois__lt=mois).order_by("-periode__mois").first())
    solde_prec = prec.solde_conges if prec else contrat.solde_initial_conges
    solde = solde_prec + acquis - conges_pris

    heures_normales = duree_legale * max(jours - jours_abs_retenue, D0) / 30
    etp = ((heures_normales + heures_sup) / duree_legale).quantize(Decimal("0.001"))

    return c, dict(
        jours_travailles=jours, heures_travaillees=heures_normales.quantize(Decimal("0.01")), heures_sup=heures_sup,
        salaire_base=base_mensuelle, brut=ar(brut), cotisations_salariales=ar(cot_sal),
        cotisations_patronales=ar(cot_pat), base_imposable=base_imposable, irsa=irsa, non_soumises=ar(total_ns),
        net_a_payer=ar(net), cout_total=ar(brut + cot_pat), etp=etp, conges_acquis=acquis, conges_pris=conges_pris,
        solde_conges=solde, jours_absence=jours_abs_retenue,
    )


def contrats_de_la_periode(periode):
    d0, d1 = premier_jour(periode.mois), dernier_jour(periode.mois)
    return (Contrat.objects.filter(societe=periode.societe, statut=Contrat.Statut.VALIDE, date_debut__lte=d1)
            .filter(Q(date_fin__isnull=True) | Q(date_fin__gte=d0))
            .select_related("collaborateur", "osie", "societe", "categorie"))


@transaction.atomic
def calculer_periode(periode, user, contrats=None, colleges=None):
    """Lance (ou relance, « annule et remplace ») le traitement de paie d'une période."""
    periode = PeriodePaie.objects.select_for_update().get(pk=periode.pk)
    if not periode.modifiable:
        raise ValidationError("Période validée ou clôturée : aucun traitement possible.")
    qs = contrats if contrats is not None else contrats_de_la_periode(periode)
    if colleges:
        qs = [c for c in qs if c.college in colleges]
    n = 0
    for contrat in qs:
        calc, totaux = calculer_bulletin(contrat, periode)
        Bulletin.objects.filter(periode=periode, contrat=contrat).delete()
        b = Bulletin.objects.create(periode=periode, contrat=contrat, **totaux)
        LigneBulletin.objects.bulk_create([LigneBulletin(bulletin=b, **l) for l in calc.lignes])
        n += 1
    periode.statut = PeriodePaie.Statut.CALCULEE
    periode.calculee_par = user
    periode.calculee_le = timezone.now()
    periode.save()
    return n


@transaction.atomic
def valider_periode(periode, user):
    periode = PeriodePaie.objects.select_for_update().get(pk=periode.pk)
    if periode.statut != PeriodePaie.Statut.CALCULEE:
        raise ValidationError("Seule une période calculée peut être validée.")
    if periode.calculee_par_id == user.pk:
        raise ValidationError("Principe des quatre yeux : la validation doit être faite par une autre personne "
                              "que celle qui a lancé le traitement.")
    periode.statut = PeriodePaie.Statut.VALIDEE
    periode.validee_par = user
    periode.validee_le = timezone.now()
    periode.save()


@transaction.atomic
def devalider_periode(periode, user):
    periode = PeriodePaie.objects.select_for_update().get(pk=periode.pk)
    if periode.statut != PeriodePaie.Statut.VALIDEE:
        raise ValidationError("Seule une période validée (non clôturée) peut être dévalidée.")
    periode.statut = PeriodePaie.Statut.CALCULEE
    periode.validee_par = None
    periode.validee_le = None
    periode.save()


@transaction.atomic
def cloturer_periode(periode, user):
    periode = PeriodePaie.objects.select_for_update().get(pk=periode.pk)
    if periode.statut != PeriodePaie.Statut.VALIDEE:
        raise ValidationError("La clôture n'est possible qu'après validation.")
    d0, d1 = premier_jour(periode.mois), dernier_jour(periode.mois)
    contrats = periode.bulletins.values_list("contrat", flat=True)
    Absence.objects.filter(contrat__in=contrats, date_debut__lte=d1, date_fin__gte=d0).update(verrouillee=True)
    Acompte.objects.filter(contrat__in=contrats, periode=d0).update(paye=True)
    periode.statut = PeriodePaie.Statut.CLOTUREE
    periode.cloturee_par = user
    periode.cloturee_le = timezone.now()
    periode.save()
