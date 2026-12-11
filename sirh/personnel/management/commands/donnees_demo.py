"""Jeu de données de démonstration (NE PAS utiliser en production)."""
import random
import secrets
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import (
    OSIE, Affectation, Banque, CategorieProfessionnelle, Division, DroitMenu, Menu, Poste, Profil, Societe,
    SocieteMere, Utilisateur,
)
from paie.models import Absence, Acompte, ElementPaie, PeriodePaie, Rubrique, TypeAbsence
from personnel.models import Collaborateur, ContactUrgence, Contrat, Enfant

NOMS = ["RAKOTO", "RABE", "RASOA", "RANDRIA", "RAZAFY", "RAHARISON", "ANDRIAMANANA", "RAVELO", "RAMANANTSOA",
        "RAKOTOMALALA", "RANDRIANARISOA", "RAJAONARIVELO", "RASOLOFO", "ANDRIANJAFY", "RAMAROSON"]
PRENOMS_F = ["Hanta", "Voahirana", "Lalao", "Fanja", "Miora", "Tiana", "Nirina", "Sitraka"]
PRENOMS_M = ["Hery", "Faly", "Tojo", "Andry", "Mamy", "Rivo", "Haja", "Solofo"]


class Command(BaseCommand):
    help = "Crée une organisation, des collaborateurs, contrats, consignes et comptes de démonstration."

    def add_arguments(self, parser):
        parser.add_argument("--nb", type=int, default=40)

    @transaction.atomic
    def handle(self, *args, **opts):
        rnd = random.Random(42)
        div, _ = Division.objects.get_or_create(code="AGRO", defaults={"libelle": "Division Agroalimentaire"})
        # Anciens codes de démonstration renommés (bases créées avec une version précédente)
        SocieteMere.objects.filter(code="BSN").update(code="GRP")
        Societe.objects.filter(code="BSNIND").update(code="IND")
        Societe.objects.filter(code="BSNAGR").update(code="AGR")
        for ancien, nouveau in [("Administrateur SIRH", "Administrateur"),
                                ("Gestionnaire paie Basan Industrie", "Gestionnaire paie Industrie")]:
            if not Profil.objects.filter(nom=nouveau).exists():
                Profil.objects.filter(nom=ancien).update(nom=nouveau)
        sm, _ = SocieteMere.objects.update_or_create(code="GRP", defaults={"libelle": "Groupe (démo)", "division": div})
        soc_a, _ = Societe.objects.update_or_create(code="IND", defaults={"libelle": "Société Industrie", "societe_mere": sm})
        soc_b, _ = Societe.objects.update_or_create(code="AGR", defaults={"libelle": "Société Agri", "societe_mere": sm,
                                                                           "secteur": "AGRICOLE"})
        affs = []
        for soc in (soc_a, soc_b):
            for i, (dirn, ax) in enumerate([("Direction Générale", "DG01"), ("Production", "PR01"), ("Finance", "FI01"),
                                            ("Ressources Humaines", "RH01"), ("Logistique", "LG01")]):
                a, _ = Affectation.objects.get_or_create(code=f"{soc.code}-{ax}", defaults=dict(
                    libelle=dirn, societe=soc, direction=dirn, axe_analytique=f"{soc.code}{ax}"))
                affs.append(a)
        postes = [Poste.objects.get_or_create(code=c, defaults={"libelle": l})[0] for c, l in [
            ("OPE", "Opérateur de production"), ("TEC", "Technicien"), ("CPT", "Comptable"), ("GRH", "Gestionnaire RH"),
            ("CHF", "Chef de service"), ("DIR", "Directeur"), ("MAG", "Magasinier"), ("CHA", "Chauffeur")]]
        ostie, _ = OSIE.objects.get_or_create(code="OSTIE", defaults={"libelle": "OSTIE"})
        OSIE.objects.get_or_create(code="OMSI", defaults={"libelle": "OMSI"})
        Banque.objects.get_or_create(code="BOA", defaults={"libelle": "BOA Madagascar", "code_banque": "00009"})
        Banque.objects.get_or_create(code="BNI", defaults={"libelle": "BNI Madagascar", "code_banque": "00005"})

        cats = {c.code: c for c in CategorieProfessionnelle.objects.all()}
        today = date.today()
        nb = opts["nb"]
        for i in range(nb):
            femme = rnd.random() < 0.45
            naissance = date(rnd.randint(1966, 2002), rnd.randint(1, 12), rnd.randint(1, 28))
            entree = date(rnd.randint(2010, today.year), rnd.randint(1, 12), 1)
            if entree > today:
                entree = today.replace(day=1)
            col = Collaborateur.objects.create(
                civilite="MME" if femme else "M", nom=rnd.choice(NOMS), prenoms=rnd.choice(PRENOMS_F if femme else PRENOMS_M),
                telephone=f"+26134{rnd.randint(1000000, 9999999)}", doc_identite="CIN",
                numero_document=str(rnd.randint(10**11, 10**12 - 1)), date_obtention=naissance + timedelta(days=18 * 366),
                lieu_obtention="Antananarivo", date_naissance=naissance, lieu_naissance="Antananarivo",
                adresse_lot=f"Lot II M {rnd.randint(1, 99)}", quartier="Analakely", ville="Antananarivo",
                commune="Antananarivo Renivohitra", code_postal="101", date_entree_groupe=entree,
                nom_mere="RASOA Marie", situation_matrimoniale=rnd.choice(["CELIBATAIRE", "MARIE"]), nom_conjoint="X",
                aptitude="INAPTE" if i == 3 else "APTE", observation_aptitude="Visite médicale" if i == 3 else "",
            )
            for k in range(rnd.randint(0, 3)):
                Enfant.objects.create(collaborateur=col, nom_prenoms=f"Enfant {k + 1} {col.nom}", sexe=rnd.choice("MF"),
                                      date_naissance=date(rnd.randint(2003, 2024), rnd.randint(1, 12), 1))
            for k in range(2):
                ContactUrgence.objects.create(collaborateur=col, nom="CONTACT", prenoms=f"Personne {k + 1}",
                                              telephone=f"+26133{rnd.randint(1000000, 9999999)}")
            soc = soc_a if i % 3 else soc_b
            r = rnd.random()
            cat = cats["HC-SUP"] if r < 0.05 else cats["HC"] if r < 0.2 else cats[rnd.choice(["1A", "2B", "OS2", "3A", "4B", "B2"])]
            sal = {"V": 6_000_000, "IV": 2_200_000}.get(cat.groupe_preavis, rnd.choice([320_000, 400_000, 550_000, 750_000, 1_100_000]))
            type_c = "CDD" if i % 7 == 0 else "CDI"
            debut = max(entree, today.replace(day=1) - timedelta(days=rnd.randint(30, 400))) if type_c == "CDD" else entree
            fin = (debut + timedelta(days=rnd.randint(200, 700))) if type_c == "CDD" else None
            c = Contrat(collaborateur=col, societe=soc, poste=rnd.choice(postes), categorie=cat, type_contrat=type_c,
                        zone_travail="Antananarivo", date_debut=debut, date_fin=fin, motif_embauche="NOUVELLE",
                        periode_essai=debut > today - timedelta(days=120), essai_debut=debut,
                        affectation=rnd.choice([a for a in affs if a.societe == soc]), salaire_base=Decimal(sal),
                        osie=ostie, mode_reglement=rnd.choice(["VIREMENT", "MOBILE", "ESPECE"]))
            if c.collaborateur.date_retraite and (c.date_fin is None or c.date_fin > c.collaborateur.date_retraite):
                c.date_fin = c.collaborateur.date_retraite
            c.save()

        # Consignes du mois courant
        mois = today.replace(day=1)
        hs, prime, transp, riz = (Rubrique.objects.get(code=k) for k in ("2010", "3100", "3020", "8200"))
        cp, mal = TypeAbsence.objects.get(code="CP"), TypeAbsence.objects.get(code="ABS_MAL")
        for c in Contrat.objects.filter(statut="VALIDE")[: nb // 2]:
            ElementPaie.objects.get_or_create(contrat=c, rubrique=hs, periode=mois, defaults={"nombre": rnd.randint(2, 20)})
            ElementPaie.objects.get_or_create(contrat=c, rubrique=transp, defaults={"date_debut": date(mois.year, 1, 1), "montant": 40000})
        for c in Contrat.objects.filter(statut="VALIDE")[nb // 2: nb // 2 + 5]:
            ElementPaie.objects.get_or_create(contrat=c, rubrique=prime, periode=mois, defaults={"montant": 150000})
            ElementPaie.objects.get_or_create(contrat=c, rubrique=riz, defaults={"date_debut": mois, "date_fin": mois + timedelta(days=95),
                                                                                  "montant": 25000, "montant_operation": 75000})
            Acompte.objects.get_or_create(contrat=c, type_acompte="QUINZAINE", periode=mois, defaults={"montant": 100000})
        for j, c in enumerate(Contrat.objects.filter(statut="VALIDE")[:8]):
            d = mois + timedelta(days=3 + j)
            Absence.objects.get_or_create(contrat=c, type_absence=cp if j % 2 else mal, date_debut=d, date_fin=d + timedelta(days=2))
        for soc in (soc_a, soc_b):
            for k in range(6, 0, -1):
                m = (mois - timedelta(days=28 * k)).replace(day=1)
                PeriodePaie.objects.get_or_create(societe=soc, mois=m)
            PeriodePaie.objects.get_or_create(societe=soc, mois=mois)

        # Profils et comptes
        admin_p, _ = Profil.objects.get_or_create(nom="Administrateur", defaults={"est_administrateur": True})
        gest, _ = Profil.objects.get_or_create(nom="Gestionnaire paie Industrie",
                                               defaults={"colleges": ["NON_CADRE", "CADRE", "SAISONNIER", "STAGIAIRE"]})
        gest.societes.set([soc_a])
        valid, _ = Profil.objects.get_or_create(nom="Validateur paie (DRH)", defaults={"colleges": ["NON_CADRE", "CADRE", "CADRE_SUP", "SAISONNIER", "STAGIAIRE"]})
        valid.societes.set([soc_a, soc_b])
        lect, _ = Profil.objects.get_or_create(nom="Lecture seule DG", defaults={"colleges": ["NON_CADRE", "CADRE", "SAISONNIER", "STAGIAIRE"]})
        lect.societes.set([soc_a, soc_b])
        for m in [Menu.COLLABORATEURS, Menu.CONTRATS, Menu.AUTRES_DISPOSITIONS, Menu.DOCUMENTS, Menu.CONSIGNES_PAIE, Menu.TRAITEMENT_PAIE]:
            DroitMenu.objects.update_or_create(profil=gest, menu=m, defaults={"niveau": "RW"})
        DroitMenu.objects.update_or_create(profil=gest, menu=Menu.KPI, defaults={"niveau": "R"})
        for m in Menu.values:
            DroitMenu.objects.update_or_create(profil=valid, menu=m, defaults={"niveau": "R"})
        DroitMenu.objects.update_or_create(profil=valid, menu=Menu.VALIDATION_PAIE, defaults={"niveau": "RW"})
        DroitMenu.objects.update_or_create(profil=valid, menu=Menu.CLOTURE, defaults={"niveau": "RW"})
        for m in [Menu.COLLABORATEURS, Menu.CONTRATS, Menu.KPI]:
            DroitMenu.objects.update_or_create(profil=lect, menu=m, defaults={"niveau": "R"})
        self.stdout.write("Comptes de démonstration (mots de passe générés, à changer) :")
        for login, profil, su in [("admin", admin_p, True), ("gestionnaire", gest, False), ("validateur", valid, False),
                                  ("lecteur", lect, False)]:
            pwd = secrets.token_urlsafe(12)
            u, _ = User.objects.get_or_create(username=login)
            u.set_password(pwd)
            u.is_staff = u.is_superuser = su
            u.save()
            Utilisateur.objects.update_or_create(user=u, defaults={"profil": profil})
            self.stdout.write(f"  {login:<13} {pwd}   ({profil})")
        self.stdout.write(self.style.SUCCESS(f"{nb} collaborateurs créés."))
