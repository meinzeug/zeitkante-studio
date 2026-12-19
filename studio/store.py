from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from statistics import median
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from psycopg.types.json import Jsonb
from fastapi import HTTPException
from .schema import BERLIN
from .editorial_profile import afd_presence_check, editorial_profile


AGES = (1, 6, 24, 72, 168, 672)
MAIN_METRICS = (
    "views", "shares", "likes", "comments", "saves", "average_watch_seconds", "watch_seconds",
    "average_viewed_percentage", "completion_rate", "retention_curve", "followers_gained",
    "subscribers_gained", "engaged_views", "shown_in_feed", "stayed_to_watch",
    "impressions", "impressions_click_through_rate", "returning_viewers",
)
SOURCE_PLATFORM = {
    "tiktok_studio": "tiktok", "tiktok_api": "tiktok", "youtube_studio": "youtube",
    "youtube_data_api": "youtube", "youtube_analytics": "youtube",
    "metricool": None, "csv": None, "manual": None,
}
TRACKERS = {"si","is","fbclid","gclid","igshid","feature","_t","_r"}


def canonical(value):
    if not value:
        return None
    s=urlsplit(str(value))
    if s.username or s.password:
        raise HTTPException(422,"Links dürfen keine Zugangsdaten enthalten.")
    query=[(k,v) for k,v in parse_qsl(s.query,keep_blank_values=True) if k.lower() not in TRACKERS and not k.lower().startswith("utm_")]
    return urlunsplit((s.scheme,s.netloc,s.path,urlencode(sorted(query)),""))


def upsert_video(db, item):
    args=item.model_dump(mode="json")
    args.update(url=canonical(item.url), source_url=canonical(item.source_url),
                source_segments=Jsonb(args["source_segments"]) if args["source_segments"] is not None else None,
                attributes=Jsonb(args["attributes"]) if args["attributes"] is not None else None)
    return db.execute("""
        INSERT INTO videos(platform,channel_id,video_id,url,published_at,published_on,title,kind,format,
             duration_seconds,topic,source_url,source_id,source_segments,group_key,attributes)
        VALUES (%(platform)s,%(channel_id)s,%(video_id)s,%(url)s,%(published_at)s,%(published_on)s,%(title)s,%(kind)s,%(format)s,
             %(duration_seconds)s,%(topic)s,%(source_url)s,%(source_id)s,coalesce(%(source_segments)s,'[]'::jsonb),%(group_key)s,
             coalesce(%(attributes)s,'{}'::jsonb))
        ON CONFLICT(platform,channel_id,video_id) DO UPDATE SET
          url=excluded.url,title=excluded.title,
          published_at=coalesce(videos.published_at,excluded.published_at),
          format=CASE WHEN excluded.format='video' THEN videos.format ELSE excluded.format END,
          duration_seconds=coalesce(excluded.duration_seconds,videos.duration_seconds),
          topic=coalesce(excluded.topic,videos.topic),
          source_url=coalesce(excluded.source_url,videos.source_url),
          source_id=coalesce(excluded.source_id,videos.source_id),
          source_segments=CASE WHEN %(source_segments)s::jsonb IS NULL THEN videos.source_segments ELSE excluded.source_segments END,
          group_key=coalesce(excluded.group_key,videos.group_key),
          attributes=videos.attributes || excluded.attributes
        WHERE videos.kind=excluded.kind AND videos.published_on=excluded.published_on
          AND (videos.published_at IS NULL OR excluded.published_at IS NULL
              OR abs(extract(epoch FROM (videos.published_at-excluded.published_at)))<=1)
        RETURNING id, video_id,(xmax=0) AS inserted
    """,args).fetchone()


def video_identity(db, platform, channel, id, *, for_update=False, for_share=False):
    return db.execute("SELECT id,published_at,published_on,published_at_precision,kind,duration_seconds,format FROM videos"
                      " WHERE platform=%s AND channel_id=%s AND video_id=%s" + (" FOR UPDATE" if for_update else " FOR SHARE" if for_share else ""),
                      (platform,channel,id)).fetchone()


