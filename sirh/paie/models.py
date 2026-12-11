"""Paie : paramétrage des rubriques, consignes (variables, composants, absences, acomptes,
opérations), périodes de paie et bulletins."""
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from core.models import JourFerie, Societe
from core.validators import valider_fichier
from personnel.models import Contrat


def premier_jour(d):
    return d.replace(day=1)


def dernier_jour(d):
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


class Rubrique(models.Model):
    class Domaine(models.TextChoices):
        BRUT = "BRUT", "Brut"
        COTISATION = "COTISATION", "Cotisation"
        NON_SOUMISE = "NON_SOUMISE", "Non soumise"

    class Sens(models.TextChoices):
        GAIN = "GAIN", "Gain (+)"
        RETENUE = "RETENUE", "Retenue (−)"

    class Mode(models.TextChoices):
        MONTANT = "MONTANT", "Montant saisi"
        NOMBRE_X_TAUX_HORAIRE = "NB_X_TH", "Nombre × taux horaire × (1 + majoration)"
        NOMBRE_X_TAUX_JOURNALIER = "NB_X_TJ", "Nombre × salaire de base / 30"
        POURCENTAGE_BASE = "PCT_BASE", "Pourcentage du salaire de base"
        NOMBRE_X_MONTANT = "NB_X_MT", "Nombre × montant unitaire"

    class Usage(models.TextChoices):
        VARIABLE = "VARIABLE", "Variable de paie"
        COMPOSANT = "COMPOSANT", "Composant contractuel"
        OPERATION = "OPERATION", "Opération / prêt"
        SYSTEME = "SYSTEME", "Calculée par le moteur"

    code = models.CharField(max_length=10, unique=True)
    libelle = models.CharField(max_length=150)
    categorie = models.CharField(max_length=10, help_text="1000, 2000, 6000…")
    domaine = models.CharField(max_length=12, choices=Domaine.choices)
    sens = models.CharField(max_length=8, choices=Sens.choices, default=Sens.GAIN)
    mode_calcul = models.CharField(max_length=10, choices=Mode.choices, default=Mode.MONTANT)
    majoration = models.DecimalField(max_digits=6, decimal_places=2, default=0, help_text="% (ex. 30 pour HS à 130 %)")
    usage = models.CharField(max_length=10, choices=Usage.choices, default=Usage.VARIABLE)
    exonere_irsa = models.BooleanField(default=False)
    est_fixe = models.BooleanField(default=False, help_text="Soumise au prorata des jours travaillés")
    est_heures_sup = models.BooleanField(default=False)
    compte_comptable = models.CharField(max_length=20, blank=True)
    compte_tiers = models.CharField(max_length=20, blank=True)
    compte_equilibre = models.CharField(max_length=20, blank=True)
    emplacement_irsa = models.CharField(max_length=40, blank=True)
    plafond = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    date_effet = models.DateField(default=date(2024, 1, 1))
    ordre = models.PositiveIntegerField(default=100)
    actif = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["ordre", "code"]

    def __str__(self):
        return f"{self.code} - {self.libelle}"


