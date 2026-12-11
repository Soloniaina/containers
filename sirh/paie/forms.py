from datetime import date

from django import forms
from django.core.exceptions import ValidationError

from core.models import Societe
from personnel.forms import DATE, StyledMixin
from personnel.models import Collaborateur, Contrat

from .models import Absence, Acompte, ElementPaie, PeriodePaie, Rubrique, TypeAbsence


class MatriculeMixin(forms.Form):
    """Saisie par matricule : le contrat valide du collaborateur est retrouvé automatiquement
    dans le périmètre de l'utilisateur (règle du 24/06/2024)."""

    matricule = forms.CharField(max_length=10)

    def __init__(self, *a, hab=None, **kw):
        self.hab = hab
        super().__init__(*a, **kw)

    def contrat_pour(self, jour):
        mat = self.cleaned_data.get("matricule", "").strip()
        col = Collaborateur.objects.filter(matricule=mat).first()
        if not col:
            raise ValidationError({"matricule": "Matricule inconnu."})
        c = col.contrat_valide(jour)
        if not c or not self.hab.filtrer_contrats(Contrat.objects.filter(pk=c.pk)).exists():
            raise ValidationError({"matricule": "Aucun contrat valide dans votre périmètre à cette date."})
        return c


class ElementForm(StyledMixin, MatriculeMixin, forms.ModelForm):
    class Meta:
        model = ElementPaie
        fields = ["matricule", "rubrique", "periode", "date_debut", "date_fin", "nombre", "montant",
                  "montant_operation", "commentaire"]
        widgets = {"periode": DATE, "date_debut": DATE, "date_fin": DATE}
        labels = {"montant": "Montant (ou mensualité pour une opération)"}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["rubrique"].queryset = Rubrique.objects.filter(actif=True).exclude(usage=Rubrique.Usage.SYSTEME)

    def clean(self):
        data = super().clean()
        jour = data.get("periode") or data.get("date_debut") or date.today()
        if "matricule" in data:
            self.instance.contrat = self.contrat_pour(jour)
        return data


class AbsenceForm(StyledMixin, MatriculeMixin, forms.ModelForm):
    confirmer_plafond = forms.BooleanField(required=False, label="Confirmer le dépassement du plafond")

    class Meta:
        model = Absence
        fields = ["matricule", "type_absence", "motif", "date_debut", "debut_demi", "date_fin", "fin_demi", "piece",
                  "confirmer_plafond"]
        widgets = {"date_debut": DATE, "date_fin": DATE}

    def clean(self):
        data = super().clean()
        if data.get("date_debut") and "matricule" in data:
            self.instance.contrat = self.contrat_pour(data["date_debut"])
            t = data.get("type_absence")
            if t and t.plafond_jours and data.get("date_fin"):
                self.instance.type_absence = t
                self.instance.date_debut, self.instance.date_fin = data["date_debut"], data["date_fin"]
                if self.instance.jours_decomptes() > t.plafond_jours and not data.get("confirmer_plafond"):
                    raise ValidationError(f"{t.libelle} plafonnée à {t.plafond_jours} jours : cocher la confirmation "
                                          f"pour poursuivre au-delà, ou ajuster la durée.")
        return data


class AcompteForm(StyledMixin, MatriculeMixin, forms.ModelForm):
    class Meta:
        model = Acompte
        fields = ["matricule", "type_acompte", "periode", "montant", "systematique", "commentaire"]
        widgets = {"periode": DATE}

    def clean(self):
        data = super().clean()
        if data.get("periode") and "matricule" in data:
            self.instance.contrat = self.contrat_pour(data["periode"])
        return data


class ImportVariablesForm(StyledMixin, forms.Form):
    fichier = forms.FileField(help_text="CSV séparé par « ; » : matricule;code_rubrique;periode(AAAA-MM);nombre;montant")


class PeriodeForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = PeriodePaie
        fields = ["societe", "mois"]
        widgets = {"mois": DATE}

    def __init__(self, *a, societes=None, **kw):
        super().__init__(*a, **kw)
        self.fields["societe"].queryset = societes if societes is not None else Societe.objects.all()

    def clean_mois(self):
        return self.cleaned_data["mois"].replace(day=1)
