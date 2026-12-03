#!/usr/bin/env bash
# First run:  scripts/deploy.sh app.example.com
# Update:     git pull && scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."
env_file=.env.production
compose=(docker compose -f compose.prod.yml --env-file "$env_file")

if [ ! -f "$env_file" ]; then
  domain=${1:?First run needs your web address, for example: scripts/deploy.sh app.example.com}
  [[ $domain =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]] || { echo "Use a plain address like app.example.com"; exit 1; }
  if docker volume inspect signcraft-prod_pgdata >/dev/null 2>&1; then
    echo "A SignCraft database exists but $env_file is missing. Put back your saved copy; new keys would not open it."
    exit 1
  fi
  (
    umask 077
    cat > "$env_file.partial" <<VALUES
SITE_DOMAIN=$domain
POSTGRES_PASSWORD=$(openssl rand -hex 24)
SECRET_KEY=$(openssl rand -hex 32)
ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
PLATFORM_RAZORPAY_WEBHOOK_SECRET=$(openssl rand -hex 24)
VALUES
  )
  mv "$env_file.partial" "$env_file"
  echo "Made $env_file. Save a copy somewhere safe: without it, backups cannot open saved WhatsApp and Razorpay keys."
fi

if [ -n "$("${compose[@]}" ps -q --status running db)" ]; then
  scripts/backup.sh
fi
"${compose[@]}" up -d --build --wait

if [ "$(id -u)" = 0 ] && [ -d /etc/cron.d ]; then
  printf '%s\n' 'PATH=/usr/local/bin:/usr/bin:/bin' \
    "30 2 * * * root '$PWD/scripts/backup.sh' 2>&1 | logger -t signcraft-backup" > /etc/cron.d/signcraft
fi

site=$(sed -n 's/^SITE_DOMAIN=//p' "$env_file")
if curl -fsS -o /dev/null --retry 12 --retry-delay 5 --retry-all-errors "https://$site/api/health" 2>/dev/null; then
  echo "SignCraft is running at https://$site"
else
  echo "SignCraft started, but https://$site does not answer. Check that the domain's A record points to this server."
  exit 1
fi
