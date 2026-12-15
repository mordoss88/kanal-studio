from tests import _env  # noqa: F401

import json

from autopilot import channel_setup as CS, store

CH = {"kb": {"tracker_profiles": ["kb"], "platforms": ["facebook", "youtube"], "meta": {"page_name": "Koma"}}}


def _videos():
    return {"videos": [
        {"id": "a", "profile": "kb", "status": "scheduled", "scheduled": "2099-01-01 13:00 CET", "autopilot_platforms": ["facebook"]},
        {"id": "b", "profile": "kb", "status": "scheduled", "scheduled": "2099-01-01 18:00 CET", "autopilot_platforms": ["facebook", "youtube"]},
        {"id": "c", "profile": "kb", "status": "scheduled", "scheduled": "2000-01-01 18:00 CET"},
        {"id": "d", "profile": "other", "status": "scheduled", "scheduled": "2099-01-01 18:00 CET"},
    ]}


def _setup(monkeypatch, accounts):
    data = _videos()
    monkeypatch.setattr(store, "channels", lambda: CH)
    monkeypatch.setattr(store, "tracker", lambda: data)
    saved = {}
    monkeypatch.setattr(store, "save_tracker", lambda d: saved.update(json.loads(json.dumps(d))))
    monkeypatch.setattr(store, "account", lambda k: accounts.get(k))
    return data, saved


def test_go_live_only_where_linked(monkeypatch):
    data, saved = _setup(monkeypatch, {"meta:kb": {"page_id": "1"}})
    out = CS.go_live("kb")
    assert [x["video"] for x in out["unpaused"]] == ["a"]
    assert out["blocked"] == [{"video": "b", "missing": ["youtube"]}]
    assert {v["id"]: v.get("autopilot") for v in saved["videos"]} == {"a": True, "b": None, "c": None, "d": None}


def test_go_live_only_linked_trims_platforms(monkeypatch):
    data, saved = _setup(monkeypatch, {"meta:kb": {"page_id": "1"}})
    out = CS.go_live("kb", only_linked=True)
    assert [(x["video"], x["platforms"]) for x in out["unpaused"]] == [("a", ["facebook"]), ("b", ["facebook"])]


def test_status_reports_next_steps(monkeypatch):
    _setup(monkeypatch, {"youtube:kb": {"refresh_token": "r"}})
    out = CS.status("kb")
    assert out["platforms"]["youtube"] == "linked"
    assert "auth meta kb" in out["platforms"]["facebook"]
    assert out["queued"] == 3 and out["ready_to_go_live"] is False


def test_go_live_dry_run_writes_nothing(monkeypatch):
    data, saved = _setup(monkeypatch, {"meta:kb": {"page_id": "1"}, "youtube:kb": {"refresh_token": "r"}})
    out = CS.go_live("kb", dry_run=True)
    assert len(out["unpaused"]) == 2 and saved == {}
