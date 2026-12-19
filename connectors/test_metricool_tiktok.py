from datetime import datetime, timezone
import unittest
from metricool_tiktok import normalize

FIELDS=["TKPO02","TKPO03","TKPO05","TKPO06","TKPO07","TKPO08","TKPO13","TKPO17","TKPO22","TKPO23"]
STAMP="2026-12-19T13:00:00+01:00"

def table(*rows):
    return {"headers":[{"columns":FIELDS,"rowCount":len(rows)}],"rows":rows}

def row(id,kind="VIDEO",views="0",url_kind="video",date="20261217111000",handle="zeitkante"):
    return [date,f"https://www.tiktok.com/@{handle}/{url_kind}/{id}?utm_campaign=ignored",
            "Beispiel", "32" if kind=="VIDEO" else "0",views,"0",None,"92",kind,None]

class MetricoolTests(unittest.TestCase):
    def test_existing_format_and_unknown_values(self):
        d=normalize(table(row("7718308868312370454"),row("7718562598169349409",kind="PHOTO")),
                    "Atlantic/St_Helena",STAMP)
        self.assertEqual([x["kind"] for x in d["videos"]],["VIDEO","PHOTO"])
        self.assertTrue(d["videos"][1]["url"].endswith("/video/7718562598169349409"))
        self.assertIsNone(d["videos"][1]["duration_seconds"])
        self.assertEqual(d["videos"][0]["published_at"],"2026-12-17T11:10:00+00:00")
        self.assertEqual([(x["metric"],x["value"]) for x in d["measurements"]],[("views",0),("likes",0)])
        self.assertTrue(all(x["as_of"] is None for x in d["measurements"]))
        self.assertTrue(all(x["fetched_at"]==STAMP for x in d["measurements"]))
    def test_wrong_account_and_dedup_fail_closed(self):
        with self.assertRaises(ValueError):
            normalize(table(row("7718308868312370454",handle="unrelated")),"UTC",STAMP)
        with self.assertRaises(ValueError):
            normalize(table(row("7718308868312370454"),row("7718308868312370454")),"UTC",STAMP)
    def test_ambiguous_time_and_truncated_table_fail_closed(self):
        with self.assertRaises(ValueError):
            normalize(table(row("7718308868312370454",date="20261025023000")),"Europe/Berlin",STAMP)
        t=table(row("7718308868312370454"))
        t["headers"][0]["rowCount"]=2
        with self.assertRaises(ValueError):
            normalize(t,"UTC",STAMP)

if __name__=="__main__":
    unittest.main()
