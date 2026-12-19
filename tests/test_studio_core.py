from base64 import b64decode
from datetime import datetime, timedelta, timezone
import os

import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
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

def synthetic_checks():
    names=("duration","portrait","black_start","bars","audio_track","silent_start","outro_voice",
           "framing","captions","sources","logo","outro_visual","source_audio","youtube_short_limit","content_id")
    return [{"name":name,"status":"passed","message":"Testfixture","start_seconds":0,"end_seconds":3} for name in names]


@pytest.mark.parametrize(("decisions","expected"), [
    ({},200),
    ({"rights":"pending","variants":[{"type":"originalton"}]},200),
    ({"rights":"pending","variants":[{"type":"originalton"}],
      "context_flags":[{"status":"offen","reason":"Quellenrechte prüfen"}]},200),
    ({"rights":"not_granted"},409),
    ({"rights":"verified","variants":[{"type":"originalton"}],
      "context_flags":[{"segment":0,"status":"offen","reason":"Wortlaut prüfen"}]},409),
    ({"rights":"pending","context_flags":[{"status":"offen","reason":"Quellenrechte prüfen"},
      {"segment":0,"status":"offen","reason":"Wortlaut prüfen"}]},409),
])
def test_internal_publication_link_needs_no_separate_rights_document(client,decisions,expected):
    url="/api/v1/"
    b=client.get(url+"briefing?platform=youtube&format=short",headers=R).json()
    p=client.post(url+"productions",headers=W,json={"briefing_id":b["briefing_id"],"variant":"O-Ton",
        "decisions":decisions}).json()
    pid=p["production_id"]; digest="d"*64
    # The current API derives context flags. Restore the exact old stored
    # flags to exercise compatibility rather than pretending it trusts input.
    if "context_flags" in decisions:
        with connection() as db:
            db.execute("UPDATE productions SET decisions=%s WHERE id=%s",(Jsonb(decisions),pid))
    report={"file_sha256":digest,"status":"passed","duration_seconds":75,"checks":synthetic_checks()}
    assert client.post(url+"productions/"+pid+"/checks",headers=W,json=report).status_code==200
    r=client.post(url+"publications",headers=W,json={"production_id":pid,"file_sha256":digest,
        "platform":"youtube","channel_id":"UCtest","video_id":"ABC12345678","url":"https://youtu.be/ABC12345678",
        "published_at":iso(D),"title":"Test"})
    assert r.status_code==expected,r.text
    if expected==200:
        assert [j["age_hours"] for j in r.json()["jobs"]]==[1,6,24,72,168,672]
        saved=client.get(url+"productions/"+pid,headers=R).json()["production"]["decisions"]
        assert saved.get("rights")==decisions.get("rights")


def test_actual_hash_gate_scheduling_and_no_old_bucket_backfill(client):
    url="/api/v1/"
    b=client.get(url+"briefing?platform=youtube&format=short",headers=R).json()
    p=client.post(url+"productions",headers=W,json={"briefing_id":b["briefing_id"],"variant":"O-Ton"}).json()
    pid=p["production_id"]; chk=url+"productions/"+pid+"/checks"
    def post_check(hash,length):
        r=client.post(chk,headers=W,json={"file_sha256":hash,"status":"passed","duration_seconds":length,
           "checks":synthetic_checks()})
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
    # Even a separately reported snapshot timestamp exactly at the one-hour
    # slot does not turn a calendar range into an hourly count.
    calendar=dict(sample,kind="interval",period_from_on="2026-12-10",period_through_on="2026-12-10",
                  as_of=iso(D+timedelta(hours=1)))
    observe(client,[sample,calendar])
    j=jobs["items"][0]
    finish=f"measurement-jobs/{j['id']}/finish?lease_id={jobs['lease_id']}"
    done=client.post(url+finish,headers=W,json={}).json()
    assert done["state"]=="pending" and done["matching_observations"]==0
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
                        "checks":synthetic_checks()})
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


