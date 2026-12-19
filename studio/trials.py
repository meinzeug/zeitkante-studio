"""Prospective editorial trials. Mount trial_router(write) on the protected API.

Only experiments.content is written. Production IDs and checked file hashes are
assigned before publication. Evidence is derived from existing publication
records, never from a caller's reported outcome or an unverified archive URL.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import Field, StrictBool, model_validator

from .db import connection
from .observed import _GROWTH
from .schema import Aware, Key, Model, Platform, SHA, Seconds, ShortText
from .store import AGES, SOURCE_PLATFORM
from .weekly import _reach, _sample


class TrialPlan(Model):
    platform: Platform
    channel_id: Key
    series_id: Key
    topic: ShortText
    format: Literal["short", "video", "long"]
    duration_seconds: Seconds
    reach_type: Literal["organic", "paid"]
    source: Key
    hypothesis: ShortText
    change: ShortText
    comparison: ShortText
    test_variant: ShortText
    control_variant: ShortText
    metric: Literal["subscribers_per_1000_views", "followers_per_1000_views"]
    age_hours: Annotated[int, Field(strict=True)]
    per_arm: Annotated[int, Field(strict=True, ge=1, le=50)] = 5
    starts_at: Aware
    ends_at: Aware
    review_at: Aware
    stop_criterion: ShortText

    @model_validator(mode="after")
    def consistent(self):
        target = "subscribers_per_1000_views" if self.platform == "youtube" else "followers_per_1000_views"
        if self.metric != target or self.source not in SOURCE_PLATFORM or SOURCE_PLATFORM[self.source] not in (None, self.platform):
            raise ValueError("Quelle oder Zielkennzahl passt nicht zur Plattform.")
        if self.test_variant.casefold() == self.control_variant.casefold():
            raise ValueError("Test und Kontrolle benötigen verschiedene Schnittvarianten.")
        if self.age_hours not in AGES or self.ends_at <= self.starts_at:
            raise ValueError("Ungültiges Messalter oder Veröffentlichungsfenster.")
        if self.review_at - self.ends_at < timedelta(hours=self.age_hours):
            raise ValueError("Die Prüfung muss auch das letzte Messfenster einschließen.")
        return self


class TrialAssignment(Model):
    arm: Literal["test", "control"]
    production_id: UUID
    file_sha256: SHA


class TrialClose(Model):
    state: Literal["completed", "inconclusive"]
    stop_triggered: StrictBool
    result: ShortText
    alternative: ShortText


def _now(db):
    return db.execute("SELECT clock_timestamp() AS t").fetchone()["t"]


def _read(db, trial_id, *, locked=False):
    row = db.execute("""
        SELECT content FROM experiments WHERE id = %s AND content->>'record_type' = 'trial_v1'
    """ + (" FOR UPDATE" if locked else ""), (trial_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Versuchsplan nicht gefunden.")
    trial = row["content"]
    if locked and trial["state"] != "planned":
        raise HTTPException(409, "Der Abschluss ist unveränderlich.")
    return trial


def _save(db, trial_id, trial):
    encoded = jsonable_encoder(trial)
    db.execute("UPDATE experiments SET content = %s WHERE id = %s", (Jsonb(encoded), trial_id))
    return dict(encoded, id=str(trial_id))


def _plan(db, data):
    if not db.execute("SELECT 1 FROM series WHERE id = %s", (data.series_id,)).fetchone():
        raise HTTPException(422, "Unbekannte Reihe.")
    now = _now(db)
    if data.starts_at <= now:
        raise HTTPException(422, "Den Versuch vor Beginn des Veröffentlichungsfensters planen.")
    trial_id = uuid4()
    record = dict(data.model_dump(mode="json"), record_type="trial_v1", state="planned",
                  registered_at=now.isoformat(), assignments=[], evidence_video_ids=[], result=None)
    db.execute("INSERT INTO experiments(id, created_at, content) VALUES (%s, %s, %s)",
               (trial_id, now, Jsonb(record)))
    return dict(record, id=str(trial_id))


def _assign(db, trial_id, data):
    trial = _read(db, trial_id, locked=True)
    ref = data.model_dump(mode="json")
    assignments = trial["assignments"]
    for entry in assignments:
        if all(entry[k] == value for k, value in ref.items()):
            return dict(trial, id=str(trial_id))
        if entry["production_id"] == ref["production_id"] or entry["file_sha256"] == ref["file_sha256"]:
            raise HTTPException(409, "Produktion oder Export ist bereits zugeordnet.")
    if sum(e["arm"] == data.arm for e in assignments) >= trial["per_arm"]:
        raise HTTPException(409, "Die geplante Gruppengröße ist erreicht.")
    # Publication registration also locks this production row. Recheck for a
    # confirmed publication after taking the lock to serialize concurrent calls.
    check = db.execute("""
        SELECT p.variant, p.briefing->>'series_id' AS series_id, p.briefing->>'platform' AS platform,
               p.briefing->>'format' AS format, c.duration_seconds, c.checked_at
        FROM productions p JOIN export_checks c ON c.production_id = p.id
        WHERE p.id = %s AND c.file_sha256 = %s AND c.status = 'passed'
        FOR UPDATE OF p, c
    """, (data.production_id, data.file_sha256)).fetchone()
    if not check or not check["duration_seconds"]:
        raise HTTPException(409, "Für diese Produktion und Datei fehlt eine bestandene Exportprüfung.")
    if (check["variant"] != trial[data.arm+"_variant"] or check["platform"] != trial["platform"]
            or check["series_id"] != trial["series_id"] or check["format"] not in (None, trial["format"])
            or not .8 * trial["duration_seconds"] <= check["duration_seconds"] <= 1.2 * trial["duration_seconds"]):
        raise HTTPException(409, "Reihe, Plattform, Format, Variante oder Laufzeit widerspricht dem Plan.")
    now = _now(db)
    if now >= datetime.fromisoformat(trial["ends_at"]) or check["checked_at"] > now:
        raise HTTPException(409, "Zuordnung außerhalb des zulässigen Zeitfensters.")
    if db.execute("SELECT 1 FROM publications WHERE production_id = %s OR file_sha256 = %s",
                  (data.production_id, data.file_sha256)).fetchone():
        raise HTTPException(409, "Bereits veröffentlichte Fassungen sind nicht nachträglich zuordenbar.")
    assignments.append(dict(ref, assigned_at=now.isoformat(), checked_at=check["checked_at"].isoformat()))
    return _save(db, trial_id, trial)


def _records(db, trial, now):
    refs = trial["assignments"]
    by_export = defaultdict(list)
    for row in db.execute("""
        SELECT c.production_id, c.file_sha256, c.status, c.checked_at, c.duration_seconds AS checked_duration,
               p.linked_at, v.id, v.kind, v.video_id, v.platform, v.channel_id, v.format, v.topic,
               v.duration_seconds, v.published_at, v.attributes->>'reach_type' AS reach_type,
               v.attributes->'paid' AS paid
        FROM export_checks c JOIN publications p USING (production_id, file_sha256)
        JOIN videos v ON v.id = p.video_pk WHERE c.production_id = ANY(%s::uuid[])
    """, ([r["production_id"] for r in refs],)):
        by_export[str(row["production_id"]), row["file_sha256"]].append(row)
    observations = defaultdict(list)
    age = trial["age_hours"]
    tolerance = 0
    ids = [row["id"] for entries in by_export.values() for row in entries]
    for row in db.execute("""
        SELECT o.video_pk, v.published_at, o.metric, o.value, o.definition, o.source, o.as_of, o.fetched_at
        FROM observations o JOIN videos v ON v.id = o.video_pk AND v.platform = o.platform
             AND v.channel_id = o.channel_id
        WHERE o.video_pk = ANY(%s::bigint[]) AND o.scope = 'video' AND o.unit = 'count'
          AND o.source = %s AND o.metric IN ('views', %s) AND o.kind = 'cumulative'
          AND o.period_start IS NULL AND o.period_end IS NULL AND o.position_seconds IS NULL
          AND o.period_from_on IS NULL AND o.period_through_on IS NULL
          AND o.as_of <= o.fetched_at AND o.fetched_at <= %s AND o.age_hours BETWEEN %s AND %s
          AND abs(EXTRACT(epoch FROM o.as_of - v.published_at) - o.age_hours*3600) < .001
    """, (ids, trial["source"], _GROWTH[trial["platform"]], now, age-tolerance, age+tolerance)):
        observations[row["video_pk"]].append(row)
    return by_export, observations


def _reason(v, trial, ref, now):
    if (v["status"] != "passed" or v["checked_at"] != datetime.fromisoformat(ref["checked_at"])
            or not v["checked_duration"]):
        return "Prüfbefund der zugeordneten Datei wurde verändert oder fehlt."
    if v["kind"] != "VIDEO" or any(v[k] != trial[k] for k in ("platform", "channel_id", "format", "topic")):
        return "Plattform, Kanal, Format oder Thema weicht ab."
    if not v["duration_seconds"] or abs(v["duration_seconds"] - v["checked_duration"]) > 1:
        return "Beitragsdauer fehlt oder weicht vom geprüften Export ab."
    if _reach(v) != trial["reach_type"]:
        return "Reichweitenart fehlt oder weicht vom Plan ab."
    published = v["published_at"]
    if (not published or not datetime.fromisoformat(trial["starts_at"]) <= published < datetime.fromisoformat(trial["ends_at"])
            or not datetime.fromisoformat(ref["assigned_at"]) < published <= v["linked_at"] <= now):
        return "Veröffentlichungszeit fehlt oder widerspricht dem Plan oder der Zuordnung."
    if now - published < timedelta(hours=trial["age_hours"]):
        return "Geplanter Messzeitpunkt ist noch nicht erreicht."
    return None


def _assessment(db, trial):
    if trial["state"] != "planned":
        return trial["assessment"]
    now = _now(db)
    by_export, observations = _records(db, trial, now)
    arms = {"test": [], "control": []}
    reasons = []
    definitions, lengths = set(), []
    if now < datetime.fromisoformat(trial["review_at"]):
        reasons.append("Prüftermin noch nicht erreicht.")
    for ref in trial["assignments"]:
        rows = by_export[ref["production_id"], ref["file_sha256"]]
        evidence = dict(ref, sample=None, reason=None)
        arms[ref["arm"]].append(evidence)
        if len(rows) != 1:
            evidence["reason"] = "Keine eindeutige bestätigte Veröffentlichung für diese Datei."
            continue
        v, = rows
        evidence.update(archive_id=v["id"], video_id=v["video_id"], published_at=v["published_at"],
                        duration_seconds=v["duration_seconds"], reach_type=_reach(v))
        evidence["reason"] = _reason(v, trial, ref, now)
        if evidence["reason"]:
            continue
        lengths.append(v["duration_seconds"])
        sample, conflict = _sample(observations[v["id"]], trial["platform"], trial["age_hours"])
        if sample:
            definitions.add((sample["definition"], sample["views_definition"]))
            evidence["sample"] = sample
        else:
            evidence["reason"] = ("Widersprüchliche Beobachtungen." if conflict else
                                  "Kein eindeutiges Wertepaar mit belegtem Messalter.")
    if len(definitions) > 1:
        reasons.append("Zähldefinitionen unterscheiden sich.")
    if lengths and max(lengths) > 1.2 * min(lengths):
        reasons.append("Die Laufzeiten unterscheiden sich um mehr als 20 Prozent.")
    totals = {}
    for arm, entries in arms.items():
        valid = [e["sample"] for e in entries if e["sample"]]
        if len(valid) < max(5, trial["per_arm"]):
            reasons.append(("Test" if arm == "test" else "Kontrolle") +
                           " benötigt vollständige Belege für die geplante Gruppe und mindestens fünf Fälle.")
        usable = valid and len(definitions) == 1
        absolute = sum(x["absolute"] for x in valid) if usable else None
        views = sum(x["views"] for x in valid) if usable else None
        totals[arm] = dict(expected=trial["per_arm"], assigned=len(entries), paired=len(valid),
                           absolute=absolute, views=views, rate=1000 * absolute / views if usable else None,
                           median=median(1000 * x["absolute"] / x["views"] for x in valid) if usable else None,
                           evidence=entries)
    delta = None if reasons else totals["test"]["rate"] - totals["control"]["rate"]
    return dict(assessed_at=now, metric=trial["metric"], age_hours=trial["age_hours"], source=trial["source"],
                can_complete=not reasons, reasons=reasons, arms=totals, delta_per_1000=delta,
                interpretation="Beschreibender Vergleich. Keine automatische Änderung an Regeln oder Rhythmus.")


def _close(db, trial_id, data):
    trial = _read(db, trial_id, locked=True)
    assessment = _assessment(db, trial)
    if data.state == "completed" and (data.stop_triggered or not assessment["can_complete"]):
        raise HTTPException(409, "Abbruchkriterium oder unvollständige Belege. Nur ein unklarer Abschluss ist möglich.")
    if data.state == "inconclusive":
        assessment["can_complete"] = False
        assessment["delta_per_1000"] = None
        assessment["reasons"].append("Abbruchkriterium erfüllt." if data.stop_triggered
                                     else "Redaktionelle Bewertung offen.")
    ids = [e["video_id"] for arm in assessment["arms"].values() for e in arm["evidence"] if e["sample"]]
    trial.update(data.model_dump(mode="json"), closed_at=assessment["assessed_at"],
                 assessment=assessment, evidence_video_ids=ids)
    return _save(db, trial_id, trial)


def trial_router(write):
    """Include on the existing role-protected router before app.include_router(api)."""
    router = APIRouter(prefix="/trials", tags=["Schnittversuche"])
    writer = [Depends(write)]

    @router.post("", dependencies=writer)
    def create_trial(data: TrialPlan):
        with connection() as db:
            return _plan(db, data)

    @router.get("/{trial_id}")
    def get_trial(trial_id: UUID):
        with connection() as db:
            return dict(_read(db, trial_id), id=str(trial_id))

    @router.post("/{trial_id}/assignments", dependencies=writer)
    def assign_trial(trial_id: UUID, data: TrialAssignment):
        with connection() as db:
            return _assign(db, trial_id, data)

    @router.get("/{trial_id}/assessment")
    def assess_trial(trial_id: UUID):
        with connection() as db:
            return _assessment(db, _read(db, trial_id))

    @router.post("/{trial_id}/close", dependencies=writer)
    def close_trial(trial_id: UUID, data: TrialClose):
        with connection() as db:
            return _close(db, trial_id, data)

    return router
