"""Conservative, read-only evidence for suggestions about the opening of a cut."""

from collections import defaultdict
from math import isfinite
import re
from statistics import median
from unicodedata import normalize
from urllib.parse import urlsplit

from fastapi import HTTPException

from .source_access import source_access
from .editorial_profile import afd_presence_check, editorial_profile
from .store import quote_flags, same_observation, unambiguous


KINDS = ("context_summary", "direct_original", "question")
MIN_CASES = 5
MIN_GAP_PP = 3.0
DURATION_BAND = (0.8, 1.2)
RETENTION_SECOND = 3.0
MAX_VIDEOS = 100
SOURCE_BY_PLATFORM = {
    "youtube": {"youtube_studio", "youtube_analytics"},
    "tiktok": {"tiktok_studio", "tiktok_api", "metricool"},
}

LIMITATIONS = (
    "Beschreibender Vergleich, kein Ursachennachweis und keine Wachstumsprognose.",
    "Nur exakt belegtes Messalter; fehlende Werte und nicht vergleichbare Quellfelder bleiben offen.",
    "Ähnliche Dauer ist kein Kontrollversuch. Thema, Zeitpunkt, Ausspielung und weitere Schnittmerkmale können sich unterscheiden.",
)

ACTIONS = {
    "context_summary": "Als nächsten kontrollierten Test eine knappe sachliche Einordnung vor dem ersten O-Ton erproben.",
    "direct_original": "Als nächsten kontrollierten Test direkt mit einem verständlichen Originalsatz einsteigen.",
    "question": "Als nächsten kontrollierten Test mit einer präzisen Frage beginnen, die das Video tatsächlich beantwortet.",
}

REASONS = {
    "missing_comparison": "Für einen Vergleich fehlen ein konkretes Thema, Format oder eine geplante Gesamtdauer.",
    "source_not_ready": "Zuerst die redaktionell offenen Angaben zu dieser Idee klären.",
    "source_policy": "Keine freigegebene Herkunft aus der lokalen Quellenrichtlinie verwendbar.",
    "few_matching_groups": "Für mindestens zwei Einstiegsarten fehlen je fünf vergleichbare, bestätigte Originalfälle.",
    "no_measured_opening_signal": "Keine kompatiblen Weitersehraten oder tatsächlich beobachteten Bindungspunkte bei drei Sekunden.",
    "no_clear_gap": "Die beobachteten Mediane liegen weniger als drei Prozentpunkte auseinander.",
    "observed_difference": "Die Unterschiede sind eine überprüfbare Testhypothese, kein vorhergesagter Vorteil.",
}


def _empty(platform, topic, format, duration, age, reason):
    return {
        "status": "insufficient_evidence",
        "reason": reason,
        "message": REASONS[reason],
        "comparison": {
            "platform": platform, "topic": topic, "format": format, "age_hours": age,
            "duration_seconds": duration, "duration_range_seconds": (
                [duration * DURATION_BAND[0], duration * DURATION_BAND[1]] if duration is not None else None
            ),
            "minimum_per_opening": MIN_CASES,
            "minimum_gap_pp": MIN_GAP_PP,
            "matching_videos": 0,
            "measured_videos": 0,
            "recent_video_limit": MAX_VIDEOS,
        },
        "primary_metric": None,
        "groups": [],
        "data_as_of": None,
        "growth": {"status": "insufficient_evidence", "reason": "Keine passenden zugeordneten Wertepaare.", "groups": []},
        "recommendation": None,
        "limitations": list(LIMITATIONS),
    }


