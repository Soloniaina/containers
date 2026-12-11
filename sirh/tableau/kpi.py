"""Indicateurs RH et paie, toujours restreints au périmètre d'habilitation."""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from core.models import College, JournalAcces
from paie.models import Absence, Bulletin, dernier_jour
from personnel.models import Contrat, age_au, ajouter_mois


def _actifs(hab, jour, societe=None):
    qs = Contrat.objects.filter(statut=Contrat.Statut.VALIDE, date_debut__lte=jour).exclude(date_fin__lt=jour)
    if societe:
        qs = qs.filter(societe=societe)
    return hab.filtrer_contrats(qs).select_related("collaborateur", "societe")


def calculer(hab, societe=None, jour=None):
    jour = jour or date.today()
    actifs = list(_actifs(hab, jour, societe))
    effectif = len(actifs)
    k = {"effectif": effectif}
    k["par_college"] = Counter(dict(College.choices)[c.college] for c in actifs)
    k["par_genre"] = Counter("Femmes" if c.collaborateur.sexe == "F" else "Hommes" for c in actifs)
    k["par_type"] = Counter(c.get_type_contrat_display() for c in actifs)
    k["par_societe"] = Counter(c.societe.libelle for c in actifs)
    ages = [age_au(c.collaborateur.date_naissance, jour) for c in actifs]
    k["age_moyen"] = round(sum(ages) / effectif, 1) if effectif else 0
    k["anciennete_moyenne"] = round(sum(c.anciennete_mois(jour) for c in actifs) / effectif / 12, 1) if effectif else 0
    tranches = ["< 25", "25-34", "35-44", "45-54", "55 +"]
    pyramide = {t: {"Femmes": 0, "Hommes": 0} for t in tranches}
    for c, a in zip(actifs, ages):
        t = tranches[0 if a < 25 else 1 if a < 35 else 2 if a < 45 else 3 if a < 55 else 4]
        pyramide[t]["Femmes" if c.collaborateur.sexe == "F" else "Hommes"] += 1
    k["pyramide"] = pyramide
    k["taux_feminisation"] = round(100 * k["par_genre"].get("Femmes", 0) / effectif, 1) if effectif else 0

    # Mouvements sur 12 mois glissants
    debut = ajouter_mois(jour.replace(day=1), -11)
    tous = hab.filtrer_contrats(Contrat.objects.all())
    if societe:
        tous = tous.filter(societe=societe)
    mois = [ajouter_mois(debut, i) for i in range(12)]
    k["mois"] = [f"{m:%m/%Y}" for m in mois]
    k["entrees"] = [tous.filter(date_debut__range=(m, dernier_jour(m)), motif_embauche="NOUVELLE").count() for m in mois]
    k["sorties"] = [tous.filter(date_fin__range=(m, dernier_jour(m))).filter(date_fin__lte=jour).count() for m in mois]
    k["turnover"] = round(100 * sum(k["sorties"]) / effectif, 1) if effectif else 0

    # Paie : masse salariale par mois (bulletins calculés)
    bq = hab.filtrer_contrats(Bulletin.objects.all(), "contrat__")
    if societe:
        bq = bq.filter(periode__societe=societe)
    serie = {r["periode__mois"]: r for r in bq.filter(periode__mois__gte=debut).values("periode__mois").annotate(
        brut=Sum("brut"), cout=Sum("cout_total"), net=Sum("net_a_payer"), etp=Sum("etp"), hs=Sum("heures_sup"),
        irsa=Sum("irsa"), heures=Sum("heures_travaillees"))}
    k["masse_brute"] = [float(serie.get(m, {}).get("brut") or 0) for m in mois]
    k["cout_total"] = [float(serie.get(m, {}).get("cout") or 0) for m in mois]
    dernier = next((serie[m] for m in reversed(mois) if m in serie), None)
    k["dernier_mois_paie"] = dernier
    if dernier:
        k["cout_moyen"] = float(dernier["cout"]) / float(dernier["etp"]) if dernier["etp"] else 0
        k["taux_hs"] = round(100 * float(dernier["hs"] or 0) / float(dernier["heures"] or 1), 2)

    # Absentéisme du mois (hors congés payés) en jours ouvrés
    m0 = jour.replace(day=1)
    abs_qs = hab.filtrer_contrats(Absence.objects.filter(date_debut__lte=dernier_jour(m0), date_fin__gte=m0)
                                  .exclude(type_absence__code="CP").select_related("contrat", "type_absence"), "contrat__")
    if societe:
        abs_qs = abs_qs.filter(contrat__societe=societe)
    jours_abs = sum((a.jours_decomptes(m0, dernier_jour(m0)) for a in abs_qs), Decimal(0))
    jours_ouvres = sum(1 for i in range((dernier_jour(m0) - m0).days + 1) if (m0 + timedelta(days=i)).weekday() < 5)
    k["absenteisme"] = round(100 * float(jours_abs) / (effectif * jours_ouvres), 2) if effectif else 0
    k["dossiers_complets"] = round(100 * sum(1 for c in actifs if not c.collaborateur.documents_manquants()) / effectif, 1) if effectif else 0
    k["echecs_connexion_24h"] = JournalAcces.objects.filter(action="ECHEC_CONNEXION", horodatage__gte=jour - timedelta(days=1)).count()
    return k
