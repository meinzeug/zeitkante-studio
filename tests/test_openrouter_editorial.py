import json
from uuid import uuid4

import httpx
import pytest

from studio import openrouter_editorial as adapter
from studio.db import connection
from test_studio_core import R, W, client


STATUS="/api/v1/editorial/openrouter-status"
CALL="/api/v1/editorial/openrouter-suggestions"
MODEL="fixture/editorial-mini"
PROVIDER="routing-fixture/global/flex"
KEY="sk-or-v1-local-unit-test-key-not-a-provider-credential"


@pytest.fixture(autouse=True)
def clear_config(monkeypatch):
    for name in ("STUDIO_OPENROUTER_ENABLED","STUDIO_OPENROUTER_MODEL",
                 "STUDIO_OPENROUTER_PROVIDER","STUDIO_OPENROUTER_API_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)


def configure(monkeypatch,tmp_path):
    p=tmp_path/"fixture-credential"
    p.write_text(KEY+"\n")
    p.chmod(0o600)
    monkeypatch.setenv("STUDIO_OPENROUTER_ENABLED","1")
    monkeypatch.setenv("STUDIO_OPENROUTER_MODEL",MODEL)
    monkeypatch.setenv("STUDIO_OPENROUTER_PROVIDER",PROVIDER)
    monkeypatch.setenv("STUDIO_OPENROUTER_API_KEY_FILE",str(p))
    with connection() as db:
        db.execute("DELETE FROM openrouter_attempts")
    return p


def idea(client,*,rights="verified",segments=None,focus=True):
    if segments is None:
        segments=[
            {"start_seconds":12.5,"end_seconds":19.0,"speaker":"Sprecherin A",
             "original_quote":"Der Antrag wurde überwiesen und nicht abschließend beschlossen.",
             "previous_sentence":"Die Vorsitzende ruft den Antrag auf.",
             "next_sentence":"Der Ausschuss wird den Antrag beraten."},
            {"start_seconds":24.0,"end_seconds":29.5,"speaker":"Sprecher B",
             "original_quote":"Wann tagt der Ausschuss?",
             "previous_sentence":"Jetzt folgen die Fragen.",
             "next_sentence":"Es gibt noch keinen Termin."},
        ]
    body={"title":"Interne Titelplanung: NICHT SENDEN","audience_question":"Interne Redaktion: NICHT SENDEN",
          "source_url":"https://example.test/recording/public-transcript","rights":rights,"stage":"debate",
          "next_step":"Privater interner Redaktionshinweis: NICHT SENDEN","source_segments":segments}
    if focus:
        body["afd_presence"]={"name":"Sprecherin A","role":"speaker","segment_index":0,
            "affiliation_url":"https://www.bundestag.de/abgeordnete/biografien/isolierter-test",
            "affiliation_as_of":"2026-01-02","evidence_note":"Redaktionelle Zuordnung für den isolierten Test."}
    r=client.post("/api/v1/ideas",headers=W,json=body)
    assert r.status_code==200,r.text
    return r.json()


def call(client,id,**overrides):
    return client.post(CALL,headers=W,json={"idea_id":id,"confirm_public_source":True,**overrides})


def code(r):
    return r.json()["detail"]["code"]


def attempts():
    with connection() as db:
        return db.execute("SELECT count(*) AS n FROM openrouter_attempts").fetchone()["n"]


def mock_adapter(monkeypatch, handler):
    transport=httpx.MockTransport(handler)
    monkeypatch.setattr(adapter,"provider_adapter",lambda:adapter.Adapter(transport=transport))


def good_ref():
    return {"opening_kind":"direct_original","segment_index":0,"start_seconds":12.5,
            "end_seconds":19.0,"speaker":"Sprecherin A"}


def answer(refs=None, *, finish="stop", model=MODEL):
    if refs is None:
        refs=[good_ref()]
    return httpx.Response(200,json={"model":model,"choices":[{"finish_reason":finish,
        "message":{"content":json.dumps({"suggestions":refs},ensure_ascii=False)}}]})


def test_openrouter_is_off_without_safe_configuration_and_get_is_passive(client,monkeypatch,tmp_path):
    def never(_):
        pytest.fail("No network adapter should be called for unavailable configuration.")
    mock_adapter(monkeypatch,never)
    info=client.get(STATUS,headers=R)
    assert info.status_code==200 and info.json()["enabled"] is False
    assert client.get(STATUS).status_code==401
    id=idea(client)["id"]
    r=call(client,id)
    assert r.status_code==503 and code(r)=="openrouter_disabled"
    assert client.post(CALL,headers=R,json={"idea_id":id,"confirm_public_source":True}).status_code==403
    assert call(client,id,confirm_public_source=False).status_code==422
    assert call(client,id,confirm_public_source=1).status_code==422
    tmp=configure(monkeypatch,tmp_path)
    tmp.unlink()
    assert client.get(STATUS,headers=R).json()["configured"] is True  # flag presence, not a key read
    r=call(client,id)
    assert r.status_code==503 and code(r)=="openrouter_config_unavailable" and attempts()==0
    monkeypatch.delenv("STUDIO_OPENROUTER_PROVIDER")
    assert client.get(STATUS,headers=R).json()["configured"] is False


def test_openrouter_rejects_bad_credential_permissions_symlinks_and_test_network(client,monkeypatch,tmp_path):
    p=configure(monkeypatch,tmp_path)
    id=idea(client)["id"]
    # No mock transport: default test mode is prevented from any real call.
    r=call(client,id)
    assert r.status_code==503 and code(r)=="openrouter_live_only" and attempts()==0
    mock_adapter(monkeypatch,lambda _:pytest.fail("Invalid credentials must not leave the server"))
    p.chmod(0o644)
    r=call(client,id)
    assert r.status_code==503 and code(r)=="openrouter_config_unavailable" and attempts()==0
    p.chmod(0o600)
    q=tmp_path/"symlink-to-credential"
    q.symlink_to(p)
    monkeypatch.setenv("STUDIO_OPENROUTER_API_KEY_FILE",str(q))
    assert code(call(client,id))=="openrouter_config_unavailable"
    assert attempts()==0


def test_openrouter_can_select_eligible_provider_without_geo_pin(client,monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDIO_OPENROUTER_PROVIDER","auto")
    assert client.get(STATUS,headers=R).json()["routing"]=="eligible"
    source=idea(client)
    def handler(req):
        data=json.loads(req.content)
        assert data["model"]==MODEL and "models" not in data
        assert data["provider"]=={"require_parameters":True,"allow_fallbacks":False,
            "zdr":True,"data_collection":"deny","max_price":adapter.MAX_PRICE}
        return answer()
    mock_adapter(monkeypatch,handler)
    assert call(client,source["id"]).status_code==200 and attempts()==1


def test_openrouter_skips_candidate_without_documented_channel_focus(client,monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    mock_adapter(monkeypatch,lambda _:pytest.fail("Fehlender Kanalbeleg darf keinen Anfrageversuch auslösen"))
    r=call(client,idea(client,focus=False)["id"])
    assert r.status_code==409 and code(r)=="openrouter_editorial_focus_missing"
    assert attempts()==0


def test_openrouter_passes_only_public_segments_and_returns_only_grounded_suggestions(client,monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    source=idea(client)
    sent=[]
    def handler(req):
        sent.append(req)
        assert req.url==adapter.URL and req.method=="POST"
        assert req.headers["authorization"]=="Bearer "+KEY
        data=json.loads(req.content)
        assert data["max_tokens"]==adapter.MAX_OUTPUT_TOKENS and data["stream"] is False
        assert data["provider"]=={"only":[PROVIDER],"require_parameters":True,"allow_fallbacks":False,
                                  "zdr":True,"data_collection":"deny","max_price":adapter.MAX_PRICE}
        assert data["response_format"]["json_schema"]["strict"] is True
        assert "NICHT SENDEN" not in req.content.decode() and "example.test" not in req.content.decode()
        assert "tool" not in data and "tools" not in data
        assert "Gegenposition" in data["messages"][0]["content"] and "keine politische Zugehörigkeit" in data["messages"][0]["content"]
        content=json.loads(data["messages"][1]["content"])
        assert content["documented_focus_index"]==0 and set(content)=={"source_segments","documented_focus_index"}
        segments=content["source_segments"]
        assert segments[0]["original_quote"]==source["source_segments"][0]["original_quote"]
        assert len(segments)==2 and "edited_quote" not in segments[0] and "idea_id" not in segments[0]
        return answer()
    mock_adapter(monkeypatch,handler)
    r=call(client,source["id"])
    assert r.status_code==200,r.text
    result=r.json()
    assert result["status"]=="suggested" and len(sent)==1 and attempts()==1
    assert result["suggestions"]==[{
        **good_ref(),"summary":source["source_segments"][0]["original_quote"],
        "cut_rationale":adapter.RATIONALE["direct_original"],
    }]
    assert KEY not in r.text and "keine Leistungs-" in result["disclaimer"]
    with connection() as db:
        assert db.execute("SELECT count(*) AS n FROM productions").fetchone()["n"]==0
        assert db.execute("SELECT count(*) AS n FROM publications").fetchone()["n"]==0
    other=call(client,source["id"])
    assert other.status_code==429 and code(other)=="openrouter_attempt_limit" and len(sent)==1


def test_openrouter_cannot_transmit_unverified_or_incomplete_context(client,monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    mock_adapter(monkeypatch,lambda _:pytest.fail("Source wasn't approved"))
    r=call(client,idea(client,rights="pending")["id"])
    assert r.status_code==409 and code(r)=="openrouter_source_not_verified"
    r=call(client,idea(client,segments=[{"start_seconds":10,"end_seconds":11}])["id"])
    assert r.status_code==422 and code(r)=="openrouter_source_incomplete"
    segment={"start_seconds":0,"end_seconds":1,"speaker":"Sprecherin A","original_quote":"Prüfmaterial",
             "previous_sentence":"Davor: "+KEY,"next_sentence":"Danach"}
    r=call(client,idea(client,segments=[segment])["id"])
    assert r.status_code==422 and KEY not in r.text
    segment.update(previous_sentence="X"*1900,next_sentence="Y"*1900,original_quote="Z"*3800)
    r=call(client,idea(client,segments=[segment,{**segment,"start_seconds":2,"end_seconds":3}])["id"])
    assert r.status_code==422 and code(r)=="openrouter_source_too_large"
    assert call(client,str(uuid4())).status_code==404
    assert attempts()==0


@pytest.mark.parametrize("field,bad",[
    ("segment_index",8),("speaker","Erfundene Person"),("start_seconds",12.5001),
    ("end_seconds",19.0001),("speaker","Sprecherin A "),("claim","zehn Prozent mehr Reichweite"),
])
def test_openrouter_rejects_fabricated_reference_or_extra_text(client,monkeypatch,tmp_path,field,bad):
    configure(monkeypatch,tmp_path)
    result={**good_ref(),field:bad}
    mock_adapter(monkeypatch,lambda _:answer([result]))
    r=call(client,idea(client)["id"])
    assert r.status_code==502 and code(r)=="openrouter_invalid_response"
    assert attempts()==1


@pytest.mark.parametrize("status,expected,label",[
    (302,502,"openrouter_provider_error"),(401,502,"openrouter_provider_error"),
    (429,503,"openrouter_provider_limit"),(504,504,"openrouter_timeout"),
])
def test_openrouter_errors_are_sanitized_and_never_retried(client,monkeypatch,tmp_path,status,expected,label):
    configure(monkeypatch,tmp_path)
    sent=[]
    def handler(req):
        sent.append(req)
        return httpx.Response(status, content=("Untrusted raw provider message "+KEY).encode(),
                              headers={"Location":"https://example.test/should-not-follow"})
    mock_adapter(monkeypatch,handler)
    r=call(client,idea(client)["id"])
    assert r.status_code==expected and code(r)==label
    assert KEY not in r.text and "Untrusted" not in r.text and len(sent)==1 and attempts()==1


@pytest.mark.parametrize("mode",["limit","prefill","too_large","cut_off","wrong_model","timeout","duplicate"])
def test_openrouter_durable_budget_or_unusable_completion(client,monkeypatch,tmp_path,mode):
    configure(monkeypatch,tmp_path)
    id=idea(client)["id"]
    def handler(req):
        if mode=="too_large":
            return httpx.Response(200,content=b"X"*(adapter.MAX_RESPONSE_BYTES+100))
        if mode=="cut_off":
            return answer(finish="length")
        if mode=="wrong_model":
            return answer(model="other/not-permitted")
        if mode=="duplicate":
            return answer([good_ref(),{**good_ref(),"opening_kind":"question"}])
        if mode=="timeout":
            raise httpx.ReadTimeout("private provider details",request=req)
        pytest.fail("The attempt quota must prevent access to the provider")
    mock_adapter(monkeypatch,handler)
    if mode in ("limit","prefill"):
        with connection() as db:
            if mode=="limit":
                db.execute("INSERT INTO openrouter_attempts(attempted_at) SELECT now() - (i*interval '2 minutes') FROM generate_series(1,6) t(i)")
            else:
                db.execute("INSERT INTO openrouter_attempts DEFAULT VALUES")
        r=call(client,id)
        assert r.status_code==429 and code(r)=="openrouter_attempt_limit"
        assert attempts()==(6 if mode=="limit" else 1)
    else:
        r=call(client,id)
        assert r.status_code==(504 if mode=="timeout" else 502)
        assert code(r)==("openrouter_timeout" if mode=="timeout" else "openrouter_invalid_response")
        assert "private provider details" not in r.text and attempts()==1


def test_openrouter_can_return_no_suggestion_without_inventing_one(client,monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    mock_adapter(monkeypatch,lambda _:answer([]))
    r=call(client,idea(client)["id"])
    assert r.status_code==200,r.text
    assert r.json()["status"]=="no_suggestions" and r.json()["suggestions"]==[]
    assert attempts()==1
