from datetime import date
import json

import pytest

from deploy.retention_audit import audit, inventory, read_private


def test_unknown_or_expired_is_never_an_implicit_permission():
    rows=inventory()
    day=date(2026,1,1)
    assert len(rows)==18 and all(i["status"]=="decision_required" for i in audit(rows,day))
    for r in rows:
        r.update(owner="Test",basis="Testfall",period_start="2025-12-01",retain_until="2026-01-03",
                 review_on="2026-01-02",action="retain")
    rows[1]["retain_until"]="2026-01-01"
    rows[2]["review_on"]="2026-01-01"
    rows[3]["action"]="restricted"
    rows[4]["action"]="not_held"
    rows[5]["basis"]=None
    assert [r["status"] for r in audit(rows,day)[:6]]==[
        "within_recorded_period","deadline_reached","review_due","decision_required",
        "documented_absence","decision_required"]
    for bad in (rows[1:],rows+[rows[0]],[{**rows[0],"retain_until":"2024-01-01"}]+rows[1:]):
        with pytest.raises(ValueError):
            audit(bad,day)


def test_private_inventory_cannot_be_a_public_file_or_link(tmp_path):
    p=tmp_path/"inventory.json"
    p.write_text(json.dumps(inventory()))
    p.chmod(0o600)
    assert read_private(p)==inventory()
    alias=tmp_path/"alias"
    alias.symlink_to(p)
    with pytest.raises(ValueError):
        read_private(alias)
    p.chmod(0o644)
    with pytest.raises(ValueError):
        read_private(p)
