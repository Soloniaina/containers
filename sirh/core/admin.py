from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (
    OSIE, Affectation, Banque, CategorieProfessionnelle, Division, DroitMenu, JourFerie, JournalAcces, Parametre,
    Poste, Profil, Site, Societe, SocieteMere, TrancheIRSA, Utilisateur,
)
from .permissions import Habilitation



def acces_parametrage(request):
    return request.user.is_active and request.user.is_staff and Habilitation(request.user).est_admin


admin.site.has_permission = acces_parametrage

for m in [Division, SocieteMere, Site, Poste, Banque, JourFerie]:
    admin.site.register(m)


@admin.register(Societe, OSIE)
class HistAdmin(SimpleHistoryAdmin):
    pass


@admin.register(Affectation)
class AffectationAdmin(admin.ModelAdmin):
    list_display = ["code", "libelle", "societe", "direction", "axe_analytique"]
    list_filter = ["societe"]


@admin.register(CategorieProfessionnelle)
class CategorieAdmin(admin.ModelAdmin):
    list_display = ["code", "groupe_preavis", "college", "duree_essai_max_mois"]


@admin.register(Parametre)
class ParametreAdmin(SimpleHistoryAdmin):
    list_display = ["code", "libelle", "valeur", "date_effet", "source"]
    list_filter = ["code"]


@admin.register(TrancheIRSA)
class TrancheAdmin(SimpleHistoryAdmin):
    list_display = ["date_effet", "borne_inferieure", "borne_superieure", "taux"]


class DroitInline(admin.TabularInline):
    model = DroitMenu
    extra = 0


@admin.register(Profil)
class ProfilAdmin(SimpleHistoryAdmin):
    inlines = [DroitInline]
    filter_horizontal = ["societes"]
    list_display = ["nom", "est_administrateur"]


@admin.register(Utilisateur)
class UtilisateurAdmin(SimpleHistoryAdmin):
    list_display = ["user", "profil", "matricule"]
    list_filter = ["profil"]


@admin.register(JournalAcces)
class JournalAdmin(admin.ModelAdmin):
    list_display = ["horodatage", "utilisateur", "action", "objet", "ip"]
    list_filter = ["action"]
    search_fields = ["utilisateur", "objet"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
