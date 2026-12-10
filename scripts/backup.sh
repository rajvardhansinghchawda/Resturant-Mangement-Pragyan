#!/usr/bin/env sh
# Back up the whole database (every restaurant's schema) to backups/<timestamp>.dump.
#
#   scripts/backup.sh                 # prints the file it wrote
#   BACKUP_DIR=/mnt/usb scripts/backup.sh
#
# The file is a pg_dump custom-format archive. It holds customer data: keep it private
# and copy it off this machine. Restore: see docs/pilot/BACKUP_AND_RESTORE.md.
set -eu
export MSYS_NO_PATHCONV=1 # Git Bash on Windows must not rewrite container paths
cd "$(dirname "$0")/.."

dir=${BACKUP_DIR:-backups}
mkdir -p "$dir"
file="$dir/restaurant-$(date +%Y%m%d-%H%M%S).dump"

docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' >"$file.part"
# A dump that can't be listed is not a backup.
docker compose exec -T db pg_restore --list <"$file.part" >/dev/null
mv "$file.part" "$file"
echo "$file"
