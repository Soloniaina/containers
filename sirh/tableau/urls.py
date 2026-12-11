from django.urls import path

from . import views

app_name = "tableau"
urlpatterns = [
    path("", views.accueil, name="accueil"),
    path("kpi/", views.kpis, name="kpi"),
]
