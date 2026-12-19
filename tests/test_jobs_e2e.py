"""Synthetic publication and job lifecycle. No platform, worker or live database."""
from datetime import datetime, timedelta
from hashlib import sha256
import os
from pathlib import Path

from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
import pytest

from studio.app import app
from studio.db import connection, migrate


API = "/api/v1/"
JOBS = API + "measurement-jobs"
READ = {"Authorization": "Bearer " + "r" * 32}
WRITE = {"Authorization": "Bearer " + "w" * 32}
HOURS = (1, 6, 24, 72, 168, 672)


@pytest.fixture(params=["tiktok", "youtube"])
def platform(request, monkeypatch):
    # A fresh TestClient must be able to start after the previous one shut down.
    # Keep only the test environment and disposable DB across those lifespans.
    url = os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set STUDIO_TEST_DATABASE_URL to an isolated test PostgreSQL database.")
    dsn = conninfo_to_dict(url)
    assert dsn.get("dbname") == "zeitkante_core_test"
    host = dsn.get("host", "")
    assert host.startswith("/tmp/") and "," not in host and Path(host).resolve().is_relative_to("/tmp")
    assert not dsn.get("hostaddr") and not dsn.get("service")
    for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("STUDIO_MODE", "test")
    monkeypatch.setenv("STUDIO_READ_TOKEN", "r" * 32)
    monkeypatch.setenv("STUDIO_WRITE_TOKEN", "w" * 32)
    monkeypatch.setenv("STUDIO_ADMIN_USER", "studio_test")
    monkeypatch.setenv("STUDIO_ADMIN_PASSWORD", "x" * 32)
    migrate()  # Includes the deployment mode guard before any test cleanup.
    with connection() as db:
        db.execute("""DELETE FROM observations; DELETE FROM videos; DELETE FROM export_checks;
                      DELETE FROM productions; DELETE FROM briefs; DELETE FROM source_ingests""")
    return request.param