def test_archive_coverage_and_source_filters_apply_before_pagination(client):
    add(client,[video("known"),video("unknown",topic="Anderes"),video("none",topic=None),
                dict(video("photo","PHOTO"),source_url=None),
                dict(video("yt"),platform="youtube",channel_id="UCtest",url="https://youtu.be/yt")])
    observe(client,[metric("known",value=0),metric("known","followers_gained",0),
                    metric("unknown",hours=None),metric("unknown","subscribers_gained",hours=None),
                    dict(metric("unknown","followers_gained",hours=None),kind="estimate"),
                    dict(metric("none","followers_gained"),scope="channel",video_id=None),
                    dict(metric("yt","subscribers_gained",source="youtube_studio"),platform="youtube",channel_id="UCtest")])

    def page(**params):
        response=client.get("/api/v1/videos",headers=R,params=params)
        assert response.status_code==200,response.text
        return response.json()

    def ids(**params):
        return {v["video_id"] for v in page(**params)["items"]}

    assert ids(kind="PHOTO")==ids(has_source=False)=={"photo"}
    assert ids(kind="VIDEO")==ids(has_source=True)=={"known","unknown","none","yt"}
    assert ids(coverage="measured")=={"known","unknown","yt"}
    assert ids(coverage="unmeasured")=={"none"}
    assert ids(coverage="undated")==ids(coverage="missing_growth")=={"unknown","none"}
    assert ids(coverage="dated")=={"known","yt"}
    assert ids(kind="PHOTO",coverage="unmeasured")==set()
    assert ids(platform="tiktok",format="short",coverage="measured",topic="Anderes",q="unknown")=={"unknown"}
    assert ids(platform="youtube",coverage="missing_growth")==set()
    result=page(coverage="dated",sort="title",limit=1,offset=1)
    assert result["total"]==2 and len(result["items"])==1
    assert set(result["topics"])=={"Testfrage","Anderes"}
    by_id={v["video_id"]:v for v in page()["items"]}
    assert by_id["known"]["measurement_count"]==2 and by_id["known"]["has_growth"] is True
    assert by_id["known"]["last_as_of"] and by_id["unknown"]["last_as_of"] is None
    assert by_id["none"]["measurement_count"]==0 and by_id["none"]["has_growth"] is False
    assert by_id["photo"]["measurement_count"] is None and by_id["photo"]["has_growth"] is None
    detail=client.get(f"/api/v1/videos/{by_id['known']['id']}",headers=R).json()
    assert detail["video"]==by_id["known"]
    for bad in [{"kind":"INVALID"},{"coverage":"invalid"}]:
        assert client.get("/api/v1/videos",headers=R,params=bad).status_code==422


# Locally generated, solid white 2x1 grayscale JPEG, independent of any post.
WHITE_JPEG=b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIs"
    "IxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAIBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAB//EABQQAQAA"
    "AAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8Af3//2Q=="
)


def test_authenticated_local_previews_only(client,tmp_path,monkeypatch):
    folder=tmp_path/"previews"
    monkeypatch.setenv("STUDIO_PREVIEW_DIR",str(folder))
    ids=add(client,[video("-valid_1"),video("photo","PHOTO"),video(".."),
                    dict(video("other"),attributes={"preview_url":"https://example.test/untrusted.jpg"})])["ids"]
    urls=[f"/api/v1/videos/{i}/preview" for i in ids]
    assert client.get(urls[0],headers=R).status_code==404
    folder.mkdir()
    for key in ["-valid_1","photo",".."]:
        (folder/f"tiktok-{key}.jpg").write_bytes(WHITE_JPEG)
    assert client.get(urls[0]).status_code==401
    assert client.get(urls[0],headers=R).content==WHITE_JPEG
    result=client.get(urls[1],auth=("studio_test","x"*32))
    assert result.status_code==200 and result.headers["content-type"]=="image/jpeg"
    assert result.headers["x-content-type-options"]=="nosniff" and result.headers["cache-control"]=="no-store"
    assert client.get(urls[2],headers=R).status_code==404
    assert client.get(urls[3],headers=R,params={"url":"https://example.test/untrusted.jpg"}).status_code==404
    previews={v["id"]:v["preview_url"] for v in client.get("/api/v1/videos",headers=R).json()["items"]}
    assert [previews[i] for i in ids]==[urls[0],urls[1],None,None]
    assert client.get(f"/api/v1/videos/{ids[1]}",headers=R).json()["video"]["preview_url"]==urls[1]
    assert client.get("/api/v1/videos/0/preview",headers=R).status_code==404


