"""Synthetic archive and HTTP responses only. No account, files or live network required."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.request import HTTPSHandler
from urllib.response import addinfourl

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare_previews as preview


KEY = "100000000001"
POST = f"https://www.tiktok.com/@zeitkante/video/{KEY}"
COVER = "https://p16-common-sign.tiktokcdn-eu.com/tos-test/cover.jpeg?test=1"
VIDEO = dict(platform="tiktok", channel_id="@zeitkante", video_id=KEY, kind="VIDEO")
JOB = ("tiktok-" + KEY, "VIDEO", COVER)


def report(*rows):
    columns = ["TKPO03", "TKPO22", "TKPO04"]
    return {"headers": [{"columns": columns, "rowCount": len(rows)}], "rows": rows}


def response(data, mime="text/html", status=200):
    headers = Message()
    headers["Content-Type"] = mime
    if status != 200:
        headers["Location"] = "https://wrong.invalid/cover"
    res = addinfourl(BytesIO(data), headers, POST, status)
    res.msg = "Test"
    return res


def page(key=KEY, author="zeitkante", url=COVER):
    item = {"id": key, "author": {"uniqueId": author}, "video": {"cover": url}}
    doc = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": item}}}}
    return response(b'<script type="application/json">' + json.dumps(doc).encode() + b"</script>")


class ArchiveMatch(unittest.TestCase):
    def test_video_photo_and_youtube(self):
        photo = dict(VIDEO, video_id="100000000002", kind="PHOTO")
        youtube = dict(platform="youtube", video_id="An_id-12345", kind="VIDEO",
                       attributes={"thumbnail": "https://wrong.invalid/ignored"})
        photo_cover = COVER.replace("p16-", "p19-")
        for path in ("photo", "video"):  # Metricool also supplies /video/ for confirmed photos.
            with self.subTest(path=path):
                link = f"https://tiktok.com/@zeitkante/{path}/{photo['video_id']}"
                data = report([POST, "VIDEO", COVER], [link, "PHOTO", photo_cover])
                self.assertEqual(list(preview.candidates([VIDEO, photo, youtube], data)), [
                    ("youtube-An_id-12345", "VIDEO", "https://i.ytimg.com/vi/An_id-12345/hqdefault.jpg"),
                    JOB, ("tiktok-100000000002", "PHOTO", photo_cover)])

    def test_no_unmatched_jobs_or_guessed_covers(self):
        data = report([POST, "VIDEO", ""], [POST.replace(KEY, "100000000003"), "VIDEO", COVER])
        invalid = dict(platform="youtube", video_id="../invalid!", kind="VIDEO")
        self.assertEqual(list(preview.candidates([VIDEO, invalid], data)), [])

    def test_ambiguous_archive_or_report(self):
        row = [POST, "VIDEO", COVER]
        data = report(row)
        data["headers"][0]["rowCount"] = 2
        for archive, table in (([VIDEO, VIDEO], report(row)), ([VIDEO], data),
                               ([VIDEO], report(row, [POST + "?ref=test", "VIDEO", COVER]))):
            with self.assertRaises(ValueError):
                list(preview.candidates(archive, table))

    def test_channel_type_and_post_link(self):
        for link in (POST.replace("https:", "http:"), POST.replace("zeitkante", "other"),
                     POST.replace(".com", ".com.wrong.invalid"), POST.replace("video", "photo"),
                     POST + "/extra", POST.replace(KEY, "123"), POST.replace("www.", "user@")):
            with self.subTest(link=link), self.assertRaises(ValueError):
                list(preview.candidates([VIDEO], report([link, "VIDEO", COVER])))
        for video, kind in ((dict(VIDEO, channel_id="@other"), "VIDEO"), (VIDEO, "PHOTO")):
            with self.assertRaises(ValueError):
                list(preview.candidates([video], report([POST, kind, COVER])))

    def test_cover_allowlist_for_report_and_public_page(self):
        for url in ("file:///tos-test/cover", "https://127.0.0.1/tos-test/cover",
                    COVER.replace("https:", "http:"), COVER.replace("p16-", "p20-"),
                    COVER.replace(".com", ".com.wrong.invalid"), COVER.replace(".com", ".com:8443"),
                    COVER.replace("p16-", "user@p16-"), COVER.replace("/tos-", "/other-"),
                    COVER + "#fragment", COVER + "\n"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    list(preview.candidates([VIDEO], report([POST, "VIDEO", url])))
                opener = Mock()
                opener.open.return_value = page(url=url)
                with self.assertRaises(ValueError):
                    preview.public_cover(opener, KEY)


@patch("socket.create_connection", side_effect=AssertionError("Network disabled"))
@patch.object(HTTPSHandler, "https_open")
class HttpChecks(unittest.TestCase):
    def test_refresh_only_for_confirmed_item(self, https, _network):
        for params in ({"author": "other"}, {"key": "100000000002"}):
            with self.subTest(**params):
                opener = Mock()
                opener.open.return_value = page(**params)
                with self.assertRaises(ValueError):
                    preview.public_cover(opener, KEY)
        refreshed = COVER.replace("cover.jpeg", "fresh.jpeg")
        https.side_effect = [page(url=refreshed), response(b"input", "image/jpeg")]
        target = Path("synthetic")
        with patch.object(preview.subprocess, "run") as run, \
                patch.object(preview.tempfile, "NamedTemporaryFile") as temporary, \
                patch.object(preview.os, "replace") as replace:
            run.return_value.stdout = b"\xff\xd8synthetic\xff\xd9"
            self.assertEqual(preview.fetch(JOB, target, refresh=True), ("VIDEO", "gespeichert"))
            tmp = temporary.return_value.__enter__.return_value
            tmp.write.assert_called_once_with(run.return_value.stdout)
            replace.assert_called_once_with(tmp.name, target / (JOB[0] + ".jpg"))
        requests = [call.args[0] for call in https.call_args_list]
        self.assertEqual([request.full_url for request in requests], [POST, refreshed])
        for request in requests:
            headers = {name.lower() for name, _ in request.header_items()}
            self.assertFalse(headers & {"authorization", "cookie", "proxy-authorization"})

    def test_redirect_never_followed_for_page_or_image(self, https, _network):
        for refresh in (True, False):
            for status in (301, 302, 307, 308):
                with self.subTest(refresh=refresh, status=status):
                    https.reset_mock()
                    https.return_value = response(b"", status=status)
                    result = preview.fetch(JOB, Path("synthetic"), refresh=refresh)
                    self.assertEqual(result, ("VIDEO", str(status)))
                    https.assert_called_once()

    def test_reject_empty_oversized_or_non_image_body(self, https, _network):
        with patch.object(preview, "LIMIT", 10), patch.object(preview.subprocess, "run") as run:
            for body, mime in ((b"", "image/png"), (b"x" * 11, "image/jpeg"), (b"html", "text/html")):
                https.return_value = response(body, mime)
                self.assertEqual(preview.fetch(JOB, Path("synthetic")), ("VIDEO", "abgelehnt"))
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
