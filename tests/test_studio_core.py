from datetime import datetime, timedelta, timezone
import os

import pytest
from psycopg.conninfo import conninfo_to_dict
from fastapi.testclient import TestClient

from studio.app import app
from studio.db import connection, migrate
from studio.store import comparable_factor, quote_flags

R={"Authorization":"Bearer "+ "r"*32}
W={"Authorization":"Bearer "+ "w"*32}
D=datetime(2026,12,10,10,tzinfo=timezone.utc)

def iso(x):
    return x.isoformat()

@pytest.fixture
def client(monkeypatch):
    url=os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set STUDIO_TEST_DATABASE_URL to an isolated test PostgreSQL database.")
    options=conninfo_to_dict(url)
    assert options.get("dbname")=="zeitkante_core_test" and options.get("host","").startswith("/tmp/") and not options.get("hostaddr"), "Refusing to reset any non-test database"
    monkeypatch.setenv("DATABASE_URL",url)
    monkeypatch.setenv("STUDIO_MODE","test")
    monkeypatch.setenv("STUDIO_READ_TOKEN","r"*32)
    monkeypatch.setenv("STUDIO_WRITE_TOKEN","w"*32)
    monkeypatch.setenv("STUDIO_ADMIN_USER","studio_test")
    monkeypatch.setenv("STUDIO_ADMIN_PASSWORD","x"*32)
    with TestClient(app) as c:
        with connection() as db:
            db.execute("""DELETE FROM observations; DELETE FROM videos; DELETE FROM export_checks; DELETE FROM productions;
                DELETE FROM briefs; DELETE FROM ideas; DELETE FROM experiments; DELETE FROM source_ingests""")
        yield c

def video(i="zt1",kind="VIDEO",date=D,topic="Testfrage"):
    return {"platform":"tiktok","channel_id":"@test","video_id":i,
            "url":"https://www.tiktok.com/@test/video/"+i+"?utm_source=abc&si=test",
            "source_url":"https://example.test/debate?id=42&gclid=discard",
            "source_id":"rede42","published_at":iso(date),"title":"Test-Fotos" if kind=="PHOTO" else "Testrede "+i,
            "duration_seconds":0 if kind=="PHOTO" else 60,"kind":kind,
            "format":"photo" if kind=="PHOTO" else "short","topic":topic,
            "source_segments":[{"start_seconds":10,"end_seconds":30}]}

def metric(v, name="views", value=100, hours=24, fetched=None, source="metricool"):
    seen=D+timedelta(hours=hours) if hours is not None else None
    return {"platform":"tiktok","channel_id":"@test","video_id":v,"metric":name,"value":value,
            "definition":"Plattformdefinition "+name,"unit":"count","source":source,
            "as_of":iso(seen) if seen else None,"fetched_at":iso(fetched or D+timedelta(hours=(hours or 72),minutes=1))}

def add(client, payload, expected=200):
    r=client.post("/api/v1/videos",headers=W,json={"videos":payload})
    assert r.status_code==expected,r.text
    return r.json()

def observe(client, payload, expected=200):
    r=client.post("/api/v1/measurements",headers=W,json={"measurements":payload})
    assert r.status_code==expected,r.text
    return r.json()

def test_auth_document_dashboard(client):
    for path in ("/","/openapi.json","/docs","/assets/studio.js","/api/v1/health","/api/v1/videos"):
        r=client.get(path)
        assert r.status_code==401
        assert r.headers["cache-control"]=="no-store"
    auth=("studio_test","x"*32)
    r=client.get("/",auth=auth)
    assert r.status_code==200 and "Redaktionsstudio" in r.text and "viewport" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert client.get("/api/v1/health",headers=R).json()["data_mode"]=="test"
    assert client.get("/openapi.json",auth=auth).json()["paths"]["/api/v1/briefing"]
    assert client.post("/api/v1/videos",headers=R,json={"videos":[video()]}).status_code==403
    assert client.post("/api/v1/videos",auth=auth,json={"videos":[video()]}).status_code==403
    assert client.get("/assets/../requirements.txt",auth=auth).status_code==404

