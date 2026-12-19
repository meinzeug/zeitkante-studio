"""Synthetic editorial flow on a disposable local PostgreSQL socket only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
import pytest

from studio.app import app
from studio.db import connection, migrate


API = "/api/v1/"
ED = "editorial/"
R = {"Authorization":"Bearer " + "r"*32}
W = {"Authorization":"Bearer " + "w"*32}
AUTH = ("studio_test", "x"*32)
QUESTION = "Gilt das auch für neue Anträge?"
SEEN = "2021-05-04T11:00:00+02:00"
DUE = "2021-05-06T15:00:00+02:00"
SOURCE = "https://example.test/a"
QUOTE = "Das gilt nicht für neue Anträge."
OTHER = "Der Ausschuss berät morgen."


@pytest.fixture
def client(monkeypatch):
    url = os.getenv("STUDIO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set STUDIO_TEST_DATABASE_URL to an isolated test PostgreSQL database.")
    dsn = conninfo_to_dict(url)
    host = dsn.get("host","")
    assert dsn.get("dbname") == "zeitkante_core_test" and not dsn.get("hostaddr") and not dsn.get("service")
    assert host.startswith("/tmp/") and "," not in host and Path(host).resolve().is_relative_to("/tmp")
    for key in ("PGHOSTADDR","PGSERVICE","PGSERVICEFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL",url)
    monkeypatch.setenv("STUDIO_MODE","test")
    monkeypatch.setenv("STUDIO_READ_TOKEN","r"*32)
    monkeypatch.setenv("STUDIO_WRITE_TOKEN","w"*32)
    monkeypatch.setenv("STUDIO_ADMIN_USER",AUTH[0])
    monkeypatch.setenv("STUDIO_ADMIN_PASSWORD",AUTH[1])
    with TestClient(app) as c:
        with connection() as db:
            series=db.execute("SELECT id,content FROM series").fetchall()
            db.execute("""DELETE FROM audience_questions; DELETE FROM videos; DELETE FROM export_checks;
                          DELETE FROM productions; DELETE FROM briefs; DELETE FROM ideas""")
        try:
            yield c
        finally:
            with connection() as db:
                db.execute("DELETE FROM audience_questions")
                for row in series:
                    db.execute("UPDATE series SET content=%s WHERE id=%s", (Jsonb(row["content"]),row["id"]))


def get(c,path,**query):
    result=c.get(API+path,headers=R,params=query)
    assert result.status_code==200,result.text
    return result.json()


def save(c,path,data,method="POST",expected=200):
    result=c.request(method,API+path,headers=W,json=data)
    assert result.status_code==expected,result.text
    return result.json()


def archive(c):
    base=dict(title="Synthetische Probe",published_at="2021-05-01T10:00:00Z",source_url=SOURCE,
              source_segments=[{"start_seconds":10,"end_seconds":16}])
    videos=[dict(base, platform="tiktok",video_id="7000000000000000001",channel_id="@test",
                 url="https://www.tiktok.com/@test/video/7000000000000000001"),
            dict(base, platform="youtube",video_id="TestClip001",channel_id="UC"+"9"*22,
                 url="https://youtu.be/TestClip001",published_at=None,published_on="2021-05-01")]
    return save(c,"videos",{"videos":videos})["ids"]


def question(pk,**extra):
    return {"archive_id":pk,"question":QUESTION,"observed_at":SEEN,"is_own":False,**extra}


def idea(c,**extra):
    segments=[{"start_seconds":8.2, "end_seconds":11.9, "speaker":"Beispiel", "original_quote":QUOTE,
               "previous_sentence":"Eine Übergangsregel gilt.", "next_sentence":OTHER, "edited_quote":"Das gilt."},
              {"start_seconds":20, "end_seconds":24, "speaker":"Beispiel", "original_quote":OTHER}]
    return save(c,"ideas",{"title":"Testregel", "audience_question":QUESTION, "source_url":SOURCE,
        "due_at":DUE, "event_at":SEEN, "source_segments":segments, "rights":"verified","stage":"debate",
        "supporting":OTHER,"missing":"Abstimmung offen", "next_step":"Protokoll prüfen",**extra})


def brief(c,card):
    return get(c,"briefing",platform="youtube",format="short",idea_id=card["id"])


def choices(b):
    return dict(briefing_id=b["briefing_id"],selected="originalton",reason="Direkte Antwort",
                segment_order=[0,1],variants=[
                    dict(type="originalton",segment_index=0,first_frame="Sprecher",first_words=QUOTE,payoff="Ausnahme"),
                    dict(type="zuschauerfrage",segment_index=0,first_frame="Frage",first_words=QUESTION,payoff="Antwort"),
                    dict(type="belegte_folge",segment_index=1,first_frame="Quelle",first_words=OTHER,payoff="Termin")])


def test_router_roles_and_mode_barrier(client,monkeypatch):
    for path in ("questions","calendar"):
        url=API+ED+path
        assert client.get(url).status_code==401
        assert client.get(url,auth=AUTH).json()=={"items":[]}
    for path,method in [("questions","POST"),("drafts","POST"),("series/ihr-fragt","PUT"),
                        (f"questions/{uuid4()}/idea","PUT"),(f"ideas/{uuid4()}/calendar","PUT")]:
        url=API+ED+path
        assert client.request(method,url,json={}).status_code==401
        assert client.request(method,url,headers=R,json={}).status_code==403
        assert client.request(method,url,auth=AUTH,json={}).status_code==403
    monkeypatch.setenv("STUDIO_MODE","live")
    with pytest.raises(RuntimeError,match="Test- und Live-Datenbank"):
        migrate()


def test_questions_group_posts_not_profiles_and_ignore_own_replies(client):
    a,b=archive(client)
    batch={"items":[question(a),question(a,question="  GILT   DAS AUCH FÜR NEUE ANTRÄGE?! "),
                    question(b,observed_at=DUE),question(b,question="Eigene Antwort",is_own=True)]}
    result=save(client,ED+"questions",batch)
    assert (result["new_posts"],result["ignored_own"],result["repeated"])==(2,1,1)
    assert save(client,ED+"questions",batch)["new_posts"]==0
    q,=get(client,ED+"questions")["items"]
    assert q["id"]==result["items"][0]["id"] and q["question"]==QUESTION
    assert q["platforms"]==["tiktok","youtube"] and q["archive_ids"]==[a,b]
    assert datetime.fromisoformat(q["first_seen_at"])==datetime.fromisoformat(SEEN)
    assert datetime.fromisoformat(q["last_seen_at"])==datetime.fromisoformat(DUE)
    assert not q["drafts"] and q["idea_id"] is None
    other=question(a,question="Gilt das nicht auch für neue Anträge?")
    save(client,ED+"questions",{"items":[other]})
    assert len(get(client,ED+"questions")["items"])==2


def test_rejections_are_atomic_and_own_flag_is_explicit(client):
    a,b=archive(client)
    for extra in [{"author":"Name"},{"profile":"x"},{"is_own":"false"},{"question":"@profil Frage?"},
                  {"question":"Mail an test@example.test?"},{"question":"Link https://example.test"},
                  {"question":"Anruf unter 0123456789?"},{"observed_at":"2021-05-01T09:30:00Z"},
                  {"archive_id":b,"observed_at":"2021-04-30T10:00:00Z"},{"observed_at":"2999-01-01T00:00:00Z"}]:
        save(client,ED+"questions",{"items":[question(a),question(a,**extra)]},expected=422)
    save(client,ED+"questions",{"items":[question(a),question(2**62)]},expected=404)
    item=question(a)
    del item["is_own"]
    save(client,ED+"questions",{"items":[item]},expected=422)
    assert get(client,ED+"questions")["items"]==[]


def test_concurrent_intake_is_idempotent(client):
    ids=archive(client)
    def intake(sequence):
        return save(client,ED+"questions",{"items":[question(i) for i in sequence]})
    with ThreadPoolExecutor(2) as pool:
        a,b=pool.map(intake,[ids,list(reversed(ids))])
    assert a["items"]==b["items"] and a["new_posts"]+b["new_posts"]==2
    assert len(get(client,ED+"questions")["items"])==1


def test_question_to_calendar_and_unpublished_reviewed_draft(client):
    a,_=archive(client)
    q=save(client,ED+"questions",{"items":[question(a)]})["items"][0]
    card=idea(client,due_at=None)
    assign=ED+"questions/"+q["id"]+"/idea"
    save(client,assign,{"idea_id":card["id"]},"PUT",422)
    series={"title":"Testreihe", "summary":"Fragen sammeln", "metric":"Frage beantwortet",
            "review_at":"2021-05-08T11:00:00+02:00"}
    save(client,ED+"series/ihr-fragt",series,"PUT")
    schedule=ED+"ideas/"+card["id"]+"/calendar"
    save(client,schedule,{"due_at":DUE,"series_id":"fehlt"},"PUT",404)
    save(client,schedule,{"due_at":DUE,"series_id":"ihr-fragt"},"PUT")
    save(client,assign,{"idea_id":card["id"]},"PUT")
    save(client,assign,{"idea_id":card["id"]},"PUT")
    save(client,assign,{"idea_id":idea(client)["id"]},"PUT",409)
    migrate()
    entries=get(client,ED+"calendar",series_id="ihr-fragt")["items"]
    assert [r["kind"] for r in entries]==["event","follow_up","series_review"]
    assert entries[1]["question_id"]==q["id"] and entries[1]["idea_id"]==card["id"]
    assert entries[2]["title"]=="Testreihe"
    assert get(client,ED+"calendar",since=DUE,until=series["review_at"],series_id="ihr-fragt")["items"]==entries[1:2]
    assert client.get(API+ED+"calendar",params={"since":"2021-05-01"},headers=R).status_code==422
    saved=next(row for row in get(client,"series")["items"] if row["id"]=="ihr-fragt")
    assert saved["title"]=="Testreihe" and saved["episodes"][0]["id"]==card["id"]

    b=brief(client,card)
    data=choices(b)
    draft=save(client,ED+"drafts",data)
    assert save(client,ED+"drafts",data)==draft
    pid=draft["production_id"]
    detail=get(client,"productions/"+pid)
    assert detail["question_posts"] and all("preview_url" in post for post in detail["question_posts"])
    assert get(client,"productions",idea_id=b["idea_id"])["items"][0]["id"]==pid
    assert get(client,"productions",idea_id=str(uuid4()))["items"]==[]
    result=detail["production"]
    assert result["briefing"]==b and result["source_url"]==SOURCE
    cuts=result["decisions"]
    assert cuts["variants"][0]["source_start_seconds"]==8.2 and cuts["variants"][2]["source_end_seconds"]==24
    assert all(v["source_url"]==SOURCE for v in cuts["variants"])
    assert cuts["source_segments"][0]["previous_sentence"]=="Eine Übergangsregel gilt."
    assert cuts["possible_duplicates"][0]["start_seconds"]==10
    assert any("nicht" in flag.get("markers",[]) for flag in cuts["context_flags"])
    checksum="a"*64
    save(client,"productions/"+pid+"/checks",{"file_sha256":checksum,"status":"open","duration_seconds":60,
         "checks":[{"name":"source_audio","status":"open","message":"Synthetische Kontextprüfung ausstehend"}]})
    linked,=get(client,ED+"questions")["items"]
    recorded,=linked["drafts"]
    assert recorded["id"]==pid and recorded["check_status"]=="open" and recorded["file_sha256"]==checksum
    assert recorded["publication_linked"] is False
    assert get(client,"measurement-jobs")["items"]==[]
    with connection() as db:
        assert db.execute("SELECT count(*) AS n FROM publications").fetchone()["n"]==0


def test_variants_require_a_single_source_and_traceable_evidence(client):
    incomplete=get(client,"briefing",platform="tiktok")
    save(client,ED+"drafts",choices(incomplete),expected=422)
    blocked=brief(client,idea(client,rights="not_granted"))
    save(client,ED+"drafts",choices(blocked),expected=409)
    b=brief(client,idea(client,rights="pending"))
    data=choices(b)
    v=data["variants"]
    for change in [{"variants":v[:2]},{"variants":[v[0],v[1],v[1]]},{"segment_order":[1,0]},
                   {"segment_order":[0,4]},{"variants":[{**v[0],"first_words":"Gegenteil"},*v[1:]]},
                   {"variants":[v[0],{**v[1],"first_words":"Andere Frage?"},v[2]]},
                   {"variants":[{**v[0],"source_url":"https://example.test/other"},*v[1:]]}]:
        save(client,ED+"drafts",{**data,**change},expected=422)
    assert get(client,"productions")["items"]==[]
    saved=save(client,ED+"drafts",{**data,"selected":"belegte_folge","segment_order":[1,0]})
    flags=saved["decisions"]["context_flags"]
    assert any("Chronologie" in f["reason"] for f in flags)
    assert saved["decisions"]["rights"]=="pending"
    assert not any("Quellenrechte" in f["reason"] for f in flags)
    assert saved["decisions"]["source_segments"][0]["original_quote"]==OTHER
    changed=save(client,ED+"drafts",data)
    assert any(x["kind"]=="draft" for x in changed["decisions"]["possible_duplicates"])


def test_calendar_dates_in_questions_and_changed_archive_source(client):
    a,_=archive(client)
    q=question(a,question="Gilt der Beschluss ab 01.01.2027 oder erst am 2027-02-01?")
    result=save(client,ED+"questions",{"items":[q]})
    assert result["new_posts"]==1
    save(client,ED+"questions/"+result["items"][0]["id"]+"/idea",{"idea_id":idea(client)["id"]},"PUT",422)
    b=get(client,"briefing",platform="tiktok",archive_id=a)
    with connection() as db:
        db.execute("UPDATE videos SET source_url=%s WHERE id=%s",("https://example.test/changed",a))
    save(client,ED+"drafts",choices(b),expected=409)
    assert get(client,"productions")["items"]==[]


def opening_fixture(**updates):
    return {"kind":"context_summary","summary":"Zwei Positionen in vollständigen Sätzen",
            "duration_seconds":16,"segment_indices":[0,1],"cut_rationale":"Zwei Begründungen vor dem eigentlichen Dialog.",
            **updates}


def test_opening_records_and_reuses_original_cut_points(client):
    b=brief(client,idea(client))
    data={**choices(b),"opening":opening_fixture()}
    saved=save(client,ED+"drafts",data)
    record=saved["decisions"]["opening"]
    assert record["kind"]=="context_summary" and record["duration_seconds"]==16
    assert [s["original_quote"] for s in record["source_segments"]]==[QUOTE,OTHER]
    assert save(client,ED+"drafts",data)==saved
    item=get(client,"productions/"+saved["production_id"])["production"]
    assert item["decisions"]["opening"]==record
    assert get(client,"measurement-jobs")["items"]==[]
    for bad in ([0,0],[1,0],[0,2]):
        save(client,ED+"drafts",{**data,"opening":opening_fixture(segment_indices=bad)},expected=422)


def test_generic_client_can_save_same_opening_but_not_fake_source(client):
    b=brief(client,idea(client))
    p={"briefing_id":b["briefing_id"],"variant":"Schnittentwurf",
       "source_segments":b["source_segments"],"decisions":{"opening":opening_fixture()}}
    saved=save(client,"productions",p)
    assert saved["decisions"]["opening"]["source_segments"]==b["source_segments"]
    bad={**p,"source_segments":[{**p["source_segments"][0],"speaker":None},p["source_segments"][1]]}
    save(client,"productions",bad,expected=422)
    save(client,"productions",{**p,"source_segments":[]},expected=422)
