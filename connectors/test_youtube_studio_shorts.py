from copy import deepcopy
import unittest
from youtube_studio_shorts import normalize

CHANNEL="UC"+"9"*22
AT="2026-12-19T13:59:00+01:00"
DETAIL_AT="2026-12-19T14:00:00+01:00"
ID="aBc00000001"

def fixture():
    return {"channel":CHANNEL,"rows":[["18.12.2026","1:20",ID,"Beispiel", "1.510"],
                                    ["17.12.2026","0:33","xyz00000000","Weitere Probe",0]]}

class YouTubeStudioAdapterTests(unittest.TestCase):
    def test_date_only_and_exact_views(self):
        ans=normalize(fixture(),CHANNEL,AT)
        self.assertIsNone(ans["videos"][0]["published_at"])
        self.assertEqual(ans["videos"][0]["published_on"],"2026-12-18")
        self.assertEqual(ans["videos"][0]["published_at_precision"],"date")
        self.assertEqual(ans["videos"][0]["duration_seconds"],80)
        self.assertEqual([x["value"] for x in ans["measurements"]],[1510,0])
        self.assertTrue(all(x["as_of"] is None for x in ans["measurements"]))
    def test_views_are_not_engaged_views_or_completion(self):
        v=fixture()
        v["details"]={ID:{"reported_views":1889,"engaged_views":839,
                          "shorts_feed_reported_watch_share_percent":52.7,
                          "retention_curve":None}}
        ans=normalize(v,CHANNEL,AT,DETAIL_AT)
        obs={r["metric"]:r for r in ans["measurements"] if r["video_id"]==ID}
        self.assertEqual({k:r["value"] for k,r in obs.items()},
                         {"views":1889,"engaged_views":839,"shorts_feed_reported_watch_share":52.7})
        self.assertTrue(all(x["fetched_at"]==DETAIL_AT for x in obs.values()))
        self.assertNotIn("completion_rate",obs)
    def test_bad_rows_do_not_get_imported(self):
        for v in ("1,5 k","1.50","unbekannt"):
            x=fixture();x["rows"][0][-1]=v
            with self.assertRaises(ValueError):normalize(x,CHANNEL,AT)
        x=fixture();x["rows"].append(deepcopy(x["rows"][0]))
        with self.assertRaises(ValueError):normalize(x,CHANNEL,AT)
        x=fixture();x["details"]={ID:{"average_watch_seconds":float("nan")}}
        with self.assertRaises(ValueError):normalize(x,CHANNEL,AT,DETAIL_AT)
        with self.assertRaises(ValueError):normalize(fixture(),"UC"+"7"*22,AT)

if __name__=="__main__":
    unittest.main()
