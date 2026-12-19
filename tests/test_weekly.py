"""Only synthetic fixtures in an isolated cluster. Never query external services."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
import pytest

from studio.db import connection, migrate
from studio.weekly import weekly_report
from studio.schema import BERLIN


NOW = datetime(2026, 4, 4, 10, tzinfo=timezone.utc)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


@pytest.fixture
def db(monkeypatch):
    url = os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set STUDIO_TEST_DATABASE_URL for the synthetic report fixtures.")
    options = conninfo_to_dict(url)
    assert options.get("dbname") == "zeitkante_core_test" and options.get("host", "").startswith("/tmp/")
    assert not options.get("hostaddr") and "," not in options["host"] and not options.get("service")
    assert Path(options["host"]).resolve().is_relative_to("/tmp")
    for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("STUDIO_MODE", "test")
    migrate()
    with connection() as conn:
        conn.execute("CREATE TEMP TABLE videos (LIKE public.videos INCLUDING ALL)")
        conn.execute("CREATE TEMP TABLE observations (LIKE public.observations INCLUDING ALL)")
        conn.execute("CREATE TEMP TABLE experiments (LIKE public.experiments INCLUDING ALL)")
        yield conn


def post(db, *, platform="youtube", published=NOW-3*DAY, channel="test", topic="Budget",
         duration=60, fmt="short", reach="organic"):
    attributes = {"reach_type": reach} if reach else {}
    return db.execute("""
        INSERT INTO videos (platform, channel_id, video_id, url, title, kind, format, topic,
                            duration_seconds, published_at, published_on, attributes)
        VALUES (%s, %s, gen_random_uuid()::text, 'https://example.test/', 'Synthetic', %s, %s,
                %s, %s, %s, %s, %s) RETURNING *
    """, (platform, channel, "PHOTO" if fmt == "photo" else "VIDEO", fmt, topic,
          duration, published, (published or NOW-3*DAY).astimezone(BERLIN).date(), Jsonb(attributes))).fetchone()


def observe(db, video, metric, value, *, hours=24, **changes):
    stamp = (video["published_at"] or NOW-3*DAY) + timedelta(hours=hours)
    row = dict(video_pk=video["id"], platform=video["platform"], channel=video["channel_id"],
               metric=metric, value=value, definition=metric, source=video["platform"]+"_studio",
               as_of=stamp, fetched_at=stamp, age_hours=hours, kind="cumulative", unit="count",
               scope="video", period_from_on=None, period_through_on=None)
    row.update(changes)
    db.execute("""
        INSERT INTO observations (platform, channel_id, video_pk, metric, value, definition, unit,
                                  scope, kind, source, as_of, fetched_at, age_hours, signature,
                                  period_from_on, period_through_on)
        VALUES (%(platform)s, %(channel)s, %(video_pk)s, %(metric)s, %(value)s, %(definition)s,
                %(unit)s, %(scope)s, %(kind)s, %(source)s, %(as_of)s, %(fetched_at)s,
                %(age_hours)s, gen_random_uuid()::text, %(period_from_on)s, %(period_through_on)s)
    """, row)


def pair(db, video, views=100, gained=1, **fields):
    growth = "subscribers_gained" if video["platform"] == "youtube" else "followers_gained"
    observe(db, video, "views", views, **fields)
    observe(db, video, growth, gained, **fields)


def test_different_weeks_exact_counts_median_and_negative_difference(db):
    for i in range(5):
        pair(db, post(db, published=NOW-10*DAY), gained=3)
        pair(db, post(db, duration=60+i), views=600 if i == 0 else 100, gained=0 if i == 0 else 1)
    pair(db, post(db, platform="tiktok"), gained=2)
    post(db)  # A missed measurement must still appear in the coverage denominator.
    results = weekly_report(db, now=NOW)
    assert results["period_start"] == NOW - 7*DAY and results["period_end"] == NOW
    youtube, tiktok = (results["platforms"][p] for p in ("youtube", "tiktok"))
    assert youtube["status"] == "descriptive" and youtube["coverage"]["eligible"] == 6
    current, = youtube["cohorts"]
    assert current["eligible"] == 6 and current["paired"] == 5
    assert (current["absolute"], current["views"], current["rate"], current["median"]) == (4, 1000, 4, 10)
    assert current["previous"]["paired"] == 5 and current["previous"]["rate"] == 30
    assert current["delta_per_1000"] == -26 and current["source"] == "youtube_studio"
    assert current["data_as_of"] == NOW - 2*DAY
    assert all(s["age_hours"] == 24 and s["as_of"] == s["fetched_at"] for s in current["evidence"])
    assert tiktok["status"] == "hypothesis" and tiktok["cohorts"][0]["rate"] == 20
    assert tiktok["cohorts"][0]["delta_per_1000"] is None
    assert tiktok["metric"] == "followers_gained" and youtube["metric"] == "subscribers_gained"
    for r in (youtube, tiktok):
        assert r["alternative"] and r["target"] and r["open_question"] and not r["rules_changed"]
        assert r["next_test"]["stop_criterion"] and r["next_change"] == r["next_test"]["change"]


def test_reject_cross_fetch_unknown_age_wrong_period_conflicts_and_future_data(db):
    for changes in ({"source": "csv"}, {"as_of": None}, {"age_hours": None}, {"age_hours": 22.5},
                    {"hours": 24.5}, {"fetched_at": NOW-HOUR}, {"fetched_at": NOW+HOUR},
                    {"channel": "another"}, {"kind": "estimate"}, {"unit": "percent"},
                    {"scope": "channel", "video_pk": None},
                    {"kind": "interval", "period_from_on": NOW.date(), "period_through_on": NOW.date(),
                     "age_hours": None}):
        video = post(db)
        observe(db, video, "views", 100)
        observe(db, video, "subscribers_gained", 2, **changes)
    for fields in ({"hours": 24.01}, {"hours": 72}, {"fetched_at": NOW+HOUR}, {"as_of": None}, {"age_hours": None}):
        pair(db, post(db), **fields)
    conflict = post(db)
    pair(db, conflict)
    observe(db, conflict, "subscribers_gained", 2)
    wrong = post(db)
    observe(db, wrong, "views", 100)
    observe(db, wrong, "net_subscribers", 9)
    observe(db, wrong, "followers_gained", 11)
    pair(db, post(db), views=0)
    result = weekly_report(db, now=NOW)["platforms"]["youtube"]
    assert result["status"] == "inconclusive" and result["keep"] is None and not result["cohorts"]
    assert result["coverage"]["paired"] == 0 and result["coverage"]["excluded_conflicts"] == 1
    assert result["coverage"]["missing"] == result["coverage"]["eligible"] - 1


def test_date_only_photos_and_28_day_maturity_instead_of_upload_week(db):
    pair(db, post(db, fmt="photo"))
    pair(db, post(db, published=None))
    post(db, published=NOW-HOUR)
    old = post(db, published=NOW-30*DAY)
    pair(db, old, gained=0, hours=672)
    pair(db, post(db, published=NOW-35*DAY), hours=672)  # Previous week's endpoint.
    r = weekly_report(db, now=NOW, age_hours=672)["platforms"]["youtube"]
    assert r["published_video_count"] == 2
    assert r["coverage"]["without_time"] == 1 and r["coverage"]["not_due"] == 1
    assert r["coverage"]["eligible"] == r["coverage"]["paired"] == 1
    group, = r["cohorts"]
    assert group["video_ids"] == [old["id"]] and group["absolute"] == group["rate"] == group["median"] == 0
    assert group["previous"]["paired"] == 1 and group["delta_per_1000"] is None


def test_distinct_cohorts_and_closest_snapshot(db):
    first = post(db)
    pair(db, first, gained=99, hours=23)
    pair(db, first, gained=0, hours=24)
    pair(db, first, gained=99, hours=25)
    for options in ({"channel": "other"}, {"topic": "School"}, {"duration": 73}, {"fmt": "video"},
                    {"reach": "paid"}, {"reach": None}, {"duration": None}, {"topic": None}):
        pair(db, post(db, **options))
    pair(db, post(db), source="csv")
    different = post(db)
    observe(db, different, "views", 100, definition="Other definition")
    observe(db, different, "subscribers_gained", 1)
    r = weekly_report(db, now=NOW)["platforms"]["youtube"]
    assert r["coverage"]["paired"] == 11 and r["coverage"]["missing_metadata"] == 2
    assert len(r["cohorts"]) == 9 and all(c["paired"] == 1 for c in r["cohorts"])
    assert {c["reach"] for c in r["cohorts"]} == {"organic", "paid", "unknown"}
    current = next(c for c in r["cohorts"] if first["id"] in c["video_ids"])
    assert current["absolute"] == 0 and current["video_ids"] == [first["id"]]


def test_experiment_notes_never_become_rules_or_facts(db):
    for state, result in (("completed", "Unverified conclusion"), ("inconclusive", "No usable outcome")):
        content = {"platform": "youtube", "state": state, "review_at": NOW.isoformat(), "result": result}
        db.execute("INSERT INTO experiments(id, created_at, content) VALUES (gen_random_uuid(), %s, %s)",
                   (NOW - 20*DAY, Jsonb(content)))
    before = db.execute("SELECT * FROM experiments ORDER BY id").fetchall()
    report = weekly_report(db, now=NOW)
    assert report == weekly_report(db, now=NOW)
    assert db.execute("SELECT * FROM experiments ORDER BY id").fetchall() == before
    youtube = report["platforms"]["youtube"]
    assert {e["state"] for e in youtube["experiments"]} == {"completed", "inconclusive"}
    assert youtube["keep"] is None and youtube["status"] == "inconclusive"
    assert "Unverified" not in youtube["next_change"] and not report["platforms"]["tiktok"]["experiments"]


def test_invalid_age_or_naive_time_rejected_before_query():
    for value in (0, 12, 24.5, True):
        with pytest.raises(ValueError):
            weekly_report(None, age_hours=value, now=NOW)
    with pytest.raises(ValueError):
        weekly_report(None, now=NOW.replace(tzinfo=None))


def test_plans_preserved_with_evidence_check_and_no_inferred_assignment(db):
    first, second = post(db), post(db)
    pair(db, first)
    pair(db, second)
    content = {"platform": "youtube", "state": "planned", "review_at": (NOW+DAY).isoformat(),
               "change": "Frage einblenden", "metric": "shares", "comparison": "Gleiche Reihe",
               "evidence_video_ids": [first["video_id"], second["video_id"]]}
    db.execute("INSERT INTO experiments VALUES (gen_random_uuid(), %s, %s)", (NOW-10*DAY, Jsonb(content)))
    check = weekly_report(db, now=NOW)["platforms"]["youtube"]
    assert check["next_change"] == content["change"] and check["next_test"]["target"] == "shares"
    assert check["next_test"]["stop_criterion"] is None and check["next_test"]["age_hours"] is None
    evidence = check["experiments"][0]["evidence_check"]
    assert evidence["one_cohort"] and evidence["archive_ids"] == [first["id"], second["id"]]
    db.execute("UPDATE experiments SET content = %s",
               (Jsonb(dict(content, evidence_video_ids=[first["video_id"], first["video_id"], "unmatched"])),))
    evidence = weekly_report(db, now=NOW)["platforms"]["youtube"]["experiments"][0]["evidence_check"]
    assert not evidence["one_cohort"] and evidence["duplicates"] == evidence["unmatched_in_window"] == 1


def test_conflicting_refetch_and_four_prior_pairs_are_never_ranked(db):
    for i in range(5):
        pair(db, post(db))
        if i < 4:
            pair(db, post(db, published=NOW-10*DAY))
    ambiguous = post(db)
    pair(db, ambiguous)
    pair(db, ambiguous, gained=12, fetched_at=NOW-HOUR)
    result = weekly_report(db, now=NOW)["platforms"]["youtube"]
    assert result["coverage"]["excluded_conflicts"] == 1
    group, = result["cohorts"]
    assert group["paired"] == 5 and group["previous"]["paired"] == 4
    assert group["status"] == "hypothesis" and group["delta_per_1000"] is None
