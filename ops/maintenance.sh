#!/bin/sh
# Run on host with Docker Compose and flock. Keeps all backups; retention is operator-approved.
set -eu
cd "$(dirname "$0")/.."
exec 9>.maintenance.lock
flock -n 9 || { echo 'Manutenção já em execução' >&2; exit 1; }
umask 077
docker compose exec -T app python infrastructure.py backup /backups
docker compose exec -T app python infrastructure.py maintenance
docker compose exec -T app python infrastructure.py status
