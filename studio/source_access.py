"""Local import veto, separate from account roles and upstream authorizations."""
from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat

from fastapi import HTTPException

from .store import SOURCE_PLATFORM


PLATFORMS = ("tiktok", "youtube")
MAX_POLICY = 8192
ROOT = Path(__file__).resolve().parents[1]


def _unique_pairs(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _read_policy(path):
    if (path.anchor != "/" or ".." in path.parts or path.is_relative_to(ROOT)
            or len(path.parts) < 3 or os.geteuid() == 0):
        raise ValueError
    # Pin every component. O_PATH allows an operator-managed 0710 directory.
    with ExitStack() as stack:
        directory = None
        for part in path.parent.parts:
            directory = os.open(part, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            stack.callback(os.close, directory)
        parent = os.fstat(directory)
        if not ((parent.st_uid == os.geteuid() and stat.S_IMODE(parent.st_mode) == 0o700)
                or (parent.st_uid == 0 and parent.st_gid == os.getegid()
                    and stat.S_IMODE(parent.st_mode) == 0o710)):
            raise ValueError
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= MAX_POLICY):
            raise ValueError
        data = os.read(fd, MAX_POLICY + 1)
        if len(data) != info.st_size:
            raise ValueError
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_pairs)
    if not isinstance(obj, dict) or set(obj) != {"mode", "blocked"}:
        raise ValueError
    if obj["mode"] not in ("live", "test") or obj["mode"] != os.getenv("STUDIO_MODE", "live"):
        raise ValueError
    entries = obj["blocked"]
    if not isinstance(entries, list) or not all(isinstance(s, str) for s in entries):
        raise ValueError
    blocked = frozenset(entries)
    if len(blocked) != len(entries) or blocked.difference(PLATFORMS, SOURCE_PLATFORM):
        raise ValueError
    return blocked


@dataclass(frozen=True)
class SourceAccess:
    blocked: frozenset[str] = frozenset()
    configured: bool = False
    invalid: bool = False

    def status(self, platform, source=None):
        """Report only a local veto. Never claim access to a provider."""
        if self.invalid:
            return "configuration_error"
        if platform not in PLATFORMS or platform in self.blocked:
            return "blocked"
        if source is not None and (source not in SOURCE_PLATFORM or SOURCE_PLATFORM[source] not in (platform, None)):
            return "blocked"
        if source in self.blocked:
            return "blocked"
        # Video, Publication and SourceEvent carry no trustworthy provider.
        # A manual/CSV label is also insufficient to exclude a revoked origin.
        if source in (None, "manual", "csv") and any(
                name in self.blocked and hint in (platform, None)
                for name, hint in SOURCE_PLATFORM.items()):
            return "blocked"
        return "not_blocked" if self.configured else "unconfigured"

    def require(self, platform, source=None):
        status = self.status(platform, source)
        if status == "configuration_error":
            raise HTTPException(503, "Quellensperre nicht prüfbar. Import angehalten.")
        if status == "blocked":
            raise HTTPException(403, "Import für diese Quelle oder unbekannte Herkunft gesperrt.")

    def require_batch(self, items):
        for item in items:
            self.require(item.platform, getattr(item, "source", None))

    def claimable(self):
        if self.invalid:
            raise HTTPException(503, "Quellensperre nicht prüfbar. Messaufträge angehalten.")
        return [p for p in PLATFORMS if self.status(p) != "blocked"]


def source_access():
    """Per-request snapshot. An explicitly configured but missing file fails closed."""
    path = os.getenv("STUDIO_SOURCE_ACCESS_FILE")
    if path is None:
        return SourceAccess()
    try:
        return SourceAccess(_read_policy(Path(path)), configured=True)
    except (OSError, ValueError, RecursionError):
        return SourceAccess(configured=True, invalid=True)
