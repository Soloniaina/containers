from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from paie import moteur
from paie.models import Absence, Acompte, ElementPaie, PeriodePaie, Rubrique, TypeAbsence
from personnel.models import Contrat, Enfant

from .base import Base


class IRSATest(Base):
    def test_bareme_2026(self):
        j = date(2026, 6, 1)
        self.assertEqual(moteur.calcul_irsa(Decimal(300000), 0, j), 0)
        self.assertEqual(moteur.calcul_irsa(Decimal(360000), 0, j), 3000)          # minimum de perception
        self.assertEqual(moteur.calcul_irsa(Decimal(539000), 0, j), 18350)         # 2500 + 10000 + 5850
        self.assertEqual(moteur.calcul_irsa(Decimal(558400), 2, j), 17260)         # 21260 − 2 × 2000
        # Tranche 25 % au-delà de 4 000 000 (LFI 2026)
        attendu = 2500 + 10000 + 15000 + Decimal(3400000) * 20 / 100 + Decimal(1000000) * 25 / 100
        self.assertEqual(moteur.calcul_irsa(Decimal(5000000), 0, j), attendu)
        self.assertEqual(moteur.calcul_irsa(Decimal(5000000), 0, date(2025, 6, 1)), 2500 + 10000 + 15000 + 4400000 * Decimal("0.2"))

    def test_reduction_ne_passe_pas_sous_le_minimum(self):
        self.assertEqual(moteur.calcul_irsa(Decimal(380000), 5, date(2026, 6, 1)), 3000)


