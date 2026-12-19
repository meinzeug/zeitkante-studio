from test_opening_evidence import TOPIC, URL, brief, cohort, point
from test_studio_core import R, W, client, observe


def idea(title, **changes):
    return {
        "title": title, "comparison_topic": TOPIC, "target_duration_seconds": 60,
        "source_url": "https://www.bundestag.de/mediathek/video?videoid=123456",
        "event_at": "2025-11-18T16:00:00+01:00",
        "audience_question": "Welchen Vorwurf hat der Redner beantwortet?",
        "rights": "verified", "stage": "debate",
        "next_step": "Gegenposition und Verfahrensstand im Original prüfen.",
        "source_segments": [
            {"start_seconds": 5, "end_seconds": 15, "speaker": "Ada Beispiel (SPD)",
             "original_quote": "Die AfD hat einen Antrag gestellt.",
             "previous_sentence": "Wir sprechen über Anträge.", "next_sentence": "Hier folgt die Antwort."},
            {"start_seconds": 15, "end_seconds": 28, "speaker": "Dr. Max Muster (AfD)",
             "original_quote": "Der Antrag betrifft die Beratung.",
             "previous_sentence": "Mein Antrag wurde erwähnt.", "next_sentence": "Entschieden wird später."},
        ],
        **changes,
    }


def evidence(**changes):
    return {
        "name": "Max Muster", "role": "speaker", "segment_index": 1,
        "affiliation_url": "https://www.bundestag.de/abgeordnete/biografien/M/muster_max-123456",
        "affiliation_as_of": "2025-11-18", "evidence_note": "Sprecher im Originalton und Zuordnung im Abgeordnetenprofil dokumentiert.",
        **changes,
    }


def post(c, payload):
    r = c.post(URL+"ideas", headers=W, json=payload)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_private_profile_never_claims_official_account(client):
    endpoint = URL+"editorial/profile"
    assert client.get(endpoint).status_code == 401
    p = client.get(endpoint, headers=R).json()
    assert p["focus"] == "AfD" and p["channel"] == "Zeitkante"
    assert p["official_party_account"] is False
    assert "Gegenpositionen" in p["context_requirement"]


def test_focus_separates_mentions_bad_and_documented_source_from_metrics(client):
    clips = cohort(client)
    observe(client, [point(v,"stayed_to_watch",80 if i<5 else 60) for i,v in enumerate(clips)])
    missing = post(client, idea("Bloß erwähnt", source_segments=idea("x")["source_segments"][:1]))
    not_present = post(client, idea("Falscher Sprecher", afd_presence=evidence(segment_index=0)))
    bad_host = post(client, idea("Nicht amtlich", afd_presence=evidence(
        affiliation_url="https://bundestag.de.example.org/abgeordnete/biografien/muster")))
    stale = post(client, idea("Nicht für den Veranstaltungstag", afd_presence=evidence(affiliation_as_of="2025-11-17")))
    documented = post(client, idea("Belegt", afd_presence=evidence()))
    rights_pending = post(client, idea("Rechte fehlen", rights="pending", afd_presence=evidence()))
    listed = client.get(URL+"candidate-assessments?platform=youtube", headers=R).json()
    assert listed["editorial_profile"]["official_party_account"] is False
    items = {x["idea_id"]:x for x in listed["items"]}
    assert listed["items"][0]["idea_id"] == documented
    assert listed["items"][-1]["idea_id"] == rights_pending
    assert items[missing]["afd_presence_check"]["status"] == "missing"
    for i in [not_present,bad_host,stale]:
        assert items[i]["afd_presence_check"]["status"] == "unusable"
    proof = items[documented]["afd_presence_check"]
    assert proof["status"] == "documented" and proof["evidence"]["start_seconds"] == 15
    a = brief(client, topic=None, length=None, idea_id=missing)
    b = brief(client, topic=None, length=None, idea_id=documented)
    assert a["opening_evidence"] == b["opening_evidence"] == items[documented]["opening_evidence"]
    assert a["metrics"] == b["metrics"] and a["coverage"] == b["coverage"]
    assert b["afd_presence_check"] == proof
    assert b["source_segments"][0]["speaker"] == "Ada Beispiel (SPD)"
    assert not b["editorial_profile"]["official_party_account"]


def test_visual_participation_is_explicit_and_needs_a_real_segment(client):
    good = post(client, idea("Sichtbare Beteiligung", afd_presence=evidence(
        role="visible_participant", segment_index=0,
        evidence_note="Person im Zeitfenster sichtbar am Pult, während die Sitzungsleitung spricht.")))
    bad = post(client, idea("Zeitmarke fehlt", afd_presence=evidence(role="visible_participant", segment_index=14)))
    assert brief(client, topic=None, length=None, idea_id=good)["afd_presence_check"]["status"] == "documented"
    assert brief(client, topic=None, length=None, idea_id=bad)["afd_presence_check"]["status"] == "unusable"


def test_verified_parliament_domains_includes_other_states_and_rejects_suffixes():
    from studio.editorial_profile import _official
    assert _official("https://www.landtag.brandenburg.de/de/abgeordnete")
    assert _official("https://www.bundesrat.de/DE/plenum/sitzungen.html")
    assert not _official("https://www.landtag.brandenburg.de.example.test/de/abgeordnete")
    assert not _official("https://www.landtag.brandenburg.de/de/abgeordnete?redirect=https://example.test")