def post(client, route, payload=None):
    response = client.post(route, headers=WRITE, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def jobs(client):
    response = client.get(JOBS, headers=READ)
    assert response.status_code == 200, response.text
    return {item["age_hours"]: item for item in response.json()["items"]}


def checked_export(client, platform, elapsed):
    # Use the DB clock. For the retry test only the first slot should be due.
    with connection() as db:
        now = db.execute("SELECT date_trunc('second', now()) AS t").fetchone()["t"]
    published = now - elapsed
    tiktok = platform == "tiktok"
    video_id = "1000000000000000001" if tiktok else "TestClip001"
    video = {
        "platform": platform, "channel_id": "@studio_test" if tiktok else "UC" + "S" * 22,
        "video_id": video_id, "published_at": published.isoformat(), "title": "Synthetische Messprobe",
        "url": ("https://www.tiktok.com/@studio_test/video/" if tiktok else "https://youtu.be/") + video_id,
        "duration_seconds": 65, "format": "video",
    }
    brief = client.get(API + "briefing", params={"platform": platform, "format": "video"}, headers=READ)
    assert brief.status_code == 200, brief.text
    draft = post(client, API + "productions", {
        "briefing_id": brief.json()["briefing_id"], "variant": "Test – Originalton",
        "source_url": "https://example.test/quelle",
    })
    pid = draft["production_id"]
    checksum = sha256(("synthetic export " + platform).encode()).hexdigest()
    checks = ["duration", "portrait", "bars", "black_start", "audio_track", "silent_start", "outro_voice",
              "framing", "captions", "sources", "logo", "outro_visual", "source_audio"]
    post(client, API + f"productions/{pid}/checks", {
        "file_sha256": checksum, "status": "passed", "duration_seconds": video["duration_seconds"],
        "checks": [{"name": name, "status": "passed", "message": "Testfixture"} for name in checks],
    })
    return video, {**video, "production_id": pid, "file_sha256": checksum}, published


def snapshot(video, published, hours, value=10):
    stamp = published + timedelta(hours=hours) if hours is not None else None
    return {
        **{key: video[key] for key in ("platform", "channel_id", "video_id")},
        "source": video["platform"] + "_studio", "metric": "views", "value": value,
        "unit": "count", "definition": "Öffentliche Testaufrufe",
        "as_of": stamp.isoformat() if stamp else None,
        "fetched_at": ((stamp or published + timedelta(hours=1)) + timedelta(seconds=30)).isoformat(),
    }


def finish_url(job_id, lease):
    return f"{JOBS}/{job_id}/finish?lease_id={lease['lease_id']}"


def deny_writes(client, route, payload):
    assert client.post(route, json=payload).status_code == 401
    assert client.post(route, headers=READ, json=payload).status_code == 403
    assert client.post(route, auth=("studio_test", "x" * 32), json=payload).status_code == 403


@pytest.mark.parametrize("archived", [False, True], ids=["new", "in-archive"])
def test_six_slots_persist_and_complete_once(platform, archived):
    with TestClient(app) as client:
        video, publication, published = checked_export(client, platform, timedelta(days=29))
        prior_id = post(client, API + "videos", {"videos": [video]})["ids"][0] if archived else None
        deny_writes(client, API + "publications", publication)
        for mismatch in ({"file_sha256": "0" * 64}, {"duration_seconds": 70}, {"format": "short"}):
            rejected = client.post(API + "publications", headers=WRITE, json={**publication, **mismatch})
            assert rejected.status_code == 409, rejected.text
        assert jobs(client) == {}
        first = post(client, API + "publications", publication)
        assert first["linked_new"] is True
        if archived:
            assert first["archive_id"] == prior_id
        assert [j["age_hours"] for j in first["jobs"]] == list(HOURS)
        for job in first["jobs"]:
            assert datetime.fromisoformat(job["due_at"]) == published + timedelta(hours=job["age_hours"])
            assert job["state"] == "pending"
        assert len({j["id"] for j in first["jobs"]}) == len(HOURS)

    with TestClient(app) as client:
        replay = post(client, API + "publications", publication)
        assert replay == {**first, "linked_new": False}
        assert client.get(API + "videos", headers=READ).json()["total"] == 1
        lease = post(client, JOBS + "/claim?limit=6")
        assert {j["id"] for j in lease["items"]} == {j["id"] for j in first["jobs"]}
        assert not post(client, JOBS + "/claim")["items"]
        for job in lease["items"]:
            assert job["platform"] == platform and job["video_id"] == video["video_id"]
            sample = snapshot(video, published, job["age_hours"], value=job["age_hours"])
            assert post(client, API + "measurements", {"measurements": [sample]})["inserted"] == 1
            url = finish_url(job["id"], lease)
            result = post(client, url, {})
            assert result["state"] == "done" and result["matching_observations"] == 1
            assert client.post(url, headers=WRITE, json={}).status_code == 409

    with TestClient(app) as client:
        result = post(client, API + "publications", publication)
        assert result["linked_new"] is False
        assert len(result["jobs"]) == len(HOURS) and set(jobs(client)) == set(HOURS)
        assert all(j["state"] == "done" and j["completed_at"] for j in jobs(client).values())
        assert not post(client, JOBS + "/claim")["items"]


def test_expired_lease_missing_rights_and_late_snapshots(platform):
    with TestClient(app) as client:
        video, publication, published = checked_export(client, platform, timedelta(hours=3))
        post(client, API + "publications", publication)
        deny_writes(client, JOBS + "/claim", None)
        assert all(j["attempts"] == 0 for j in jobs(client).values())
        original = post(client, JOBS + "/claim")
        job, = original["items"]
        assert job["age_hours"] == job["attempts"] == 1
        stale = finish_url(job["id"], original)
        deny_writes(client, stale, {})

    with TestClient(app) as client:
        assert not post(client, JOBS + "/claim")["items"]
        assert jobs(client)[1]["state"] == "leased"
        # Advance only the lease/retry timers. Never alter due_at or evidence.
        with connection() as db:
            db.execute("UPDATE measurement_jobs SET leased_until=now()-interval '1 second' WHERE id=%s", (job["id"],))
        assert client.post(stale, headers=WRITE, json={}).status_code == 409
        lease = post(client, JOBS + "/claim")
        retry, = lease["items"]
        assert retry["id"] == job["id"] and retry["attempts"] == 2
        assert lease["lease_id"] != original["lease_id"]
        assert client.post(stale, headers=WRITE, json={}).status_code == 409
        url = finish_url(job["id"], lease)
        failure = post(client, url, {"reason": "Synthetisch: Leserecht beim Anbieter fehlt."})
        assert failure["state"] == "pending" and failure["matching_observations"] == 0
        assert jobs(client)[1]["last_error"] == failure["reason"]

        def retry_one_hour():
            assert not post(client, JOBS + "/claim")["items"]
            with connection() as db:
                db.execute("UPDATE measurement_jobs SET available_at=now()-interval '1 second' WHERE id=%s", (job["id"],))
            claim = post(client, JOBS + "/claim")
            item, = claim["items"]
            assert item["id"] == job["id"] and item["due_at"] == job["due_at"]
            return finish_url(job["id"], claim)

        pending = retry_one_hour()
        batch = {"measurements": [
            snapshot(video, published, 1, None),  # Unknown value, no usable observation.
            snapshot(video, published, None),    # Fetch time alone is insufficient.
            snapshot(video, published, 2),       # A later snapshot stays at two hours.
            snapshot(video, published, 1 + 5/60),  # Even five minutes later is a distinct snapshot.
            dict(snapshot(video, published, 1), kind="estimate"),
            dict(snapshot(video, published, 1), metric="likes", definition="Test-Likes"),
            dict(snapshot(video, published, 1), unit="percent", definition="Test-Anteil"),
        ]}
        deny_writes(client, API + "measurements", batch)
        assert post(client, API + "measurements", batch) == {"inserted": 6, "duplicates": 0, "unknown": 1}
        missing = post(client, pending, {})
        assert missing["state"] == "pending" and missing["matching_observations"] == 0
        assert jobs(client)[1]["completed_at"] is None

        current = retry_one_hour()
        # A genuine zero for a documented one-hour snapshot is evidence, even
        # when this report was fetched later. Replaying it must not double count.
        sample = dict(snapshot(video, published, 1, 0), fetched_at=(published + timedelta(hours=2)).isoformat())
        assert post(client, API + "measurements", {"measurements": [sample, sample]})["duplicates"] == 1
        result = post(client, current, {})
        assert result["state"] == "done" and result["matching_observations"] == 1
        slots = jobs(client)
        assert slots[1]["attempts"] == 4 and slots[1]["last_error"] is None
        assert all(slots[h]["state"] == "pending" and slots[h]["attempts"] == 0 for h in HOURS[1:])
        assert not post(client, JOBS + "/claim")["items"]


def test_ambiguous_snapshot_cannot_complete_slot(platform):
    with TestClient(app) as client:
        video, publication, published = checked_export(client, platform, timedelta(hours=3))
        post(client, API + "publications", publication)
        claim = post(client, JOBS + "/claim")
        job, = claim["items"]
        samples = [snapshot(video, published, 1, n) for n in (10, 11)]
        assert post(client, API + "measurements", {"measurements": samples})["inserted"] == 2
        result = post(client, finish_url(job["id"], claim), {})
        assert result["state"] == "pending" and result["matching_observations"] == 0
        assert jobs(client)[1]["completed_at"] is None


def test_publication_requires_matching_link_and_complete_stable_proof(platform):
    with TestClient(app) as client:
        video, publication, _ = checked_export(client, platform, timedelta(hours=2))
        pid, digest = publication["production_id"], publication["file_sha256"]
        route = API + f"productions/{pid}/checks"
        for link in (video["url"]+"0", "https://example.test/clip", video["url"].replace("https:", "http:"),
                     video["url"].replace("@studio_test","@other") if platform=="tiktok"
                     else "https://www.youtube.com/watch?v=other&v="+video["video_id"]):
            assert client.post(API+"publications", headers=WRITE, json={**publication,"url":link}).status_code==422
        minimal={"file_sha256":"b"*64,"duration_seconds":65,"status":"passed",
                 "checks":[{"name":"duration","status":"passed","message":"Fixture"}]}
        post(client, route, minimal)
        assert client.post(API+"publications",headers=WRITE,json={**publication,"file_sha256":"b"*64}).status_code==409
        assert jobs(client)=={}
        post(client, API+"publications", publication)
        assert client.post(route,headers=WRITE,json={**minimal,"file_sha256":digest}).status_code==409
        assert post(client, API+"publications", publication)["linked_new"] is False
