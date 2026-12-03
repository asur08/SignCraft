#!/usr/bin/env bash
# Saves the database and uploaded files. deploy.sh runs this nightly and before every update.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir=${BACKUP_DIR:-/var/backups/signcraft}
stamp=$(date +%Y%m%d-%H%M%S)
compose=(docker compose -f compose.prod.yml --env-file .env.production)

work="$dir/partial-$stamp"
mkdir -p "$work"
trap 'rm -rf "$work"' EXIT
"${compose[@]}" exec -T db pg_dump -U signcraft -Fc signcraft > "$work/db.dump"
# tar returns 1 when a file is added while it reads; the database was saved first, so nothing it needs is missing
"${compose[@]}" run --rm -T --no-deps app tar -C /app/storage -cf - . > "$work/files.tar" || [ $? -eq 1 ]
"${compose[@]}" exec -T db pg_restore --list < "$work/db.dump" > /dev/null
tar -tf "$work/files.tar" > /dev/null
mv "$work" "$dir/$stamp"
find "$dir" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +14 -exec rm -rf {} +
echo "Saved $dir/$stamp"
