from django.urls import path

from . import views

app_name = "personnel"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("nouveau/", views.creer, name="creer"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/modifier/", views.modifier, name="modifier"),
    path("<int:pk>/desactiver/", views.desactiver, name="desactiver"),
    path("<int:pk>/documents/", views.ajouter_document, name="ajouter_document"),
    path("documents/<int:doc_pk>/", views.telecharger_document, name="telecharger_document"),
    path("<int:pk>/sanctions/", views.ajouter_sanction, name="ajouter_sanction"),
    path("<int:pk>/materiel/", views.demande_materiel, name="demande_materiel"),
    path("<int:collaborateur_pk>/contrats/nouveau/", views.contrat_creer, name="contrat_creer"),
    path("contrats/<int:pk>/", views.contrat_detail, name="contrat_detail"),
    path("contrats/<int:pk>/modifier/", views.contrat_modifier, name="contrat_modifier"),
    path("contrats/<int:pk>/renouveler/", views.contrat_renouveler, name="contrat_renouveler"),
    path("contrats/<int:pk>/evaluation/", views.contrat_evaluation, name="contrat_evaluation"),
]
