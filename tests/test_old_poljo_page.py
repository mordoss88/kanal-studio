"""2026-12-16: the old Poljo FB page (1211224129031170) is retired. Facebook must never fall back to it."""
from tests import _env  # noqa: F401
import pytest

from autopilot import store
from autopilot.publishers import meta

CH = {"poljoprivreda": {"meta": {"page_id": "NEW", "fb_account": "poljo-fb"}}}
OLD = {"page_id": "OLD", "page_token": "t-old", "ig_user_id": "ig"}
NEW = {"page_id": "NEW", "page_token": "t-new"}


def _env_with(monkeypatch, accounts):
    monkeypatch.setattr(store, "channels", lambda: CH)
    monkeypatch.setattr(store, "account", lambda k: accounts.get(k))


def test_facebook_uses_new_page_and_ig_keeps_old_token(monkeypatch):
    _env_with(monkeypatch, {"meta:poljoprivreda": OLD, "meta:poljo-fb": NEW})
    assert meta._acct("poljoprivreda", "facebook")["page_id"] == "NEW"
    assert meta._acct("poljoprivreda")["page_id"] == "OLD"   # Instagram


def test_missing_new_token_never_falls_back_to_old_page(monkeypatch):
    _env_with(monkeypatch, {"meta:poljoprivreda": OLD})
    assert store.meta_account("poljoprivreda", "facebook") is None
    with pytest.raises(SystemExit):
        meta._acct("poljoprivreda", "facebook")


def test_wrong_page_token_refused(monkeypatch):
    _env_with(monkeypatch, {"meta:poljoprivreda": OLD, "meta:poljo-fb": OLD})
    with pytest.raises(RuntimeError):
        meta._acct("poljoprivreda", "facebook")
