#!/usr/bin/env bash
# Run as unprivileged user; uses only a separate temporary PostgreSQL cluster.
set -euo pipefail
umask 077
test "$(id -u)" -ne 0
dump="$(realpath -e -- "${1:?path to validated .pgdump required}")"
test -f "$dump"
test -f "$dump.sha256"
(
 cd "$(dirname "$dump")"
 sha256sum --check --status "$(basename "$dump").sha256"
)
bin="$(pg_config --bindir)"
base="$(mktemp -d /tmp/zk-restore.XXXXXXXX)"
chmod 700 "$base"
finish(){
  "$bin/pg_ctl" -D "$base/data" -m fast -w stop >/dev/null 2>&1 || true
  rm -rf -- "$base"
}
trap finish EXIT
"$bin/initdb" -D "$base/data" --no-locale --encoding=UTF8 --auth=peer >/dev/null
"$bin/pg_ctl" -D "$base/data" -o "-c listen_addresses= -c unix_socket_directories=$base" -l "$base/restore.log" -w start >/dev/null
export PGHOST="$base" PGDATABASE=postgres
unset PGSERVICE PGSERVICEFILE PGPORT PGUSER PGOPTIONS
createdb studio_restore_probe
pg_restore --exit-on-error --no-owner --no-acl --dbname=studio_restore_probe "$dump"
psql -X --no-password --set=ON_ERROR_STOP=1 --dbname=studio_restore_probe -Atc "select count(*) from information_schema.tables where table_schema='public'" | grep -Eq '^[1-9][0-9]*$'
printf 'Zeitkante Studio: restore into isolated cluster succeeded.\n'
