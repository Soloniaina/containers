from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

admin.site.site_header = "SIRH Basan — Paramétrage"
admin.site.site_title = "SIRH Basan"

urlpatterns = [
    path("connexion/", auth_views.LoginView.as_view(template_name="connexion.html", redirect_authenticated_user=True), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("parametrage/", admin.site.urls),
    path("personnel/", include("personnel.urls")),
    path("paie/", include("paie.urls")),
    path("", include("tableau.urls")),
]
