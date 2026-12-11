"""Envoi des alertes par e-mail selon le calendrier du cahier des charges.

À planifier chaque jour (cron du conteneur `scheduler`) :
  - le 1er du mois  : inaptes, dossiers incomplets (rappel mensuel), enfants atteignant 21 ans
  - le 15 du mois   : fins d'essai, fins de CDD, départs à la retraite (jusqu'à fin M+1)
  - le 1er août     : départs à la retraite de l'année N+1
  - chaque lundi    : pièces d'identité expirées / expirant
Chaque destinataire ne reçoit que les collaborateurs de son périmètre d'habilitation."""
from datetime import date

from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string

from core.models import Menu
from core.permissions import Habilitation
from personnel.models import Contrat
from tableau import alertes


def calendrier(jour):
    types = []
    if jour.day == 1:
        types += ["inaptes", "documents", "enfants_21"]
    if jour.day == 15:
        types += ["fin_essai", "fin_cdd", "retraite"]
    if jour.weekday() == 0:
        types += ["pieces_identite"]
    return types


class Command(BaseCommand):
    help = "Envoie les alertes RH du jour aux gestionnaires habilités."

    def add_arguments(self, parser):
        parser.add_argument("--type", action="append", choices=list(alertes.LIBELLES), help="Forcer un type d'alerte")
        parser.add_argument("--date", help="Simuler une date (AAAA-MM-JJ)")

    def handle(self, *args, **o):
        jour = date.fromisoformat(o["date"]) if o["date"] else date.today()
        types = o["type"] or calendrier(jour)
        retraite_annuelle = jour.month == 8 and jour.day == 1
        if not types and not retraite_annuelle:
            self.stdout.write("Aucune alerte programmée aujourd'hui.")
            return
        envoyes = 0
        for user in User.objects.filter(is_active=True).exclude(email=""):
            h = Habilitation(user)
            if not h.peut_lire(Menu.COLLABORATEURS):
                continue
            res = alertes.calculer(h, jour)
            blocs = [(alertes.LIBELLES[t], res[t]) for t in types if res.get(t)]
            if retraite_annuelle:
                annee = jour.year + 1
                lignes = [dict(alertes._ligne(c), echeance=c.collaborateur.date_retraite)
                          for c in alertes._contrats(h) if c.collaborateur.date_retraite
                          and c.collaborateur.date_retraite.year == annee]
                if lignes:
                    blocs.append((f"Liste des départs à la retraite pour l'année {annee}", lignes))
            if not blocs:
                continue
            corps = render_to_string("tableau/email_alertes.txt", {"blocs": blocs, "user": user})
            send_mail(f"[GESTION RH] Alertes RH du {jour:%d/%m/%Y}", corps, None, [user.email])
            envoyes += 1
        self.stdout.write(self.style.SUCCESS(f"{envoyes} e-mail(s) d'alerte envoyé(s)."))
