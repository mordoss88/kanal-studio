import json

from autopilot import cli, ledger, store


def test_replace_fb_deletes_old_and_forgets(monkeypatch, tmp_path):
    videos = {"videos": [
        {"id": "ist-a", "profile": "istorija", "publish": {"facebook": {"status": "published", "id": "111"}}},
        {"id": "ifb-a", "profile": "istorija", "replaces_fb": {"video": "ist-a", "id": "111"}},
    ]}
    monkeypatch.setattr(store, "tracker", lambda: json.loads(json.dumps(videos)))
    saved = {}
    monkeypatch.setattr(store, "save_tracker", lambda d: saved.update(d))
    monkeypatch.setattr(store, "find_video", lambda vid: next(v for v in videos["videos"] if v["id"] == vid))
    recorded = {}
    monkeypatch.setattr(store, "record_publish", lambda vid, p, r: recorded.update({(vid, p): r}))
    calls = []
    monkeypatch.setattr(cli.meta, "delete_facebook", lambda ch, vid: calls.append((ch, vid)) or "deleted")
    forgot = []
    monkeypatch.setattr(ledger, "forget", lambda *a: forgot.append(a))
    v = videos["videos"][1]
    cli._replace_fb("istorija", v)
    assert calls == [("istorija", "111")]
    assert forgot == [("istorija", "facebook", "ist-a")]
    assert recorded[("ist-a", "facebook")]["status"] == "deleted"
    assert v["replaces_fb"]["deleted"] == "deleted"
    cli._replace_fb("istorija", v)   # second call does nothing
    assert len(calls) == 1


def test_ledger_forget(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOPILOT_LEDGER", str(tmp_path / "l.json"))
    (tmp_path / "l.json").write_text(json.dumps({"entries": [
        {"key": "istorija:facebook", "sha256": "x", "video": "ist-a"},
        {"key": "istorija:instagram", "sha256": "x", "video": "ist-a"}]}))
    ledger.forget("istorija", "facebook", "ist-a")
    left = json.loads((tmp_path / "l.json").read_text())["entries"]
    assert [e["key"] for e in left] == ["istorija:instagram"]
