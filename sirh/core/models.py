"""Référentiels de l'organisation, paramètres réglementaires et habilitations."""
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords


class College(models.TextChoices):
    NON_CADRE = "NON_CADRE", "Non cadre"
    SAISONNIER = "SAISONNIER", "Saisonnier"
    CADRE = "CADRE", "Cadre"
    CADRE_SUP = "CADRE_SUP", "Cadre supérieur"
    STAGIAIRE = "STAGIAIRE", "Stagiaire"


class Menu(models.TextChoices):
    COLLABORATEURS = "COLLABORATEURS", "Gestion des collaborateurs"
    CONTRATS = "CONTRATS", "Gestion des contrats"
    AUTRES_DISPOSITIONS = "AUTRES_DISPOSITIONS", "Autres dispositions"
    DOCUMENTS = "DOCUMENTS", "Gestion documentaire"
    CONSIGNES_PAIE = "CONSIGNES_PAIE", "Consignes de paie"
    TRAITEMENT_PAIE = "TRAITEMENT_PAIE", "Traitement de paie"
    VALIDATION_PAIE = "VALIDATION_PAIE", "Validation de paie"
    CLOTURE = "CLOTURE", "Clôture et déclarations"
    KPI = "KPI", "Tableau de bord KPI"
    PARAMETRAGE = "PARAMETRAGE", "Paramétrage"


class Referentiel(models.Model):
    code = models.CharField(max_length=30, unique=True)
    libelle = models.CharField(max_length=200)
    actif = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.libelle}"


class Division(Referentiel):
    pass


class SocieteMere(Referentiel):
    division = models.ForeignKey(Division, on_delete=models.PROTECT, related_name="societes_meres")

    class Meta(Referentiel.Meta):
        verbose_name = "société mère"


class SecteurActivite(models.TextChoices):
    AGRICOLE = "AGRICOLE", "Agricole"
    NON_AGRICOLE = "NON_AGRICOLE", "Non agricole"


class Societe(Referentiel):
    societe_mere = models.ForeignKey(SocieteMere, on_delete=models.PROTECT, related_name="societes")
    secteur = models.CharField(max_length=20, choices=SecteurActivite.choices, default=SecteurActivite.NON_AGRICOLE)
    code_comptable = models.CharField(max_length=20, blank=True)
    history = HistoricalRecords()

    class Meta(Referentiel.Meta):
        verbose_name = "société"

    @property
    def division(self):
        return self.societe_mere.division


class Site(Referentiel):
    societe = models.ForeignKey(Societe, on_delete=models.PROTECT, related_name="sites")


class Affectation(Referentiel):
    """Centre d'affectation (direction / service / unité) avec son axe analytique."""

    societe = models.ForeignKey(Societe, on_delete=models.PROTECT, related_name="affectations")
    direction = models.CharField(max_length=120, blank=True)
    service = models.CharField(max_length=120, blank=True)
    unite = models.CharField(max_length=120, blank=True)
    axe_analytique = models.CharField(max_length=60, blank=True)


class Poste(Referentiel):
    pass


class CategorieProfessionnelle(models.Model):
    GROUPES = [("I", "I"), ("II", "II"), ("III", "III"), ("IV", "IV"), ("V", "V")]
    code = models.CharField(max_length=10, unique=True)
    groupe_preavis = models.CharField(max_length=3, choices=GROUPES)
    college = models.CharField(max_length=20, choices=College.choices)
    duree_essai_max_mois = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["groupe_preavis", "code"]
        verbose_name = "catégorie professionnelle"

    def __str__(self):
        return f"{self.code} (groupe {self.groupe_preavis})"


class Banque(Referentiel):
    code_banque = models.CharField(max_length=5, blank=True)


class OSIE(Referentiel):
    """Organisme sanitaire inter-entreprises (OSTIE, OMSI, ...)."""

    taux_salarial = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("1.00"))
    taux_patronal = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("5.00"))
    history = HistoricalRecords()

    class Meta(Referentiel.Meta):
        verbose_name = "OSIE"


