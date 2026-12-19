from datetime import timedelta

from test_studio_core import D, R, W, add, client, iso, metric, observe, synthetic_checks, video


URL="/api/v1/"
TOPIC="Inklusion und Schule"


def item(name, opening, *, platform="youtube", channel="UCstudio", length=60, topic=TOPIC,
         reviewed=True, format="short", source_id=None):
    v=video(name,topic=topic)
    v.update(platform=platform,channel_id=channel,url=(
        f"https://youtu.be/{name}" if platform=="youtube" else f"https://www.tiktok.com/{channel}/video/{name}"
    ),format=format,duration_seconds=length,source_id=source_id or "src-"+name,
             source_url="https://example.test/recording/"+name,
             attributes={"opening_kind":opening,"opening_reviewed":reviewed})
    return v


def point(v, name, value, *, source=None, definition=None, hours=24, unit="percent", position=None, fetched=None):
    provider=source or v["platform"]+"_studio"
    r=metric(v["video_id"],name,value,hours=hours,fetched=fetched,source=provider)
    r.update(platform=v["platform"],channel_id=v["channel_id"],unit=unit)
    if definition is not None:
        r["definition"]=definition
    if position is not None:
        r["position_seconds"]=position
    return r


def cohort(client,platform="youtube",channel="UCstudio",prefix="case",by=5):
    members=[item(prefix+str(i),kind,platform=platform,channel=channel)
             for i,kind in enumerate(["direct_original"]*by+["question"]*by)]
    add(client,members)
    return members


def brief(client,platform="youtube",age=24,topic=TOPIC,length=60,format="short",**other):
    params=dict(platform=platform,age_hours=age,format=format,**other)
    if topic is not None:
        params["topic"]=topic
    if length is not None:
        params["duration_seconds"]=length
    r=client.get(URL+"briefing",headers=R,params=params)
    assert r.status_code==200,r.text
    return r.json()


def test_exact_cohorts_continue_watching_and_secondary_growth(client):
    clips=cohort(client)
    other=[
        item("wrong-duration","question",length=120),
        item("wrong-topic","question",topic="Energie"),
        item("wrong-format","question",format="long"),
        item("wrong-platform","question",platform="tiktok",channel="@test"),
        item("not-verified","question",reviewed="true"),
        item("not-recorded",None,reviewed=False),
        item("other-channel","question",channel="UCother"),
    ]
    add(client,other)
    measures=[]
    for i,v in enumerate(clips+other):
        first=v["attributes"]["opening_kind"]=="direct_original"
        measures.extend([
            point(v,"stayed_to_watch",72+(i%5) if first else 63+(i%5)),
            point(v,"retention_curve",81+(i%5) if first else 80+(i%5),position=3),
            point(v,"views",100,unit="count"),
            point(v,"subscribers_gained" if v["platform"]=="youtube" else "followers_gained",1 if first else 8,unit="count"),
        ])
    observe(client,measures)
    b=brief(client)["opening_evidence"]
    assert b["status"]=="evidence_test_candidate" and b["recommendation"]["opening_kind"]=="direct_original"
    assert b["recommendation"]["comparison_kind"]=="question" and b["recommendation"]["median_gap_pp"]==9
    assert b["primary_metric"]["metric"]=="stayed_to_watch" and b["primary_metric"]["channel_id"]=="UCstudio"
    assert b["comparison"]["matching_videos"]==11 and b["comparison"]["measured_videos"]==10
    assert b["data_as_of"].startswith("2026-12-11T10:00")
    assert [g["n"] for g in b["groups"]]==[5,5]
    assert b["growth"]["status"]=="secondary_descriptive"
    assert [(g["opening_kind"],g["per_1000_views"]) for g in b["growth"]["groups"]]==[("direct_original",10),("question",80)]
    assert not {v["video_id"] for v in other}.intersection(x for g in b["groups"] for x in g["video_ids"])
    assert "Ursachennachweis" in b["limitations"][0]


