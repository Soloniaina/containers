#!/bin/sh
# Planification simple, sans démon cron :
#   01:30 sauvegarde chiffrée   06:00 alertes e-mail   07:00 le dimanche : test de restauration
set -u
derniere=""
while true; do
  maintenant=$(date +%H:%M); jour=$(date +%F)
  case "$maintenant" in
    01:30) if [ "$derniere" != "bk$jour" ]; then bash scripts/backup.sh || echo "ALERTE : sauvegarde en échec"; derniere="bk$jour"; fi ;;
    06:00) if [ "$derniere" != "al$jour" ]; then python manage.py envoyer_alertes || true; derniere="al$jour"; fi ;;
    07:00) if [ "$(date +%u)" = 7 ] && [ "$derniere" != "rt$jour" ]; then
             dernier=$(ls -1t /backups/quotidien/*.gpg 2>/dev/null | head -1)
             if [ -n "$dernier" ]; then bash scripts/restore.sh --test "$dernier" || echo "ALERTE : test de restauration en échec"; fi
             derniere="rt$jour"
           fi ;;
  esac
  sleep 30
done