class Parametre(models.Model):
    """Paramètre réglementaire daté (SME, taux CNaPS, plafonds...).

    La valeur applicable à une date est celle dont la date d'effet est la plus
    récente sans dépasser cette date : un changement de législation se saisit
    sans modifier le code et sans réécrire le passé.
    """

    code = models.CharField(max_length=50)
    libelle = models.CharField(max_length=200)
    valeur = models.DecimalField(max_digits=16, decimal_places=4)
    date_effet = models.DateField()
    source = models.CharField(max_length=255, blank=True, help_text="Texte de référence (décret, loi de finances)")
    history = HistoricalRecords()

    class Meta:
        unique_together = [("code", "date_effet")]
        ordering = ["code", "-date_effet"]

    def __str__(self):
        return f"{self.code} = {self.valeur} au {self.date_effet:%d/%m/%Y}"

    @classmethod
    def valeur_au(cls, code, jour=None):
        jour = jour or date.today()
        p = cls.objects.filter(code=code, date_effet__lte=jour).order_by("-date_effet").first()
        if p is None:
            raise ValidationError(f"Paramètre « {code} » non défini au {jour:%d/%m/%Y}.")
        return p.valeur


class TrancheIRSA(models.Model):
    """Barème IRSA mensuel, daté par loi de finances."""

    date_effet = models.DateField()
    borne_inferieure = models.DecimalField(max_digits=14, decimal_places=2)
    borne_superieure = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    taux = models.DecimalField(max_digits=5, decimal_places=2)
    history = HistoricalRecords()

    class Meta:
        ordering = ["date_effet", "borne_inferieure"]
        verbose_name = "tranche IRSA"

    def __str__(self):
        sup = f"{self.borne_superieure:,.0f}" if self.borne_superieure else "+"
        return f"{self.borne_inferieure:,.0f} – {sup} : {self.taux} %"


class JourFerie(models.Model):
    date = models.DateField(unique=True)
    libelle = models.CharField(max_length=100)

    class Meta:
        ordering = ["date"]

    def __str__(self):
        return f"{self.date:%d/%m/%Y} {self.libelle}"


# --- Habilitations ------------------------------------------------------------
class Profil(models.Model):
    """Profil d'habilitation : périmètre (sociétés, collèges) + droits par menu."""

    nom = models.CharField(max_length=100, unique=True)
    est_administrateur = models.BooleanField(
        default=False, help_text="Accès à toutes les sociétés, tous les menus et au paramétrage."
    )
    societes = models.ManyToManyField(Societe, blank=True)
    colleges = models.JSONField(default=list, blank=True, help_text="Liste de codes collège ; vide = aucun")
    history = HistoricalRecords()

    def __str__(self):
        return self.nom


class DroitMenu(models.Model):
    LECTURE = "R"
    ECRITURE = "RW"
    NIVEAUX = [(LECTURE, "Lecture seule"), (ECRITURE, "Lecture et écriture")]
    profil = models.ForeignKey(Profil, on_delete=models.CASCADE, related_name="droits")
    menu = models.CharField(max_length=30, choices=Menu.choices)
    niveau = models.CharField(max_length=2, choices=NIVEAUX, default=LECTURE)

    class Meta:
        unique_together = [("profil", "menu")]


class Utilisateur(models.Model):
    """Rattache un compte (AD ou local) à un profil et à son matricule."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="habilitation")
    profil = models.ForeignKey(Profil, on_delete=models.PROTECT, null=True, blank=True)
    matricule = models.CharField(max_length=20, blank=True)
    history = HistoricalRecords()

    def __str__(self):
        return f"{self.user} → {self.profil}"


class JournalAcces(models.Model):
    """Journal de sécurité : connexions, échecs, exports, téléchargements, actions sensibles."""

    horodatage = models.DateTimeField(auto_now_add=True, db_index=True)
    utilisateur = models.CharField(max_length=150)
    action = models.CharField(max_length=60)
    objet = models.CharField(max_length=255, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-horodatage"]
        verbose_name = "entrée du journal d'accès"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Le journal d'accès est en ajout seul.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Le journal d'accès ne peut pas être supprimé.")