def test_invalid_previews_fail_closed(client,tmp_path,monkeypatch):
    folder=tmp_path/"previews"
    folder.mkdir()
    monkeypatch.setenv("STUDIO_PREVIEW_DIR",str(folder))
    item=add(client,[video("broken")])["ids"][0]
    url=f"/api/v1/videos/{item}/preview"
    file=folder/"tiktok-broken.jpg"
    for content in [b"",b"<html>",b"\xff\xd8bad\xff\xd9",WHITE_JPEG[:-3],
                    WHITE_JPEG.replace(b"\xff\xc0\x00\x0b\x08\x00\x01",b"\xff\xc0\x00\x0b\x08\x10\x01"),
                    WHITE_JPEG[:-2]+bytes(2*1024*1024)+WHITE_JPEG[-2:]]:
        file.write_bytes(content)
        assert client.get(url,headers=R).status_code==404
    file.unlink()
    outside=tmp_path/"outside.jpg"
    outside.write_bytes(WHITE_JPEG)
    file.symlink_to(outside)
    assert client.get(url,headers=R).status_code==404
    assert client.get("/api/v1/videos",headers=R).json()["items"][0]["preview_url"] is None
    file.unlink()
    os.mkfifo(file)
    assert client.get(url,headers=R).status_code==404
    file.unlink()
    file.write_bytes(WHITE_JPEG)
    alias=tmp_path/"alias"
    alias.symlink_to(folder,target_is_directory=True)
    monkeypatch.setenv("STUDIO_PREVIEW_DIR",str(alias))
    assert client.get(url,headers=R).status_code==404


def test_draft_index_links_only_matching_stored_briefings(client):
    url="/api/v1/productions"
    assert client.get(url).status_code==401
    assert client.get(url,headers=R).json()=={"items":[]}
    assert client.get(url,headers=R,params={"briefing_id":"invalid"}).status_code==422
    for platform in ["tiktok","youtube"]:
        bid=client.get("/api/v1/briefing",headers=R,params={"platform":platform,"topic":"Fall"}).json()["briefing_id"]
        draft={"briefing_id":bid,"variant":"O-Ton","source_url":"https://example.test/fall","decisions":{"note":"intern"}}
        assert client.post(url,headers=R,json=draft).status_code==403
        created=client.post(url,headers=W,json=draft).json()
        rows=client.get(url,headers=R,params={"briefing_id":bid}).json()["items"]
        assert len(rows)==1 and rows[0]["id"]==created["production_id"] and rows[0]["briefing_id"]==bid
        assert rows[0]["platform"]==platform and rows[0]["topic"]=="Fall"
        assert set(rows[0])=={"id","briefing_id","variant","source_url","created_at","platform","topic"}
    assert len(client.get(url,headers=R).json()["items"])==2


def test_briefing_links_exact_idea_or_archive_source(client):
    def brief(**params):
        return client.get("/api/v1/briefing",headers=R,params={"platform":"tiktok",**params})

    ideas=[]
    for i in [1,2]:
        body={"title":"Test_%","audience_question":f"Frage {i}?","source_url":f"https://example.test/{i}",
              "next_step":"Prüfen","source_segments":[{"start_seconds":i,"end_seconds":i+1}]}
        ideas.append(client.post("/api/v1/ideas",headers=W,json=body).json())
    for i in ideas:
        b=brief(idea_id=i["id"]).json()
        assert b["idea_id"]==i["id"] and b["source_url"]==i["source_url"]
        assert b["source_segments"]==i["source_segments"] and b["audience_question"]==i["audience_question"]
        assert b["hook_variants"][1]["first_words"]==i["audience_question"]
    assert brief(topic="Test_%").json()["source_segments"]==[]
    assert brief(topic="%").json()["source_segments"]==[]
    assert brief(idea_id=ideas[0]["id"],archive_id=1).status_code==422
    assert brief(archive_id=999999).status_code==404
    add(client,[dict(video(),title="A"*400,topic=None)])
    v=client.get("/api/v1/videos",headers=R).json()["items"][0]
    b=brief(archive_id=v["id"]).json()
    assert b["archive_id"]==v["id"] and b["archive_title"]==v["title"]
    assert b["source_segments"]==v["source_segments"] and b["source_url"]==v["source_url"]


