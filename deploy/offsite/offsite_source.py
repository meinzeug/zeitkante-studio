"""Read-only Dorfspy end of the backup stream. Executed over SSH on stdin."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import fcntl
import json
import os
import re
import stat
import subprocess
import sys


BACKUPS = Path("/var/lib/zeitkante-studio/backup")
CURRENT = Path("/opt/zeitkante-studio/current")
MAX_DUMP = 64 * 1024 * 1024


def read_private(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        st = os.fstat(fd)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()
                and stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1
                and 0 < st.st_size <= limit):
            raise ValueError
        data = source.read(limit + 1)
        if len(data) != st.st_size:
            raise ValueError
        return data


def active():
    env = {"LC_ALL": "C", "TZ": "UTC", "PATH": "/usr/bin:/bin"}
    status = subprocess.check_output([
        "/usr/bin/systemctl", "show", "zeitkante-studio.service",
        "-p", "MainPID", "-p", "ActiveState", "-p", "ActiveEnterTimestamp",
    ], env=env, text=True, timeout=10)
    state = dict(line.split("=", 1) for line in status.splitlines())
    release = CURRENT.resolve(strict=True)
    pid = int(state["MainPID"])
    if (state["ActiveState"] != "active" or pid <= 0
            or release.parent != CURRENT.parent / "releases"
            or not re.fullmatch("[0-9a-f]{40}", release.name)
            or Path(f"/proc/{pid}/cwd").resolve(strict=True) != release):
        raise ValueError
    start = datetime.strptime(state["ActiveEnterTimestamp"], "%a %Y-%m-%d %H:%M:%S UTC")
    return release, pid, start.replace(tzinfo=timezone.utc)


def snapshot(directory, running):
    st = directory.stat()
    if directory.resolve() != directory or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise ValueError
    # Shared lock on the producer's existing lock file. Never create it.
    lock = os.open(directory / ".backup.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        before = running()
        release, _, started = before
        path = max(p for p in directory.iterdir() if re.fullmatch(r"studio-\d{8}T\d{6}Z\.pgdump", p.name))
        stamp = datetime.strptime(path.name, "studio-%Y%m%dT%H%M%SZ.pgdump").replace(tzinfo=timezone.utc)
        # A pre-upgrade dump must never receive the new release label.
        if stamp <= started:
            raise ValueError
        data = read_private(path, MAX_DUMP)
        digest = sha256(data).hexdigest()
        if read_private(Path(str(path) + ".sha256"), 512) != f"{digest}  {path.name}\n".encode():
            raise ValueError
        code = (release / "studio/app.py").read_text()
        version, = re.findall(r'^VERSION\s*=\s*["\']([0-9]+\.[0-9]+\.[0-9]+)["\']\s*$', code, re.M)
        migrations = {p.name: sha256(p.read_bytes()).hexdigest()
                      for p in sorted((release / "studio/migrations").glob("[0-9]*.sql"))}
        if running() != before or not migrations:
            raise ValueError
        info = {"filename": path.name, "sha256": digest, "commit": release.name,
                "version": version, "migrations": migrations}
        return json.dumps(info, sort_keys=True).encode() + b"\n" + data
    finally:
        os.close(lock)


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(snapshot(BACKUPS, active))
    except Exception:
        sys.exit(1)
