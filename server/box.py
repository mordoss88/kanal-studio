#!/usr/bin/env python3
"""box: one small backend for several projects (2026-12-24, replaces GitHub Actions for scheduled work).

Standard library only (Python 3.11+). One process does:
- timer: each project's box.toml lists jobs with a cron line in that project's time zone
- job runner: every run gets a fresh checkout of the project, its secrets as env vars, a time limit and a log
- web API: start a job, read runs, and a small key/value store per project (docs in server/README.md)
- alerts: a project's `notify` command runs when a job starts failing and when it works again

  box serve                          the service (systemd starts it)
  box add NAME GIT_URL [--branch B]  register a project
  box secret NAME KEY < file         save a secret (stdin), shown to jobs as env var KEY
  box token NAME                     print the project's API token
  box run NAME JOB [key=value ...]   start a job now
  box runs [NAME] | box log RUN_ID | box jobs [NAME]

Projects share one Linux user, so only add repos you control: jobs of one project could read another's files.
"""
import argparse
import hmac
import json
import os
import re
import secrets as pysecrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import traceback
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

CONF = Path(os.environ.get("BOX_CONF", "/etc/box"))
ROOT = Path(os.environ.get("BOX_ROOT", "/srv/box"))
PORT = int(os.environ.get("BOX_PORT", "8080"))
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,60}$")
CATCH_UP = timedelta(minutes=10)     # after a restart, run slots missed in this window (once per job)
SYNC_EVERY = 300                     # seconds between checks for a changed box.toml
MAX_BODY, MAX_LOG = 1 << 20, 5 << 20
KEEP_DAYS = 30
UTC = timezone.utc


def now():
    return datetime.now(UTC)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- cron ----------

class Cron:
    """Five-field cron (minute hour day month weekday; lists, ranges, steps; 0 and 7 are Sunday)."""
    RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))

    def __init__(self, text):
        parts = text.split()
        if len(parts) != 5:
            raise ValueError(f"cron needs 5 fields: {text!r}")
        self.sets = [self._field(p, lo, hi) for p, (lo, hi) in zip(parts, self.RANGES)]
        if 7 in self.sets[4]:
            self.sets[4].add(0)
        self.any_day, self.any_dow = parts[2].startswith("*"), parts[4].startswith("*")
        self.any_hour = parts[1].startswith("*")

    @staticmethod
    def _field(text, lo, hi):
        out = set()
        for part in text.split(","):
            m = re.fullmatch(r"(\*|\d+)(?:-(\d+))?(?:/(\d+))?", part)
            if not m or (m[1] == "*" and m[2]):
                raise ValueError(f"bad cron field {text!r}")
            step = int(m[3] or 1)
            a = lo if m[1] == "*" else int(m[1])
            b = hi if m[1] == "*" or (m[3] and not m[2]) else int(m[2] or m[1])
            if step < 1 or not lo <= a <= b <= hi:
                raise ValueError(f"bad cron field {text!r}")
            out.update(range(a, b + 1, step))
        return out

    def matches(self, t):
        """t: aware local datetime. In autumn's repeated hour, fixed-hour jobs run only the first time."""
        if t.fold and not self.any_hour:
            return False
        mi, h, d, mo, dow = self.sets
        if t.minute not in mi or t.hour not in h or t.month not in mo:
            return False
        day, week = t.day in d, (t.isoweekday() % 7) in dow
        return (day and week) if self.any_day or self.any_dow else (day or week)


# ---------- config ----------

def parse_config(text):
    c = tomllib.loads(text)
    tz = ZoneInfo(c.get("timezone", "UTC"))
    jobs = {}
    for name, j in (c.get("jobs") or {}).items():
        if not NAME.match(name):
            raise ValueError(f"bad job name {name!r}")
        if not isinstance(j.get("run"), str):
            raise ValueError(f"job {name}: 'run' is missing")
        jobs[name] = {"run": j["run"], "cron": [Cron(x) for x in ([j["cron"]] if isinstance(j.get("cron"), str) else j.get("cron", []))],
                      "cron_text": j.get("cron", ""), "timeout": float(j.get("timeout", 15)) * 60,
                      "lock": j.get("lock") or f"job:{name}", "inputs": list(j.get("inputs", []))}
    return {"tz": tz, "jobs": jobs, "notify": c.get("notify")}


