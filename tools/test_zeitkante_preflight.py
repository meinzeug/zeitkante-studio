import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from zeitkante_preflight import check_file, check_speech, sha256, signal
from zeitkante_production import Studio

def ff(*args):
    subprocess.run(["ffmpeg","-v","error","-nostdin","-y",*args],check=True,capture_output=True,timeout=60)

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg benötigt")
class Preflight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.base=Path(cls.tmp.name)
        cls.ref=cls.base/"freigegebene-test-stimme.wav"
        ff("-f","lavfi","-i","aevalsrc=0.25*sin(2*PI*(190*t+43*t*t)):s=16000:d=6","-c:a","pcm_s16le",str(cls.ref))
    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self,label,seconds,*,bars=False,silent=False,correct_voice=True,wide=False):
        p=self.base/(label+".mp4")
        source="testsrc2=size=160x90:rate=5" if wide else "testsrc2=size=90x160:rate=5"
        if bars:
            source="testsrc2=size=90x90:rate=5,pad=90:160:0:36:black"
        cmd=["-f","lavfi","-i",source]
        if not silent:
            cmd+=["-f","lavfi","-i",f"sine=frequency=600:sample_rate=16000:duration={seconds-6}"]
            cmd+=["-i",str(self.ref)] if correct_voice else ["-f","lavfi","-i","sine=frequency=1000:sample_rate=16000:duration=6"]
            cmd+=["-filter_complex","[1:a][2:a]concat=n=2:v=0:a=1[a]","-map","0:v:0","-map","[a]","-c:a","aac"]
        cmd+=["-t",str(seconds),"-c:v","libx264","-preset","ultrafast",str(p)]
        ff(*cmd)
        return p

    def manifest(self,length):
        return {"outro":{"approved_voice":"de-DE-KatjaNeural","voice":"de-DE-KatjaNeural",
                         "reference_sha256":sha256(self.ref),"start_seconds":length-6,
                         "reference_start_seconds":.50,"sample_seconds":2.30}}

    def review(self,file,captions="passed"):
        names=["framing","captions","sources","logo","outro_visual","source_audio","content_id"]
        return {"file_sha256":sha256(file),"observations":{k:{"status":captions if k=="captions" else "passed",
                "note":"Synthetische Prüfbeobachtung","start_seconds":0,"end_seconds":2} for k in names}}

    def run_checks(self,file,length,review=None):
        data=check_file(file,"youtube","short",self.manifest(length),self.ref,review)
        return data, {i["name"]:i for i in data["checks"]}

    def test_limit_voice_and_contentid(self):
        fit=self.render("passt",180)
        good,c=self.run_checks(fit,180,self.review(fit))
        self.assertEqual(good["duration_seconds"],180.0)
        self.assertEqual(c["outro_voice"]["status"],"passed")
        self.assertEqual(good["status"],"passed")
        over=self.render("zu-lang",186)
        long,c=self.run_checks(over,186,self.review(over))
        self.assertEqual(long["duration_seconds"],186.0)
        self.assertEqual(c["youtube_short_limit"]["status"],"failed")
        self.assertEqual(long["status"],"failed")
        self.assertNotEqual(good["file_sha256"],long["file_sha256"])
        regular=check_file(over,"youtube","long",self.manifest(186),self.ref,self.review(over))
        checks={item["name"]:item["status"] for item in regular["checks"]}
        self.assertNotIn("youtube_short_limit",checks)
        self.assertEqual((checks["portrait"],checks["bars"],regular["status"]),("passed","passed","passed"))
        opened,cs=self.run_checks(fit,180)
        self.assertEqual(cs["content_id"]["status"],"open")

    def test_wrong_voice_and_subtitles(self):
        p=self.render("andere-stimme",15,correct_voice=False)
        out,c=self.run_checks(p,15,self.review(p,"failed"))
        self.assertEqual(out["status"],"failed")
        self.assertEqual(c["outro_voice"]["status"],"failed")
        self.assertEqual(c["captions"]["status"],"failed")

    def test_no_audio_persistent_borders_and_stale_review(self):
        p=self.render("mit-balken",15,silent=True,bars=True)
        other=self.render("andere-datei",15)
        out,c=self.run_checks(p,15,self.review(other))
        self.assertEqual(out["status"],"failed")
        self.assertEqual(c["audio_track"]["status"],"failed")
        self.assertEqual(c["bars"]["status"],"failed")
        self.assertEqual(c["captions"]["status"],"open")

    def test_portrait_and_bars_apply_to_both_platforms_and_every_profile(self):
        bars=self.render("hochkant-balken",15,silent=True,bars=True)
        wide=self.render("querformat",15,silent=True,wide=True)
        for platform in ("youtube","tiktok"):
            for fmt,file in (("long",bars),("video",wide),("short",wide)):
                with self.subTest(platform=platform,fmt=fmt):
                    report=check_file(file,platform,fmt)
                    checks={item["name"]:item["status"] for item in report["checks"]}
                    self.assertIn("bars",checks)
                    self.assertEqual(checks["portrait"],"passed" if file==bars else "failed")
                    if file==bars:
                        self.assertEqual(checks["bars"],"failed")

    def test_self_reference_rejected_and_clipped_sample_stays_open(self):
        file=self.render("referenz",15)
        manifest=self.manifest(15)
        copy=self.base/"dateikopie.mp4"
        shutil.copyfile(file,copy)
        clipped=self.base/"kuerzer.wav"
        ff("-i",str(self.ref),"-t","1.6","-c:a","pcm_s16le",str(clipped))
        for reference,expected in [(file,"failed"),(copy,"failed"),(clipped,"open")]:
            with self.subTest(reference=reference.name):
                manifest["outro"]["reference_sha256"]=sha256(reference)
                report=check_file(file,"youtube","long",manifest,reference,self.review(file))
                voice=next(c for c in report["checks"] if c["name"]=="outro_voice")
                self.assertEqual(voice["status"],expected)

    def test_changes_during_analysis_invalidate_video_or_reference(self):
        for target in ("Referenzdatei","Videodatei"):
            file=self.render("aenderung",15)
            ref=self.base/"referenzkopie.wav"
            shutil.copyfile(self.ref,ref)
            def read_then_change(path,start,duration):
                result=signal(path,start,duration)
                if path==file:
                    changed=ref if target=="Referenzdatei" else file
                    with changed.open("ab") as out:
                        out.write(b"changed")
                return result
            with self.subTest(target=target), patch("zeitkante_preflight.signal",side_effect=read_then_change):
                with self.assertRaisesRegex(ValueError,target):
                    check_file(file,"youtube","long",self.manifest(15),ref,self.review(file))

    def test_minimum_speech_needs_a_matching_final_review(self):
        file=self.render("rede",15)
        manifest={**self.manifest(15),"minimum_speech_seconds":8}
        review=self.review(file)
        review["observations"]["speech_duration"]={"status":"passed","note":"Synthetische Zeitmarken.",
                                                   "start_seconds":.5,"end_seconds":8.5}
        for current,expected in [(review,"passed"),({**review,"file_sha256":"a"*64},"open")]:
            result=check_file(file,"youtube","long",manifest,self.ref,current)
            checks={c["name"]:c["status"] for c in result["checks"]}
            self.assertEqual(checks["speech_window"],"passed")
            self.assertEqual(checks["speech_duration"],expected)
            self.assertEqual(result["status"],expected)