def measurement_args(db, item):
    args=item.model_dump(mode="json")
    video=None
    if item.scope=="video":
        # Keep the publication clock stable through a simultaneous feed refinement.
        video=video_identity(db,item.platform,item.channel_id,item.video_id,for_share=True)
        if not video:
            raise HTTPException(422,"Messwert kann keinem importierten Video zugeordnet werden.")
        if item.position_seconds is not None and video["duration_seconds"] and item.position_seconds>video["duration_seconds"]:
            raise HTTPException(422,"Zeitposition liegt hinter dem Videoende.")
        if video["published_at"] is None:
            if item.age_hours is not None:
                raise HTTPException(422,"Für ein stundenbasiertes Messalter fehlt die genaue Veröffentlichungsuhrzeit.")
            if item.as_of and item.as_of.astimezone(BERLIN).date() < video["published_on"]:
                raise HTTPException(422,"Der belegte Datenstand liegt vor dem Veröffentlichungstag.")
        elif item.as_of:
            derived_age=(item.as_of-video["published_at"]).total_seconds()/3600
            if derived_age<0:
                raise HTTPException(422,"Datenstand liegt vor Veröffentlichung.")
            if item.age_hours is not None and abs(item.age_hours-derived_age)>0.05:
                raise HTTPException(422,"Messalter widerspricht dem belegten Datenstand.")
            if item.period_from_on is None:
                args["age_hours"]=derived_age
    args["video_pk"]=video["id"] if video else None
    # Wiederimport desselben erfassten Berichts ist idempotent. Ein späterer
    # echter Abruf bleibt unterscheidbar, auch wenn ein korrigierter Wert
    # auf einen bereits früher beobachteten Stand zurückkehrt.
    identity={k:v for k,v in args.items() if k not in {"video_pk","age_hours","method","original_label"}}
    # Optional fields introduced by later migrations must not change the
    # signature of any previous export when it is replayed.
    for key in ("position_seconds","period_from_on","period_through_on"):
        if identity.get(key) is None:
            identity.pop(key,None)
    args["signature"]=sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    return args


def insert_observation(db,args):
    return db.execute("""
      INSERT INTO observations(platform,channel_id,video_pk,metric,value,definition,unit,scope,kind,
        source,as_of,fetched_at,period_start,period_end,period_from_on,period_through_on,
        age_hours,method,original_label,signature,position_seconds)
      VALUES (%(platform)s,%(channel_id)s,%(video_pk)s,%(metric)s,%(value)s,%(definition)s,%(unit)s,%(scope)s,%(kind)s,
        %(source)s,%(as_of)s,%(fetched_at)s,%(period_start)s,%(period_end)s,%(period_from_on)s,%(period_through_on)s,
        %(age_hours)s,%(method)s,%(original_label)s,%(signature)s,%(position_seconds)s)
      ON CONFLICT(signature) DO NOTHING RETURNING id
    """,args).fetchone()


def quote_flags(segments):
    regex=r"\b(?:nicht|kein\w*|nie|niemals|weder|ohne|nur wenn|sofern|falls|es sei denn|unter der bedingung)\b"
    result=[]
    prev_end=None
    for i, seg in enumerate(segments):
        old=seg.get("original_quote") or ""
        new=seg.get("edited_quote")
        lost=[word for word in re.findall(regex,old.casefold()) if new is not None and not re.search(r"\b"+re.escape(word)+r"\b",new.casefold())]
        if lost:
            result.append({"segment":i,"status":"offen","reason":"entfernte Verneinung oder Bedingung","markers":sorted(set(lost))})
        if prev_end is not None and seg["start_seconds"]<prev_end:
            result.append({"segment":i,"status":"offen","reason":"überlappender Ausschnitt oder geänderte Chronologie"})
        if new is not None and old != new and not (seg.get("previous_sentence") and seg.get("next_sentence")):
            result.append({"segment":i,"status":"offen","reason":"Zitat-Kontext fehlt"})
        prev_end=seg["end_seconds"]
    return result


def same_observation(a,b):
    # Gleiche Quelle und kohärenter Datenstand oder Abruf desselben Exports.
    for k in ("source","kind","period_start","period_end","period_from_on","period_through_on"):
        if a.get(k)!=b.get(k):
            return False
    if a["as_of"] is not None and b["as_of"] is not None:
        return a["as_of"] == b["as_of"]
    return a["as_of"] is None and b["as_of"] is None and a["fetched_at"]==b["fetched_at"]


