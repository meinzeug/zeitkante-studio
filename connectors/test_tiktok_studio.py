import unittest

from tiktok_studio import normalize


VID = "7000000000000000001"
URL = "https://www.tiktok.com/@test/video/" + VID
AT = "2026-12-19T14:00:00+01:00"


def report(**extra):
    return {"channel_id":"@test","video_id":VID,"url":URL,"fetched_at":AT,"metrics":{"views":0},**extra}


def parse(payload):
    return normalize(payload, expected_handle="test")["measurements"]


class TikTokStudioTests(unittest.TestCase):
    def test_video_only_evidence_unknown_stand_and_true_zero(self):
        data = report(url=URL+"?tracking=remove", metrics={
            "views":300, "likes":None, "followers_gained":0, "net_followers":-1, "completion_rate":45.3,
            "average_watch_seconds":7.5, "retention_curve":[{"position_seconds":2.5,"percent":85}],
        })
        result = parse(data)
        self.assertEqual(result, parse(data))
        by_metric = {row["metric"]:row for row in result}
        self.assertNotIn("likes", by_metric)
        self.assertEqual(by_metric["followers_gained"]["value"], 0)
        self.assertEqual(by_metric["net_followers"]["value"], -1)
        self.assertEqual(by_metric["completion_rate"]["unit"], "percent")
        self.assertEqual(by_metric["average_watch_seconds"]["unit"], "seconds")
        self.assertEqual(by_metric["retention_curve"]["position_seconds"], 2.5)
        for row in result:
            self.assertEqual((row["source"],row["scope"],row["video_id"]), ("tiktok_studio","video",VID))
            self.assertEqual(row["kind"], "cumulative")
            self.assertIn(URL, row["method"])
            self.assertNotIn("tracking", row["method"])
            self.assertIsNone(row["as_of"])
            self.assertEqual(row["fetched_at"], AT)
            self.assertNotIn("age_hours", row)

    def test_explicit_rounding_requires_matching_units_and_cannot_be_a_direct_count(self):
        rounded = {"value":1200,"rounded":True,"display":"1,2 K"}
        metrics = {"views":rounded, "followers_gained":{**rounded, "display":"1.2K"},
                   "average_watch_seconds":{**rounded,"value":12.5,"display":"12,5 s"},
                   "completion_rate":{**rounded,"value":12.5,"display":"12,5 %"}}
        result = parse(report(metrics=metrics,as_of="2026-12-18T10:00:00Z"))
        self.assertTrue(all(r["kind"] == "estimate" and r["as_of"] for r in result))
        self.assertIn("1,2 K", result[0]["original_label"])
        for bad in [1.5, "1,2 K", True, float("inf"), 2**53, {**rounded,"display":"1,2 %"},
                    {**rounded,"value":1201}, {**rounded,"rounded":False}, {**rounded,"display":"1,200 K"}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(report(metrics={"views":bad}))

    def test_no_channel_photo_mismatch_or_empty_report(self):
        with self.assertRaises(ValueError):
            normalize(report())
        for data in [{"channel_id":"@other"}, {"url":URL.replace("video","photo")},
                     {"url":URL+"0"}, {"url":URL.replace("tiktok.com","tiktok.com.invalid")},
                     {"url":URL.replace("@test","@unknown")}, {"video_id":int(VID)},
                     {"metrics":{}}, {"metrics":{"views":None}}, {"metrics":{"followers_gained":-1}},
                     {"metrics":{"channel_followers":1}}, {"scope":"channel"}, {"metrics":{"completion_rate":100.1}}]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse(report(**data))

    def test_dated_report_and_retention_are_not_backfilled(self):
        point = {"position_seconds":3, "percent":50}
        for data in [{"as_of":"2026-12-19T13:01:00Z"}, {"as_of":"2026-12-19T10:00:00"},
                     {"fetched_at":None}, {"age_hours":24}, {"published_at":"2026-12-20T11:00:00Z"},
                     {"published_at":AT,"as_of":"2026-12-18T11:00:00Z"},
                     {"duration_seconds":2.9,"metrics":{"retention_curve":[point]}},
                     {"metrics":{"retention_curve":[point,point]}}, {"metrics":{"retention_curve":[{"percent":10}]}}]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse(report(**data))


if __name__ == "__main__":
    unittest.main()
