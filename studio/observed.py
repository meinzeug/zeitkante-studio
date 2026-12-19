"""Descriptive rates from a single observed report, never age-matched comparisons."""
from collections import defaultdict
from itertools import groupby
from operator import itemgetter
from statistics import median


_REPORT = ("platform", "channel_id", "format", "source", "kind", "period_from_on",
           "period_through_on", "fetched_at", "as_of")
_GROWTH = {"youtube": "subscribers_gained", "tiktok": "followers_gained"}


def _summarize(report, rows, growth):
    # First reject ambiguity *within* a video. Grouping by definition too
    # early would allow a conflicting video to count in two different totals.
    by_video = defaultdict(lambda: {"views": set(), growth: set()})
    for row in rows:
        by_video[row["video_pk"]][row["metric"]].add((row["definition"], row["value"]))
    if not any(metrics[growth] for metrics in by_video.values()):
        return

    pairs = defaultdict(list)
    conflicts = 0
    for video_id, metrics in by_video.items():
        if any(len(values) > 1 or any(not definition.strip() or not 0 <= value < 2**53
                                      or int(value) != value for definition, value in values)
               for values in metrics.values()):
            conflicts += 1
            continue
        if not metrics["views"] or not metrics[growth]:
            continue
        (views_definition, views), = metrics["views"]
        (definition, gained), = metrics[growth]
        if views > 0:
            pairs[definition, views_definition].append((video_id, int(gained), int(views)))

    # Coverage is relative to all eligible videos in the report. It must not
    # be summed across definition pairs, even when the cohorts are disjoint.
    common = dict(report, eligible=len(by_video), excluded_conflicts=conflicts)
    if not pairs:
        yield dict(common, definition=None, views_definition=None, paired=0, absolute=None,
                   views=None, rate=None, median=None, video_ids=[])
    for (definition, views_definition), cohort in sorted(pairs.items()):
        absolute = sum(gained for _, gained, _ in cohort)
        total = sum(views for _, _, views in cohort)
        yield dict(common, definition=definition, views_definition=views_definition,
                   paired=len(cohort), absolute=absolute, views=total, rate=1000 * absolute / total,
                   median=median(1000 * gained / views for _, gained, views in cohort),
                   video_ids=sorted(video_id for video_id, _, _ in cohort))


def observed_reports(db, platform):
    """Return one item per report and coherent pair of count definitions.

    A missing data timestamp only matches another unknown timestamp in the
    same fetch. The report dates are inclusive. No age or trend is inferred.
    """
    growth = _GROWTH[platform]
    rows = db.execute("""
        SELECT o.platform, o.channel_id, v.format, o.source, o.kind,
               o.period_from_on, o.period_through_on, o.fetched_at, o.as_of,
               o.video_pk, o.metric, o.definition, o.value
        FROM observations o
        JOIN videos v ON v.id = o.video_pk AND v.platform = o.platform
                     AND v.channel_id = o.channel_id
        WHERE o.platform = %s AND v.kind = 'VIDEO' AND v.format <> 'photo'
          AND o.scope = 'video' AND o.unit = 'count' AND o.metric IN ('views', %s)
          AND o.position_seconds IS NULL AND o.period_start IS NULL AND o.period_end IS NULL
          AND ((o.kind = 'cumulative' AND o.period_from_on IS NULL AND o.period_through_on IS NULL)
            OR (o.kind = 'interval' AND o.period_from_on IS NOT NULL AND o.period_through_on IS NOT NULL))
        ORDER BY o.fetched_at DESC, o.as_of DESC NULLS LAST, o.period_through_on DESC NULLS LAST,
                 o.period_from_on DESC NULLS LAST, o.channel_id, v.format, o.source, o.kind, o.video_pk
    """, (platform, growth))
    items = []
    for key, group in groupby(rows, key=itemgetter(*_REPORT)):
        items.extend(_summarize(dict(zip(_REPORT, key, strict=True)), group, growth))
    return {"items": items}
