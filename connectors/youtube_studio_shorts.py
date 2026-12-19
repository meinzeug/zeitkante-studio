#!/usr/bin/env python3
"""Read authorized public Shorts rows from stdin, without network access.

Rows: [DD.MM.YYYY, M:SS, video_id, original_title, German views or null].
An optional visibility map must confirm "public" for every ID. A list_as_of
may only describe the list. details[id] accepts the fields in AUDIENCE,
retention_curve [{position_seconds, percent}], fetched_at and as_of. Each
timestamp needs an offset. An unknown as_of stays null. To preserve both list
and detail observations of views, set keep_list_views to true explicitly.
"""
import argparse
from datetime import datetime
from decimal import Decimal
import json
from math import isfinite
import re
import sys
from zoneinfo import ZoneInfo

CHANNEL = re.compile(r"UC[0-9A-Za-z_-]{22}")
ID = re.compile(r"[0-9A-Za-z_-]{11}")
COUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)")
BERLIN = ZoneInfo("Europe/Berlin")
MAX_EXACT = 2**53 - 1  # observation values use double precision
AUDIENCE = {
    "reported_views": ("views","Aufrufe","count","YouTube Studio Videostatistiken: Aufrufe seit Veröffentlichung"),
    "engaged_views": ("engaged_views","Engaged Views","count","YouTube Studio: Engaged Views seit Veröffentlichung, keine Abschlussrate"),
    "average_watch_seconds": ("average_watch_seconds","Durchschnittliche Wiedergabedauer","seconds","YouTube Studio: durchschnittliche Wiedergabedauer seit Veröffentlichung"),
    "average_viewed_percentage": ("average_viewed_percentage","Durchschnittliche Wiedergabedauer in Prozent","percent","YouTube Studio: durchschnittlich angesehener Anteil der Videodauer einschließlich Wiederholungen"),
    "likes": ("likes","Likes","count","YouTube Studio Videostatistiken: Likes seit Veröffentlichung"),
    "comments": ("comments","Kommentare","count","YouTube Studio Videostatistiken: Kommentare seit Veröffentlichung"),
    "shares": ("shares","Geteilte Inhalte","count","YouTube Studio Videostatistiken: geteilte Inhalte seit Veröffentlichung"),
    "shown_in_feed": ("shown_in_feed","Im Feed angezeigt","count","YouTube Studio: Einblendungen im Shorts-Feed seit Veröffentlichung"),
    "stayed_to_watch_percent": ("stayed_to_watch","Weiter angesehen","percent","YouTube Studio: Anteil der Zuschauer, die im Shorts-Feed weitergesehen haben"),
    "shorts_feed_reported_watch_share_percent": ("shorts_feed_reported_watch_share","Bis zum Ende angesehen (Shorts-Feed)","percent","YouTube Studio: sichtbarer Anteil der Shorts-Feed-Impressionen, Gegenkategorie Weggewischt; keine Videobindungskurve"),
    "shorts_feed_reported_swipe_percent": ("shorts_feed_reported_swipe_share","Weggewischt (Shorts-Feed)","percent","YouTube Studio: sichtbarer Anteil weggewischter Shorts-Feed-Impressionen"),
    "subscribers_gained": ("subscribers_gained","Gewonnene Abonnenten","count","YouTube Studio: diesem Video direkt zugerechnete gewonnene Abos seit Veröffentlichung"),
    "subscribers_net_display": ("net_subscribers","Abonnenten","count","YouTube Studio: angezeigte Nettoveränderung der Abonnenten seit Veröffentlichung, nicht direkt gewonnene Abos"),
    "traffic_shorts_feed_percent": ("traffic_shorts_feed","Shorts-Feed","percent","YouTube Studio: gerundeter Anteil der Aufrufe seit Veröffentlichung, die aus dem Shorts-Feed stammen"),
}


def time_value(v):
    if not isinstance(v, str):
        raise ValueError("Zeitangabe fehlt.")
    t = datetime.fromisoformat(v)
    if t.utcoffset() is None:
        raise ValueError("Zeitangabe braucht eine Zeitzone.")
    return t