def test_idempotent_archive_56plus4_and_missing_versus_zero(client):
    payload=[video(f"t{i}") for i in range(56)]+[video(f"p{i}","PHOTO") for i in range(4)]
    assert add(client,payload)["inserted"]==60
    assert add(client,payload)["matched"]==60
    other=dict(payload[0],url="https://www.tiktok.com/@test/video/t0?fbclid=xyz")
    assert add(client,[other])["matched"]==1
    stats=[metric("t0","views",0,hours=None),metric("t0","completion_rate",None,hours=None)]
    assert observe(client,stats)=={"inserted":1,"duplicates":0,"unknown":1}
    assert observe(client,stats)=={"inserted":0,"duplicates":1,"unknown":1}
    c=client.get("/api/v1/coverage?platform=tiktok&source=metricool&include_missing=true",headers=R).json()["tiktok"]
    s=c["sources"]["metricool"]
    assert (c["video_count"],c["photo_count"])==(56,4)
    assert (s["metrics"]["views"]["available"],s["metrics"]["completion_rate"]["available"])==(1,0)
    assert s["last_known_as_of"] is None
    assert len(s["metrics"]["views"]["missing_video_ids"])==55
    r=client.get("/api/v1/videos?q=Testrede+t0",headers=R).json()["items"][0]
    assert r["url"].endswith("/t0") and r["source_url"].endswith("?id=42")
    diagnosis=client.get(f"/api/v1/videos/{r['id']}/diagnosis",headers=R).json()
    assert diagnosis["time_intervals"] is None
    b=client.get("/api/v1/briefing?platform=tiktok&age_hours=24",headers=R).json()
    assert b["sample_size"]==0 and b["metrics"]["followers_per_1000_views"]["value"] is None
    assert "kein Beleg" in b["next_test"]["reason"]

def test_csv_preview_column_mapping_and_error_atomicity(client):
    body={"content":"id,name,url,when\na,Beispiel,https://example.test/a,2026-12-10T10:00:00Z\na,Dublette,https://example.test/a,2026-12-10T10:00:00Z\n","mapping":{"video_id":"id","title":"name","published_at":"when"},"defaults":{"platform":"tiktok","channel_id":"@test"}}
    p=client.post("/api/v1/videos/import",headers=W,json=body).json()
    assert p["valid_rows"]==1 and p["duplicate_rows"]==[3]
    assert client.get("/api/v1/videos",headers=R).json()["total"]==0
    assert client.post("/api/v1/videos/import",headers=W,json={**body,"preview":False}).json()["inserted"]==1
    bad={**body,"preview":False,"content":body["content"]+"b,Fehler,https://example.test/b,2026-12-10\n"}
    assert client.post("/api/v1/videos/import",headers=W,json=bad).status_code==422
    assert client.get("/api/v1/videos",headers=R).json()["total"]==1

def test_group_rate_correct_pairing_cumulative_and_delays(client):
    add(client,[video("high"),video("low"),video("other"),video("zero")])
    stats=[metric("high","views",50000),metric("high","followers_gained",1000),
           metric("low","views",500000),metric("low","followers_gained",200),
           metric("zero","views",0),metric("zero","followers_gained",2000),
           metric("other","views",200000,hours=None),metric("other","followers_gained",250)]
    assert observe(client,stats)["inserted"]==8
    b=client.get("/api/v1/briefing?platform=tiktok&topic=Testfrage&format=short&age_hours=24",headers=R).json()
    r=b["metrics"]["followers_per_1000_views"]
    assert r["value"]==pytest.approx(1000*1200/550000) and r["median"]==pytest.approx((20+.4)/2)
    assert (r["n"],r["absolute"],r["views"])==(2,1200,550000)
    assert b["data_status"]=="datenbasis_begrenzt"
    id=add(client,[video("timeline")])["ids"][0]
    observe(client,[metric("timeline","views",100,1),metric("timeline","views",160,6),metric("timeline","views",None,24)])
    d=client.get(f"/api/v1/videos/{id}",headers=R).json()
    assert d["latest_cumulative"][0]["value"]==160 and d["latest_cumulative"][0]["delta"]==60
    observe(client,[metric("timeline","views",100,6,fetched=D+timedelta(days=2))])
    amended=client.get(f"/api/v1/videos/{id}",headers=R).json()["latest_cumulative"][0]
    assert amended["value"]==100 and amended["delta"]==0 and amended["correction_delta"]==-60
    observe(client,[dict(metric("timeline","views",900,24),age_hours=1)],422)
    observe(client,[dict(metric("timeline","returning_viewers",15,24),scope="channel",video_id=None)])
    channel=client.get("/api/v1/coverage?platform=tiktok",headers=R).json()["tiktok"]["channel_observations"]
    assert channel[0]["metric"]=="returning_viewers" and channel[0]["value"]==15

