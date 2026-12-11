# GESTION RH — lot 1

Application de gestion RH et paie (droit malgache) : administration du personnel, contrats,
consignes et traitement de paie, validation à quatre yeux, clôture, alertes, tableau de bord KPI,
sauvegardes chiffrées.

## Essai rapide (poste de développement)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py migrate
python manage.py init_referentiels      # barèmes, catégories, rubriques, types d'absence
python manage.py donnees_demo           # organisation + 40 collaborateurs fictifs ; affiche les mots de passe
python manage.py runserver
```

Ouvrir http://127.0.0.1:8000. Comptes de démonstration : `admin` (tout), `gestionnaire`
(paie Société Industrie), `validateur` (valide et clôture), `lecteur` (lecture seule).
Scénario conseillé : *gestionnaire* → Traitement → période du mois → « Lancer le traitement »,
puis *validateur* → « Valider » → « Clôturer ».

Tests : `DJANGO_DEBUG=1 python manage.py test tests` (39 tests).

## Production (Docker)

1. `cp .env.example .env` et renseigner chaque valeur (générer `DJANGO_SECRET_KEY` et
   `FIELD_ENCRYPTION_KEY`, conserver cette dernière dans un coffre-fort hors du serveur).
2. Certificat TLS dans `deploy/certs/sirh.crt|key` ; phrase secrète des sauvegardes dans
   `deploy/secrets/backup_passphrase` (`chmod 600`) ou `BACKUP_GPG_RECIPIENT` dans `.env`.
3. `docker compose up -d --build`, puis
   `docker compose exec web python manage.py init_referentiels` et
   `docker compose exec web python manage.py createsuperuser`.
4. SSO : créer le keytab `HTTP/rh.entreprise.local`, activer les lignes « SSO » de
   `deploy/nginx.conf` et `SSO_REMOTE_USER_ENABLED=true`.
5. Dans *Paramétrage* : sociétés, affectations, postes, banques, OSIE, puis profils
   (sociétés + collèges + droits par menu) et rattachement des comptes.

## Sauvegardes

- Automatique : 01:30 chaque nuit (conteneur `scheduler`), test de restauration le dimanche.
- Manuel : `docker compose exec scheduler bash scripts/backup.sh`
- Test : `bash scripts/restore.sh --test /backups/quotidien/<fichier>.tar.gpg`
- Restauration réelle : `bash scripts/restore.sh <fichier>` (confirmation « RESTAURER »).

## Organisation du code

| Dossier | Rôle |
| --- | --- |
| `core/` | Référentiels, paramètres datés, barème IRSA, profils et droits, journal de sécurité, chiffrement |
| `personnel/` | Collaborateurs, contrats et leurs règles de gestion |
| `paie/` | Rubriques, consignes, moteur de calcul (`moteur.py`), périodes, bulletins |
| `tableau/` | Alertes, KPI, envoi des e-mails |
| `scripts/` | Sauvegarde, restauration, planificateur |
| `deploy/` | nginx (TLS, SSO) |
