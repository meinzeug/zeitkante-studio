"""Private revocation policy tests. Synthetic inputs and an isolated PostgreSQL DB."""
from datetime import timedelta
import json
import os

from fastapi import HTTPException
import pytest

from studio.source_access import source_access
from test_jobs_e2e import JOBS, checked_export, finish_url, post
from test_studio_core import R, W, add, client, metric, observe, video


@pytest.fixture
def policy(tmp_path, monkeypatch):
    folder = tmp_path / "policy"
    folder.mkdir(mode=0o700)
    path = folder / "sources.json"
    monkeypatch.setenv("STUDIO_MODE", "test")
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE", str(path))

    def replace(*sources):
        new = folder / "new"
        new.write_text(json.dumps({"mode": "test", "blocked": sources}))
        new.chmod(0o600)
        os.replace(new, path)
        return path

    return replace


def test_source_access_unconfigured_and_atomic_refresh(policy, monkeypatch):
    monkeypatch.delenv("STUDIO_SOURCE_ACCESS_FILE")
    assert source_access().status("youtube", "youtube_studio") == "unconfigured"
    path = policy("youtube_studio")
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE", str(path))
    access = source_access()
    assert access.status("youtube", "youtube_studio") == "blocked"
    assert access.status("youtube", "manual") == access.status("youtube", "csv") == "blocked"
    assert access.status("youtube", "youtube_analytics") == "not_blocked"
    assert access.status("tiktok", "tiktok_studio") == "not_blocked"
    assert access.claimable() == ["tiktok"]
    policy("metricool")
    assert source_access().claimable() == []
    assert source_access().status("tiktok", "metricool") == "blocked"
    assert source_access().status("tiktok", "tiktok_studio") == "not_blocked"
    policy("youtube")
    assert source_access().status("youtube", "metricool") == "blocked"
    policy()
    assert source_access().claimable() == ["tiktok", "youtube"]


@pytest.mark.parametrize("body", [
    b"broken", b"[]", b"{}", b"\xff", b"0" * 8193,
    b'{"mode":"live","blocked":[]}', b'{"mode":"test","blocked":["typo"]}',
    b'{"mode":"test","blocked":["youtube"],"blocked":[]}',
    b'{"mode":"test","blocked":["youtube","youtube"]}',
    b'{"mode":"test","blocked":[true]}', b'{"mode":"test","blocked":"youtube"}',
    b'{"mode":"test","blocked":[],"allow":["youtube"]}',
])
def test_bad_policy_is_not_an_authorization(policy, body):
    path = policy()
    path.write_bytes(body)
    access = source_access()
    assert access.status("tiktok", "tiktok_studio") == "configuration_error"
    with pytest.raises(HTTPException) as exc:
        access.require("youtube")
    assert exc.value.status_code == 503
    assert str(path) not in exc.value.detail
    with pytest.raises(HTTPException):
        access.claimable()


def test_private_file_and_owner_required(policy, monkeypatch):
    assert source_access().invalid  # Configured file missing
    path = policy()
    path.chmod(0o640)
    assert source_access().invalid
    path.chmod(0o600)
    path.parent.chmod(0o750)
    assert source_access().invalid
    path.parent.chmod(0o700)
    assert not source_access().invalid
    with monkeypatch.context() as m:
        m.setattr(os, "geteuid", lambda: 0)
        assert source_access().invalid
    other = path.with_name("other")
    os.link(path, other)
    assert source_access().invalid
    path.unlink()
    path.symlink_to(other)
    assert source_access().invalid
    policy()
    alias = path.parent.with_name("alias")
    alias.symlink_to(path.parent, target_is_directory=True)
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE", str(alias / path.name))
    assert source_access().invalid
    monkeypatch.setenv("STUDIO_SOURCE_ACCESS_FILE", "")
    assert source_access().invalid


def test_revoke_batch_preserves_history_and_coverage(client, policy):
    path = policy()
    add(client, [video("before")])
    observe(client, [metric("before", source="tiktok_studio")])
    policy("tiktok_studio")
    observe(client, [metric("before", source="metricool"), metric("before", value=None, source="tiktok_studio")], 403)
    observe(client, [metric("before", source="csv")], 403)
    observe(client, [dict(metric("before", source="tiktok_studio"), scope="channel", video_id=None)], 403)
    youtube = dict(video("TestClip001"), platform="youtube", channel_id="UCtest", url="https://youtu.be/TestClip001")
    add(client, [youtube, video("blocked")], 403)
    assert client.get("/api/v1/videos", headers=R).json()["total"] == 1
    csv = {"content": "video_id,title,url,published_on\nnew,Test,https://example.test/x,2026-01-01\n",
           "defaults": {"platform": "tiktok", "channel_id": "@test"}, "preview": False}
    assert client.post("/api/v1/videos/import", headers=W, json=csv).status_code == 403
    sources = client.get("/api/v1/coverage", headers=R).json()["tiktok"]["sources"]
    assert sources["tiktok_studio"]["import_policy"] == "blocked"
    assert sources["tiktok_studio"]["metrics"]["views"]["available"] == 1
    assert sources["metricool"]["last_fetched_at"] is None
    assert sources["metricool"]["import_policy"] == "not_blocked"
    observe(client, [metric("before", source="metricool")])
    add(client, [youtube])
    path.unlink()
    add(client, [video("denied")], 503)
    assert client.post(JOBS + "/claim", headers=W).status_code == 503
    assert client.get("/api/v1/coverage", headers=R).json()["youtube"]["unattributed_import_policy"] == "configuration_error"
    policy()
    assert client.post("/api/v1/videos", headers=R, json={"videos": [video("denied")]}).status_code == 403


def test_revoke_while_leased_and_filter_other_platform(client, policy):
    policy()
    for platform in ("youtube", "tiktok"):
        _, publication, _ = checked_export(client, platform, timedelta(hours=3))
        post(client, "/api/v1/publications", publication)
    policy("tiktok")
    assert client.post("/api/v1/publications", headers=W, json=publication).status_code == 403
    claim = post(client, JOBS + "/claim")
    job, = claim["items"]
    assert job["platform"] == "youtube"
    policy("youtube_studio", "tiktok")
    assert post(client, JOBS + "/claim")["items"] == []
    url = finish_url(job["id"], claim)
    assert client.post(url, headers=W, json={"reason": "Synthetische Rückmeldung"}).status_code == 403
    states = client.get(JOBS, headers=R).json()["items"]
    assert all(j["attempts"] == 0 for j in states if j["platform"] == "tiktok")
    assert next(j for j in states if j["id"] == job["id"])["state"] == "leased"
