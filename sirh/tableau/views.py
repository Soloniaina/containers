import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from core.models import Menu, Societe
from core.permissions import Habilitation, menu_requis

from . import alertes, kpi


def statut_sauvegarde():
    try:
        return json.loads(settings.BACKUP_STATUS_FILE.read_text())
    except (OSError, ValueError):
        return None


ICONES = {"fin_essai": "hourglass-split", "fin_cdd": "calendar-x", "retraite": "person-walking",
          "inaptes": "heart-pulse", "documents": "folder-x", "enfants_21": "people", "pieces_identite": "person-vcard"}


@login_required
def accueil(request):
    h = Habilitation(request.user)
    ctx = {"alertes": None, "kpi": None}
    if h.peut_lire(Menu.COLLABORATEURS) or h.peut_lire(Menu.CONTRATS):
        a = alertes.calculer(h)
        ctx["alertes"] = [(cle, alertes.LIBELLES[cle], lignes, ICONES.get(cle, "bell")) for cle, lignes in a.items()]
        ctx["nb_alertes"] = sum(len(l) for l in a.values())
    if h.est_admin:
        ctx["sauvegarde"] = statut_sauvegarde()
    return render(request, "tableau/accueil.html", ctx)


@menu_requis(Menu.KPI)
def kpis(request):
    h = request.hab
    societes = h.societes()
    societe = societes.filter(pk=request.GET.get("societe")).first() if request.GET.get("societe") else None
    k = kpi.calculer(h, societe)
    charts = {
        "mois": k["mois"], "entrees": k["entrees"], "sorties": k["sorties"], "masse": k["masse_brute"], "cout": k["cout_total"],
        "college": dict(k["par_college"]), "type": dict(k["par_type"]),
        "pyramide": {"tranches": list(k["pyramide"].keys()),
                     "femmes": [v["Femmes"] for v in k["pyramide"].values()],
                     "hommes": [v["Hommes"] for v in k["pyramide"].values()]},
    }
    return render(request, "tableau/kpi.html", {"k": k, "charts": charts, "societes": societes, "societe": societe})
