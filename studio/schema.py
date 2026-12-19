from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, AfterValidator, field_validator, model_validator

BERLIN = ZoneInfo("Europe/Berlin")


def utc(v: datetime):
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError("Zeitzonen-Angabe fehlt")
    return v.astimezone(timezone.utc)

Aware = Annotated[datetime, AfterValidator(utc)]
Platform = Literal["tiktok", "youtube"]
Key = Annotated[str, Field(min_length=1, max_length=150, pattern=r"^[\w@.-]+$")]
Metric = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")]
ShortText = Annotated[str, Field(min_length=1, max_length=250)]
Seconds = Annotated[float, Field(gt=0, le=172800, allow_inf_nan=False)]
SHA = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Segment(Model):
    start_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    end_seconds: Seconds
    speaker: ShortText | None = None
    original_quote: Annotated[str, Field(max_length=4000)] | None = None
    edited_quote: Annotated[str, Field(max_length=4000)] | None = None
    previous_sentence: Annotated[str, Field(max_length=2000)] | None = None
    next_sentence: Annotated[str, Field(max_length=2000)] | None = None

    @model_validator(mode="after")
    def range_valid(self):
        if self.end_seconds <= self.start_seconds:
            raise ValueError("Ende muss nach Start liegen")
        return self

class Video(Model):
    platform: Platform
    channel_id: Key
    video_id: Key
    url: HttpUrl
    published_at: Aware | None = None
    published_on: date | None = None
    published_at_precision: Literal["exact","date"] | None = None
    title: Annotated[str, Field(min_length=1,max_length=500)]
    kind: Literal["VIDEO","PHOTO"] = "VIDEO"
    format: Literal["short","long","video","photo"] = "video"
    duration_seconds: Seconds | None = None
    topic: ShortText | None = None
    source_url: HttpUrl | None = None
    source_id: Key | None = None
    source_segments: Annotated[list[Segment],Field(max_length=60)] | None = None
    group_key: Key | None = None
    attributes: dict | None = None

    @model_validator(mode="before")
    @classmethod
    def photo_zero(cls,data):
        if isinstance(data,dict) and data.get("kind") == "PHOTO":
            data=dict(data)
            if data.get("duration_seconds") in (0,"0","0.0","",None):
                data["duration_seconds"]=None
            data.setdefault("format","photo")
        return data

    @model_validator(mode="after")
    def kind_matches(self):
        actual="exact" if self.published_at is not None else "date"
        if self.published_at_precision and self.published_at_precision!=actual:
            raise ValueError("Zeitangabe und Veröffentlichungsgenauigkeit widersprechen einander")
        if self.published_at is not None:
            berlin_day=self.published_at.astimezone(BERLIN).date()
            if self.published_on is not None and self.published_on!=berlin_day:
                raise ValueError("Veröffentlichungsdatum stimmt nicht mit dem Berliner Kalendertag überein")
            self.published_on=berlin_day
        elif self.published_on is None:
            raise ValueError("Exakte Veröffentlichungszeit oder ein belegtes Datum ist erforderlich")
        self.published_at_precision=actual
        if self.kind == "PHOTO" and (self.duration_seconds is not None or self.format!="photo"):
            raise ValueError("Fotos haben keine Dauer und Format photo")
        if self.kind == "VIDEO" and self.format=="photo":
            raise ValueError("Videoformat photo unzulässig")
        return self

class VideoBatch(Model):
    videos: Annotated[list[Video],Field(min_length=1,max_length=500)]

class CSVImport(Model):
    content: Annotated[str,Field(min_length=1,max_length=1_000_000)]
    mapping: dict[str, str] = Field(default_factory=dict)
    defaults: dict[str, str | int | float | None] = Field(default_factory=dict)
    preview: bool = True

