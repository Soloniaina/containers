"""Administration du personnel : collaborateurs, contrats et dispositions annexes."""
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction
from simple_history.models import HistoricalRecords

from core.fields import EncryptedCharField
from core.models import (
    OSIE, Affectation, Banque, CategorieProfessionnelle, College, Parametre, Poste, Societe,
    SecteurActivite,
)
from core.validators import valider_fichier

AGE_RETRAITE_DEFAUT = 60
tel_validator = RegexValidator(r"^\+?\d{6,13}$", "Numéro de téléphone invalide (13 caractères max).")


def ajouter_annees(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 février
        return d.replace(year=d.year + n, day=28)


def age_au(naissance, jour=None):
    jour = jour or date.today()
    return jour.year - naissance.year - ((jour.month, jour.day) < (naissance.month, naissance.day))


class Compteur(models.Model):
    """Séquences sans trou pour matricules et numéros de contrat (verrou ligne)."""

    nom = models.CharField(max_length=30, primary_key=True)
    valeur = models.PositiveBigIntegerField(default=0)

    @classmethod
    def suivant(cls, nom, depart):
        with transaction.atomic():
            c, _ = cls.objects.select_for_update().get_or_create(nom=nom, defaults={"valeur": depart - 1})
            c.valeur += 1
            c.save(update_fields=["valeur"])
            return c.valeur


class Collaborateur(models.Model):
    class Civilite(models.TextChoices):
        M = "M", "Monsieur"
        MME = "MME", "Madame"
        MLLE = "MLLE", "Mademoiselle"

    class DocIdentite(models.TextChoices):
        CIN = "CIN", "CIN"
        PASSEPORT = "PASSEPORT", "Passeport"
        RESIDENT = "RESIDENT", "Carte de résident"

    class Aptitude(models.TextChoices):
        APTE = "APTE", "Apte"
        A_CONFIRMER = "A_CONFIRMER", "Aptitude à confirmer"
        INAPTE = "INAPTE", "Inapte"

    class SituationMatrimoniale(models.TextChoices):
        CELIBATAIRE = "CELIBATAIRE", "Célibataire"
        MARIE = "MARIE", "Marié(e)"
        DIVORCE = "DIVORCE", "Divorcé(e)"
        VEUF = "VEUF", "Veuf(ve)"
        UNION_LIBRE = "UNION_LIBRE", "Union libre"

    matricule = models.CharField(max_length=10, unique=True, editable=False)
    actif = models.BooleanField(default=True)
    # Informations générales
    photo = models.ImageField(upload_to="photos/", blank=True, validators=[valider_fichier])
    civilite = models.CharField(max_length=5, choices=Civilite.choices)
    nom = models.CharField(max_length=100)
    prenoms = models.CharField(max_length=150)
    telephone = models.CharField(max_length=13, blank=True, validators=[tel_validator])
    telephone2 = models.CharField(max_length=13, blank=True, validators=[tel_validator])
    email_perso = models.EmailField(blank=True)
    email_pro = models.EmailField(blank=True)
    pays_origine = models.CharField(max_length=60, default="Madagascar")
    nationalite = models.CharField(max_length=60, default="Malagasy")
    expatrie = models.BooleanField(default=False)
    doc_identite = models.CharField(max_length=10, choices=DocIdentite.choices)
    numero_document = EncryptedCharField(help_text="Chiffré au repos")
    date_obtention = models.DateField(null=True, blank=True)
    lieu_obtention = models.CharField(max_length=100)
    date_expiration = models.DateField(null=True, blank=True)
    date_naissance = models.DateField()
    lieu_naissance = models.CharField(max_length=100)
    adresse_lot = models.CharField(max_length=150)
    quartier = models.CharField(max_length=100)
    region = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    ville = models.CharField(max_length=100)
    commune = models.CharField(max_length=100)
    code_postal = models.CharField(max_length=3, validators=[RegexValidator(r"^\d{3}$", "3 chiffres")])
    aptitude = models.CharField(max_length=12, choices=Aptitude.choices, blank=True)
    observation_aptitude = models.TextField(blank=True)
    date_controle = models.DateField(null=True, blank=True)
    decision_controle = models.CharField(max_length=12, choices=Aptitude.choices, blank=True)
    numero_cnaps = models.CharField(max_length=20, blank=True)
    date_entree_groupe = models.DateField()
    # Situation familiale
    situation_matrimoniale = models.CharField(max_length=12, choices=SituationMatrimoniale.choices, blank=True)
    nom_conjoint = models.CharField(max_length=150, blank=True)
    nom_pere = models.CharField(max_length=150, blank=True)
    nom_mere = models.CharField(max_length=150)
    # Mode de règlement (coordonnées ; le choix du canal est fait dans le contrat)
    telephone_mobile_banking = models.CharField(max_length=13, blank=True, validators=[tel_validator])
    operateur_mobile = models.CharField(
        max_length=15, blank=True, choices=[("AIRTEL", "Airtel Money"), ("MVOLA", "MVola"), ("ORANGE", "Orange Money")]
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords(excluded_fields=["numero_document"])

    class Meta:
        ordering = ["nom", "prenoms"]
        permissions = [("exporter_donnees", "Peut exporter des données nominatives")]

    def __str__(self):
        return f"{self.matricule} - {self.nom} {self.prenoms}"

    @property
    def nom_complet(self):
        return f"{self.nom} {self.prenoms}"

    @property
    def sexe(self):
        return "M" if self.civilite == self.Civilite.M else "F"

    @property
    def date_retraite(self):
        age = AGE_RETRAITE_DEFAUT
        try:
            age = int(Parametre.valeur_au("AGE_RETRAITE"))
        except ValidationError:
            pass
        return ajouter_annees(self.date_naissance, age) if self.date_naissance else None

    @property
    def nb_enfants_a_charge(self):
        return sum(1 for e in self.enfants.all() if e.a_charge)

    def contrat_valide(self, jour=None):
        jour = jour or date.today()
        return (
            self.contrats.filter(statut=Contrat.Statut.VALIDE, date_debut__lte=jour)
            .filter(models.Q(date_fin__isnull=True) | models.Q(date_fin__gte=jour))
            .order_by("-date_debut")
            .first()
        )

    def documents_manquants(self):
        presents = set(self.documents.values_list("type_document", flat=True))
        requis = [DocumentCollaborateur.Type.PHOTO, DocumentCollaborateur.Type.IDENTITE,
                  DocumentCollaborateur.Type.RESIDENCE, DocumentCollaborateur.Type.CASIER]
        if self.situation_matrimoniale == self.SituationMatrimoniale.MARIE or self.enfants.exists():
            requis.append(DocumentCollaborateur.Type.LIVRET_FAMILLE)
        manquants = [t for t in requis if t not in presents and not (t == "PHOTO" and self.photo)]
        return [DocumentCollaborateur.Type(t).label for t in manquants]

    def clean(self):
        err = {}
        if not self.date_obtention and not self.date_expiration:
            err["date_obtention"] = "La date d'obtention ou la date d'expiration est obligatoire."
        if self.aptitude in (self.Aptitude.INAPTE, self.Aptitude.A_CONFIRMER) and not self.observation_aptitude:
            err["observation_aptitude"] = "Observation obligatoire si inapte ou aptitude à confirmer."
        if self.situation_matrimoniale == self.SituationMatrimoniale.MARIE and not self.nom_conjoint:
            err["nom_conjoint"] = "Nom du conjoint obligatoire pour un(e) marié(e)."
        if self.date_naissance and self.date_naissance > date.today():
            err["date_naissance"] = "Date de naissance dans le futur."
        if err:
            raise ValidationError(err)

    def save(self, *args, **kwargs):
        if not self.matricule:
            self.matricule = str(Compteur.suivant("matricule", 10001))
        super().save(*args, **kwargs)


class Enfant(models.Model):
    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="enfants")
    nom_prenoms = models.CharField(max_length=200)
    date_naissance = models.DateField()
    sexe = models.CharField(max_length=1, choices=[("M", "Masculin"), ("F", "Féminin")])
    history = HistoricalRecords()

    AGE_LIMITE = 21

    @property
    def age(self):
        return age_au(self.date_naissance)

    @property
    def a_charge(self):
        return self.age < self.AGE_LIMITE

    def __str__(self):
        return self.nom_prenoms


class ContactUrgence(models.Model):
    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="contacts_urgence")
    nom = models.CharField(max_length=100)
    prenoms = models.CharField(max_length=150)
    adresse = models.CharField(max_length=200, blank=True)
    telephone = models.CharField(max_length=13, validators=[tel_validator])
    telephone2 = models.CharField(max_length=13, blank=True, validators=[tel_validator])
    history = HistoricalRecords()

    MINIMUM = 2


