"""Private observations of existing posts. Never attest a file or create a job here."""
from datetime import datetime, timezone
import re
from typing import Annotated, Literal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, field_validator, model_validator

from .schema import Aware, BERLIN, Key, Model, Platform, ShortText
from .source_access import source_access


class UploadNote(Model):
    platform: Platform
    channel_id: Key
    video_id: Key
    source: Literal["youtube_studio", "tiktok_studio"]
    checked_at: Aware
    original_filename: ShortText | None = None
    note: Annotated[str, Field(min_length=1, max_length=700)]
    published_at: Aware | None = None
    time_source: Literal["youtube_feed"] | None = None

    @field_validator("published_at", "checked_at", mode="before")
    @classmethod
    def explicit_timestamp(cls, value):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value)):
            raise ValueError("ISO-Zeit mit Sekunden und Zeitzone benötigt.")
        return value

    @model_validator(mode="after")
    def consistent(self):
        if self.source != self.platform + "_studio":
            raise ValueError("Studio und Plattform passen nicht zusammen.")
        if self.original_filename and (self.original_filename in (".", "..") or
                re.search(r"[\\/:\x00-\x1f\x7f]", self.original_filename)):
            raise ValueError("Nur Originaldateiname ohne Pfad zulässig.")
        if self.checked_at > datetime.now(timezone.utc):
            raise ValueError("Prüfzeit liegt in der Zukunft.")
        if (self.time_source is None) != (self.published_at is None) or (
                self.published_at and (self.platform != "youtube" or self.published_at > self.checked_at)):
            raise ValueError("Zeitangabe und bestätigter YouTube-Kanalfeed passen nicht zusammen.")
        return self


def latest_evidence(db, pk):
    return db.execute("""
        SELECT e.source, e.checked_at, e.note, e.original_filename, e.time_source, e.published_at,
               EXISTS(SELECT 1 FROM publications WHERE video_pk=e.video_pk) AS linked
        FROM publication_evidence e WHERE video_pk=%s ORDER BY checked_at DESC LIMIT 1
        """, (pk,)).fetchone()


def record_evidence(db, pk, data):
    policy = source_access()
    policy.require(data.platform, data.source)
    if data.time_source:
        policy.require(data.platform)  # includes the separate, non-Studio source
    row = db.execute("SELECT * FROM videos WHERE id=%s FOR UPDATE", (pk,)).fetchone()
    if not row:
        raise HTTPException(404, "Archivbeitrag fehlt.")
    if row["kind"] != "VIDEO" or any(row[k] != getattr(data, k) for k in ("platform", "channel_id", "video_id")):
        raise HTTPException(409, "Hinweis passt nicht zu diesem Archivvideo.")
    stamp = row["published_at"]
    if data.checked_at.astimezone(BERLIN).date() < row["published_on"] or stamp and data.checked_at < stamp:
        raise HTTPException(409, "Prüfung vor Veröffentlichung.")
    last = latest_evidence(db, pk)
    if last:
        if all(getattr(data,k) == v for k,v in last.items() if k != "linked"):
            return {"inserted": False, "time_refined": False, "publication_evidence": last}
        if data.checked_at <= last["checked_at"] or any(
                last[k] is not None and last[k] != getattr(data,k) for k in ("original_filename","published_at")):
            raise HTTPException(409, "Hinweis älter oder im Widerspruch zu vorhandenen Nachweisen.")
    exact = data.published_at
    refine = exact is not None and stamp != exact
    attrs = row["attributes"]
    if refine:
        # Only enrich calendar dates or documented minute-only imports. A
        # binding to an export or a timed observation freezes the timeline.
        if (exact.astimezone(BERLIN).date() != row["published_on"] or
                stamp and (attrs.get("published_at_precision") != "minute" or
                           stamp != exact.replace(second=0, microsecond=0))):
            raise HTTPException(409, "Abweichende Veröffentlichungszeit gesperrt.")
        if db.execute("""SELECT 1 FROM publications WHERE video_pk=%s UNION ALL
                        SELECT 1 FROM observations WHERE video_pk=%s AND
                        (as_of IS NOT NULL OR age_hours IS NOT NULL) LIMIT 1""", (pk, pk)).fetchone():
            raise HTTPException(409, "Zuordnung oder zeitgebundene Messwerte vorhanden. Manuell prüfen.")
        db.execute("""UPDATE videos SET published_at=%s, attributes=attributes || %s WHERE id=%s""",
                   (exact, Jsonb({"published_at_precision":"second","published_at_source":data.time_source}), pk))
    db.execute("""INSERT INTO publication_evidence
               (video_pk,checked_at,source,original_filename,note,time_source,published_at,
                previous_published_at,previous_time_source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (pk, data.checked_at, data.source, data.original_filename, data.note, data.time_source,
                exact, stamp, attrs.get("published_at_source")))
    return {"inserted": True, "time_refined": refine, "publication_evidence": latest_evidence(db, pk)}