def test_three_second_retention_uses_neither_estimates_nor_nearby_or_incompatible_values(client):
    clips=cohort(client,"tiktok","@owned")
    m=[]
    for i,v in enumerate(clips):
        opening=i<5
        m.extend([
            point(v,"retention_curve",80 if opening else 92,position=3,definition="Gemessene Studio-Bindung"),
            point(v,"retention_curve",35 if opening else 94,position=2.5,definition="Gemessene Studio-Bindung"),
            point(v,"retention_curve",95 if opening else 38,position=3,definition="Späteres Alter",hours=25),
            point(v,"retention_curve",95 if opening else 38,position=3,definition="Nicht vergleichbar",source="metricool" if opening else "tiktok_studio"),
            dict(point(v,"retention_curve",99,position=3,definition="Schätzung"),kind="estimate"),
        ])
    observe(client,m)
    b=brief(client,"tiktok")["opening_evidence"]
    assert b["primary_metric"]["position_seconds"]==3 and b["primary_metric"]["definition"]=="Gemessene Studio-Bindung"
    assert b["recommendation"]["opening_kind"]=="question" and b["recommendation"]["median_gap_pp"]==12
    # A disputed exact observation is kept in history, but removed from the comparison.
    observe(client,[point(clips[0],"retention_curve",90,position=3,definition="Gemessene Studio-Bindung",
                          fetched=D+timedelta(days=2))])
    b=brief(client,"tiktok")["opening_evidence"]
    assert b["status"]=="insufficient_evidence" and b["recommendation"] is None
    assert min(g["n"] for g in b["groups"])==4
    assert brief(client,"tiktok",age=23)["opening_evidence"]["reason"]=="no_measured_opening_signal"


def test_repeated_recording_and_small_effect_do_not_look_like_wins(client):
    clips=cohort(client)
    observe(client,[point(v,"stayed_to_watch",67 if i<5 else 69) for i,v in enumerate(clips)])
    b=brief(client)["opening_evidence"]
    assert b["status"]=="no_clear_direction" and b["recommendation"] is None
    clip=item("same-base-variant","question",source_id=clips[-1]["source_id"])
    add(client,[clip])
    observe(client,[point(clip,"stayed_to_watch",100)])
    b=brief(client)["opening_evidence"]
    assert b["comparison"]["measured_videos"]==10 and b["recommendation"] is None


def make_idea(client,title,*,topic=TOPIC,rights="verified",source_url="https://example.test/transcript/diary",stage="debate"):
    data={"title":title,"comparison_topic":topic,"target_duration_seconds":60,
          "source_url":source_url,"rights":rights,"stage":stage,"audience_question":"Was wurde beschlossen?",
          "next_step":"Quellenpassage redaktionell gegenlesen.",
          "source_segments":[{"start_seconds":1,"end_seconds":45,"speaker":"Rednerin",
                              "original_quote":"Der Antrag wurde überwiesen.",
                              "previous_sentence":"Wir kommen zur Abstimmung.",
                              "next_sentence":"Der Ausschuss wird den Antrag beraten."}]}
    r=client.post(URL+"ideas",headers=W,json=data)
    assert r.status_code==200,r.text
    return r.json()["id"]