class ElementPaie(models.Model):
    """Variable (ponctuelle, une période), composant contractuel (sur une plage) ou opération
    (montant total remboursé par mensualités)."""

    contrat = models.ForeignKey(Contrat, on_delete=models.PROTECT, related_name="elements_paie")
    rubrique = models.ForeignKey(Rubrique, on_delete=models.PROTECT)
    periode = models.DateField(null=True, blank=True, help_text="Variable : 1er jour du mois de paie")
    date_debut = models.DateField(null=True, blank=True)
    date_fin = models.DateField(null=True, blank=True)
    nombre = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    montant = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    montant_operation = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    commentaire = models.CharField(max_length=255, blank=True)
    saisi_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    history = HistoricalRecords()

    class Meta:
        ordering = ["contrat", "rubrique__ordre"]

    def __str__(self):
        return f"{self.rubrique.code} {self.contrat.numero}"

    def actif_pour(self, mois):
        if self.rubrique.usage == Rubrique.Usage.VARIABLE:
            return self.periode == premier_jour(mois)
        debut, fin = premier_jour(mois), dernier_jour(mois)
        return self.date_debut <= fin and (self.date_fin is None or self.date_fin >= debut)

    def clean(self):
        u = self.rubrique.usage if self.rubrique_id else None
        if self.contrat_id and self.contrat.statut != Contrat.Statut.VALIDE:
            raise ValidationError("Les éléments de paie ne peuvent être saisis que sur un contrat valide.")
        if u == Rubrique.Usage.VARIABLE:
            if not self.periode:
                raise ValidationError({"periode": "Période de paie obligatoire."})
            self.periode = premier_jour(self.periode)
        elif u in (Rubrique.Usage.COMPOSANT, Rubrique.Usage.OPERATION):
            if not self.date_debut:
                raise ValidationError({"date_debut": "Date de début obligatoire."})
            if self.date_fin and self.date_fin < self.date_debut:
                raise ValidationError({"date_fin": "La date de fin précède la date de début."})
            chevauche = ElementPaie.objects.filter(contrat=self.contrat, rubrique=self.rubrique).exclude(pk=self.pk)
            for e in chevauche:
                if e.date_debut <= (self.date_fin or date.max) and (e.date_fin or date.max) >= self.date_debut:
                    raise ValidationError("Double saisie : cette rubrique existe déjà sur la période.")
        if u == Rubrique.Usage.OPERATION:
            if not (self.montant_operation and self.montant):
                raise ValidationError("Montant de l'opération et mensualité obligatoires.")
            base = self.contrat.salaire_base_recalcule
            autres = sum(
                e.montant for e in ElementPaie.objects.filter(
                    contrat=self.contrat, rubrique__usage=Rubrique.Usage.OPERATION).exclude(pk=self.pk)
                if e.date_debut <= (self.date_fin or date.max) and (e.date_fin or date.max) >= self.date_debut
            )
            if autres + self.montant > base / 3:
                raise ValidationError(
                    f"Quotité cessible dépassée : les remboursements ({autres + self.montant:,.0f} Ar) "
                    f"excèdent le tiers du salaire de base ({base / 3:,.0f} Ar)."
                )
        if self.rubrique_id and self.rubrique.mode_calcul == Rubrique.Mode.MONTANT and self.montant is None:
            raise ValidationError({"montant": "Montant obligatoire pour cette rubrique."})
        if self.rubrique_id and self.rubrique.mode_calcul != Rubrique.Mode.MONTANT and self.nombre is None \
                and self.rubrique.mode_calcul != Rubrique.Mode.POURCENTAGE_BASE:
            raise ValidationError({"nombre": "Nombre obligatoire pour cette rubrique."})


class TypeAbsence(models.Model):
    class Indemnisation(models.TextChoices):
        AUCUNE = "AUCUNE", "Aucune"
        ALLOCATION = "ALLOCATION", "Allocation de congé"
        INDEMNITE = "INDEMNITE", "Indemnité (100 % de la retenue)"

    code = models.CharField(max_length=20, unique=True)
    libelle = models.CharField(max_length=150)
    retenue = models.BooleanField(default=True)
    indemnisation = models.CharField(max_length=12, choices=Indemnisation.choices, default=Indemnisation.AUCUNE)
    deduit_conges = models.BooleanField(default=False)
    plafond_jours = models.PositiveIntegerField(null=True, blank=True, help_text="Alerte au-delà (ex. 8 pour mise à pied)")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.libelle}"