class BulletinTest(Base):
    def setUp(self):
        self.u1 = User.objects.create(username="g1")
        self.u2 = User.objects.create(username="v1")
        self.c = self.contrat(salaire_base=Decimal("1000000"))
        self.p = PeriodePaie.objects.create(societe=self.soc, mois=date(2026, 6, 1))

    def bulletin(self):
        moteur.calculer_periode(self.p, self.u1)
        return self.p.bulletins.get(contrat=self.c)

    def test_mois_complet(self):
        b = self.bulletin()
        self.assertEqual(b.brut, 1000000)
        self.assertEqual(b.cotisations_salariales, 20000)       # CNaPS 1 % + OSTIE 1 %
        self.assertEqual(b.cotisations_patronales, 180000)      # 13 % + 5 %
        self.assertEqual(b.base_imposable, 980000)
        self.assertEqual(b.irsa, 2500 + 10000 + 15000 + 76000)
        self.assertEqual(b.net_a_payer, 1000000 - 20000 - 103500)
        self.assertEqual(b.conges_acquis, Decimal("2.5"))
        self.assertEqual(b.etp, 1)

    def test_plafond_cotisations(self):
        self.c.salaire_base = Decimal("5000000")
        self.c.save()
        b = self.bulletin()
        plafond = 300000 * 8
        self.assertEqual(b.cotisations_salariales, plafond * 2 / 100)

    def test_entree_en_cours_de_mois_prorata(self):
        self.c.date_debut = date(2026, 6, 16)
        self.c.save()
        b = self.bulletin()
        self.assertEqual(b.jours_travailles, 15)
        self.assertEqual(b.salaire_base, 1000000)
        self.assertEqual(b.brut, 500000)
        self.assertEqual(b.conges_acquis, Decimal("1"))   # 1,25 → arrondi table JOUR

    def test_heures_sup_et_exoneration(self):
        ElementPaie.objects.create(contrat=self.c, rubrique=Rubrique.objects.get(code="2010"), periode=date(2026, 6, 1), nombre=10)
        ElementPaie.objects.create(contrat=self.c, rubrique=Rubrique.objects.get(code="3020"), date_debut=date(2026, 1, 1), montant=50000)
        b = self.bulletin()
        hs = Decimal(1000000) / Decimal("173.33") * 10 * Decimal("1.3")
        self.assertEqual(b.brut, moteur.ar(1000000 + hs) + 50000)
        self.assertEqual(b.heures_sup, 10)
        # indemnité de transport exonérée : exclue de la base imposable
        self.assertEqual(b.base_imposable, ((b.brut - 50000 - b.cotisations_salariales) // 100) * 100)

    def test_absence_sans_solde_et_maladie_indemnisee(self):
        Absence.objects.create(contrat=self.c, type_absence=TypeAbsence.objects.get(code="ABS_SSOL_REG"),
                               date_debut=date(2026, 6, 1), date_fin=date(2026, 6, 2))   # lundi-mardi
        Absence.objects.create(contrat=self.c, type_absence=TypeAbsence.objects.get(code="ABS_MAL"),
                               date_debut=date(2026, 6, 8), date_fin=date(2026, 6, 9))
        b = self.bulletin()
        self.assertEqual(b.brut, moteur.ar(Decimal(1000000) - Decimal(1000000) / 30 * 2))

    def test_conges_payes_decomptes_et_allocation(self):
        Absence.objects.create(contrat=self.c, type_absence=TypeAbsence.objects.get(code="CP"),
                               date_debut=date(2026, 6, 12), date_fin=date(2026, 6, 16))  # ven → mar, week-end exclu
        b = self.bulletin()
        self.assertEqual(b.conges_pris, 3)
        self.assertEqual(b.brut, 1000000)  # allocation = retenue (pas d'historique)
        self.assertEqual(b.solde_conges, Decimal("-0.5"))

    def test_acompte_et_operation(self):
        Acompte.objects.create(contrat=self.c, type_acompte="QUINZAINE", periode=date(2026, 6, 1), montant=200000)
        ElementPaie.objects.create(contrat=self.c, rubrique=Rubrique.objects.get(code="8200"), date_debut=date(2026, 6, 1),
                                   date_fin=date(2026, 8, 31), montant=30000, montant_operation=90000)
        b = self.bulletin()
        self.assertEqual(b.non_soumises, -230000)
        self.assertEqual(b.net_a_payer, 1000000 - 20000 - 103500 - 230000)

    def test_quatre_yeux_et_cloture(self):
        moteur.calculer_periode(self.p, self.u1)
        with self.assertRaises(ValidationError):
            moteur.valider_periode(self.p, self.u1)
        self.p.refresh_from_db()
        moteur.valider_periode(self.p, self.u2)
        with self.assertRaises(ValidationError):
            moteur.calculer_periode(self.p, self.u1)
        moteur.cloturer_periode(self.p, self.u2)
        with self.assertRaises(ValidationError):
            moteur.devalider_periode(self.p, self.u2)

    def test_stagiaire_sans_cotisations(self):
        self.c.type_contrat = Contrat.Type.STAGE
        self.c.date_fin = date(2026, 12, 31)
        self.c.save()
        b = self.bulletin()
        self.assertEqual(b.cotisations_salariales, 0)
        self.assertEqual(b.irsa, 0)

    def test_enfant_de_21_ans_non_decompte(self):
        col = self.c.collaborateur
        Enfant.objects.create(collaborateur=col, nom_prenoms="Grand", sexe="M", date_naissance=date(2000, 1, 1))
        Enfant.objects.create(collaborateur=col, nom_prenoms="Petit", sexe="F", date_naissance=date(2015, 1, 1))
        self.assertEqual(col.nb_enfants_a_charge, 1)


class ControlesConsignesTest(Base):
    def test_quotite_cessible(self):
        c = self.contrat(salaire_base=Decimal("600000"))
        e = ElementPaie(contrat=c, rubrique=Rubrique.objects.get(code="8200"), date_debut=date(2026, 1, 1),
                        date_fin=date(2026, 6, 30), montant=250000, montant_operation=1500000)
        with self.assertRaisesMessage(ValidationError, "Quotité cessible"):
            e.full_clean()

    def test_acompte_quinzaine_plafonne_a_50_pourcent(self):
        c = self.contrat(salaire_base=Decimal("600000"))
        a = Acompte(contrat=c, type_acompte="QUINZAINE", periode=date(2026, 6, 1), montant=400000)
        with self.assertRaises(ValidationError):
            a.full_clean()

    def test_double_saisie_composant(self):
        c = self.contrat()
        r = Rubrique.objects.get(code="3010")
        ElementPaie.objects.create(contrat=c, rubrique=r, date_debut=date(2026, 1, 1), montant=10000)
        with self.assertRaisesMessage(ValidationError, "Double saisie"):
            ElementPaie(contrat=c, rubrique=r, date_debut=date(2026, 3, 1), montant=5000).full_clean()

    def test_arrondi_conges(self):
        self.assertEqual(moteur.arrondi_conges(Decimal("0.46"), "JOUR", Decimal("2.5")), 0)
        self.assertEqual(moteur.arrondi_conges(Decimal("0.5"), "JOUR", Decimal("2.5")), Decimal("0.5"))
        self.assertEqual(moteur.arrondi_conges(Decimal("1.9"), "JOUR", Decimal("2.5")), 2)
        self.assertEqual(moteur.arrondi_conges(Decimal("1.7"), "QUART", Decimal("2.5")), Decimal("1.5"))
