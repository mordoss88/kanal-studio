"""server/box.py: cron, runs, secrets, API and alerts, with a throwaway git project."""
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp())
os.environ |= {"BOX_CONF": str(TMP / "etc"), "BOX_ROOT": str(TMP / "srv")}
spec = importlib.util.spec_from_file_location("box", ROOT / "server" / "box.py")
box = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box)
UTC, BG = timezone.utc, ZoneInfo("Europe/Belgrade")

TOML = '''
timezone = "Europe/Belgrade"
notify = 'echo "$BOX_EVENT $BOX_JOB $BOX_LOG_TAIL" >> "$BOX_DATA/notes"'
[jobs.hello]
cron = "0 12 * * *"
run = 'echo "hi $INPUT_WHO"; echo "$DEEP and $TOP"; pwd; git log --oneline | wc -l; env | grep -c BOX_API_TOKEN || true'
inputs = ["who"]
[jobs.flaky]
run = 'echo tail-line; test -e "$BOX_DATA/good"'
[jobs.slow]
run = "sleep 30"
timeout = 0.01
[jobs.a]
run = 'echo a-start >> "$BOX_DATA/order"; sleep 0.4; echo a-end >> "$BOX_DATA/order"'
lock = "x"
[jobs.b]
run = 'echo b-start >> "$BOX_DATA/order"; sleep 0.4; echo b-end >> "$BOX_DATA/order"'
lock = "x"
'''


