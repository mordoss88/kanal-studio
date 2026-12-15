from datetime import datetime

import pytest

from autopilot import fb_posts, store
from autopilot.publishers import meta


def test_only_approved_and_in_window():
    now = store.parse_slot("2026-12-17 13:01")
    data = {"posts": [
        {"id": "a", "channel": "istorija", "at": "2026-12-17 13:00", "status": "approved", "message": "x"},
        {"id": "b", "channel": "istorija", "at": "2026-12-17 13:00", "status": "draft", "message": "x"},
        {"id": "c", "channel": "istorija", "at": "2026-12-17 08:00", "status": "approved", "message": "x"},
        {"id": "d", "channel": "istorija", "at": "2026-12-17 18:00", "status": "approved", "message": "x"},
        {"id": "e", "channel": "istorija", "at": "2026-12-17 13:00", "status": "published", "message": "x"}]}
    assert [p["id"] for p in fb_posts.due(data, now)] == ["a"]


def test_ai_images_refused():
    with pytest.raises(SystemExit):
        meta.post_facebook_feed("istorija", "x", "/tmp/a.jpg", "ai", dry_run=True)
    with pytest.raises(SystemExit):
        meta.post_facebook_feed("istorija", "x", "/tmp/a.jpg", None, dry_run=True)


def test_credit_line():
    assert fb_posts.text_of({"message": "Pitanje? ", "image_credit": "X, CC BY-SA 4.0"}) == "Pitanje?\n\nFoto: X, CC BY-SA 4.0"