class Absence(models.Model):
    DEMI = [("AM", "Matin"), ("PM", "Après-midi")]
    contrat = models.ForeignKey(Contrat, on_delete=models.PROTECT, related_name="absences")
    type_absence = models.ForeignKey(TypeAbsence, on_delete=models.PROTECT)
    motif = models.CharField(max_length=255, blank=True)
    date_debut = models.DateField()
    debut_demi = models.CharField(max_length=2, choices=DEMI, default="AM")
    date_fin = models.DateField()
    fin_demi = models.CharField(max_length=2, choices=DEMI, default="PM")
    interim = models.ForeignKey("personnel.Collaborateur", null=True, blank=True, on_delete=models.SET_NULL)
    piece = models.FileField(upload_to="absences/%Y/", blank=True, validators=[valider_fichier])
    verrouillee = models.BooleanField(default=False, editable=False, help_text="Intégrée dans une paie validée")
    history = HistoricalRecords()

    class Meta:
        ordering = ["-date_debut"]

    def jours_decomptes(self, debut=None, fin=None):
        """Durée décomptée selon le régime du contrat (JOUR : hors week-end ; QUART : week-end compris),
        jours fériés exclus, demi-journées gérées. Optionnellement restreinte à [debut, fin]."""
        d0 = max(self.date_debut, debut) if debut else self.date_debut
        d1 = min(self.date_fin, fin) if fin else self.date_fin
        if d1 < d0:
            return Decimal("0")
        feries = set(JourFerie.objects.filter(date__range=(d0, d1)).values_list("date", flat=True))
        jour_seul = self.contrat.type_decompte == Contrat.Decompte.JOUR
        total = Decimal("0")
        d = d0
        while d <= d1:
            if d not in feries and not (jour_seul and d.weekday() >= 5):
                part = Decimal("1")
                if d == self.date_debut and self.debut_demi == "PM":
                    part -= Decimal("0.5")
                if d == self.date_fin and self.fin_demi == "AM":
                    part -= Decimal("0.5")
                total += max(part, Decimal("0"))
            d += timedelta(days=1)
        return total

    @property
    def duree(self):
        return self.jours_decomptes()

    def clean(self):
        if self.date_fin and self.date_debut and self.date_fin < self.date_debut:
            raise ValidationError({"date_fin": "La date de fin précède la date de début."})
        if self.date_debut == self.date_fin and self.debut_demi == "PM" and self.fin_demi == "AM":
            raise ValidationError("Demi-journées incohérentes.")
        if self.verrouillee:
            raise ValidationError("Absence déjà intégrée dans une paie validée : modification impossible.")
        if self.contrat_id and self.date_debut:
            autres = Absence.objects.filter(contrat=self.contrat, date_debut__lte=self.date_fin,
                                            date_fin__gte=self.date_debut).exclude(pk=self.pk)
            if autres.exists():
                raise ValidationError("Cette absence chevauche une absence déjà saisie.")


class Acompte(models.Model):
    class Type(models.TextChoices):
        ACOMPTE = "ACOMPTE", "Acompte"
        QUINZAINE = "QUINZAINE", "Acompte quinzaine"
        PRIME = "PRIME", "Acompte prime"

    contrat = models.ForeignKey(Contrat, on_delete=models.PROTECT, related_name="acomptes")
    type_acompte = models.CharField(max_length=10, choices=Type.choices)
    periode = models.DateField(help_text="Mois de paie sur lequel il est retenu")
    montant = models.DecimalField(max_digits=14, decimal_places=2)
    systematique = models.BooleanField(default=False)
    paye = models.BooleanField(default=False)
    commentaire = models.CharField(max_length=255, blank=True)
    history = HistoricalRecords()

    def clean(self):
        if self.periode:
            self.periode = premier_jour(self.periode)
        if self.type_acompte == self.Type.QUINZAINE and self.contrat_id and self.montant:
            plafond = self.contrat.salaire_base_recalcule / 2
            if self.montant > plafond:
                raise ValidationError(
                    {"montant": f"Un acompte quinzaine ne peut dépasser 15 jours de travail ({plafond:,.0f} Ar)."})


