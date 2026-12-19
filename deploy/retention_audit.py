"""Read-only inventory of review dates. Never infer a provider's retention period."""
from datetime import date
import json
import os
from pathlib import Path
import stat
import sys

SOURCES = ("youtube_studio","tiktok_studio","metricool")
CATEGORIES = ("raw_reports","archive","analytics","previews","questions","backups")
ACTIONS = ("review","retain","restricted","removed","not_held")


def inventory():
    return [{"source":s, "category":c, "owner":None, "basis":None, "period_start":None,
             "retain_until":None, "review_on":None, "action":"review"} for s in SOURCES for c in CATEGORIES]


def as_day(value):
    if value is None:
        return None
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
        raise ValueError
    return date.fromisoformat(value)


def audit(items, today):
    expected={(s,c) for s in SOURCES for c in CATEGORIES}
    results=[]
    for row in items:
        if set(row)!=set(inventory()[0]):
            raise ValueError
        source,category,action=row["source"],row["category"],row["action"]
        if (source,category) not in expected or action not in ACTIONS:
            raise ValueError
        expected.remove((source,category))
        start,end,review=map(as_day,(row["period_start"],row["retain_until"],row["review_on"]))
        if start and end and end<start:
            raise ValueError
        evidence=all(isinstance(row[k],str) and row[k].strip() for k in ("owner","basis"))
        if action in ("removed","not_held") and evidence:
            status="documented_absence"
        elif end and today>=end:
            status="deadline_reached"
        elif review and today>=review:
            status="review_due"
        elif not (evidence and start and end and review and action=="retain" and start<=today):
            status="decision_required"
        else:
            status="within_recorded_period"
        results.append({"source":source,"category":category,"status":status})
    if expected:
        raise ValueError
    return results


def read_private(path):
    if not path.is_absolute() or path.resolve()!=path:
        raise ValueError
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        info=os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1
                or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>65536):
            raise ValueError
        return json.loads(f.read(65537))


def main(args):
    if args==["--template"]:
        print(json.dumps(inventory(),indent=2))
        return 0
    if len(args)!=1:
        raise ValueError
    results=audit(read_private(Path(args[0])),date.today())
    print(json.dumps(results,indent=2))
    return 3 if any(x["status"] not in ("within_recorded_period","documented_absence") for x in results) else 0


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        sys.exit("Aufbewahrung nicht prüfbar. Vollständigkeit, Format und Dateirechte kontrollieren.")
