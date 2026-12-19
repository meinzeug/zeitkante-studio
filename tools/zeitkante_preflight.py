"""Conservative, local-only checks on the final Zeitkante file."""
import array
from decimal import Decimal
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

REVIEW = {
    "framing": "Bildausschnitt und Sprechermotiv prüfen",
    "captions": "Lesbarkeit, sichtbare Begrenzung und Synchronität der Untertitel prüfen",
    "sources": "Quellenhinweise im tatsächlichen Export prüfen",
    "logo": "Zeitkante-Logo im tatsächlichen Export prüfen",
    "outro_visual": "Vollständigen plattformspezifischen Zeitkante-Abspann prüfen",
    "source_audio": "Originalton und erhaltenen Aussagekontext im Hauptteil prüfen",
    "content_id": "Aktive Content-ID-Ansprüche prüfen; dies ist keine Rechtefreigabe",
}
SHA = re.compile(r"[0-9a-f]{64}")
NUMBER = r"[-+]?[0-9]+(?:\.[0-9]+)?"

def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()

def run(tool, args, timeout):
    return subprocess.run([tool, *args], capture_output=True, check=True, timeout=timeout)

def probe(path):
    return json.loads(run("ffprobe", ["-v", "error", "-show_format", "-show_streams", "-of", "json", str(path.resolve())], 30).stdout)

def signal(path, start, duration):
    r = run("ffmpeg", ["-hide_banner", "-nostdin", "-v", "error", "-ss", str(start), "-i",
           str(path.resolve()), "-t", str(duration), "-map", "0:a:0", "-ac", "1",
           "-ar", "4000", "-f", "s16le", "-"], 30)
    a = array.array("h", r.stdout)
    if sys.byteorder != "little":
        a.byteswap()
    return a

def peak_similarity(ref, output, pad):
    """High precision, not a speaker classifier: checks for the same recording."""
    if len(ref) < 2800 or len(output) < len(ref):
        return None
    start_offsets = range(0, min(len(output)-len(ref), 2*pad)+1)
    factor = 13
    ref_s = ref[::factor]
    n = len(ref_s)
    avg = sum(ref_s)/n
    centered = [v-avg for v in ref_s]
    amp = sum(v*v for v in centered)
    if amp < n*35**2:
        return None
    best = 0
    for start in start_offsets:
        x = output[start:start+len(ref):factor]
        total = sum(x)
        var = sum(v*v for v in x)-total*total/n
        if var > n*35**2:
            best = max(best, sum(a*b for a,b in zip(centered,x))/math.sqrt(var*amp))
    return best

def filters(path, start, duration, *, video_filter=None, audio_filter=None):
    cmd = ["-hide_banner", "-nostdin", "-loglevel", "info", "-ss", str(start), "-i",
           str(path.resolve()), "-t", str(duration)]
    if video_filter:
        cmd += ["-map","0:v:0","-an","-vf",video_filter]
    else:
        cmd += ["-map","0:a:0","-vn","-af",audio_filter]
    cmd += ["-f","null","-"]
    return run("ffmpeg", cmd, 45).stderr.decode("utf-8", "replace")


def seconds(value):
    return type(value) in (int,float) and 0 <= value <= 172800


def check_speech(add, minimum, outro_start, duration, row):
    """Keep available time separate from speech verified by a human."""
    if not seconds(minimum) or minimum==0:
        raise ValueError("Mindest-Rededauer muss eine positive Sekundenangabe sein.")
    if not seconds(outro_start) or outro_start>=duration:
        add("speech_window","failed" if duration<minimum else "open",
            "Gesamtlaufzeit unter der Mindest-Rededauer." if duration<minimum else
            "Für die Prüfung der Hauptteillänge fehlt der belegte Abspannbeginn.")
        add("speech_duration","open","Rededauer ohne Abgrenzung zum Abspann nicht belegt.")
        return
    add("speech_window","failed" if outro_start<minimum else "passed",
        f"Vor dem Abspann stehen {outro_start:g} s für mindestens {minimum:g} s Rede zur Verfügung.",
        0,outro_start)
    if not isinstance(row,dict):
        raise ValueError("Ungültige Prüfung der Rededauer.")
    start,end=row.get("start_seconds"),row.get("end_seconds")
    status,note=row.get("status"),row.get("note")
    if (status not in ("passed","failed") or not isinstance(note,str) or not note.strip()
            or not seconds(start) or not seconds(end) or not start<end<=outro_start):
        add("speech_duration","open","Rededauer im finalen Hauptteil mit Zeitmarken und Befund belegen.",
            0,outro_start)
        return
    # A single reviewed uninterrupted speech can use its two boundary marks.
    # For cuts and interruptions the reviewer supplies the measured net duration.
    window=Decimal(str(end))-Decimal(str(start))
    actual=window
    if "speech_seconds" in row:
        if not seconds(row["speech_seconds"]) or Decimal(str(row["speech_seconds"]))>window:
            add("speech_duration","open","Netto-Rededauer und geprüfte Zeitmarken passen nicht zusammen.",start,end)
            return
        actual=Decimal(str(row["speech_seconds"]))
    add("speech_duration","failed" if status=="failed" or actual<Decimal(str(minimum)) else "passed",
        f"Geprüfte Rede {actual} s bei mindestens {minimum:g} s. {note.strip()[:1000]}",start,end)