def test_factor_and_conservative_quote_flag(client):
    assert comparable_factor(12000,[4000]*5)==3
    assert comparable_factor(12000,[0]*5) is None
    assert comparable_factor(12000,[4000]*4) is None
    source={"start_seconds":15,"end_seconds":40,"original_quote":"Das wird nicht beschlossen.","edited_quote":"Das wird beschlossen."}
    assert quote_flags([source])[0]["markers"]==["nicht"]
    add(client,[video()])
    i=client.post("/api/v1/ideas",headers=W,json={"title":"Testfrage","audience_question":"Wurde es entschieden?",
       "next_step":"Plenarprotokoll prüfen", "source_id":"rede42","stage":"debate",
       "source_segments":[source],"series_id":"der-wortlaut"}).json()
    assert i["stage"]=="debate" and i["rights"]=="pending"
    assert i["possible_duplicates"][0]["overlaps"]==[{"start_seconds":15,"end_seconds":30}]
    assert client.get("/api/v1/series",headers=R).json()["items"][0]["episodes"][0]["id"]==i["id"]
    b=client.get("/api/v1/briefing?platform=tiktok&topic=Testfrage&age_hours=24",headers=R).json()
    assert b["audience_question"]=="Wurde es entschieden?"
    p=client.post("/api/v1/productions",headers=W,json={"briefing_id":b["briefing_id"],"variant":"O-Ton",
       "source_url":"https://example.test/debate", "source_segments":[source]}).json()
    assert p["decisions"]["context_flags"]
    d=client.get("/api/v1/productions/"+p["production_id"],headers=R).json()
    assert d["production"]["briefing"]==b

def test_actual_hash_gate_scheduling_and_no_old_bucket_backfill(client):
    url="/api/v1/"
    b=client.get(url+"briefing?platform=youtube&format=short",headers=R).json()
    p=client.post(url+"productions",headers=W,json={"briefing_id":b["briefing_id"],"variant":"O-Ton"}).json()
    pid=p["production_id"]; chk=url+"productions/"+pid+"/checks"
    def post_check(hash,length):
        r=client.post(chk,headers=W,json={"file_sha256":hash,"status":"passed","duration_seconds":length,
           "checks":[{"name":"Untertitel","status":"passed","message":"Testfixture","start_seconds":0,"end_seconds":3}]})
        assert r.status_code==200,r.text
    post_check("f"*64,186)
    payload={"production_id":pid,"file_sha256":"f"*64,"platform":"youtube","channel_id":"UCtest",
         "video_id":"ABC12345678","url":"https://youtu.be/ABC12345678","published_at":iso(D),"title":"Test"}
    assert client.post(url+"publications",headers=W,json=payload).status_code==409
    post_check("e"*64,180)
    assert client.post(url+"publications",headers=W,json={**payload,"file_sha256":"d"*64}).status_code==409
    payload["file_sha256"]="e"*64
    r=client.post(url+"publications",headers=W,json=payload)
    assert r.status_code==200,r.text
    assert [j["age_hours"] for j in r.json()["jobs"]]==[1,6,24,72,168,672]
    assert client.post(url+"publications",headers=W,json=payload).json()["linked_new"] is False
    r=client.post(url+"measurement-jobs/claim?limit=1",headers=W)
    assert r.status_code==200,r.text
    jobs=r.json()
    assert jobs["items"][0]["age_hours"]==1
    second=client.post(url+"measurement-jobs/claim?limit=1",headers=W).json()
    assert second["items"][0]["id"]!=jobs["items"][0]["id"]
    sample=dict(metric("ABC12345678","views",250,hours=None,source="youtube_studio"),platform="youtube",channel_id="UCtest")
    observe(client,[sample])
    j=jobs["items"][0]
    finish=f"measurement-jobs/{j['id']}/finish?lease_id={jobs['lease_id']}"
    done=client.post(url+finish,headers=W,json={}).json()
    assert done["state"]=="pending"
    assert client.post(url+finish,headers=W,json={}).status_code==409
    second_job=second["items"][0]
    timely=dict(metric("ABC12345678","views",73,6,source="youtube_studio"),platform="youtube",channel_id="UCtest")
    observe(client,[timely])
    finish=f"measurement-jobs/{second_job['id']}/finish?lease_id={second['lease_id']}"
    assert client.post(url+finish,headers=W,json={}).json()["state"]=="done"
    migrate()
    assert len(client.get(url+"measurement-jobs",headers=R).json()["items"])==6

