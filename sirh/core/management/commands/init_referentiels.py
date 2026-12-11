"""Initialise les référentiels réglementaires et le paramétrage de base (idempotent).

Les valeurs légales sont datées et doivent être vérifiées par le service Payroll
avant la mise en production (colonne « source »)."""
from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import CategorieProfessionnelle, JourFerie, Parametre, TrancheIRSA
from paie.models import Rubrique, TypeAbsence

CATEGORIES = (
    [(c, "I") for c in ["M1", "M2", "1A", "1B"]]
    + [(c, "II") for c in ["OS1", "OS2", "OS3", "OP1", "2A", "2B", "3A", "3B", "A1", "A2", "A3", "B1", "B2", "B3", "B4",
                           "C1", "C2", "C3", "D1", "D2", "D3"]]
    + [(c, "III") for c in ["OP2", "OP3", "4A", "4B", "5A", "5B", "A4", "B5", "C4", "D4"]]
    + [("HC", "IV"), ("HC-SUP", "V")]
)
GROUPE = {"I": ("NON_CADRE", 3), "II": ("NON_CADRE", 3), "III": ("NON_CADRE", 3), "IV": ("CADRE", 4), "V": ("CADRE_SUP", 6)}

PARAMETRES = [
    ("SME_NON_AGRICOLE", "SME secteur non agricole (Ar/mois)", "262680", date(2024, 1, 1), "Barème antérieur — à vérifier"),
    ("SME_NON_AGRICOLE", "SME secteur non agricole (Ar/mois)", "300000", date(2026, 3, 1), "Décret 2026-1352"),
    ("SME_AGRICOLE", "SME secteur agricole (Ar/mois)", "262680", date(2024, 1, 1), "Barème antérieur — à vérifier"),
    ("SME_AGRICOLE", "SME secteur agricole (Ar/mois)", "304300", date(2026, 3, 1), "Décret 2026-1352"),
    ("PLAFOND_COTISATION_MULTIPLE_SME", "Plafond des cotisations = n × SME", "8", date(2024, 1, 1), "Cahier des charges § DNS"),
    ("CNAPS_SALARIAL", "Taux CNaPS part salariale (%)", "1", date(2024, 1, 1), "Code de prévoyance sociale"),
    ("CNAPS_PATRONAL", "Taux CNaPS part patronale, non agricole (%) — FMFP inclus", "13", date(2024, 1, 1), "Code de prévoyance sociale"),
    ("CNAPS_PATRONAL_AGRICOLE", "Taux CNaPS part patronale, agricole (%)", "8", date(2024, 1, 1), "Code de prévoyance sociale"),
    ("IRSA_MINIMUM", "Minimum de perception IRSA (Ar)", "3000", date(2024, 1, 1), "CGI art. 01.03"),
    ("IRSA_REDUCTION_ENFANT", "Réduction IRSA par personne à charge (Ar)", "2000", date(2024, 1, 1), "CGI art. 01.03"),
    ("AGE_RETRAITE", "Âge légal de départ à la retraite", "60", date(2024, 1, 1), "À confirmer par la DRH"),
]

IRSA = {
    date(2024, 1, 1): [(0, 350000, 0), (350000, 400000, 5), (400000, 500000, 10), (500000, 600000, 15), (600000, None, 20)],
    date(2026, 1, 1): [(0, 350000, 0), (350000, 400000, 5), (400000, 500000, 10), (500000, 600000, 15),
                       (600000, 4000000, 20), (4000000, None, 25)],
}

FERIES_2026 = [
    ("2026-01-01", "Jour de l'an"), ("2026-03-08", "Journée de la femme"), ("2026-03-29", "Commémoration 1947"),
    ("2026-04-06", "Lundi de Pâques"), ("2026-05-01", "Fête du travail"), ("2026-05-14", "Ascension"),
    ("2026-05-25", "Lundi de Pentecôte"), ("2026-06-26", "Fête de l'indépendance"), ("2026-08-15", "Assomption"),
    ("2026-11-01", "Toussaint"), ("2026-12-25", "Noël"),
]

TYPES_ABSENCE = [
    ("PER", "Permission exceptionnelle (EVF)", True, "INDEMNITE", False, None),
    ("ABS_SSOL_REG", "Absence sans solde régulière", True, "AUCUNE", False, None),
    ("ABS_SSOL_IRR", "Absence sans solde irrégulière", True, "AUCUNE", False, None),
    ("CP", "Congé payé", True, "ALLOCATION", True, None),
    ("ABS_MAL", "Repos maladie", True, "INDEMNITE", False, None),
    ("MERE", "Congé de maternité", True, "INDEMNITE", False, None),
    ("SUS_CT_DEP", "Suspension : départ de l'employeur", True, "INDEMNITE", False, None),
    ("SUS_CT_MIL", "Suspension : service militaire", True, "INDEMNITE", False, None),
    ("SUS_CT_MAL", "Suspension : maladie dûment constatée", True, "INDEMNITE", False, None),
    ("SUS_CT_ENF", "Suspension : hospitalisation enfant", True, "INDEMNITE", False, None),
    ("SUS_CT_SPORT", "Suspension : compétition sportive", True, "INDEMNITE", False, None),
    ("SUS_CT_GRV", "Suspension : fonctions électives", True, "AUCUNE", False, None),
    ("SUS_CT_CTE", "Suspension : chômage technique", True, "AUCUNE", False, None),
    ("SUS_CT_ACT", "Suspension : accident de travail", True, "INDEMNITE", False, None),
    ("SUS_CT_MPR", "Suspension : maladie professionnelle", True, "INDEMNITE", False, None),
    ("SUS_CT_GREL", "Suspension : grève licite", True, "AUCUNE", False, None),
    ("SUS_CT_REQ", "Suspension : réquisition d'emploi", True, "AUCUNE", False, None),
    ("SUS_CT_DPT", "Suspension : détention préventive", True, "AUCUNE", False, None),
    ("ABS_MAP", "Absence mise à pied", True, "AUCUNE", False, 8),
]

