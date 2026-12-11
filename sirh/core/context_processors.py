from django.conf import settings

from .models import Menu
from .permissions import Habilitation


def menus(request):
    rm = getattr(request, "resolver_match", None)
    base = {"app_nom": settings.APP_NOM, "vue_active": rm.view_name if rm else ""}
    if not request.user.is_authenticated:
        return base
    h = Habilitation(request.user)
    return {**base, "hab": h, "menus_lisibles": {m: h.peut_lire(m) for m, _ in Menu.choices},
            "menus_ecriture": {m: h.peut_ecrire(m) for m, _ in Menu.choices}}