def project_names():
    return sorted(p.stem for p in (CONF / "projects").glob("*.json"))


def project_file(name):
    return CONF / "projects" / f"{name}.json"


def load_secrets(name):
    try:
        return json.loads((CONF / "secrets" / f"{name}.json").read_text())
    except FileNotFoundError:
        return {}


def secret_words(sec):
    """Every secret value, and every string inside a JSON secret, so logs can hide them."""
    words = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            words.update(w for w in (x, *x.splitlines()) if len(w) >= 12)
    for v in sec.values():
        walk(v)
        try:
            walk(json.loads(v))
        except (ValueError, TypeError):
            pass
    return sorted(words, key=len, reverse=True)


def git_env(sec):
    """Let git use the project's GH_TOKEN for github.com without writing it to disk or the command line."""
    env = {"GIT_TERMINAL_PROMPT": "0"}
    if sec.get("GH_TOKEN"):
        env |= {"GH_TOKEN": sec["GH_TOKEN"], "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "credential.https://github.com.helper",
                "GIT_CONFIG_VALUE_0": '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'}
    return env


# ---------- database ----------

class DB:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.c = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript("""
          CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, project TEXT, job TEXT, cause TEXT, inputs TEXT,
            status TEXT, queued TEXT, started TEXT, finished TEXT, code INTEGER);
          CREATE INDEX IF NOT EXISTS runs_by_job ON runs(project, job, id);
          CREATE TABLE IF NOT EXISTS kv(project TEXT, key TEXT, value TEXT, updated TEXT, PRIMARY KEY(project, key));
          CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);""")

    def q(self, sql, *a):
        with self.lock:
            return [dict(r) for r in self.c.execute(sql, a).fetchall()]

    def insert(self, sql, *a):
        with self.lock:
            return self.c.execute(sql, a).lastrowid

    def backup(self, path):
        with self.lock, sqlite3.connect(path) as b:
            self.c.backup(b)
        b.close()


# ---------- the service ----------