class CompteBancaire(models.Model):
    """RIB d'un collaborateur, avec règle de répartition du net entre plusieurs comptes."""

    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="comptes")
    banque = models.ForeignKey(Banque, on_delete=models.PROTECT)
    code_banque = models.CharField(max_length=5, validators=[RegexValidator(r"^\d{5}$", "5 chiffres")])
    code_guichet = models.CharField(max_length=5, validators=[RegexValidator(r"^\d{5}$", "5 chiffres")])
    numero_compte = EncryptedCharField()
    cle_rib = models.CharField(max_length=2, editable=False)
    ordre = models.PositiveSmallIntegerField(default=1)
    pourcentage = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    montant_fixe = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    history = HistoricalRecords(excluded_fields=["numero_compte"])

    class Meta:
        ordering = ["ordre"]

    @staticmethod
    def calculer_cle(code_banque, code_guichet, numero):
        """Clé RIB : 97 - ((89*banque + 15*guichet + 3*compte) mod 97)."""
        trad = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "12345678912345678923456789")
        n = int(str(numero).upper().translate(trad))
        return f"{97 - ((89 * int(code_banque) + 15 * int(code_guichet) + 3 * n) % 97):02d}"

    def clean(self):
        if not str(self.numero_compte or "").isalnum() or len(str(self.numero_compte)) != 11:
            raise ValidationError({"numero_compte": "Le numéro de compte doit comporter 11 caractères alphanumériques."})
        if self.pourcentage is not None and self.montant_fixe is not None:
            raise ValidationError("Indiquer soit un pourcentage, soit un montant fixe, pas les deux.")

    def save(self, *args, **kwargs):
        self.cle_rib = self.calculer_cle(self.code_banque, self.code_guichet, self.numero_compte)
        super().save(*args, **kwargs)

    @property
    def rib_masque(self):
        num = str(self.numero_compte)
        return f"{self.code_banque} {self.code_guichet} *******{num[-4:]} {self.cle_rib}"


