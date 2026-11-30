#!/usr/bin/env bash
# Database backup for the docker compose stack. Run from the repo root:  ./ops/backup.sh
# Cron example (daily 02:30):  30 2 * * *  cd /opt/agentflow && ./ops/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
mkdir -p backups
FILE="backups/agentflow-$(date +%Y%m%d-%H%M%S).sql.gz"
docker compose exec -T db pg_dump -U agentflow agentflow | gzip > "$FILE"
echo "$(date -Is) backup written: $FILE ($(du -h "$FILE" | cut -f1))"
# keep the 14 most recent backups
ls -1t backups/agentflow-*.sql.gz | tail -n +15 | xargs -r rm --
