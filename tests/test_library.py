"""2026-12-31 (Milos: "watching videos from kanal studio ... also videos that are not connected to accounts
yet, tests etc"): the "Watch videos" tab lists every made video; posted rows know which video they are."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401

from autopilot import handoff, publish_stats as ps, store

MEDIA = {"status": "ready", "files": {"x.mp4": {"asset_id": 5, "name": "x.mp4", "size": 2_000_000, "role": "video"}}}


def vid(i, profile="istorija", status="posted", **k):
    return {"id": i, "profile": profile, "title": i.upper(), "status": status, "file": f"ready/{i}.mp4", **k}


class Library(unittest.TestCase):
    def build(self, videos, channels=None):
        out = {"channels": channels or {}}
        with mock.patch.object(store, "tracker", return_value={"videos": videos}):
            ps.add_library(out)
        self.assertNotIn("notes", out)
        return out, {r["id"]: r for r in out["library"]}

    def test_groups(self):
        _, rows = self.build([
            vid("test", "none", "ready", media=MEDIA), vid("odd", "new-brand", "ready"), vid("made", status="ready"),
            vid("held", status="on-hold"), vid("out"), vid("no", status="dropped"), vid("no2", "none", "dropped"),
            {"id": "idea", "profile": "istorija", "title": "Idea", "status": "idea"}])
        self.assertEqual({k: r["group"] for k, r in rows.items()},
                         {"test": "none", "odd": "none", "made": "made", "held": "made", "out": "posted",
                          "no": "dropped", "no2": "dropped"})
        self.assertEqual(rows["test"]["dl"], {"asset": 5, "name": "x.mp4", "mb": 2.0})
        self.assertNotIn("dl", rows["odd"])
        self.assertTrue(rows["held"]["hold"])

    def test_posts_get_their_video_and_live_ones_count_as_posted(self):
        yt = lambda i: {"youtube": {"status": "scheduled", "id": i}}
        ch = {"istorija": {"youtube": [
            {"id": "A", "privacy": "public", "publish_at": None}, {"id": "B", "privacy": "private", "publish_at": "2099-01-01T10:00:00Z"},
            {"id": "C", "privacy": "private"}, {"id": "Z", "privacy": "public"}]}}
        out, rows = self.build([vid(i, status="scheduled", publish=yt(i.upper())) for i in "abc"], ch)
        self.assertEqual([r.get("vid") for r in out["channels"]["istorija"]["youtube"]], ["a", "b", "c", None])
        self.assertEqual([rows[i]["group"] for i in "abc"], ["posted", "made", "made"])


class HandoffTest(unittest.TestCase):
    """A test video can be handed over with no account and no caption, but never queued for posting."""

    def test_no_account(self):
        e = {"profile": "none", "title": "Test", "file": "t.mp4"}
        v = handoff.source_entry("t1", None, e)
        self.assertEqual(v["status"], "ready")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.mp4"
            f.write_bytes(b"x")
            self.assertEqual(handoff.video_json(v, {"t1.mp4": f})[0]["media"]["status"], "pending")
            with self.assertRaises(SystemExit):
                handoff.video_json({**v, "profile": "istorija"}, {"t1.mp4": f})
        for bad in ({"autopilot": True}, {"runner": "actions"}):
            with self.assertRaises(SystemExit):
                handoff.source_entry("t1", None, {**e, **bad})


@unittest.skipUnless(shutil.which("node"), "node not installed")
class VideoFunction(unittest.TestCase):
    def test_plays_library_videos_only_when_listed(self):
        fn = Path(__file__).resolve().parent.parent / "netlify" / "functions" / "video.js"
        js = """process.env.GITHUB_DISPATCH_TOKEN="t";
const S={planned:[{id:"a"}],library:[{id:"a",dl:{asset:1}},{id:"b",dl:{asset:2}},{id:"c"}],tiktok:[{id:"b",dl:{asset:3}}]};
global.fetch=async u=>u.includes("stats.json")?{json:async()=>S}:{status:302,headers:{get:()=>"https://f/"+u.split("/").pop()}};
const h=require(FN).handler,go=async q=>{const r=await h({queryStringParameters:q});return r.statusCode==302?r.headers.location:r.statusCode};
(async()=>console.log(JSON.stringify([await go({id:"a"}),await go({id:"b"}),await go({id:"b",for:"tiktok"}),await go({id:"c"}),await go({id:"x"})])))()
""".replace("FN", json.dumps(str(fn)))
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(r.stdout), ["https://f/1", "https://f/2", "https://f/3", 404, 404])


if __name__ == "__main__":
    unittest.main()
