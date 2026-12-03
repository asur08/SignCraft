#!/usr/bin/env bash
# scripts/restore.sh /var/backups/signcraft/20260101-023000
# Keeps the replaced database under a new name and deletes no files.
set -euo pipefail
src=$(cd "${1:?Give the backup folder to restore}" && pwd)
cd "$(dirname "$0")/.."
stamp=$(date +%Y%m%d%H%M%S)
compose=(docker compose -f compose.prod.yml --env-file .env.production)
sql() { "${compose[@]}" exec -T db psql -U signcraft -d postgres -v ON_ERROR_STOP=1 -q -c "$1"; }

[ -s "$src/db.dump" ] && [ -s "$src/files.tar" ] || { echo "$src is not a complete backup"; exit 1; }
"${compose[@]}" up -d --wait db
sql "CREATE DATABASE restore_$stamp"
"${compose[@]}" exec -T db pg_restore -U signcraft -d "restore_$stamp" --no-owner --exit-on-error < "$src/db.dump"
"${compose[@]}" stop app
"${compose[@]}" run --rm -T --no-deps app tar -C /app/storage -xf - < "$src/files.tar"
sql "ALTER DATABASE signcraft RENAME TO before_restore_$stamp"
sql "ALTER DATABASE restore_$stamp RENAME TO signcraft"
"${compose[@]}" up -d --wait
echo "Restored. The replaced database is kept as before_restore_$stamp."
