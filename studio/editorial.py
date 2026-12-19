"""Private editorial workflows. No client for publishing, comments or source requests."""
from datetime import datetime, timezone
import json
import re
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import Field, StrictBool

from .db import connection
from .editorial_profile import editorial_profile
from .source_access import source_access
from .schema import Aware, BERLIN, Key, Model, OpeningPlan, ShortText
from .store import quote_flags


class Question(Model):
    archive_id: Annotated[int, Field(strict=True, gt=0, le=2**63-1)]
    question: ShortText
    is_own: StrictBool
    observed_at: Aware


class Intake(Model):
    items: Annotated[list[Question], Field(min_length=1, max_length=100)]


class Assignment(Model):
    idea_id: UUID


class Schedule(Model):
    due_at: Aware
    event_at: Aware | None = None
    series_id: Key | None = None


class Series(Model):
    title: ShortText
    summary: ShortText
    metric: ShortText
    review_at: Aware | None = None


Hook = Literal["originalton", "zuschauerfrage", "belegte_folge"]
Index = Annotated[int, Field(strict=True, ge=0, lt=60)]


class Variant(Model):
    type: Hook
    first_frame: ShortText
    first_words: Annotated[str, Field(min_length=1, max_length=4000)]
    segment_index: Index
    payoff: ShortText


class Draft(Model):
    briefing_id: UUID
    variants: Annotated[list[Variant], Field(min_length=3, max_length=3)]
    selected: Hook
    reason: ShortText
    segment_order: Annotated[list[Index], Field(min_length=1, max_length=60)]
    opening: OpeningPlan | None = None


def question_key(text):
    # Preserve numbers, minus signs, negations and internal punctuation.
    return " ".join(normalize("NFKC", text).casefold().split()).strip(" .?!…„“\"")


def intake(data: Intake):
    """Count distinct archive posts, never purported distinct people."""
    groups = {}
    ignored = 0
    now = datetime.now(timezone.utc)
    for item in data.items:
        if item.is_own:
            ignored += 1
            continue
        key = question_key(item.question)
        # Calendar dates are common in policy questions, not contact details.
        contact = re.sub(r"\b(?:[0-3]?\d\.[01]?\d\.\d{4}|\d{4}-[01]\d-[0-3]\d)\b", "Datum", key)
        if (not key or len(key)>250 or not any(c.isalpha() for c in key) or item.observed_at > now
                or re.search(r"@|https?:|www\.|(?:\d[ ()+./-]*){8}|[\x00-\x1f]", contact)):
            raise HTTPException(422, "Nur anonymisierte Fragen mit gültiger Abrufzeit übernehmen.")
        groups.setdefault((key, item.archive_id), []).append(item)
    items = {}
    new_posts = 0
    access = source_access()
    with connection() as db:
        # Stable lock order for overlapping or retried batches.
        for (key, pk), samples in sorted(groups.items()):
            post = db.execute("SELECT platform,published_at,published_on FROM videos WHERE id=%s FOR SHARE", (pk,)).fetchone()
            if not post:
                raise HTTPException(404, "Archivbeitrag fehlt.")
            access.require(post["platform"], post["platform"]+"_studio")
            first = min(s.observed_at for s in samples)
            last = max(s.observed_at for s in samples)
            if (first < post["published_at"] if post["published_at"] else
                    first.astimezone(BERLIN).date() < post["published_on"]):
                raise HTTPException(422, "Abruf vor Veröffentlichung.")
            db.execute("""INSERT INTO audience_questions(id,question,normalized) VALUES (%s,%s,%s)
                          ON CONFLICT (normalized) DO NOTHING""", (uuid4(), samples[0].question, key))
            q = db.execute("SELECT id,question FROM audience_questions WHERE normalized=%s FOR UPDATE",
                           (key,)).fetchone()
            items[q["id"]] = q
            previous = db.execute("""SELECT 1 FROM audience_question_posts
                                     WHERE question_id=%s AND video_pk=%s""", (q["id"], pk)).fetchone()
            if not previous:
                new_posts += 1
            db.execute("""INSERT INTO audience_question_posts AS p(question_id,video_pk,first_seen_at,last_seen_at)
                          VALUES (%s,%s,%s,%s) ON CONFLICT(question_id,video_pk) DO UPDATE SET
                          first_seen_at=least(p.first_seen_at,excluded.first_seen_at),
                          last_seen_at=greatest(p.last_seen_at,excluded.last_seen_at)""", (q["id"], pk, first, last))
    return {"items": list(items.values()), "new_posts": new_posts,
            "ignored_own": ignored, "repeated": len(data.items) - ignored - new_posts}


