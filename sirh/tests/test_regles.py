from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError

from core.models import CategorieProfessionnelle
from personnel.models import CompteBancaire, Contrat

from .base import Base


class ContratTest(Base):
    def test_numeros_automatiques_et_college(self):
        c1, c2 = self.contrat(), self.contrat()
        self.assertEqual(int(c2.numero), int(c1.numero) + 1)
        self.assertEqual(int(c2.collaborateur.matricule), int(c1.collaborateur.matricule) + 1)
        self.assertEqual(c1.college, "NON_CADRE")
        cadre = self.contrat(categorie=CategorieProfessionnelle.objects.get(code="HC"), salaire_base=Decimal("2000000"))
        self.assertEqual(cadre.college, "CADRE")

    def test_cdd_sans_date_de_fin(self):
        with self.assertRaises(ValidationError):
            self.contrat(type_contrat="CDD")

    def test_cdd_plus_de_deux_ans(self):
        with self.assertRaisesMessage(ValidationError, "2 ans"):
            self.contrat(type_contrat="CDD", date_fin=date(2027, 6, 1))

    def test_coupure_de_32_jours_entre_cdd(self):
        col = self.collab()
        self.contrat(col, type_contrat="CDD", date_debut=date(2025, 1, 1), date_fin=date(2025, 6, 30))
        with self.assertRaisesMessage(ValidationError, "renouvellement"):
            self.contrat(col, type_contrat="CDD", date_debut=date(2025, 7, 20), date_fin=date(2025, 12, 31))
        self.contrat(col, type_contrat="CDD", date_debut=date(2025, 8, 5), date_fin=date(2025, 12, 31))

    def test_renouvellements_limites(self):
        c = self.contrat(type_contrat="CDD", date_debut=date(2025, 1, 1), date_fin=date(2025, 3, 31))
        c.renouveler(date(2025, 4, 1), date(2025, 6, 30))
        c.renouveler(date(2025, 7, 1), date(2025, 9, 30))
        with self.assertRaisesMessage(ValidationError, "maximal"):
            c.renouveler(date(2025, 10, 1), date(2025, 12, 31))
        s = self.contrat(type_contrat="STAGE", date_debut=date(2025, 1, 1), date_fin=date(2025, 3, 31))
        s.renouveler(date(2025, 4, 1), date(2025, 6, 30))
        with self.assertRaises(ValidationError):
            s.renouveler(date(2025, 7, 1), date(2025, 8, 30))

    def test_periode_essai_maximum_par_categorie(self):
        with self.assertRaisesMessage(ValidationError, "3 mois"):
            self.contrat(periode_essai=True, essai_debut=date(2025, 1, 1), essai_fin=date(2025, 3, 15),
                         essai_renouvellement_fin=date(2025, 5, 31))
        c = self.contrat(periode_essai=True, essai_debut=date(2025, 1, 1))
        self.assertEqual(c.essai_fin, date(2025, 3, 31))

    def test_salaire_inferieur_au_sme(self):
        with self.assertRaisesMessage(ValidationError, "SME"):
            self.contrat(date_debut=date(2026, 4, 1), salaire_base=Decimal("290000"))

    def test_fin_a_la_retraite_sauf_maintien_de_droit(self):
        col = self.collab(date_naissance=date(1967, 3, 10))
        c = self.contrat(col)
        self.assertEqual(c.date_fin, date(2027, 3, 10))
        c.date_fin = date(2028, 1, 1)
        with self.assertRaisesMessage(ValidationError, "maintien de droit"):
            c.full_clean()

    def test_chevauchement_signale(self):
        col = self.collab()
        c1 = self.contrat(col)
        c2 = self.contrat(col, societe=self.soc_b, affectation=self.aff_b, date_debut=date(2025, 6, 1))
        self.assertEqual(c2.contrats_chevauchants(), [c1])
        self.assertEqual(c2.date_entree_societe, date(2025, 1, 1))  # même société mère


class CollaborateurTest(Base):
    def test_controles(self):
        col = self.collab()
        col.date_obtention = None
        col.aptitude = "INAPTE"
        col.situation_matrimoniale = "MARIE"
        with self.assertRaises(ValidationError) as e:
            col.full_clean()
        self.assertEqual(set(e.exception.message_dict), {"date_obtention", "observation_aptitude", "nom_conjoint"})

    def test_cle_rib(self):
        self.assertEqual(CompteBancaire.calculer_cle("00005", "00001", "12345678901"),
                         f"{97 - ((89 * 5 + 15 * 1 + 3 * 12345678901) % 97):02d}")
