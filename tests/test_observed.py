"""Synthetic report fixtures. No production data or external requests."""
from datetime import date, datetime, timedelta, timezone
import os

from psycopg.conninfo import conninfo_to_dict
import pytest

from studio.db import connection, migrate
from studio.observed import _summarize, observed_reports


FETCHED = datetime(2026, 3, 31, 12, tzinfo=timezone.utc)
DAY = date(2026, 3, 29)
SUBS = "subscribers_gained"


def count(pk, metric, value, definition=None):
    return dict(video_pk=pk, metric=metric, value=value, definition=definition or metric)


def test_weighted_rate_median_coverage_and_real_zero():
    rows = [count(1, "views", 100), count(1, SUBS, 4), count(1, SUBS, 4),
            count(2, "views", 900), count(2, SUBS, 0), count(3, "views", 20),
            count(4, SUBS, 50), count(5, "views", 0), count(5, SUBS, 12)]
    result, = _summarize({}, rows, SUBS)
    assert (result["eligible"], result["paired"], result["excluded_conflicts"]) == (5, 2, 0)
    assert (result["absolute"], result["views"], result["rate"], result["median"]) == (4, 1000, 4, 20)
    assert result["video_ids"] == [1, 2]
    zero, = _summarize({}, [count(1, SUBS, 0), count(1, "views", 50)], SUBS)
    assert zero["rate"] == zero["median"] == zero["absolute"] == 0


def test_conflicts_excluded_before_separating_definitions():
    rows = [count(1, "views", 100), count(1, SUBS, 1),
            count(2, "views", 100), count(2, SUBS, 1, "other growth"),
            count(3, "views", 200, "other views"), count(3, SUBS, 9),
            count(4, "views", 100), count(4, SUBS, 1), count(4, SUBS, 2),
            count(5, "views", 100), count(5, SUBS, 1), count(5, "views", 100, "other views"),
            count(6, "views", 100), count(6, "views", 0), count(6, SUBS, 4)]
    items = list(_summarize({}, rows, SUBS))
    assert len(items) == 3
    assert all(item["eligible"] == 6 and item["excluded_conflicts"] == 3 for item in items)
    assert {(item["definition"], item["views_definition"]): item["video_ids"] for item in items} == {
        (SUBS, "views"): [1], ("other growth", "views"): [2], (SUBS, "other views"): [3]}


def test_no_growth_or_no_usable_denominator():
    assert list(_summarize({}, [count(1, "views", 100)], SUBS)) == []
    for invalid in (0, -5, 2.5, 2**53, float("nan"), float("inf")):
        item, = _summarize({}, [count(1, SUBS, 1), count(1, "views", invalid)], SUBS)
        assert item["paired"] == 0 and item["video_ids"] == []
        assert all(item[k] is None for k in ("rate", "median", "views", "absolute"))


@pytest.fixture
def db(monkeypatch):
    url = os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("An isolated PostgreSQL test socket is required.")
    options = conninfo_to_dict(url)
    assert options.get("dbname") == "zeitkante_core_test" and options.get("host", "").startswith("/tmp/")
    assert not options.get("hostaddr") and "," not in options["host"]
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("STUDIO_MODE", "test")
    migrate()
    with connection() as conn:
        # Shadow both tables for this connection, including when the regular
        # application suite also uses this isolated cluster.
        conn.execute("CREATE TEMP TABLE videos (LIKE public.videos INCLUDING ALL)")
        conn.execute("CREATE TEMP TABLE observations (LIKE public.observations INCLUDING ALL)")
        yield conn


def video(db, key, platform="youtube", channel="test", fmt="short"):
    return db.execute("""
        INSERT INTO videos (platform,channel_id,video_id,url,published_on,title,kind,format)
        VALUES (%s,%s,%s,'https://example.test/','2026-03-01','Test',%s,%s) RETURNING id
    """, (platform, channel, key, "PHOTO" if fmt == "photo" else "VIDEO", fmt)).fetchone()["id"]