def _cohort(db, platform, topic, format, duration, exclude):
    return db.execute(
        """
        WITH labelled AS (
            SELECT v.id, v.channel_id, v.video_id, v.group_key, v.source_id, v.source_url, v.published_at,
              CASE
                WHEN ec.status='passed' AND p.briefing->>'platform'=v.platform
                     AND p.decisions->'opening'->>'kind'=ANY(%s)
                  THEN p.decisions->'opening'->>'kind'
                WHEN v.attributes->'opening_reviewed'='true'::jsonb
                     AND v.attributes->>'opening_kind'=ANY(%s)
                  THEN v.attributes->>'opening_kind'
              END AS opening_kind,
              CASE
                WHEN ec.status='passed' AND p.briefing->>'platform'=v.platform
                     AND p.decisions->'opening'->>'kind'=ANY(%s)
                  THEN 'linked_export'
                ELSE 'reviewed_archive'
              END AS provenance
            FROM videos v
            LEFT JOIN publications pub ON pub.video_pk=v.id
            LEFT JOIN productions p ON p.id=pub.production_id
            LEFT JOIN export_checks ec ON ec.production_id=pub.production_id AND ec.file_sha256=pub.file_sha256
            WHERE v.platform=%s AND v.kind='VIDEO' AND v.format=%s AND v.topic=%s
              AND v.duration_seconds BETWEEN %s AND %s
              AND v.published_at IS NOT NULL AND v.published_at<=now()
              AND (%s::bigint IS NULL OR v.id<>%s)
        )
        SELECT * FROM labelled WHERE opening_kind IS NOT NULL
        ORDER BY published_at DESC,id DESC LIMIT %s
        """,
        (list(KINDS), list(KINDS), list(KINDS), platform, format, topic,
         duration * DURATION_BAND[0], duration * DURATION_BAND[1], exclude, exclude, MAX_VIDEOS),
    ).fetchall()


def _rows(db, cohort, hours, sources, growth_metric):
    if not cohort or not sources:
        return []
    return unambiguous(db.execute(
        """
        SELECT * FROM observations
        WHERE video_pk=ANY(%s) AND source=ANY(%s) AND scope='video'
          AND kind='cumulative' AND as_of IS NOT NULL AND age_hours=%s
          AND period_start IS NULL AND period_end IS NULL
          AND period_from_on IS NULL AND period_through_on IS NULL
          AND metric=ANY(%s)
        ORDER BY as_of DESC,fetched_at DESC,id DESC
        """,
        ([v["id"] for v in cohort], sorted(sources), hours,
         ["retention_curve", "stayed_to_watch", "views", growth_metric]),
    ).fetchall())


def _opening_metric(row, platform, media_format):
    value = row["value"]
    if row["unit"] != "percent" or not isfinite(value) or value < 0:
        return False
    if row["metric"] == "retention_curve":
        # A recorded 2.5/4-second value is not a recorded 3-second value.
        # Retention can exceed 100% because of repeat plays.
        return row["position_seconds"] == RETENTION_SECOND
    return (platform == "youtube" and media_format == "short" and row["metric"] == "stayed_to_watch"
            and row["position_seconds"] is None and value <= 100)


def _material_keys(v):
    # Repeated cuts with any known shared source shouldn't inflate the sample.
    return {(field, v[field]) for field in ("group_key", "source_id", "source_url", "video_id") if v[field]}


def _groups_for_series(cohort, unique_rows):
    seen = set()
    groups = defaultdict(list)
    for v in cohort:
        obs = unique_rows.get(v["id"])
        if obs is None:
            continue
        keys = _material_keys(v)
        already_used = not seen.isdisjoint(keys)
        seen.update(keys)
        if not already_used:
            groups[v["opening_kind"]].append((v, obs))
    return groups


