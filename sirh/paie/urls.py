from django.urls import path

from . import views

app_name = "paie"
urlpatterns = [
    path("consignes/", views.consignes, name="consignes"),
    path("consignes/element/", views.saisir_element, name="saisir_element"),
    path("consignes/absence/", views.saisir_absence, name="saisir_absence"),
    path("consignes/acompte/", views.saisir_acompte, name="saisir_acompte"),
    path("consignes/import/", views.importer_variables, name="importer_variables"),
    path("consignes/<str:type_>/<int:pk>/supprimer/", views.supprimer_consigne, name="supprimer_consigne"),
    path("periodes/", views.periodes, name="periodes"),
    path("periodes/<int:pk>/", views.periode, name="periode"),
    path("periodes/<int:pk>/lancer/", views.lancer, name="lancer"),
    path("periodes/<int:pk>/valider/", views.valider, name="valider"),
    path("periodes/<int:pk>/devalider/", views.devalider, name="devalider"),
    path("periodes/<int:pk>/cloturer/", views.cloturer, name="cloturer"),
    path("periodes/<int:pk>/livre.xlsx", views.export_livre, name="export_livre"),
    path("bulletins/<int:pk>/", views.bulletin, name="bulletin"),
]
