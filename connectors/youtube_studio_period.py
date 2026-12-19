#!/usr/bin/env python3
"""Normalize an authorized German YouTube Studio advanced report, offline.

Input: channel, period_from_on and period_through_on (inclusive ISO dates),
rows of [video_id, engaged views, average viewed %, gained subscribers,
shares, Shorts feed watch %, views, average watch M:SS]. Omit totals.
The date range is the report filter, never a timestamp or a measurement age.
"""
import argparse
from datetime import date
import json
import re
import sys

if __package__:
    from .youtube_studio_shorts import BERLIN, CHANNEL, ID, int_de, time_value, validate_number
else:
    from youtube_studio_shorts import BERLIN, CHANNEL, ID, int_de, time_value, validate_number


COLUMNS = (
    ("engaged_views", "Engaged Views", "count", "Engaged Views des Videos"),
    ("average_viewed_percentage", "Durchschnittliche Wiedergabedauer in Prozent", "percent",
     "Durchschnittlich angesehener Anteil der Videodauer einschließlich Wiederholungen"),
    ("subscribers_gained", "Gewonnene Abonnenten", "count",
     "Diesem Video direkt zugerechnete gewonnene Abos"),
    ("shares", "Geteilte Inhalte", "count", "Teilvorgänge für dieses Video"),
    ("shorts_feed_reported_watch_share", "Bis zum Ende angesehen", "percent",
     "Anteil im Shorts-Feed gegenüber Wegwischen, keine Abschlussrate des Videos"),
    ("views", "Aufrufe", "count", "Aufrufe des Videos"),
    ("average_watch_seconds", "Durchschnittliche Wiedergabedauer", "seconds",
     "Durchschnittliche Wiedergabedauer des Videos in Sekunden"),
)


def report_day(raw):
    if not isinstance(raw, str) or date.fromisoformat(raw).isoformat() != raw:
        raise ValueError("Kalendertag im Format JJJJ-MM-TT erforderlich.")
    return date.fromisoformat(raw)


def cell_value(raw, metric, unit):
    if unit == "count":
        return int_de(raw)
    if not isinstance(raw, str):
        raise ValueError("Originalanzeige mit Einheit fehlt.")
    if unit == "seconds":
        match = re.fullmatch(r"([0-9]{1,5}):([0-5][0-9])", raw)
        if not match:
            raise ValueError("Durchschnittliche Wiedergabedauer als M:SS erforderlich.")
        return int(match[1]) * 60 + int(match[2])
    match = re.fullmatch(r"([0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(,[0-9]{1,6})?[ \u00a0\u202f]*%", raw)
    if not match:
        raise ValueError("Deutsche Prozentangabe mit Prozentzeichen erforderlich.")
    value = float(str(int_de(match[1])) + (match[2] or "").replace(",", "."))
    validate_number(value, unit, metric)
    return value


def normalize(payload, channel, fetched):
    if (not isinstance(payload, dict) or set(payload) != {"channel", "period_from_on", "period_through_on", "rows"}
            or not isinstance(channel, str) or not CHANNEL.fullmatch(channel) or payload["channel"] != channel):
        raise ValueError("Kanal oder Berichtsformat stimmt nicht überein.")
    start = report_day(payload["period_from_on"])
    end = report_day(payload["period_through_on"])
    if not start <= end <= time_value(fetched).astimezone(BERLIN).date():
        raise ValueError("Berichtszeitraum liegt nach dem Abruf oder ist vertauscht.")
    rows = payload["rows"]
    if not isinstance(rows, list):
        raise ValueError("Berichtszeilen fehlen.")
    common = dict(platform="youtube", channel_id=channel, scope="video", kind="interval",
                  source="youtube_studio", method="studio_advanced_period", fetched_at=fetched,
                  as_of=None, period_from_on=start.isoformat(), period_through_on=end.isoformat())
    seen, measurements = set(), []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 1 + len(COLUMNS):
            raise ValueError("Video-ID und sieben Spalten je Studio-Zeile erforderlich.")
        key, *cells = (cell.strip() if isinstance(cell, str) else cell for cell in row)
        if key == "—" and all(cell in ("—", None) for cell in cells):
            continue
        if not isinstance(key, str) or not ID.fullmatch(key) or key in seen:
            raise ValueError("Ungültige oder mehrfache Video-ID. Keine Summenzeile übernehmen.")
        seen.add(key)
        for raw, (metric, label, unit, description) in zip(cells, COLUMNS, strict=True):
            if raw in ("—", None):
                continue
            value = cell_value(raw, metric, unit)
            measurements.append(dict(**common, video_id=key, metric=metric, value=value,
                                     unit=unit, original_label=label,
                                     definition="YouTube Studio im Berichtszeitraum · " + description))
    if not 1 <= len(measurements) <= 2000:
        raise ValueError("Ein Bericht benötigt 1 bis 2.000 Einzelwerte.")
    return {"measurements": measurements}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--fetched-at", required=True)
    args = parser.parse_args()
    try:
        answer = normalize(json.load(sys.stdin), args.channel, args.fetched_at)
    except ValueError:
        parser.error("Studio-Bericht abgelehnt. Kanal, Zeitraum, Spalten und Zahlenformate prüfen.")
    json.dump(answer, sys.stdout, ensure_ascii=False, allow_nan=False)
    print()
