"""Contrôle d'accès : périmètre (société, collège) et droits par menu (lecture / écriture)."""
from functools import wraps

from django.core.exceptions import PermissionDenied

from .models import College, DroitMenu, Menu, Societe


class Habilitation:
    def __init__(self, user):
        self.user = user
        self.profil = None
        if user.is_authenticated:
            hab = getattr(user, "habilitation", None)
            self.profil = hab.profil if hab else None

    @property
    def est_admin(self):
        return self.user.is_superuser or bool(self.profil and self.profil.est_administrateur)

    def niveau(self, menu):
        if self.est_admin:
            return DroitMenu.ECRITURE
        if not self.profil:
            return None
        d = self.profil.droits.filter(menu=menu).first()
        return d.niveau if d else None

    def peut_lire(self, menu):
        return self.niveau(menu) is not None

    def peut_ecrire(self, menu):
        return self.niveau(menu) == DroitMenu.ECRITURE

    def societes(self):
        if self.est_admin:
            return Societe.objects.all()
        if not self.profil:
            return Societe.objects.none()
        return self.profil.societes.all()

    def colleges(self):
        if self.est_admin:
            return [c for c, _ in College.choices]
        return list(self.profil.colleges) if self.profil else []

    def filtrer_contrats(self, qs, prefixe=""):
        """Restreint un queryset au périmètre de l'utilisateur (chemin vers Contrat via `prefixe`)."""
        if self.est_admin:
            return qs
        return qs.filter(**{f"{prefixe}societe__in": self.societes(), f"{prefixe}college__in": self.colleges()})

    def filtrer_collaborateurs(self, qs):
        """Un collaborateur est visible s'il a au moins un contrat dans le périmètre,
        ou s'il n'a encore aucun contrat (création en cours)."""
        if self.est_admin:
            return qs
        from django.db.models import Q

        return qs.filter(
            Q(contrats__societe__in=self.societes(), contrats__college__in=self.colleges())
            | Q(contrats__isnull=True)
        ).distinct()


def menu_requis(menu, ecriture=False):
    """Décorateur de vue : exige le droit de lecture (ou d'écriture) sur un menu."""

    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login

                return redirect_to_login(request.get_full_path())
            h = Habilitation(request.user)
            ok = h.peut_ecrire(menu) if (ecriture or request.method == "POST") else h.peut_lire(menu)
            if not ok:
                raise PermissionDenied("Accès non autorisé à ce menu.")
            request.hab = h
            return view(request, *args, **kwargs)

        return wrapper

    return deco


__all__ = ["Habilitation", "menu_requis", "Menu"]
