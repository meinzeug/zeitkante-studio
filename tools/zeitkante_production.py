#!/usr/bin/env python3
"""Zeitkante production CLI. Takes only service credentials, never studio cookies."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import http.client
import json
import math
import os
import re
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import UUID

from zeitkante_preflight import check_file

STUDIO_URL = "https://studio.dorfspy.de/api/v1"
REPO = Path(__file__).resolve().parents[1]
PLATFORMS = ("tiktok", "youtube")


class OperationError(ValueError):
    """Safe to display, with no user input, credentials or provider data."""


def require(condition, message):
    if not condition:
        raise OperationError(message)


def private_path(path):
    target = Path(path).absolute()
    folder = target.parent
    require(target.resolve() == target and not target.is_relative_to(REPO),
            "Privaten Pfad außerhalb des Repositories ohne Links verwenden.")
    info = folder.stat()
    require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
            "Eigenes geschütztes Verzeichnis mit Modus 0700 erforderlich.")
    return target


def private_bytes(path, limit):
    target = private_path(path)
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= limit,
                "Eigene private Datei mit Modus 0600 und zulässiger Größe erforderlich.")
        data = f.read(limit + 1)
        require(len(data) == info.st_size, "Datei während des Lesens geändert.")
        return data


def beagle_token(write):
    name = "write.token" if write else "read.token"
    data = private_bytes(Path.home() / ".config/zeitkante-studio" / name, 2048)
    token = data.decode("ascii").rstrip("\r\n")
    require(len(token) >= 24 and all(33 <= ord(c) <= 126 for c in token), "Dienstzugang ungültig.")
    return token


@contextmanager
def media_environment():
    # Keep even legacy environment credentials out of ffmpeg and ffprobe.
    keys = ("ZEITKANTE_STUDIO_TOKEN", "STUDIO_READ_TOKEN", "STUDIO_WRITE_TOKEN",
            "STUDIO_ADMIN_PASSWORD", "DATABASE_URL")
    saved = {k: os.environ.pop(k) for k in keys if k in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class Studio:
    def __init__(self, base, token, allow_local_http=False):
        parsed=urllib.parse.urlsplit(base)
        local=parsed.hostname in {"localhost","127.0.0.1","::1"}
        if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path.rstrip("/")!="/api/v1"
                or not (parsed.scheme=="https" or (allow_local_http and local and parsed.scheme=="http"))):
            raise ValueError("Erwartet HTTPS mit Pfad /api/v1; HTTP nur im lokalen Test.")
        if not token or any(ord(c)<33 or ord(c)>126 for c in token):
            raise ValueError("Fehlender oder ungültiger Dienstkonto-Token.")
        self.base=base.rstrip("/")
        self.token=token
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)

    def call(self,path,params=None,payload=None):
        require(path.startswith("/") and not path.startswith("//") and not set(path).intersection("?#\\")
                and ".." not in path.split("/"), "Ungültiger API-Pfad.")
        data=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode() if payload is not None else None
        query="?"+urllib.parse.urlencode({k:v for k,v in params.items() if v is not None}) if params else ""
        req=urllib.request.Request(self.base+path+query,data=data,headers={
            "Authorization":"Bearer "+self.token,"Accept":"application/json","Content-Type":"application/json",
        })
        try:
            with self.opener.open(req,timeout=30) as reply:
                raw=reply.read(4*1024*1024+1)
                if len(raw)>4*1024*1024: raise ValueError("Antwort über 4 MiB.")
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            raise OperationError(f"Studio-API antwortet mit HTTP {e.code}. Keine automatische Wiederholung.") from None
        except urllib.error.URLError:
            raise OperationError("Studio-API nicht erreichbar. Datenlücke notieren und vor erneutem Schreiben den Stand prüfen.") from None

def unique_fields(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "Doppeltes JSON-Feld.")
    return result


def read(path, private=False):
    if path is None:
        return None
    raw = private_bytes(path, 8 * 1024 * 1024) if private else Path(path).read_bytes()
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(obj,dict): raise ValueError("JSON-Objekt erwartet.")
    return obj

def source_segments(path, embedded=None, private=False):
    if path:
        if embedded is not None:
            raise ValueError("Quellsegmente entweder mit --segments oder in den Entscheidungen angeben.")
        raw = private_bytes(path, 8 * 1024 * 1024) if private else Path(path).read_bytes()
        segments = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    else:
        segments=[] if embedded is None else embedded
    if not isinstance(segments,list) or len(segments)>60:
        raise ValueError("Quellsegmente als JSON-Liste mit bis zu 60 Einträgen erwartet.")
    allowed={"start_seconds","end_seconds","speaker","original_quote","edited_quote",
             "previous_sentence","next_sentence"}
    for i, segment in enumerate(segments,1):
        if not isinstance(segment,dict) or set(segment)-allowed:
            raise ValueError(f"Quellsegment {i}: ungültige Felder.")
        start,end=segment.get("start_seconds"),segment.get("end_seconds")
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (start,end)) or not 0<=start<end:
            raise ValueError(f"Quellsegment {i}: gültige Anfangs- und Endzeit in Sekunden erwartet.")
        if any(value is not None and not isinstance(value,str) for key,value in segment.items()
               if key not in {"start_seconds","end_seconds"}):
            raise ValueError(f"Quellsegment {i}: Sprecher und Zitatfelder müssen Text sein.")
    return segments

@contextmanager
def output_file(path, beagle):
    """Reserve the destination before any request. Never overwrite an existing report."""
    if not path:
        require(not beagle, "Im Beagle-Modus ist --output erforderlich.")
        yield sys.stdout
        return
    target = private_path(path) if beagle else Path(path)
    with open(target, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
        try:
            yield f
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            # Remove only our own empty reservation on rejected input.
            if not f.tell() and os.path.samestat(target.lstat(), os.fstat(f.fileno())):
                target.unlink()
            raise


def digest(obj):
    contents = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(contents.encode()).hexdigest()


def timestamp(value):
    require(isinstance(value, str) and re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d", value),
            "Vollständigen Zeitpunkt im ISO-Format angeben.")
    stamp = datetime.fromisoformat(value)
    require(stamp.utcoffset() is not None, "Zeitpunkt ohne Zeitzone.")
    return stamp


def measurement_plan(report):
    rows = report.get("measurements")
    require(set(report) == {"measurements"} and isinstance(rows, list) and 1 <= len(rows) <= 2000,
            "Ein normalisierter Bericht mit 1 bis 2.000 Messwerten ist erforderlich.")
    fields = {"platform", "channel_id", "video_id", "metric", "value", "unit", "definition", "scope",
              "kind", "source", "as_of", "fetched_at", "period_start", "period_end", "period_from_on",
              "period_through_on", "age_hours", "method", "original_label", "position_seconds"}
    groups, posts = Counter(), set()
    for row in rows:
        require(isinstance(row, dict) and set(row) <= fields and row.get("platform") in PLATFORMS
                and all(isinstance(row.get(k), str) and row[k].strip()
                        for k in ("channel_id", "source", "metric", "definition", "unit", "fetched_at"))
                and "value" in row, "Unvollständige oder unbekannte Messfelder.")
        scope = row.get("scope", "video")
        video = row.get("video_id")
        require((scope == "video" and isinstance(video, str) and video.strip())
                or (scope == "channel" and video is None), "Kanal und Videobezug widersprechen sich.")
        if video:
            posts.add((row["platform"], row["channel_id"], video))
        value = row["value"]
        require(value is None or (type(value) in (float, int) and math.isfinite(value)),
                "Unbekannte Werte als null, Zahlen ohne Rundung übergeben.")
        fetched = timestamp(row["fetched_at"])
        known = timestamp(row["as_of"]) if row.get("as_of") is not None else None
        require(fetched <= datetime.now(timezone.utc) and (known is None or known <= fetched),
                "Abruf oder Datenstand liegt in der Zukunft.")
        require(row.get("age_hours") is None or (known and scope == "video" and not row.get("period_from_on")),
                "Kein Messalter ohne exakten belegten Stand zum Video.")
        groups[(row["platform"], row["channel_id"], row["source"], scope, row["metric"],
                row["unit"], row.get("kind", "cumulative"))] += 1
    keys = ("platform", "channel_id", "source", "scope", "metric", "unit", "kind")
    return {"measurements": len(rows), "videos": len(posts),
            "unknown_values": sum(r["value"] is None for r in rows),
            "unknown_as_of": sum(r.get("as_of") is None for r in rows),
            "groups": [dict(zip(keys, key), count=n) for key, n in sorted(groups.items())]}


def verify_export(path, expected):
    target = Path(path).absolute()
    require(target.resolve() == target and not target.is_relative_to(REPO), "Export außerhalb des Repositories angeben.")
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        before = os.fstat(f.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_size > 0, "Gerenderte Datei erforderlich.")
        actual = hashlib.file_digest(f, "sha256").hexdigest()
        after = target.stat()
        require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
                and before.st_size == after.st_size and actual == expected,
                "Der Export stimmt nicht mit der geprüften Dateikennung überein.")


def publication_plan(args, payload):
    fields = {"production_id", "file_sha256", "platform", "channel_id", "video_id", "url",
              "published_at", "title", "format", "duration_seconds", "topic"}
    require(set(payload) <= fields and all(isinstance(payload.get(k), str) and payload[k].strip()
            for k in ("production_id", "file_sha256", "platform", "channel_id", "video_id", "url", "published_at"))
            and payload["platform"] in PLATFORMS and re.fullmatch("[a-f0-9]{64}", payload["file_sha256"]),
            "Vollständige Veröffentlichungsdaten mit einer geprüften SHA-256-Kennung angeben.")
    published = timestamp(payload["published_at"])
    require(published <= datetime.now(timezone.utc), "Nur erfolgte Veröffentlichungen verknüpfen.")
    plan = {"publication": payload}
    if not (args.beagle or args.file or args.evidence):
        return plan
    require(args.file and args.evidence, "Gerenderte Datei und unabhängiger Upload-Nachweis fehlen.")
    require(not os.path.samefile(args.evidence, args.metadata), "Separater Upload-Nachweis erforderlich.")
    proof = read(args.evidence, args.beagle)
    identity = {"platform", "channel_id", "video_id", "url", "file_sha256", "format"}
    require(set(proof) == identity | {"kind", "receipt_id", "published_at", "verified_at"}
            and proof["kind"] == "upload_receipt" and isinstance(proof["receipt_id"], str)
            and proof["receipt_id"].strip() and all(proof[k] == payload.get(k) for k in identity)
            and timestamp(proof["published_at"]) == published
            and published <= timestamp(proof["verified_at"]) <= datetime.now(timezone.utc),
            "Der Upload-Nachweis fehlt oder widerspricht der Veröffentlichung.")
    require(str(UUID(payload["production_id"])) == payload["production_id"]
            and payload.get("format") in ("video", "short", "long"),
            "Eindeutige Produktions-ID und Format erforderlich.")
    key, channel, url = payload["video_id"], payload["channel_id"], payload["url"]
    if payload["platform"] == "youtube":
        allowed = {"https://youtu.be/" + key, "https://www.youtube.com/watch?v=" + key}
        if payload["format"] == "short":
            allowed.add("https://www.youtube.com/shorts/" + key)
        valid = re.fullmatch(r"[a-zA-Z0-9_-]{11}", key) and url in allowed
    else:
        handle = channel.removeprefix("@")
        valid = (re.fullmatch(r"[a-zA-Z0-9._]+", handle) and re.fullmatch(r"[0-9]{12,25}", key)
                 and url == f"https://www.tiktok.com/@{handle}/video/{key}")
    require(valid, "Direkter Originalbeitrag und Plattform-ID müssen übereinstimmen.")
    verify_export(args.file, payload["file_sha256"])
    plan["evidence_sha256"] = digest(proof)
    return plan


def checked_production(reader, payload):
    pid = payload["production_id"]
    result = reader.call("/productions/" + pid)
    production = result["production"]
    brief = production["briefing"]
    matching = [r for r in result["checks"] if r["file_sha256"] == payload["file_sha256"]]
    require(production["id"] == pid and brief["platform"] == payload["platform"]
            and brief.get("format") in (None, payload["format"]) and len(matching) == 1
            and matching[0]["status"] == "passed", "Kein passender bestandener Export im Studio.")
    check = matching[0]
    duration = check.get("duration_seconds")
    require(type(duration) in (float, int) and 0 < duration <= 172800
            and (payload.get("duration_seconds") is None or abs(duration - payload["duration_seconds"]) <= 1),
            "Geprüfte Laufzeit fehlt oder widerspricht der Veröffentlichung.")
    decisions = production["decisions"]
    require(decisions.get("rights") != "not_granted", "Die Quellenrechte wurden ausdrücklich nicht erteilt.")
    # Existing drafts can contain this pre-0.3.2 notice alongside genuine context checks.
    legacy_rights_notice = {"status":"offen","reason":"Quellenrechte prüfen"}
    require(not any(flag != legacy_rights_notice for flag in decisions.get("context_flags") or []),
            "Aussagekontext im Entwurf ist noch offen.")
    required = {"duration", "portrait", "black_start", "bars", "audio_track", "silent_start", "outro_voice",
                "framing", "captions", "sources", "logo", "outro_visual", "source_audio"}
    if payload["platform"] == "youtube" and payload["format"] == "short":
        require(duration <= 180, "YouTube-Short einschließlich Abspann zu lang.")
        required.add("youtube_short_limit")
        if duration > 60:
            required.add("content_id")
    passed = {c["name"] for c in check["checks"] if c["status"] == "passed" and c.get("message", "").strip()}
    require(required <= passed, "Unvollständige Exportprüfung im Studio.")
    return digest(check)


def upload_note_plan(archive_id, note):
    fields = {"platform", "channel_id", "video_id", "source", "original_filename",
              "checked_at", "published_at", "time_source", "note"}
    require(0 < archive_id < 2**63 and set(note) <= fields and note.get("platform") in PLATFORMS
            and note.get("source") == note["platform"] + "_studio"
            and all(isinstance(note.get(k), str) and note[k].strip()
                    for k in ("channel_id", "video_id", "checked_at", "note")),
            "Archiv-ID, Plattform, Studio-Quelle, Kanal, Beitrags-ID und Prüfnotiz sind erforderlich.")
    require(len(note["note"].strip()) <= 700 and all(re.fullmatch(r"[\w@.-]{1,150}", note[k])
            for k in ("channel_id", "video_id")), "Zu lange Notiz oder ungültige Kanal- oder Beitrags-ID.")
    for key in ("checked_at", "published_at"):
        if note.get(key) is not None:
            require(isinstance(note[key], str) and re.fullmatch(
                    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", note[key]),
                    "Zeit mit Sekunden und Zeitzone angeben.")
    filename = note.get("original_filename")
    if filename is not None:
        require(isinstance(filename, str) and 0 < len(filename.strip()) <= 250 and filename.strip() not in (".", "..")
                and not re.search(r"[\\/:\x00-\x1f\x7f]", filename), "Nur den Originaldateinamen ohne Pfad angeben.")
    checked = timestamp(note["checked_at"])
    require(checked <= datetime.now(timezone.utc), "Prüfzeit liegt in der Zukunft.")
    published = note.get("published_at")
    source = note.get("time_source")
    require((published is None and source is None) or
            (published is not None and source == "youtube_feed" and note["platform"] == "youtube"
             and timestamp(published) <= checked),
            "Exakte Veröffentlichungszeit nur zusammen mit einem bestätigten YouTube-Feed-Stand angeben.")
    return {"archive_id": archive_id, "observation": note, "creates_measurement_jobs": False}


def prepare_or_apply(args, connect):
    linking = args.cmd == "link-existing"
    noting = args.cmd == "note-upload"
    payload = read(args.metadata if linking else args.input, args.beagle)
    ignored = 0
    if args.cmd == "import-measurements" and "videos" in payload:
        # A combined Metricool report may also contain archive rows. This
        # operation must only send the normalized measurement list.
        require(isinstance(payload["videos"], list), "Ungültige Archivliste.")
        ignored = len(payload.pop("videos"))
    if linking:
        details = publication_plan(args, payload)
        endpoint = "/publications"
    elif noting:
        details = upload_note_plan(args.archive_id, payload)
        endpoint = f"/videos/{args.archive_id}/publication-evidence"
    else:
        details = measurement_plan(payload)
        endpoint = "/measurements"
    if ignored:
        details["ignored_archive_rows"] = ignored
    preview = {"mode": "preview", "action": args.cmd, "target": args.base_url, "beagle": args.beagle,
               "payload_sha256": digest(payload), **details}
    if args.beagle:
        reader = connect()
        health = reader.call("/health")
        require(health["data_mode"] == "live" and health["database"] == health["status"] == "ok",
                "Live-Stand oder Datenbank nicht bestätigt.")
        preview["studio_version"] = health["version"]
        coverage = reader.call("/coverage")
        if linking:
            policies = [coverage[payload["platform"]]["unattributed_import_policy"]]
        else:
            rows = [payload] if noting else payload["measurements"]
            policies = [coverage[row["platform"]]["sources"][row["source"]]["import_policy"] for row in rows]
            if noting and payload.get("time_source"):
                policies.append(coverage[payload["platform"]]["unattributed_import_policy"])
        require(all(p in ("unconfigured", "not_blocked") for p in policies), "Import aufgrund der Quellensperre angehalten.")
        if linking:
            preview["stored_check_sha256"] = checked_production(reader, payload)
        if noting:
            detail = reader.call(f"/videos/{args.archive_id}")
            video = detail["video"]
            require(video["id"] == args.archive_id and video["kind"] == "VIDEO" and
                    all(video[key] == payload[key] for key in ("platform", "channel_id", "video_id")),
                    "Upload-Hinweis passt nicht zum archivierten Video.")
            preview["previous_published_at"] = video.get("published_at")
            preview["previous_note_sha256"] = digest(detail.get("publication_evidence"))
    if not args.confirm:
        return preview
    require(read(args.confirm, args.beagle) == preview,
            "Vorschau fehlt oder Eingabe, Ziel oder Prüfbefund haben sich geändert. Neue Vorschau prüfen.")
    if linking and args.file:
        verify_export(args.file, payload["file_sha256"])
    result = connect(write=True).call(endpoint, payload=payload)
    return {"mode": "submitted", "action": args.cmd, "payload_sha256": preview["payload_sha256"], "result": result}


def execute(a):
    def connect(write=False):
        token = beagle_token(write) if a.beagle else os.getenv("ZEITKANTE_STUDIO_TOKEN")
        return Studio(a.base_url, token, a.allow_local_http)

    if a.cmd == "status":
        reader = connect()
        health = reader.call("/health")
        coverage = reader.call("/coverage", params={"platform": a.platform})
        jobs = reader.call("/measurement-jobs", params={"limit": 100})["items"]
        return {"health": health, "coverage": coverage, "jobs_limit_reached": len(jobs) == 100,
                "jobs": [j for j in jobs if not a.platform or j["platform"] == a.platform]}
    if a.cmd == "briefing":
        return connect().call("/briefing", params={k: getattr(a,k) for k in (
            "platform", "topic", "format", "duration_seconds", "age_hours", "idea_id", "archive_id")})
    if a.cmd == "ai-status":
        return connect().call("/editorial/openrouter-status")
    if a.cmd == "suggest-opening":
        require(a.confirm_public_source, "Zuerst die öffentliche Primärquelle prüfen und ausdrücklich bestätigen.")
        try:
            idea_id = str(UUID(a.idea_id))
        except (ValueError,TypeError):
            raise OperationError("Ungültige Themenkarten-ID.") from None
        return connect(write=True).call("/editorial/openrouter-suggestions", payload={
            "idea_id": idea_id, "confirm_public_source": True,
        })
    if a.cmd == "save-variants":
        return connect(write=True).call("/editorial/drafts", payload=read(a.input, a.beagle))
    if a.cmd == "save-draft":
        briefing = read(a.briefing, a.beagle)
        require(isinstance(briefing.get("briefing_id"), str) and briefing["briefing_id"], "Briefing-ID fehlt.")
        decisions = read(a.decisions, a.beagle) or {}
        segments = source_segments(a.segments, decisions.pop("source_segments", None), a.beagle)
        return connect(write=True).call("/productions", payload={"briefing_id": briefing["briefing_id"],
            "variant": a.variant, "source_url": a.source_url, "decisions": decisions, "source_segments": segments})
    if a.cmd in ("link-existing", "import-measurements", "note-upload"):
        return prepare_or_apply(a, connect)
    with media_environment():
        report = check_file(a.file, a.platform, a.format, read(a.manifest, a.beagle), a.reference, read(a.review, a.beagle))
    if a.production_id:
        pid = urllib.parse.quote(a.production_id, safe="")
        if a.beagle:
            require(str(UUID(pid)) == pid, "Ungültige Produktions-ID.")
            production = connect().call("/productions/" + pid)["production"]
            brief = production["briefing"]
            require(production["id"] == pid and brief["platform"] == a.platform
                    and brief.get("format") in (None, a.format), "Prüfprofil und Schnittentwurf stimmen nicht überein.")
        report = {**report, "stored": connect(write=True).call("/productions/" + pid + "/checks", payload=report)}
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(description="Privates Zeitkante Studio. Keine Veröffentlichungsfunktion.", allow_abbrev=False)
    cli.add_argument("--beagle", action="store_true", help="Feste Studio-Adresse und getrennte, private Zugangsdaten")
    cli.add_argument("--base-url", default=os.getenv("ZEITKANTE_STUDIO_URL", STUDIO_URL))
    cli.add_argument("--allow-local-http", action="store_true", help="Nur für isolierte Loopback-Tests")
    sub = cli.add_subparsers(dest="cmd", required=True)
    status = sub.add_parser("status", help="Zustand, Abdeckung und Messaufträge nur lesen")
    status.add_argument("--platform", choices=PLATFORMS)
    b = sub.add_parser("briefing")
    b.add_argument("--platform", required=True, choices=PLATFORMS)
    selector = b.add_mutually_exclusive_group()
    selector.add_argument("--topic")
    selector.add_argument("--idea-id")
    selector.add_argument("--archive-id", type=int)
    b.add_argument("--format", choices=["short", "long", "video"])
    b.add_argument("--duration-seconds", type=float)
    b.add_argument("--age-hours", type=float)
    sub.add_parser("ai-status", help="Verfügbarkeit der KI-Assistenz ohne Provider-Anfrage prüfen")
    ai = sub.add_parser("suggest-opening", help="Belegte Auftaktstellen vorschlagen, ohne Entwurf oder Veröffentlichung zu ändern")
    ai.add_argument("--idea-id", required=True)
    ai.add_argument("--confirm-public-source", action="store_true", help="Ausschließlich bestätigte öffentliche Quellsegmente übertragen")
    s = sub.add_parser("save-draft")
    s.add_argument("--briefing", required=True)
    s.add_argument("--variant", required=True)
    s.add_argument("--source-url")
    s.add_argument("--decisions", help="JSON-Datei mit den Schnittentscheidungen")
    s.add_argument("--segments", help="JSON-Liste mit Quellzeitmarken, Sprecher und Zitatkontext")
    variants = sub.add_parser("save-variants", help="Drei Einstiege und geprüfte Quellzuordnung als Entwurf speichern")
    variants.add_argument("--input", required=True)
    p = sub.add_parser("preflight")
    p.add_argument("--file", required=True)
    p.add_argument("--platform", required=True, choices=PLATFORMS)
    p.add_argument("--format", required=True, choices=["short", "long", "video"])
    p.add_argument("--manifest")
    p.add_argument("--reference", help="Lokale, freigegebene Abspann-Referenz")
    p.add_argument("--review", help="Dateigebundene Sichtprüfungen und ggf. Content-ID-Nachweis")
    p.add_argument("--production-id", help="Ergebnis ans Studio senden. Ohne ID bleibt die Prüfung lokal.")
    link = sub.add_parser("link-existing", help="Bereits veröffentlichte Plattform-ID prüfen. Kein Upload.")
    link.add_argument("--metadata", required=True)
    link.add_argument("--file", help="Exakt beim Upload verwendete, geprüfte Exportdatei")
    link.add_argument("--evidence", help="Unabhängiger, lokaler Nachweis aus dem Uploadvorgang")
    measurements = sub.add_parser("import-measurements", help="Normalisierten Messbericht prüfen")
    measurements.add_argument("--input", required=True)
    note = sub.add_parser("note-upload", help="Beobachtung zum archivierten Video festhalten, ohne Verknüpfung oder Messaufträge")
    note.add_argument("--archive-id", required=True, type=int)
    note.add_argument("--input", required=True)
    for parser in (link, measurements, note):
        parser.add_argument("--confirm", metavar="VORSCHAU", help="Nach Prüfung diese unveränderte Vorschau ausführen")
    for parser in sub.choices.values():
        parser.allow_abbrev = False
        parser.add_argument("--output", help="Neue private JSON-Datei. Im Beagle-Modus erforderlich.")
    a = cli.parse_args(argv)
    try:
        if a.beagle:
            require(a.base_url == STUDIO_URL and not a.allow_local_http,
                    "Im Beagle-Modus ist nur die feste HTTPS-Adresse des Studios zulässig.")
        with output_file(a.output, a.beagle) as out:
            result = execute(a)
            out.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        return {"passed": 0, "failed": 1, "open": 2}[result["status"]] if a.cmd == "preflight" else 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, OverflowError,
            http.client.HTTPException, subprocess.SubprocessError) as err:
        message = str(err) if not a.beagle or isinstance(err, OperationError) else (
            "Eingaben, private Dateien, Ausgabeziel und API-Antwort prüfen. Keine automatische Wiederholung.")
        print("Studio: " + message, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