class Measurement(Model):
    platform: Platform
    channel_id: Key
    video_id: Key | None = None
    metric: Metric
    value: Annotated[float, Field(allow_inf_nan=False)] | None
    definition: ShortText
    unit: ShortText
    scope: Literal["video","channel"] = "video"
    kind: Literal["cumulative","interval","estimate"] = "cumulative"
    source: Literal["tiktok_studio","youtube_studio","metricool","youtube_analytics","youtube_data_api","tiktok_api","csv","manual"]
    as_of: Aware | None = None
    fetched_at: Aware
    period_start: Aware | None = None
    period_end: Aware | None = None
    period_from_on: date | None = Field(default=None, description="Erster Kalendertag des Quellberichts, einschließlich.")
    period_through_on: date | None = Field(default=None, description="Letzter Kalendertag des Quellberichts, einschließlich.")
    age_hours: Annotated[float, Field(ge=0, le=1000000, allow_inf_nan=False)] | None = None
    method: ShortText | None = None
    original_label: ShortText | None = None
    position_seconds: Annotated[float, Field(ge=0, le=172800, allow_inf_nan=False)] | None = None

    @field_validator("period_from_on","period_through_on",mode="before")
    @classmethod
    def calendar_day(cls, value):
        # Pydantic otherwise also accepts midnight timestamps and Unix epochs.
        if value is not None and type(value) is not date and not (
                isinstance(value,str) and len(value)==10 and value[4]==value[7]=="-"):
            raise ValueError("Kalendertag im Format JJJJ-MM-TT benötigt")
        return value

    @model_validator(mode="after")
    def compatible(self):
        if (self.video_id is None) != (self.scope=="channel"):
            raise ValueError("Video-ID passt nicht zum Geltungsbereich")
        if self.period_start and self.period_end and self.period_end <= self.period_start:
            raise ValueError("Ungültiger Berichtszeitraum")
        if self.period_from_on is not None or self.period_through_on is not None:
            if self.kind!="interval" or self.period_start is not None or self.period_end is not None:
                raise ValueError("Kalenderdaten nur für Intervalle ohne Zeitstempel verwenden")
            if not self.period_from_on or not self.period_through_on or self.period_through_on<self.period_from_on:
                raise ValueError("Kalenderintervall braucht einen gültigen ersten und letzten Tag")
            if self.age_hours is not None:
                raise ValueError("Ein Kalenderintervall hat kein stundenbasiertes Messalter")
        elif self.kind=="interval" and not (self.period_start and self.period_end):
            raise ValueError("Zeitintervall braucht Beginn und Ende")
        if self.as_of and self.as_of > self.fetched_at:
            raise ValueError("Datenstand liegt nach dem Abruf")
        if self.age_hours is not None and (not self.as_of or self.scope!="video"):
            raise ValueError("Messalter nur für Stand mit belegtem Videobezug")
        if self.value is not None and self.value < 0 and self.metric not in {"net_followers","net_subscribers"}:
            raise ValueError("Diese Kennzahl kann nicht negativ sein")
        if self.position_seconds is not None and (self.metric!="retention_curve" or self.scope!="video"):
            raise ValueError("Zeitposition nur für die Videobindungskurve")
        if self.metric=="retention_curve" and self.value is not None and self.position_seconds is None:
            raise ValueError("Bindungskurvenpunkt braucht eine belegte Zeitposition")
        if self.platform=="tiktok" and self.source.startswith("youtube") or self.platform=="youtube" and self.source.startswith("tiktok"):
            raise ValueError("Quelle passt nicht zur Plattform")
        return self

class MeasurementBatch(Model):
    measurements: Annotated[list[Measurement], Field(min_length=1, max_length=2000)]

class OpeningPlan(Model):
    kind: Literal["context_summary","direct_original","question"]
    summary: ShortText
    duration_seconds: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)]
    segment_indices: Annotated[list[Annotated[int, Field(strict=True, ge=0, lt=60)]],
                               Field(min_length=1,max_length=6)]
    cut_rationale: ShortText

    @model_validator(mode="after")
    def unique_segments(self):
        if len(set(self.segment_indices)) != len(self.segment_indices):
            raise ValueError("Jeder Originalausschnitt darf nur einmal im Auftakt vorkommen.")
        return self

    def follows(self, source_segments):
        if not source_segments or max(self.segment_indices) >= len(source_segments):
            raise ValueError("Die Auftakt-Ausschnitte müssen auf gespeicherte Originalstellen verweisen.")
        selected = [source_segments[i] for i in self.segment_indices]
        if not all(s.get("speaker") and s.get("original_quote") for s in selected):
            raise ValueError("Für jeden Auftakt-Ausschnitt brauchen wir Sprecher und Originalwortlaut.")
        if any(a["end_seconds"] > b["start_seconds"] for a,b in zip(selected,selected[1:])):
            raise ValueError("Originalausschnitte im Auftakt müssen chronologisch sein und dürfen sich nicht überschneiden.")

class Production(Model):
    briefing_id: str
    variant: ShortText
    source_url: HttpUrl | None = None
    decisions: dict = Field(default_factory=dict)
    source_segments: Annotated[list[Segment],Field(max_length=60)] = Field(default_factory=list)

    @model_validator(mode="after")
    def opening_uses_source(self):
        if self.decisions.get("opening") is not None:
            opening = OpeningPlan.model_validate(self.decisions["opening"])
            opening.follows([s.model_dump() for s in self.source_segments])
            self.decisions["opening"] = opening.model_dump(mode="json")
        return self