class PeriodePaie(models.Model):
    class Statut(models.TextChoices):
        OUVERTE = "OUVERTE", "Ouverte"
        CALCULEE = "CALCULEE", "Calculée (bulletins non validés)"
        VALIDEE = "VALIDEE", "Validée"
        CLOTUREE = "CLOTUREE", "Clôturée"

    societe = models.ForeignKey(Societe, on_delete=models.PROTECT)
    mois = models.DateField(help_text="1er jour du mois")
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.OUVERTE)
    calculee_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    calculee_le = models.DateTimeField(null=True, blank=True)
    validee_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    validee_le = models.DateTimeField(null=True, blank=True)
    cloturee_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    cloturee_le = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("societe", "mois")]
        ordering = ["-mois", "societe__code"]

    def __str__(self):
        return f"{self.societe.code} {self.mois:%m/%Y}"

    @property
    def modifiable(self):
        return self.statut in (self.Statut.OUVERTE, self.Statut.CALCULEE)


class Bulletin(models.Model):
    periode = models.ForeignKey(PeriodePaie, on_delete=models.CASCADE, related_name="bulletins")
    contrat = models.ForeignKey(Contrat, on_delete=models.PROTECT, related_name="bulletins")
    jours_travailles = models.DecimalField(max_digits=5, decimal_places=2)
    heures_travaillees = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    heures_sup = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    salaire_base = models.DecimalField(max_digits=14, decimal_places=2)
    brut = models.DecimalField(max_digits=14, decimal_places=2)
    cotisations_salariales = models.DecimalField(max_digits=14, decimal_places=2)
    cotisations_patronales = models.DecimalField(max_digits=14, decimal_places=2)
    base_imposable = models.DecimalField(max_digits=14, decimal_places=2)
    irsa = models.DecimalField(max_digits=14, decimal_places=2)
    non_soumises = models.DecimalField(max_digits=14, decimal_places=2)
    net_a_payer = models.DecimalField(max_digits=14, decimal_places=2)
    cout_total = models.DecimalField(max_digits=14, decimal_places=2)
    etp = models.DecimalField(max_digits=6, decimal_places=3)
    conges_acquis = models.DecimalField(max_digits=5, decimal_places=2)
    conges_pris = models.DecimalField(max_digits=5, decimal_places=2)
    solde_conges = models.DecimalField(max_digits=6, decimal_places=2)
    jours_absence = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    calcule_le = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("periode", "contrat")]
        ordering = ["contrat__collaborateur__nom"]

    @property
    def nom_fichier(self):
        return f"{self.contrat.collaborateur.matricule}_{self.contrat.numero}_{self.periode.mois:%Y%m}"

    @property
    def valide(self):
        return self.periode.statut in (PeriodePaie.Statut.VALIDEE, PeriodePaie.Statut.CLOTUREE)


class LigneBulletin(models.Model):
    bulletin = models.ForeignKey(Bulletin, on_delete=models.CASCADE, related_name="lignes")
    code = models.CharField(max_length=10)
    libelle = models.CharField(max_length=150)
    domaine = models.CharField(max_length=12, choices=Rubrique.Domaine.choices)
    categorie = models.CharField(max_length=10, blank=True)
    nombre = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    base = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    taux_salarial = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    montant_salarial = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    taux_patronal = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)
    montant_patronal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    ordre = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "id"]


for _m, _l in {
    ElementPaie: dict(periode="Période de paie", date_debut="Date de début", date_fin="Date de fin (vide = pas de fin prévue)",
                      montant_operation="Montant total de l'opération"),
    Absence: dict(type_absence="Type d'absence", date_debut="Date de début", debut_demi="Début (matin / après-midi)",
                  date_fin="Date de fin", fin_demi="Fin (matin / après-midi)", interim="Intérim", piece="Pièce jointe"),
    Acompte: dict(type_acompte="Type d'acompte", periode="Période de paiement", montant="Montant octroyé",
                  systematique="Acompte systématique"),
    PeriodePaie: dict(societe="Société", mois="Mois de paie"),
}.items():
    for _c, _lib in _l.items():
        _m._meta.get_field(_c).verbose_name = _lib
