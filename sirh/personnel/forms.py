from django import forms
from django.forms import inlineformset_factory

from core.models import Affectation, Societe

from .models import (
    Collaborateur, CompteBancaire, ContactUrgence, Contrat, DemandeMateriel, DocumentCollaborateur, Enfant,
    Evaluation, Sanction,
)

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class StyledMixin:
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in self.fields.values():
            w = f.widget
            if isinstance(w, forms.DateInput):
                w.input_type = "date"
                w.format = "%Y-%m-%d"
            css = "form-check-input" if isinstance(w, forms.CheckboxInput) else (
                "form-select" if isinstance(w, forms.Select) else "form-control")
            w.attrs.setdefault("class", css)


class CollaborateurForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Collaborateur
        exclude = ["actif"]
        widgets = {k: DATE for k in ["date_obtention", "date_expiration", "date_naissance", "date_controle", "date_entree_groupe"]}
        widgets["observation_aptitude"] = forms.Textarea(attrs={"rows": 2})

    SECTIONS = [
        ("Informations générales", ["photo", "civilite", "nom", "prenoms", "telephone", "telephone2", "email_perso",
                                    "email_pro", "pays_origine", "nationalite", "expatrie", "doc_identite",
                                    "numero_document", "date_obtention", "lieu_obtention", "date_expiration",
                                    "date_naissance", "lieu_naissance", "adresse_lot", "quartier", "region", "district",
                                    "ville", "commune", "code_postal", "aptitude", "observation_aptitude",
                                    "date_controle", "decision_controle", "numero_cnaps", "date_entree_groupe"]),
        ("Situation familiale", ["situation_matrimoniale", "nom_conjoint", "nom_pere", "nom_mere"]),
        ("Mode de règlement", ["telephone_mobile_banking", "operateur_mobile"]),
    ]

    def sections(self):
        return [(titre, [self[n] for n in noms]) for titre, noms in self.SECTIONS]


class EnfantForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Enfant
        fields = ["nom_prenoms", "date_naissance", "sexe"]
        widgets = {"date_naissance": DATE}


class ContactForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = ContactUrgence
        fields = ["nom", "prenoms", "adresse", "telephone", "telephone2"]


EnfantFormSet = inlineformset_factory(Collaborateur, Enfant, form=EnfantForm, extra=1, can_delete=True)
ContactFormSet = inlineformset_factory(Collaborateur, ContactUrgence, form=ContactForm, extra=2, can_delete=True,
                                       min_num=ContactUrgence.MINIMUM, validate_min=True)


class CompteForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = CompteBancaire
        fields = ["banque", "code_banque", "code_guichet", "numero_compte", "ordre", "pourcentage", "montant_fixe"]
        widgets = {"numero_compte": forms.TextInput(attrs={"autocomplete": "off"})}


CompteFormSet = inlineformset_factory(Collaborateur, CompteBancaire, form=CompteForm, extra=1, can_delete=True)


class RechercheCollaborateurForm(StyledMixin, forms.Form):
    matricule = forms.CharField(required=False)
    nom = forms.CharField(required=False)
    prenoms = forms.CharField(required=False)
    societe = forms.ModelChoiceField(Societe.objects.none(), required=False)
    numero_contrat = forms.CharField(required=False)
    actif = forms.ChoiceField(choices=[("", "Tous"), ("1", "Actifs"), ("0", "Inactifs")], required=False)

    def __init__(self, *a, societes=None, **kw):
        super().__init__(*a, **kw)
        if societes is not None:
            self.fields["societe"].queryset = societes


class ContratForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Contrat
        exclude = ["collaborateur", "nb_renouvellements"]
        widgets = {k: DATE for k in ["date_debut", "date_fin", "essai_debut", "essai_fin", "essai_renouvellement_fin"]}

    SECTIONS = [
        ("Informations générales", ["societe", "poste", "categorie", "indice", "type_contrat", "zone_travail",
                                    "date_debut", "date_fin", "motif_embauche", "statut", "motif_cloture",
                                    "piece_maintien_droit"]),
        ("Période d'essai", ["periode_essai", "essai_statut", "essai_debut", "essai_fin", "essai_renouvellement_fin"]),
        ("Rémunération", ["salaire_base", "temps_plein", "proportion_temps", "osie"]),
        ("Absences", ["type_decompte", "jours_acquis_mois", "solde_initial_conges"]),
        ("Affectation et analytique", ["affectation", "superieur"]),
        ("Mode de règlement", ["mode_reglement"]),
    ]

    def __init__(self, *a, societes=None, collaborateur=None, **kw):
        super().__init__(*a, **kw)
        if societes is not None:
            self.fields["societe"].queryset = societes
            self.fields["affectation"].queryset = Affectation.objects.filter(societe__in=societes)
        self.fields["superieur"].queryset = Collaborateur.objects.filter(actif=True)
        self.fields["superieur"].required = False
        self.collaborateur = collaborateur
        if collaborateur is not None:
            self.instance.collaborateur = collaborateur

    def clean(self):
        data = super().clean()
        aff, soc = data.get("affectation"), data.get("societe")
        if aff and soc and aff.societe_id != soc.pk:
            self.add_error("affectation", "L'affectation n'appartient pas à la société choisie.")
        mode = data.get("mode_reglement")
        col = self.collaborateur or self.instance.collaborateur
        if mode == Contrat.ModeReglement.MOBILE and not col.telephone_mobile_banking:
            self.add_error("mode_reglement", "Renseigner d'abord le numéro de mobile banking du collaborateur.")
        if mode == Contrat.ModeReglement.VIREMENT and not col.comptes.exists():
            self.add_error("mode_reglement", "Renseigner d'abord un compte bancaire (RIB) pour le collaborateur.")
        return data

    def sections(self):
        return [(t, [self[n] for n in noms]) for t, noms in self.SECTIONS]


class RenouvellementForm(StyledMixin, forms.Form):
    date_debut = forms.DateField(widget=DATE)
    date_fin = forms.DateField(widget=DATE)


class DocumentForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = DocumentCollaborateur
        fields = ["type_document", "fichier", "libelle"]


class SanctionForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Sanction
        exclude = ["collaborateur"]
        widgets = {k: DATE for k in ["date_demex", "date_sanction", "mise_a_pied_debut", "mise_a_pied_fin"]}


class EvaluationForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Evaluation
        exclude = ["contrat"]
        widgets = {"periode": DATE}


class DemandeMaterielForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = DemandeMateriel
        exclude = ["collaborateur"]
        widgets = {"autres": forms.Textarea(attrs={"rows": 2})}
