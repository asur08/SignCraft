#!/usr/bin/env bash
# Saves the database and uploaded files, then proves the copy can be read back.
# deploy.sh runs this nightly and before every update.
# Optional lines in .env.production: BACKUP_REMOTE (an rclone destination off this server) and
# BACKUP_PING_URL (told after every good backup; "/fail" is added after a bad one).
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir=${BACKUP_DIR:-/var/backups/signcraft}
stamp=$(date +%Y%m%d-%H%M%S)
compose=(docker compose -f compose.prod.yml --env-file .env.production)
setting() { sed -n "s/^$1=//p" .env.production; }
remote=$(setting BACKUP_REMOTE)
ping=$(setting BACKUP_PING_URL)
work="$dir/partial-$stamp"
check="restore_test_$$"
sql() { "${compose[@]}" exec -T db psql -U signcraft -d "$1" -v ON_ERROR_STOP=1 -qtAc "$2"; }

finish() {
  code=$?
  rm -rf "$work"
  sql postgres "DROP DATABASE IF EXISTS $check" >/dev/null 2>&1 || true
  if [ -n "$ping" ]; then
    url=$ping
    [ "$code" = 0 ] || url=$ping/fail
    curl -fsS -m 20 --retry 3 -o /dev/null "$url" || echo "Could not reach BACKUP_PING_URL"
  fi
}
trap finish EXIT

mkdir -p "$work" "$dir/files"
"${compose[@]}" exec -T db pg_dump -U signcraft -Fc signcraft > "$work/db.dump"
# Uploaded files never change once saved, so one growing copy serves every night's database.
# The database is saved first, so every file it names is already there.
"${compose[@]}" cp app:/app/storage/. "$dir/files/"

# Restore test: load the dump into a spare database and look for every file it names.
sql postgres "CREATE DATABASE $check"
"${compose[@]}" exec -T db pg_restore -U signcraft -d "$check" --no-owner --exit-on-error < "$work/db.dump"
mv "$work" "$dir/$stamp"
find "$dir" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +14 -exec rm -rf {} +
missing=0
if [ "$(setting STORAGE_BACKEND)" != s3 ]; then
  keys=$(sql "$check" "SELECT source_file_url FROM artwork_versions UNION SELECT proof_watermarked_url FROM artwork_versions
    UNION SELECT print_ready_pdf_url FROM artwork_versions UNION SELECT invoice_pdf_url FROM jobs
    UNION SELECT receipt_pdf_url FROM payments UNION SELECT pdf_url FROM quotes")
  while read -r key; do
    [ -z "$key" ] || [ -f "$dir/files/$key" ] || { echo "Missing file: $key"; missing=1; }
  done <<< "$keys"
fi

if [ -n "$remote" ]; then
  rclone copy "$dir" "$remote" --exclude 'partial-*/**'
  rclone delete "$remote" --min-age 30d --include '*/db.dump'
else
  echo "Note: this backup is only on this server. Set BACKUP_REMOTE to copy it somewhere else."
fi
[ "$missing" = 0 ] || { echo "Saved $dir/$stamp, but some files are missing"; exit 1; }
echo "Saved and checked $dir/$stamp"
