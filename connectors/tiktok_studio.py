#!/usr/bin/env python3
"""Normalize one authorized TikTok Studio video report. No network or login.

Input: channel_id (@handle), video_id (string), url (public post link),
fetched_at, optional as_of / published_at / duration_seconds and metrics.
Use only the video's since-publication report. Null means missing. Supply
counts, seconds and percentages as numbers. For an abbreviated display
such as 1,2 K use {"value":1200,"rounded":true,"display":"1,2 K"}.
retention_curve is a list of {position_seconds, percent}, never interpolated.
Output targets POST /api/v1/measurements for a previously archived video.
"""
import argparse
from datetime import datetime
from decimal import Decimal
import json
from math import isfinite
import re
import sys
from urllib.parse import urlsplit

FIELDS = {
    "views": ("count", "Videoaufrufe"),
    "likes": ("count", "Likes"),
    "comments": ("count", "Kommentare"),
    "shares": ("count", "Geteilt"),
    "saves": ("count", "Gespeichert"),
    "watch_seconds": ("seconds", "Gesamte Wiedergabezeit"),
    "average_watch_seconds": ("seconds", "Durchschnittliche Wiedergabezeit"),
    "completion_rate": ("percent", "Ganzes Video angesehen"),
    "followers_gained": ("count", "Neue Follower"),
    "net_followers": ("count", "Nettoveränderung der Follower"),
    "retention_curve": ("percent", "Zuschauerbindung"),
}
SCALES = {"k":1000, "tsd.":1000, "m":1000000, "mio.":1000000}
ALLOWED = {"channel_id", "video_id", "url", "fetched_at", "as_of", "published_at", "duration_seconds", "metrics"}


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Zeitangabe fehlt.")
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Zeitangabe braucht einen Offset.")
    return stamp


def number(value, signed=False):
    if (type(value) not in (int, float) or abs(value) > 2**53-1 or not isfinite(value)
            or (not signed and value < 0)):
        raise ValueError("Ungültige Zahl.")
    return value


def check_display(display, value, unit):
    # No guessing of decimal separators, scaling, units or uncertainty.
    if not isinstance(display, str) or len(display) > 40:
        raise ValueError("Gerundete Originalanzeige fehlt.")
    matched = re.fullmatch(r"([+-]?[0-9]+(?:[.,][0-9]{1,2})?)\s*(k|tsd\.|m|mio\.|s|%)", display, re.I)
    if not matched:
        raise ValueError("Mehrdeutige gerundete Anzeige.")
    raw, suffix = matched.groups()
    suffix = suffix.lower()
    expected = "count" if suffix in SCALES else "percent" if suffix == "%" else "seconds"
    if expected != unit or Decimal(raw.replace(",", ".")) * SCALES.get(suffix, 1) != Decimal(str(value)):
        raise ValueError("Anzeige, Einheit und übergebener Wert widersprechen sich.")


def observation(identity, key, raw):
    unit, label = FIELDS[key]
    rounded = isinstance(raw, dict)
    if rounded:
        if set(raw) != {"value", "rounded", "display"} or raw["rounded"] is not True:
            raise ValueError("Gerundete Werte ausdrücklich kennzeichnen.")
        value = number(raw["value"], key == "net_followers")
        check_display(raw["display"], value, unit)
    else:
        value = number(raw, key == "net_followers")
    if (unit == "count" and value != int(value)) or (unit == "percent" and value > 100):
        raise ValueError("Ungültige Zählung oder Prozentangabe.")
    return {
        **identity, "metric":key, "value":value, "unit":unit,
        "kind":"estimate" if rounded else "cumulative",
        "original_label":label + (" · " + raw["display"] if rounded else ""),
        "definition":"TikTok Studio: " + label + " für dieses Video seit Veröffentlichung" +
                     (" (gerundete Anzeige)" if rounded else ""),
    }


def normalize(payload, expected_handle="zeitkante"):
    if (not isinstance(payload, dict) or set(payload) - ALLOWED
            or not isinstance(expected_handle, str) or not re.fullmatch(r"[a-zA-Z0-9._]{1,50}", expected_handle)
            or payload.get("channel_id") != "@" + expected_handle):
        raise ValueError("Unerwartetes Format oder Konto.")
    key, url = payload.get("video_id"), payload.get("url")
    if not isinstance(key, str) or not re.fullmatch(r"[0-9]{12,25}", key) or not isinstance(url, str):
        raise ValueError("Plattform-ID und Beitragslink erforderlich.")
    link = urlsplit(url)
    target = "/@" + expected_handle + "/video/" + key
    if (link.scheme != "https" or link.netloc not in ("www.tiktok.com", "tiktok.com")
            or link.path not in (target, target + "/")):
        raise ValueError("Konto, Video-ID und Originalbeitrag stimmen nicht überein.")
    fetched = timestamp(payload.get("fetched_at"))
    known = timestamp(payload["as_of"]) if payload.get("as_of") is not None else None
    if known and known > fetched:
        raise ValueError("Datenstand nach Abruf.")
    if payload.get("published_at") is not None and timestamp(payload["published_at"]) > (known or fetched):
        raise ValueError("Zeitpunkt vor Veröffentlichung.")
    duration = payload.get("duration_seconds")
    if duration is not None and not 0 < number(duration) <= 172800:
        raise ValueError("Ungültige Dauer.")
    metrics = payload.get("metrics")
    if not isinstance(metrics, dict) or set(metrics) - FIELDS.keys():
        raise ValueError("Unbekannte Kennzahl oder ungültiger Bericht.")
    # Retain only the verified post identity. Never persist query parameters.
    identity = dict(platform="tiktok", channel_id=payload["channel_id"], video_id=key, scope="video",
                    source="tiktok_studio", fetched_at=payload["fetched_at"], as_of=payload.get("as_of"),
                    method="studio_video_analytics · https://www.tiktok.com" + target)
    observations = []
    for field, raw in metrics.items():
        if raw is None:
            continue
        if field != "retention_curve":
            observations.append(observation(identity, field, raw))
            continue
        if not isinstance(raw, list) or not raw:
            raise ValueError("Bindungskurve ohne Punkte.")
        previous = -1
        for point in raw:
            if not isinstance(point, dict) or set(point) != {"position_seconds", "percent"}:
                raise ValueError("Sekundenposition und Bindung erforderlich.")
            pos = number(point["position_seconds"])
            if not previous < pos <= (duration or 172800):
                raise ValueError("Zeitposition doppelt, unsortiert oder nach Videoende.")
            previous = pos
            observations.append({**observation(identity, field, point["percent"]), "position_seconds":pos})
    if not observations or len(observations) > 2000:
        raise ValueError("Ein Bericht benötigt 1 bis 2.000 Einzelwerte.")
    return {"measurements":observations}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-handle", default="zeitkante")
    opts = parser.parse_args()
    try:
        answer = normalize(json.load(sys.stdin), opts.expected_handle)
    except ValueError:
        parser.error("Studio-Bericht abgelehnt. Identität, Datenstand, Werte und Einheiten prüfen.")
    json.dump(answer, sys.stdout, ensure_ascii=False, allow_nan=False)
    print()
