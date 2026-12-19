"""Read-only, rolling seven-day learning report. No schedule or rule mutations.

The reporting week is defined by when each selected measurement was due.
This keeps 7d and 28d follow-ups visible independently of this week's uploads.
Require the same exact age as the briefing, a verified snapshot,
one common fetch, known topic, comparable duration and matching definitions.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import groupby
from operator import itemgetter
from statistics import median

from .observed import _GROWTH, _summarize
from .store import AGES

WEEK = timedelta(days=7)
NAMES = {"youtube": "Abos", "tiktok": "Follower"}
ALTERNATIVE = ("Nachrichtenlage, Bekanntheit des Sprechers, Originalquelle und bezahlte "
               "Ausspielung können Unterschiede erklären. Der Vergleich belegt keine Schnittwirkung.")


def _published(db, platform, start, end, age):
    # A day-only publication counts only if its whole Berlin day is in the
    # reporting period. It can never enter the hourly comparison.
    return db.execute("""
        SELECT count(*) AS published_video_count,
               count(*) FILTER (WHERE published_at IS NULL) AS without_time,
               count(*) FILTER (WHERE published_at > %s) AS not_due
        FROM videos WHERE platform = %s AND kind = 'VIDEO' AND (
            (published_at > %s AND published_at <= %s) OR
            (published_at IS NULL AND (published_on::timestamp AT TIME ZONE 'Europe/Berlin') >= %s
              AND ((published_on+1)::timestamp AT TIME ZONE 'Europe/Berlin') <= %s))
    """, (end-age, platform, start, end, start, end)).fetchone()


def _reach(row):
    # Only explicit archive metadata. Absence of a promotion flag is not
    # evidence of organic distribution.
    reach = row["reach_type"]
    paid = row["paid"]
    if reach in ("organic", "paid", "mixed"):
        if (reach == "organic" and paid is True) or (reach == "paid" and paid is False):
            return "unknown"
        return reach
    return "paid" if paid is True else "organic" if paid is False else "unknown"


def _sample(rows, platform, hours):
    """Require the exact target age and prefer Studio over other equal-age sources."""
    growth = _GROWTH[platform]
    snapshots = defaultdict(list)
    known = {}
    for row in rows:
        if row["metric"] is not None:
            # A correction for the same source, metric and data timestamp
            # is ambiguous even if the second fetch happened later.
            identity = row["source"], row["as_of"], row["metric"]
            point = row["definition"], row["value"]
            if known.setdefault(identity, point) != point:
                return None, True
            snapshots[row["source"], row["as_of"], row["fetched_at"]].append(row)
    samples = []
    for (source, stamp, fetched), values in snapshots.items():
        summary = next(_summarize({}, values, growth), None)
        if not summary:
            continue
        if summary["excluded_conflicts"]:
            return None, True
        if summary["paired"]:
            elapsed = (stamp - values[0]["published_at"]).total_seconds() / 3600
            if elapsed != hours:
                continue
            samples.append(dict(source=source, as_of=stamp, fetched_at=fetched, age_hours=elapsed,
                                definition=summary["definition"], views_definition=summary["views_definition"],
                                absolute=summary["absolute"], views=summary["views"]))
    if not samples:
        return None, False
    closest = min(samples, key=lambda x: (abs(x["age_hours"] - hours),
                  x["source"] != platform + "_studio", -x["fetched_at"].timestamp(),
                  x["source"], x["as_of"]))
    return closest, False


def _due(db, platform, start, end, hours, tolerance):
    age = timedelta(hours=hours)
    rows = db.execute("""
        SELECT v.id, v.video_id, v.channel_id, v.published_at, v.format, v.topic, v.duration_seconds,
               v.attributes->>'reach_type' AS reach_type, v.attributes->'paid' AS paid,
               o.video_pk, o.source, o.metric, o.definition, o.value, o.as_of, o.fetched_at
        FROM videos v LEFT JOIN observations o
          ON o.video_pk = v.id AND o.platform = v.platform AND o.channel_id = v.channel_id
         AND o.kind = 'cumulative' AND o.unit = 'count' AND o.scope = 'video'
         AND o.metric IN ('views', %s) AND o.position_seconds IS NULL
         AND o.period_start IS NULL AND o.period_end IS NULL
         AND o.period_from_on IS NULL AND o.period_through_on IS NULL
         AND o.as_of <= o.fetched_at AND o.fetched_at <= %s
         AND o.age_hours BETWEEN %s AND %s
         AND abs(EXTRACT(epoch FROM o.as_of - v.published_at) - o.age_hours*3600) < 0.001
        WHERE v.platform = %s AND v.kind = 'VIDEO' AND v.format <> 'photo'
          AND v.published_at > %s AND v.published_at <= %s
        ORDER BY v.id
    """, (_GROWTH[platform], end, hours-tolerance, hours+tolerance, platform, start-WEEK-age, end-age))
    for pk, group in groupby(rows, key=itemgetter("id")):
        records = list(group)
        row = records[0]
        sample, conflict = _sample(records, platform, hours)
        yield dict(id=pk, video_id=row["video_id"], current=row["published_at"] > start-age, reach=_reach(row),
                   channel_id=row["channel_id"], topic=row["topic"], format=row["format"],
                   duration=row["duration_seconds"], sample=sample, conflict=conflict)


def _totals(group, definition):
    evidence = [dict(archive_id=v["id"], video_id=v["video_id"], **v["sample"]) for v in group if v["sample"]
                and _identity(v["sample"]) == definition]
    count = len(evidence)
    views = sum(s["views"] for s in evidence) if count else None
    absolute = sum(s["absolute"] for s in evidence) if count else None
    return dict(eligible=len(group), paired=count, views=views, absolute=absolute,
                rate=1000 * absolute / views if count else None,
                median=median(1000 * s["absolute"] / s["views"] for s in evidence) if count else None,
                data_as_of=max((s["as_of"] for s in evidence), default=None),
                video_ids=[s["archive_id"] for s in evidence], evidence=evidence)


def _identity(sample):
    return sample["source"], sample["definition"], sample["views_definition"]


def _cohorts(videos):
    groups = defaultdict(list)
    for v in videos:
        if v["topic"] and v["topic"].strip() and v["duration"]:
            groups[v["channel_id"], v["format"], v["topic"], v["reach"]].append(v)
    for (channel, fmt, topic, reach), group in sorted(groups.items()):
        # Disjoint, duration-ordered bands. Even the longest member must be
        # within 20% of the shortest. No comparison across different sources.
        bands = []
        for v in sorted(group, key=itemgetter("duration", "id")):
            if not bands or v["duration"] > 1.2 * bands[-1][0]["duration"]:
                bands.append([])
            bands[-1].append(v)
        for band in bands:
            current = [v for v in band if v["current"]]
            previous = [v for v in band if not v["current"]]
            definitions = sorted({_identity(v["sample"]) for v in current if v["sample"]})
            for key in definitions:
                this = _totals(current, key)
                prior = _totals(previous, key)
                comparable = min(this["paired"], prior["paired"]) >= 5
                yield dict(**this, channel_id=channel, format=fmt, topic=topic, reach=reach,
                           duration_min=band[0]["duration"], duration_max=band[-1]["duration"],
                           source=key[0], definition=key[1], views_definition=key[2],
                           status="descriptive" if comparable else "hypothesis", previous=prior,
                           delta_per_1000=this["rate"] - prior["rate"] if comparable else None)


def _evidence_check(note, index, cohorts):
    # Experiment IDs are platform IDs, never database primary keys. An ID
    # appearing in two channels cannot be attributed without a channel key.
    requested = note.get("evidence_video_ids", [])
    distinct = set(requested)
    matched = [index[key][0] for key in distinct if len(index.get(key, ())) == 1]
    ids = {v["id"] for v in matched if v["sample"]}
    complete = bool(ids) and len(ids) == len(distinct) == len(requested)
    same_group = complete and any(ids <= set(c["video_ids"] + c["previous"]["video_ids"])
                                  for c in cohorts)
    return dict(requested=len(requested), duplicates=len(requested)-len(distinct),
                unmatched_in_window=len(distinct)-len(matched), paired=len(ids),
                archive_ids=sorted(ids), one_cohort=same_group,
                assessment="Nur Messbelege geprüft. Zuordnung zu Test und Kontrolle redaktionell prüfen."
                if same_group else "Belege fehlen, sind mehrdeutig oder verteilen sich auf verschiedene Gruppen.")


def _experiments(db, platform, start, end, videos, cohorts):
    # Treat free-text outcomes as editorial notes only. Legacy plans contain
    # no immutable assignment of treatment/control videos, or stop condition.
    records = db.execute("""
        SELECT id, created_at, content, (content->>'review_at')::timestamptz AS review_at FROM experiments
        WHERE content->>'platform' = %s AND created_at <= %s AND
             (created_at > %s OR (content->>'review_at')::timestamptz > %s)
        ORDER BY created_at DESC, id
    """, (platform, end, start, start))
    index = defaultdict(list)
    for video in videos:
        index[video["video_id"]].append(video)
    return [dict(row["content"], id=str(row["id"]), created_at=row["created_at"], review_at=row["review_at"],
                 evidence_check=_evidence_check(row["content"], index, cohorts)) for row in records]


def _platform(db, platform, start, end, hours, tolerance):
    published = _published(db, platform, start, end, timedelta(hours=hours))
    videos = list(_due(db, platform, start, end, hours, tolerance))
    current = [v for v in videos if v["current"]]
    paired = [v for v in current if v["sample"]]
    conflicts = sum(v["conflict"] for v in current)
    coverage = dict(eligible=len(current), paired=len(paired), without_time=published["without_time"],
                    not_due=published["not_due"], excluded_conflicts=conflicts,
                    missing=len(current)-len(paired)-conflicts,
                    missing_metadata=sum(not v["topic"] or not v["duration"] for v in paired))
    cohorts = list(_cohorts(videos))
    comparable = [c for c in cohorts if c["status"] == "descriptive"]
    status = "descriptive" if comparable else "hypothesis" if cohorts else "inconclusive"
    notes = _experiments(db, platform, start, end, videos, cohorts)
    target = f"Direkt zugerechnete {NAMES[platform]} je 1.000 Aufrufe nach {hours} Stunden"
    keep = None
    if comparable:
        keep = (f"Die Messung nach {hours} Stunden als Referenz beibehalten. "
                "Eine neue Schnittregel lässt sich aus dem Wochenvergleich nicht ableiten.")
    question = {
        "inconclusive": "Fehlen die genaue Veröffentlichungszeit, ein gemeinsamer Datenstand oder Angaben zu Thema und Dauer?",
        "hypothesis": "Liegen für dieselbe Gruppe in beiden Wochen je fünf eindeutige Wertepaare vor?",
        "descriptive": "Bleibt der Unterschied bei ähnlicher Nachrichtenlage, Quelle und demselben Sprecher bestehen?",
    }[status]
    change = ("Beim nächsten regulären Beitrag nur das erste Bild ändern und dort die Zuschauerfrage zeigen. "
              "Originalton, Kontext und Abspann beibehalten.")
    plan = dict(change=change, target=target, age_hours=hours,
                comparison="Gleicher Kanal, gleiches Thema und Format, ähnliche Dauer, gleiche Reichweitenart und Datenquelle.",
                stop_criterion="Bei fehlendem Datenstand, widersprüchlichen Werten oder einer zweiten Schnittänderung offenlassen.")
    # A recorded plan takes precedence over a new suggestion. Preserve the
    # plan's own metric and comparison text, never retrofit this report's goal.
    upcoming = min((note for note in notes if note.get("state") == "planned"
                    and note.get("review_at") and note["review_at"] > end and note.get("change")),
                   key=itemgetter("review_at", "id"), default=None)
    if upcoming:
        change = upcoming["change"]
        plan = dict(experiment_id=upcoming["id"], change=change, target=upcoming.get("metric"),
                    comparison=upcoming.get("comparison"), review_at=upcoming["review_at"],
                    age_hours=upcoming.get("age_hours"), stop_criterion=upcoming.get("stop_criterion"))
    return dict(published_video_count=published["published_video_count"], status=status, target=target,
                metric=_GROWTH[platform], age_hours=hours, tolerance_hours=tolerance, coverage=coverage,
                cohorts=cohorts, keep=keep, open_question=question, next_change=change, next_test=plan,
                alternative=ALTERNATIVE, experiments=notes, rules_changed=False,
                caveats=["Nur belegte Messalter. Unter fünf Paaren je Woche bleibt der Vergleich eine Hypothese.",
                         "Abdeckung je Gruppe nicht über Definitionen addieren.",
                         "Versuchsergebnisse sind dokumentierte Einschätzungen. Keine automatische Übernahme."])


def weekly_report(db, *, age_hours=24, now=None):
    """Called from the existing authorized reader route using its own connection."""
    if type(age_hours) is not int or age_hours not in AGES:
        raise ValueError("Unbekannter Messzeitpunkt.")
    end = datetime.now(timezone.utc) if now is None else now
    if end.utcoffset() is None:
        raise ValueError("Berichtsende benötigt eine Zeitzone.")
    end = end.astimezone(timezone.utc)
    start = end - WEEK
    tolerance = 0
    return {"period_start": start, "period_end": end, "previous_period_start": start-WEEK,
            "platforms": {p: _platform(db, p, start, end, age_hours, tolerance) for p in _GROWTH}}
