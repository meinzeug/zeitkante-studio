from base64 import b64decode
from binascii import Error as Base64Error
from collections import defaultdict
from contextlib import asynccontextmanager, contextmanager, ExitStack
import csv
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from io import StringIO
import os
from pathlib import Path
import re
import stat
from statistics import median
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
import json

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials, HTTPBearer, HTTPAuthorizationCredentials
from starlette.datastructures import Headers, MutableHeaders
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from .db import connection, migrate
from .evidence import UploadNote, latest_evidence, record_evidence
from .observed import observed_reports
from .opening_evidence import assess_candidates, opening_guidance
from .openrouter_editorial import SuggestionRequest, configuration_status, suggestions as openrouter_suggestions
from .weekly import weekly_report
from .trials import trial_router
from .editorial import editorial_router
from .source_access import source_access
from .schema import (
    BERLIN, CSVImport, Experiment, ExportResult, Idea, MeasurementBatch, Platform, Production,
    Publication, SourceEvent, Video, VideoBatch,
)
from .store import (
    unambiguous,
    AGES, MAIN_METRICS, SOURCE_PLATFORM, build_brief, candidate_rows, canonical, comparable_factor,
    comparison, insert_observation, measurement_args, quote_flags, series_values, upsert_video,
    video_identity,
)

WEB=Path(__file__).with_name("web")
VERSION="0.3.2"
MAX_BODY=3_000_000
MAX_PREVIEW=2*1024*1024
basic=HTTPBasic(auto_error=False,realm="Zeitkante Studio")
bearer=HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(app):
    tokens=[os.environ[k] for k in ("STUDIO_READ_TOKEN","STUDIO_WRITE_TOKEN","STUDIO_ADMIN_PASSWORD")]
    if len(set(tokens))!=len(tokens) or min(map(len,tokens))<24 or not os.environ["STUDIO_ADMIN_USER"]:
        raise RuntimeError("Getrennte, mindestens 24 Zeichen lange Zugangsdaten erforderlich.")
    migrate()
    yield


app=FastAPI(title="Zeitkante Studio",version=VERSION,docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)


def equal(a,b):
    return compare_digest(a.encode(),b.encode())


def match_credentials(scheme,secret):
    if scheme.casefold()=="bearer":
        if equal(secret,os.environ["STUDIO_WRITE_TOKEN"]):
            return "writer"
        if equal(secret,os.environ["STUDIO_READ_TOKEN"]):
            return "reader"
    if scheme.casefold()=="basic":
        try:
            username,password=b64decode(secret.encode("ascii"),validate=True).decode("ascii").split(":",1)
        except (UnicodeError,Base64Error,ValueError):
            return None
        valid_user=equal(username,os.environ["STUDIO_ADMIN_USER"])
        valid_pw=equal(password,os.environ["STUDIO_ADMIN_PASSWORD"])
        if valid_user and valid_pw:
            return "browser"
    return None


def role(
    request: Request,
    token: Annotated[HTTPAuthorizationCredentials | None,Depends(bearer)],
    user: Annotated[HTTPBasicCredentials | None,Depends(basic)],
):
    return request.state.studio_role


def write(access: Annotated[str,Depends(role)]):
    if access!="writer":
        raise HTTPException(403,"Schreibgeschützter Zugang.")


