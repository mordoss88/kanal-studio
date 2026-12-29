"""Offline test of the step 1-2 backend: data/videos store, handoff, ingest.
Uses local git repos (a bare 'origin' and clones) and a fake gh CLI."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import handoff, ingest, store


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Backend(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.origin = self.tmp / "origin.git"
        sh(self.tmp, "git", "init", "--bare", "-b", "main", str(self.origin))
        self.work = self.clone("work", init=True)
        self.root = self.tmp / "project"
        (self.root / "ready").mkdir(parents=True); (self.root / "captions").mkdir()
        (self.root / "ready" / "v1.mp4").write_bytes(b"video-1" * 100)
        (self.root / "ready" / "v1-tt.mp4").write_bytes(b"tiktok-1" * 50)
        (self.root / "captions" / "v1.txt").write_text("Naslov\nopis #istorija\n", encoding="utf-8")
        self.tracker = self.root / "tracker" / "tracker.json"
        self.entries = {
            "v1": {"id": "v1", "profile": "istorija", "title": "V1", "file": "ready/v1.mp4",
                   "file_tiktok": "ready/v1-tt.mp4", "caption_file": "captions/v1.txt", "status": "ready"},
            "v2": {"id": "v2", "profile": "istorija", "title": "V2", "file": "ready/v1.mp4", "caption": "c2",
                   "status": "idea"}}
        # the retired tracker.json still lies around in project files: nothing may read or write it
        store.save_json(self.tracker, {"videos": [{"id": "v1", "profile": "istorija", "status": "posted",
                                                   "caption": "OLD TRACKER COPY"},
                                                  {"id": "only-in-tracker", "profile": "istorija"}]})
        self.tracker_bytes = self.tracker.read_bytes()
        self.use(self.work)

    def clone(self, name, init=False):
        d = self.tmp / name
        if init:
            d.mkdir()
            sh(d, "git", "init", "-b", "main")
            (d / "data" / "videos").mkdir(parents=True)
            (d / "data" / "videos" / ".gitkeep").write_text("")
            sh(d, "git", "add", "."); sh(d, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")
            sh(d, "git", "remote", "add", "origin", str(self.origin)); sh(d, "git", "push", "origin", "main")
        else:
            sh(self.tmp, "git", "clone", "-q", str(self.origin), str(d))
        sh(d, "git", "config", "user.name", "t"); sh(d, "git", "config", "user.email", "t@t")
        return d

    def use(self, repo):
        for p in getattr(self, "_patches", []):
            p.stop()
        data = repo / "data"
        self._patches = [mock.patch.object(store, k, v) for k, v in {
            "ROOT": self.root, "TRACKER": self.tracker, "DATA": data, "VIDEOS_DIR": data / "videos",
            "TRACKER_EXTRA": data / "tracker_extra.json"}.items()]
        for p in self._patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._patches])

    # ---------- one list ----------
    def test_tracker_json_is_never_read_or_written(self):
        store.save_json(self.work / "data/videos/v1.json", {"id": "v1", "profile": "istorija", "status": "scheduled"})
        store.save_json(self.work / "data/videos/v3.json", {"id": "v3", "profile": "istorija"})
        self.assertEqual([v["id"] for v in store.tracker()["videos"]], ["v1", "v3"])
        self.assertEqual(store.find_video("v1")["status"], "scheduled")
        with self.assertRaises(SystemExit):
            store.find_video("only-in-tracker")
        store.record_publish("v1", "facebook", {"status": "published"})
        self.assertEqual(store.load_json(self.work / "data/videos/v1.json")["publish"]["facebook"]["status"], "published")
        self.assertEqual(self.tracker.read_bytes(), self.tracker_bytes)

    def test_from_file_makes_and_updates_without_wiping_results(self):
        with self.assertRaises(SystemExit):          # not in data/videos and no entry given
            handoff.handoff("v2", push=False)
        handoff.handoff("v2", push=False, entry=self.entries["v2"])
        path = self.work / "data/videos/v2.json"
        v = store.load_json(path)
        self.assertEqual((v["caption"], v["status"]), ("c2", "idea"))
        store.save_json(path, {**v, "runner": "actions", "status": "scheduled",
                               "publish": {"facebook": {"status": "published"}}})
        handoff.handoff("v2", push=False, entry={"caption": "new caption", "status": "scheduled",
                                                 "publish": {"facebook": {"status": "x"}, "tiktok": {"status": "manual"}}})
        v = store.load_json(path)
        self.assertEqual(v["caption"], "new caption")
        self.assertEqual(v["runner"], "actions")
        self.assertEqual(v["publish"], {"facebook": {"status": "published"}, "tiktok": {"status": "manual"}})
        with self.assertRaises(SystemExit):          # wrong id in the file
            handoff.handoff("v2", push=False, entry={"id": "other"})
        with self.assertRaises(SystemExit):          # unknown profile
            handoff.handoff("v7", push=False, entry={**self.entries["v2"], "id": "v7", "profile": "nope"})

    def test_bad_id(self):
        with self.assertRaises(SystemExit):
            store.video_file("../x")

    # ---------- step 2 ----------
    def test_handoff_then_ingest(self):
        out = handoff.handoff("v1", entry=self.entries["v1"])
        self.assertTrue(out["media_moves"] and out["pushed_main"])
        tip = sh(self.origin, "git", "rev-parse", "media-inbox")
        files = sh(self.origin, "git", "ls-tree", "-r", "--name-only", tip).splitlines()
        self.assertEqual(sorted(files), ["inbox/v1/v1-tiktok.mp4", "inbox/v1/v1.mp4"])
        main_json = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
        self.assertEqual(main_json["media"]["status"], "pending")
        self.assertEqual(main_json["caption"], "Naslov\nopis #istorija")
        # a second video in the inbox with no json on main must wait
        handoff.push_inbox(self.work, "v9", {"v9.mp4": self.root / "ready/v1.mp4"})

        runner = self.clone("runner")
        self.use(runner)
        releases = {}
        def fake_gh(*args, check=True):
            if args[0] == "api":
                tag = args[1].rsplit("/", 1)[1]
                return json.dumps({"assets": releases[tag]}) if tag in releases else None
            if args[:2] == ("release", "create"):
                releases[args[2]] = []; return ""
            if args[:2] == ("release", "upload"):
                p = Path(args[3]); lst = releases[args[2]]
                lst[:] = [a for a in lst if a["name"] != p.name] + [{"id": len(lst) + 1, "name": p.name,
                         "size": p.stat().st_size, "url": f"https://api/{p.name}", "browser_download_url": f"https://dl/{p.name}"}]
                return ""
            raise AssertionError(args)
        with mock.patch.object(ingest, "gh", fake_gh), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"}):
            res = ingest.ingest()
        self.assertEqual([d["video"] for d in res["done"]], ["v1"])
        self.assertEqual(res["waiting"][0]["video"], "v9")
        self.assertTrue(res["inbox_reset"])
        self.assertEqual(sorted(a["name"] for a in releases["media-v1"]), ["v1-tiktok.mp4", "v1.mp4"])
        v1 = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
        self.assertEqual(v1["media"]["status"], "ready")
        self.assertEqual(v1["media"]["files"]["v1-tiktok.mp4"]["role"], "tiktok")
        self.assertEqual(v1["media"]["files"]["v1.mp4"]["sha256"], handoff.sha256(self.root / "ready/v1.mp4"))
        tip = sh(self.origin, "git", "rev-parse", "media-inbox")
        self.assertEqual(sh(self.origin, "git", "ls-tree", "-r", "--name-only", tip), "inbox/v9/v9.mp4")
        self.assertEqual(sh(self.origin, "git", "rev-list", "--count", tip), "1")   # history dropped

        # same files again: no new media move, json stays ready
        self.use(self.work); sh(self.work, "git", "pull", "-q", "--rebase", "origin", "main")
        out = handoff.handoff("v1")
        self.assertFalse(out["media_moves"])
        self.assertEqual(store.load_json(self.work / "data/videos/v1.json")["media"]["status"], "ready")

    def test_ingest_leaves_a_video_handed_over_again_to_the_next_run(self):
        """2026-12-28: ta-zmaj142 was handed over again while its first copy was being ingested; the run failed
        with "Could not push". Now it leaves that video alone, still records the others, and the next run finishes."""
        handoff.handoff("v1", entry=self.entries["v1"])
        handoff.handoff("v2", entry=self.entries["v2"])
        runner = self.clone("runner")
        releases, again = {}, []
        def fake_gh(*args, check=True):
            if args[0] == "api":
                tag = args[1].rsplit("/", 1)[1]
                return json.dumps({"assets": releases[tag]}) if tag in releases else None
            if args[:2] == ("release", "create"):
                releases[args[2]] = []; return ""
            p, lst = Path(args[3]), releases[args[2]]
            lst[:] = [a for a in lst if a["name"] != p.name] + [{"id": 1, "name": p.name, "size": p.stat().st_size,
                     "url": "u", "browser_download_url": "d"}]
            if not again:   # the second handover lands during our first upload
                again.append(1)
                (self.root / "ready" / "v1.mp4").write_bytes(b"re-render" * 99)
                self.use(self.work)
                handoff.handoff("v1", entry={"title": "V1 new"})
                self.use(runner)
            return ""
        self.use(runner)
        with mock.patch.object(ingest, "gh", fake_gh), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"}), \
             mock.patch("time.sleep"):
            res = ingest.ingest()
            self.assertEqual([d["video"] for d in res["done"]], ["v2"])
            self.assertEqual([w["video"] for w in res["waiting"]], ["v1"])
            v1 = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
            self.assertEqual((v1["title"], v1["media"]["status"]), ("V1 new", "pending"))
            self.use(self.clone("runner2"))
            res = ingest.ingest()
        self.assertIn("v1", [d["video"] for d in res["done"]])
        self.assertTrue(res["inbox_reset"])
        v1 = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
        self.assertEqual(v1["media"]["status"], "ready")
        self.assertEqual(v1["media"]["files"]["v1.mp4"]["sha256"], handoff.sha256(self.root / "ready/v1.mp4"))

    def test_handover_again_from_a_clone_that_has_not_pulled(self):
        """The sending side of the same clash: main got the ingest and a post result, our clone still has "pending"."""
        handoff.handoff("v1", entry=self.entries["v1"])
        def ingested():   # what ingest and the robot write on main meanwhile
            d = self.clone(f"robot{len(list(self.tmp.iterdir()))}")
            p = d / "data/videos/v1.json"; v = store.load_json(p)
            v["media"] = {**v["media"], "status": "ready", "ingested": "x"}
            v["publish"] = {"facebook": {"status": "published"}}
            store.save_json(p, v); sh(d, "git", "commit", "-qam", "ingest v1"); sh(d, "git", "push", "-q", "origin", "main")
        ingested()
        with mock.patch("time.sleep"):
            handoff.handoff("v1", entry={"title": "same file, new title", "status": "scheduled",
                                         "publish": {"youtube": {"status": "scheduled"}}})
        v1 = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
        self.assertEqual((v1["title"], v1["status"]), ("same file, new title", "scheduled"))
        self.assertEqual(v1["media"]["status"], "ready")
        self.assertEqual(v1["publish"], {"facebook": {"status": "published"}, "youtube": {"status": "scheduled"}})
        # a different file: ours must win, so ingest takes the new one
        ingested()
        (self.root / "ready" / "v1.mp4").write_bytes(b"re-render" * 99)
        with mock.patch("time.sleep"):
            handoff.handoff("v1")
        v1 = json.loads(sh(self.origin, "git", "show", "main:data/videos/v1.json"))
        self.assertEqual(v1["media"]["status"], "pending")
        self.assertEqual(v1["media"]["files"]["v1.mp4"]["sha256"], handoff.sha256(self.root / "ready/v1.mp4"))
        self.assertEqual(v1["publish"]["facebook"]["status"], "published")
        self.assertEqual(sh(self.work, "git", "status", "--porcelain"), "")

    def test_dry_run_and_size_limit(self):
        out = handoff.handoff("v1", dry_run=True, entry=self.entries["v1"])
        self.assertFalse((self.work / "data/videos/v1.json").exists())
        self.assertIn("v1.mp4", out["files"])
        with mock.patch.object(handoff, "MAX_BYTES", 10), self.assertRaises(SystemExit):
            handoff.handoff("v1", dry_run=True, entry=self.entries["v1"])

    def test_push_main_wins_race_with_batch_handoff(self):
        """2026-12-13: ingest failed with "Could not push" while a batch handoff pushed main every ~5 s.
        Here another clone pushes main right before each of our first 5 pushes."""
        other = self.clone("other")
        real_git, moves = handoff.git, []
        def racing_git(repo, *args, **kw):
            if args[:1] == ("-c",) and "push" in args and len(moves) < 5:
                n = len(moves); moves.append(n)
                (other / "data/videos" / f"o{n}.json").write_text("{}")
                sh(other, "git", "add", "."); sh(other, "git", "commit", "-qm", f"other {n}")
                sh(other, "git", "pull", "-q", "--rebase", "origin", "main"); sh(other, "git", "push", "-q", "origin", "main")
            return real_git(repo, *args, **kw)
        a, b = self.work / "data/videos/a.json", self.work / "data/videos/b.json"
        a.write_text('{"id": "a"}'); b.write_text('{"id": "b"}')
        with mock.patch.object(handoff, "git", racing_git), mock.patch("time.sleep"):
            self.assertTrue(handoff.push_main(self.work, [a, b], "ingest 2 videos"))
        self.assertEqual(len(moves), 5)
        names = sh(self.origin, "git", "ls-tree", "--name-only", "main", "data/videos/").splitlines()
        self.assertTrue({"data/videos/a.json", "data/videos/b.json", "data/videos/o4.json"} <= set(names))
        self.assertEqual(sh(self.origin, "git", "log", "-1", "--format=%s", "main"), "ingest 2 videos")  # one commit

    def test_push_main_aborts_failed_rebase_and_gives_up(self):
        other = self.clone("other")
        (other / "data/videos/c.json").write_text('{"x": 1}')
        sh(other, "git", "add", "."); sh(other, "git", "commit", "-qm", "c"); sh(other, "git", "push", "-q", "origin", "main")
        c = self.work / "data/videos/c.json"; c.write_text('{"x": 2}')   # conflicts with origin
        with mock.patch("time.sleep") as slept, self.assertRaises(SystemExit) as e:
            handoff.push_main(self.work, c, "conflict", tries=3)
        self.assertIn("after 3 tries", str(e.exception))
        self.assertEqual(slept.call_count, 2)   # no wait after the last try
        self.assertFalse((self.work / ".git" / "rebase-merge").exists())   # rebase aborted, clone usable


    # ---------- step 3 ----------
    def test_runner_gate_skip_and_release_media(self):
        from autopilot import cli
        now = store.now_local().strftime("%Y-%m-%d %H:%M CET")
        base = {"profile": "istorija", "caption": "c", "scheduled": now, "status": "scheduled", "autopilot": True,
                "autopilot_platforms": ["instagram", "tiktok"]}
        store.save_json(self.work / "data/videos/a1.json", {**base, "id": "a1", "runner": "actions",
            "media": {"status": "ready", "files": {"a1.mp4": {"name": "a1.mp4", "size": 3, "role": "video",
                                                             "api_url": "https://api.example/assets/1"}}}})
        store.save_json(self.work / "data/videos/a2.json", {**base, "id": "a2", "file": "ready/v1.mp4"})
        with mock.patch.dict(os.environ, {"AUTOPILOT_RUNNER": "actions", "AUTOPILOT_SKIP": "tiktok"}):
            self.assertEqual([(d["video"], d["missing"]) for d in cli.due()], [("a1", ["instagram"])])
        due = {d["video"] for d in cli.due()}   # running copy (no runner set): only videos without a runner
        self.assertIn("a2", due); self.assertNotIn("a1", due)

        class Resp:
            def __enter__(s): return s
            def __exit__(s, *a): pass
            def raise_for_status(s): pass
            def iter_content(s, n): yield b"abc"
        got = {}
        def fake_get(url, headers=None, **kw):
            got.update(url=url, headers=headers); return Resp()
        with mock.patch.object(store, "MEDIA_CACHE", self.tmp / "cache"), mock.patch("requests.get", fake_get), \
             mock.patch.dict(os.environ, {"GH_TOKEN": "tok"}):
            path = store.media_path(store.find_video("a1"))
        self.assertEqual(path.read_bytes(), b"abc")
        self.assertEqual(got["headers"]["Accept"], "application/octet-stream")
        self.assertEqual(store.media_path(store.find_video("a2")), self.root / "ready/v1.mp4")
        self.assertIsNone(store.media_path({"id": "x", "file": "nope.mp4"}))

    def test_queue_runner(self):
        from autopilot import cli
        store.save_json(self.work / "data/videos/v1.json", self.entries["v1"])
        self.assertEqual(cli.set_queue("v1", True, "actions")["runner"], "actions")
        self.assertEqual(store.load_json(self.work / "data/videos/v1.json")["runner"], "actions")
        self.assertIsNone(cli.set_queue("v1", True, "")["runner"])


if __name__ == "__main__":
    unittest.main()
