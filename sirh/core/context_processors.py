from .models import Menu
from .permissions import Habilitation


def menus(request):
    if not request.user.is_authenticated:
        return {}
    h = Habilitation(request.user)
    return {"hab": h, "menus_lisibles": {m: h.peut_lire(m) for m, _ in Menu.choices},
            "menus_ecriture": {m: h.peut_ecrire(m) for m, _ in Menu.choices}}