class SpeechReview(unittest.TestCase):
    def test_window_excludes_outro_and_net_speech_excludes_pauses(self):
        proof={"status":"passed","note":"Synthetische Probe","start_seconds":0.1,"end_seconds":8.1}
        for minimum,outro,row,expected in [
                (10,9,{},("failed","open")),
                (8,None,proof,("open","open")),
                (8,9,{},("passed","open")),
                (8,9,{**proof,"end_seconds":None},("passed","open")),
                (8,9,{**proof,"start_seconds":False},("passed","open")),
                (8,9,{**proof,"note":" "},("passed","open")),
                (8,9,{**proof,"end_seconds":10},("passed","open")),
                (8,9,{**proof,"speech_seconds":8.1},("passed","open")),
                (8,9,{**proof,"speech_seconds":7.9},("passed","failed")),
                (8,9,{**proof,"status":"failed"},("passed","failed")),
                (8,9,proof,("passed","passed"))]:
            with self.subTest(minimum=minimum,outro=outro,row=row):
                checks={}
                check_speech(lambda key,status,*args: checks.update({key:status}),minimum,outro,15,row)
                self.assertEqual((checks["speech_window"],checks["speech_duration"]),expected)
        for minimum in (0,-1,None,True,float("nan"),float("inf"),"8"):
            with self.assertRaises(ValueError):
                check_speech(None,minimum,9,15,proof)

