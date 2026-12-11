from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Rubrique, TypeAbsence


@admin.register(Rubrique)
class RubriqueAdmin(SimpleHistoryAdmin):
    list_display = ["code", "libelle", "domaine", "sens", "mode_calcul", "usage", "exonere_irsa", "est_fixe", "compte_comptable", "actif"]
    list_filter = ["domaine", "usage", "actif"]
    search_fields = ["code", "libelle"]


@admin.register(TypeAbsence)
class TypeAbsenceAdmin(admin.ModelAdmin):
    list_display = ["code", "libelle", "retenue", "indemnisation", "deduit_conges", "plafond_jours"]