def test_candidate_read_model_ranks_editorial_readiness_before_metric_gaps(client):
    clips=cohort(client)
    observe(client,[point(v,"stayed_to_watch",79 if i<5 else 60) for i,v in enumerate(clips)])
    evidence_id=make_idea(client,"Abstimmung nachlesen")
    uncertain_id=make_idea(client,"Andere Frage klären",topic="Unbekannt")
    no_rights=make_idea(client,"Rechte offen",rights="pending")
    needs_source=make_idea(client,"Quelle fehlt",source_url=None)
    needs_context=make_idea(client,"Verfahrensstand fehlt",stage="unknown")
    assert client.get(URL+"candidate-assessments?platform=youtube").status_code==401
    r=client.get(URL+"candidate-assessments?platform=youtube",headers=R)
    assert r.status_code==200,r.text
    listing=r.json()
    assert listing["assessed"]==5
    assert [x["idea_id"] for x in listing["items"][:2]]==[evidence_id,uncertain_id]
    assert [x["priority"] for x in listing["items"][:2]]==["review_evidence_test","review_evidence_missing"]
    by_id={x["idea_id"]:x for x in listing["items"]}
    assert [by_id[i]["readiness"]["status"] for i in (no_rights,needs_source,needs_context)]==[
        "rights_unverified","needs_source","needs_context"]
    assert by_id[no_rights]["opening_evidence"]["reason"]=="source_not_ready"
    focused=client.get(URL+"candidate-assessments",headers=R,params={"platform":"youtube","idea_id":evidence_id}).json()
    assert len(focused["items"])==1
    b=brief(client,topic=None,length=None,idea_id=evidence_id)["opening_evidence"]
    assert b==focused["items"][0]["opening_evidence"]
    assert brief(client,topic=None,length=None)["opening_evidence"]["reason"]=="missing_comparison"


def test_confirmed_link_takes_precedence_over_reviewed_archive_and_unlinked_draft(client):
    clips=cohort(client)
    chosen=clips[-1]
    observe(client,[point(v,"stayed_to_watch",85 if i<5 else 61) for i,v in enumerate(clips)])
    before=brief(client)
    assert before["opening_evidence"]["recommendation"]["opening_kind"]=="direct_original"
    d=client.post(URL+"productions",headers=W,json={"briefing_id":before["briefing_id"],"variant":"O-Ton",
           "source_segments":[{"start_seconds":10,"end_seconds":13,"speaker":"Ada Beispiel",
                               "original_quote":"Die Vorlage wird im Ausschuss beraten.",
                               "previous_sentence":"Ich komme zum Verfahren.",
                               "next_sentence":"Der Zeitplan folgt morgen."}],
           "decisions":{"opening":{"kind":"direct_original","summary":"Originalsatz","duration_seconds":3,
                                   "segment_indices":[0],"cut_rationale":"Der vollständige Satz benennt den nächsten Schritt."}}})
    assert d.status_code==200,d.text
    pid=d.json()["production_id"]
    assert brief(client)["opening_evidence"]["groups"]==before["opening_evidence"]["groups"]
    checksum="f"*64
    r=client.post(URL+f"productions/{pid}/checks",headers=W,json={"file_sha256":checksum,
                  "status":"passed","duration_seconds":60,"checks":synthetic_checks()})
    assert r.status_code==200,r.text
    r=client.post(URL+"publications",headers=W,json={"production_id":pid,"file_sha256":checksum,"platform":"youtube",
                  "channel_id":chosen["channel_id"],"video_id":chosen["video_id"],"url":chosen["url"],"published_at":iso(D)})
    assert r.status_code==200,r.text
    after=brief(client)["opening_evidence"]
    groups={g["opening_kind"]:g for g in after["groups"]}
    assert groups["direct_original"]["n"]==6 and groups["direct_original"]["linked_export_n"]==1
    assert groups["question"]["n"]==4 and after["recommendation"] is None
    assert chosen["video_id"] in groups["direct_original"]["video_ids"]


