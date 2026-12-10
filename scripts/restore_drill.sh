#!/usr/bin/env sh
# Prove that a backup can be restored: take one, restore it into a scratch database,
# compare every table's row count with the live one, run the money and stock checks on
# the restored copy, then drop it. The live database is only read.
#
#   scripts/restore_drill.sh
#
# Run it when nobody is billing, or the row counts can differ by what was sold meanwhile.
set -eu
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

scratch=restore_drill
tmp=$(mktemp -d)
psql_in() { # database, then SQL on stdin
  docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$1"' sh "$1"
}
drop_scratch() {
  echo "DROP DATABASE IF EXISTS $scratch WITH (FORCE);" | psql_in postgres >/dev/null
}
cleanup() {
  drop_scratch || true
  rm -rf "$tmp"
}
trap cleanup EXIT

counts() { # database -> "schema.table|rows", sorted
  psql_in "$1" <<'SQL'
SELECT format('SELECT %L, count(*) FROM %I.%I', schemaname || '.' || tablename, schemaname, tablename)
FROM pg_tables
WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
ORDER BY schemaname, tablename
\gexec
SQL
}

started=$(date +%s)
file=$(scripts/backup.sh)
echo "ok    backup written: $file ($(wc -c <"$file" | tr -d ' ') bytes)"

drop_scratch
echo "CREATE DATABASE $scratch;" | psql_in postgres >/dev/null
docker compose exec -T db sh -c \
  'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$1"' sh "$scratch" <"$file"
echo "ok    restored into a scratch database"

live=$(docker compose exec -T db sh -c 'printf %s "$POSTGRES_DB"')
counts "$live" >"$tmp/live"
counts "$scratch" >"$tmp/restored"
if ! diff "$tmp/live" "$tmp/restored"; then
  echo "FAIL  row counts differ (live < >restored)"
  exit 1
fi
echo "ok    $(wc -l <"$tmp/live" | tr -d ' ') tables, every row count matches"

# The same checks that run nightly, pointed at the restored copy.
docker compose exec -T backend sh -c '
  export DATABASE_URL="${DATABASE_URL%/*}/$1"
  python manage.py check_billing_totals && python manage.py check_stock_ledger
' sh "$scratch"
echo "ok    bills and stock add up in the restored copy"
echo "Restore drill passed in $(($(date +%s) - started)) seconds."
