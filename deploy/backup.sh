#!/usr/bin/env bash
set -euo pipefail
umask 077
state=/var/lib/zeitkante-studio
out="$state/backup"
install -d -m 0700 "$out"
exec 9>"$out/.backup.lock"
flock -n 9
tmp=$(mktemp "$out/.stage.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
final="$out/studio-$stamp.pgdump"
pg_dump --no-password --format=custom --no-owner --no-acl --dbname=zeitkante_studio --file="$tmp"
pg_restore --list "$tmp" >/dev/null
test ! -e "$final"
mv -T -- "$tmp" "$final"
(
  cd "$out"
  sha256sum -- "$(basename "$final")" > "$(basename "$final").sha256"
)
printf 'Zeitkante Studio: valid backup at %s.\n' "$stamp"