def pair_rate(row_sets, numerator):
    by_definition=defaultdict(list)
    for measurements in row_sets:
        views=[r for r in measurements if r["metric"]=="views" and r["value"]>0 and r["kind"]=="cumulative" and r["unit"]=="count"]
        wins=[r for r in measurements if r["metric"]==numerator and r["kind"]=="cumulative" and r["unit"]=="count"]
        per_video={}
        for count in views:
            for event in wins:
                if not same_observation(count,event):
                    continue
                key=(event["source"],event["definition"],count["definition"])
                order=(count["as_of"] or count["fetched_at"],count["fetched_at"],count["id"])
                if key not in per_video or order > per_video[key][0]:
                    per_video[key]=(order,event["value"],count["value"])
        for key,data in per_video.items():
            by_definition[key].append((data[1],data[2]))
    if not by_definition:
        return {"value":None,"median":None,"absolute":None,"n":0,
                "reason":"Keine vollständig zugeordneten Wertepaare mit Aufrufen über null."}
    (source,n_def,v_def),pairs=sorted(by_definition.items(),key=lambda x:(-len(x[1]),x[0]))[0]
    n=sum(x[0] for x in pairs);v=sum(x[1] for x in pairs)
    return {"value":1000*n/v,"median":median(1000*a/b for a,b in pairs),"absolute":n,
            "views":v,"n":len(pairs),"source":source,"definition":n_def,"views_definition":v_def,"reason":None}


def comparison(db, *, platform, format, topic, duration_seconds, hours, before=None, exclude=None):
    if not hours:
        return []
    where=["v.kind='VIDEO'","v.platform=%s","v.published_at IS NOT NULL"]
    params=[platform]
    for key,value in (("format",format),("topic",topic)):
        if value is not None:
            where.append("v."+key+"=%s");params.append(value)
    if duration_seconds:
        where.append("v.duration_seconds BETWEEN %s AND %s")
        params.extend((duration_seconds*.8,duration_seconds*1.2))
    if before:
        where.append("v.published_at < %s");params.append(before)
    if exclude:
        where.append("v.id <> %s");params.append(exclude)
    params.append(hours)
    return db.execute("""
      SELECT v.id,v.video_id,v.title,v.url,v.attributes
      FROM videos v WHERE """ + " AND ".join(where) + """
      AND EXISTS(SELECT 1 FROM observations m WHERE m.video_pk=v.id
          AND m.kind='cumulative' AND m.as_of IS NOT NULL AND m.age_hours=%s
          AND m.period_start IS NULL AND m.period_end IS NULL)
      ORDER BY v.published_at DESC,v.id DESC LIMIT 20
    """,params).fetchall()


def candidate_rows(db,candidates,hours):
    if not candidates or not hours:
        return {}
    rows=db.execute("""
       SELECT * FROM observations WHERE video_pk=ANY(%s) AND scope='video'
         AND kind='cumulative' AND as_of IS NOT NULL AND age_hours=%s
         AND period_start IS NULL AND period_end IS NULL
       ORDER BY as_of DESC,fetched_at DESC,id DESC
    """,([v["id"] for v in candidates],hours)).fetchall()
    grouped=defaultdict(list)
    for row in unambiguous(rows):
        grouped[row["video_pk"]].append(row)
    return grouped


def unambiguous(rows):
    """Keep the original history, but exclude disputed counts from comparisons."""
    buckets=defaultdict(set)
    keys=("video_pk","source","metric","definition","unit","as_of","position_seconds")
    def key(r):
        return tuple(r[k] for k in keys)
    for row in rows:
        buckets[key(row)].add(row["value"])
    return [r for r in rows if len(buckets[key(r)])==1]


def series_values(rows, metric):
    groups=defaultdict(dict)
    for pk, observations in rows.items():
        for obs in observations:
            if obs["metric"]!=metric:
                continue
            key=(obs["source"],obs["definition"],obs["unit"])
            if pk not in groups[key]:
                groups[key][pk]=obs
    return groups


def comparable_factor(views, observations, minimum=5):
    if views is None or len(observations)<minimum:
        return None
    base=median(observations)
    return views/base if base>0 else None