def test_documented_exchange_has_editorial_priority_but_is_not_performance_evidence(client):
    clips=cohort(client)
    observe(client,[point(v,"stayed_to_watch",81 if i<5 else 62) for i,v in enumerate(clips)])
    measured_solo=make_idea(client,"Messbarer Soloausschnitt")
    quote_a={"start_seconds":10,"end_seconds":15,"speaker":"Dr. Ada Beispiel (Fraktion A)",
             "original_quote":"Wie finanzieren Sie das Vorhaben?", "previous_sentence":"Ich habe eine Frage.",
             "next_sentence":"Der Vorsitz gibt das Wort frei."}
    quote_b={"start_seconds":18,"end_seconds":27,"speaker":"Ben Beispiel (Fraktion B)",
             "original_quote":"Wir wollen den Vorschlag aus dem Haushalt finanzieren.",
             "previous_sentence":"Danke für die Frage.", "next_sentence":"Die Ausschussberatung folgt noch."}
    base={"audience_question":"Wie wird es finanziert?", "comparison_topic":"Haushalt",
          "source_url":"https://example.test/recording/exchange-proof", "stage":"debate",
          "rights":"verified","target_duration_seconds":60,"next_step":"Frage und Antwort im Wortlaut prüfen.",
          "source_segments":[quote_a,quote_b],
          "exchange_kind":"direct_exchange",
          "exchange_evidence":{"first_segment_index":0,"response_segment_index":1,
                               "note":"Die Frage und die unmittelbar folgende Antwort stehen im Sitzungsprotokoll."}}
    saved={}
    for title,extra in [
        ("Gute Zwischenfrage",{}),
        ("Nur durch Überschneidung",{"source_segments":[quote_a,{**quote_b,"start_seconds":13}]}),
        ("Nur verschiedene Titel",{"source_segments":[quote_a,{**quote_b,"speaker":"Ada Beispiel"}]}),
        ("Nochmal ohne Wortlaut",{"source_segments":[quote_a,{**quote_b,"original_quote":None}]}),
        ("Rechte noch offen",{"rights":"pending"}),
        ("Zwei Gegenpositionen",{"exchange_kind":"opposing_statements"}),
        ("Nur Etikett",{"exchange_evidence":None}),
    ]:
        r=client.post(URL+"ideas",headers=W,json={**base,"title":title,**extra})
        assert r.status_code==200,r.text
        saved[title]=r.json()["id"]
    response=client.get(URL+"candidate-assessments?platform=youtube",headers=R)
    assert response.status_code==200,response.text
    data=response.json()
    assert [r["idea_id"] for r in data["items"][:3]]==[
        saved["Gute Zwischenfrage"],saved["Zwei Gegenpositionen"],measured_solo]
    by_id={r["idea_id"]:r for r in data["items"]}
    exchange=by_id[saved["Gute Zwischenfrage"]]
    assert exchange["exchange_kind"]=="direct_exchange" and exchange["exchange_documented"]
    assert exchange["opening_evidence"]["recommendation"] is None
    assert exchange["priority"]=="review_evidence_missing" and "kein gemessener" in exchange["evidence_reason"]
    assert [s["speaker"] for s in exchange["exchange_segments"]]==[quote_a["speaker"],quote_b["speaker"]]
    assert exchange["exchange_evidence_note"]==base["exchange_evidence"]["note"]
    for title in ("Nur durch Überschneidung","Nur verschiedene Titel","Nochmal ohne Wortlaut","Nur Etikett"):
        assert not by_id[saved[title]]["exchange_documented"]
    assert by_id[saved["Rechte noch offen"]]["priority"]=="resolve_readiness"
    assert by_id[saved["Rechte noch offen"]]["opening_evidence"]["recommendation"] is None


def test_new_guidance_does_not_use_locally_blocked_source(client, monkeypatch, tmp_path):
    clips=cohort(client)
    observe(client,[point(v,"stayed_to_watch",84 if i<5 else 60) for i,v in enumerate(clips)])
    p=tmp_path/"policy.json"
    tmp_path.chmod(0o700)
    p.write_text('{"mode":"test","blocked":["youtube_studio"]}')
    p.chmod(0o600)
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE",str(p))
    b=brief(client)["opening_evidence"]
    assert b["status"]=="insufficient_evidence" and b["recommendation"] is None
    assert b["primary_metric"] is None
