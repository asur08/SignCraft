#!/usr/bin/env bash
# Project-local Postgres cluster; never touches a system-wide one.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "$0")/.."
D="$PWD/.pgdata"
[ -d "$D" ] || initdb -D "$D" -U signcraft -A trust -E UTF8 --locale=C >/dev/null
pg_ctl -D "$D" status >/dev/null || pg_ctl -D "$D" -w -o "-p 54329 -c listen_addresses=127.0.0.1 -k /tmp" -l "$D/log" start >/dev/null
for db in signcraft signcraft_test; do
  psql -h 127.0.0.1 -p 54329 -U signcraft -d postgres -tAc "select 1 from pg_database where datname='$db'" | grep -q 1 ||
    createdb -h 127.0.0.1 -p 54329 -U signcraft "$db"
done
echo "Postgres ready on 127.0.0.1:54329"