class ExportCheck(Model):
    name: ShortText
    status: Literal["passed","failed","open"]
    message: Annotated[str,Field(max_length=1500)] = ""
    start_seconds: Annotated[float,Field(ge=0,allow_inf_nan=False)] | None = None
    end_seconds: Annotated[float,Field(ge=0,allow_inf_nan=False)] | None = None

class ExportResult(Model):
    file_sha256: SHA
    status: Literal["passed","failed","open"]
    duration_seconds: Seconds | None = None
    checks: Annotated[list[ExportCheck],Field(min_length=1,max_length=100)]

    @model_validator(mode="after")
    def coherent(self):
        statuses = {c.status for c in self.checks}
        expected = "failed" if "failed" in statuses else "open" if "open" in statuses else "passed"
        if self.status != expected:
            raise ValueError("Gesamtstatus passt nicht zu Einzelprüfungen")
        if any(c.start_seconds is not None and c.end_seconds is not None and c.end_seconds < c.start_seconds for c in self.checks):
            raise ValueError("Ungültige Prüfzeitmarke")
        return self

class Publication(Model):
    production_id: str
    file_sha256: SHA | None = None
    platform: Platform
    channel_id: Key
    video_id: Key
    url: HttpUrl
    published_at: Aware
    title: Annotated[str,Field(min_length=1,max_length=500)] | None = None
    format: Literal["short","long","video"] = "short"
    duration_seconds: Seconds | None = None
    topic: ShortText | None = None

    @model_validator(mode="after")
    def original_post(self):
        link=urlsplit(str(self.url))
        if link.scheme!="https" or link.username is not None or link.password is not None or link.port not in (443,None):
            raise ValueError("Direkten HTTPS-Link zur Veröffentlichung angeben")
        path=link.path.removesuffix("/")
        ids=parse_qs(link.query,keep_blank_values=True).get("v",[])
        if self.platform=="youtube":
            correct = ((link.hostname=="youtu.be" and path=="/"+self.video_id and not ids)
                or (link.hostname in ("youtube.com","www.youtube.com","m.youtube.com") and
                    ((path=="/watch" and ids==[self.video_id]) or
                     (path=="/shorts/"+self.video_id and not ids and self.format=="short"))))
        else:
            handle="@"+self.channel_id.removeprefix("@")
            correct=(link.hostname in ("tiktok.com","www.tiktok.com","m.tiktok.com")
                     and path==f"/{handle}/video/{self.video_id}")
        if not correct:
            raise ValueError("Beitragslink widerspricht Plattform, Kanal, Format oder Video-ID")
        return self

class ExchangeEvidence(Model):
    first_segment_index: Annotated[int, Field(strict=True,ge=0,lt=60)]
    response_segment_index: Annotated[int, Field(strict=True,ge=0,lt=60)]
    note: Annotated[str, Field(min_length=12,max_length=250)]


class AfDPresence(Model):
    name: ShortText
    role: Literal["speaker", "visible_participant"]
    segment_index: Annotated[int, Field(strict=True,ge=0,lt=60)]
    affiliation_url: HttpUrl
    affiliation_as_of: date
    evidence_note: Annotated[str, Field(min_length=12,max_length=250)]


class Idea(Model):
    title: ShortText
    afd_presence: AfDPresence | None = None
    comparison_topic: ShortText | None = None
    target_duration_seconds: Seconds | None = None
    exchange_kind: Literal["direct_exchange","interjection_and_response","opposing_statements","solo","unknown"] = "unknown"
    exchange_evidence: ExchangeEvidence | None = None
    audience_question: ShortText
    source_url: HttpUrl | None = None
    event_at: Aware | None = None
    due_at: Aware | None = None
    source_id: Key | None = None
    series_id: Key | None = None
    rights: Literal["pending","verified","not_granted"] = "pending"
    stage: Literal["announcement","motion","debate","decision","effective","unknown"] = "unknown"
    supporting: ShortText | None = None
    objection: ShortText | None = None
    missing: ShortText | None = None
    next_step: ShortText
    source_segments: Annotated[list[Segment],Field(max_length=60)] = Field(default_factory=list)

class Experiment(Model):
    platform: Platform
    hypothesis: ShortText
    metric: Metric
    change: ShortText
    comparison: ShortText
    review_at: Aware
    state: Literal["planned","completed","inconclusive"] = "planned"
    result: ShortText | None = None
    evidence_video_ids: Annotated[list[Key],Field(max_length=100)] = Field(default_factory=list)

class SourceEvent(Model):
    reason: ShortText | None = None
