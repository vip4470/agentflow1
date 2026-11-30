# Deploying AgentFlow on an always-on host (Linux VPS)

Target: Ubuntu 22.04/24.04, 1 vCPU / 2 GB RAM is enough with a hosted LLM.

> **Honesty note:** these steps follow standard Docker practice, but the compose files were not run on a live VPS during
> development (no Docker in the build sandbox). Do the first deploy yourself, fix anything that differs, and record it in
> `INCIDENT_LOG.md`. That real run is part of your story.

## 1. Prepare the server
```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git ufw
sudo usermod -aG docker $USER            # log out/in afterwards
sudo ufw allow OpenSSH && sudo ufw allow 8080/tcp && sudo ufw enable   # expose only SSH + the UI
```
Do NOT expose port 8000 or 5432 publicly (remove the `8000:8000` mapping in compose or firewall it). Put a TLS reverse
proxy (Caddy / nginx + Let's Encrypt) in front of 8080 for real use.

## 2. Get the code and configure
```bash
git clone <your-repo-url> /opt/agentflow && cd /opt/agentflow
mkdir secrets && chmod 700 secrets
printf '%s' 'sk-your-llm-key'      > secrets/llm_api_key.txt
printf '%s' "$(openssl rand -hex 24)" > secrets/api_key.txt   # protects the API
chmod 600 secrets/*
cat > .env <<'EOT'
AGENTFLOW_LLM_PROVIDER=openai
AGENTFLOW_LLM_MODEL=gpt-4o-mini
POSTGRES_PASSWORD=<long-random-password>
AGENTFLOW_ALERT_WEBHOOK_URL=<slack-or-discord-webhook>
EOT
```

## 3. Start (secrets come from files, never from the image or compose file)
```bash
docker compose -f docker-compose.yml -f docker-compose.secrets.yml up -d --build
docker compose ps            # all services "healthy"
curl -s localhost:8000/api/health
```
`restart: unless-stopped` brings everything back after a crash or server reboot. Docker enables itself at boot
(`sudo systemctl enable docker`).

## 4. Backups (daily) and restore drill
```bash
crontab -e   # add:
30 2 * * * cd /opt/agentflow && ./ops/backup.sh >> backups/backup.log 2>&1
./ops/backup.sh                                  # run once now
./ops/restore.sh backups/agentflow-<stamp>.sql.gz  # practise a restore on a test copy
```
Copy `backups/` off the machine (rsync/rclone to object storage). A backup on the same disk is not a backup.

## 5. Monitoring
- Point an uptime monitor (UptimeRobot / Better Stack) at `http://<host>:8080/api/health`: it returns **503** when the DB is
  down or the scheduler has stalled.
- Alerts (failed run, stuck run, expired approval, disabled schedule) go to the dashboard **Ops** tab and your webhook.
- `docker compose logs -f backend` (rotated: 10 MB × 5).

## 6. Updating
```bash
git pull && docker compose -f docker-compose.yml -f docker-compose.secrets.yml up -d --build
```
Schema additions are applied automatically on start (see `_ensure_columns`); take a backup first anyway.
