from datetime import date

from django.db import connection
from django.test import override_settings
from django.urls import reverse

from core.models import JournalAcces
from paie.models import PeriodePaie

from .base import Base


class SecuriteTest(Base):
    def setUp(self):
        self.ca = self.contrat()
        self.cb = self.contrat(societe=self.soc_b, affectation=self.aff_b)
        self.gest = self.utilisateur("gest", [self.soc], {"COLLABORATEURS": "RW", "CONTRATS": "RW", "CONSIGNES_PAIE": "RW",
                                                         "TRAITEMENT_PAIE": "RW", "DOCUMENTS": "RW", "KPI": "R"})
        self.lect = self.utilisateur("lect", [self.soc, self.soc_b], {"COLLABORATEURS": "R"})
        self.valid = self.utilisateur("valid", [self.soc], {"TRAITEMENT_PAIE": "R", "VALIDATION_PAIE": "RW"})

    def test_anonyme_redirige(self):
        r = self.client.get(reverse("personnel:liste"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/connexion/", r["Location"])

    def test_perimetre_societe(self):
        self.client.force_login(self.gest)
        self.assertEqual(self.client.get(reverse("personnel:detail", args=[self.ca.collaborateur.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("personnel:detail", args=[self.cb.collaborateur.pk])).status_code, 404)
        liste = self.client.get(reverse("personnel:liste")).content.decode()
        self.assertIn(self.ca.collaborateur.matricule, liste)
        self.assertNotIn(self.cb.collaborateur.matricule, liste)

    def test_lecture_seule(self):
        self.client.force_login(self.lect)
        self.assertEqual(self.client.get(reverse("personnel:detail", args=[self.cb.collaborateur.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("personnel:creer")).status_code, 403)
        r = self.client.post(reverse("personnel:desactiver", args=[self.ca.collaborateur.pk]))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(JournalAcces.objects.filter(utilisateur="lect", action="ACCES_REFUSE").exists())
        self.assertEqual(self.client.get(reverse("paie:consignes")).status_code, 403)

    def test_parametrage_reserve_aux_administrateurs(self):
        self.gest.is_staff = True
        self.gest.save()
        self.client.force_login(self.gest)
        self.assertNotEqual(self.client.get("/parametrage/").status_code, 200)

    def test_quatre_yeux_via_interface(self):
        p = PeriodePaie.objects.create(societe=self.soc, mois=date(2026, 6, 1))
        self.client.force_login(self.gest)
        self.client.post(reverse("paie:lancer", args=[p.pk]))
        p.refresh_from_db()
        self.assertEqual(p.statut, "CALCULEE")
        self.assertEqual(self.client.post(reverse("paie:valider", args=[p.pk])).status_code, 403)  # pas le droit
        self.client.force_login(self.valid)
        self.client.post(reverse("paie:valider", args=[p.pk]))
        p.refresh_from_db()
        self.assertEqual(p.statut, "VALIDEE")

    def test_donnees_sensibles_chiffrees_en_base(self):
        with connection.cursor() as cur:
            cur.execute("SELECT numero_document FROM personnel_collaborateur WHERE id=%s", [self.ca.collaborateur.pk])
            brut = cur.fetchone()[0]
        self.assertNotIn("101211000111", brut)
        self.ca.collaborateur.refresh_from_db()
        self.assertEqual(self.ca.collaborateur.numero_document, "101211000111")

    def test_journal_en_ajout_seul(self):
        j = JournalAcces.objects.create(utilisateur="x", action="TEST")
        with self.assertRaises(Exception):
            j.save()
        with self.assertRaises(Exception):
            j.delete()

    def test_historisation_avec_auteur(self):
        self.client.force_login(self.gest)
        col = self.ca.collaborateur
        col.ville = "Toamasina"
        col.save()
        self.assertEqual(col.history.count(), 2)

    def test_en_tetes_securite(self):
        self.client.force_login(self.gest)
        r = self.client.get(reverse("tableau:accueil"))
        self.assertIn("default-src 'self'", r["Content-Security-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")

    def test_verrouillage_force_brute(self):
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "gest", "password": "faux"})
        r = self.client.post(reverse("login"), {"username": "gest", "password": "Mot-de-passe-solide-42"})
        self.assertNotEqual(r.status_code, 302)

    def test_upload_refuse_contenu_deguise(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.gest)
        f = SimpleUploadedFile("cv.pdf", b"MZ\x90\x00 executable", content_type="application/pdf")
        self.client.post(reverse("personnel:ajouter_document", args=[self.ca.collaborateur.pk]),
                         {"type_document": "AUTRE", "fichier": f})
        self.assertFalse(self.ca.collaborateur.documents.exists())


class EcransTest(Base):
    def test_pages_principales(self):
        from django.contrib.auth.models import User
        from django.core.management import call_command
        call_command("donnees_demo", nb=12, stdout=open("/dev/null", "w"))
        admin = User.objects.get(username="admin")
        self.client.force_login(admin)
        p = PeriodePaie.objects.filter(societe__code="BSNIND").order_by("-mois").first()
        self.client.post(reverse("paie:lancer", args=[p.pk]))
        b = p.bulletins.first()
        c = b.contrat
        for url in [reverse("tableau:accueil"), reverse("tableau:kpi"), reverse("personnel:liste"),
                    reverse("personnel:liste") + "?nom=RA", reverse("personnel:creer"),
                    reverse("personnel:detail", args=[c.collaborateur.pk]), reverse("personnel:modifier", args=[c.collaborateur.pk]),
                    reverse("personnel:contrat_detail", args=[c.pk]), reverse("personnel:contrat_modifier", args=[c.pk]),
                    reverse("personnel:contrat_creer", args=[c.collaborateur.pk]), reverse("paie:consignes"),
                    reverse("paie:periodes"), reverse("paie:periode", args=[p.pk]), reverse("paie:bulletin", args=[b.pk]),
                    reverse("paie:export_livre", args=[p.pk]), "/parametrage/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