def build_brief(db, platform, topic, format, duration, hours, *, idea_id=None, archive_id=None):
    if sum(x is not None for x in (topic, idea_id, archive_id)) > 1:
        raise HTTPException(422,"Nur einen Themenbezug übergeben.")
    identity={}
    idea={}
    if idea_id is not None:
        row=db.execute("SELECT content FROM ideas WHERE id=%s",(idea_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Themenkarte nicht gefunden.")
        idea=row["content"]
        topic=idea["title"]
        identity={"idea_id":str(idea_id),"source_url":idea.get("source_url")}
    elif archive_id is not None:
        row=db.execute("""SELECT title,topic,source_url,source_segments FROM videos
                          WHERE id=%s AND source_url IS NOT NULL AND kind='VIDEO'""",(archive_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Archivquelle nicht gefunden.")
        topic=row["topic"]
        identity={"archive_id":archive_id,"archive_title":row["title"],"source_url":row["source_url"]}
        idea={"source_segments":row["source_segments"],
              "audience_question":"Was ist seit dem Beitrag passiert und welchen nächsten Schritt belegt die Quelle?"}
    elif topic:
        # Legacy API: a title may describe a comparison group. Only attach
        # editorial material if the exact title identifies one unique idea.
        matches=db.execute("SELECT content FROM ideas WHERE lower(content->>'title')=lower(%s) LIMIT 2",(topic,)).fetchall()
        if len(matches)==1:
            idea=matches[0]["content"]
    candidates=comparison(db,platform=platform,topic=topic,format=format,duration_seconds=duration,hours=hours)
    rows=candidate_rows(db,candidates,hours)
    follower_metric="followers_gained" if platform=="tiktok" else "subscribers_gained"
    summary={name:pair_rate(rows.values(),metric) for name,metric in (
        ("followers_per_1000_views",follower_metric),("shares_per_1000_views","shares"),
        ("comments_per_1000_views","comments"))}
    sources=idea.get("source_segments",[])
    return {**identity,"platform":platform,"topic":topic,"format":format,"duration_seconds":duration,"age_hours":hours,
            "data_status":"vergleichbar" if len(candidates)>=5 else "datenbasis_begrenzt",
            "sample_size":len(candidates),"evidence_video_ids":[v["video_id"] for v in candidates],
            "comparison_videos":[{k:v[k] for k in ("video_id","title","url")} for v in candidates],
            "metrics":summary,"hypothesis":"Belegbarer O-Ton als erster Satz könnte die klare Orientierung erleichtern. Noch nicht nachgewiesen.",
            "recommended_edit":"Im ersten Bild Thema und Sprecher zeigen; Einstieg auf einen zusammenhängenden Originalsatz setzen. Abspann, Untertitel und Quelle unverändert prüfen.",
            "constraints":["Originalton und Aussagekontext beibehalten","Ein Merkmal ändern, keine parallelen Doppeluploads",
                           "Bildfüllendes Hochformat 9:16 und lesbare Untertitel; passender Zeitkante-Abspann mit geprüfter Frauenstimme",
                           "YouTube-Short: maximal 180 Sekunden einschließlich Abspann"],
            "next_test":{"change":"Erstes Bild mit präziser Frage statt reiner Titeltafel","metric":"stayed_to_watch" if platform=="youtube" else "early_retention",
                         "age_hours":hours,"fallback_metric":"shares_per_1000_views","comparison":"Gleiches Thema, Format, Messalter und ähnliche Dauer; 20 vorherige Videos soweit verfügbar",
                         "reason":"Ohne Bindungsdaten kein Beleg für einen besten Einstieg; Shares belegen nur Verbreitung."},
            "uncertainty":"Beschreibender Vergleich, kein Ursachennachweis." if len(candidates)>=5 else "Unter fünf passenden Fällen. Kein belastbarer Vergleich.",
            "coverage":{"eligible":len(candidates),**{k:v["n"] for k,v in summary.items()}},
            "data_as_of":max((m["as_of"].isoformat() for rs in rows.values() for m in rs if m["as_of"]),default=None),
            "audience_question":idea.get("audience_question") or "Was wurde konkret gesagt und was ist der belegte nächste Schritt?",
            "hook_variants":[
                {"type":"originalton","first_frame":"Sprecher + Thema","first_words":None,"source_start_seconds":None,"payoff":"Originalsatz belegt die Aussage"},
                {"type":"zuschauerfrage","first_frame":"Präzise Frage","first_words":idea.get("audience_question"),"source_start_seconds":None,"payoff":"Antwort direkt im Originalmaterial"},
                {"type":"belegte_folge","first_frame":"Belegter Verfahrensstand","first_words":None,"source_start_seconds":None,"payoff":"Dokument oder anschließender O-Ton"},
            ],
            "source_segments":sources,"series_id":idea.get("series_id"),"preflight_status":"offen",
            "editorial_profile":editorial_profile(),"afd_presence_check":afd_presence_check(idea)}
