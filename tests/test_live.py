"""Live dashboard numbers (2026-12-17): Netlify function live.js + the logins handed to it (live_keys.py)."""
import json
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import _env  # noqa: F401
from autopilot import live_keys, publish_stats, store

ROOT = Path(__file__).resolve().parents[1]


class Keys(unittest.TestCase):
    def setUp(self):
        self.acc = {
            "meta:istorija": {"page_id": "P1", "page_token": "PT1", "ig_user_id": "IG1"},
            "youtube:istorija": {"refresh_token": "RT"},
            "tiktok:istorija": {"refresh_token": "TR", "access_token": "TA", "access_expires_at": int(time.time()) + 23 * 3600},
        }
        store.save_json(store.SECRETS, {"apps": {}, "accounts": self.acc})

    def test_hands_over_access_tokens_only(self):
        with mock.patch.object(store, "channels", return_value={"istorija": {}, "kombend": {}}):
            keys = live_keys.build()
        k = keys["channels"]["istorija"]
        self.assertEqual(k["ig"], {"id": "IG1", "token": "PT1"})
        self.assertEqual(k["fb"], {"id": "P1", "token": "PT1"})
        self.assertEqual(k["yt"], {"refresh_token": "RT"})
        self.assertEqual(k["tt"]["token"], "TA")
        self.assertNotIn("TR", json.dumps(keys))          # TikTok refresh tokens never leave GitHub
        self.assertNotIn("kombend", keys["channels"])      # no logins, nothing to hand over
        self.assertEqual(keys["google"], {"client_id": "x", "client_secret": "x"})
        self.assertNotIn("PT1", live_keys.describe(keys))  # the log line has no tokens

    def test_tiktok_refreshed_when_short(self):
        self.acc["tiktok:istorija"]["access_expires_at"] = int(time.time()) + 3600
        store.save_json(store.SECRETS, {"apps": {}, "accounts": self.acc})
        from autopilot.publishers import tiktok
        with mock.patch.object(store, "channels", return_value={"istorija": {}}), \
                mock.patch.object(tiktok, "_token_request", return_value={
                    "access_token": "NEW", "refresh_token": "TR2", "expires_in": 86400}):
            keys = live_keys.build()
        self.assertEqual(keys["channels"]["istorija"]["tt"]["token"], "NEW")
        self.assertEqual(store.account("tiktok:istorija")["refresh_token"], "TR2")  # saved for the save step

    def test_scheduled_and_in_workflow(self):
        self.assertEqual(publish_stats.ALIASES["live-tick"], "live")
        self.assertIn("live-tick", publish_stats.SCHEDULES)
        self.assertIn("live-tick", publish_stats._function_zips())
        wf = (ROOT / ".github" / "workflows" / "stats.yml").read_text(encoding="utf-8")
        self.assertLess(wf.index("autopilot.live_keys"), wf.index("tiktok_tokens save"))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Function(unittest.TestCase):
    def test_live_function_offline(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "live_function_test.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
