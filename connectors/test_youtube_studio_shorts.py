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

    def test_explicit_report_fields_are_distinct(self):
        data = fixture()
        data["visibility"] = {row[2]:"public" for row in data["rows"]}
        data["keep_list_views"] = True
        data["details"] = {ID: {
            "reported_views":1520, "engaged_views":751, "shown_in_feed":1900,
            "stayed_to_watch_percent":50.1, "shorts_feed_reported_swipe_percent":49.9,
            "traffic_shorts_feed_percent":93, "subscribers_gained":0, "subscribers_net_display":-1,
            "average_viewed_percentage":112.7, "average_watch_seconds":90.16,
            "retention_curve":[{"position_seconds":0, "percent":109}, {"position_seconds":4.5, "percent":75}],
            "as_of":AT, "fetched_at":DETAIL_AT,
        }}
        result = normalize(data, CHANNEL, AT)
        measured = [row for row in result["measurements"] if row["video_id"] == ID]
        views = [row for row in measured if row["metric"] == "views"]
        self.assertEqual([(r["value"], r["as_of"], r["fetched_at"]) for r in views],
                         [(1510,None,AT),(1520,AT,DETAIL_AT)])
        self.assertNotEqual(views[0]["method"], views[1]["method"])
        curve = [row for row in measured if row["metric"] == "retention_curve"]
        self.assertEqual([(r["position_seconds"], r["value"]) for r in curve], [(0,109),(4.5,75)])
        values = {row["metric"]:row["value"] for row in measured}
        self.assertEqual(values["subscribers_gained"], 0)
        self.assertEqual(values["net_subscribers"], -1)
        self.assertEqual(values["stayed_to_watch"], 50.1)
        self.assertEqual(values["engaged_views"], 751)
        self.assertEqual(values["shown_in_feed"], 1900)
        self.assertNotIn("completion_rate", values)
        self.assertTrue(all("age_hours" not in row and row["scope"] == "video" for row in measured))

    def test_null_detail_does_not_hide_a_list_observation(self):
        data = fixture()
        data["details"] = {ID: {"reported_views":None, "subscribers_net_display":3}}
        rows = normalize(data, CHANNEL, AT, DETAIL_AT)["measurements"]
        self.assertEqual([r["metric"] for r in rows], ["views", "net_subscribers", "views"])
        self.assertEqual(rows[0]["fetched_at"], AT)
        self.assertTrue(all(r["as_of"] is None for r in rows))

    def test_empty_ambiguous_mismatched_and_overlong_rows(self):
        for bad in [{"rows":[]}, {"rows":None}, {"visibility":{}}, {"visibility":{ID:"private"}},
                    {"details":{"abc00000001":{}}}, {"keep_list_views":"false"}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize({**fixture(), **bad}, CHANNEL, AT, DETAIL_AT)
        for column, value in [(1,"3:01"),(1,"0:00"),(4,1.234),(4,True),(4,2**53),(4,"3,1 Tsd.")]:
            data = fixture()
            data["rows"][0][column] = value
            with self.subTest(column=column,value=value), self.assertRaises(ValueError):
                normalize(data, CHANNEL, AT)
        data = fixture()
        data["rows"][0][1] = "3:00"
        self.assertEqual(normalize(data, CHANNEL, AT)["videos"][0]["duration_seconds"], 180)

    def test_existing_short_with_two_independent_duration_displays(self):
        data = fixture()
        data["rows"][0][1] = "3:01"
        proof = dict(title="Beispiel", channel=CHANNEL, video_id=ID, duration="3:01", fetched_at=DETAIL_AT)
        data["advanced_duration_checks"] = {ID:proof}
        with self.assertRaises(ValueError):
            normalize(data,CHANNEL,AT)
        data["visibility"] = {r[2]:"public" for r in data["rows"]}
        video = normalize(data,CHANNEL,AT)["videos"][0]
        self.assertEqual(video["duration_seconds"],181)
        self.assertTrue(video["attributes"]["archive_duration_exception"])
        for field in ("video_id","channel","duration","title","fetched_at"):
            broken=deepcopy(data)
            broken["advanced_duration_checks"][ID][field]="other"
            with self.assertRaises(ValueError):
                normalize(broken,CHANNEL,AT)

    def test_feed_shares_and_observed_retention_positions(self):
        point = {"position_seconds":2, "percent":87}
        invalid = [
            {"shorts_feed_reported_swipe_percent":55, "shorts_feed_reported_watch_share_percent":50.1},
            {"traffic_shorts_feed_percent":101}, {"stayed_to_watch_percent":-1}, {"engaged_views":1.5},
            {"subscribers_gained":-3}, {"shares":True}, {"reported_views":"1,2 K"},
            {"retention_curve":[]}, {"retention_curve":[point,point]},
            {"retention_curve":[{"position_seconds":81, "percent":70}]},
            {"retention_curve":[{"percent":90}]}, {"retention_curve":[{**point,"percent":float("inf")}]},
            {"completion_rate":0.8}, {"age_hours":24},
        ]
        for detail in invalid:
            data = {**fixture(),"details":{ID:detail}}
            with self.subTest(detail=detail), self.assertRaises(ValueError):
                normalize(data, CHANNEL, AT, DETAIL_AT)

    def test_list_and_detail_clocks_reject_impossible_snapshots(self):
        data = fixture()
        for details in [{"as_of":"2026-12-19T13:05:00Z"}, {"as_of":"2026-12-17T17:00:00Z"},
                        {"fetched_at":"2026-12-17T17:00:00Z"}, {"as_of":"2026-12-19T13:00:00"}]:
            data["details"] = {ID:{"likes":0, **details}}
            with self.subTest(details=details), self.assertRaises(ValueError):
                normalize(data, CHANNEL, AT, DETAIL_AT)
        with self.assertRaises(ValueError):
            normalize({**fixture(),"list_as_of":DETAIL_AT}, CHANNEL, AT)
        # 23:30 UTC is already the following calendar day in Berlin.
        result = normalize(fixture(), CHANNEL, "2026-12-17T23:30:00Z")
        self.assertIsNone(result["videos"][0]["published_at"])


if __name__=="__main__":
    unittest.main()
