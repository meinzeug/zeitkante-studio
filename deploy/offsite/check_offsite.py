"""Integration tests with synthetic PostgreSQL data only. No network calls."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import offsite as local
import offsite_source as remote


class OffsiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getuid() == 0:
            raise RuntimeError("Run as a non-root test user.")
        os.umask(0o077)
        cluster = tempfile.TemporaryDirectory(prefix="zk-db-")
        cls.addClassCleanup(cluster.cleanup)
        home = Path(cluster.name)
        env = dict(PATH="/usr/bin:/bin", HOME=str(home), PGHOST=str(home), PGDATABASE="postgres")
        bin_dir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())

        def pg(program, *args, data=None):
            return subprocess.run([bin_dir / program, *args], env=env, input=data, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout

        pg("initdb", "--no-sync", "-D", home / "pg", "--auth=peer", "--encoding=UTF8", "--no-locale")
        pg("pg_ctl", "-D", home / "pg", "-o", f"-F -c listen_addresses= -c unix_socket_directories={home}",
           "-l", home / "pg.log", "-w", "start")
        cls.addClassCleanup(pg, "pg_ctl", "-D", home / "pg", "-m", "fast", "-w", "stop")
        pg("psql", "-X", "-v", "ON_ERROR_STOP=1", "-c",
           "CREATE TABLE studio_migrations(name text PRIMARY KEY); "
           "INSERT INTO studio_migrations VALUES('001_mock.sql'); "
           "CREATE TABLE mock_sample (v text); INSERT INTO mock_sample VALUES('synthetic-only');")
        cls.dump = pg("pg_dump", "--no-owner", "--no-acl", "-Fc")
        cls.pg = staticmethod(pg)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="zk-test-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.source = self.home / "source"
        self.source.mkdir()
        (self.source / ".backup.lock").touch()
        self.stamp = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=2)
        self.path = self.source / self.stamp.strftime("studio-%Y%m%dT%H%M%SZ.pgdump")
        self.path.write_bytes(self.dump)
        self.checksum = Path(str(self.path) + ".sha256")
        self.checksum.write_text(f"{sha256(self.dump).hexdigest()}  {self.path.name}\n")
        self.release = self.home / ("a" * 40)
        migrations = self.release / "studio/migrations"
        migrations.mkdir(parents=True)
        (migrations / "001_mock.sql").write_text("-- synthetic\n")
        (self.release / "studio/app.py").write_text('VERSION="1.2.3"\n')
        self.active = (self.release, 123, self.stamp - timedelta(hours=1))
        self.root = self.home / ".local/state/zeitkante-studio/offsite"
        self.key = self.home / ".config/zeitkante-studio/offsite.key"
        self.enc = self.root / (self.path.name + ".aes")
        self.stream = remote.snapshot(self.source, lambda: self.active)

    def run_cli(self, *args):
        with patch.object(Path, "home", return_value=self.home), patch.object(sys, "argv", ["offsite.py", *args]), \
                patch.object(local, "fetch", return_value=self.stream), redirect_stdout(io.StringIO()):
            local.main()

    def test_roundtrip_retries_and_isolated_restore(self):
        self.run_cli("init-key")
        with self.assertRaises(FileExistsError):
            self.run_cli("init-key")
        self.run_cli("pull")
        before = self.enc.read_bytes()
        self.assertNotIn(b"PGDMP", before)
        self.run_cli("pull")
        self.run_cli("verify", self.enc.name)
        self.assertEqual(self.enc.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.enc])
        for path in (self.enc, self.key):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.run_cli("unpack", self.enc.name)
        recovered, = self.root.glob("restore-*")
        self.assertEqual(recovered.stat().st_mode & 0o777, 0o700)
        for path in recovered.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual((recovered / self.path.name).read_bytes(), self.dump)
        self.assertEqual((recovered / self.checksum.name).read_bytes(), self.checksum.read_bytes())
        meta = json.loads((recovered / "release.json").read_text())
        self.assertEqual((meta["commit"], meta["version"]), ("a" * 40, "1.2.3"))
        self.assertEqual(list(meta["migrations"]), ["001_mock.sql"])
        self.pg("createdb", "restore_probe")
        self.pg("pg_restore", "--no-owner", "--no-acl", "--exit-on-error", "-d", "restore_probe", recovered / self.path.name)
        self.assertEqual(self.pg("psql", "-XAt", "-d", "restore_probe", "-c", "SELECT v FROM mock_sample"), b"synthetic-only\n")

    def test_invalid_key_or_ciphertext_never_replaces(self):
        self.run_cli("init-key")
        self.run_cli("pull")
        with self.assertRaises(InvalidTag):
            local.decrypt(AESGCM(AESGCM.generate_key(256)), self.enc)
        damaged = self.enc.read_bytes()[:-1] + bytes([self.enc.read_bytes()[-1] ^ 1])
        self.enc.write_bytes(damaged)
        with self.assertRaises(InvalidTag):
            self.run_cli("pull")
        self.assertEqual(self.enc.read_bytes(), damaged)
        self.key.unlink()
        with self.assertRaises(ValueError):
            self.run_cli("init-key")

    def test_bad_checksum_and_lock(self):
        with (self.source / ".backup.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                remote.snapshot(self.source, lambda: self.active)
        self.checksum.write_text(f"{sha256(self.dump).hexdigest()}  wrong.pgdump\n")
        with self.assertRaises(ValueError):
            remote.snapshot(self.source, lambda: self.active)
        with self.assertRaises(ValueError):
            local.check_bundle(self.stream[:-1])

    def test_release_change_or_pre_release_backup(self):
        with self.assertRaises(ValueError):
            remote.snapshot(self.source, lambda: (self.release, 42, self.stamp))
        versions = iter([self.active, (self.release, 456, self.stamp)])
        with self.assertRaises(ValueError):
            remote.snapshot(self.source, lambda: next(versions))

    def test_wrong_migrations_and_expired_backup(self):
        extra = self.release / "studio/migrations/002_other.sql"
        extra.write_text("-- extra")
        with self.assertRaises(ValueError):
            local.check_bundle(remote.snapshot(self.source, lambda: self.active))
        stale = self.stream.replace(self.path.name.encode(), b"studio-20000101T010000Z.pgdump", 1)
        with self.assertRaises(ValueError):
            local.check_bundle(stale, fresh=True)

    def test_private_modes_and_symlinks(self):
        self.run_cli("init-key")
        self.key.chmod(0o640)
        with self.assertRaises(ValueError):
            self.run_cli("pull")
        self.key.chmod(0o600)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_cli("pull")
        self.root.chmod(0o700)
        self.enc.symlink_to(self.path)
        with self.assertRaises(OSError):
            self.run_cli("pull")
        self.assertEqual(self.path.read_bytes(), self.dump)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            remote.snapshot(self.source, lambda: self.active)


if __name__ == "__main__":
    unittest.main()
