#!/usr/bin/env bash
# Restauration d'une sauvegarde chiffrée.
#   scripts/restore.sh <fichier.tar.gpg>            restaure dans la base POSTGRES_DB (écrase !)
#   scripts/restore.sh --test <fichier.tar.gpg>     restaure dans une base temporaire, contrôle et supprime
# En mode clé publique, la clé privée doit être importée sur la machine de restauration.
set -Eeuo pipefail
umask 077
mode=prod
[[ "${1:-}" == "--test" ]] && { mode=test; shift; }
src="${1:?usage: restore.sh [--test] fichier.tar.gpg}"
: "${POSTGRES_DB:?}" "${POSTGRES_USER:?}" "${POSTGRES_HOST:=db}" "${POSTGRES_PORT:=5432}"
export PGPASSWORD="${POSTGRES_PASSWORD:-}"
MEDIA_ROOT="${MEDIA_ROOT:-/app/media}"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT

if [[ -f "$src.sha256" ]]; then (cd "$(dirname "$src")" && sha256sum --quiet -c "$(basename "$src").sha256"); fi
if [[ -n "${BACKUP_PASSPHRASE_FILE:-}" ]]; then
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$src" > "$work/sirh.tar"
else
  gpg --batch --quiet --decrypt "$src" > "$work/sirh.tar"
fi
tar -C "$work" -xf "$work/sirh.tar"

psqlc() { psql -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -v ON_ERROR_STOP=1 "$@"; }
if [[ "$mode" == test ]]; then
  cible="sirh_restore_test_$$"
  psqlc -d postgres -qc "CREATE DATABASE $cible"
  trap 'psqlc -d postgres -qc "DROP DATABASE IF EXISTS $cible"; rm -rf "$work"' EXIT
  pg_restore -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -d "$cible" --no-owner --exit-on-error "$work/base.dump"
  echo "Contrôle de la base restaurée :"
  psqlc -d "$cible" -tAc "SELECT 'collaborateurs', count(*) FROM personnel_collaborateur UNION ALL
                          SELECT 'contrats', count(*) FROM personnel_contrat UNION ALL
                          SELECT 'bulletins', count(*) FROM paie_bulletin UNION ALL
                          SELECT 'journal', count(*) FROM core_journalacces"
  tar -tzf "$work/fichiers.tar.gz" | wc -l | xargs echo "fichiers dans l'archive :"
  echo "Test de restauration OK"
else
  read -r -p "Écraser la base « $POSTGRES_DB » et les fichiers ? Taper RESTAURER : " ok
  [[ "$ok" == RESTAURER ]] || { echo "Annulé."; exit 1; }
  pg_restore -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --exit-on-error "$work/base.dump"
  tar -C "$(dirname "$MEDIA_ROOT")" -xzf "$work/fichiers.tar.gz"
  echo "Restauration terminée."
fi