class Sanction(models.Model):
    class Type(models.TextChoices):
        REPONSE_SATISFAISANTE = "REPONSE_SATISFAISANTE", "Réponse satisfaisante"
        RAPPEL_VERBAL = "RAPPEL_VERBAL", "Rappel à l'ordre verbal"
        AVERTISSEMENT_ORAL = "AVERTISSEMENT_ORAL", "Avertissement oral"
        AVERTISSEMENT_ECRIT = "AVERTISSEMENT_ECRIT", "Avertissement écrit"
        BLAME = "BLAME", "Blâme"
        MISE_A_PIED = "MISE_A_PIED", "Mise à pied"
        LICENCIEMENT_PREAVIS = "LICENCIEMENT_PREAVIS", "Licenciement avec préavis"
        LICENCIEMENT_SANS_PREAVIS = "LICENCIEMENT_SANS_PREAVIS", "Licenciement sans préavis"
        RUPTURE_CONVENTIONNELLE = "RUPTURE_CONVENTIONNELLE", "Rupture conventionnelle"
        AUTRE = "AUTRE", "Autre"

    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="sanctions")
    date_demex = models.DateField("date de demande d'explication")
    date_sanction = models.DateField()
    sanction = models.CharField(max_length=30, choices=Type.choices)
    precision_autre = models.CharField(max_length=200, blank=True)
    motif = models.TextField(blank=True)
    piece = models.FileField(upload_to="sanctions/%Y/", validators=[valider_fichier])
    mise_a_pied_debut = models.DateField(null=True, blank=True)
    mise_a_pied_fin = models.DateField(null=True, blank=True)
    history = HistoricalRecords()

    @property
    def duree_mise_a_pied(self):
        if self.mise_a_pied_debut and self.mise_a_pied_fin:
            return (self.mise_a_pied_fin - self.mise_a_pied_debut).days + 1
        return None

    def clean(self):
        if self.sanction == self.Type.AUTRE and not self.precision_autre:
            raise ValidationError({"precision_autre": "Préciser la sanction."})
        if self.sanction == self.Type.MISE_A_PIED:
            if not (self.mise_a_pied_debut and self.mise_a_pied_fin):
                raise ValidationError("Dates de début et de fin obligatoires pour une mise à pied.")
            if self.mise_a_pied_fin < self.mise_a_pied_debut:
                raise ValidationError("La fin de mise à pied précède le début.")


