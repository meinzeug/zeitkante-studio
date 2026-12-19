#!/usr/bin/env bash
# Private dump, disposable cluster, two separate restores. Never source studio.env.
set -euo pipefail
umask 077
if [[ $# != 3 || $EUID == 0 ]]; then
    echo 'Als Dienstbenutzer ausführen: rehearse-upgrade.sh ALT NEU BACKUP.pgdump' >&2
    exit 2
fi
# Do not inherit any live connection overrides, including PGHOSTADDR or PGSERVICE.
for key in ${!PG@} ${!STUDIO_@} DATABASE_URL; do unset "$key"; done
export PATH=/usr/bin:/bin
bin="$(pg_config --bindir)"
base="$(mktemp -d /tmp/zk-rehearse.XXXXXXXX)"
stage='Vorbereitung'
# Errors from a restore or a failed API request may contain private row data.
exec 3>&1 4>&2 >/dev/null 2>&1
finish() {
    local rc=$?
    if [[ -f "$base/data/postmaster.pid" ]]; then
        "$bin/pg_ctl" -D "$base/data" -m fast -w stop || rc=1
    fi
    if [[ ! -f "$base/data/postmaster.pid" ]]; then rm -rf -- "$base" || rc=1; fi
    if (( rc )); then
        printf 'Rückwegprobe fehlgeschlagen (%s). Rollout stoppen.\n' "$stage" >&4
    else
        printf 'Rückwegprobe bestanden: Bestandsversion, Migration, Neustart und separater Restore mit Bestandsversion.\n' >&3
    fi
    exit "$rc"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM
old="$(realpath -e -- "$1")"
new="$(realpath -e -- "$2")"
dump="$(realpath -e -- "$3")"
[[ -x "$old/.venv/bin/python" && -x "$new/.venv/bin/python" && -f "$dump" ]]
stage='Sicherungsdatei und Prüfsumme'
cp -- "$dump" "$base/backup.pgdump"
read -r digest filename < "$dump.sha256"
[[ "$filename" == "$(basename -- "$dump")" && "$digest" =~ ^[0-9a-f]{64}$ ]]
printf '%s  %s\n' "$digest" "$base/backup.pgdump" | sha256sum --check --status -

stage='Isolierter Cluster'
cd "$base"
export PGHOST="$base" PGUSER=probe_admin PGDATABASE=postgres
# No durable state is kept in this throwaway cluster. Keep the original dump intact.
"$bin/initdb" -D data --no-sync --no-locale --encoding=UTF8 --auth=peer -U probe_admin
# Peer permits this OS user to bootstrap the cluster, then run as an ordinary DB owner.
osuser="$(id -un)"
[[ "$osuser" =~ ^[a-zA-Z0-9_.-]+$ ]]
printf 'local all all peer map=probe\n' > data/pg_hba.conf
printf 'probe %s probe_admin\nprobe %s probe_app\n' "$osuser" "$osuser" > data/pg_ident.conf
"$bin/pg_ctl" -D data -o "-F -c listen_addresses= -c unix_socket_directories=$base" -l "$base/pg.log" -w start
"$bin/createuser" --no-superuser --no-createdb --no-createrole probe_app

restore() {
    "$bin/createdb" -O probe_app "$1"
    "$bin/pg_restore" -U probe_app -d "$1" --exit-on-error --no-owner --no-acl "$base/backup.pgdump"
}

probe() (
    cd "$1"
    env -i PATH="$PATH" HOME="$base" "./.venv/bin/python" -I -B - "$base" "$2" "$3" <<'PY'
from hashlib import sha256
from pathlib import Path
import http.client
import json
import os
import secrets
import socket
import sys
import threading
import time

import psycopg
import uvicorn

base, database, phase = sys.argv[1:]
sys.path.insert(0, os.getcwd())
dsn = f"host={base} dbname={database} user=probe_app"
os.environ.update(DATABASE_URL=dsn, STUDIO_PREVIEW_DIR=base + "/empty",
                  STUDIO_ADMIN_USER="probe", STUDIO_ADMIN_PASSWORD=secrets.token_urlsafe(),
                  STUDIO_READ_TOKEN=secrets.token_urlsafe(), STUDIO_WRITE_TOKEN=secrets.token_urlsafe())
from studio.app import app, VERSION

expected = {p.name for p in Path("studio/migrations").glob("[0-9]*.sql")}
state_path = Path(base, "baseline")
with psycopg.connect(dsn, autocommit=True) as db:
    assert db.execute("SHOW listen_addresses").fetchone() == ("",)
    assert db.execute("SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user").fetchone() == (False, False, False)
    mode, = db.execute("SELECT mode FROM studio_deployment").fetchone()
    assert mode in ("live", "test")
    os.environ["STUDIO_MODE"] = mode

    def migrations():
        return {r[0] for r in db.execute("SELECT name FROM studio_migrations")}

    # Fingerprint all original rows, including IDs, timestamps, observations and checks.
    # Normalize derived publication fields and empty calendar columns only.
    def snapshot():
        result = {}
        tables = ("videos", "observations", "source_ingests", "briefs", "productions",
                  "publications", "export_checks", "measurement_jobs", "ideas",
                  "experiments", "series", "studio_deployment")
        if "005_editorial.sql" in migrations():
            tables += ("audience_questions", "audience_question_posts")
        if "006_publication_evidence.sql" in migrations():
            tables += ("publication_evidence",)
        for table in tables:
            fields = "to_jsonb(t)"
            if table == "videos":
                fields = """CASE WHEN published_at IS NULL THEN to_jsonb(t)
                          ELSE to_jsonb(t) - 'published_on' - 'published_at_precision' END"""
            if table == "observations":
                fields = """CASE WHEN to_jsonb(t)->>'period_from_on' IS NULL
                                 AND to_jsonb(t)->>'period_through_on' IS NULL
                          THEN to_jsonb(t) - 'period_from_on' - 'period_through_on'
                          ELSE to_jsonb(t) END"""
            digest = sha256()
            count = 0
            with db.cursor().copy(f"COPY (SELECT ({fields})::text FROM {table} t ORDER BY 1) TO STDOUT") as rows:
                for row in rows:
                    digest.update(row)
                    count += 1
            if count or table not in ("audience_questions", "audience_question_posts", "publication_evidence"):
                result[table] = [count, digest.hexdigest()]
        return result

    if phase == "before":
        assert migrations() == expected
        state_path.write_text(json.dumps(snapshot()))
    baseline = json.loads(state_path.read_text())
    if phase != "upgrade":
        assert migrations() == expected and snapshot() == baseline

    # Start the actual ASGI app using only a private Unix socket, even for HTTP.
    sock = base + "/" + phase + ".sock"
    server = uvicorn.Server(uvicorn.Config(app, uds=sock, lifespan="on", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 60
        while not server.started:
            assert thread.is_alive() and time.monotonic() < until
            time.sleep(.05)

        def get(path, authorized=True):
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(15)
                client.connect(sock)
                auth = "Authorization: Bearer " + os.environ["STUDIO_READ_TOKEN"] + "\r\n" if authorized else ""
                client.sendall(f"GET /api/v1/{path} HTTP/1.1\r\nHost: localhost\r\n{auth}Connection: close\r\n\r\n".encode())
                with http.client.HTTPResponse(client) as response:
                    response.begin()
                    assert response.status == (200 if authorized else 401)
                    return json.loads(response.read())

        get("health", False)
        health = get("health")
        assert health["status"] == health["database"] == "ok"
        assert health["version"] == VERSION and health["data_mode"] == mode
        videos = get("videos?limit=1")
        assert videos["total"] == baseline["videos"][0]
        if videos["items"]:
            first = videos["items"][0]
            assert get(f"videos/{first['id']}")["video"]["video_id"] == first["video_id"]
        assert migrations() == expected and snapshot() == baseline
        if phase in ("upgrade", "restart"):
            assert "003_publication_precision.sql" in expected
            assert db.execute("""SELECT count(*) FROM videos WHERE
                   published_on IS NULL OR
                   (published_at IS NULL AND published_at_precision <> 'date') OR
                   (published_at IS NOT NULL AND (published_at_precision <> 'exact'
                    OR published_on <> (published_at AT TIME ZONE 'Europe/Berlin')::date))""").fetchone() == (0,)
    finally:
        server.should_exit = True
        thread.join(10)
        assert not thread.is_alive()
PY
)

stage='Erster Restore'
restore studio_upgrade_probe
stage='Bisherige App und ursprünglicher Datenstand'
probe "$old" studio_upgrade_probe before
stage='Migration und neue App'
probe "$new" studio_upgrade_probe upgrade
stage='Neustart des Kandidaten'
probe "$new" studio_upgrade_probe restart
stage='Zweiter Restore'
restore studio_rollback_probe
stage='Bisherige App mit wiederhergestellter Datenbank'
probe "$old" studio_rollback_probe rollback
stage='Aufräumen'
