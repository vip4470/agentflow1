#!/usr/bin/env bash
# Restore a backup:  ./ops/restore.sh backups/agentflow-YYYYMMDD-HHMMSS.sql.gz
# TEST THIS before you need it: a backup you have never restored is only a hope.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 <backup.sql.gz>"; exit 1; }
docker compose stop backend
docker compose exec -T db psql -U agentflow -d postgres -c "DROP DATABASE IF EXISTS agentflow;" -c "CREATE DATABASE agentflow;"
gunzip -c "$1" | docker compose exec -T db psql -U agentflow -d agentflow
docker compose start backend
echo "restored from $1"