def questions(limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    with connection() as db:
        rows = db.execute("""
            WITH mentions AS (
                SELECT p.question_id, array_agg(DISTINCT v.platform ORDER BY v.platform) AS platforms,
                       array_agg(v.id ORDER BY v.id) AS archive_ids,
                       min(p.first_seen_at) AS first_seen_at, max(p.last_seen_at) AS last_seen_at
                FROM audience_question_posts p JOIN videos v ON v.id=p.video_pk
                GROUP BY p.question_id ORDER BY last_seen_at DESC,p.question_id LIMIT %s OFFSET %s
            )
            SELECT q.id,q.question,q.idea_id,m.platforms,m.archive_ids,m.first_seen_at,m.last_seen_at,
                   i.content->>'title' AS title,i.content->>'series_id' AS series_id,
                   i.content->>'due_at' AS due_at,i.content->>'source_url' AS source_url,
                   coalesce((
                       SELECT jsonb_agg(jsonb_build_object(
                           'id',d.id,'platform',d.briefing->>'platform','variant',d.variant,
                           'check_status',c.status,'file_sha256',c.file_sha256,
                           'publication_linked',EXISTS(SELECT 1 FROM publications l WHERE l.production_id=d.id
                                                       AND l.file_sha256=c.file_sha256))
                           ORDER BY d.created_at DESC,d.id)
                       FROM productions d LEFT JOIN LATERAL (
                           SELECT file_sha256,status FROM export_checks WHERE production_id=d.id
                           ORDER BY checked_at DESC,file_sha256 LIMIT 1
                       ) c ON true WHERE d.briefing->>'idea_id'=q.idea_id::text
                           AND d.source_url=i.content->>'source_url'
                   ),'[]'::jsonb) AS drafts
            FROM mentions m JOIN audience_questions q ON q.id=m.question_id
            LEFT JOIN ideas i ON i.id=q.idea_id ORDER BY m.last_seen_at DESC,q.id
        """, (limit, offset)).fetchall()
    return {"items": rows}


def assign(question_id: UUID, data: Assignment):
    with connection() as db:
        question = db.execute("SELECT * FROM audience_questions WHERE id=%s FOR UPDATE", (question_id,)).fetchone()
        idea = db.execute("SELECT content FROM ideas WHERE id=%s FOR SHARE", (data.idea_id,)).fetchone()
        if not question or not idea:
            raise HTTPException(404, "Frage oder Themenkarte fehlt.")
        if question["idea_id"] not in (None, data.idea_id):
            raise HTTPException(409, "Die Frage gehört bereits zu einer anderen Themenkarte.")
        card = idea["content"]
        if (question_key(card["audience_question"]) != question["normalized"] or not card.get("source_url")
                or not card.get("due_at") or not (card.get("objection") or card.get("missing"))):
            raise HTTPException(422, "Themenkarte braucht dieselbe Frage, Primärquelle, Wiedervorlage und Gegenargument oder Unsicherheit.")
        db.execute("UPDATE audience_questions SET idea_id=%s WHERE id=%s", (data.idea_id, question_id))
    return {"id": question_id, "idea_id": data.idea_id}


def save_series(series_id: Key, data: Series):
    with connection() as db:
        row = db.execute("""UPDATE series SET content=content || %s WHERE id=%s RETURNING id,content""",
                         (Jsonb(data.model_dump(mode="json", exclude_unset=True)), series_id)).fetchone()
        if not row:
            raise HTTPException(404, "Reihe fehlt.")
    return {"id": row["id"], **row["content"]}


def schedule(idea_id: UUID, data: Schedule):
    with connection() as db:
        if data.series_id and not db.execute("SELECT id FROM series WHERE id=%s", (data.series_id,)).fetchone():
            raise HTTPException(404, "Reihe fehlt.")
        row = db.execute("""UPDATE ideas SET content=content || %s WHERE id=%s RETURNING id,content""",
                         (Jsonb(data.model_dump(mode="json", exclude_unset=True)), idea_id)).fetchone()
        if not row:
            raise HTTPException(404, "Themenkarte fehlt.")
    return {"id": row["id"], **row["content"]}


def calendar(since: Aware | None = None, until: Aware | None = None, series_id: Key | None = None,
             limit: Annotated[int, Query(ge=1, le=250)] = 100, offset: Annotated[int, Query(ge=0)] = 0):
    """Read events and reminders in the half-open interval [since, until)."""
    if since and until and since >= until:
        raise HTTPException(422, "Kalenderende muss nach dem Beginn liegen.")
    with connection() as db:
        rows = db.execute("""
            WITH entries AS (
                SELECT at,kind,i.id AS idea_id,q.id AS question_id,i.content->>'series_id' AS series_id,
                       i.content->>'title' AS title,i.content->>'stage' AS stage,i.content->>'rights' AS rights,
                       i.content->>'next_step' AS next_step
                FROM ideas i LEFT JOIN audience_questions q ON q.idea_id=i.id
                CROSS JOIN LATERAL (VALUES ('event',(i.content->>'event_at')::timestamptz),
                                           ('follow_up',(i.content->>'due_at')::timestamptz)) e(kind,at)
                UNION ALL
                SELECT (content->>'review_at')::timestamptz,'series_review',NULL,NULL,id,
                       content->>'title',NULL,NULL,content->>'metric' FROM series
            )
            SELECT * FROM entries WHERE at IS NOT NULL
              AND (%s::timestamptz IS NULL OR at>=%s) AND (%s::timestamptz IS NULL OR at<%s)
              AND (%s::text IS NULL OR series_id=%s)
            ORDER BY at,kind,idea_id,series_id LIMIT %s OFFSET %s
        """, (since,since,until,until,series_id,series_id,limit,offset)).fetchall()
    return {"items": rows}


def previous_excerpts(db, url, source_id, segments):
    """Report one concrete overlapping time span for each previous use."""
    rows = db.execute("""
        SELECT 'archive' AS kind,id::text,source_segments AS spans FROM videos
            WHERE source_url=%s OR (%s::text IS NOT NULL AND source_id=%s)
        UNION ALL
        SELECT 'draft',id::text,decisions->'source_segments' FROM productions WHERE source_url=%s
        ORDER BY kind,id LIMIT 101
    """, (url, source_id, source_id, url)).fetchall()
    duplicates = []
    for row in rows[:100]:
        overlaps = ((max(a["start_seconds"], b["start_seconds"]), min(a["end_seconds"], b["end_seconds"]))
                    for a in row["spans"] or [] for b in segments)
        first = next(((start,end) for start,end in overlaps if start<end), None)
        if first:
            duplicates.append(dict(kind=row["kind"], id=row["id"], start_seconds=first[0], end_seconds=first[1]))
    return duplicates, len(rows)>100


def cut_decisions(db, brief, data):
    url = brief.get("source_url")
    all_segments = brief.get("source_segments", [])
    if not url or not all_segments or not (brief.get("idea_id") or brief.get("archive_id")):
        raise HTTPException(422, "Ein eindeutig zugeordnetes Briefing mit Quelle und Originalzeitmarken ist erforderlich.")
    if brief.get("idea_id"):
        row = db.execute("SELECT content FROM ideas WHERE id=%s FOR SHARE", (brief["idea_id"],)).fetchone()
        source = row["content"] if row else None
    else:
        source = db.execute("""SELECT source_url,source_id,source_segments FROM videos
                               WHERE id=%s AND kind='VIDEO' FOR SHARE""", (brief["archive_id"],)).fetchone()
    if not source or source.get("source_url") != url or source.get("source_segments") != all_segments:
        raise HTTPException(409, "Quellstand geändert. Neues Briefing erforderlich.")
    rights = source.get("rights", "pending")
    if rights == "not_granted":
        raise HTTPException(409, "Die Quelle ist für diesen Entwurf gesperrt.")
    variants = {v.type:v for v in data.variants}
    if (len(variants) != 3 or len({(v.first_frame,v.first_words) for v in data.variants}) != 3
            or variants[data.selected].segment_index != data.segment_order[0]):
        raise HTTPException(422, "Drei unterschiedliche Einstiege und das gewählte Startsegment sind erforderlich.")
    if max([*data.segment_order, *(v.segment_index for v in data.variants)]) >= len(all_segments):
        raise HTTPException(422, "Ausschnitt fehlt im Quellbriefing.")
    original = all_segments[variants["originalton"].segment_index]
    if (not original.get("speaker") or original.get("original_quote") != variants["originalton"].first_words
            or variants["zuschauerfrage"].first_words != brief["audience_question"]):
        raise HTTPException(422, "Originalton und Frage müssen mit Sprecher und Wortlaut des Briefings übereinstimmen.")
    cuts = [all_segments[n] for n in data.segment_order]
    opening = None
    if data.opening is not None:
        try:
            data.opening.follows(all_segments)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        opening = {
            **data.opening.model_dump(mode="json"),
            "source_segments": [all_segments[i] for i in data.opening.segment_indices],
        }
    flags = quote_flags(cuts)
    for n, segment in enumerate(cuts):
        if not all(segment.get(k) for k in ("speaker","original_quote","previous_sentence","next_sentence")):
            flags.append({"segment":n,"status":"offen","reason":"Sprecher, Wortlaut oder Aussagekontext unvollständig"})
        if segment.get("edited_quote") is not None and segment["edited_quote"] != segment.get("original_quote"):
            flags.append({"segment":n,"status":"offen","reason":"Abweichenden Wortlaut am Original prüfen"})
    if variants["belegte_folge"].first_words != source.get("supporting"):
        flags.append({"status":"offen","reason":"Aussage zur Folge an der Primärquelle prüfen"})
    duplicates, truncated = previous_excerpts(db, url, source.get("source_id"), cuts)
    if duplicates or truncated:
        flags.append({"status":"offen","reason":"Frühere Verwendung der Ausschnitte prüfen"})
    choices = []
    for item in data.variants:
        seg = all_segments[item.segment_index]
        choices.append({**item.model_dump(), "source_url":url, "source_start_seconds":seg["start_seconds"],
                        "source_end_seconds":seg["end_seconds"], "speaker":seg.get("speaker")})
    return {"variants":choices, "selected":data.selected, "reason":data.reason, "rights":rights,
            "segment_order":data.segment_order, "source_segments":cuts, "context_flags":flags,
            **({"opening":opening} if opening is not None else {}),
            "possible_duplicates":duplicates, "duplicate_scan_truncated":truncated}


def draft(data: Draft):
    # A retried, identical decision refers to the same immutable internal draft.
    stored_input = data.model_dump(mode="json")
    if stored_input["opening"] is None:
        # Keep the original idempotency key for all drafts without an opening record.
        stored_input.pop("opening")
    payload = json.dumps(stored_input, sort_keys=True, ensure_ascii=False)
    ident = uuid5(NAMESPACE_URL, "zeitkante:editorial:draft:" + payload)
    with connection() as db:
        row = db.execute("SELECT content FROM briefs WHERE id=%s FOR SHARE", (data.briefing_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Briefing fehlt.")
        brief = row["content"]
        existing = db.execute("SELECT decisions FROM productions WHERE id=%s",(ident,)).fetchone()
        if not existing:
            decisions = cut_decisions(db, brief, data)
            db.execute("""INSERT INTO productions(id,briefing_id,briefing,variant,source_url,decisions)
                          VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                       (ident, data.briefing_id, Jsonb(brief), data.selected, brief["source_url"], Jsonb(decisions)))
            existing = db.execute("SELECT decisions FROM productions WHERE id=%s", (ident,)).fetchone()
    return {"production_id":ident, "briefing_id":data.briefing_id, "variant":data.selected,
            "decisions":existing["decisions"], "status":"draft"}


def editorial_router(write):
    """Attach to the existing role-protected /api/v1 router before including it."""
    router = APIRouter(prefix="/editorial", tags=["Redaktion"])
    writer = [Depends(write)]
    router.get("/profile")(editorial_profile)
    router.get("/questions")(questions)
    router.post("/questions", dependencies=writer)(intake)
    router.put("/questions/{question_id}/idea", dependencies=writer)(assign)
    router.put("/series/{series_id}", dependencies=writer)(save_series)
    router.put("/ideas/{idea_id}/calendar", dependencies=writer)(schedule)
    router.get("/calendar")(calendar)
    router.post("/drafts", dependencies=writer)(draft)
    return router
