# Backup and restore

One database holds every restaurant, so one backup covers everything. Menu images are
URLs in Phase 1, so there are no uploaded files to back up.

## Take a backup

```sh
scripts/backup.sh                      # writes backups/restaurant-<date>-<time>.dump
BACKUP_DIR=/mnt/usb scripts/backup.sh  # or somewhere else
```

The file holds customer and sales data. Keep it private, and keep a copy on a
**different machine**: a backup on the same disk doesn't survive that disk.

To run it every night on a Linux server, add to `crontab -e` (adjust the path):

```
30 3 * * * cd /srv/restaurant-saas && scripts/backup.sh >> backups/backup.log 2>&1
```

Nothing deletes old backups or copies them off the server; set that up on the server.

## Prove it restores (the drill)

```sh
scripts/restore_drill.sh
```

It takes a backup, restores it into a scratch database, compares every table's row count
with the live database, runs the bill and stock checks on the restored copy, and drops
it. The live database is only read. Run it before go-live and then monthly, at a quiet
time.

## Restore for real

This **replaces the live database**. Everything entered after the backup is lost.

```sh
docker compose stop backend worker beat
# keep what is there now, in case you need something from it
scripts/backup.sh
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres \
  -c "DROP DATABASE \"$POSTGRES_DB\" WITH (FORCE)" -c "CREATE DATABASE \"$POSTGRES_DB\""'
docker compose exec -T db sh -c 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < backups/restaurant-<date>-<time>.dump
docker compose up -d --wait
docker compose exec backend python manage.py check_billing_totals
docker compose exec backend python manage.py check_stock_ledger
```
