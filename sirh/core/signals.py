from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .models import JournalAcces


def _ip(request):
    return request.META.get("REMOTE_ADDR") if request else None


@receiver(user_logged_in)
def connexion(sender, request, user, **kw):
    JournalAcces.objects.create(utilisateur=user.get_username(), action="CONNEXION", ip=_ip(request))


@receiver(user_logged_out)
def deconnexion(sender, request, user, **kw):
    if user:
        JournalAcces.objects.create(utilisateur=user.get_username(), action="DECONNEXION", ip=_ip(request))


@receiver(user_login_failed)
def echec(sender, credentials, request=None, **kw):
    JournalAcces.objects.create(utilisateur=str(credentials.get("username", ""))[:150], action="ECHEC_CONNEXION", ip=_ip(request))


def journaliser(request, action, objet=""):
    JournalAcces.objects.create(utilisateur=request.user.get_username(), action=action, objet=str(objet)[:255], ip=_ip(request))
