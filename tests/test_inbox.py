"""Offline tests of inbox.py: which DM conversations count as waiting for an answer."""
import unittest
from datetime import datetime, timedelta, timezone

import _env  # noqa: F401  (test env before autopilot)

from autopilot import inbox

NOW = datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)
PAGE = "p1"


def m(mid, who, ago_h, text="q"):
    t = (NOW - timedelta(hours=ago_h)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    return {"id": mid, "message": text, "from": {"id": who, "name": "N"}, "created_time": t}


def conv(*msgs):
    return {"id": "c", "messages": {"data": list(msgs)}}   # newest first, like the Graph API


class Pending(unittest.TestCase):
    def run_(self, convs, seen=()):
        return inbox.pending(convs, {PAGE}, set(seen), NOW, "facebook")

    def test_question_waiting(self):
        r = self.run_([conv(m("m2", "u", 1, "second"), m("m1", "u", 2, "first"))])
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["messages"], ["first", "second"])   # oldest first for reading
        self.assertEqual(r[0]["recipient"], "u")
        self.assertEqual(r[0]["hours_left"], 23.0)

    def test_we_answered_last(self):
        self.assertEqual(self.run_([conv(m("m2", PAGE, 1), m("m1", "u", 2))]), [])

    def test_only_messages_after_our_reply(self):
        r = self.run_([conv(m("m3", "u", 1, "new"), m("m2", PAGE, 2), m("m1", "u", 3, "old"))])
        self.assertEqual(r[0]["messages"], ["new"])

    def test_window_closed(self):
        self.assertEqual(self.run_([conv(m("m1", "u", 25))]), [])

    def test_seen_skipped_until_new_message(self):
        self.assertEqual(self.run_([conv(m("m1", "u", 1))], seen={"m1"}), [])
        self.assertEqual(len(self.run_([conv(m("m2", "u", 0.5), m("m1", "u", 1))], seen={"m1"})), 1)


if __name__ == "__main__":
    unittest.main()
