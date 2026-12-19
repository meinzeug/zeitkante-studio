"""Checked synthetic exports and measurements. No real service or publication."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
import pytest

from studio import trials
from studio.app import StudioSecurity, role, write
from studio.db import connection, migrate


ROOT = "/api/v1/trials"
READER = {"Authorization": "Bearer " + "r"*32}
WRITER = {"Authorization": "Bearer " + "w"*32}
START = datetime(2026, 2, 1, 10, tzinfo=timezone.utc)
DAY = timedelta(days=1)
REVIEW = START+12*DAY
CLOSE = dict(state="completed", stop_triggered=False, result="Niedrigerer Wert dokumentiert.",
             alternative="Sprecherwechsel und unterschiedliche Nachrichtenlage prüfen.")


@pytest.fixture
def setup(monkeypatch):
    url = os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set STUDIO_TEST_DATABASE_URL for isolated synthetic trial fixtures.")
    options = conninfo_to_dict(url)
    assert options.get("dbname") == "zeitkante_core_test" and options.get("host", "").startswith("/tmp/")
    assert not options.get("hostaddr") and "," not in options["host"] and not options.get("service")
    assert Path(options["host"]).resolve().is_relative_to("/tmp")
    for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(key, raising=False)
    for key, value in dict(DATABASE_URL=url, STUDIO_MODE="test", STUDIO_WRITE_TOKEN="w"*32,
                           STUDIO_READ_TOKEN="r"*32, STUDIO_ADMIN_USER="test", STUDIO_ADMIN_PASSWORD="p"*32).items():
        monkeypatch.setenv(key, value)
    migrate()
    clock = [START-DAY]
    monkeypatch.setattr(trials, "_now", lambda db: clock[0])
    app = FastAPI()
    app.add_middleware(StudioSecurity)
    api = APIRouter(prefix="/api/v1", dependencies=[Depends(role)])
    api.include_router(trials.trial_router(write))
    app.include_router(api)
    with connection() as db, TestClient(app) as client:
        for table in ("videos", "experiments", "observations", "productions", "publications", "export_checks"):
            db.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)")

        @contextmanager
        def isolated():
            with db.transaction():
                yield db

        monkeypatch.setattr(trials, "connection", isolated)
        yield client, db, clock


def plan(platform="youtube"):
    return dict(platform=platform, channel_id="test", series_id="der-wortlaut", topic="Schule",
                format="short" if platform == "youtube" else "video", duration_seconds=60,
                reach_type="organic", source=platform+"_studio", hypothesis="Erhöht eine Frage den Zuwachs?",
                change="Frage im ersten Bild", comparison="Gleicher O-Ton-Aufbau ohne Frage",
                test_variant="Frage", control_variant="Titel", age_hours=24, per_arm=5,
                metric=("subscribers" if platform == "youtube" else "followers")+"_per_1000_views",
                starts_at=START.isoformat(), ends_at=(START+10*DAY).isoformat(),
                review_at=REVIEW.isoformat(), stop_criterion="Zweite Änderung am Schnitt")


def send(client, path, body, status=200):
    response = client.post(path, headers=WRITER, json=body)
    assert response.status_code == status, response.text
    return response.json()


def export(db, trial, arm, duration=60):
    production_id, sha = uuid4(), uuid4().hex+uuid4().hex
    brief = {key: trial[key] for key in ("platform", "series_id", "format", "topic")}
    db.execute("""INSERT INTO productions (id, briefing_id, briefing, variant, decisions, created_at)
                  VALUES (%s, gen_random_uuid(), %s, %s, '{}', %s)""",
               (production_id, Jsonb(brief), trial[arm+"_variant"], START-3*DAY))
    db.execute("""INSERT INTO export_checks (production_id, file_sha256, status, duration_seconds, checks, checked_at)
                  VALUES (%s, %s, 'passed', %s, '[]', %s)""", (production_id, sha, duration, START-2*DAY))
    return dict(arm=arm, production_id=str(production_id), file_sha256=sha)


def evidence(db, trial, ref, index=0, duration=60):
    at = START+timedelta(hours=index+1)
    video = db.execute("""
        INSERT INTO videos (platform, channel_id, video_id, url, title, kind, format, topic,
                            duration_seconds, published_at, published_on, attributes)
        VALUES (%s, 'test', gen_random_uuid()::text, 'https://example.test/', 'Synthetic', 'VIDEO', %s,
                'Schule', %s, %s, %s, '{"reach_type":"organic"}') RETURNING id
    """, (trial["platform"], trial["format"], duration, at, at.date())).fetchone()["id"]
    db.execute("INSERT INTO publications (video_pk, production_id, file_sha256, linked_at) VALUES (%s,%s,%s,%s)",
               (video, ref["production_id"], ref["file_sha256"], at+timedelta(minutes=1)))
    growth = "subscribers_gained" if trial["platform"] == "youtube" else "followers_gained"
    for metric, value in (("views", 100), (growth, 1 if ref["arm"] == "test" else 3)):
        db.execute("""
            INSERT INTO observations (platform, channel_id, video_pk, metric, value, definition, unit,
                                      scope, kind, source, as_of, fetched_at, age_hours, signature)
            VALUES (%s,'test',%s,%s,%s,%s,'count','video','cumulative',%s,%s,%s,24,gen_random_uuid()::text)
        """, (trial["platform"], video, metric, value, metric, trial["source"], at+DAY, at+DAY))
    return video


def test_access_and_legacy_experiments_cannot_be_relabelled(setup):
    client, db, _ = setup
    record = send(client, ROOT, plan())
    path = ROOT+"/"+record["id"]
    assert client.get(path).status_code == 401
    assert client.get(path, headers=READER).status_code == 200
    assert client.get(path+"/assessment", auth=("test", "p"*32)).status_code == 200
    for route in (ROOT, path+"/assignments", path+"/close"):
        assert client.post(route, headers=READER, json={}).status_code == 403
        assert client.post(route, auth=("test", "p"*32), json={}).status_code == 403
    legacy = uuid4()
    db.execute("INSERT INTO experiments(id, content) VALUES (%s, %s)", (legacy, Jsonb({"state": "planned"})))
    send(client, ROOT+"/"+str(legacy)+"/close", CLOSE, 404)
    assert db.execute("SELECT content FROM experiments WHERE id=%s", (legacy,)).fetchone()["content"] == {"state":"planned"}


def test_pre_registration_and_plan_validation(setup):
    client, db, _ = setup
    for bad in (dict(starts_at=(START-DAY).isoformat()), dict(starts_at="2026-02-01T10:00"),
                dict(review_at=(START+10*DAY).isoformat()), dict(source="tiktok_studio"),
                dict(metric="followers_per_1000_views"), dict(stop_criterion=""), dict(series_id="missing"),
                dict(control_variant="Frage"), dict(age_hours=4), dict(age_hours=True), dict(per_arm=0),
                dict(result="unverified"), dict(registered_at=START.isoformat())):
        send(client, ROOT, {**plan(), **bad}, 422)
    assert db.execute("SELECT count(*) n FROM experiments").fetchone()["n"] == 0


def test_file_identity_arm_and_prior_publication(setup):
    client, db, clock = setup
    trial = send(client, ROOT, plan())
    path = ROOT+"/"+trial["id"]+"/assignments"
    ref = export(db, trial, "test")
    send(client, path, dict(ref, file_sha256="0"*64), 409)
    send(client, path, dict(ref, arm="control"), 409)
    first = send(client, path, ref)
    assert first == send(client, path, ref)
    assert len(first["assignments"]) == 1
    send(client, path, dict(ref, arm="control"), 409)
    send(client, path, export(db, trial, "control", duration=80), 409)
    used = export(db, trial, "control")
    evidence(db, trial, used)
    clock[0] = START+DAY
    send(client, path, used, 409)
    clock[0] = REVIEW
    send(client, path, export(db, trial, "control"), 409)


@pytest.mark.parametrize("platform", ["youtube", "tiktok"])
def test_negative_outcomes_frozen_with_exact_evidence(setup, platform):
    client, db, clock = setup
    trial = send(client, ROOT, plan(platform))
    path = ROOT+"/"+trial["id"]
    for i in range(10):
        ref = export(db, trial, "test" if i < 5 else "control")
        send(client, path+"/assignments", ref)
        evidence(db, trial, ref, index=i)
    send(client, path+"/close", CLOSE, 409)
    clock[0] = REVIEW
    score = client.get(path+"/assessment", headers=READER).json()
    assert score["can_complete"] and score["delta_per_1000"] == -20
    arm = score["arms"]["test"]
    assert (arm["paired"], arm["absolute"], arm["views"], arm["median"]) == (5, 5, 500, 10)
    assert all(e["sample"]["age_hours"] == 24 and e["file_sha256"] for e in arm["evidence"])
    send(client, path+"/close", dict(CLOSE, stop_triggered=True), 409)
    closed = send(client, path+"/close", CLOSE)
    assert closed["assessment"] == score and closed["result"] == CLOSE["result"]
    assert len(closed["evidence_video_ids"]) == 10 and closed["state"] == "completed"
    db.execute("UPDATE observations SET value=1000")
    assert client.get(path+"/assessment", headers=READER).json() == score
    send(client, path+"/close", dict(CLOSE, result="overwrite"), 409)
    send(client, path+"/assignments", ref, 409)
    assert client.get(path, headers=READER).json() == closed


def test_gaps_and_mismatches_only_allow_inconclusive(setup):
    client, db, clock = setup
    trial = send(client, ROOT, {**plan(), "per_arm": 6})
    path = ROOT+"/"+trial["id"]
    edits = [
        "UPDATE videos SET attributes='{}' WHERE id=%s",
        "UPDATE videos SET attributes='{\"paid\":true}' WHERE id=%s",
        "UPDATE videos SET topic='Fremdes Thema' WHERE id=%s",
        "UPDATE videos SET format='long' WHERE id=%s",
        "UPDATE videos SET duration_seconds=150 WHERE id=%s",
        "UPDATE videos SET published_at=NULL WHERE id=%s",
        "UPDATE observations SET age_hours=NULL WHERE video_pk=%s",
        "UPDATE observations SET as_of=NULL WHERE video_pk=%s",
        "UPDATE observations SET age_hours=24.5 WHERE video_pk=%s",
        "UPDATE observations SET source='manual' WHERE video_pk=%s",
        "UPDATE observations SET fetched_at=fetched_at+interval '1 hour' WHERE video_pk=%s AND metric='views'",
        "UPDATE export_checks SET status='failed' WHERE production_id=(SELECT production_id FROM publications WHERE video_pk=%s)",
    ]
    for i, sql in enumerate(edits):
        ref = export(db, trial, "test" if i < 6 else "control")
        send(client, path+"/assignments", ref)
        db.execute(sql, (evidence(db, trial, ref, index=i),))
    clock[0] = REVIEW
    send(client, path+"/close", CLOSE, 409)
    closed = send(client, path+"/close", dict(CLOSE, state="inconclusive", result="Belege offen."))
    assert closed["state"] == "inconclusive" and closed["assessment"]["delta_per_1000"] is None
    for arm in closed["assessment"]["arms"].values():
        assert arm["paired"] == 0 and arm["rate"] is None and all(e["reason"] for e in arm["evidence"])
    send(client, path+"/close", CLOSE, 409)


def test_different_definitions_and_durations_never_compared(setup):
    client, db, clock = setup
    trial = send(client, ROOT, plan())
    path = ROOT+"/"+trial["id"]
    for i in range(10):
        duration = 50 if i < 5 else 70
        ref = export(db, trial, "test" if i < 5 else "control", duration)
        send(client, path+"/assignments", ref)
        pk = evidence(db, trial, ref, i, duration)
        if i == 0:
            db.execute("UPDATE observations SET definition='Alternative' WHERE video_pk=%s", (pk,))
    clock[0] = REVIEW
    assessment = client.get(path+"/assessment", headers=READER).json()
    assert not assessment["can_complete"] and assessment["delta_per_1000"] is None
    assert len(assessment["reasons"]) == 2 and assessment["arms"]["test"]["rate"] is None
    send(client, path+"/close", CLOSE, 409)


@pytest.mark.parametrize("per_arm", [1, 5])
def test_small_groups_and_explicit_abort_never_give_a_ranking(setup, per_arm):
    client, db, clock = setup
    trial = send(client, ROOT, dict(plan(), per_arm=per_arm))
    path = ROOT+"/"+trial["id"]
    for i in range(2*per_arm):
        ref = export(db, trial, "test" if i < per_arm else "control")
        send(client, path+"/assignments", ref)
        evidence(db, trial, ref, index=i)
    clock[0] = REVIEW
    before = client.get(path+"/assessment", headers=READER).json()
    assert before["can_complete"] is (per_arm == 5)
    if per_arm == 1:
        assert before["delta_per_1000"] is None
        send(client, path+"/close", CLOSE, 409)
    closed = send(client, path+"/close", dict(CLOSE, state="inconclusive", stop_triggered=True,
                                              result="Zweite Änderung am Schnitt festgestellt."))
    assert not closed["assessment"]["can_complete"] and closed["assessment"]["delta_per_1000"] is None
    assert closed["stop_triggered"] and "Abbruchkriterium erfüllt." in closed["assessment"]["reasons"]
    assert closed["assessment"]["arms"]["test"]["paired"] == per_arm
    send(client, path+"/close", CLOSE, 409)
