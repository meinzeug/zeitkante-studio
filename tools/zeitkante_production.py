#!/usr/bin/env python3
"""Zeitkante production CLI. Takes only service credentials, never studio cookies."""
import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from zeitkante_preflight import check_file

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class Studio:
    def __init__(self, base, token, allow_local_http=False):
        parsed=urllib.parse.urlsplit(base)
        local=parsed.hostname in {"localhost","127.0.0.1","::1"}
        if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path.rstrip("/")!="/api/v1"
                or not (parsed.scheme=="https" or (allow_local_http and local and parsed.scheme=="http"))):
            raise ValueError("Erwartet HTTPS mit Pfad /api/v1; HTTP nur im lokalen Test.")
        if not token or any(ord(c)<33 or ord(c)>126 for c in token):
            raise ValueError("Fehlender oder ungültiger Dienstkonto-Token.")
        self.base=base.rstrip("/")
        self.token=token
        self.opener=urllib.request.build_opener(NoRedirect)

    def call(self,path,params=None,payload=None):
        data=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode() if payload is not None else None
        query="?"+urllib.parse.urlencode({k:v for k,v in params.items() if v is not None}) if params else ""
        req=urllib.request.Request(self.base+path+query,data=data,headers={
            "Authorization":"Bearer "+self.token,"Accept":"application/json","Content-Type":"application/json",
        })
        try:
            with self.opener.open(req,timeout=30) as reply:
                raw=reply.read(4*1024*1024+1)
                if len(raw)>4*1024*1024: raise ValueError("Antwort über 4 MiB.")
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Studio-API antwortet mit HTTP {e.code}. Keine automatische Wiederholung.") from None
        except urllib.error.URLError:
            raise RuntimeError("Studio-API nicht erreichbar; bestehenden Schnittablauf beibehalten, Datenlücke notieren.") from None

def read(path):
    if path is None:
        return None
    with open(path,encoding="utf-8") as file:
        obj=json.load(file)
    if not isinstance(obj,dict): raise ValueError("JSON-Objekt erwartet.")
    return obj

def source_segments(path, embedded=None):
    if path:
        if embedded is not None:
            raise ValueError("Quellsegmente entweder mit --segments oder in den Entscheidungen angeben.")
        with open(path,encoding="utf-8") as file:
            segments=json.load(file)
    else:
        segments=[] if embedded is None else embedded
    if not isinstance(segments,list) or len(segments)>60:
        raise ValueError("Quellsegmente als JSON-Liste mit bis zu 60 Einträgen erwartet.")
    allowed={"start_seconds","end_seconds","speaker","original_quote","edited_quote",
             "previous_sentence","next_sentence"}
    for i, segment in enumerate(segments,1):
        if not isinstance(segment,dict) or set(segment)-allowed:
            raise ValueError(f"Quellsegment {i}: ungültige Felder.")
        start,end=segment.get("start_seconds"),segment.get("end_seconds")
        if not all(type(v) in (float,int) and math.isfinite(v) for v in (start,end)) or not 0<=start<end:
            raise ValueError(f"Quellsegment {i}: gültige Anfangs- und Endzeit in Sekunden erwartet.")
        if any(value is not None and not isinstance(value,str) for key,value in segment.items()
               if key not in {"start_seconds","end_seconds"}):
            raise ValueError(f"Quellsegment {i}: Sprecher und Zitatfelder müssen Text sein.")
    return segments

def write(path,result):
    formatted=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if path:
        with open(path,"x",encoding="utf-8") as f: f.write(formatted)
    else:
        sys.stdout.write(formatted)

def main(argv=None):
    cli=argparse.ArgumentParser(description="Briefing abrufen, Schnittentwurf und Exportprüfung am Studio speichern.")
    cli.add_argument("--base-url",default=os.getenv("ZEITKANTE_STUDIO_URL","https://studio.dorfspy.de/api/v1"))
    cli.add_argument("--allow-local-http",action="store_true",help="Nur für isolierte Loopback-Tests")
    sub=cli.add_subparsers(dest="cmd",required=True)
    b=sub.add_parser("briefing")
    b.add_argument("--platform",required=True,choices=["tiktok","youtube"])
    b.add_argument("--topic")
    b.add_argument("--format",choices=["short","long","video"])
    b.add_argument("--duration-seconds",type=float)
    b.add_argument("--age-hours",type=float)
    b.add_argument("--output")
    s=sub.add_parser("save-draft")
    s.add_argument("--briefing",required=True)
    s.add_argument("--variant",required=True)
    s.add_argument("--source-url")
    s.add_argument("--decisions",help="JSON-Datei mit den Schnittentscheidungen")
    s.add_argument("--segments",help="JSON-Liste mit Quellzeitmarken, Sprecher und Zitatkontext")
    s.add_argument("--output")
    p=sub.add_parser("preflight")
    p.add_argument("--file",required=True)
    p.add_argument("--platform",required=True,choices=["tiktok","youtube"])
    p.add_argument("--format",required=True,choices=["short","long","video"])
    p.add_argument("--manifest")
    p.add_argument("--reference",help="Lokale, freigegebene Abspann-Referenz")
    p.add_argument("--review",help="Explizite dateigebundene Sichtprüfungen und ggf. Content-ID-Nachweis")
    p.add_argument("--production-id",help="Wenn gesetzt: Ergebnis an Studio senden, keine Videodatei")
    p.add_argument("--output")
    l=sub.add_parser("link-existing",help="Bereits veröffentlichte Plattform-ID verknüpfen, veröffentlicht nichts.")
    l.add_argument("--metadata",required=True,help="JSON mit production_id, platform, channel_id, video_id, url, published_at, file_sha256")
    l.add_argument("--output")
    a=cli.parse_args(argv)
    try:
        # Check before a request with side effects; never overwrite another artifact.
        if a.output and Path(a.output).exists():
            raise ValueError("Ausgabedatei existiert bereits.")
        def connect():
            return Studio(a.base_url,os.getenv("ZEITKANTE_STUDIO_TOKEN"),a.allow_local_http)
        if a.cmd=="briefing":
            result=connect().call("/briefing",params={k:getattr(a,k) for k in (
                "platform","topic","format","duration_seconds","age_hours")})
        elif a.cmd=="save-draft":
            briefing=read(a.briefing)
            if not isinstance(briefing.get("briefing_id"),str) or not briefing["briefing_id"]:
                raise ValueError("Briefing-ID fehlt.")
            decisions=read(a.decisions) or {}
            segments=source_segments(a.segments,decisions.pop("source_segments",None))
            result=connect().call("/productions",payload={"briefing_id":briefing["briefing_id"],
                "variant":a.variant,"source_url":a.source_url,"decisions":decisions,"source_segments":segments})
        elif a.cmd=="link-existing":
            result=connect().call("/publications",payload=read(a.metadata))
        else:
            report=check_file(a.file,a.platform,a.format,read(a.manifest),a.reference,read(a.review))
            result=report
            if a.production_id:
                pid=urllib.parse.quote(a.production_id,safe="")
                result={**report,"stored":connect().call("/productions/"+pid+"/checks",payload=report)}
        write(a.output,result)
        if a.cmd=="preflight":
            return {"passed":0,"failed":1,"open":2}[result["status"]]
        return 0
    except (OSError,ValueError,RuntimeError,KeyError) as err:
        print("Studio: "+str(err),file=sys.stderr)
        return 3

if __name__=="__main__":
    sys.exit(main())
