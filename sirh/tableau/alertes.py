"""Alertes du cahier des charges, calculées à la demande (tableau de bord) et envoyées par e-mail
par la commande `envoyer_alertes` (planifiée chaque jour)."""
from datetime import date, timedelta

from django.db.models import Q

from personnel.models import Collaborateur, Contrat, Enfant, ajouter_annees, ajouter_mois


def _ligne(c):
    col = c.collaborateur
    return {"matricule": col.matricule, "contrat": c.numero, "nom": col.nom_complet,
            "direction": c.affectation.direction or c.affectation.libelle, "poste": c.poste.libelle,
            "entree_groupe": col.date_entree_groupe}


def _contrats(hab):
    qs = Contrat.objects.filter(statut=Contrat.Statut.VALIDE).select_related("collaborateur", "affectation", "poste", "societe")
    return hab.filtrer_contrats(qs) if hab else qs


def fin_mois_suivant(jour):
    return ajouter_mois(jour.replace(day=1), 2) - timedelta(days=1)


def calculer(hab=None, jour=None):
    jour = jour or date.today()
    horizon = fin_mois_suivant(jour)
    contrats = list(_contrats(hab))
    res = {}
    res["fin_essai"] = [dict(_ligne(c), echeance=c.fin_essai_effective, statut=c.get_essai_statut_display())
                        for c in contrats if c.periode_essai and c.essai_statut in ("EN_COURS", "RENOUVELEE")
                        and c.fin_essai_effective and jour <= c.fin_essai_effective <= horizon]
    res["fin_cdd"] = [dict(_ligne(c), echeance=c.date_fin, renouvele="OUI" if c.nb_renouvellements else "NON")
                      for c in contrats if c.type_contrat in (Contrat.Type.CDD, Contrat.Type.STAGE)
                      and c.date_fin and jour <= c.date_fin <= horizon]
    res["retraite"] = [dict(_ligne(c), echeance=c.collaborateur.date_retraite) for c in contrats
                       if c.collaborateur.date_retraite and jour <= c.collaborateur.date_retraite <= horizon]
    res["inaptes"] = [_ligne(c) for c in contrats if c.collaborateur.aptitude == Collaborateur.Aptitude.INAPTE]
    res["documents"] = [dict(_ligne(c), manquants=", ".join(m)) for c in contrats
                        if c.collaborateur.cree_le.date() <= jour - timedelta(days=30)
                        and (m := c.collaborateur.documents_manquants())]
    ids = {c.collaborateur_id for c in contrats}
    res["enfants_21"] = [{"matricule": e.collaborateur.matricule, "nom": e.collaborateur.nom_complet,
                          "enfant": e.nom_prenoms, "naissance": e.date_naissance,
                          "echeance": ajouter_annees(e.date_naissance, 21)}
                         for e in Enfant.objects.filter(collaborateur_id__in=ids).select_related("collaborateur")
                         if jour - timedelta(days=31) <= ajouter_annees(e.date_naissance, 21) <= horizon]
    res["pieces_identite"] = [dict(_ligne(c), echeance=c.collaborateur.date_expiration) for c in contrats
                              if c.collaborateur.date_expiration and c.collaborateur.date_expiration <= jour + timedelta(days=60)]
    return res


LIBELLES = {
    "fin_essai": "Fins de période d'essai (jusqu'à fin du mois prochain)",
    "fin_cdd": "Fins de CDD / stage (jusqu'à fin du mois prochain)",
    "retraite": "Départs à la retraite (jusqu'à fin du mois prochain)",
    "inaptes": "Collaborateurs inaptes après visite médicale",
    "documents": "Dossiers du personnel incomplets (plus d'un mois après création)",
    "enfants_21": "Enfants à charge atteignant 21 ans",
    "pieces_identite": "Pièces d'identité expirées ou expirant sous 60 jours",
}