def _growth(groups, rows, goal):
    if not groups:
        return {"status": "insufficient_evidence", "reason": "Keine passenden zugeordneten Wertepaare.", "groups": []}
    by_video = defaultdict(list)
    for row in rows:
        if (row["unit"] == "count" and row["position_seconds"] is None
                and isfinite(row["value"]) and row["value"] == int(row["value"])):
            by_video[row["video_pk"]].append(row)
    channels = defaultdict(lambda: defaultdict(list))
    for label, cases in groups.items():
        for v, _ in cases:
            observations = by_video[v["id"]]
            view = [r for r in observations if r["metric"] == "views" and r["value"] > 0]
            gains = [r for r in observations if r["metric"] == goal and r["value"] >= 0]
            used = set()
            for event in gains:
                for count in view:
                    key = (event["source"], event["definition"], count["definition"])
                    if key not in used and same_observation(event, count):
                        channels[key][label].append((v["video_id"], int(event["value"]), int(count["value"])))
                        used.add(key)
    if not channels:
        return {"status": "insufficient_evidence", "reason": "Keine passenden zugeordneten Wertepaare.", "groups": []}
    # One denominator/definition/source for every displayed opening group.
    key, paired = sorted(channels.items(), key=lambda i: (
        -sum(len(a) >= MIN_CASES for a in i[1].values()), -sum(map(len, i[1].values())), i[0]
    ))[0]
    result = []
    for label, pairs in sorted(paired.items()):
        total = sum(g for _, g, _ in pairs)
        views = sum(v for _, _, v in pairs)
        result.append({"opening_kind": label, "n": len(pairs), "followers_or_subscribers": total, "views": views,
                       "per_1000_views": round(1000 * total / views, 3) if views else None,
                       "video_ids": [v for v, _, _ in pairs]})
    enough = sum(g["n"] >= MIN_CASES for g in result) >= 2
    return {"status": "secondary_descriptive" if enough else "insufficient_evidence",
            "metric": goal, "source": key[0], "gain_definition": key[1], "views_definition": key[2],
            "reason": ("Nur ergänzende Zuordnung, kein Beweis für Wachstum durch den Einstieg." if enough
                       else "Weniger als fünf kompatible zugeordnete Wertepaare in mindestens zwei Gruppen."),
            "groups": result}


def opening_guidance(db, platform, topic, format, duration, age, *, exclude=None, access=None):
    if not topic or not format or duration is None:
        return _empty(platform, topic, format, duration, age, "missing_comparison")
    access = access or source_access()
    sources = {s for s in SOURCE_BY_PLATFORM[platform] if access.status(platform, s) in {"not_blocked", "unconfigured"}}
    if not sources:
        return _empty(platform, topic, format, duration, age, "source_policy")
    result = _empty(platform, topic, format, duration, age, "no_measured_opening_signal")
    cohort = _cohort(db, platform, topic, format, duration, exclude)
    result["comparison"]["matching_videos"] = len(cohort)
    goal = "subscribers_gained" if platform == "youtube" else "followers_gained"
    rows = _rows(db, cohort, age, sources, goal)
    channel = {v["id"]: v["channel_id"] for v in cohort}
    series = defaultdict(dict)
    for row in rows:
        if _opening_metric(row, platform, format):
            key = (row["metric"], row["source"], row["definition"], row["unit"], row["position_seconds"], channel[row["video_pk"]])
            series[key].setdefault(row["video_pk"], row)
    candidates = []
    for key, values in series.items():
        groups = _groups_for_series(cohort, values)
        # One channel and one exact metric definition/denominator per comparison.
        n = sum(map(len, groups.values()))
        good = sorted((len(a) for a in groups.values() if len(a) >= MIN_CASES), reverse=True)
        priority = (not (len(good) >= 2), 0 if key[0] == "stayed_to_watch" else 1,
                    -(good[1] if len(good) >= 2 else 0), -n, key)
        candidates.append((priority, key, groups, n))
    if not candidates:
        return result
    _, key, groups, n = min(candidates, key=lambda a: a[0])
    result["comparison"]["measured_videos"] = n
    result["primary_metric"] = dict(zip(("metric", "source", "definition", "unit", "position_seconds", "channel_id"), key))
    result["growth"] = _growth(groups, rows, goal)
    result["data_as_of"] = max(o["as_of"] for cases in groups.values() for _, o in cases).isoformat()
    result["groups"] = summaries = [
        {"opening_kind": label, "n": len(cases), "median_percent": round(median(values), 4),
         "min_percent": min(values), "max_percent": max(values),
         "video_ids": [v["video_id"] for v, _ in cases],
         "linked_export_n": sum(v["provenance"] == "linked_export" for v, _ in cases)}
        for label, cases in sorted(groups.items())
        for values in [[o["value"] for _, o in cases]]
    ]
    good = sorted((g for g in summaries if g["n"] >= MIN_CASES),
                  key=lambda g: (-g["median_percent"], g["opening_kind"]))
    if len(good) < 2:
        reason = "few_matching_groups"
    else:
        winner, runner_up = good[:2]
        gap = round(winner["median_percent"] - runner_up["median_percent"], 4)
        if gap < MIN_GAP_PP:
            result["status"] = "no_clear_direction"
            reason = "no_clear_gap"
        else:
            result["status"] = "evidence_test_candidate"
            reason = "observed_difference"
            result["recommendation"] = {"opening_kind": winner["opening_kind"], "comparison_kind": runner_up["opening_kind"],
                                        "median_gap_pp": gap, "action": ACTIONS[winner["opening_kind"]]}
    result["reason"] = reason
    result["message"] = REASONS[reason]
    return result


