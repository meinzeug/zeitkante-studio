"""Offline administration tool. Never expose the signed input report to the web app."""
import argparse
from collections import Counter
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

CDNS = {"p16-common-sign.tiktokcdn-eu.com", "p19-common-sign.tiktokcdn-eu.com"}
LIMIT = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def candidates(videos, report):
    """Match only known archive identities. Never load an URL from a video attribute."""
    known = {(v["platform"], v["video_id"]): v for v in videos}
    if len(known) != len(videos):
        raise ValueError("Mehrdeutige Plattform-ID.")
    for (platform, key), v in known.items():
        if platform == "youtube" and v["kind"] == "VIDEO" and re.fullmatch(r"[a-zA-Z0-9_-]{11}", key):
            yield ("youtube-" + key, "VIDEO", f"https://i.ytimg.com/vi/{key}/hqdefault.jpg")
    if not report:
        return
    header, = report["headers"]
    columns = header["columns"]
    if len(set(columns)) != len(columns) or len(report["rows"]) != header["rowCount"]:
        raise ValueError("Ungültige Tabelle.")
    seen = set()
    for data in report["rows"]:
        row = dict(zip(columns, data, strict=True))
        link = urlsplit(row["TKPO03"])
        match = re.fullmatch(r"/@(zeitkante)/(video|photo)/([0-9]{12,25})/?", link.path)
        if link.scheme != "https" or link.netloc not in {"www.tiktok.com", "tiktok.com"} or not match:
            raise ValueError("Unerwartete Herkunft.")
        key = match[3]
        if key in seen:
            raise ValueError("Doppelte Medien-ID.")
        seen.add(key)
        v = known.get(("tiktok", key))
        if not v:
            continue
        if (v["channel_id"] != "@" + match[1] or row["TKPO22"] != v["kind"]
                or (v["kind"] == "VIDEO" and match[2] != "video")):
            raise ValueError("Kanal oder Medientyp weicht ab.")
        url = row["TKPO04"]
        if not url:
            continue
        if not permitted(url):
            raise ValueError("Cover außerhalb der erlaubten Quelle.")
        yield ("tiktok-" + key, v["kind"], url)


def public_cover(opener, key):
    # Metricool can still return expired cover signatures. The original
    # public post must explicitly confirm both the owner and the video ID.
    url = "https://www.tiktok.com/@zeitkante/video/" + key
    with opener.open(Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ZeitkanteStudio/0.2)"}), timeout=12) as res:
        if res.headers.get_content_type() != "text/html":
            raise ValueError
        page = res.read(LIMIT)
    for data in re.findall(rb'<script[^>]+type="application/json"[^>]*>(.*?)</script>', page, re.S):
        doc = json.loads(data)
        if not isinstance(doc, dict):
            continue
        detail = doc.get("__DEFAULT_SCOPE__", {}).get("webapp.video-detail", {})
        item = detail.get("itemInfo", {}).get("itemStruct", {})
        if item.get("id") == key and item.get("author", {}).get("uniqueId") == "zeitkante":
            url = item.get("video", {}).get("cover")
            if url and permitted(url):
                return url
    raise ValueError


def permitted(url):
    cover = urlsplit(url)
    return (cover.scheme == "https" and cover.netloc in CDNS and
            cover.path.startswith("/tos-") and not cover.fragment and url.isascii()
            and all(32 < ord(c) < 127 for c in url))


def fetch(item, target, refresh=False):
    name, kind, url = item
    youtube = re.fullmatch(r"youtube-([a-zA-Z0-9_-]{11})", name)
    try:
        if youtube:
            if kind != "VIDEO" or url != f"https://i.ytimg.com/vi/{youtube[1]}/hqdefault.jpg":
                raise ValueError
        elif (kind not in ("VIDEO", "PHOTO") or not re.fullmatch(r"tiktok-[0-9]{12,25}", name)
              or not permitted(url)):
            raise ValueError
        # No proxy credentials, cookies, Authorization header or redirects.
        opener = build_opener(ProxyHandler({}), NoRedirect())
        if refresh and name.startswith("tiktok-") and kind == "VIDEO":
            url = public_cover(opener, name.removeprefix("tiktok-"))
        with opener.open(Request(url, headers={"Accept": "image/webp,image/jpeg,image/png"}), timeout=12) as res:
            fmt = {"image/jpeg": "mjpeg", "image/png": "png", "image/webp": "webp"}.get(res.headers.get_content_type())
            raw = res.read(LIMIT + 1)
        if not fmt or not raw or len(raw) > LIMIT:
            return kind, "abgelehnt"
        out = subprocess.run([
            "ffmpeg", "-nostdin", "-loglevel", "error", "-max_alloc", "64000000",
            "-protocol_whitelist", "pipe", "-threads", "1", "-f", "image2pipe", "-c:v", fmt, "-i", "pipe:0",
            "-map_metadata", "-1", "-frames:v", "1", "-vf",
            "scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-threads", "1", "-q:v", "3", "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1"
        ], input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True).stdout
        if not (out.startswith(b"\xff\xd8") and out.endswith(b"\xff\xd9") and len(out) <= LIMIT // 2):
            return kind, "defekt"
        with tempfile.NamedTemporaryFile(dir=target, delete=False) as tmp:
            tmp.write(out)
        os.replace(tmp.name, target / (name + ".jpg"))
        return kind, "gespeichert"
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        # Errors may contain a signed URL, never print the exception.
        return kind, str(getattr(error, "code", "nicht verfügbar"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--metricool", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--refresh-tiktok", action="store_true",
                        help="Abgelaufene Video-Cover vom öffentlichen Original übernehmen")
    args = parser.parse_args()
    os.umask(0o077)
    args.output.mkdir(mode=0o700, exist_ok=True)
    if args.output.is_symlink() or args.output.stat().st_mode & 0o077:
        raise SystemExit("Privates Zielverzeichnis erforderlich.")
    try:
        archive = json.loads(args.archive.read_text())
        report = json.loads(args.metricool.read_text()) if args.metricool else None
        jobs = list(candidates(archive.get("videos", archive.get("items")), report))
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        raise SystemExit("Archiv oder Cover-Tabelle abgelehnt.") from None
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        counts = Counter(pool.map(lambda job: fetch(job, args.output, args.refresh_tiktok), jobs))
    for (kind, status), count in sorted(counts.items()):
        print(kind, status, count)
    if any(status != "gespeichert" for _, status in counts):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
