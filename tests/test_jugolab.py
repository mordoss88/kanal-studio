"""Jugo Lab (TikTok-only channel): shown by name, and its TikTok login link is offered."""
from tests import _env  # noqa: F401

from autopilot import breakout, channel_setup, publish_stats, store


def test_jugolab_is_tiktok_only_and_named():
    assert store.channels()["jugolab"]["platforms"] == ["tiktok"]
    assert publish_stats.NAMES["jugolab"] == breakout.NAMES["jugolab"] == "Jugo Lab"
    assert publish_stats.TT_SOUNDS["jugolab"]


def test_jugolab_status_gives_the_login_link(monkeypatch):
    monkeypatch.setattr(store, "account", lambda k: None)
    monkeypatch.setattr(store, "app_cred", lambda k: "x")
    monkeypatch.setattr(store, "tracker", lambda: {"videos": []})
    assert "state=tiktok%3Ajugolab" in channel_setup.status("jugolab")["platforms"]["tiktok"]