def _direct_link(value):
    if not isinstance(value, str):
        return False
    try:
        p = urlsplit(value)
        return bool(p.scheme == "https" and p.hostname and not p.username and not p.password
                    and p.port in (None, 443) and p.path not in ("", "/"))
    except ValueError:
        return False


def _text(x):
    return isinstance(x, str) and bool(x.strip())


CONTEXT_FIELDS = ("speaker", "original_quote", "previous_sentence", "next_sentence")
EXCHANGE_KINDS = {"direct_exchange", "interjection_and_response", "opposing_statements"}


def _complete_quote(segment):
    return isinstance(segment, dict) and all(_text(segment.get(field)) for field in CONTEXT_FIELDS)


def _speaker(label):
    label = normalize("NFKC", label).casefold()
    # Ignore ordinary title/party formatting before comparing recorded names.
    label = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", label)
    label = re.sub(r"\b(?:dr|prof|md[bpl])\.?(?=\W|$)", " ", label)
    return " ".join(re.findall(r"[^\W_]+", label, re.UNICODE))


def documented_exchange(idea):
    kind = idea.get("exchange_kind", "unknown")
    result = {"exchange_kind": kind, "exchange_documented": False, "exchange_segments": [],
              "evidence_reason": "Kein belegter Wortwechsel für diese Themenkarte erfasst."}
    if kind not in EXCHANGE_KINDS:
        return result
    link = idea.get("exchange_evidence")
    segments = idea.get("source_segments") or []
    if not isinstance(link, dict) or not _text(link.get("note")):
        result["evidence_reason"] = "Für den markierten Austausch fehlt eine nachvollziehbare Belegnotiz."
        return result
    first, response = link.get("first_segment_index"), link.get("response_segment_index")
    if type(first) is not int or type(response) is not int or not 0 <= first < response < len(segments):
        result["evidence_reason"] = "Die Belegnotiz braucht zwei existierende Abschnitte in Originalreihenfolge."
        return result
    a, b = segments[first], segments[response]
    if not _complete_quote(a) or not _complete_quote(b):
        result["evidence_reason"] = "Für beide Abschnitte fehlen eigenständige Originalzitate, Sprecher oder Satzkontext."
        return result
    if not _speaker(a["speaker"]) or not _speaker(b["speaker"]) or _speaker(a["speaker"]) == _speaker(b["speaker"]):
        result["evidence_reason"] = "Die belegten Abschnitte müssen zwei unterscheidbaren Sprechern zugeordnet sein."
        return result
    if not (a["start_seconds"] < a["end_seconds"] <= b["start_seconds"] < b["end_seconds"]):
        result["evidence_reason"] = "Die Belegabschnitte überlappen oder folgen nicht der ursprünglichen Reihenfolge."
        return result
    flags = idea.get("context_flags") or quote_flags(segments)
    if any(flag.get("segment") in (first,response) for flag in flags):
        result["evidence_reason"] = "Eine offene Kontextmarkierung verhindert, diesen Austausch hervorzuheben."
        return result
    result.update(exchange_documented=True, evidence_reason=(
        "Zwei zugeordnete Originalzitate mit Kontext und Belegnotiz; redaktioneller Vorrang, kein gemessener Reichweiteneffekt."
    ), exchange_evidence_note=link["note"], exchange_segments=[
        {"index": i, "speaker": seg["speaker"], "start_seconds": seg["start_seconds"], "end_seconds": seg["end_seconds"]}
        for i, seg in ((first,a),(response,b))
    ])
    return result