def check_file(path, platform, fmt, manifest=None, reference=None, review=None):
    path = Path(path)
    if platform not in {"tiktok","youtube"} or fmt not in {"short","long","video"}:
        raise ValueError("Ungültiges Plattform- oder Formatprofil.")
    manifest, review = manifest or {}, review or {}
    file_sha = sha256(path)
    try:
        reference_sha = sha256(reference) if reference else None
    except OSError:
        reference_sha = None
    m = probe(path)
    dur = float(m["format"]["duration"])
    if not math.isfinite(dur) or dur <= 0:
        raise ValueError("Datei hat keine auswertbare Laufzeit.")
    checks = []

    def add(name,status,message,start=0,end=None):
        checks.append({"name":name,"status":status,"message":message,
                       "start_seconds":round(start,3),"end_seconds":round(dur if end is None else end,3)})

    video = next((s for s in m["streams"] if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic")),None)
    audio = next((s for s in m["streams"] if s["codec_type"]=="audio"),None)
    add("duration","passed",f"Gemessene Gesamtlaufzeit einschließlich Abspann: {dur:.3f} s.")
    if platform=="youtube" and fmt=="short":
        over = dur > 180.0
        add("youtube_short_limit","failed" if over else "passed",
            "Über 180 Sekunden: vollständige Fassung als normales Video erhalten oder separat kürzen."
            if over else "Gesamtlaufzeit höchstens 180 Sekunden.",0,dur)
    if video is None:
        add("picture","failed","Keine Videospur gefunden.")
    else:
        w,h=video["width"],video["height"]
        if any(s.get("rotation",0)%180 for s in video.get("side_data_list",[])):
            w,h=h,w
        sar=video.get("sample_aspect_ratio","1:1")
        square=sar in {"1:1","N/A","0:1"}
        add("portrait","passed" if w*16==h*9 and square else "failed",
            f"Bildgröße {w} × {h} mit Pixelverhältnis {sar}. Erwartet wird bildfüllendes 9:16.")
        try:
            L=min(dur,3)
            black=filters(path,0,L,video_filter="blackdetect=d=0.25:pix_th=0.08")
            match=re.search(r"black_start:("+NUMBER+r") black_end:("+NUMBER+r")",black)
            bad=match is not None and float(match[1])<.2
            add("black_start","failed" if bad else "passed","Schwarzer Start erkannt." if bad else
                "Keine schwarze Startphase ab 250 ms erkannt.",0,min(L,float(match[2])) if bad else L)
            # Samples distributed over the file. Fail only when dark borders persist
            # independently in most samples; human framing check remains required.
            flags=[]
            for pt in (0.18,0.42,0.66,0.84):
                start=dur*pt; sample=min(0.8,dur-start)
                s=filters(path,start,sample,video_filter="cropdetect=limit=20:round=2:reset=3")
                crops=re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)",s)
                if crops:
                    strikes=sum(1 for cw,ch,x,y in crops if (int(ch)<=h*.91 and int(y)>=h*.025 and
                                h-int(ch)-int(y)>=h*.025) or (int(cw)<=w*.91 and int(x)>=w*.025 and w-int(cw)-int(x)>=w*.025))
                    flags.append((start,sample,strikes*2>=len(crops)))
            bad=[f for f in flags if f[2]]
            if len(flags)<3:
                add("bars","open","Zu wenige aussagekräftige Bildproben für eine Balkenprüfung.")
            elif len(bad)*4>=len(flags)*3:
                add("bars","failed","Wiederkehrende dunkle Balken in den untersuchten Bildproben.",bad[0][0],bad[-1][0]+bad[-1][1])
            else:
                add("bars","passed","Keine wiederkehrenden Balken in den Bildproben erkannt (Stichprobe, kein Sichttest).")
        except (OSError,subprocess.SubprocessError):
            add("picture_scan","open","Bildanalyse konnte nicht vollständig ausgeführt werden.")
    add("audio_track","passed" if audio else "failed","Tonspur vorhanden." if audio else "Keine Tonspur vorhanden.")
    if audio:
        try:
            L=min(dur,3)
            quiet=filters(path,0,L,audio_filter="silencedetect=n=-45dB:d=0.35")
            init=re.search(r"silence_start: ("+NUMBER+r")",quiet)
            end=re.search(r"silence_end: ("+NUMBER+r")",quiet)
            bad=init is not None and float(init[1]) < .12
            add("silent_start","failed" if bad else "passed","Stiller Start erkannt." if bad else
                "Keine stille Startphase ab 350 ms erkannt.",0,min(L,float(end[1])) if bad and end else L)
        except (OSError,subprocess.SubprocessError):
            add("silent_start","open","Audioanalyse nicht ausführbar.",0,min(3,dur))

    outro = manifest.get("outro",{})
    if not isinstance(outro,dict):
        raise ValueError("Ungültiges Abspannobjekt.")
    start=outro.get("start_seconds")
    count=outro.get("sample_seconds")
    track=outro.get("reference_start_seconds",0)
    hint=outro.get("approved_voice")
    actual_voice=outro.get("voice")
    trusted_sha=outro.get("reference_sha256")
    known_reference=bool(reference_sha and isinstance(trusted_sha,str) and SHA.fullmatch(trusted_sha))
    declared=all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (start,count,track))
    if reference_sha==file_sha:
        add("outro_voice","failed","Export und Referenz sind identisch. Eine unabhängig freigegebene Aufnahme ist erforderlich.")
    elif actual_voice and hint and actual_voice != hint:
        add("outro_voice","failed","Angegebene Stimme stimmt nicht mit der freigegebenen Stimme überein.")
    elif audio is None or not known_reference or not declared or hint not in {"de-DE-KatjaNeural","Katja"} or hint != actual_voice:
        add("outro_voice","open","Freigegebene Katja-Aufnahme, Produktionsdaten oder exakte Zeitmarke fehlen.")
    elif reference_sha != trusted_sha:
        add("outro_voice","failed","Die Referenzdatei stimmt nicht mit der freigegebenen Prüfsumme überein.")
    elif start < 0 or track < 0 or not 1<=count<=12 or start+track+count>dur+.005 or dur-start>30:
        add("outro_voice","failed","Zeitmarke oder Prüfabschnitt liegt außerhalb des erwarteten Abspanns.")
    else:
        start += track
        pad_s=min(.12,start)
        try:
            ref=signal(Path(reference),track,count)
            sample=signal(path,start-pad_s,count+2*pad_s)
            # Do not silently shorten a requested comparison to a truncated clip.
            complete=min(len(ref),len(sample)) >= (count-.005)*4000
            corr=peak_similarity(ref,sample,int(pad_s*4000)) if complete else None
            result="passed" if corr is not None and corr>=.80 else "open" if corr is None else "failed"
            add("outro_voice",result,
                "Freigegebener Audioclip im finalen Abspann nachgewiesen." if result=="passed" else
                "Der erwartete Audioclip ist nicht eindeutig messbar." if result=="open" else
                "Der freigegebene Audioclip stimmt nicht mit dem finalen Abspann überein.",start,min(dur,start+count))
        except (OSError,subprocess.SubprocessError):
            add("outro_voice","open","Audioclip konnte nicht verglichen werden.",start,min(dur,start+count))

    observations=review.get("observations",{}) if review.get("file_sha256")==file_sha else {}
    if not isinstance(observations,dict):
        raise ValueError("Ungültiger Sichtprüfungsbericht.")
    if "minimum_speech_seconds" in manifest:
        check_speech(add,manifest["minimum_speech_seconds"],outro.get("start_seconds"),dur,
                     observations.get("speech_duration",{}))
    for name,prompt in REVIEW.items():
        if name=="content_id" and not (fmt=="short" and dur>60):
            continue
        row=observations.get(name,{})
        if not isinstance(row,dict):
            raise ValueError("Ungültige Sichtprüfungszeile.")
        status=row.get("status")
        note=row.get("note")
        if status in {"passed","failed"} and isinstance(note,str) and note.strip():
            start,end=row.get("start_seconds",0),row.get("end_seconds",dur)
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (start,end)) and 0<=start<=end<=dur:
                add(name,status,note[:1000],start,end)
                continue
        add(name,"open",prompt + ". Kein dateigebundener Nachweis.")
    if reference_sha is not None and sha256(reference)!=reference_sha:
        raise ValueError("Referenzdatei wurde während der Prüfung verändert. Erneut prüfen.")
    if sha256(path)!=file_sha:
        raise ValueError("Videodatei wurde während der Prüfung verändert. Erneut prüfen.")
    statuses={c["status"] for c in checks}
    status="failed" if "failed" in statuses else "open" if "open" in statuses else "passed"
    return {"file_sha256":file_sha,"duration_seconds":dur,"status":status,"checks":checks}
