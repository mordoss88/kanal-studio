import json

from autopilot import cli, store


def _setup(monkeypatch, video, channel):
    data = {"videos": [video]}
    monkeypatch.setattr(store, "tracker", lambda: json.loads(json.dumps(data)))
    monkeypatch.setattr(store, "save_tracker", lambda d: data.update(d))
    monkeypatch.setattr(store, "find_video", lambda vid: json.loads(json.dumps(data))["videos"][0])
    monkeypatch.setattr(store, "channel_for_profile", lambda prof: ("istorija", channel))
    monkeypatch.setattr(store, "media_path", lambda v, key="file": f"/x/{key}.mp4")
    monkeypatch.setattr(cli.meta, "story_copy", lambda src: (src + ".story", False))
    return data


def test_story_posts_tiktok_cut_on_enabled_platforms(monkeypatch):
    data = _setup(monkeypatch, {"id": "ist-a", "profile": "istorija", "file": "a.mp4", "file_tiktok": "t.mp4"},
                  {"stories": ["instagram", "facebook"]})
    sent = []
    monkeypatch.setattr(cli.meta, "post_instagram_story", lambda ch, path, dry=False: sent.append(("ig", path)) or {"status": "published", "id": "1"})
    monkeypatch.setattr(cli.meta, "post_facebook_story", lambda ch, path, dry=False: sent.append(("fb", path)) or {"status": "published", "id": "2"})
    out = cli.stories("ist-a", ["instagram", "facebook", "youtube"])
    assert out == {"ig_story": "published", "fb_story": "published"}
    assert sent == [("ig", "/x/file_tiktok.mp4.story"), ("fb", "/x/file_tiktok.mp4.story")]
    assert data["videos"][0]["stories"]["facebook"]["id"] == "2"
    assert "stories" not in data["videos"][0].get("publish", {})
    assert cli.stories("ist-a", ["instagram", "facebook"]) == {}   # never twice


def test_story_off_when_channel_not_enabled(monkeypatch):
    _setup(monkeypatch, {"id": "ist-a", "profile": "istorija", "file": "a.mp4"}, {"stories": ["facebook"]})
    monkeypatch.setattr(cli.meta, "post_facebook_story", lambda ch, path, dry=False: {"status": "published"})
    monkeypatch.setattr(cli.meta, "post_instagram_story", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ig")))
    assert cli.stories("ist-a", ["instagram", "facebook"]) == {"fb_story": "published"}
    monkeypatch.setenv("AUTOPILOT_NO_STORIES", "1")
    assert cli.stories("ist-a", ["facebook"]) == {}


def test_story_error_is_reported_not_raised(monkeypatch):
    _setup(monkeypatch, {"id": "ist-a", "profile": "istorija", "file": "a.mp4"}, {"stories": ["instagram"]})
    def boom(*a, **k):
        raise RuntimeError("no label")
    monkeypatch.setattr(cli.meta, "post_instagram_story", boom)
    assert cli.stories("ist-a", ["instagram"]) == {"ig_story": "error"}