def test_legacy_observation_signatures_survive_calendar_migration(client):
    # Synthetic signatures captured before 004, including an exact interval
    # and a position-bearing observation. A replay must match each old row.
    add(client,[video("old")])
    sample=metric("old",value=73)
    batch=[sample,dict(sample,kind="interval",period_start=iso(D),period_end=iso(D+timedelta(days=1))),
           dict(sample,metric="retention_curve",position_seconds=2.5)]
    assert observe(client,batch)["inserted"]==3
    with connection() as db:
        records=db.execute("SELECT signature,period_from_on,period_through_on FROM observations ORDER BY id").fetchall()
    assert [r["signature"] for r in records]==[
        "a5db2e3dbbb673cfa26adce2f853b1774ea4c29a2636d5f3048bf4d64d62e9d4",
        "7332e34ba015b2d279ad1309c20d860e382118a5573509acba84f0663ec5ce8a",
        "3bed649f8a1c74eaba9ff2c8b57e2790d03d011a665fe3519df8c765f040f59a",
    ]
    assert all(r["period_from_on"] is None and r["period_through_on"] is None for r in records)
    migrate()
    assert observe(client,batch)=={"inserted":0,"duplicates":3,"unknown":0}


def test_inclusive_calendar_reports_preserve_days_and_separate_conflicts(client):
    yt=dict(video("testshort01"),platform="youtube",channel_id="UCtest",url="https://youtu.be/testshort01")
    id=add(client,[yt])["ids"][0]
    one=dict(metric("testshort01",value=0,hours=72,source="youtube_studio"),platform="youtube",
             channel_id="UCtest",kind="interval",period_from_on="2026-12-10",period_through_on="2026-12-10")
    two=dict(one,period_through_on="2026-12-11",value=10)
    unknown=dict(two,as_of=None,value=11)
    batch=[one,two,unknown,dict(unknown,fetched_at=iso(D+timedelta(days=4)),value=12)]
    assert observe(client,batch)["inserted"]==4
    assert observe(client,batch)["duplicates"]==4
    def detail():
        return client.get(f"/api/v1/videos/{id}",headers=R).json()
    result=detail()
    assert not result["data_quality"]["conflicting"] and not result["latest_cumulative"]
    assert result["data_quality"]["unknown_as_of"]==2
    for row in result["measurements"]:
        assert row["age_hours"] is None and row["period_start"] is None and row["period_end"] is None
        assert row["period_from_on"]=="2026-12-10" and row["kind"]=="interval"
        assert row["period_through_on"]==("2026-12-10" if row["value"]==0 else "2026-12-11")
    assert client.get("/api/v1/briefing?platform=youtube&age_hours=72",headers=R).json()["sample_size"]==0
    assert observe(client,[dict(one,value=1),dict(unknown,value=18)])["inserted"]==2
    conflicts=detail()["data_quality"]["conflicting"]
    assert len(conflicts)==2
    assert {(c["period_through_on"],tuple(c["values"])) for c in conflicts}=={
        ("2026-12-10",(0,1)),("2026-12-11",(11,18))}
    assert next(c for c in conflicts if c["as_of"] is None)["source"]=="youtube_studio"


def test_invalid_or_mixed_calendar_periods_rejected_atomically(client):
    add(client,[video("mixed")])
    valid=dict(metric("mixed"),kind="interval",period_from_on="2026-12-10",period_through_on="2026-12-11")
    for patch in ({"period_from_on":None},{"period_through_on":None},{"period_from_on":"2026-12-12"},
                  {"period_from_on":"2026-12-10T00:00:00Z"},{"period_through_on":0},
                  {"period_from_on":"1765324800"},{"kind":"cumulative"},{"kind":"estimate"},{"age_hours":24},
                  {"period_start":iso(D)},{"period_end":iso(D)},{"period_start":iso(D),"period_end":iso(D+timedelta(days=1))},
                  {"period_from_on":None,"period_through_on":None}):
        observe(client,[valid,{**valid,**patch}],422)
    assert observe(client,[valid])["inserted"]==1
    for update in ("period_from_on=NULL","period_end=now()","age_hours=24","kind='cumulative'"):
        with pytest.raises(CheckViolation), connection() as db:
            db.execute("UPDATE observations SET "+update)