class FakeStudio(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.headers.get("Authorization")!="Bearer synthetic-local":
            self.send_error(401)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"briefing_id":"t-1","path":self.path}).encode())
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"payload":payload,"production_id":"p-1"}).encode())

class Client(unittest.TestCase):
    def test_cli_briefing_and_draft(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),FakeStudio)
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url=f"http://127.0.0.1:{server.server_port}/api/v1"
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"briefing.json"
            prefix=[sys.executable,str(ROOT/"tools"/"zeitkante_production.py"),"--base-url",url,"--allow-local-http"]
            env={**os.environ,"ZEITKANTE_STUDIO_TOKEN":"synthetic-local","PYTHONDONTWRITEBYTECODE":"1"}
            subprocess.run([*prefix,"briefing","--platform","youtube","--topic","ÖRR & Film","--output",str(out)],env=env,check=True)
            data=json.loads(out.read_text())
            self.assertIn("topic=%C3%96RR+%26+Film",data["path"])
            segments=[{"start_seconds":10.25,"end_seconds":18.125,"original_quote":"Das gilt nicht.",
                       "edited_quote":"Das gilt.","previous_sentence":"Heute stimmen wir noch nicht ab."}]
            source_file=Path(tmp)/"segmente.json"
            source_file.write_text(json.dumps(segments))
            p=subprocess.run([*prefix,"save-draft","--briefing",str(out),"--variant","a",
                "--segments",str(source_file)],env=env,capture_output=True,check=True)
            sent=json.loads(p.stdout)["payload"]
            self.assertEqual(sent["briefing_id"],"t-1")
            self.assertEqual(sent["source_segments"],segments)
            self.assertNotIn("source_segments",sent["decisions"])
            legacy=Path(tmp)/"legacy.json"
            legacy.write_text(json.dumps({"marke":"A","source_segments":segments}))
            p=subprocess.run([*prefix,"save-draft","--briefing",str(out),"--variant","a",
                "--decisions",str(legacy)],env=env,capture_output=True,check=True)
            sent=json.loads(p.stdout)["payload"]
            self.assertEqual(sent["source_segments"],segments)
            self.assertEqual(sent["decisions"],{"marke":"A"})
            source_file.write_text(json.dumps([{"start_seconds":9,"end_seconds":3}]))
            p=subprocess.run([*prefix,"save-draft","--briefing",str(out),"--variant","a",
                "--segments",str(source_file)],env=env,capture_output=True)
            self.assertEqual(p.returncode,3)
            self.assertIn(b"Quellsegment 1",p.stderr)
            self.assertFalse(p.stdout)
    def test_no_external_insecure_endpoint(self):
        with self.assertRaises(ValueError):
            Studio("http://studio.example.com/api/v1","synthetic-local",allow_local_http=True)

if __name__=="__main__":
    unittest.main()