class Box:
    def __init__(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.db = DB(ROOT / "box.db")
        self.conf, self.errors = {}, {}
        self.locks, self.guard = {}, threading.Lock()
        self.stopping = threading.Event()
        self.threads = set()
        self.last_tick = None
        for r in self.db.q("SELECT id FROM runs WHERE status IN ('queued','running')"):   # killed with the last process
            self.db.q("UPDATE runs SET status='lost', finished=? WHERE id=?", iso(now()), r["id"])

    def _lock(self, key):
        with self.guard:
            return self.locks.setdefault(key, threading.Lock())

    def dir(self, name):
        d = ROOT / "projects" / name
        for sub in ("data", "logs"):
            (d / sub).mkdir(parents=True, exist_ok=True)
        return d

    def sync(self, name):
        """Fetch the project and reload box.toml. If GitHub is down, keep going with the last good copy."""
        p = json.loads(project_file(name).read_text())
        mirror = self.dir(name) / "mirror.git"
        env = {**os.environ, **git_env(load_secrets(name))}
        with self._lock(f"git:{name}"):
            try:
                if not mirror.exists():
                    tmp = mirror.with_suffix(".new")
                    shutil.rmtree(tmp, ignore_errors=True)
                    self._git(["clone", "-q", "--mirror", p["url"], str(tmp)], env)
                    tmp.rename(mirror)
                else:
                    self._git(["-C", str(mirror), "remote", "update", "--prune"], env)
                self.errors.pop(f"{name}:git", None)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                self.errors[f"{name}:git"] = "could not fetch the project (using the last copy)"
                print(f"{name}: git: {e}", flush=True)
                if not mirror.exists():
                    return
            try:
                self.conf[name] = parse_config(self._git(["-C", str(mirror), "show", f"{p['branch']}:box.toml"], env))
                self.errors.pop(f"{name}:config", None)
            except (RuntimeError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.errors[f"{name}:config"] = "box.toml is missing or wrong (using the last good one)"
                print(f"{name}: box.toml: {e}", flush=True)

    @staticmethod
    def _git(args, env):
        r = subprocess.run(["git", *args], capture_output=True, text=True, env=env, timeout=300)
        if r.returncode:
            raise RuntimeError(r.stderr.strip()[-500:])
        return r.stdout

    def start(self, name, job, cause, inputs=None):
        """Queue a run. One waiting or running copy per job: a second start with the same inputs returns that run."""
        inputs = inputs or {}
        spec = self.conf[name]["jobs"][job]
        bad = set(inputs) - set(spec["inputs"])
        if bad:
            raise ValueError(f"unknown inputs: {', '.join(sorted(bad))}")
        if any(not isinstance(v, str) or len(v) > 500 or "\0" in v for v in inputs.values()):
            raise ValueError("inputs must be short text")
        text = json.dumps(inputs, sort_keys=True)
        with self.guard:
            if self.stopping.is_set():
                raise ValueError("the server is restarting")
            old = self.db.q("SELECT id FROM runs WHERE project=? AND job=? AND inputs=? AND status IN ('queued','running')",
                            name, job, text)
            if old:
                return old[0]["id"], False
            rid = self.db.insert("INSERT INTO runs(project,job,cause,inputs,status,queued) VALUES(?,?,?,?,'queued',?)",
                                 name, job, cause, text, iso(now()))
            t = threading.Thread(target=self._run, args=(name, job, rid, spec, inputs, cause), daemon=True)
            self.threads.add(t)
        t.start()
        return rid, True

    def _run(self, name, job, rid, spec, inputs, cause):
        status, code = "failed", None
        try:
            with self._lock(f"{name}:{spec['lock']}"):
                if self.stopping.is_set():
                    status = "cancelled"
                    return
                self.db.q("UPDATE runs SET status='running', started=? WHERE id=?", iso(now()), rid)
                self.sync(name)
                status, code = self._execute(name, job, rid, spec, inputs, {"BOX_CAUSE": cause})
        except Exception:  # noqa: BLE001  one broken run must not stop the service
            traceback.print_exc()
        finally:
            self.db.q("UPDATE runs SET status=?, code=?, finished=? WHERE id=?", status, code, iso(now()), rid)
            try:
                if status != "cancelled":
                    self._notify(name, job, rid, status)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            with self.guard:
                self.threads.discard(threading.current_thread())

    def _execute(self, name, job, rid, spec, inputs, extra=None, log_name=None):
        d = self.dir(name)
        sec = load_secrets(name)
        p = json.loads(project_file(name).read_text())
        work = Path(tempfile.mkdtemp(prefix=f"{name}-{job}-", dir=ROOT / "tmp"))
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(d / "data"), "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1",
               **{k: v for k, v in sec.items() if k != "BOX_API_TOKEN"}, **git_env(sec),
               "BOX": "1", "BOX_PROJECT": name, "BOX_JOB": job, "BOX_RUN_ID": str(rid), "BOX_DATA": str(d / "data"),
               "BOX_TMP": str(work / "tmp"), **{f"INPUT_{k.upper()}": v for k, v in inputs.items()}, **(extra or {})}
        words = secret_words(sec)
        log = d / "logs" / f"{log_name or rid}.log"
        try:
            (work / "tmp").mkdir()
            with self._lock(f"git:{name}"):
                self._git(["clone", "-q", "--branch", p["branch"], str(d / "mirror.git"), str(work / "repo")], {**os.environ})
            self._git(["-C", str(work / "repo"), "remote", "set-url", "origin", p["url"]], {**os.environ})
            with open(log, "w", encoding="utf-8") as out:
                proc = subprocess.Popen(["bash", "-eo", "pipefail", "-c", spec["run"]], cwd=work / "repo", env=env, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        errors="replace", start_new_session=True)
                timed_out = threading.Event()

                def kill():
                    timed_out.set()
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                timer = threading.Timer(spec["timeout"], kill)
                timer.start()
                size = 0
                try:
                    for line in proc.stdout:
                        for w in words:
                            line = line.replace(w, "***")
                        size += len(line)
                        if size < MAX_LOG:
                            out.write(line)
                            out.flush()
                    proc.wait()
                finally:
                    timer.cancel()
                if timed_out.is_set():
                    out.write(f"\nStopped: ran longer than {spec['timeout'] / 60:g} minutes.\n")
                    return "timeout", None
                return ("ok" if proc.returncode == 0 else "failed"), proc.returncode
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _notify(self, name, job, rid, status):
        """Once when a job starts failing, once when it works again."""
        cmd = self.conf[name]["notify"]
        prev = self.db.q("SELECT status FROM runs WHERE project=? AND job=? AND id<? AND status IN ('ok','failed','timeout')"
                         " ORDER BY id DESC LIMIT 1", name, job, rid)
        was_bad, bad = bool(prev) and prev[0]["status"] != "ok", status != "ok"
        if not cmd or was_bad == bad:
            return
        try:
            tail = "\n".join((self.dir(name) / "logs" / f"{rid}.log").read_text().splitlines()[-25:])[-4000:]
        except FileNotFoundError:
            tail = ""
        spec = {"run": cmd, "timeout": 300}
        self._execute(name, job, rid, spec, {}, {"BOX_EVENT": "failed" if bad else "recovered", "BOX_STATUS": status,
                                                 "BOX_LOG_TAIL": tail}, log_name=f"{rid}-notify")

    # timer
    def due(self, name, since, until):
        """Jobs with a cron minute in (since, until], each at most once."""
        c = self.conf[name]
        first = since.replace(second=0, microsecond=0) + timedelta(minutes=1)
        minutes = []
        while first <= until:
            minutes.append(first.astimezone(c["tz"]))
            first += timedelta(minutes=1)
        return [j for j, s in c["jobs"].items() if any(x.matches(m) for m in minutes for x in s["cron"])]

    def tick(self, t=None):
        t = t or now()
        row = self.db.q("SELECT value FROM meta WHERE key='last_tick'")
        last = datetime.fromisoformat(row[0]["value"]) if row else t.replace(second=0, microsecond=0) - timedelta(minutes=1)
        last = max(last, t - CATCH_UP)
        self.db.q("INSERT INTO meta VALUES('last_tick',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", t.isoformat())
        for name in list(self.conf):
            for job in self.due(name, last, t):
                try:
                    self.start(name, job, "timer")
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
        self.last_tick = t

    def housekeeping(self):
        (ROOT / "backups").mkdir(exist_ok=True)
        self.db.backup(ROOT / "backups" / f"box-{now():%a}.db")   # one per weekday
        cut = now() - timedelta(days=KEEP_DAYS)
        self.db.q("DELETE FROM runs WHERE finished < ?", iso(cut))
        for f in (ROOT / "projects").glob("*/logs/*.log"):
            if f.stat().st_mtime < cut.timestamp():
                f.unlink()

    def sync_loop(self):
        while not self.stopping.is_set():
            for name in project_names():
                try:
                    self.sync(name)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
            for gone in set(self.conf) - set(project_names()):
                self.conf.pop(gone)
            self.stopping.wait(SYNC_EVERY)

    def timer_loop(self):
        cleaned = None
        while not self.stopping.is_set():
            try:
                self.tick()
                if cleaned != now().date():
                    self.housekeeping()
                    cleaned = now().date()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self.stopping.wait(60 - time.time() % 60 + 0.5)

    def serve(self):
        shutil.rmtree(ROOT / "tmp", ignore_errors=True)
        (ROOT / "tmp").mkdir(parents=True)
        for name in project_names():
            try:
                self.sync(name)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        httpd = ThreadingHTTPServer(("127.0.0.1", PORT), handler(self))
        httpd.daemon_threads = True
        for f in (self.timer_loop, self.sync_loop, httpd.serve_forever):
            threading.Thread(target=f, daemon=True).start()
        print(f"box: serving {', '.join(self.conf) or 'no projects yet'} on 127.0.0.1:{PORT}", flush=True)
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: self.stopping.set())
        while not self.stopping.wait(1):
            pass
        # Let running jobs finish: a post cut off halfway could go out twice (systemd waits up to TimeoutStopSec)
        while True:
            with self.guard:
                left = list(self.threads)
            if not left:
                break
            left[0].join(1)
        httpd.shutdown()


