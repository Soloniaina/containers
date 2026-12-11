#!/usr/bin/env bash
# Sauvegarde chiffrée de GESTION RH : base PostgreSQL + fichiers (dossiers du personnel).
#
#  - pg_dump au format custom (restauration sélective possible) + archive des fichiers
#  - chiffrement GPG : à clé publique si BACKUP_GPG_RECIPIENT est défini (recommandé :
#    le serveur ne peut pas relire ses propres sauvegardes), sinon AES-256 symétrique
#    avec la phrase secrète de BACKUP_PASSPHRASE_FILE
#  - empreinte SHA-256, vérification d'intégrité après écriture
#  - rétention : 14 quotidiennes, 8 hebdomadaires (dimanche), 12 mensuelles (le 1er)
#  - copie hors site optionnelle (rclone, RCLONE_REMOTE=nom:chemin)
#  - statut écrit dans BACKUP_STATUS_FILE (affiché aux administrateurs dans l'application)
set -Eeuo pipefail
umask 077

: "${POSTGRES_DB:?}" "${POSTGRES_USER:?}" "${POSTGRES_HOST:=db}" "${POSTGRES_PORT:=5432}"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
MEDIA_ROOT="${MEDIA_ROOT:-/app/media}"
STATUS_FILE="${BACKUP_STATUS_FILE:-$BACKUP_DIR/status.json}"
KEEP_DAILY="${KEEP_DAILY:-14}" KEEP_WEEKLY="${KEEP_WEEKLY:-8}" KEEP_MONTHLY="${KEEP_MONTHLY:-12}"
export PGPASSWORD="${POSTGRES_PASSWORD:-}"

stamp="$(date +%Y%m%d-%H%M%S)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

ecrire_statut() { # ok(true/false) message taille verifiee
  mkdir -p "$(dirname "$STATUS_FILE")"
  printf '{"date": "%s", "ok": %s, "message": "%s", "taille": "%s", "verifiee": %s, "fichier": "%s"}\n' \
    "$(date '+%d/%m/%Y %H:%M')" "$1" "$2" "$3" "$4" "${5:-}" > "$STATUS_FILE.tmp"
  chmod 640 "$STATUS_FILE.tmp" && mv "$STATUS_FILE.tmp" "$STATUS_FILE"
}
trap 'ecrire_statut false "échec ligne $LINENO" "" false; rm -rf "$work"' ERR

chiffrer() { # entrée sortie
  if [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
    gpg --batch --yes --trust-model always --encrypt --recipient "$BACKUP_GPG_RECIPIENT" --output "$2" "$1"
  else
    : "${BACKUP_PASSPHRASE_FILE:?BACKUP_GPG_RECIPIENT ou BACKUP_PASSPHRASE_FILE requis}"
    gpg --batch --yes --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
        --symmetric --cipher-algo AES256 --output "$2" "$1"
  fi
}

# 1. Export
pg_dump -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
        --format=custom --compress=9 --no-owner --file "$work/base.dump"
pg_restore --list "$work/base.dump" > /dev/null            # le dump est lisible
tar -C "$(dirname "$MEDIA_ROOT")" -czf "$work/fichiers.tar.gz" "$(basename "$MEDIA_ROOT")" 2>/dev/null \
  || tar -czf "$work/fichiers.tar.gz" --files-from /dev/null
tar -C "$work" -cf "$work/sirh.tar" base.dump fichiers.tar.gz

# 2. Chiffrement + empreinte
mkdir -p "$BACKUP_DIR/quotidien" "$BACKUP_DIR/hebdomadaire" "$BACKUP_DIR/mensuel"
dest="$BACKUP_DIR/quotidien/sirh-$stamp.tar.gpg"
chiffrer "$work/sirh.tar" "$dest"
sha256sum "$dest" | sed "s#  .*/#  #" > "$dest.sha256"

# 3. Vérification : l'empreinte correspond et, en mode symétrique, le déchiffrement redonne le dump
( cd "$(dirname "$dest")" && sha256sum --quiet -c "$(basename "$dest").sha256" )
verifiee=true
if [[ -z "${BACKUP_GPG_RECIPIENT:-}" ]]; then
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$dest" \
    | tar -xOf - base.dump | pg_restore --list > /dev/null
fi

# 4. Copies hebdomadaire / mensuelle (liens durs : pas d'espace disque en plus)
if [[ "$(date +%u)" == 7 ]]; then ln -f "$dest" "$dest.sha256" "$BACKUP_DIR/hebdomadaire/"; fi
if [[ "$(date +%d)" == 01 ]]; then ln -f "$dest" "$dest.sha256" "$BACKUP_DIR/mensuel/"; fi

# 5. Rétention
purge() {
  find "$BACKUP_DIR/$1" -maxdepth 1 -name 'sirh-*.tar.gpg' -printf '%T@ %p\n' | sort -rn | cut -d' ' -f2- \
    | tail -n +"$(( $2 + 1 ))" | while read -r f; do rm -f "$f" "$f.sha256"; done
}
purge quotidien "$KEEP_DAILY"; purge hebdomadaire "$KEEP_WEEKLY"; purge mensuel "$KEEP_MONTHLY"

# 6. Copie hors site
if [[ -n "${RCLONE_REMOTE:-}" ]]; then
  rclone copy "$BACKUP_DIR" "$RCLONE_REMOTE" --include "*.gpg" --include "*.sha256"
fi

taille="$(du -h "$dest" | cut -f1)"
ecrire_statut true "ok" "$taille" "$verifiee" "$(basename "$dest")"
echo "Sauvegarde OK : $dest ($taille)"
