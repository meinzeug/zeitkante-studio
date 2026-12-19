#!/usr/bin/env python3
"""Normalize visible, authorized YouTube Studio archive rows; no network or credentials."""
import argparse
from datetime import datetime
import json
from math import isfinite
import re
import sys

CHANNEL = re.compile(r"UC[0-9A-Za-z_-]{22}")
ID = re.compile(r"[0-9A-Za-z_-]{11}")
COUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)")
AUDIENCE = {
    "reported_views": ("views","Aufrufe","count","YouTube Studio Videostatistiken: Aufrufe seit Veröffentlichung"),
    "engaged_views": ("engaged_views","Engaged Views","count","YouTube Studio: Engaged Views seit Veröffentlichung, keine Abschlussrate"),
    "average_watch_seconds": ("average_watch_seconds","Durchschnittliche Wiedergabedauer","seconds","YouTube Studio: durchschnittliche Wiedergabedauer seit Veröffentlichung"),
    "likes": ("likes","Likes","count","YouTube Studio Videostatistiken: Likes seit Veröffentlichung"),
    "shares": ("shares","Geteilte Inhalte","count","YouTube Studio Videostatistiken: geteilte Inhalte seit Veröffentlichung"),
    "shorts_feed_reported_watch_share_percent": ("shorts_feed_reported_watch_share","Bis zum Ende angesehen (Shorts-Feed)","percent","YouTube Studio: sichtbarer Anteil der Shorts-Feed-Impressionen, Gegenkategorie Weggewischt; keine Videobindungskurve"),
    "shorts_feed_reported_swipe_percent": ("shorts_feed_reported_swipe_share","Weggewischt (Shorts-Feed)","percent","YouTube Studio: sichtbarer Anteil weggewischter Shorts-Feed-Impressionen"),
    "subscribers_net_display": ("net_subscribers","Abonnenten","count","YouTube Studio: angezeigte Nettoveränderung der Abonnenten seit Veröffentlichung, nicht direkt gewonnene Abos"),
    "traffic_shorts_feed_percent": ("traffic_shorts_feed","Shorts-Feed","percent","YouTube Studio: gerundeter Anteil der Aufrufe seit Veröffentlichung, die aus dem Shorts-Feed stammen"),
}

def time_value(v):
    t=datetime.fromisoformat(v)
    if t.utcoffset() is None:raise ValueError("Abrufzeit braucht eine Zeitzone.")
    return t

def int_de(raw):
    s=str(raw)
    if not COUNT.fullmatch(s):raise ValueError("Nicht exakte angezeigte Zählung.")
    return int(s.replace(".",""))

def duration(raw):
    if not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]",raw):raise ValueError("Ungeprüfte Zeitangabe.")
    a,b=map(int,raw.split(":"))
    total=a*60+b
    if not 0<total<=180:raise ValueError("Unplausible Dauer eines Shorts.")
    return total

def normalize(payload, channel, fetched, details_fetched=None):
    if not CHANNEL.fullmatch(channel) or channel!=payload.get("channel"):
        raise ValueError("Kanal stimmt nicht überein.")
    seen=set(); videos=[]; metrics=[]
    time_value(fetched)
    if details_fetched is not None:time_value(details_fetched)
    details=payload.get("details",{})
    for row in payload["rows"]:
        date,dur,key,title,views=row
        if key in seen or not ID.fullmatch(key):raise ValueError("Ungültige oder mehrfache Video-ID.")
        seen.add(key)
        date=datetime.strptime(date,"%d.%m.%Y").date()
        if date>time_value(fetched).date():raise ValueError("Datum nach Abruf.")
        if not title.strip() or len(title)>500:raise ValueError("Fehlender Originaltitel.")
        identity=dict(platform="youtube",channel_id=channel,video_id=key)
        videos.append({**identity,"url":f"https://www.youtube.com/shorts/{key}",
            "published_at":None,"published_on":date.isoformat(),"published_at_precision":"date",
            "title":title,"kind":"VIDEO","format":"short","duration_seconds":duration(dur)})
        def append(metric,value,definition,unit,label,when,method):
            metrics.append({**identity,"metric":metric,"value":value,"definition":definition,
                           "unit":unit,"scope":"video","kind":"cumulative","source":"youtube_studio",
                           "as_of":None,"fetched_at":when,"method":method,"original_label":label})
        dd=details.get(key,{})
        if "reported_views" not in dd and views not in (None,""):
            append("views",int_de(views),"YouTube Studio Inhaltsliste: kumulierte Aufrufe","count","Aufrufe",fetched,"studio_content_list")
        if dd and details_fetched is None:raise ValueError("Separate Abrufzeit der Detailseite fehlt.")
        for field,value in dd.items():
            if field not in AUDIENCE:
                if value is not None:raise ValueError("Nicht unterstützte Kennzahl.")
                continue
            if value is None:continue
            key_metric,label,unit,definition=AUDIENCE[field]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or (unit=="count" and value!=int(value)):
                raise ValueError("Ungültiger Detailwert.")
            if (value<0 and key_metric!="net_subscribers") or (unit=="percent" and value>100):
                raise ValueError("Detailwert außerhalb des gültigen Bereichs.")
            append(key_metric,value,definition,unit,label,details_fetched,"studio_video_analytics")
    if set(details)-seen:raise ValueError("Nicht zugeordnete Einzelanalyse.")
    return {"videos":videos,"measurements":metrics}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channel",required=True)
    p.add_argument("--fetched-at",required=True)
    p.add_argument("--details-fetched-at")
    args=p.parse_args()
    json.dump(normalize(json.load(sys.stdin),args.channel,args.fetched_at,args.details_fetched_at),
              sys.stdout,ensure_ascii=False)
    print()