def test_test_live_database_mode_guard(client,monkeypatch):
    monkeypatch.setenv("STUDIO_MODE","live")
    with pytest.raises(RuntimeError,match="Test- und Live-Datenbank"):
        migrate()


def test_auth_precedes_parsing_and_retention_points(client):
    assert client.post("/api/v1/measurements",content="{broken").status_code==401
    assert client.post("/api/v1/measurements",headers=R,content="{broken").status_code==403
    def chunks():
        for _ in range(13):
            yield b" " * 250_000
    assert client.post("/api/v1/measurements",headers={**W,"Content-Type":"application/json"},content=chunks()).status_code==413
    id=add(client,[video("curve")])["ids"][0]
    points=[dict(metric("curve","retention_curve",100-i,24),unit="percent",position_seconds=i) for i in (0,10,20)]
    assert observe(client,points)["inserted"]==3
    assert observe(client,points)["duplicates"]==3
    observe(client,[dict(points[0],position_seconds=1000)],422)
    view=client.get(f"/api/v1/videos/{id}/diagnosis?hours=24",headers=R).json()
    assert [p["position_seconds"] for p in view["time_intervals"]["points"]]==[0,10,20]
    assert view["time_intervals_reason"] is None


def day_only(id="calendar-1", day="2026-12-10"):
    return {**video(id), "published_at":None, "published_on":day, "published_at_precision":"date"}


def test_calendar_publication_archive_filters_and_measurements(client):
    date_id=add(client,[day_only()])["ids"][0]
    exact_id=add(client,[video("exact-same-day")])["ids"][0]
    newer=day_only("day-newer","2026-12-11")
    add(client,[newer])
    stable=add(client,[day_only()])
    assert stable["matched"]==1 and stable["ids"]==[date_id]
    detail=client.get(f"/api/v1/videos/{date_id}",headers=R).json()
    assert detail["video"]["published_at"] is None
    assert detail["video"]["published_on"]=="2026-12-10"
    assert detail["video"]["published_at_precision"]=="date"
    exact=client.get(f"/api/v1/videos/{exact_id}",headers=R).json()["video"]
    assert exact["published_at_precision"]=="exact" and exact["published_on"]=="2026-12-10"
    assert exact["published_at"].startswith("2026-12-10T10:00:00")
    archive=client.get("/api/v1/videos",headers=R).json()["items"]
    assert [v["video_id"] for v in archive]==["day-newer","exact-same-day","calendar-1"]
    filtered=client.get("/api/v1/videos",headers=R,params={
        "since":"2026-12-10T00:00:00+01:00","until":"2026-12-10T23:59:59.999999+01:00"
    }).json()["items"]
    assert [v["video_id"] for v in filtered]==["exact-same-day","calendar-1"]
    within_hours=client.get("/api/v1/videos",headers=R,params={
        "since":"2026-12-10T10:00:00+01:00","until":"2026-12-10T12:00:00+01:00"
    }).json()["items"]
    assert [v["video_id"] for v in within_hours]==["exact-same-day"]
    sample=metric("calendar-1","views",43)
    assert observe(client,[sample])["inserted"]==1
    observe(client,[dict(sample,age_hours=24)],422)
    observe(client,[dict(sample,as_of="2026-12-09T15:00:00+00:00")],422)
    observations=client.get(f"/api/v1/videos/{date_id}",headers=R).json()["measurements"]
    assert len(observations)==1 and observations[0]["age_hours"] is None and observations[0]["as_of"]
    coverage=client.get("/api/v1/coverage?platform=tiktok",headers=R).json()["tiktok"]
    assert coverage["date_only_video_count"]==2
    assert coverage["sources"]["metricool"]["metrics"]["views"]["available"]==1
    assert client.get("/api/v1/briefing?platform=tiktok&age_hours=24",headers=R).json()["sample_size"]==0
    diagnosis=client.get(f"/api/v1/videos/{date_id}/diagnosis?hours=24",headers=R).json()
    assert diagnosis["status"]=="nur_veroeffentlichungsdatum" and "unbekannt" in diagnosis["time_intervals_reason"]
    assert client.get("/api/v1/measurement-jobs",headers=R).json()["items"]==[]