class StudioSecurity:
    def __init__(self, app):
        self.app=app

    async def __call__(self, scope, receive, send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        headers=Headers(scope=scope)
        raw=headers.get("authorization","")
        scheme,_,secret=raw.partition(" ")
        access=match_credentials(scheme,secret) if 0<len(raw)<=4096 else None
        method=scope["method"]
        size=headers.get("content-length")

        async def secured_send(message):
            if message["type"]=="http.response.start":
                head=MutableHeaders(scope=message)
                head["Cache-Control"]="no-store"
                head["X-Content-Type-Options"]="nosniff"
                head["X-Frame-Options"]="DENY"
                head["Referrer-Policy"]="no-referrer"
                head["Content-Security-Policy"]="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
            await send(message)

        if not access:
            response=JSONResponse({"detail":"Anmeldung erforderlich."},401,
                                   headers={"WWW-Authenticate":'Basic realm="Zeitkante Studio"'})
        elif method in {"POST","PUT","PATCH","DELETE"} and access!="writer":
            response=JSONResponse({"detail":"Schreibgeschützter Zugang."},403)
        elif size is not None and (not size.isascii() or not size.isdigit() or len(size)>12 or int(size)>MAX_BODY):
            response=JSONResponse({"detail":"Datei ist zu groß."},413)
        else:
            scope.setdefault("state",{})["studio_role"]=access
            read=0

            async def capped_receive():
                nonlocal read
                message=await receive()
                if message["type"]=="http.request":
                    read+=len(message.get("body", b""))
                    if read>MAX_BODY:
                        raise HTTPException(413,"Datei ist zu groß.")
                return message

            return await self.app(scope,capped_receive,secured_send)
        return await response(scope,receive,secured_send)


app.add_middleware(StudioSecurity)


@app.exception_handler(RequestValidationError)
async def safe_validation(request,exc):
    return JSONResponse({"detail":[{"loc":list(e["loc"]),"msg":e["msg"]} for e in exc.errors()[:30]]},422)


@app.get("/",include_in_schema=False)
def dashboard(access: Annotated[str,Depends(role)]):
    return FileResponse(WEB/"index.html",media_type="text/html")


@app.get("/assets/{name}",include_in_schema=False)
def asset(name: str,access: Annotated[str,Depends(role)]):
    if name not in {"studio.css","studio.js"}:
        raise HTTPException(404)
    return FileResponse(WEB/name)


@app.get("/docs",include_in_schema=False)
def documentation(access: Annotated[str,Depends(role)]):
    return HTMLResponse("""<!doctype html><html lang="de"><meta charset="utf-8"><title>Zeitkante API</title><link rel="stylesheet" href="/assets/studio.css"><main><h1>Zeitkante Studio · API v1</h1><p><a href="/openapi.json">OpenAPI-Schema öffnen</a> · <a href="/">Zum Dashboard</a></p><p>Nur HTTPS verwenden. Lese- und Schreibzugänge: Authorization: Bearer &lt;Diensttoken&gt;. Übersicht und Referenzansicht sind per Browser-Anmeldung geschützt.</p><p>Auf Beagle liest der Produktionsclient mit <code>--beagle status</code> den Dienstzustand. Die Anleitung in <code>tools/SVENI.md</code> erklärt private Ausgabedateien, Vorschau und Bestätigung.</p><p>Messwerte: POST /api/v1/measurements mit dem Objekt measurements. Nullwerte werden nicht gespeichert; as_of bleibt unbekannt, bis die Quelle den Datenstand ausweist.</p></main></html>""")


@app.get("/openapi.json",include_in_schema=False)
def openapi(access: Annotated[str,Depends(role)]):
    return app.openapi()


api=APIRouter(prefix="/api/v1",dependencies=[Depends(role)])

# A lateral aggregate gives one row per video including those with no
# observations. Only direct platform totals count towards growth coverage.
ARCHIVE_ROWS=""" FROM videos v LEFT JOIN LATERAL (
    SELECT count(*) AS measurement_count, max(as_of) AS last_as_of,
        coalesce(bool_or(unit='count' AND kind<>'estimate' AND
            metric=CASE v.platform WHEN 'tiktok' THEN 'followers_gained' ELSE 'subscribers_gained' END),false) AS has_growth
    FROM observations WHERE video_pk=v.id AND scope='video'
) AS stats ON v.kind='VIDEO'"""


def require_video(db,id):
    row=db.execute("SELECT *"+ARCHIVE_ROWS+" WHERE v.id=%s",(id,)).fetchone()
    if not row:
        raise HTTPException(404,"Video nicht gefunden.")
    return row


@api.get("/health")
def health():
    with connection() as db:
        modes=db.execute("SELECT mode FROM studio_deployment").fetchone()
        jobs=db.execute("SELECT state,count(*) AS n FROM measurement_jobs GROUP BY state").fetchall()
        overdue=db.execute("SELECT count(*) AS n FROM measurement_jobs WHERE state<>'done' AND due_at < now()").fetchone()["n"]
    return {"status":"ok","version":VERSION,"data_mode":modes["mode"],"database":"ok",
            "measurement_jobs":{r["state"]:r["n"] for r in jobs},"overdue_jobs":overdue}


def publication_bounds(since,until):
    # A date-only observation qualifies for a timed interval only when the
    # whole Berlin day is within it. No UTC midnight is stored or emitted.
    where=[]; params=[]
    for direction,bound in ((">=",since),("<=",until)):
        if bound is None:
            continue
        if bound.tzinfo is None or bound.utcoffset() is None:
            raise HTTPException(422,"Zeitfilter benötigt eine Zeitzone.")
        if direction==">=":
            anchor="(published_on::timestamp AT TIME ZONE 'Europe/Berlin')"
        else:
            anchor="(((published_on+1)::timestamp AT TIME ZONE 'Europe/Berlin') - interval '1 microsecond')"
        where.append(f"(published_at {direction} %s OR (published_at IS NULL AND {anchor} {direction} %s))")
        params.extend((bound,bound))
    return where,params


@contextmanager
def preview_directory():
    # Open every component beneath / without following symbolic links. All
    # later lookups are relative to the same pinned, operator-owned directory.
    default="" if os.environ.get("STUDIO_MODE")=="test" else "/var/lib/zeitkante-studio/previews"
    root=Path(os.environ.get("STUDIO_PREVIEW_DIR",default))
    if not root.is_absolute() or ".." in root.parts or len(root.parts)<2:
        raise FileNotFoundError
    with ExitStack() as stack:
        fd=None
        for component in root.parts:
            fd=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            stack.callback(os.close,fd)
        yield fd


def preview_name(video):
    if video["platform"] not in ("tiktok","youtube") or not re.fullmatch(r"[a-zA-Z0-9_-]{1,150}",video["video_id"]):
        raise FileNotFoundError
    return f"{video['platform']}-{video['video_id']}.jpg"


def preview_file(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0<info.st_size<=MAX_PREVIEW


def add_preview_urls(items):
    # Check metadata only. Image bytes are loaded lazily by the browser.
    for item in items:
        item["preview_url"]=None
    try:
        with preview_directory() as directory:
            for item in items:
                try:
                    info=os.stat(preview_name(item),dir_fd=directory,follow_symlinks=False)
                    if preview_file(info):
                        item["preview_url"]=f"/api/v1/videos/{item['id']}/preview"
                except OSError:
                    continue
    except OSError:
        pass  # The private preview directory is optional.


def jpeg_structure(data):
    """Bound the header of pre-encoded local JPEGs. The browser decodes pixels."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    offset=2
    frame=False
    while offset+4<len(data) and data[offset]==0xff:
        marker=data[offset+1]
        size=int.from_bytes(data[offset+2:offset+4],"big")
        end=offset+2+size
        if size<2 or end>=len(data)-2:
            return False
        if marker in (0xc0,0xc1,0xc2):  # Baseline, extended or progressive DCT
            if frame or size<11 or data[offset+4]!=8 or size!=8+3*data[offset+9]:
                return False
            height=int.from_bytes(data[offset+5:offset+7],"big")
            width=int.from_bytes(data[offset+7:offset+9],"big")
            if not (0<height<=4096 and 0<width<=4096):
                return False
            frame=True
        if marker==0xda:  # Start of scan, with at least one byte of image data
            return frame and size>=8 and size==6+2*data[offset+4]
        offset=end
    return False


@api.get("/videos/{id}/preview",response_class=Response,
         responses={200:{"content":{"image/jpeg":{}}},404:{"description":"Keine gültige lokale Vorschau"}})
def video_preview(id: int):
    with connection() as db:
        row=db.execute("SELECT platform,video_id FROM videos WHERE id=%s",(id,)).fetchone()
    if not row:
        raise HTTPException(404,"Beitrag nicht gefunden.")
    try:
        with preview_directory() as directory:
            # Do not reopen by path after checking. O_NONBLOCK also
            # prevents a FIFO substituted for an image from hanging.
            def open_local(name,flags):
                return os.open(name,flags|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
            with open(preview_name(row),"rb",opener=open_local) as image:
                if not preview_file(os.fstat(image.fileno())):
                    raise FileNotFoundError
                data=image.read(MAX_PREVIEW+1)
    except OSError:
        raise HTTPException(404,"Keine lokale Vorschau.") from None
    if len(data)>MAX_PREVIEW or not jpeg_structure(data):
        raise HTTPException(404,"Ungültige lokale Vorschau.")
    return Response(data,media_type="image/jpeg")


@api.get("/videos")
def videos(platform: Platform | None=None, topic: str | None=None, format: str | None=None,
           kind: Literal["VIDEO","PHOTO"] | None=None,
           coverage: Literal["measured","unmeasured","dated","undated","missing_growth"] | None=None,
           has_source: bool | None=None,
           q: Annotated[str | None,Query(max_length=150)]=None,
           since: datetime | None=None, until: datetime | None=None,
           sort: Annotated[str,Query(pattern="^(newest|oldest|title)$")]="newest",
           limit: Annotated[int,Query(ge=1,le=100)]=25, offset: Annotated[int,Query(ge=0,le=50000)]=0):
    where=[]; params=[]
    for key,val in (("platform",platform),("topic",topic),("format",format),("kind",kind)):
        if val is not None:
            where.append(key+"=%s");params.append(val)
    if q:
        where.append("title ILIKE %s");params.append("%"+q+"%")
    if has_source is not None:
        where.append("source_url IS NOT NULL" if has_source else "source_url IS NULL")
    if coverage:
        where.append("v.kind='VIDEO'")
        where.append({"measured":"measurement_count>0","unmeasured":"measurement_count=0",
                      "dated":"last_as_of IS NOT NULL","undated":"last_as_of IS NULL",
                      "missing_growth":"NOT has_growth"}[coverage])
    time_where,time_params=publication_bounds(since,until)
    where.extend(time_where);params.extend(time_params)
    predicate=(" WHERE "+" AND ".join(where)) if where else ""
    order={"newest":"published_on DESC,published_at DESC NULLS LAST,id DESC",
           "oldest":"published_on,published_at ASC NULLS LAST,id", "title":"lower(title),id"}[sort]
    with connection() as db:
        n=db.execute("SELECT count(*) AS n"+ARCHIVE_ROWS+predicate,params).fetchone()["n"]
        items=db.execute("SELECT *"+ARCHIVE_ROWS+predicate+" ORDER BY "+order+" LIMIT %s OFFSET %s",[*params,limit,offset]).fetchall()
        topics=db.execute("SELECT DISTINCT topic FROM videos WHERE topic IS NOT NULL ORDER BY topic").fetchall()
    add_preview_urls(items)
    return {"items":items,"total":n,"limit":limit,"offset":offset,"topics":[row["topic"] for row in topics]}


def insert_videos(db,items):
    inserted=updated=0; ids=[]
    for video in items:
        row=upsert_video(db,video)
        if not row:
            raise HTTPException(409,"Plattform-ID existiert bereits mit anderem Medientyp oder widersprüchlichem Veröffentlichungsdatum.")
        inserted+=int(row["inserted"]);updated+=int(not row["inserted"]);ids.append(row["id"])
    return {"inserted":inserted,"matched":updated,"ids":ids}


@api.post("/videos",dependencies=[Depends(write)])
def import_json(data: VideoBatch):
    source_access().require_batch(data.videos)
    with connection() as db:
        return insert_videos(db,data.videos)


@api.post("/videos/import",dependencies=[Depends(write)])
def import_csv(data: CSVImport):
    allowed=set(Video.model_fields)-{"source_segments","attributes"}
    if (set(data.mapping)|set(data.defaults))-allowed:
        raise HTTPException(422,"Unbekannte Zielfelder in Spaltenzuordnung.")
    reader=csv.DictReader(StringIO(data.content.lstrip("\ufeff")))
    if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames):
        raise HTTPException(422,"Spaltenkopf fehlt oder enthält Dubletten.")
    if set(data.mapping.values())-set(reader.fieldnames):
        raise HTTPException(422,"Zugeordnete CSV-Spalte fehlt.")
    valid=[]; errors=[]; seen=set(); duplicate_rows=[]
    for i,raw in enumerate(reader,2):
        if i>501:
            raise HTTPException(413,"Maximal 500 Datenzeilen.")
        if None in raw or any(x is None for x in raw.values()):
            errors.append({"line":i,"message":"Falsche Spaltenzahl."});continue
        row=dict(data.defaults)
        for k in allowed:
            v=raw.get(data.mapping.get(k,k))
            if v is not None and v.strip():
                row[k]=v
        try:
            item=Video.model_validate(row)
        except ValidationError as exc:
            errors.append({"line":i,"errors":[{"field":e["loc"],"message":e["msg"]} for e in exc.errors()[:8]]})
            continue
        key=(item.platform,item.channel_id,item.video_id)
        if key in seen:
            duplicate_rows.append(i);continue
        seen.add(key);valid.append(item)
    source_access().require_batch(valid)
    with connection() as db:
        archive_duplicates=sum(bool(video_identity(db,x.platform,x.channel_id,x.video_id)) for x in valid)
        result={"valid_rows":len(valid),"errors":errors,"duplicate_rows":duplicate_rows,
                "archive_matches":archive_duplicates,"preview":data.preview}
        if not data.preview:
            if errors or not valid:
                raise HTTPException(422,{"message":"Import abgewiesen; erst die Fehler beheben.","report":result})
            result.update(insert_videos(db,valid))
        return result


@api.post("/videos/{id}/publication-evidence",dependencies=[Depends(write)])
def upload_observation(id: int, data: UploadNote):
    """Erfasst einen Uploadhinweis ohne Exportfreigabe, Publikation oder Messauftrag."""
    with connection() as db:
        return record_evidence(db, id, data)


@api.get("/videos/{id}")
def video_detail(id: int):
    with connection() as db:
        video=require_video(db,id)
        evidence=latest_evidence(db,id)
        history=db.execute("""SELECT metric,value,definition,unit,scope,kind,source,as_of,fetched_at,period_start,
                                    period_end,period_from_on,period_through_on,age_hours,method,original_label,position_seconds
                             FROM observations WHERE video_pk=%s
                             ORDER BY coalesce(as_of,fetched_at) DESC,fetched_at DESC,id DESC LIMIT 2000""",(id,)).fetchall()
    add_preview_urls([video])
    conflicting=defaultdict(set)
    conflict_fields=("metric","definition","unit","kind","as_of","period_start","period_end",
                     "period_from_on","period_through_on","position_seconds")
    timelines=defaultdict(list)
    for r in history:
        if r["as_of"] is not None or r["period_from_on"] is not None:
            # Unknown data dates are comparable only within one provider's
            # same retrieved report. A later retrieval may be a correction.
            report=(r["source"],r["fetched_at"]) if r["as_of"] is None else None
            conflicting[(tuple(r[key] for key in conflict_fields),report)].add(r["value"])
        if r["kind"]=="cumulative" and r["position_seconds"] is None:
            timelines[(r["source"],r["metric"],r["definition"],r["unit"],r["period_start"],r["period_end"],r["as_of"] is None)].append(r)
    rollups=[]
    for k,rows in timelines.items():
        current,*previous=rows
        earlier=next((r for r in previous if r["as_of"]!=current["as_of"]),None) if not k[-1] else None
        correction=next((r for r in previous if r["as_of"]==current["as_of"]),None) if not k[-1] else None
        rollups.append({"source":k[0],"metric":k[1],"definition":k[2],"unit":k[3],"value":current["value"],
                        "delta":current["value"]-earlier["value"] if earlier else None,
                        "correction_delta":current["value"]-correction["value"] if correction else None})
    return {"video":video,"publication_evidence":evidence,"measurements":history,"latest_cumulative":rollups,
            "data_quality":{"conflicting":[{**dict(zip(conflict_fields,k)),"values":sorted(s),
                                             **({"source":report[0],"fetched_at":report[1]} if report else {})}
                                            for (k,report),s in conflicting.items() if len(s)>1],
                            "unknown_as_of":sum(r["as_of"] is None for r in history),
                            "history_limit":2000}}


@api.post("/measurements",dependencies=[Depends(write)])
def measurements(data: MeasurementBatch):
    source_access().require_batch(data.measurements)
    n=duplicates=unknown=0
    ingests={}
    with connection() as db:
        for item in data.measurements:
            args=measurement_args(db,item)
            k=(item.platform,item.channel_id,item.source)
            ingests[k]=max(ingests.get(k,item.fetched_at),item.fetched_at)
            if args["value"] is None:
                unknown+=1;continue
            if insert_observation(db,args):
                n+=1
            else:
                duplicates+=1
        for k,last in ingests.items():
            db.execute("""INSERT INTO source_ingests(platform,channel_id,source,last_fetched_at) VALUES (%s,%s,%s,%s)
                  ON CONFLICT(platform,channel_id,source) DO UPDATE SET
                  last_fetched_at=greatest(excluded.last_fetched_at,source_ingests.last_fetched_at),
                  total_batches=source_ingests.total_batches+(excluded.last_fetched_at>source_ingests.last_fetched_at)::int""",(*k,last))
    return {"inserted":n,"duplicates":duplicates,"unknown":unknown}


@api.get("/coverage")
def coverage(platform: Platform | None=None, source: str | None=None,
             since: datetime | None=None, until: datetime | None=None,
             include_missing: bool=False):
    time_where,time_params=publication_bounds(since,until)
    platforms=[platform] if platform else ["tiktok","youtube"]
    policy=source_access()
    if source and source not in SOURCE_PLATFORM:
        raise HTTPException(422,"Unbekannte Quelle.")
    result={}
    with connection() as db:
        for p in platforms:
            where=" AND ".join(["platform=%s",*time_where])
            vids=db.execute("SELECT id,video_id,channel_id,kind,published_at_precision FROM videos WHERE "+where,[p,*time_params]).fetchall()
            valid=[v for v in vids if v["kind"]=="VIDEO"]
            ids={v["id"] for v in valid}
            rows=db.execute("""SELECT source,metric,array_agg(DISTINCT video_pk) AS video_ids,
                    array_agg(DISTINCT unit ORDER BY unit) AS units,
                    max(fetched_at) AS last_fetched_at,max(as_of) AS last_known_as_of,
                    count(*) FILTER (WHERE kind='estimate') AS estimated,
                    count(*) FILTER (WHERE kind='interval') AS interval_count,
                    count(*) FILTER (WHERE as_of IS NULL) AS unknown_as_of
                FROM observations WHERE video_pk=ANY(%s) GROUP BY source,metric""",(list(ids),)).fetchall() if ids else []
            fetched={r["source"]:r["latest"] for r in db.execute("SELECT source,max(last_fetched_at) AS latest FROM source_ingests WHERE platform=%s GROUP BY source",(p,)).fetchall()}
            source_states={}
            for s,p_hint in SOURCE_PLATFORM.items():
                if (source and s!=source) or (p_hint and p_hint!=p):
                    continue
                relevant=[r for r in rows if r["source"]==s]
                by_metric={r["metric"]:r for r in relevant}
                data={}
                for metric in sorted(set(MAIN_METRICS)|set(by_metric)):
                    stats=by_metric.get(metric,{})
                    have=set(stats.get("video_ids",[]))
                    data[metric]={"available":len(have),"eligible":len(ids),
                        "units":stats.get("units",[]),"last_fetched_at":stats.get("last_fetched_at"),
                        "last_known_as_of":stats.get("last_known_as_of"),"estimated":stats.get("estimated",0),
                        "interval_count":stats.get("interval_count",0),"unknown_as_of":stats.get("unknown_as_of",0),
                        "reason":None if have==ids and ids else "Kein passender Wert aus dieser Quelle." if ids else "Keine Videos im Auswahlbereich."}
                    if include_missing:
                        data[metric]["missing_video_ids"]=[{"channel_id":v["channel_id"],"video_id":v["video_id"]}
                            for v in valid if v["id"] not in have][:200]
                source_states[s]={"metrics":data,"import_policy":policy.status(p,s),
                    "last_fetched_at":fetched.get(s),
                    "last_known_as_of":max((r["last_known_as_of"] for r in relevant if r["last_known_as_of"]),default=None),
                    "status":"importiert" if relevant else "nur_abruf_nachgewiesen" if s in fetched else "kein_import_nachgewiesen"}
            channel=db.execute("""SELECT DISTINCT ON (channel_id,source,metric,definition,unit,kind,period_start,period_end,
                                                      period_from_on,period_through_on)
                channel_id,source,metric,definition,unit,kind,value,as_of,fetched_at,period_start,period_end,
                period_from_on,period_through_on
                FROM observations WHERE platform=%s AND scope='channel'
                ORDER BY channel_id,source,metric,definition,unit,kind,period_start,period_end,period_from_on,period_through_on,
                         coalesce(as_of,fetched_at) DESC,fetched_at DESC,id DESC LIMIT 200""",(p,)).fetchall()
            result[p]={"unattributed_import_policy":policy.status(p),"video_count":len(ids),"photo_count":len(vids)-len(ids),"sources":source_states,
                       "date_only_video_count":sum(v["published_at_precision"]=="date" for v in valid),
                       "channel_observations":channel}
    return result


@api.get("/briefing")
def briefing(platform: Platform,topic: Annotated[str | None,Query(max_length=250)]=None,
             format: Annotated[str | None,Query(pattern="^(short|long|video)$")]=None,
             duration_seconds: Annotated[float | None,Query(gt=0,le=172800)]=None,
             age_hours: Annotated[float,Query(gt=0,le=10000)]=24,
             idea_id: UUID | None=None, archive_id: Annotated[int | None,Query(gt=0)]=None):
    with connection() as db:
        data=build_brief(db,platform,topic,format,duration_seconds,age_hours,idea_id=idea_id,archive_id=archive_id)
        comparison_topic=data["topic"]
        if idea_id is not None:
            idea_content=db.execute("SELECT content FROM ideas WHERE id=%s",(idea_id,)).fetchone()["content"]
            comparison_topic=idea_content.get("comparison_topic") or comparison_topic
            if duration_seconds is None:
                duration_seconds=idea_content.get("target_duration_seconds")
        data["opening_evidence"]=opening_guidance(db,platform,comparison_topic,format,duration_seconds,
                                                   age_hours,exclude=archive_id)
        key=json.dumps(data,sort_keys=True,ensure_ascii=False)+"|"+datetime.now(timezone.utc).date().isoformat()
        data["briefing_id"]=str(uuid5(NAMESPACE_URL,key))
        db.execute("INSERT INTO briefs(id,content) VALUES (%s,%s) ON CONFLICT DO NOTHING",(data["briefing_id"],Jsonb(data)))
    return data


@api.post("/productions",dependencies=[Depends(write)])
def create_production(data: Production):
    with connection() as db:
        try: briefing_uuid=UUID(data.briefing_id)
        except ValueError: raise HTTPException(422,"Ungültige Briefing-ID.") from None
        stored=db.execute("SELECT content FROM briefs WHERE id=%s",(briefing_uuid,)).fetchone()
        if not stored:
            raise HTTPException(404,"Briefing nicht gefunden.")
        id=uuid4()
        decisions=dict(data.decisions)
        segments=[s.model_dump(mode="json") for s in data.source_segments]
        decisions.update(source_segments=segments,context_flags=quote_flags(segments))
        if decisions.get("opening") is not None:
            decisions["opening"]={**decisions["opening"],
                                  "source_segments":[segments[i] for i in decisions["opening"]["segment_indices"]]}
        db.execute("INSERT INTO productions(id,briefing_id,briefing,variant,source_url,decisions) VALUES (%s,%s,%s,%s,%s,%s)",
                   (id,briefing_uuid,Jsonb(stored["content"]),data.variant,canonical(data.source_url),Jsonb(decisions)))
    return {"production_id":id,"briefing_id":briefing_uuid,"variant":data.variant,"decisions":decisions,"status":"draft"}


@api.get("/productions")
def list_productions(briefing_id: UUID | None=None, idea_id: UUID | None=None,
                     limit: Annotated[int,Query(ge=1,le=100)]=100,
                     offset: Annotated[int,Query(ge=0,le=50000)]=0):
    with connection() as db:
        rows=db.execute("""SELECT id,briefing_id,source_url,variant,created_at,
                                  briefing->>'platform' AS platform,briefing->>'topic' AS topic
                           FROM productions WHERE (%s::uuid IS NULL OR briefing_id=%s)
                             AND (%s::uuid IS NULL OR briefing->>'idea_id'=%s::text)
                           ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""",
                        (briefing_id,briefing_id,idea_id,idea_id,limit,offset)).fetchall()
    return {"items":rows}


@api.get("/productions/{id}")
def get_production(id: UUID):
    with connection() as db:
        row=db.execute("SELECT * FROM productions WHERE id=%s",(id,)).fetchone()
        if not row:
            raise HTTPException(404,"Produktion nicht gefunden.")
        checks=db.execute("SELECT * FROM export_checks WHERE production_id=%s ORDER BY checked_at DESC",(id,)).fetchall()
        related=db.execute("""SELECT v.id,v.title,v.platform,v.video_id,v.kind,v.url,v.format
              FROM videos v JOIN audience_question_posts qp ON qp.video_pk=v.id
              JOIN audience_questions q ON q.id=qp.question_id WHERE q.idea_id::text=%s
              ORDER BY qp.last_seen_at DESC,v.id LIMIT 4""",(row["briefing"].get("idea_id"),)).fetchall()
    add_preview_urls(related)
    return {"production":row,"checks":checks,"question_posts":related}


@api.post("/productions/{id}/checks",dependencies=[Depends(write)])
def save_check(id: UUID,data: ExportResult):
    with connection() as db:
        if not db.execute("SELECT id FROM productions WHERE id=%s FOR UPDATE",(id,)).fetchone():
            raise HTTPException(404,"Produktion nicht gefunden.")
        rows=[c.model_dump(mode="json") for c in data.checks]
        linked=db.execute("""SELECT status, duration_seconds, checks FROM export_checks c
            WHERE production_id=%s AND file_sha256=%s AND EXISTS (
              SELECT 1 FROM publications p WHERE p.production_id=c.production_id AND p.file_sha256=c.file_sha256)""",
            (id,data.file_sha256)).fetchone()
        if linked and (linked["status"]!=data.status or linked["duration_seconds"]!=data.duration_seconds
                       or linked["checks"]!=rows):
            raise HTTPException(409,"Den Befund einer verknüpften Veröffentlichung nicht überschreiben.")
        db.execute("""INSERT INTO export_checks(production_id,file_sha256,status,duration_seconds,checks)
             VALUES (%s,%s,%s,%s,%s) ON CONFLICT(production_id,file_sha256) DO UPDATE SET
             status=excluded.status,duration_seconds=excluded.duration_seconds,checks=excluded.checks,checked_at=now()
             WHERE (export_checks.status,export_checks.duration_seconds,export_checks.checks)
             IS DISTINCT FROM (excluded.status,excluded.duration_seconds,excluded.checks)""",
                   (id,data.file_sha256,data.status,data.duration_seconds,Jsonb(rows)))
    return {"production_id":id,"file_sha256":data.file_sha256,"status":data.status,"checks":data.checks}


@api.post("/publications",dependencies=[Depends(write)])
def record_publication(data: Publication):
    source_access().require(data.platform)
    if data.published_at > datetime.now(timezone.utc):
        raise HTTPException(422,"Nur bereits erfolgte Veröffentlichungen verknüpfen.")
    if not data.file_sha256:
        raise HTTPException(422,"Die geprüfte Kennung der tatsächlich gerenderten Datei ist Pflicht.")
    try: id=UUID(data.production_id)
    except ValueError: raise HTTPException(422,"Ungültige Produktions-ID.") from None
    with connection() as db:
        production=db.execute("SELECT briefing,decisions FROM productions WHERE id=%s FOR UPDATE",(id,)).fetchone()
        if not production:
            raise HTTPException(404,"Produktion nicht gefunden.")
        check=db.execute("SELECT status,duration_seconds,checks FROM export_checks WHERE production_id=%s AND file_sha256=%s",
                         (id,data.file_sha256)).fetchone()
        if not check or check["status"]!="passed":
            raise HTTPException(409,"Genau diese Videodatei braucht eine bestandene Exportprüfung.")
        decisions=production["decisions"]
        if decisions.get("rights")=="not_granted":
            raise HTTPException(409,"Die Quellenrechte wurden ausdrücklich nicht erteilt.")
        # Earlier drafts put the missing rights document in the context flags.
        # Linking is administrative only; don't rewrite historical drafts or infer permission.
        legacy_rights_notice={"status":"offen","reason":"Quellenrechte prüfen"}
        if any(flag!=legacy_rights_notice for flag in decisions.get("context_flags") or []):
            raise HTTPException(409,"Wortlaut oder Ausschnitt müssen vor der Verknüpfung geklärt sein.")
        if production["briefing"]["platform"]!=data.platform:
            raise HTTPException(409,"Plattform unterscheidet sich vom verwendeten Briefing.")
        if production["briefing"].get("format") not in (None,data.format):
            raise HTTPException(409,"Format widerspricht dem gespeicherten Briefing.")
        if not check["duration_seconds"] or (data.duration_seconds is not None and
                abs(data.duration_seconds-check["duration_seconds"])>1):
            raise HTTPException(409,"Geprüfte Laufzeit fehlt oder widerspricht der Veröffentlichung.")
        if data.platform=="youtube" and data.format=="short" and (check["duration_seconds"]>180 or (data.duration_seconds or 0)>180):
            raise HTTPException(409,"Ein YouTube-Short darf insgesamt maximal 180 Sekunden dauern.")
        required={"duration","portrait","black_start","bars","audio_track","silent_start","outro_voice",
                  "framing","captions","sources","logo","outro_visual","source_audio"}
        if data.platform=="youtube" and data.format=="short":
            required.add("youtube_short_limit")
            if check["duration_seconds"]>60:
                required.add("content_id")
        if not required.issubset({c["name"] for c in check["checks"] if c["status"]=="passed" and c.get("message","").strip()}):
            raise HTTPException(409,"Der Prüfbericht ist unvollständig. Datei mit dem aktuellen Produktionsclient prüfen.")
        if db.execute("SELECT 1 FROM videos WHERE platform=%s AND video_id=%s AND channel_id<>%s",
                      (data.platform,data.video_id,data.channel_id)).fetchone():
            raise HTTPException(409,"Diese Plattform-ID ist unter einem anderen Kanal archiviert.")
        existing=video_identity(db,data.platform,data.channel_id,data.video_id,for_update=True)
        if existing and existing["kind"]!="VIDEO":
            raise HTTPException(409,"Plattform-ID gehört zu einem Foto.")
        if existing:
            pk=existing["id"]
            if existing["format"]!=data.format or (existing["duration_seconds"] is not None and
                    (abs(existing["duration_seconds"]-check["duration_seconds"])>1 or
                     (data.platform=="youtube" and data.format=="short" and existing["duration_seconds"]>180))):
                raise HTTPException(409,"Archivformat oder Laufzeit widerspricht dem geprüften Export.")
            if existing["published_on"]!=data.published_at.astimezone(BERLIN).date():
                raise HTTPException(409,"Veröffentlichungstag stimmt nicht mit dem bestehenden Archiv überein.")
            if existing["published_at"] is None:
                db.execute("UPDATE videos SET published_at=%s WHERE id=%s",(data.published_at,pk))
                publication_time=data.published_at
            elif abs((existing["published_at"]-data.published_at).total_seconds())>1:
                raise HTTPException(409,"Zeitpunkt stimmt nicht mit dem bestehenden Archiv überein.")
            else:
                publication_time=existing["published_at"]
        else:
            if not data.title:
                raise HTTPException(422,"Titel für eine neue Veröffentlichung erforderlich.")
            saved=upsert_video(db,Video(platform=data.platform,channel_id=data.channel_id,video_id=data.video_id,url=data.url,
                    published_at=data.published_at,title=data.title,format=data.format,
                    duration_seconds=data.duration_seconds or check["duration_seconds"],topic=data.topic))
            if not saved:
                raise HTTPException(409,"Konflikt mit gleichzeitig importiertem Archivvideo.")
            pk=saved["id"]
            publication_time=video_identity(db,data.platform,data.channel_id,data.video_id)["published_at"]
        publication=db.execute("""INSERT INTO publications(video_pk,production_id,file_sha256) VALUES (%s,%s,%s)
           ON CONFLICT(video_pk) DO NOTHING RETURNING video_pk""",(pk,id,data.file_sha256)).fetchone()
        if not publication:
            previous=db.execute("SELECT production_id,file_sha256 FROM publications WHERE video_pk=%s",(pk,)).fetchone()
            if previous["production_id"]!=id or previous["file_sha256"]!=data.file_sha256:
                raise HTTPException(409,"Veröffentlichung ist bereits anders zugeordnet.")
        for hours in AGES:
            due=publication_time+timedelta(hours=hours)
            db.execute("INSERT INTO measurement_jobs(video_pk,age_hours,due_at,available_at) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",(pk,hours,due,due))
        jobs=db.execute("SELECT id,age_hours,due_at,state FROM measurement_jobs WHERE video_pk=%s ORDER BY age_hours",(pk,)).fetchall()
    return {"production_id":id,"video_id":data.video_id,"archive_id":pk,"jobs":jobs,"linked_new":bool(publication)}


@api.get("/measurement-jobs")
def get_jobs(limit: Annotated[int,Query(ge=1,le=100)]=40):
    with connection() as db:
        rows=db.execute("""SELECT j.id,v.platform,v.channel_id,v.video_id,j.age_hours,j.due_at,j.available_at,j.state,
                            j.attempts,j.completed_at,j.last_error FROM measurement_jobs j JOIN videos v ON v.id=j.video_pk
                            ORDER BY j.due_at DESC,j.id DESC LIMIT %s""",(limit,)).fetchall()
    return {"items":rows}


@api.post("/measurement-jobs/claim",dependencies=[Depends(write)])
def claim_jobs(limit: Annotated[int,Query(ge=1,le=25)]=5):
    platforms=source_access().claimable()
    lease=uuid4()
    with connection() as db:
        items=db.execute("""
           WITH ready AS (SELECT id FROM measurement_jobs WHERE available_at<=now() AND
              (state='pending' OR (state='leased' AND leased_until<=now()))
              AND EXISTS(SELECT 1 FROM videos WHERE id=measurement_jobs.video_pk AND published_at IS NOT NULL
                         AND platform=ANY(%s::text[]))
              ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT %s)
            UPDATE measurement_jobs j SET state='leased', attempts=j.attempts+1,
              lease_id=%s,leased_until=now()+interval '10 minutes'
              FROM ready, videos v WHERE j.id=ready.id AND v.id=j.video_pk
              RETURNING j.id,j.age_hours,j.due_at,j.attempts,j.leased_until,v.platform,v.channel_id,v.video_id
        """,(platforms,limit,lease)).fetchall()
    return {"lease_id":lease,"items":items}


@api.post("/measurement-jobs/{id}/finish",dependencies=[Depends(write)])
def finish_job(id: int, lease_id: UUID, result: SourceEvent):
    with connection() as db:
        job=db.execute("""SELECT j.*,v.platform FROM measurement_jobs j JOIN videos v ON v.id=j.video_pk
            WHERE j.id=%s AND j.lease_id=%s AND j.state='leased' AND j.leased_until>now()
            FOR UPDATE OF j""",(id,lease_id)).fetchone()
        if not job:
            raise HTTPException(409,"Kein gültiger Messauftrag.")
        source_access().require(job["platform"])
        now=datetime.now(timezone.utc)
        minutes=min(360,2**min(8,job["attempts"]))
        # Historical values must carry the actual provider timestamp. A
        # nearby snapshot remains visible in the archive but cannot fill a slot.
        matches=db.execute("""SELECT count(*) AS n, count(DISTINCT value) AS variants
            FROM observations WHERE video_pk=%s AND scope='video' AND kind='cumulative'
            AND metric='views' AND unit='count' AND as_of=%s AND age_hours=%s
            AND period_start IS NULL AND period_end IS NULL""",
            (job["video_pk"],job["due_at"],job["age_hours"])).fetchone()
        n=matches["n"] if matches["variants"]==1 else 0
        if result.reason:
            state="pending"
        elif n:
            state="done"
        else:
            state="pending"
        why=result.reason if result.reason else None if n else "Kein eindeutiger Aufrufstand zum exakten Messzeitpunkt."
        db.execute("""UPDATE measurement_jobs SET state=%s,available_at=%s,
            leased_until=NULL,lease_id=NULL,last_error=%s,completed_at=%s WHERE id=%s""",
            (state,now+timedelta(minutes=minutes),why,now if state=="done" else None,id))
    return {"id":id,"state":state,"matching_observations":n,"reason":why}


@api.get("/editorial/openrouter-status")
def openrouter_status():
    """Report only optional local configuration, without a provider request."""
    return configuration_status()


@api.post("/editorial/openrouter-suggestions",dependencies=[Depends(write)])
async def propose_openrouter_edits(data: SuggestionRequest):
    """Make one deliberate public-source-only suggestion request. No draft or publication is changed."""
    return await openrouter_suggestions(data)


@api.get("/ideas")
def get_ideas():
    with connection() as db:
        rows=db.execute("""SELECT id,content,created_at FROM ideas ORDER BY (content->>'rights'='verified') DESC,created_at DESC LIMIT 100""").fetchall()
    return {"items":[{"id":r["id"],"created_at":r["created_at"],**r["content"]} for r in rows]}


@api.get("/candidate-assessments")
def candidate_assessments(platform: Platform, format: Literal["short","long","video"]="short",
                          duration_seconds: Annotated[float | None,Query(gt=0,le=172800)]=None,
                          age_hours: Annotated[float,Query(gt=0,le=10000)]=24,
                          limit: Annotated[int,Query(ge=1,le=50)]=15,
                          idea_id: UUID | None=None):
    """Ordnet Ideen zur redaktionellen Prüfung, ohne Freigabe oder Veröffentlichung."""
    with connection() as db:
        return assess_candidates(db,platform,format,duration_seconds,age_hours,limit,idea_id)


@api.post("/ideas",dependencies=[Depends(write)])
def add_idea(data: Idea):
    info=data.model_dump(mode="json")
    info["source_url"]=canonical(data.source_url)
    info["context_flags"]=quote_flags(info["source_segments"])
    with connection() as db:
        if data.series_id and not db.execute("SELECT id FROM series WHERE id=%s",(data.series_id,)).fetchone():
            raise HTTPException(422,"Reihe nicht gefunden.")
        old=db.execute("""SELECT video_id,url,source_segments FROM videos
                      WHERE (%s::text IS NOT NULL AND source_id=%s)
                         OR (%s::text IS NOT NULL AND source_url=%s) LIMIT 100""",
                       (data.source_id,data.source_id,info["source_url"],info["source_url"])).fetchall()
        for row in old:
            row["overlaps"]=[{"start_seconds":max(a["start_seconds"],b["start_seconds"]),
                              "end_seconds":min(a["end_seconds"],b["end_seconds"])}
                             for a in row["source_segments"] for b in info["source_segments"]
                             if max(a["start_seconds"],b["start_seconds"]) < min(a["end_seconds"],b["end_seconds"])]
            row.pop("source_segments")
        info["possible_duplicates"]=old
        id=uuid4()
        db.execute("INSERT INTO ideas(id,content) VALUES (%s,%s)",(id,Jsonb(info)))
    return {"id":id,**info}


@api.get("/series")
def get_series():
    with connection() as db:
        rows=db.execute("SELECT * FROM series ORDER BY id").fetchall()
        ideas=db.execute("SELECT id,content FROM ideas WHERE content->>'series_id' IS NOT NULL ORDER BY created_at DESC LIMIT 100").fetchall()
    return {"items":[{"id":r["id"],**r["content"],"episodes":[{"id":i["id"],"title":i["content"]["title"],
                   "due_at":i["content"].get("due_at"),"stage":i["content"].get("stage")} for i in ideas if i["content"]["series_id"]==r["id"]]} for r in rows]}


@api.get("/experiments")
def get_experiments(platform: Platform | None=None):
    with connection() as db:
        rows=db.execute("""SELECT * FROM experiments WHERE (%s::text IS NULL OR content->>'platform'=%s)
                         ORDER BY created_at DESC LIMIT 100""",(platform,platform)).fetchall()
    return {"items":[{"id":str(r["id"]),"created_at":r["created_at"],**r["content"]} for r in rows]}


@api.post("/experiments",dependencies=[Depends(write)])
def add_experiment(data: Experiment):
    record=data.model_dump(mode="json")
    id=uuid4()
    with connection() as db:
        db.execute("INSERT INTO experiments(id,content) VALUES (%s,%s)",(id,Jsonb(record)))
    return {"id":id,**record}


@api.get("/reports/observed")
def observed(platform: Platform):
    """Descriptive source reports, never a substitute for an age-matched comparison."""
    with connection() as db:
        return observed_reports(db,platform)


@api.get("/reports/weekly")
def weekly(age_hours: Annotated[int, Query(gt=0, le=672)]=24):
    if age_hours not in AGES:
        raise HTTPException(422,"Unbekannter Messzeitpunkt.")
    with connection() as db:
        return weekly_report(db,age_hours=age_hours)


@api.get("/videos/{id}/diagnosis")
def diagnosis(id: int,hours: Annotated[float,Query(gt=0,le=10000)]=24):
    with connection() as db:
        v=require_video(db,id)
        if v["kind"]=="PHOTO":
            return {"video_id":v["video_id"],"status":"kein_video","stages":[]}
        if v["published_at"] is None:
            return {"video_id":v["video_id"],"status":"nur_veroeffentlichungsdatum","stages":[],
                    "time_intervals":None,"time_intervals_reason":"Veröffentlichungsuhrzeit unbekannt; kein Stundenvergleich möglich."}
        this=db.execute("""SELECT * FROM observations WHERE video_pk=%s AND kind='cumulative'
                           AND as_of IS NOT NULL AND age_hours=%s AND period_start IS NULL AND period_end IS NULL
                           ORDER BY as_of DESC,fetched_at DESC,id DESC""",(id,hours)).fetchall()
        this=unambiguous(this)
        candidates=comparison(db,platform=v["platform"],format=v["format"],topic=v["topic"],
                     duration_seconds=v["duration_seconds"],hours=hours,before=v["published_at"],exclude=id)
        rows=candidate_rows(db,candidates,hours)
        trajectories=defaultdict(dict)
        for r in this:
            if r["metric"]=="retention_curve" and r["position_seconds"] is not None:
                key=(r["source"],r["definition"],r["unit"],r["as_of"])
                trajectories[key].setdefault(r["position_seconds"],r["value"])
        trajectory=None
        if trajectories:
            key,points=next(iter(trajectories.items()))
            trajectory={"source":key[0],"definition":key[1],"unit":key[2],"as_of":key[3],
                        "points":[{"position_seconds":p,"value":v} for p,v in sorted(points.items())]}
        metrics=("views","shown_in_feed","stayed_to_watch","average_watch_seconds","completion_rate","subscribers_gained","followers_gained")
        stages=[]
        for metric in metrics:
            matches=[r for r in this if r["metric"]==metric]
            if not matches:
                stages.append({"metric":metric,"status":"Daten fehlen","value":None,"n":0,
                    "next_test":"Passenden Videobericht mit belegtem Datenstand abrufen","reason":"Kein Messwert für dieses Alter."})
                continue
            r=matches[0]
            key=(r["source"],r["definition"],r["unit"])
            matched=series_values(rows,metric).get(key,{})
            values=[a["value"] for a in matched.values()]
            factor=comparable_factor(r["value"],values)
            stages.append({"metric":metric,"status":"Daten fehlen" if factor is None else "auffällig" if factor>2 or factor<.5 else "im üblichen Bereich",
                "value":r["value"],"median":median(values) if len(values)>=5 else None,"factor":factor,"n":len(values),
                "source":r["source"],"unit":r["unit"],"data_as_of":r["as_of"],
                "alternative":"Thema, Ausspielung und Nachrichtenlage können den Wert ebenfalls verändern.",
                "next_test":"Passende Vergleichsgruppe bilden" if factor is None else "Vergleichbare Einstiege prüfen",
                "evidence_ids":[c["video_id"] for c in candidates if c["id"] in matched]})
    return {"video_id":v["video_id"],"age_hours":hours,"candidate_count":len(candidates),"stages":stages,
            "time_intervals":trajectory,"time_intervals_reason":None if trajectory else "Keine verifizierte Bindungskurve mit Zeitauflösung."}


api.include_router(editorial_router(write))
api.include_router(trial_router(write))
app.include_router(api)
