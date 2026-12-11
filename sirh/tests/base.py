from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from core.models import (
    OSIE, Affectation, CategorieProfessionnelle, Division, DroitMenu, Poste, Profil, Societe, SocieteMere, Utilisateur,
)
from personnel.models import Collaborateur, Contrat


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("init_referentiels", verbosity=0)
        div = Division.objects.create(code="D", libelle="Div")
        sm = SocieteMere.objects.create(code="SM", libelle="Mère", division=div)
        cls.soc = Societe.objects.create(code="A", libelle="Société A", societe_mere=sm)
        cls.soc_b = Societe.objects.create(code="B", libelle="Société B", societe_mere=sm, secteur="AGRICOLE")
        cls.aff = Affectation.objects.create(code="A-1", libelle="Production", societe=cls.soc, axe_analytique="AX1")
        cls.aff_b = Affectation.objects.create(code="B-1", libelle="Champs", societe=cls.soc_b)
        cls.poste = Poste.objects.create(code="OPE", libelle="Opérateur")
        cls.osie = OSIE.objects.create(code="OSTIE", libelle="OSTIE")
        cls.cat = CategorieProfessionnelle.objects.get(code="2B")

    def collab(self, **kw):
        d = dict(civilite="M", nom="RAKOTO", prenoms="Hery", doc_identite="CIN", numero_document="101211000111",
                 date_obtention=date(2010, 1, 1), lieu_obtention="Tana", date_naissance=date(1990, 5, 1),
                 lieu_naissance="Tana", adresse_lot="Lot 1", quartier="Q", ville="Tana", commune="Tana",
                 code_postal="101", date_entree_groupe=date(2020, 1, 1), nom_mere="Mère")
        d.update(kw)
        return Collaborateur.objects.create(**d)

    def contrat(self, col=None, **kw):
        d = dict(collaborateur=col or self.collab(), societe=self.soc, poste=self.poste, categorie=self.cat,
                 type_contrat="CDI", zone_travail="Tana", date_debut=date(2025, 1, 1), motif_embauche="NOUVELLE",
                 affectation=self.aff, salaire_base=Decimal("500000"), osie=self.osie, mode_reglement="ESPECE",
                 periode_essai=False)
        d.update(kw)
        c = Contrat(**d)
        c.full_clean()
        c.save()
        return c

    def utilisateur(self, login, societes, droits, colleges=("NON_CADRE", "CADRE"), admin=False):
        p = Profil.objects.create(nom=f"p-{login}", est_administrateur=admin, colleges=list(colleges))
        p.societes.set(societes)
        for menu, niv in droits.items():
            DroitMenu.objects.create(profil=p, menu=menu, niveau=niv)
        u = User.objects.create_user(login, password="Mot-de-passe-solide-42")
        Utilisateur.objects.create(user=u, profil=p)
        return u