class DocumentCollaborateur(models.Model):
    class Type(models.TextChoices):
        PHOTO = "PHOTO", "Photo d'identité"
        IDENTITE = "IDENTITE", "Document d'identité"
        RESIDENCE = "RESIDENCE", "Certificat de résidence"
        CASIER = "CASIER", "Casier judiciaire"
        LIVRET_FAMILLE = "LIVRET_FAMILLE", "Livret de famille"
        ACTE_NAISSANCE = "ACTE_NAISSANCE", "Acte de naissance enfant"
        MAINTIEN_DROIT = "MAINTIEN_DROIT", "Pièce de maintien de droit"
        AUTRE = "AUTRE", "Autre"

    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="documents")
    type_document = models.CharField(max_length=20, choices=Type.choices)
    fichier = models.FileField(upload_to="dossiers/%Y/", validators=[valider_fichier])
    libelle = models.CharField(max_length=200, blank=True)
    ajoute_le = models.DateTimeField(auto_now_add=True)
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    history = HistoricalRecords()


# --- Contrats -----------------------------------------------------------------
class Contrat(models.Model):
    class Type(models.TextChoices):
        CDI = "CDI", "CDI"
        CDD = "CDD", "CDD"
        STAGE = "STAGE", "Convention de stage"
        SAISONNIER = "SAISONNIER", "Saisonnier"

    class Statut(models.TextChoices):
        PROPOSITION = "PROPOSITION", "En proposition"
        VALIDE = "VALIDE", "Valide"
        CLOTURE = "CLOTURE", "Clôturé"

    class MotifEmbauche(models.TextChoices):
        NOUVELLE = "NOUVELLE", "Nouvelle embauche"
        TRANSFERT = "TRANSFERT", "Transfert"
        MOBILITE = "MOBILITE", "Mobilité interne"

    class Decompte(models.TextChoices):
        JOUR = "JOUR", "JOUR (jours ouvrables, hors week-end)"
        QUART = "QUART", "QUART (week-end compris)"

    class ModeReglement(models.TextChoices):
        VIREMENT = "VIREMENT", "Virement bancaire"
        MOBILE = "MOBILE", "Mobile banking"
        ESPECE = "ESPECE", "Espèces"
        CHEQUE = "CHEQUE", "Chèque"
        VIREMENT_INTERNE = "VIREMENT_INTERNE", "Virement interne (non payé)"

    DUREE_MAX_CDD_JOURS = 2 * 365
    MAX_RENOUVELLEMENTS = {Type.CDD: 2, Type.STAGE: 1}
    COUPURE_MIN_CDD_JOURS = 32

    numero = models.CharField(max_length=12, unique=True, editable=False)
    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.PROTECT, related_name="contrats")
    societe = models.ForeignKey(Societe, on_delete=models.PROTECT)
    poste = models.ForeignKey(Poste, on_delete=models.PROTECT)
    categorie = models.ForeignKey(CategorieProfessionnelle, on_delete=models.PROTECT)
    college = models.CharField(max_length=20, choices=College.choices, editable=False)
    indice = models.CharField(max_length=20, blank=True)
    type_contrat = models.CharField(max_length=12, choices=Type.choices)
    zone_travail = models.CharField(max_length=100)
    date_debut = models.DateField()
    date_fin = models.DateField(null=True, blank=True)
    date_entree_societe = models.DateField(editable=False)
    motif_embauche = models.CharField(max_length=12, choices=MotifEmbauche.choices)
    statut = models.CharField(max_length=12, choices=Statut.choices, default=Statut.VALIDE)
    motif_cloture = models.CharField(max_length=255, blank=True)
    nb_renouvellements = models.PositiveSmallIntegerField(default=0, editable=False)
    piece_maintien_droit = models.FileField(upload_to="maintien/", blank=True, validators=[valider_fichier])
    # Période d'essai
    periode_essai = models.BooleanField(default=True)
    essai_statut = models.CharField(
        max_length=15, blank=True, default="EN_COURS",
        choices=[("EN_COURS", "En cours"), ("RENOUVELEE", "Renouvelée"), ("CONCLUANTE", "Concluante"),
                 ("NON_CONCLUANTE", "Non concluante"), ("ARRETEE", "Arrêtée")],
    )
    essai_debut = models.DateField(null=True, blank=True)
    essai_fin = models.DateField(null=True, blank=True)
    essai_renouvellement_fin = models.DateField(null=True, blank=True)
    # Absences
    type_decompte = models.CharField(max_length=5, choices=Decompte.choices, default=Decompte.JOUR)
    jours_acquis_mois = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("2.5"))
    solde_initial_conges = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    # Affectation / analytique / organigramme
    affectation = models.ForeignKey(Affectation, on_delete=models.PROTECT)
    superieur = models.ForeignKey(Collaborateur, null=True, blank=True, on_delete=models.SET_NULL, related_name="subordonnes")
    # Rémunération
    salaire_base = models.DecimalField(max_digits=14, decimal_places=2)
    temps_plein = models.BooleanField(default=True)
    proportion_temps = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("100"))
    osie = models.ForeignKey(OSIE, on_delete=models.PROTECT)
    mode_reglement = models.CharField(max_length=20, choices=ModeReglement.choices)

    cree_le = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-date_debut"]

    def __str__(self):
        return f"{self.numero} ({self.get_type_contrat_display()} {self.collaborateur.nom_complet})"

    @property
    def secteur(self):
        return self.societe.secteur

    @property
    def duree_legale_mensuelle(self):
        return Decimal("200") if self.secteur == SecteurActivite.AGRICOLE else Decimal("173.33")

    @property
    def salaire_base_recalcule(self):
        if self.temps_plein:
            return self.salaire_base
        return (self.salaire_base * self.proportion_temps / 100).quantize(Decimal("1"))

    @property
    def axe_analytique(self):
        return self.affectation.axe_analytique

    @property
    def fin_essai_effective(self):
        return self.essai_renouvellement_fin or self.essai_fin

    def anciennete_mois(self, jour=None):
        jour = jour or date.today()
        d = self.date_entree_societe or self.date_debut
        return (jour.year - d.year) * 12 + jour.month - d.month - (1 if jour.day < d.day else 0)

    # --- Règles de gestion du cahier des charges --------------------------------
    def clean(self):
        err = {}
        if self.categorie_id:
            self.college = self._college_depuis_categorie()
        if self.type_contrat in (self.Type.CDD, self.Type.STAGE) and not self.date_fin:
            err["date_fin"] = "Date de fin obligatoire pour un CDD ou une convention de stage."
        if self.date_fin and self.date_debut and self.date_fin < self.date_debut:
            err["date_fin"] = "La date de fin précède la date de début."
        if self.type_contrat == self.Type.CDD and self.date_fin and self.date_debut:
            if (self.date_fin - self.date_debut).days > self.DUREE_MAX_CDD_JOURS:
                err["date_fin"] = "Un CDD ne peut excéder 2 ans."
        if self.statut == self.Statut.CLOTURE and not self.motif_cloture:
            err["motif_cloture"] = "Le motif de clôture est obligatoire."
        # Salaire >= SME
        if self.salaire_base is not None and self.societe_id and self.date_debut:
            code = "SME_AGRICOLE" if self.secteur == SecteurActivite.AGRICOLE else "SME_NON_AGRICOLE"
            try:
                sme = Parametre.valeur_au(code, self.date_debut)
                if self.salaire_base < sme:
                    err["salaire_base"] = f"Salaire inférieur au SME en vigueur ({sme:,.0f} Ar)."
            except ValidationError:
                pass
        if not self.temps_plein and not (0 < self.proportion_temps < 100):
            err["proportion_temps"] = "Proportion de temps de travail obligatoire (entre 0 et 100 %) pour un mi-temps."
        # Période d'essai
        if self.periode_essai:
            if not self.essai_debut:
                err["essai_debut"] = "Date de début de période d'essai obligatoire."
            elif self.essai_fin and self.categorie_id:
                fin = self.fin_essai_effective
                max_mois = self.categorie.duree_essai_max_mois
                if fin > ajouter_mois(self.essai_debut, max_mois) - timedelta(days=1):
                    err["essai_fin"] = (f"Durée d'essai (renouvellement compris) supérieure au maximum "
                                        f"de {max_mois} mois pour la catégorie {self.categorie.code}.")
        # Retraite : le contrat s'arrête à la date de retraite, sauf pièce de maintien de droit
        retraite = self.collaborateur.date_retraite if self.collaborateur_id else None
        if retraite and self.date_debut and self.date_debut <= retraite and not self.piece_maintien_droit:
            if self.date_fin is None or self.date_fin > retraite:
                if self.pk is None and self.date_fin is None:
                    self.date_fin = retraite  # préremplie à la création
                else:
                    err["date_fin"] = "Prolonger au-delà de la retraite exige une pièce de maintien de droit."
        # Nouveau CDD trop proche d'un précédent (< 32 jours) = renouvellement
        if self.pk is None and self.type_contrat == self.Type.CDD and self.collaborateur_id and self.date_debut:
            prec = (Contrat.objects.filter(collaborateur_id=self.collaborateur_id, type_contrat=self.Type.CDD,
                                           date_fin__isnull=False, date_fin__lt=self.date_debut)
                    .order_by("-date_fin").first())
            if prec and (self.date_debut - prec.date_fin).days < self.COUPURE_MIN_CDD_JOURS:
                err["date_debut"] = (f"Moins de {self.COUPURE_MIN_CDD_JOURS} jours depuis le CDD {prec.numero} : "
                                     f"il s'agit d'un renouvellement (ou d'un passage en CDI) de ce contrat.")
        if err:
            raise ValidationError(err)

    def _college_depuis_categorie(self):
        c = self.categorie.college
        if self.type_contrat == self.Type.STAGE:
            return College.STAGIAIRE
        if self.type_contrat == self.Type.SAISONNIER and self.categorie.groupe_preavis in ("I", "II", "III"):
            return College.SAISONNIER
        return c

    def contrats_chevauchants(self):
        """Alerte (et non contrôle) : autres contrats valides sur la même période dans le Groupe."""
        qs = Contrat.objects.filter(collaborateur_id=self.collaborateur_id, statut=self.Statut.VALIDE).exclude(pk=self.pk)
        fin = self.date_fin or date.max
        return [c for c in qs if c.date_debut <= fin and (c.date_fin or date.max) >= self.date_debut]

    def renouveler(self, debut, fin):
        max_r = self.MAX_RENOUVELLEMENTS.get(self.type_contrat)
        if max_r is None:
            raise ValidationError("Seuls les CDD et conventions de stage se renouvellent.")
        if self.nb_renouvellements >= max_r:
            raise ValidationError(f"Nombre maximal de renouvellements atteint ({max_r}).")
        if fin <= debut:
            raise ValidationError("La fin du renouvellement doit suivre son début.")
        if self.type_contrat == self.Type.CDD and (fin - self.date_debut).days > self.DUREE_MAX_CDD_JOURS:
            raise ValidationError("Renouvellement compris, un CDD ne peut excéder 2 ans.")
        self.date_fin = fin
        self.nb_renouvellements += 1
        self.save()

    def save(self, *args, **kwargs):
        if self.categorie_id:
            self.college = self._college_depuis_categorie()
        if not self.numero:
            self.numero = str(Compteur.suivant("contrat", 500001))
        if not self.date_entree_societe:
            premier = (Contrat.objects.filter(collaborateur_id=self.collaborateur_id,
                                              societe__societe_mere=self.societe.societe_mere)
                       .exclude(pk=self.pk).order_by("date_debut").first())
            self.date_entree_societe = premier.date_debut if premier else self.date_debut
        if self.periode_essai and self.essai_debut and not self.essai_fin and self.categorie_id:
            self.essai_fin = ajouter_mois(self.essai_debut, self.categorie.duree_essai_max_mois) - timedelta(days=1)
        super().save(*args, **kwargs)


