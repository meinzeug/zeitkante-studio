#!/usr/bin/env python3
"""Normalize the official Metricool TikTok post table. No network or credentials."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import sys
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

METRICS = {
    "TKPO07": ("views", "Aufrufe", "count", "Kumulierte Wiedergaben des Videos"),
    "TKPO08": ("likes", "Likes", "count", "Kumulierte Likes des Videos"),
    "TKPO09": ("comments", "Kommentare", "count", "Kumulierte Kommentare des Videos"),
    "TKPO10": ("shares", "Geteilte Inhalte", "count", "Kumulierte Teilvorgänge für das Video"),
    "TKPO11": ("reach", "Reichweite", "count", "Vom Anbieter ausgewiesene erreichte Personen"),
    "TKPO14": ("watch_seconds", "Gesamte Wiedergabezeit", "seconds", "Kumulierte Wiedergabezeit über alle Aufrufe in Sekunden"),
    "TKPO15": ("average_watch_seconds", "Durchschnittliche Wiedergabezeit", "seconds", "Vom Anbieter ausgewiesene durchschnittliche Wiedergabezeit in Sekunden"),
    "TKPO23": ("saves", "Speicherungen", "count", "Vom Anbieter ausgewiesene Speicherungen; nur freigegebene Konten und Zeiträume"),
}
# Do not convert ratios until the data provider's wire scale is confirmed.
# TKPO17 is a traffic source, never gained followers.

def normalize(payload, brand_tz, fetched_at, expected_handle="zeitkante"):
    tz = ZoneInfo(brand_tz)
    observed = datetime.fromisoformat(fetched_at)
    if observed.tzinfo is None:
        raise ValueError("Abrufzeit braucht eine Zeitzone.")
    headers = payload["headers"]
    if len(headers) != 1:
        raise ValueError("Genau eine Beitragsliste erwartet.")
    header = headers[0]
    cols = header["columns"]
    rows = payload["rows"]
    required = ("TKPO02", "TKPO03", "TKPO06", "TKPO22")
    if len(rows) != header["rowCount"] or len(set(cols)) != len(cols) or not set(required) <= set(cols):
        raise ValueError("Unerwartete Tabellenstruktur.")
    videos, measurements, seen = [], [], set()
    for row in rows:
        if len(row) != len(cols):
            raise ValueError("Ungültige Zeilenlänge.")
        item = dict(zip(cols, row))
        u = urlparse(item["TKPO03"])
        m = re.fullmatch(r"/@([A-Za-z0-9._]+)/(video|photo)/([0-9]{12,25})/?", u.path)
        if u.scheme != "https" or u.netloc.lower() not in ("www.tiktok.com", "tiktok.com") or not m or m[1].lower() != expected_handle:
            raise ValueError("Unerwarteter Video-Link oder Kanal.")
        kind = item["TKPO22"]
        # Metricool returns /video/ links even for confirmed PHOTO rows.
        if kind not in ("VIDEO", "PHOTO") or (kind == "VIDEO" and m[2] != "video"):
            raise ValueError("Video-ID und Typ widersprechen sich.")
        if m[3] in seen:
            raise ValueError("Doppelte Medien-ID im Abruf.")
        seen.add(m[3])
        stamp = datetime.strptime(item["TKPO02"], "%Y%m%d%H%M%S")
        a, b = stamp.replace(tzinfo=tz, fold=0), stamp.replace(tzinfo=tz, fold=1)
        if a.utcoffset() != b.utcoffset():
            raise ValueError("Mehrdeutige Veröffentlichungszeit: Quell-Offset nötig.")
        published = a.astimezone(timezone.utc)
        if published > observed:
            raise ValueError("Veröffentlichung liegt nach dem dokumentierten Abruf.")
        dur = item.get("TKPO06")
        duration = None if kind == "PHOTO" or dur in (None, "") else float(dur)
        if duration is not None and (not 0 < duration <= 86400):
            raise ValueError("Ungültige Videolänge.")
        identity = {"platform":"tiktok","channel_id":f"@{expected_handle}","video_id":m[3]}
        videos.append({**identity,"url":f"https://www.tiktok.com/@{expected_handle}/{m[2]}/{m[3]}",
                       "published_at":published.isoformat(),"title":str(item.get("TKPO05") or "Ohne Titel")[:300],
                       "kind":kind,"format":"video" if kind=="VIDEO" else "photo","duration_seconds":duration})
        if kind == "PHOTO":
            continue
        for code, (key, label, unit, definition) in METRICS.items():
            raw=item.get(code)
            if raw in (None, ""):
                continue
            num=Decimal(str(raw))
            if not num.is_finite() or num < 0 or (unit == "count" and num != num.to_integral_value()):
                raise ValueError(f"Ungültiger Messwert für {code}.")
            measurements.append({**identity,"metric":key,"value":int(num) if unit=="count" else float(num),
                                 "definition":definition,"unit":unit,"scope":"video","kind":"cumulative",
                                 "source":"metricool","as_of":None,"fetched_at":observed.isoformat(),
                                 "method":"connector","original_label":label})
    return {"videos":videos,"measurements":measurements}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brand-timezone",required=True)
    parser.add_argument("--fetched-at",required=True)
    args=parser.parse_args()
    json.dump(normalize(json.load(sys.stdin), args.brand_timezone, args.fetched_at),sys.stdout,ensure_ascii=False)
    print()

if __name__=="__main__":
    main()