def check_times(fetched, as_of, day):
    when = time_value(fetched)
    if when.astimezone(BERLIN).date() < day:
        raise ValueError("Veröffentlichungstag nach Abruf.")
    if as_of is not None:
        known = time_value(as_of)
        if known > when or known.astimezone(BERLIN).date() < day:
            raise ValueError("Datenstand außerhalb des belegbaren Zeitraums.")


def int_de(raw):
    if type(raw) not in (str, int):
        raise ValueError("Keine mehrdeutigen Dezimalzahlen als Zählung.")
    s = str(raw)
    if len(s) > 21 or not COUNT.fullmatch(s):
        raise ValueError("Nicht exakte angezeigte Zählung.")
    count = int(s.replace(".", ""))
    if count > MAX_EXACT:
        raise ValueError("Zählung nicht exakt darstellbar.")
    return count


def duration(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]", raw):
        raise ValueError("Ungeprüfte Zeitangabe.")
    a, b = map(int, raw.split(":"))
    total = a * 60 + b
    if not 0 < total <= 180:
        raise ValueError("Unplausible Dauer eines Shorts.")
    return total


def validate_number(value, unit, metric):
    if (type(value) not in (int, float) or abs(value) > MAX_EXACT or not isfinite(value)
            or (unit == "count" and value != int(value))
            or (value < 0 and metric != "net_subscribers")):
        raise ValueError("Ungültiger Detailwert.")
    # Repeated plays can push viewing duration and individual retention
    # points above 100%. A share of mutually exclusive choices cannot.
    if unit == "percent" and metric not in ("average_viewed_percentage", "retention_curve") and value > 100:
        raise ValueError("Anteil außerhalb des gültigen Bereichs.")


def detail_observations(dd, observed, day, length):
    as_of = dd.get("as_of")
    check_times(observed, as_of, day)
    base = dict(fetched_at=observed, as_of=as_of, method="studio_video_analytics")
    for field, value in dd.items():
        if field in ("as_of", "fetched_at") or value is None:
            continue
        if field == "retention_curve":
            if not isinstance(value, list) or not value:
                raise ValueError("Leere oder ungültige Bindungskurve.")
            previous = -1
            for point in value:
                if not isinstance(point, dict) or set(point) != {"position_seconds", "percent"}:
                    raise ValueError("Sekundenposition und Bindung erforderlich.")
                pos = point["position_seconds"]
                validate_number(pos, "seconds", "position_seconds")
                validate_number(point["percent"], "percent", "retention_curve")
                if not previous < pos <= length:
                    raise ValueError("Zeitposition doppelt, unsortiert oder nach Videoende.")
                previous = pos
                yield dict(**base, metric="retention_curve", position_seconds=pos, value=point["percent"],
                           definition="YouTube Studio: Zuschauerbindung an der abgelesenen Videoposition",
                           unit="percent", original_label="Zuschauerbindung")
            continue
        if field not in AUDIENCE:
            raise ValueError("Nicht unterstützte Kennzahl.")
        metric, label, unit, definition = AUDIENCE[field]
        validate_number(value, unit, metric)
        yield dict(**base, metric=metric, value=value, definition=definition, unit=unit, original_label=label)
    swipe = dd.get("shorts_feed_reported_swipe_percent")
    for key in ("shorts_feed_reported_watch_share_percent", "stayed_to_watch_percent"):
        watch = dd.get(key)
        if watch is not None and swipe is not None:
            # Allow the last displayed 0.1 percentage point of rounding.
            if abs(Decimal(str(watch)) + Decimal(str(swipe)) - 100) > Decimal("0.1"):
                raise ValueError("Gegensätzliche Feed-Anteile widersprechen sich.")


