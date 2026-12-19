"""Client operations with a fake private home and an entirely in-process API."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zeitkante_production as cli


class Operations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.config = self.home / ".config/zeitkante-studio"
        self.config.mkdir(mode=0o700, parents=True)
        self.tokens = {"read": "synthetic-read-" * 3, "write": "synthetic-write-" * 3}
        for role, value in self.tokens.items():
            f = self.config / (role + ".token")
            f.write_text(value + "\n")
            f.chmod(0o600)
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {"ZEITKANTE_STUDIO_TOKEN": "unrelated-synthetic-value"}))
        os.environ.pop("ZEITKANTE_STUDIO_URL", None)
        self.enterContext(patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("No network")))
        self.enterContext(patch.object(cli.Studio, "call", autospec=True, side_effect=self.call))
        self.calls = []
        self.policy = "not_blocked"
        self.mode = "live"
        self.production = {}
        self.report = {"measurements": [{
            "platform":"youtube", "channel_id":"UCsynthetic", "video_id":"TestClip001",
            "metric":"views", "unit":"count", "value":0, "source":"youtube_studio",
            "fetched_at":"2024-01-03T11:00:00Z", "as_of":None, "definition":"Test",
        }]}

    def call(self, studio, path, params=None, payload=None):
        self.assertEqual(studio.base, cli.STUDIO_URL)
        self.assertEqual(studio.token, self.tokens["write" if payload is not None else "read"])
        self.calls.append((path, params, payload))
        if path == "/health":
            return {"status":"ok", "database":"ok", "data_mode":self.mode, "version":"0.0.0"}
        if path == "/coverage":
            return {p:{"unattributed_import_policy":self.policy,
                       "sources":{p+"_studio":{"import_policy":self.policy}}} for p in cli.PLATFORMS}
        if path == "/measurement-jobs":
            return {"items":[{"platform":"tiktok"}, {"platform":"youtube"}]}
        if path == "/videos/45":
            return {"video":{"id":45, "platform":"youtube", "channel_id":"UCsynthetic",
                             "video_id":"TestClip001", "kind":"VIDEO"}}
        if path == "/videos/45/publication-evidence":
            return {"stored":True}
        if path.startswith("/productions/") and not payload:
            return self.production
        if path == "/editorial/openrouter-status":
            return {"enabled": False, "configured": False}
        if path == "/editorial/openrouter-suggestions":
            return {"status": "suggested", "idea_id": payload["idea_id"], "suggestions": []}
        if path == "/briefing":
            return {"briefing_id":str(uuid4())}
        if path in ("/editorial/drafts", "/publications", "/measurements") or path.endswith("/checks"):
            return {"stored":True}
        self.fail("Unexpected path")

    def private(self, name, data):
        target = self.home / name
        target.write_text(json.dumps(data))
        target.chmod(0o600)
        return str(target)

    def invoke(self, *args, output="result.json", code=0):
        dest = self.home / output if output else None
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            actual = cli.main(["--beagle", *args, *(["--output", str(dest)] if dest else [])])
        self.assertEqual(actual, code, stderr.getvalue())
        self.assertFalse(stdout.getvalue())
        for secret in self.tokens.values():
            self.assertNotIn(secret, stderr.getvalue())
        if actual == 3:
            return None
        self.assertFalse(stderr.getvalue())
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
        return json.loads(dest.read_text())

    def test_editorial_ai_requires_confirmed_public_source_and_write_credential(self):
        idea = str(uuid4())
        self.assertEqual(self.invoke("ai-status"), {"enabled": False, "configured": False})
        self.invoke("suggest-opening", "--idea-id", idea, output="suggestion.json", code=3)
        self.invoke("suggest-opening", "--idea-id", "invalid", "--confirm-public-source", output="suggestion.json", code=3)
        self.assertEqual(self.calls, [("/editorial/openrouter-status", None, None)])
        args = ("suggest-opening", "--idea-id", idea, "--confirm-public-source")
        result = self.invoke(*args, output="suggestion.json")
        self.assertEqual(result["idea_id"], idea)
        self.assertEqual(self.calls[-1], ("/editorial/openrouter-suggestions", None,
            {"idea_id":idea,"confirm_public_source":True}))
        self.invoke(*args, output="suggestion.json", code=3)
        self.assertEqual(len(self.calls), 2)

    def test_status_uses_only_read_access_and_protects_output(self):
        (self.config / "write.token").unlink()
        result = self.invoke("status", "--platform", "youtube")
        self.assertEqual([x[0] for x in self.calls], ["/health", "/coverage", "/measurement-jobs"])
        self.assertEqual(result["jobs"], [{"platform":"youtube"}])
        self.invoke("status", code=3)
        self.invoke("status", output=None, code=3)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(json.loads((self.home / "result.json").read_text()), result)

    def test_origin_and_token_file_validation(self):
        self.invoke("--base-url", "https://example.test/api/v1", "status", code=3)
        self.invoke("--allow-local-http", "status", code=3)
        with patch.dict(os.environ, {"ZEITKANTE_STUDIO_URL":"https://example.test/api/v1"}):
            self.invoke("status", code=3)
        token = self.config / "read.token"
        token.chmod(0o644)
        self.invoke("status", code=3)
        token.chmod(0o600)
        self.config.chmod(0o755)
        self.invoke("status", code=3)
        self.config.chmod(0o700)
        with patch.object(os, "geteuid", return_value=os.geteuid()+1):
            with self.assertRaises(cli.OperationError):
                cli.beagle_token(False)
        other = self.home / "other"
        os.link(token, other)
        self.invoke("status", code=3)
        token.unlink()
        token.symlink_to(other)
        self.invoke("status", code=3)
        self.assertFalse(self.calls)

    def test_no_inherited_media_credentials(self):
        def probe(*unused):
            script = ("import os; assert not set(os.environ).intersection("
                      "['ZEITKANTE_STUDIO_TOKEN', 'STUDIO_READ_TOKEN', 'STUDIO_WRITE_TOKEN', 'STUDIO_ADMIN_PASSWORD'])")
            subprocess.run([sys.executable, "-I", "-B", "-c", script], check=True)
            return {"status":"open", "checks":[]}
        with patch.dict(os.environ, {"STUDIO_READ_TOKEN":"fake", "STUDIO_WRITE_TOKEN":"fake",
                                     "STUDIO_ADMIN_PASSWORD":"fake"}), patch.object(cli, "check_file", probe):
            self.invoke("preflight", "--file", "synthetic.mp4", "--format", "video", "--platform", "tiktok", code=2)
        self.assertFalse(self.calls)

    def test_id_briefing_and_variants(self):
        key = str(uuid4())
        self.invoke("briefing", "--platform", "youtube", "--idea-id", key)
        self.assertEqual(self.calls[-1][1]["idea_id"], key)
        self.invoke("briefing", "--platform", "tiktok", "--archive-id", "45", output="archive.json")
        self.assertEqual(self.calls[-1][1]["archive_id"], 45)
        data = {"briefing_id":key, "selected":"originalton", "variants":[]}
        self.invoke("save-variants", "--input", self.private("variants.json", data), output="draft.json")
        self.assertEqual(self.calls[-1], ("/editorial/drafts", None, data))

    def test_measurement_preview_confirmation_and_changed_input(self):
        combined = {**self.report, "videos":[{"title":"Local archive metadata"}]}
        path = self.private("report.json", combined)
        command = ["import-measurements", "--input", path]
        result = self.invoke(*command, output="plan.json")
        self.assertEqual(result["mode"], "preview")
        self.assertEqual(result["ignored_archive_rows"], 1)
        self.assertEqual((result["unknown_values"], result["unknown_as_of"]), (0, 1))
        confirm = [*command, "--confirm", str(self.home / "plan.json")]
        self.report["measurements"][0]["value"] = None
        self.private("report.json", combined)
        self.invoke(*confirm, code=3)
        self.report["measurements"][0]["value"] = 0
        self.private("report.json", combined)
        self.policy = "blocked"
        self.invoke(*confirm, code=3)
        self.policy = "not_blocked"
        self.mode = "test"
        self.invoke(*confirm, code=3)
        self.mode = "live"
        self.assertFalse(any(c[2] for c in self.calls))
        self.assertEqual(self.invoke(*confirm)["mode"], "submitted")
        self.assertEqual(self.calls[-1], ("/measurements", None, self.report))

    def test_unknown_measurement_time_and_bad_input(self):
        for extras in ({"age_hours": 1}, {"unit": ""}, {"as_of":"2024-01-03T12:00:00Z"},
                       {"unexpected":"fake"}, {"value":True}):
            row = {**self.report["measurements"][0], **extras}
            name = self.private("report.json", {"measurements":[row]})
            self.invoke("import-measurements", "--input", name, code=3)
        self.assertFalse(self.calls)

    def test_upload_note_never_links_and_checks_archive_identity(self):
        body = {"platform":"youtube", "channel_id":"UCsynthetic", "video_id":"TestClip001",
                "source":"youtube_studio", "original_filename":"Synthetic.mp4", "note":"Test",
                "published_at":"2024-01-03T11:00:00+01:00", "time_source":"youtube_feed",
                "checked_at":"2024-01-04T10:00:00Z"}
        path = self.private("observation.json", body)
        command = ["note-upload", "--archive-id", "45", "--input", path]
        preview = self.invoke(*command, output="preview.json")
        self.assertIs(preview["creates_measurement_jobs"], False)
        self.assertFalse(any(c[2] for c in self.calls))
        confirmed = [*command, "--confirm", str(self.home / "preview.json")]
        self.private("observation.json", {**body,"channel_id":"wrong"})
        self.invoke(*confirmed, code=3)
        self.private("observation.json", {**body,"note":"changed"})
        self.invoke(*confirmed, code=3)
        self.private("observation.json", body)
        self.invoke(*confirmed)
        self.assertEqual([x for x in self.calls if x[2]], [("/videos/45/publication-evidence", None, body)])

    def test_upload_note_rejects_paths_and_unsupported_times(self):
        body = {"platform":"tiktok", "channel_id":"@studio_test", "video_id":"1000000000000000001",
                "source":"tiktok_studio", "checked_at":"2024-01-03T11:00:00Z", "note":"Test"}
        self.assertEqual(cli.upload_note_plan(1, body)["observation"], body)
        for update in ({"original_filename":"../test.mp4"}, {"original_filename":r"C:\Test.mp4"},
                       {"published_at":"2024-01-03T10:00:00Z"}, {"time_source":"youtube_feed"},
                       {"published_at":"2024-01-03T10:00:00Z", "time_source":"youtube_feed"},
                       {"source":"youtube_studio"}, {"checked_at":"2024-01-03T10:00:00"},
                       {"checked_at":"2024-01-03T10:00Z"}, {"note":"x" * 701}):
            with self.assertRaises(cli.OperationError):
                cli.upload_note_plan(1, {**body, **update})

    def link_data(self, platform="youtube"):
        export = self.home / "export.mp4"
        export.write_bytes(b"synthetic file hash fixture")
        checksum = hashlib.sha256(export.read_bytes()).hexdigest()
        pid = str(uuid4())
        youtube = platform == "youtube"
        key = "TestClip001" if youtube else "1000000000000000001"
        url = ("https://youtu.be/" if youtube else "https://www.tiktok.com/@studio_test/video/") + key
        shared = {"file_sha256":checksum, "platform":platform, "channel_id":"UCsynthetic" if youtube else "@studio_test",
                  "video_id":key, "url":url, "format":"video", "published_at":"2024-02-01T10:00:00Z"}
        self.metadata = {**shared, "production_id":pid, "duration_seconds":75, "title":"Test"}
        self.proof = {**shared, "kind":"upload_receipt", "receipt_id":"synthetic-record",
                      "verified_at":"2024-02-01T11:00:00Z"}
        names = ("portrait","bars","duration","black_start","audio_track","silent_start","outro_voice",
                 "framing","captions","sources","logo","outro_visual","source_audio")
        self.production = {"production":{"id":pid,"briefing":{"platform":platform,"format":"video"},
                                         "decisions":{"rights":"verified","context_flags":[]}},
                           "checks":[{"file_sha256":checksum, "status":"passed", "duration_seconds":75,
                                      "checks":[{"name":k,"status":"passed","message":"test"} for k in names]}]}
        return ["link-existing", "--metadata", self.private("metadata.json", self.metadata), "--file", str(export),
                "--evidence", self.private("proof.json", self.proof)]

    def test_no_matching_upload_receipt_or_file(self):
        args = self.link_data()
        self.invoke(*args[:3], code=3)
        self.invoke(*args[:-1], args[2], code=3)
        for key, value in (("kind","internal_test"), ("channel_id","other"), ("video_id","OtherClip01"),
                           ("file_sha256","f"*64), ("published_at","2024-01-01T11:00:00Z"), ("url","https://example.test/")):
            self.private("proof.json", {**self.proof, key:value})
            self.invoke(*args, code=3)
        self.private("proof.json", self.proof)
        (self.home / "export.mp4").write_bytes(b"modified")
        self.invoke(*args, code=3)
        self.assertFalse(self.calls)

    def test_link_preview_rechecks_file_rights_and_report(self):
        args = self.link_data()
        self.invoke(*args, output="preview.json")
        confirm = [*args, "--confirm", str(self.home / "preview.json")]
        check = self.production["checks"][0]
        check["status"] = "open"
        self.invoke(*confirm, code=3)
        check["status"] = "passed"
        self.production["production"]["decisions"]["rights"] = "not_granted"
        self.invoke(*confirm, code=3)
        self.production["production"]["decisions"]["rights"] = "pending"
        self.production["production"]["decisions"]["context_flags"] = [{"status":"offen","reason":"Wortlaut prüfen"}]
        self.invoke(*confirm, code=3)
        self.production["production"]["decisions"]["context_flags"] = []
        check["checks"][0]["message"] = "updated"
        self.invoke(*confirm, code=3)
        check["checks"][0]["message"] = "test"
        (self.home / "export.mp4").write_bytes(b"changed after preview")
        self.invoke(*confirm, code=3)
        self.assertFalse(any(c[2] for c in self.calls))

    def test_link_without_separate_rights_document(self):
        for decisions in ({}, {"rights":"pending"},
                          {"rights":"pending","context_flags":[{"status":"offen","reason":"Quellenrechte prüfen"}]}):
            with self.subTest(decisions=decisions):
                args = self.link_data()
                self.production["production"]["decisions"] = decisions
                name = f"rights-preview-{len(self.calls)}.json"
                self.invoke(*args, output=name)

    def test_preflight_sends_report_only_to_matching_production(self):
        self.link_data("youtube")
        pid = self.metadata["production_id"]
        report = {"file_sha256":self.metadata["file_sha256"], "status":"passed", "checks":[]}
        command = ["preflight", "--file", str(self.home / "export.mp4"), "--platform", "youtube",
                   "--production-id", pid]
        with patch.object(cli, "check_file", return_value=report):
            self.invoke(*command, "--format", "short", code=3)
            self.assertFalse(any(c[2] for c in self.calls))
            self.invoke(*command, "--format", "video")
        self.assertEqual(self.calls[-1], ("/productions/" + pid + "/checks", None, report))

    def test_link_two_platforms_transmits_only_metadata(self):
        for platform in ("youtube", "tiktok"):
            args = self.link_data(platform)
            name = platform + "-preview.json"
            preview = self.invoke(*args, output=name)
            self.assertEqual(preview["publication"], self.metadata)
            self.invoke(*args, "--confirm", str(self.home / name), output=platform+"-saved.json")
            self.assertEqual(self.calls[-1], ("/publications", None, self.metadata))
        self.assertEqual(sum(payload is not None for _, _, payload in self.calls), 2)


if __name__ == "__main__":
    unittest.main()
