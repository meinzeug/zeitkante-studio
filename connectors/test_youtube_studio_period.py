"""Synthetic period reports only."""
import unittest

if __package__:
    from .youtube_studio_period import normalize
else:
    from youtube_studio_period import normalize


CHANNEL = "UC" + "9" * 22
FETCHED = "2026-03-30T12:15:00+02:00"
KEY = "abc12345_J-"


def fixture():
    return {"channel": CHANNEL, "period_from_on": "2026-03-01", "period_through_on": "2026-03-29",
            "rows": [[KEY, "1.234", "87,6 %", "4", "0", "61,5 %", "3.456", "1:04"]]}


class YouTubeStudioPeriodTests(unittest.TestCase):
    def test_calendar_period_and_separate_metrics(self):
        payload = fixture()
        result = normalize(payload, CHANNEL, FETCHED)
        self.assertEqual(set(result), {"measurements"})
        values = {row["metric"]: (row["value"], row["unit"]) for row in result["measurements"]}
        self.assertEqual(values, {
            "engaged_views": (1234, "count"), "average_viewed_percentage": (87.6, "percent"),
            "subscribers_gained": (4, "count"), "shares": (0, "count"),
            "shorts_feed_reported_watch_share": (61.5, "percent"),
            "views": (3456, "count"), "average_watch_seconds": (64, "seconds")})
        for row in result["measurements"]:
            self.assertEqual((row["platform"], row["channel_id"], row["video_id"]), ("youtube", CHANNEL, KEY))
            self.assertEqual((row["source"], row["kind"], row["scope"]), ("youtube_studio", "interval", "video"))
            self.assertEqual(row["period_from_on"], "2026-03-01")
            self.assertEqual(row["period_through_on"], "2026-03-29")
            self.assertIsNone(row["as_of"])
            self.assertEqual(row["fetched_at"], FETCHED)
            self.assertTrue(row["original_label"] and row["definition"])
            self.assertFalse({"period_start", "period_end", "age_hours"} & row.keys())
        self.assertEqual(result, normalize(payload, CHANNEL, FETCHED))

    def test_single_day_repeats_and_displayed_zero(self):
        payload = fixture()
        payload["period_from_on"] = payload["period_through_on"]
        payload["rows"] = [[KEY, "—", "125\u00a0%", "0", None, "100%", "1.000.000", "0:00"],
                           ["bCd00000000", *(["—"] * 7)], ["—"] * 8]
        rows = normalize(payload, CHANNEL, FETCHED)["measurements"]
        self.assertEqual({row["video_id"] for row in rows}, {KEY})
        self.assertEqual({row["metric"]: row["value"] for row in rows},
                         {"average_viewed_percentage": 125, "subscribers_gained": 0,
                          "shorts_feed_reported_watch_share": 100, "views": 1000000,
                          "average_watch_seconds": 0})

    def test_no_total_duplicate_unverified_or_empty_report(self):
        row = fixture()["rows"][0]
        for rows in (None, [], [["—"] * 8], [[KEY, *(["—"] * 7)]], [row, row],
                     [row, ["Gesamt", *row[1:]]], [["—", *row[1:]]], [[None, *row[1:]]],
                     [row[:-1]], [[*row, "5"]], [[KEY + "x", *row[1:]]]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                normalize({**fixture(), "rows": rows}, CHANNEL, FETCHED)
        for channel in ("UC" + "a" * 22, "invalid"):
            with self.assertRaises(ValueError):
                normalize(fixture(), channel, FETCHED)
        with self.assertRaises(ValueError):
            normalize({**fixture(), "as_of": FETCHED}, CHANNEL, FETCHED)

    def test_calendar_and_fetch_validation(self):
        for changes in ({"period_from_on": "2026-03-30"}, {"period_through_on": "2026-03-31"},
                        {"period_from_on": "2026-02-29"}, {"period_through_on": "20260329"},
                        {"period_from_on": None}, {"period_from_on": "2026-03-01T00:00:00Z"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                normalize({**fixture(), **changes}, CHANNEL, FETCHED)
        with self.assertRaises(ValueError):
            normalize(fixture(), CHANNEL, "2026-03-30T12:15:00")

    def test_reject_ambiguous_values_and_swapped_units(self):
        for column, value in ((1, "1,5 Tsd."), (1, "1.23"), (2, "78.5 %"), (2, "33"),
                              (3, "-1"), (3, True), (4, "1,2"), (5, "100,1 %"), (5, "NaN %"),
                              (6, 2**53), (6, "3:13"), (7, "1:60"), (7, "3:9"), (7, "0,5")):
            payload = fixture()
            payload["rows"][0][column] = value
            with self.subTest(column=column, value=value), self.assertRaises(ValueError):
                normalize(payload, CHANNEL, FETCHED)


if __name__ == "__main__":
    unittest.main()
