"""Beagle user service. Keep plaintext in memory except for explicit recovery."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"Zeitkante-backup-v1\0"
MAX_DUMP = 64 * 1024 * 1024
MAX_BUNDLE = MAX_DUMP + 64 * 1024
SSH = ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=15",
       "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3", "dorfspy",
       "runuser -u zeitkante_studio -- /usr/bin/python3 -I -B -"]


def private_dir(path):
    if path.resolve() != path:
        raise ValueError
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise ValueError
    return path


def read_private(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
                and stat.S_IMODE(st.st_mode) == 0o600 and 0 < st.st_size <= limit):
            raise ValueError
        data = f.read(limit + 1)
        if len(data) != st.st_size:
            raise ValueError
        return data


def write_once(path, data):
    # Publish only a fully synced file. No replacement, including on key creation.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fetch():
    reader = Path(__file__).with_name("offsite_source.py").read_bytes()
    # No shell interpolation, no forwarded agents, no platform or Studio tokens.
    # Limit the total stream, including unexpected banners or remote errors.
    with subprocess.Popen(SSH, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        try:
            proc.stdin.write(reader)
            proc.stdin.close()
            stream = proc.stdout.read(MAX_BUNDLE + 1)
            if len(stream) > MAX_BUNDLE or proc.wait(timeout=10) != 0:
                raise ValueError
            return stream
        finally:
            if proc.poll() is None:
                proc.kill()


def check_bundle(stream, fresh=False):
    header, data = stream.split(b"\n", 1)
    if len(header) > 60 * 1024 or not data.startswith(b"PGDMP") or len(data) > MAX_DUMP:
        raise ValueError
    meta = json.loads(header)
    if (set(meta) != {"filename", "sha256", "commit", "version", "migrations"}
            or not re.fullmatch(r"studio-\d{8}T\d{6}Z\.pgdump", meta["filename"])
            or not re.fullmatch(r"[a-f0-9]{40}", meta["commit"])
            or not re.fullmatch(r"\d+\.\d+\.\d+", meta["version"])
            or not meta["migrations"] or not isinstance(meta["migrations"], dict)
            or not all(re.fullmatch(r"\d+[a-zA-Z0-9_-]*\.sql", k) and re.fullmatch("[0-9a-f]{64}", v)
                       for k, v in meta["migrations"].items())
            or sha256(data).hexdigest() != meta["sha256"]):
        raise ValueError
    stamp = datetime.strptime(meta["filename"], "studio-%Y%m%dT%H%M%SZ.pgdump").replace(tzinfo=timezone.utc)
    if fresh and not 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= 23 * 3600:
        raise ValueError
    # Parse every archive section, discarding the generated SQL without executing it.
    subprocess.run(
        ["/usr/bin/pg_restore", "--no-owner", "--no-acl", "--file=-"],
        input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60,
    )
    # Verify the migration names recorded in the dump against the release.
    migrations = subprocess.run(
        ["/usr/bin/pg_restore", "--data-only", "--table=studio_migrations", "--file=-"],
        input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=60,
    ).stdout
    rows, = re.findall(rb"^COPY public\.studio_migrations \(name\) FROM stdin;\n(.*?)^\\\.$",
                        migrations, re.M | re.S)
    if sorted(rows.decode("ascii").splitlines()) != sorted(meta["migrations"]):
        raise ValueError
    return meta, data


def decrypt(box, path):
    raw = read_private(path, MAX_BUNDLE + 128)
    prefix = len(MAGIC)
    if not raw.startswith(MAGIC):
        raise ValueError
    stream = box.decrypt(raw[prefix:prefix+12], raw[prefix+12:], MAGIC)
    meta, data = check_bundle(stream)
    if path.name != meta["filename"] + ".aes":
        raise ValueError
    return meta, data


def save(box, root, stream):
    meta, data = check_bundle(stream, fresh=True)
    name = root / (meta["filename"] + ".aes")
    if not name.exists():
        nonce = os.urandom(12)
        encrypted = MAGIC + nonce + box.encrypt(nonce, stream, MAGIC)
        write_once(name, encrypted)
    # Read back and verify the actual on-disk ciphertext, also on repeats.
    if decrypt(box, name) != (meta, data):
        raise ValueError
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init-key", "pull", "verify", "unpack"])
    parser.add_argument("backup", nargs="?", help="Name einer lokalen studio-*.pgdump.aes")
    args = parser.parse_args()
    if (args.command in ("verify", "unpack")) != bool(args.backup):
        parser.error("Dateiname nur zum Prüfen oder Wiederherstellen angeben.")
    os.umask(0o077)
    home = Path.home()
    key = private_dir(home / ".config/zeitkante-studio") / "offsite.key"
    root = private_dir(home / ".local/state/zeitkante-studio/offsite")
    # Serialize manual operation and retries, without a separate lock file.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == "init-key":
            if any(root.glob("*.aes")):
                raise ValueError
            write_once(key, AESGCM.generate_key(bit_length=256))
            print("Separater Sicherungsschlüssel eingerichtet.")
            return
        secret = read_private(key, 32)
        if len(secret) != 32:
            raise ValueError
        box = AESGCM(secret)
        if args.command == "pull":
            meta = save(box, root, fetch())
        else:
            if not re.fullmatch(r"studio-\d{8}T\d{6}Z\.pgdump\.aes", args.backup):
                raise ValueError
            meta, data = decrypt(box, root / args.backup)
            if args.command == "unpack":
                folder = Path(tempfile.mkdtemp(prefix="restore-", dir=root))
                write_once(folder / meta["filename"], data)
                write_once(folder / (meta["filename"] + ".sha256"),
                           f"{meta['sha256']}  {meta['filename']}\n".encode())
                write_once(folder / "release.json", json.dumps(meta, indent=2).encode())
                print("Geschütztes Wiederherstellungsverzeichnis", folder)
        print("Geprüft", meta["filename"], meta["version"], meta["commit"])
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Externe Studio-Sicherung fehlgeschlagen. Quelle, Aktualität, Version, Schlüssel und Rechte prüfen.")