def normalize(payload, channel, fetched, details_fetched=None):
    if (not isinstance(payload, dict) or not isinstance(channel, str)
            or not CHANNEL.fullmatch(channel) or channel != payload.get("channel")):
        raise ValueError("Kanal stimmt nicht überein.")
    rows = payload.get("rows")
    details = payload.get("details", {})
    visibility = payload.get("visibility")
    keep = payload.get("keep_list_views", False)
    corroboration = payload.get("advanced_duration_checks", {})
    if not isinstance(corroboration, dict):
        raise ValueError("Unbelegte Dauerprüfung.")
    if not isinstance(rows, list) or not rows or not isinstance(details, dict) or type(keep) is not bool:
        raise ValueError("Leere oder ungültige Archivlieferung.")
    if "visibility" in payload and not isinstance(visibility, dict):
        raise ValueError("Sichtbarkeit fehlt.")
    if details_fetched is not None:
        time_value(details_fetched)
    seen, videos, measurements = set(), [], []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 5:
            raise ValueError("Fünf Felder je Studio-Zeile erforderlich.")
        raw_day, dur, key, title, views = row
        if not isinstance(key, str) or not ID.fullmatch(key) or key in seen:
            raise ValueError("Ungültige oder mehrfache Video-ID.")
        seen.add(key)
        if visibility is not None and visibility.get(key) != "public":
            raise ValueError("Sichtbarkeit nicht als öffentlich bestätigt.")
        if not isinstance(raw_day, str) or not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("Veröffentlichungstag oder Originaltitel fehlt.")
        day = datetime.strptime(raw_day, "%d.%m.%Y").date()
        check_times(fetched, payload.get("list_as_of"), day)
        # A historical Short can display 3:01 in both the content list
        # and the advanced report. Preserve the observed duration, without
        # changing the 180 s limit for new exports or granting approval.
        exception = key in corroboration
        if exception:
            proof = corroboration[key]
            if (dur != "3:01" or visibility is None or not isinstance(proof, dict)
                    or proof.get("title") != title or proof.get("duration") != dur
                    or proof.get("channel") != channel or proof.get("video_id") != key):
                raise ValueError("Widersprüchliche Dauer im erweiterten Bericht.")
            check_times(proof.get("fetched_at"), None, day)
            length = 181
        else:
            length = duration(dur)
        identity = dict(platform="youtube", channel_id=channel, video_id=key)
        videos.append({**identity, "url":f"https://www.youtube.com/shorts/{key}",
                       "published_at":None, "published_on":day.isoformat(), "published_at_precision":"date",
                       "title":title, "kind":"VIDEO", "format":"short", "duration_seconds":length})
        if visibility is not None:
            videos[-1]["attributes"] = {"visibility":"public", "verified_in":"youtube_studio_shorts",
                                        "visibility_checked_at":fetched}
        if exception:
            videos[-1]["attributes"].update(archive_duration_exception=True,
                                             advanced_duration_checked_at=proof["fetched_at"])
        base = dict(**identity, scope="video", kind="cumulative", source="youtube_studio")
        dd = details.get(key, {})
        if not isinstance(dd, dict):
            raise ValueError("Ungültige Einzelanalyse.")
        if views not in (None, ""):
            count = int_de(views)
            if keep or dd.get("reported_views") is None:
                measurements.append(dict(**base, metric="views", value=count, unit="count",
                                         original_label="Aufrufe", method="studio_content_list",
                                         definition="YouTube Studio Inhaltsliste: kumulierte Aufrufe",
                                         as_of=payload.get("list_as_of"), fetched_at=fetched))
        if dd:
            observed = dd.get("fetched_at", details_fetched)
            for item in detail_observations(dd, observed, day, length):
                measurements.append({**base, **item})
    if set(corroboration) - seen or set(details) - seen or (visibility is not None and set(visibility) != seen):
        raise ValueError("Nicht zugeordnete Einzelanalyse oder Sichtbarkeit.")
    return {"videos":videos, "measurements":measurements}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--channel", required=True)
    p.add_argument("--fetched-at", required=True)
    p.add_argument("--details-fetched-at")
    args = p.parse_args()
    try:
        answer = normalize(json.load(sys.stdin), args.channel, args.fetched_at, args.details_fetched_at)
    except ValueError:
        p.error("Studio-Lieferung abgelehnt. Kanal, Zeilen, Zeitangaben und Kennzahlen prüfen.")
    json.dump(answer, sys.stdout, ensure_ascii=False, allow_nan=False)
    print()