def git(*a):
    subprocess.run(["git", "-C", str(TMP / "repo"), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


class CronTest(unittest.TestCase):
    def on(self, text, *t):
        return box.Cron(text).matches(datetime(*t, tzinfo=BG))

    def test_fields(self):
        self.assertTrue(self.on("1,16 7-9 * * *", 2026, 12, 24, 8, 16))
        self.assertFalse(self.on("1,16 7-9 * * *", 2026, 12, 24, 10, 16))
        self.assertTrue(self.on("*/15 * * * *", 2026, 12, 24, 10, 45))
        self.assertTrue(self.on("0 9 * * 5", 2026, 12, 25, 9, 0))       # a Friday
        self.assertTrue(self.on("0 9 * * 7", 2026, 12, 27, 9, 0))       # Sunday as 7
        self.assertTrue(self.on("0 9 1 * 5", 2026, 12, 25, 9, 0))       # day OR weekday, like cron
        for bad in ("* * * *", "60 * * * *", "*/0 * * * *", "a * * * *", "5-1 * * * *"):
            with self.assertRaises(ValueError):
                box.Cron(bad)

    def test_clock_change(self):
        c, t = box.Cron("30 2 * * *"), datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
        hits = [m for m in range(300) if c.matches((t + timedelta(minutes=m)).astimezone(BG))]
        self.assertEqual(len(hits), 1)   # 02:30 happens twice that night, the job runs once


class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (TMP / "repo").mkdir()
        git("init", "-q", "-b", "main")
        (TMP / "repo" / "box.toml").write_text(TOML)
        git("add", ".")
        git("commit", "-qm", "one")
        box.main(["add", "demo", str(TMP / "repo")])
        box.main(["add", "other", str(TMP / "repo")])
        box.save_secret("demo", "TOP", "top-secret-value-1")
        box.save_secret("demo", "TOKENS", json.dumps({"x": [{"t": "deep-secret-value-2"}]}))
        box.save_secret("demo", "DEEP", "deep-secret-value-2")
        cls.b = box.Box()
        (box.ROOT / "tmp").mkdir()
        cls.b.sync("demo")
        cls.b.sync("other")
        cls.http = box.ThreadingHTTPServer(("127.0.0.1", 0), box.handler(cls.b))
        box.threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.tok = box.load_secrets("demo")["BOX_API_TOKEN"]

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.b.db.c.close()

    def api(self, path, method="GET", body=None, tok=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.http.server_address[1]}/{path}", method=method,
                                   data=None if body is None else json.dumps(body).encode(),
                                   headers={"Authorization": "Bearer " + (self.tok if tok is None else tok)})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=10) as x:
                return x.status, x.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def wait(self):
        end = time.time() + 15
        while self.b.threads and time.time() < end:
            time.sleep(0.02)
        self.assertFalse(self.b.threads)

    def run_job(self, job, **inputs):
        rid, _ = self.b.start("demo", job, "test", inputs)
        self.wait()
        return self.b.db.q("SELECT * FROM runs WHERE id=?", rid)[0], (self.b.dir("demo") / "logs" / f"{rid}.log").read_text()

    def test_run_hides_secrets_and_cleans_up(self):
        run, log = self.run_job("hello", who="Milos")
        self.assertEqual(run["status"], "ok", log)
        self.assertIn("hi Milos\n*** and ***\n", log)
        self.assertTrue(log.rstrip().endswith("0"), "a job must not see the API token")
        self.assertEqual(list((box.ROOT / "tmp").iterdir()), [])

    def test_inputs_are_checked(self):
        with self.assertRaises(ValueError):
            self.b.start("demo", "hello", "test", {"PATH": "x"})

    def test_timeout_and_alert_once(self):
        self.assertEqual(self.run_job("slow")[0]["status"], "timeout")
        notes = self.b.dir("demo") / "data" / "notes"
        self.run_job("flaky")
        self.run_job("flaky")
        self.assertEqual(notes.read_text().count("failed flaky tail-line"), 1)
        (self.b.dir("demo") / "data" / "good").touch()
        self.run_job("flaky")
        self.assertEqual(notes.read_text().count("recovered flaky"), 1)

    def test_same_lock_never_overlaps_and_double_start_joins(self):
        a, new = self.b.start("demo", "a", "test")
        self.assertEqual(self.b.start("demo", "a", "test"), (a, False))
        self.b.start("demo", "b", "test")
        self.wait()
        order = (self.b.dir("demo") / "data" / "order").read_text().split()
        self.assertEqual([x[0] for x in order[::2]], [x[0] for x in order[1::2]], order)

    def test_timer_catches_up_once(self):
        t = datetime(2026, 12, 24, 11, 0, 5, tzinfo=UTC)   # 12:00 Belgrade
        self.assertEqual(self.b.due("demo", t - timedelta(minutes=5), t), ["hello"])
        self.assertEqual(self.b.due("demo", t, t + timedelta(minutes=5)), [])
        started = []
        orig, self.b.start = self.b.start, lambda n, j, c: started.append((n, j))
        try:
            self.b.tick(t - timedelta(minutes=1))
            self.b.tick(t + timedelta(minutes=6))
            self.b.tick(t + timedelta(minutes=7))
        finally:
            self.b.start = orig
        self.assertEqual(sorted(started), [("demo", "hello"), ("other", "hello")])

    def test_bad_config_keeps_the_last_good_one(self):
        (TMP / "repo" / "box.toml").write_text("[jobs.x]\ncron='nope'\nrun='x'")
        git("commit", "-qam", "bad")
        self.b.sync("demo")
        self.assertIn("hello", self.b.conf["demo"]["jobs"])
        self.assertIn("demo:config", self.b.errors)
        (TMP / "repo" / "box.toml").write_text(TOML)
        git("commit", "-qam", "good")
        self.b.sync("demo")
        self.assertNotIn("demo:config", self.b.errors)

    def test_api(self):
        self.assertEqual(self.api("demo/jobs", tok="wrong")[0], 401)
        self.assertEqual(self.api("other/jobs")[0], 401)        # one project's token does not open another
        self.assertEqual(self.api("nope/jobs", tok="")[0], 401)
        self.assertEqual(self.api("../etc/jobs")[0], 401)
        code, body = self.api("demo/jobs/hello/run", "POST", {"inputs": {"who": "api"}})
        self.assertEqual(code, 202)
        self.wait()
        self.assertIn("hi api", self.api(f"demo/runs/{json.loads(body)['run']}/log")[1])
        self.assertEqual(self.api("demo/jobs/hello/run", "POST", {"inputs": {"bad": "x"}})[0], 400)
        self.assertEqual(self.api("demo/jobs/none/run", "POST")[0], 404)
        self.assertEqual(self.api("demo/data/a/b", "PUT", {"n": "č"})[0], 200)
        self.assertEqual(json.loads(self.api("demo/data/a/b")[1]), {"n": "č"})
        self.assertEqual([r["key"] for r in json.loads(self.api("demo/data?prefix=a/")[1])], ["a/b"])
        self.assertEqual(self.api("other/data/a/b", tok=box.load_secrets("other")["BOX_API_TOKEN"])[0], 404)
        self.api("demo/data/a/b", "DELETE")
        self.assertEqual(self.api("demo/data/a/b")[0], 404)


class KanalJobs(unittest.TestCase):
    def test_box_toml_and_scripts(self):
        c = box.parse_config((ROOT / "box.toml").read_text(encoding="utf-8"))
        self.assertEqual({c["jobs"][j]["lock"] for j in ("post", "early", "post-now", "stats")}, {"logins"})
        for f in [*(ROOT / "server").glob("*.sh"), *(ROOT / "server" / "jobs").glob("*.sh")]:
            subprocess.run(["bash", "-n", str(f)], check=True)

    def test_due_rule_matches_the_netlify_one(self):
        import _env  # noqa: F401
        from autopilot import due
        at = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
        row = [{"id": "v", "at": "2026-12-24T12:00:00Z", "post": True, "tiktok": True}]
        times = [at + timedelta(minutes=m) for m in range(-120, 420)]
        js = subprocess.run(["node", "-e", """
          const {decide} = require(process.argv[1]); const a = JSON.parse(process.argv[2]);
          console.log(JSON.stringify(a.t.map(t => ["post","early"].map(m => decide(m, new Date(t), {generated: t, slots: a.s}, null)))))""",
                             str(ROOT / "netlify" / "functions" / "post-run.js"),
                             json.dumps({"t": [box.iso(t) for t in times], "s": row})], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(js.stdout), [[due.why_run(m, row, t) for m in ("post", "early")] for t in times])


if __name__ == "__main__":
    unittest.main()