def record(db, pk, metric, value, **extra):
    row = dict(platform="youtube", channel_id="test", scope="video", unit="count",
               kind="cumulative", source="youtube_studio", fetched_at=FETCHED, as_of=None,
               period_start=None, period_end=None, period_from_on=None, period_through_on=None,
               video_pk=pk, metric=metric, value=value)
    row.update(extra)
    db.execute("""
        INSERT INTO observations (platform,channel_id,video_pk,metric,value,definition,unit,scope,
                                  kind,source,fetched_at,as_of,period_start,period_end,
                                  period_from_on,period_through_on,signature)
        VALUES (%(platform)s,%(channel_id)s,%(video_pk)s,%(metric)s,%(value)s,%(metric)s,%(unit)s,
                %(scope)s,%(kind)s,%(source)s,%(fetched_at)s,%(as_of)s,%(period_start)s,%(period_end)s,
                %(period_from_on)s,%(period_through_on)s,gen_random_uuid()::text)
    """, row)


def test_report_sql_uses_exact_fetch_snapshot_and_period(db):
    pk = video(db, "first")
    period = dict(kind="interval", period_from_on=DAY, period_through_on=DAY)
    earlier = FETCHED - timedelta(seconds=1)
    for fields in ({}, period, {**period, "period_from_on": DAY - timedelta(days=1)},
                   {**period, "period_through_on": DAY + timedelta(days=1)},
                   {"as_of": earlier}, {"as_of": earlier, "fetched_at": earlier},
                   {"source": "csv"}):
        record(db, pk, "views", 200, **fields)
        record(db, pk, SUBS, 2, **fields)
    record(db, pk, SUBS, 10, fetched_at=FETCHED + timedelta(seconds=1))
    record(db, pk, "views", 1, as_of=FETCHED)
    items = observed_reports(db, "youtube")["items"]
    assert len(items) == 8
    assert items[0]["paired"] == 0 and items[0]["rate"] is None
    assert items[-1]["fetched_at"] == earlier
    assert all(item["video_ids"] == [pk] and item["rate"] == 10 for item in items[1:])
    assert sum(item["kind"] == "interval" for item in items) == 3
    assert all(item["source"] and item["format"] == "short" for item in items)


def test_report_sql_isolates_accounts_and_ignores_other_scopes_and_units(db):
    primary = video(db, "one")
    second = video(db, "two", channel="second")
    other_format = video(db, "three", fmt="video")
    photo = video(db, "four", fmt="photo")
    clip = video(db, "five", platform="tiktok")
    for pk, fields in ((primary, {}), (second, {"channel_id": "second"}), (other_format, {}),
                       (photo, {}), (None, {"scope": "channel"}), (primary, {"kind": "estimate"}),
                       (primary, {"unit": "percent"}), (primary, {"channel_id": "mismatch"}),
                       (primary, {"kind": "interval", "period_start": FETCHED - timedelta(days=1),
                                  "period_end": FETCHED}), (primary, {"period_start": FETCHED})):
        record(db, pk, "views", 100, **fields)
        record(db, pk, SUBS, 1 if not fields or pk == second else 9, **fields)
    record(db, primary, "net_subscribers", 900)
    for name, value in (("views", 500), ("followers_gained", 1), (SUBS, 10)):
        record(db, clip, name, value, platform="tiktok", source="tiktok_studio")
    items = observed_reports(db, "youtube")["items"]
    assert len(items) == 3
    assert {(item["channel_id"], item["format"], item["rate"]) for item in items} == {
        ("test", "short", 10), ("test", "video", 10), ("second", "short", 10)}
    assert all(item["paired"] == item["eligible"] == 1 for item in items)
    tiktok, = observed_reports(db, "tiktok")["items"]
    assert tiktok["video_ids"] == [clip] and tiktok["rate"] == 2