# ---------- web API ----------

def handler(box):
    class H(BaseHTTPRequestHandler):
        server_version, sys_version = "box", ""
        timeout = 30

        def log_message(self, *a):
            pass

        def out(self, code, body, ctype="application/json"):
            data = body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def go(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0 or n > MAX_BODY:
                    self.close_connection = True
                    return self.out(413, {"error": "too large"})
                raw = self.rfile.read(n)
                u = urlparse(self.path)
                parts = [unquote(x) for x in u.path.strip("/").split("/")]
                if parts == ["health"]:
                    late = box.last_tick is None or now() - box.last_tick > timedelta(minutes=3)
                    ok = not late and not box.errors
                    return self.out(200 if ok else 503, {"ok": ok, "last_tick": box.last_tick and iso(box.last_tick)})
                name = parts[0]
                want = load_secrets(name).get("BOX_API_TOKEN") if NAME.match(name) else None
                got = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                if not want or not hmac.compare_digest(want.encode(), got.encode()):
                    return self.out(401, {"error": "wrong project or token"})
                if name not in box.conf:
                    return self.out(503, {"error": "project not loaded yet"})
                return self.route(name, parts[1:], parse_qs(u.query), raw)
            except ValueError as e:
                return self.out(400, {"error": str(e)})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                return self.out(500, {"error": "server error"})

        def route(self, name, p, query, raw):
            m, db = self.command, box.db
            if m == "GET" and p == ["jobs"]:
                return self.out(200, {j: {"cron": s["cron_text"], "inputs": s["inputs"]} for j, s in box.conf[name]["jobs"].items()})
            if m == "POST" and len(p) == 3 and p[0] == "jobs" and p[2] == "run":
                if p[1] not in box.conf[name]["jobs"]:
                    return self.out(404, {"error": "no such job"})
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict) or not isinstance(body.get("inputs", {}), dict):
                    raise ValueError("body must be {\"inputs\": {...}}")
                rid, new = box.start(name, p[1], "api", body.get("inputs"))
                return self.out(202 if new else 200, {"run": rid, "new": new})
            if m == "GET" and p == ["runs"]:
                job = query.get("job", ["%"])[0]
                return self.out(200, db.q("SELECT * FROM runs WHERE project=? AND job LIKE ? ORDER BY id DESC LIMIT 50", name, job))
            if m == "GET" and len(p) in (2, 3) and p[0] == "runs" and p[1].isdigit():
                r = db.q("SELECT * FROM runs WHERE project=? AND id=?", name, int(p[1]))
                if not r or (len(p) == 3 and p[2] != "log"):
                    return self.out(404, {"error": "no such run"})
                if len(p) == 2:
                    return self.out(200, r[0])
                f = box.dir(name) / "logs" / f"{int(p[1])}.log"
                return self.out(200, f.read_text() if f.exists() else "", "text/plain")
            if p and p[0] == "data":
                return self.data(name, "/".join(p[1:]), query, raw)
            return self.out(404, {"error": "not found"})

        def data(self, name, key, query, raw):
            db, m = box.db, self.command
            if not key:
                if m != "GET":
                    return self.out(405, {"error": "GET only"})
                pre = query.get("prefix", [""])[0]
                return self.out(200, db.q("SELECT key, updated FROM kv WHERE project=? AND substr(key,1,?)=? ORDER BY key LIMIT 1000",
                                          name, len(pre), pre))
            if len(key) > 200:
                raise ValueError("key too long")
            if m == "PUT":
                val = json.dumps(json.loads(raw), ensure_ascii=False)
                db.q("INSERT INTO kv VALUES(?,?,?,?) ON CONFLICT(project,key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                     name, key, val, iso(now()))
                return self.out(200, {"saved": key})
            if m == "DELETE":
                db.q("DELETE FROM kv WHERE project=? AND key=?", name, key)
                return self.out(200, {"deleted": key})
            if m == "GET":
                r = db.q("SELECT value FROM kv WHERE project=? AND key=?", name, key)
                return self.out(200, r[0]["value"]) if r else self.out(404, {"error": "no such key"})
            return self.out(405, {"error": "method"})

        do_GET = do_POST = do_PUT = do_DELETE = go
    return H


# ---------- command line ----------

def write_private(path, data):
    """root:box 0640 on the server (the service reads, only root writes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    if os.geteuid() == 0 and CONF == Path("/etc/box"):
        shutil.chown(tmp, "root", "box")
        os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def save_secret(name, key, value):
    write_private(CONF / "secrets" / f"{name}.json", {**load_secrets(name), key: value})


def call(name, path, method="GET", body=None):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/{name}/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + load_secrets(name).get("BOX_API_TOKEN", "")})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{e.code}: {e.read().decode()}")
    except urllib.error.URLError as e:
        raise SystemExit(f"box is not running? {e.reason}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    a = sub.add_parser("add")
    a.add_argument("name")
    a.add_argument("url")
    a.add_argument("--branch", default="main")
    s = sub.add_parser("secret")
    s.add_argument("name")
    s.add_argument("key")
    sub.add_parser("token").add_argument("name")
    r = sub.add_parser("run")
    r.add_argument("name")
    r.add_argument("job")
    r.add_argument("inputs", nargs="*")
    for c in ("runs", "jobs"):
        sub.add_parser(c).add_argument("name", nargs="?")
    sub.add_parser("log").add_argument("run", type=int)
    x = ap.parse_args(argv)
    if getattr(x, "name", None) and not NAME.match(x.name):
        raise SystemExit("project names: small letters, digits and -")
    if x.cmd not in ("serve", "add") and getattr(x, "name", None) and x.name not in project_names():
        raise SystemExit(f"no project {x.name}; known: {', '.join(project_names()) or 'none'}")
    if x.cmd == "serve":
        Box().serve()
    elif x.cmd == "add":
        write_private(project_file(x.name), {"url": x.url, "branch": x.branch})
        if not load_secrets(x.name).get("BOX_API_TOKEN"):
            save_secret(x.name, "BOX_API_TOKEN", pysecrets.token_urlsafe(32))
        print(f"added {x.name}; its jobs load within 5 minutes")
    elif x.cmd == "secret":
        if not KEY.match(x.key) or x.key.startswith("BOX_") or x.key in ("PATH", "HOME"):
            raise SystemExit("secret names: CAPITALS_AND_DIGITS, not starting with BOX_")
        if sys.stdin.isatty():
            print("Paste the value, then press Enter and Ctrl+D:", file=sys.stderr)
        val = sys.stdin.read().strip()
        if not val:
            raise SystemExit("empty value, nothing saved")
        save_secret(x.name, x.key, val)
        print(f"saved {x.key} for {x.name}")
    elif x.cmd == "token":
        print(load_secrets(x.name)["BOX_API_TOKEN"])
    elif x.cmd == "run":
        if any("=" not in i for i in x.inputs):
            raise SystemExit("inputs look like key=value")
        print(call(x.name, f"jobs/{x.job}/run", "POST", {"inputs": dict(i.split("=", 1) for i in x.inputs)}))
    elif x.cmd in ("runs", "jobs"):
        for n in [x.name] if x.name else project_names():
            d = json.loads(call(n, x.cmd))
            if x.cmd == "jobs":
                for j, i in d.items():
                    print(f"{n:<16} {j:<14} {i['cron'] or '(only on request)'}")
            else:
                for i in d[:20]:
                    print(f"{i['id']:>6} {n:<16} {i['job']:<14} {i['status']:<9} {i['started'] or i['queued']} {i['cause']}")
    elif x.cmd == "log":
        for f in (ROOT / "projects").glob(f"*/logs/{x.run}.log"):
            print(f.read_text(), end="")


if __name__ == "__main__":
    main()