def test_source_metric_coverage_counts_observations_and_distinct_videos(client):
    add(client,[video("entry"),video("missing"),video("photo","PHOTO")])
    interval=dict(metric("entry",hours=None),kind="interval",period_from_on="2026-12-10",period_through_on="2026-12-11")
    exact=dict(metric("entry",hours=48),kind="interval",period_start=iso(D),period_end=iso(D+timedelta(hours=48)))
    later=D+timedelta(days=5)
    rounded=dict(metric("entry",hours=None,fetched=later),kind="estimate",unit="plays")
    channel=dict(interval,scope="channel",video_id=None)
    other=dict(channel,period_through_on="2026-12-12",value=60)
    correction=dict(other,value=61,fetched_at=iso(later))
    batch=[interval,exact,rounded,channel,other,correction,metric("entry",hours=24),
           metric("photo",hours=96),metric("missing",hours=96,source="manual")]
    assert observe(client,batch)["inserted"]==len(batch)
    result=client.get("/api/v1/coverage?platform=tiktok&source=metricool&include_missing=true",headers=R).json()["tiktok"]
    source=result["sources"]["metricool"]
    stats=source["metrics"]["views"]
    assert (stats["available"],stats["eligible"])==(1,2)
    assert stats["missing_video_ids"]==[{"channel_id":"@test","video_id":"missing"}]
    assert stats["units"]==["count","plays"]
    assert (stats["estimated"],stats["interval_count"],stats["unknown_as_of"])==(1,2,2)
    assert datetime.fromisoformat(stats["last_fetched_at"])==later
    assert datetime.fromisoformat(stats["last_known_as_of"])==D+timedelta(hours=48)
    assert stats["last_known_as_of"]==source["last_known_as_of"]
    absent=source["metrics"]["likes"]
    assert absent["units"]==[] and absent["last_fetched_at"] is None and absent["last_known_as_of"] is None
    assert absent["estimated"]==absent["interval_count"]==absent["unknown_as_of"]==0
    assert [(r["period_through_on"],r["value"]) for r in result["channel_observations"]]==[
        ("2026-12-11",100),("2026-12-12",61)]


def test_reports_exclude_delayed_snapshots_and_disputed_age_pairs(client):
    late,conflict=add(client,[video("late"),video("disputed")])["ids"]
    observe(client,[metric("late",hours=24.01),metric("late","followers_gained",3,24.01),
                    metric("disputed"),metric("disputed",value=125),metric("disputed","followers_gained",2)])
    b=client.get("/api/v1/briefing?platform=tiktok&age_hours=24",headers=R).json()
    assert b["sample_size"]==1 and b["metrics"]["followers_per_1000_views"]["value"] is None
    for pk in [late,conflict]:
        d=client.get(f"/api/v1/videos/{pk}/diagnosis?hours=24",headers=R).json()
        assert next(x for x in d["stages"] if x["metric"]=="views")["value"] is None
        assert len(client.get(f"/api/v1/videos/{pk}",headers=R).json()["measurements"])>=2


def test_weekly_route_keeps_platforms_separate_and_requires_real_slots(client):
    for age in [1,6,24,72,168,672]:
        r=client.get("/api/v1/reports/weekly",params={"age_hours":age},headers=R)
        assert r.status_code==200
        result=r.json()["platforms"]
        assert set(result)=={"youtube","tiktok"}
        for row in result.values():
            assert row["age_hours"]==age and row["tolerance_hours"]==0 and not row["rules_changed"]
            assert row["status"]=="inconclusive"
    assert client.get("/api/v1/reports/weekly?age_hours=12",headers=R).status_code==422
    assert client.get("/api/v1/reports/weekly").status_code==401
    assert client.post("/api/v1/trials",headers=R,json={}).status_code==403


def feed_example(client, precision="minute"):
    old = {**video("Example0001"), "platform":"youtube", "channel_id":"UC" + "S"*22,
           "url":"https://youtu.be/Example0001", "format":"long",
           "attributes":{"published_at_precision":precision, "published_at_source":"Einzelbericht"}}
    if precision=="date":
        old.update(published_at=None, published_on=D.date().isoformat())
    pk = add(client,[old])["ids"][0]
    note = {k:old[k] for k in ("platform","channel_id","video_id")}
    note.update(source="youtube_studio",checked_at=iso(D+timedelta(hours=1)),original_filename="Testclip.mp4",
                published_at=iso(D+timedelta(seconds=7)), time_source="youtube_feed",
                note="Beispiel aus dem Testkanal. Export offen.")
    return f"/api/v1/videos/{pk}",note