def editorial_readiness(idea):
    segs = idea.get("source_segments") or []
    complete = bool(segs) and all(_complete_quote(s) for s in segs)
    flags = idea.get("context_flags") or quote_flags(segs)
    duplicate = any(d.get("overlaps") for d in idea.get("possible_duplicates") or [])
    checks = [
        {"name": "source_link", "complete": _direct_link(idea.get("source_url")),
         "reason": "Einen konkreten HTTPS-Quellenlink hinterlegen."},
        {"name": "rights_record", "complete": idea.get("rights") == "verified",
         "reason": "Eine dokumentierte Rechteprüfung fehlt. Die Einschätzung erteilt keine Freigabe."},
        {"name": "quote_context", "complete": complete and not flags,
         "reason": "Sprecher, Originalzitat und Kontext beiderseits prüfen; offene Schnittmarkierungen klären."},
        {"name": "editorial_question", "complete": _text(idea.get("audience_question")) and idea.get("stage") not in (None, "unknown"),
         "reason": "Eine beantwortbare Zuschauerfrage und den tatsächlichen Verfahrensstand festhalten."},
        {"name": "overlap_review", "complete": not duplicate,
         "reason": "Überschneidung mit bereits verwendeten Quellsegmenten redaktionell prüfen."},
    ]
    blockers = [x["reason"] for x in checks if not x["complete"]]
    if not checks[0]["complete"]:
        status = "needs_source"
    elif not checks[1]["complete"]:
        status = "rights_unverified"
    elif blockers:
        status = "needs_context"
    else:
        status = "eligible_for_editorial_review"
    return {"status": status, "checks": checks, "blockers": blockers,
            "notice": "Einschätzung anhand der gespeicherten Angaben; kein Abruf der Quelle, keine Veröffentlichungsfreigabe."}


def assess_candidates(db, platform, format, duration, age, limit, idea_id):
    selection = db.execute(
        """SELECT id,content,created_at FROM ideas
           WHERE (%s::uuid IS NULL OR id=%s)
           ORDER BY (content->>'rights'='verified') DESC,created_at DESC,id LIMIT 100""",
        (idea_id, idea_id),
    ).fetchall()
    if idea_id is not None and not selection:
        raise HTTPException(404, "Themenkarte nicht gefunden.")
    access = source_access()
    evidence_cache = {}
    ranked = []
    for row in selection:
        idea = row["content"]
        topic = idea.get("comparison_topic") or idea["title"]
        aim = duration if duration is not None else idea.get("target_duration_seconds")
        readiness = editorial_readiness(idea)
        exchange = documented_exchange(idea)
        focus = afd_presence_check(idea)
        if readiness["status"] != "eligible_for_editorial_review":
            evidence = _empty(platform, topic, format, aim, age, "source_not_ready")
            priority, order = "resolve_readiness", 2
        else:
            key = (topic, aim)
            if key not in evidence_cache:
                evidence_cache[key] = opening_guidance(db, platform, topic, format, aim, age, access=access)
            evidence = evidence_cache[key]
            if evidence["recommendation"]:
                priority, order = "review_evidence_test", 0
            else:
                priority, order = "review_evidence_missing", 1
        # Keep the source gate, editorial exchange preference and
        # measurement guidance separate. None is a prediction or publishing approval.
        exchange_order = 2
        if exchange["exchange_documented"] and order < 2:
            exchange_order = 1 if exchange["exchange_kind"] == "opposing_statements" else 0
        ranked.append((order == 2, focus["status"] != "documented", exchange_order, order, -row["created_at"].timestamp(), str(row["id"]), {
            "idea_id": str(row["id"]), "title": idea["title"], "source_url": idea.get("source_url"),
            "priority": priority, "readiness": readiness, "opening_evidence": evidence, **exchange,
            "afd_presence_check": focus,
            "editorial_next_step": readiness["blockers"][0] if readiness["blockers"] else focus["reason"] if focus["status"] != "documented" else idea["next_step"],
        }))
    ranked.sort(key=lambda i: i[:6])
    return {"platform": platform, "format": format, "age_hours": age,
            "assessed": len(ranked), "editorial_profile": editorial_profile(), "items": [i[6] for i in ranked[:limit]],
            "ranking": "Zuerst Quellen- und Kontextreife, dann belegte AfD-Beteiligung und belegter Wortwechsel vor getrennten Gegenpositionen und Soloausschnitten. Danach nachvollziehbarer Schnittversuch vor offener Datenlage."}
