"""2026-12-21 (Milos): the ex-Koma TikTok (channel kombend) shows inside Zanimljiva poljoprivreda, and the
old Poljo FB page never shows on the dashboard."""
from tests import _env  # noqa: F401

from autopilot import breakout, publish_stats, store

CH = {"poljoprivreda": {"platforms": ["instagram", "facebook", "youtube"], "tracker_profiles": ["poljoprivreda"]},
      "kombend": {"platforms": ["tiktok"], "shown_as": "poljoprivreda", "tracker_profiles": ["kombend"]},
      "istorija": {"platforms": ["tiktok"]}}


def _ch(monkeypatch):
    monkeypatch.setattr(store, "channels", lambda: CH)


def test_real_config_folds_kombend_into_poljo():
    assert store.shown_as("kombend") == "poljoprivreda"
    assert store.shown_as("poljoprivreda") == "poljoprivreda"
    assert "kombend" not in publish_stats.NAMES


def test_fold_channels_followers(monkeypatch):
    _ch(monkeypatch)
    out = store.fold_shown({"kombend": {"tiktok": [1]}, "poljoprivreda": {"facebook": [2], "tiktok": [9]},
                            "istorija": {"tiktok": [3]}})
    assert out == {"poljoprivreda": {"facebook": [2], "tiktok": [9]}, "istorija": {"tiktok": [3]}}
    out = store.fold_shown({"kombend": {"tiktok": 165}, "poljoprivreda": {"facebook": 10}})
    assert out == {"poljoprivreda": {"facebook": 10, "tiktok": 165}}


def test_history_carries_on(monkeypatch):
    _ch(monkeypatch)
    h = breakout.fold({"videos": {"kombend|tiktok|7": [[1, 5]], "istorija|tiktok|8": [[1, 2]]},
                       "daily": {"2026-12-20": {"kombend": {"tiktok": [165, 1, 2, 3]}, "poljoprivreda": {"youtube": [1, 2, 3, 4]}}}})
    assert set(h["videos"]) == {"poljoprivreda|tiktok|7", "istorija|tiktok|8"}
    assert h["daily"]["2026-12-20"] == {"poljoprivreda": {"youtube": [1, 2, 3, 4], "tiktok": [165, 1, 2, 3]}}


def test_tiktok_list_matches_posts_under_poljo(monkeypatch):
    _ch(monkeypatch)
    v = {"id": "ktt-x", "profile": "kombend", "status": "scheduled", "caption": "Kako se sadi luk #luk",
         "scheduled": "2026-12-22 13:00"}
    monkeypatch.setattr(store, "tracker", lambda: {"videos": [v], "profiles": []})
    monkeypatch.setattr(store, "channel_for_profile", lambda p: next((n, c) for n, c in CH.items()
                                                                       if p in c.get("tracker_profiles", [n])))
    import autopilot.cli as cli
    monkeypatch.setattr(cli, "tiktok_mode", lambda v, ch: "inbox")
    now = store.parse_slot("2026-12-22 10:00")
    rows = publish_stats.build_tiktok({"channels": {}}, now=now)
    assert rows and rows[0]["cid"] == "poljoprivreda"
    live = {"channels": {"poljoprivreda": {"tiktok": [{"id": "1", "caption": "Kako se sadi luk #luk",
                                                         "at": "2026-12-22T12:00:00+0000"}]}}}
    assert publish_stats.build_tiktok(live, now=now) == []


def test_old_poljo_page_never_shows(monkeypatch):
    """No meta:poljo-fb login: Facebook stays empty instead of showing the old page's followers/avatar."""
    from autopilot import stats
    monkeypatch.setattr(store, "channels", lambda: {"poljoprivreda": {"meta": {"fb_account": "poljo-fb"}}})
    accts = {"meta:poljoprivreda": {"page_id": "OLD", "page_token": "t", "ig_user_id": "ig"}}
    monkeypatch.setattr(store, "account", lambda k: accts.get(k))
    monkeypatch.setattr(stats, "_avatars", lambda n, m: {"facebook": "old.png", "instagram": "ig.png"})
    monkeypatch.setattr(stats, "_followers", lambda m: {"facebook": 999, "instagram": 50})
    monkeypatch.setattr(stats, "_ig", lambda a: [{"id": "1"}])
    monkeypatch.setattr(stats, "_fb", lambda a: (_ for _ in ()).throw(AssertionError("old page read")))
    monkeypatch.setattr(stats, "OUT", _env.TMP / "stats.json")
    out = stats.pull(write_tracker=False)
    assert out["followers"]["poljoprivreda"] == {"instagram": 50}
    assert out["avatars"]["poljoprivreda"] == {"instagram": "ig.png"}
    assert set(out["channels"]["poljoprivreda"]) == {"instagram"}


def test_platform_that_failed_this_run_keeps_last_rows(monkeypatch):
    """2026-12-21: a run where Meta fails for Poljo FB must not drop millions of views from the totals."""
    _ch(monkeypatch)
    prev = {"channels": {"poljoprivreda": {"facebook": [{"id": "f1", "views": 3_000_000}],
                                           "instagram": [{"id": "i1", "views": 5}]},
                         "lovelies": {"facebook": [{"id": "g", "views": 9}]}}}
    out = {"channels": {"poljoprivreda": {"instagram": [{"id": "i1", "views": 6}]}},
           "notes": ["poljoprivreda facebook: HTTP 500", "lovelies facebook: no login"]}
    breakout.hold_last_good(out, {}, prev)
    assert out["channels"]["poljoprivreda"]["facebook"] == [{"id": "f1", "views": 3_000_000, "stale": True}]
    assert "lovelies" not in out["channels"]          # removed on purpose: not brought back
    assert out["missing"] == ["poljoprivreda facebook"]
    out = {"channels": {}, "notes": ["kombend tiktok: timeout"]}
    breakout.hold_last_good(out, {}, {"channels": {"poljoprivreda": {"tiktok": [{"id": "t", "views": 1}]}}})
    assert out["channels"]["poljoprivreda"]["tiktok"][0]["stale"]