@pytest.mark.parametrize("precision",["minute","date"])
def test_feed_proof_is_separate_and_safe_to_replay(client,precision):
    path,note=feed_example(client,precision)
    endpoint=path+"/publication-evidence"
    assert client.get(path,headers=R).json()["publication_evidence"] is None
    assert client.post(endpoint,json=note).status_code==401
    assert client.post(endpoint,json=note,headers=R).status_code==403
    response=client.post(endpoint,json=note,headers=W)
    assert response.status_code==200 and response.json()["time_refined"]
    assert client.post(endpoint,json=note,headers=W).json()["inserted"] is False
    detail=client.get(path,headers=R).json()
    assert detail["publication_evidence"]["linked"] is False
    assert detail["video"]["published_at"]==note["published_at"]
    assert detail["video"]["attributes"]["published_at_source"]=="youtube_feed"
    assert detail["video"]["attributes"]["published_at_precision"]=="second"
    assert client.get("/api/v1/measurement-jobs",headers=R).json()["items"]==[]
    with connection() as db:
        row=db.execute("SELECT * FROM publication_evidence").fetchone()
        assert row["previous_published_at"]==(None if precision=="date" else D)
        assert row["previous_time_source"]=="Einzelbericht"
    for change in ({"note":"abweichende Angabe"},
                   {"original_filename":"andere.mp4","checked_at":iso(D+timedelta(hours=2))}):
        assert client.post(endpoint,json={**note,**change},headers=W).status_code==409


def test_reject_wrong_upload_evidence(client,monkeypatch):
    path,note=feed_example(client)
    for code,changes in [
            (409,{"video_id":"Example0002"}),(409,{"channel_id":"andererKanal"}),
            (409,{"published_at":iso(D+timedelta(minutes=1))}),
            (422,{"original_filename":"../film.mp4"}),(422,{"source":"tiktok_studio"}),
            (422,{"checked_at":"2026-12-10T11:00:00"}),(422,{"published_at":None}),
            (422,{"time_source":None}),(422,{"linked":True}),
            (422,{"checked_at":iso(D-timedelta(seconds=1))}), (422,{"checked_at":iso(datetime.now(timezone.utc)+timedelta(days=1))})]:
        res=client.post(path+"/publication-evidence",headers=W,json={**note,**changes})
        assert res.status_code==code, res.text
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE","/does/not/exist")
    assert client.post(path+"/publication-evidence",headers=W,json=note).status_code==503
    assert client.get(path,headers=R).json()["publication_evidence"] is None


def test_freeze_exact_or_timed_archive(client):
    path,note=feed_example(client,"second")
    assert client.post(path+"/publication-evidence",headers=W,json=note).status_code==409
    with connection() as db:
        db.execute("""UPDATE videos SET attributes='{"published_at_precision":"minute"}'""")
    observe(client,[dict(metric(note["video_id"],source="youtube_studio"),platform="youtube",channel_id=note["channel_id"])])
    assert client.post(path+"/publication-evidence",headers=W,json=note).status_code==409
    assert client.get(path,headers=R).json()["video"]["published_at"]==iso(D)


def test_tiktok_evidence_without_time(client):
    v=video("1000000000000000001")
    v.update(published_at=None,published_on=D.date().isoformat())
    pk=add(client,[v])["ids"][0]
    path=f"/api/v1/videos/{pk}"
    note={k:v[k] for k in ("platform","channel_id","video_id")}
    note.update(source="tiktok_studio",checked_at=iso(D),note="Kein Dateiname belegt.")
    assert client.post(path+"/publication-evidence",headers=W,json={
        **note, "published_at":iso(D), "time_source":"youtube_feed"}).status_code==422
    assert client.post(path+"/publication-evidence",headers=W,json=note).status_code==200
    detail=client.get(path,headers=R).json()
    assert detail["publication_evidence"]["original_filename"] is None
    assert detail["video"]["published_at"] is None
