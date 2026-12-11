import logging

from django.conf import settings
from django.contrib.auth.middleware import RemoteUserMiddleware

log = logging.getLogger("sirh.securite")


class SSORemoteUserMiddleware(RemoteUserMiddleware):
    """SSO Active Directory : l'identité Kerberos est authentifiée par le reverse proxy
    (module SPNEGO) et transmise dans un en-tête que le proxy écrase systématiquement.
    Inactif tant que SSO_REMOTE_USER_ENABLED n'est pas activé."""

    force_logout_if_no_header = False

    def __init__(self, get_response):
        super().__init__(get_response)
        self.header = settings.SSO_REMOTE_USER_HEADER

    def __call__(self, request):
        if not settings.SSO_REMOTE_USER_ENABLED:
            return self.get_response(request)
        return super().__call__(request)


def client_ip(request):
    return request.META.get("REMOTE_ADDR")


class AccessLogMiddleware:
    """Trace les accès refusés (403) dans le journal de sécurité."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 403:
            from .models import JournalAcces

            user = request.user.get_username() if request.user.is_authenticated else "anonyme"
            JournalAcces.objects.create(utilisateur=user, action="ACCES_REFUSE", objet=request.path[:255], ip=client_ip(request))
            log.warning("403 %s %s", user, request.path)
        return response