# code, libellé, catégorie, domaine, sens, mode, majoration, usage, exonéré, fixe, HS, compte
RUBRIQUES = [
    ("1000", "Salaire de base", "1000", "BRUT", "GAIN", "MONTANT", 0, "SYSTEME", False, True, False, "6611100"),
    ("2010", "Heures supplémentaires 130 %", "2000", "BRUT", "GAIN", "NB_X_TH", 30, "VARIABLE", False, False, True, "6611200"),
    ("2020", "Heures supplémentaires 150 %", "2000", "BRUT", "GAIN", "NB_X_TH", 50, "VARIABLE", False, False, True, "6611200"),
    ("2030", "Heures de nuit / dimanche 200 %", "2000", "BRUT", "GAIN", "NB_X_TH", 100, "VARIABLE", False, False, True, "6611200"),
    ("2100", "HS forfaitaires", "2000", "BRUT", "GAIN", "MONTANT", 0, "COMPOSANT", False, True, False, "6611200"),
    ("3010", "Prime de responsabilité", "3000", "BRUT", "GAIN", "MONTANT", 0, "COMPOSANT", False, True, False, "6611300"),
    ("3020", "Indemnité de transport", "3000", "BRUT", "GAIN", "MONTANT", 0, "COMPOSANT", True, True, False, "6611300"),
    ("3030", "Indemnité de logement", "3000", "BRUT", "GAIN", "MONTANT", 0, "COMPOSANT", False, True, False, "6611300"),
    ("3100", "Prime exceptionnelle", "3000", "BRUT", "GAIN", "MONTANT", 0, "VARIABLE", False, False, False, "6611400"),
    ("3110", "Prime de performance individuelle (PPI)", "3000", "BRUT", "GAIN", "PCT_BASE", 0, "VARIABLE", False, False, False, "6611400"),
    ("3200", "Rappel sur salaire", "3000", "BRUT", "GAIN", "MONTANT", 0, "VARIABLE", False, False, False, "6611100"),
    ("8010", "Indemnité de panier", "8000", "NON_SOUMISE", "GAIN", "NB_X_MT", 0, "VARIABLE", True, False, False, "6611500"),
    ("8100", "Pension alimentaire", "8000", "NON_SOUMISE", "RETENUE", "MONTANT", 0, "COMPOSANT", True, False, False, "4210000"),
    ("8200", "Avance riz", "8000", "NON_SOUMISE", "RETENUE", "MONTANT", 0, "OPERATION", True, False, False, "4250000"),
    ("8210", "Avance chaussures", "8000", "NON_SOUMISE", "RETENUE", "MONTANT", 0, "OPERATION", True, False, False, "4250000"),
    ("8300", "Avance spéciale", "8000", "NON_SOUMISE", "RETENUE", "MONTANT", 0, "OPERATION", True, False, False, "4250000"),
]


class Command(BaseCommand):
    help = "Crée / met à jour les référentiels réglementaires (catégories, barèmes, rubriques, absences)."

    @transaction.atomic
    def handle(self, *args, **opts):
        for code, groupe in CATEGORIES:
            college, essai = GROUPE[groupe]
            CategorieProfessionnelle.objects.update_or_create(
                code=code, defaults=dict(groupe_preavis=groupe, college=college, duree_essai_max_mois=essai))
        for code, lib, val, d, src in PARAMETRES:
            Parametre.objects.update_or_create(code=code, date_effet=d, defaults=dict(libelle=lib, valeur=Decimal(val), source=src))
        for d, tranches in IRSA.items():
            TrancheIRSA.objects.filter(date_effet=d).delete()
            for lo, hi, t in tranches:
                TrancheIRSA.objects.create(date_effet=d, borne_inferieure=lo, borne_superieure=hi, taux=t)
        for d, lib in FERIES_2026:
            JourFerie.objects.update_or_create(date=d, defaults={"libelle": lib})
        for code, lib, ret, ind, ded, plaf in TYPES_ABSENCE:
            TypeAbsence.objects.update_or_create(code=code, defaults=dict(
                libelle=lib, retenue=ret, indemnisation=ind, deduit_conges=ded, plafond_jours=plaf))
        for i, (code, lib, cat, dom, sens, mode, maj, usage, exo, fixe, hs, cpt) in enumerate(RUBRIQUES):
            Rubrique.objects.update_or_create(code=code, defaults=dict(
                libelle=lib, categorie=cat, domaine=dom, sens=sens, mode_calcul=mode, majoration=maj, usage=usage,
                exonere_irsa=exo, est_fixe=fixe, est_heures_sup=hs, compte_comptable=cpt, ordre=(i + 1) * 10))
        self.stdout.write(self.style.SUCCESS("Référentiels initialisés."))