def test_calendar_upgrade_preserves_identity_berlin_day_and_exact_data(client):
    item=day_only("summer-1","2026-07-14")
    id=add(client,[item])["ids"][0]
    # The UTC date differs from the Berlin calendar day during summer time.
    exact_at="2026-07-13T22:30:00Z"
    assert add(client,[{**item,"published_at":exact_at,"published_at_precision":"exact"}])["ids"]==[id]
    assert add(client,[item])["matched"]==1
    r=client.get(f"/api/v1/videos/{id}",headers=R).json()["video"]
    assert r["published_on"]=="2026-07-14" and r["published_at_precision"]=="exact"
    assert r["published_at"].startswith("2026-07-13T22:30:00")
    add(client,[day_only("summer-1","2026-07-13")],409)
    add(client,[{**item,"published_on":"2026-07-13","published_at":exact_at,"published_at_precision":"exact"}],422)
    add(client,[{**item,"published_at":exact_at}],422)
    add(client,[{**item,"published_on":None}],422)
    add(client,[{**item,"published_at":exact_at,"published_at_precision":"exact","title":"Verified"}])
    later=dict(metric("summer-1"),as_of="2026-07-14T22:30:00Z",fetched_at="2026-07-14T22:31:00Z")
    assert observe(client,[later])["inserted"]==1
    assert client.get("/api/v1/briefing?platform=tiktok&age_hours=24",headers=R).json()["sample_size"]==1


def test_calendar_publication_job_requires_exact_timestamp(client):
    item={**day_only("oldYTshort"),"platform":"youtube","channel_id":"UCsynthetic","url":"https://youtu.be/oldYTshort"}
    id=add(client,[item])["ids"][0]
    b=client.get("/api/v1/briefing?platform=youtube&format=short",headers=R).json()
    p=client.post("/api/v1/productions",headers=W,json={"briefing_id":b["briefing_id"],"variant":"O-Ton"}).json()
    pid=p["production_id"]
    checksum="a"*64
    r=client.post(f"/api/v1/productions/{pid}/checks",headers=W,
                  json={"file_sha256":checksum,"status":"passed","duration_seconds":60,
                        "checks":[{"name":"synthetisch","status":"passed"}]})
    assert r.status_code==200,r.text
    payload={"production_id":pid,"file_sha256":checksum,"platform":"youtube",
             "channel_id":"UCsynthetic","video_id":"oldYTshort","url":"https://youtu.be/oldYTshort"}
    assert client.post("/api/v1/publications",headers=W,json={**payload,"published_at":None}).status_code==422
    assert client.post("/api/v1/publications",headers=W,json={**payload,"published_at":"2026-12-11T00:00:00Z"}).status_code==409
    assert client.get("/api/v1/measurement-jobs",headers=R).json()["items"]==[]
    reply=client.post("/api/v1/publications",headers=W,json={**payload,"published_at":iso(D)})
    assert reply.status_code==200,reply.text
    data=reply.json()
    assert data["archive_id"]==id and len(data["jobs"])==6
    assert data["jobs"][0]["due_at"].startswith("2026-12-10T11:00:00")


def test_calendar_csv_and_older_exact_insert_compatibility(client):
    r=client.post("/api/v1/videos/import",headers=W,json={
        "content":"id,title,url,datum\\ncsv-day,Fall,https://example.test/a,2026-12-19\\n".replace("\\n","\n"),
        "mapping":{"video_id":"id","published_on":"datum"},"defaults":{"platform":"youtube","channel_id":"UCsynthetic"},
        "preview":False,
    })
    assert r.status_code==200,r.text
    assert client.get(f"/api/v1/videos/{r.json()['ids'][0]}",headers=R).json()["video"]["published_at"] is None
    with connection() as db:
        # Legacy exact-only INSERT column list still works during version transition.
        x=db.execute("""INSERT INTO videos(platform,channel_id,video_id,url,published_at,title,kind,format)
                        VALUES ('youtube','UCsynthetic','old-schema-write','https://example.test/legacy',%s,'Test','VIDEO','short')
                        RETURNING published_on,published_at_precision""",(D,)).fetchone()
        assert x["published_on"].isoformat()=="2026-12-10" and x["published_at_precision"]=="exact"
