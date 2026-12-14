"""Offline tests for the trend finder (no network)."""
import datetime as dt

import _env  # noqa: F401
from autopilot import trends

NOW = dt.datetime(2026, 12, 14, 6, 0, tzinfo=dt.timezone.utc)


def _video(vid, title, views, hours_ago, lang=None, channel="Chan", cid="C1"):
    sn = {"title": title, "channelTitle": channel, "channelId": cid,
          "publishedAt": (NOW - dt.timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if lang:
        sn["defaultAudioLanguage"] = lang
    return {"id": vid, "snippet": sn, "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": "PT1M"}}


def _channel(subs, days_old):
    return {"snippet": {"publishedAt": (NOW - dt.timedelta(days=days_old)).strftime("%Y-%m-%dT%H:%M:%SZ")},
            "statistics": {"subscriberCount": str(subs)}}


def test_row_and_breakout_reasons():
    r = trends.row(_video("a", "Old tractor &amp; plow", 200_000, 48), _channel(1_500, 20), NOW)
    assert r["title"] == "Old tractor & plow" and r["views_per_day"] == 100_000 and r["age_days"] == 2.0
    why = trends.breakout(r, {})
    assert "20 days old" in why and "small channel" in why
    big = trends.row(_video("b", "x", 900_000, 48), _channel(200_000, 2000), NOW)
    assert trends.breakout(big, {}) == "4x its subscribers"
    assert trends.breakout(trends.row(_video("c", "x", 90_000, 48), _channel(200_000, 2000), NOW), {}) is None
    assert trends.breakout(trends.row(_video("d", "x", 9_000, 48), _channel(10, 5), NOW), {}) is None
    assert trends.breakout(trends.row(_video("d", "x", 12_000, 48), _channel(10, 5), NOW), {"min_views": 10_000})


def test_language_filter():
    def r(title, lang=None, channel="Chan"):
        return trends.row(_video("v", title, 1, 30, lang, channel), None, NOW)
    assert trends.lang_ok(r("IMT 539 konačno gotov"), "exyu")
    assert trends.lang_ok(r("Najbolji traktori do 10000"), "exyu")
    assert trends.lang_ok(r("whatever", "sr"), "exyu")
    assert not trends.lang_ok(r("Unboxing sonalika Tractor Trolley"), "exyu")
    assert not trends.lang_ok(r("Brake-Check vor Traktor?", "de"), "exyu")
    assert trends.lang_ok(r("How a clutch works (3D Animation)"), "en")
    assert not trends.lang_ok(r("क्लच प्लेट कैसे काम करती है"), "en")
    assert not trends.lang_ok(r("How a clutch works", "hi"), "en")
    assert trends.lang_ok(r("anything"), None)


def test_mark_new_and_text():
    rows = [dict(trends.row(_video("a", "First", 80_000, 48), _channel(100, 10), NOW), why="small channel (100 subs)"),
            dict(trends.row(_video("b", "Second", 60_000, 48), _channel(100, 10), NOW), why="small channel (100 subs)")]
    report = {"at": NOW.isoformat(), "days": 7, "groups": {"machines": rows}, "charts": {}, "errors": [],
              "watch": [{"name": "Rival", "id": "W", "subs": 110, "views": 5_000, "videos": 3, "recent": []}]}
    state = {"seen": {"b": NOW.isoformat(), "old": "2026-01-01T00:00+00:00"},
             "watch": {"W": {"subs": 100, "views": 1_000, "at": "2026-12-13"}}}
    assert trends.mark_new(report, state, NOW) == 1
    assert "a" in state["seen"] and "old" not in state["seen"]
    out = trends.text(report)
    assert "First" in out and "Second" not in out
    assert "+4.0K views and +10 subs since 2026-12-13" in out
    assert "Second" in trends.text(report, only_new=False)
    assert trends.mark_new(report, state, NOW) == 0
    assert "No new breakout videos" in trends.text(report)
