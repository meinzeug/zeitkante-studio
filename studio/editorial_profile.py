"""Zeitkante's own editorial policy, not a platform or measurement policy."""
from datetime import datetime
import re
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError

from .schema import AfDPresence, BERLIN


# Offizielle Linkliste des Bundestags:
# https://www.bundestag.de/services/links/parlamente/parl_pde-244688
LAND_PARLIAMENT_HOSTS = frozenset({
    "landtag-bw.de", "bayern.landtag.de", "parlament-berlin.de", "landtag.brandenburg.de",
    "bremische-buergerschaft.de", "hamburgische-buergerschaft.de", "hessischer-landtag.de",
    "landtag-mv.de", "landtag-niedersachsen.de", "landtag.nrw.de", "landtag.rlp.de",
    "landtag-saar.de", "landtag.sachsen-anhalt.de", "landtag.sachsen.de", "landtag.ltsh.de",
    "thueringer-landtag.de",
})


def editorial_profile():
    return {
        "id": "zeitkante_afd",
        "channel": "Zeitkante",
        "focus": "AfD",
        "official_party_account": False,
        "presence_requirement": "Eine AfD-Person ist im ausgewählten Originalausschnitt hörbar oder sichtbar beteiligt. Eine Erwähnung genügt nicht.",
        "context_requirement": "Relevante Gegenpositionen, Wortlaut und tatsächlichen Verfahrensstand im Kontext erhalten.",
        "scope": "Redaktionelle Einordnung, keine Änderung von Messdaten, Quellenrechten oder Veröffentlichungsfreigaben.",
    }


def _url(value):
    try:
        p = urlsplit(str(value))
        if (p.scheme == "https" and p.hostname and not p.username and not p.password
                and p.port in (None, 443) and p.path not in ("", "/")):
            return p
    except ValueError:
        pass
    return None


def _official(url):
    p = _url(url)
    if p is None:
        return False
    host = p.hostname.removeprefix("www.")
    if host == "bundestag.de":
        return (p.path.startswith(("/abgeordnete/biografien/", "/dokumente/textarchiv/"))
                or (p.path == "/mediathek/video" and len(parse_qs(p.query).get("videoid", [])) == 1
                    and parse_qs(p.query)["videoid"][0].isdigit()))
    if host == "dserver.bundestag.de":
        return re.fullmatch(r"/btp/\d+/\d+\.pdf", p.path) is not None
    if host in LAND_PARLIAMENT_HOSTS or host in {"bundesrat.de", "afd.de", "afdbundestag.de"}:
        # Restrict to exact publisher domains and specific resource links.
        return p.path.strip("/").count("/") >= 1 and not p.query
    return False


def _name(value):
    if not isinstance(value, str):
        return ""
    value = normalize("NFKC", value).casefold()
    value = re.sub(r"\([^)]*\)|\[[^]]*\]", "", value)
    value = re.sub(r"\b(?:dr|prof|md[bpl])\.?(?=\W|$)", "", value)
    return " ".join(re.findall(r"[^\W_]+", value))


def afd_presence_check(idea):
    """Assess explicit editorial evidence only; never fetch URLs or infer affiliation."""
    def result(status, reason, **data):
        return {"status": status, "reason": reason, **data}

    raw = idea.get("afd_presence")
    if raw is None:
        return result("missing", "Eine hörbar oder sichtbar beteiligte AfD-Person mit amtlichem oder offiziellem Beleg dokumentieren. Erwähnungen reichen nicht.")
    try:
        ev = AfDPresence.model_validate(raw)
    except ValidationError:
        return result("unusable", "Die erfasste Beteiligung enthält keinen vollständigen, eindeutig zugeordneten Beleg.")
    if not _official(ev.affiliation_url):
        return result("unusable", "Für die Parteizugehörigkeit einen konkreten HTTPS-Beleg einer offiziellen Parlaments- oder AfD-Quelle verwenden.")
    event = idea.get("event_at")
    if event:
        try:
            event_day = datetime.fromisoformat(event).astimezone(BERLIN).date()
        except (ValueError, TypeError):
            return result("unusable", "Der Zeitpunkt des Originalmaterials ist nicht zuverlässig zugeordnet.")
        if event_day != ev.affiliation_as_of:
            return result("unusable", "Der Beleg muss die Parteizugehörigkeit zum Datum des Originalmaterials dokumentieren.")
    if ev.affiliation_as_of > datetime.now(BERLIN).date():
        return result("unusable", "Das Belegdatum darf nicht in der Zukunft liegen.")
    segs = idea.get("source_segments") or []
    if not _url(idea.get("source_url")) or not 0 <= ev.segment_index < len(segs):
        return result("unusable", "Eine konkrete Originalquelle und einen darin erfassten Zeitabschnitt zuordnen.")
    seg = segs[ev.segment_index]
    try:
        a, b = seg["start_seconds"], seg["end_seconds"]
        if not (0 <= a < b <= 172800):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return result("unusable", "Der zugeordnete Zeitabschnitt ist nicht verwendbar.")
    name = _name(ev.name)
    if len(name.split()) < 2:
        return result("unusable", "Den Namen der beteiligten Person eindeutig und vollständig angeben.")
    if ev.role == "speaker" and (_name(seg.get("speaker")) != name or not str(seg.get("original_quote") or "").strip()):
        return result("unusable", "Sprechername und tatsächlicher Originalton fehlen im zugeordneten Abschnitt oder passen nicht zusammen.")
    return result("documented", "Beteiligung und Parteizugehörigkeit sind redaktionell hinterlegt; kein automatischer Abruf oder Freigabenachweis.",
                  evidence={**ev.model_dump(mode="json"), "source_url": idea["source_url"],
                            "start_seconds": a, "end_seconds": b})