def ajouter_mois(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    import calendar

    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


class Evaluation(models.Model):
    NOTES = [("INSUFFISANT", "Insuffisant"), ("A_AMELIORER", "À améliorer"), ("CONFORME", "Conforme"),
             ("SUPERIEUR", "Supérieur"), ("EXCEPTIONNEL", "Exceptionnel"), ("SPECIAL", "Spécial")]
    contrat = models.ForeignKey(Contrat, on_delete=models.CASCADE, related_name="evaluations")
    periode = models.DateField(help_text="Premier jour du mois évalué")
    evaluation = models.CharField(max_length=15, choices=NOTES)
    taux_prime = models.DecimalField(max_digits=5, decimal_places=2)
    taux_augmentation = models.DecimalField(max_digits=5, decimal_places=2)
    history = HistoricalRecords()


class DemandeMateriel(models.Model):
    collaborateur = models.ForeignKey(Collaborateur, on_delete=models.CASCADE, related_name="demandes_materiel")
    email_pro = models.BooleanField(default=False)
    ordinateur = models.CharField(max_length=10, blank=True, choices=[("FIXE", "Fixe"), ("PORTABLE", "Portable")])
    telephone_flotte = models.BooleanField(default=False)
    autres = models.TextField(blank=True, help_text="Un matériel par ligne")
    envoyee_le = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if not (self.email_pro or self.ordinateur or self.telephone_flotte or self.autres.strip()):
            raise ValidationError("Au moins un matériel doit être demandé.")


LIBELLES = {
    Collaborateur: dict(
        civilite="Civilité", prenoms="Prénoms", telephone="Téléphone", telephone2="Autre téléphone",
        email_perso="E-mail personnel", email_pro="E-mail professionnel", pays_origine="Pays d'origine",
        nationalite="Nationalité", expatrie="Expatrié", doc_identite="Document d'identité",
        numero_document="Numéro du document", date_obtention="Date d'obtention", lieu_obtention="Lieu d'obtention",
        date_expiration="Date d'expiration", date_naissance="Date de naissance", lieu_naissance="Lieu de naissance",
        adresse_lot="Adresse (lot)", region="Région", aptitude="Aptitude du collaborateur",
        observation_aptitude="Observation", date_controle="Date de contrôle", decision_controle="Décision après contrôle",
        numero_cnaps="N° CNaPS", date_entree_groupe="Date d'entrée dans le groupe",
        situation_matrimoniale="Situation matrimoniale", nom_conjoint="Nom du conjoint", nom_pere="Nom du père",
        nom_mere="Nom de la mère", telephone_mobile_banking="Téléphone mobile banking", operateur_mobile="Opérateur mobile",
    ),
    Contrat: dict(
        societe="Société", categorie="Catégorie professionnelle", type_contrat="Type de contrat",
        zone_travail="Zone de travail", date_debut="Date de début du contrat", date_fin="Date de fin du contrat",
        motif_embauche="Motif d'embauche", statut="Statut du contrat", motif_cloture="Motif de clôture",
        piece_maintien_droit="Pièce de maintien de droit", periode_essai="Période d'essai",
        essai_statut="Statut de l'essai", essai_debut="Début de l'essai", essai_fin="Fin de l'essai",
        essai_renouvellement_fin="Fin du renouvellement d'essai", salaire_base="Salaire de base (Ar)",
        temps_plein="Temps plein", proportion_temps="Proportion de temps de travail (%)", osie="OSIE",
        type_decompte="Décompte des absences", jours_acquis_mois="Jours de congé acquis par mois",
        solde_initial_conges="Solde de congés initial (report)", superieur="Supérieur hiérarchique (N+1)",
        mode_reglement="Mode de règlement", date_entree_societe="Date d'entrée dans la société",
    ),
    Enfant: dict(nom_prenoms="Nom et prénoms de l'enfant", date_naissance="Date de naissance", sexe="Sexe"),
    ContactUrgence: dict(prenoms="Prénoms", telephone="Téléphone", telephone2="Autre téléphone"),
    CompteBancaire: dict(code_guichet="Code guichet", numero_compte="N° de compte", pourcentage="Répartition (%)",
                         montant_fixe="Montant fixe (Ar)", cle_rib="Clé RIB"),
    Sanction: dict(date_sanction="Date de sanction", precision_autre="Précision (si autre)",
                   piece="Pièce justificative", mise_a_pied_debut="Début de mise à pied", mise_a_pied_fin="Fin de mise à pied"),
    DocumentCollaborateur: dict(type_document="Type de document", libelle="Libellé"),
    Evaluation: dict(periode="Période", taux_prime="Taux de prime (%)", taux_augmentation="Taux d'augmentation (%)"),
    DemandeMateriel: dict(email_pro="Adresse e-mail professionnelle", telephone_flotte="Téléphone flotte",
                          autres="Autre(s) matériel(s)"),
}
for _modele, _libelles in LIBELLES.items():
    for _champ, _lib in _libelles.items():
        _modele._meta.get_field(_champ).verbose_name = _lib
