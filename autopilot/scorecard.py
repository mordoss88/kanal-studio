"""Scorecard: learn which themes, styles and formats get views, score planned videos, and track how
good the guesses get (Milos 2027-01-01: "system to prioritize most likely better videos sooner ... keep
improving that skill based on views and track that progress, along with what is successful and what is
not, based on themes, ideas, video style etc").

  python3 -m autopilot.scorecard                  # print the report (reads the live stats.json + history.json)
  python3 -m autopilot.scorecard --save           # also write data/scorecard/{report.json,report.md,log.json}
  python3 -m autopilot.scorecard --stats F --history F   # local copies instead of the dashboard's
  python3 -m autopilot.scorecard --score ID       # why one video gets its score

How it works, in plain words:
  1. Every post gets "views at 7 days" (history.json curve; a post older than the curve uses its total
     now; a post 2-7 days old is projected from its 48 h views). Younger than 48 h = still waiting.
  2. Each post is compared with the normal post of the SAME channel and platform (median of the last
     90 days): 1.0x = normal, 3x = three times normal. One video = the average over its platforms, so a
     video that skipped TikTok isn't punished for it.
  3. Each video gets tags in four groups: theme (what it is about), style (how it looks), format
     (how the story is built) and length. Tags are guessed from the id, title and series; a "score_tags" dict
     on the video (data/videos/<id>.json) overrides the guess, e.g. "tags": {"style": "cel-shade-3d"}.
  4. A small ridge regression (pure Python) learns how much each tag moves the multiple. A planned
     video's score = its channel's normal views x the learned multiple of its tags. Grade A = 2x
     normal or more, B = 1-2x, C = 0.5-1x, D = under half.
  5. The FIRST score a video gets before it goes live is frozen in data/scorecard/log.json. Once it is
     7 days old, the real multiple is written next to it, so each week shows how good the guesses were
     (rank agreement and "did the A/B picks beat the C/D picks"). That is the progress number.
"""
import argparse
import datetime as dt
import json
import math
import re
import statistics
import sys
import urllib.request

from . import store

SITE = "https://autopilot-istorija.netlify.app/stats-x7k2"
OUT = store.DATA / "scorecard"
MODEL_VERSION = 1
BASE_DAYS = 90          # window for "normal views" per channel + platform
D7 = 7 * 24
H48 = 48
RIDGE = 2.0             # how strongly tag effects are pulled to 0 when a tag has few videos
MIN_N = 2               # tags with fewer scored videos are shown but marked "too few"

# profile in data/videos -> channel key in stats.json
CHANNEL = {"istorija": "istorija", "poljoprivreda": "poljoprivreda", "kombend": "poljoprivreda",
           "lovelies": "lovelies", "kiki": "lovelies", "tractoranatomy": "tractoranatomy",
           "jugolab": "jugolab"}
NAMES = {"istorija": "Istorija", "poljoprivreda": "Poljo", "lovelies": "Kiki Tells", "tractoranatomy":
         "Tractor Anatomy", "jugolab": "Jugo Lab"}

SCANDAL = re.compile(r"orgij|ljubavnic|prostitut|blud|harem|kraljic|kralj|princ|knez|seks|muškost|muskost|"
                     r"zaveo|špijun|spijun|ćerk|cerk|udaj|ubi|puca|tuča|tuca|mito|afera|otima|kokain|ludnic", re.I)
MACHINE = re.compile(r"\bimt\b|rakovic|tomo|ursus|zmaj|belarus|mtz|traktor|kombajn|zetor|sejalic|plug", re.I)
FOREIGN = re.compile(r"belarus|mtz|ursus|zetor|kontinent|deere|fendt|massey", re.I)


def _f(v):
    return " ".join(str(v.get(k) or "") for k in ("id", "title", "series", "format")).lower()


def guess_tags(v):
    """Best guess of theme / style / format / length for one video (data/videos entry)."""
    t = _f(v)
    ch = CHANNEL.get(v.get("profile"), v.get("profile"))
    tags = {}
    # ---- theme: what it is about
    if ch == "istorija":
        tags["theme"] = "history-scandal" if SCANDAL.search(t) else "history-quiet"
    elif ch == "lovelies":
        tags["theme"] = "drama" if v["id"].startswith(("kh", "kfb")) else "kiki-other"
    elif re.search(r"\briba|\bsom\b|pecanj|morava-mesta", t):
        tags["theme"] = "fishing"
    elif re.search(r"\bauto\b|auta|yugo|kamion|auto-", t):
        tags["theme"] = "cars"
    elif re.search(r"song|pesm|sviraj|loop|misao|bozic", t) and not MACHINE.search(t.replace("bozic", "")):
        tags["theme"] = "music-mood"
    elif MACHINE.search(t) or re.search(r"3d", t):
        tags["theme"] = "machines"
    elif ch == "poljoprivreda":
        tags["theme"] = "farm-tip"
    else:
        tags["theme"] = "other"
    # ---- format: how the story is built
    if ch == "lovelies":
        f = "drama-episode" if tags["theme"] == "drama" else "story"
    elif re.search(r"\bvs\b|protiv|revanš|revans|vuča|vuca|duel|trka|race|ili imt|koji za", t):
        f = "battle"
    elif re.search(r"kako radi|rastavljen|poslednjeg šrafa|anatomy|presentation|3d savet|explain|rođak|istorija i anegdote", t):
        f = "teardown-explainer"
    elif re.search(r"mesec|mini|mina|tenk|mig|pukne|može li|moze li|what if|šta ako|sta ako|atomska", t):
        f = "what-if"
    elif re.search(r"top ?\d|najbolji|\d+ jeftinih|izbegavaj|do \d", t):
        f = "top-list"
    elif re.search(r"spajanje|stolice|igra|nogama|merge|game", t):
        f = "game"
    elif re.search(r"slideshow", t):
        f = "slideshow-sound"
    elif ch == "istorija" or re.search(r"dosije|kokos|deda|jadran|ulica|prica|priča", t):
        f = "story"
    elif tags["theme"] == "farm-tip":
        f = "tip-myth"
    elif tags["theme"] == "drama":
        f = "drama-episode"
    else:
        f = "other"
    if re.search(r"2\. deo|-2$|ep\.?\s*[2-9]|epizoda [2-9]|part ?[2-9]", t):
        f += "+sequel"
    tags["format"] = f
    # ---- style: how it looks
    if re.search(r"slideshow", t):
        s = "slideshow-sound"
    elif re.search(r"cartoon 3d|cel|ulica-1985|zelda", t):
        s = "cel-shade-3d"
    elif re.search(r"stickman", t):
        s = "stickman"
    elif re.search(r"comic|jadran|kokos", t):
        s = "2d-comic"
    elif re.search(r"chart race|chart-race|bar race", t):
        s = "chart-race"
    elif re.search(r"mapi|map\b|atomska", t):
        s = "map-sim"
    elif re.search(r"board game|tabla|na stolu", t):
        s = "3d-board-game"
    elif re.search(r"manekeni", t):
        s = "3d-mannequins"
    elif re.search(r"dosije", t):
        s = "detective-board"
    elif re.search(r"merge igra|spajanje|stolice", t):
        s = "2d-game"
    elif re.search(r"motion|veo|kling", t):
        s = "ai-video-clips"
    elif re.search(r"\b3d\b|kako radi|rastavljen|šrafa|anatomy|ta-|vs|protiv|trka|na mesecu|tenk|kontinent", t) \
            and ch in ("poljoprivreda", "tractoranatomy", "jugolab"):
        s = "3d-real"
    elif re.search(r"top ?\d|najbolji|jeftinih|izbegavaj", t):
        s = "photo-list"
    elif ch == "tractoranatomy":
        s = "3d-real"
    elif ch == "lovelies":
        s = "ai-photos-drama"
    elif re.search(r"gangster|klan", t):
        s = "edit-montage"
    else:
        s = "ai-photos-voice"
    tags["style"] = s
    # ---- length
    n = v.get("length_s")
    try:
        n = float(n)
    except (TypeError, ValueError):
        n = None
    tags["length"] = ("unknown" if n is None else "under-40s" if n < 40 else "40-60s" if n <= 60
                      else "60-90s" if n <= 90 else "90s-3min" if n <= 180 else "long-form")
    if ch == "tractoranatomy" and tags["theme"] in ("other", "music-mood"):
        tags["theme"] = "machines"
    if ch in ("poljoprivreda", "tractoranatomy") and tags["theme"] == "machines":
        tags["machines"] = "foreign" if FOREIGN.search(t) and not re.search(r"\bimt\b|rakovic|tomo", t) \
            else "ex-yu+foreign" if FOREIGN.search(t) else "ex-yu"
    tags.update({k: str(x) for k, x in (v.get("score_tags") or {}).items() if x})
    return tags


# ---------------------------------------------------------------- data
def fetch(name):
    req = urllib.request.Request(f"{SITE}/{name}", headers={"Cache-Control": "no-cache", "User-Agent": "kanal-studio"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def _parse_at(s):
    s = s.replace("Z", "+0000")
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def at_age(curve, age):
    """Views at `age` hours from a history curve [[age_h, views], ...]; None if the curve starts later."""
    if not curve or curve[0][0] > age + 6:
        return None
    prev = curve[0]
    for a, n in curve:
        if a >= age:
            if a == prev[0]:
                return n
            return prev[1] + (n - prev[1]) * (age - prev[0]) / (a - prev[0])
        prev = (a, n)
    return None


def posts(stats, history, now):
    """One row per live post: channel, platform, video id, age, views at 7 days (or projected)."""
    curves = (history or {}).get("videos") or {}
    rows = []
    for ch, plats in (stats.get("channels") or {}).items():
        for plat, lst in plats.items():
            for p in lst or []:
                at = _parse_at(p.get("at") or "")
                if not at or p.get("views") is None:
                    continue
                age = (now - at).total_seconds() / 3600
                curve = curves.get(f"{ch}|{plat}|{p['id']}")
                rows.append({"ch": ch, "plat": plat, "post": p["id"], "vid": p.get("vid"), "at": at,
                             "age": age, "views": p["views"], "caption": (p.get("caption") or "")[:120],
                             "v48": at_age(curve, H48) if age >= H48 else None,
                             "v7": at_age(curve, D7) if age >= D7 else None,
                             "hold_3s": p.get("hold_3s"), "watched_pct": p.get("watched_pct")})
    # 48 h -> 7 d growth per channel + platform, to project posts 2-7 days old
    grow = {}
    for r in rows:
        if r["v48"] and r["v7"] and r["v48"] > 20:
            grow.setdefault((r["ch"], r["plat"]), []).append(r["v7"] / r["v48"])
    for r in rows:
        if r["age"] < H48:
            r["v7d"], r["how"] = None, "waiting"
        elif r["age"] >= D7:
            r["v7d"], r["how"] = (r["v7"], "7d") if r["v7"] is not None else (r["views"], "total")
        else:
            g = statistics.median(grow.get((r["ch"], r["plat"]), [1.3]))
            base = r["v48"] if r["v48"] is not None else r["views"]
            r["v7d"], r["how"] = max(base * g, r["views"]), "projected"
    return rows


def baselines(rows, now):
    """Median 7-day views per channel + platform over the last BASE_DAYS days."""
    out = {}
    for r in rows:
        if r["v7d"] is not None and (now - r["at"]).days <= BASE_DAYS:
            out.setdefault((r["ch"], r["plat"]), []).append(r["v7d"])
    return {k: max(statistics.median(v), 1.0) for k, v in out.items() if len(v) >= 3}


def load_videos():
    vids = {}
    for f in sorted((store.DATA / "videos").glob("*.json")):
        v = json.loads(f.read_text(encoding="utf-8"))
        vids[v["id"]] = v
    return vids


def group_id(vid, vids):
    """TikTok twins (ktt-) and FB copies (pfb-/ifb-/kfb-) count as the same video as their source."""
    v = vids.get(vid) or {}
    src = v.get("source_video")
    if src and src in vids:
        return src
    for pre, rep in (("ktt-", "polj-"), ("pfb-", "polj-"), ("ifb-", ""), ("kfb-", "kh-")):
        if vid.startswith(pre) and (rep + vid[len(pre):]) in vids:
            return rep + vid[len(pre):]
    return vid


ROLL_DAYS = 21
ROLLING = False


def rolling_base(rows, base):
    """Normal views for each post = median of the same channel + platform in the ROLL_DAYS before it
    (so a channel that is growing or slowing doesn't make every new video look good or bad)."""
    by = {}
    for r in rows:
        if r["v7d"] is not None:
            by.setdefault((r["ch"], r["plat"]), []).append((r["at"], r["v7d"]))
    for r in rows:
        prev = [v for at, v in by.get((r["ch"], r["plat"]), []) if dt.timedelta(0) < r["at"] - at <= dt.timedelta(days=ROLL_DAYS)]
        r["base"] = max(statistics.median(prev), 1.0) if len(prev) >= 3 else base.get((r["ch"], r["plat"]))


def video_outcomes(rows, base, vids):
    """Per video: multiple of normal (geometric mean over its platforms), views, platforms, retention."""
    out = {}
    for r in rows:
        b = r.get("base") if ROLLING else base.get((r["ch"], r["plat"]))
        if r["v7d"] is None or not b:
            continue
        key = group_id(r["vid"], vids) if r["vid"] else f"post:{r['ch']}:{r['plat']}:{r['post']}"
        o = out.setdefault(key, {"logs": [], "views": 0, "plats": [], "ch": r["ch"], "at": r["at"],
                                 "hold": [], "watched": [], "caption": r["caption"], "how": set()})
        o["logs"].append(math.log((r["v7d"] + 10) / (b + 10)))
        o["views"] += r["v7d"]
        o["plats"].append(r["plat"])
        o["how"].add(r["how"])
        o["at"] = min(o["at"], r["at"])
        if r["hold_3s"] is not None:
            o["hold"].append(r["hold_3s"])
        if r["watched_pct"] is not None:
            o["watched"].append(r["watched_pct"])
    for o in out.values():
        o["lift"] = sum(o["logs"]) / len(o["logs"])
        o["mult"] = math.exp(o["lift"])
    return out


def _key(text):
    return re.sub(r"\W+", " ", (text or "").lower()).strip()[:50]


def match_captions(rows, vids):
    """Posts the stats run could not tie to a video: match them by the start of the caption."""
    by = {}
    for vid, v in vids.items():
        k = _key(v.get("caption"))
        if len(k) >= 25:
            by.setdefault(k, vid)
    for r in rows:
        if not r["vid"]:
            r["vid"] = by.get(_key(r["caption"]))


def tags_for(key, o, vids):
    if key in vids:
        return enrich(vids[key], guess_tags(vids[key]))
    # a post with no video file: guess from its caption
    vid = "kh-post" if o["ch"] == "lovelies" and re.search(r"kampala|hearts|part \d|season", o["caption"], re.I) else key
    fake = {"id": vid, "title": o["caption"], "profile": o["ch"]}
    return enrich(fake, guess_tags(fake))


# ---------------------------------------------------------------- model
DIMS = ("theme", "style", "format", "length", "machines", "idea", "proof")
CROSS = ()   # per-channel copies of tags: tested 2027-01-01, no better in the backtest


def features(ch, tags):
    f = [f"channel={ch}"]
    for d in DIMS:
        if tags.get(d):
            f.append(f"{d}={tags[d]}")
            if d in CROSS:
                f.append(f"{ch}:{d}={tags[d]}")
            if d == "format" and "+sequel" in tags[d]:
                f.append(f"format={tags[d].split('+')[0]}")
    return f


def _counts(samples):
    c = {}
    for fs, _ in samples:
        for f in fs:
            c[f] = c.get(f, 0) + 1
    return c


def fit(samples, lam=RIDGE, iters=200):
    """Ridge regression by coordinate descent: y = b0 + sum(w[f]). samples = [(features, y)]."""
    if not samples:
        return 0.0, {}
    b0 = statistics.mean(y for _, y in samples)
    w = {f: 0.0 for fs, _ in samples for f in fs}
    by = {}
    for i, (fs, _) in enumerate(samples):
        for f in fs:
            by.setdefault(f, []).append(i)
    pred = [b0 for _ in samples]
    for _ in range(iters):
        delta = 0.0
        for f, idx in by.items():
            r = sum(samples[i][1] - pred[i] + w[f] for i in idx)
            new = r / (len(idx) + lam)
            d = new - w[f]
            if d:
                for i in idx:
                    pred[i] += d
                w[f] = new
                delta = max(delta, abs(d))
        b0n = b0 + statistics.mean(samples[i][1] - pred[i] for i in range(len(samples)))
        for i in range(len(pred)):
            pred[i] += b0n - b0
        b0 = b0n
        if delta < 1e-6:
            break
    return b0, w


def predict(model, ch, tags, counts=None):
    """counts = how many of our videos had each feature. Idea and proof features with too few of our own
    videos use their prior (IDEA_X / the global.json factor) instead of the learned weight; a tag we have
    few videos of also leans on the worldwide proof of that tag."""
    b0, w = model[0], model[1]
    counts = counts if counts is not None else (model[2] if len(model) > 2 else {})
    fs = features(ch, tags)
    parts = []
    for f in fs:
        k, _, val = f.partition("=")
        if k in ("idea", "proof") and counts.get(f, 0) < PRIOR_N:
            prior = IDEA_X.get(val, 1.0) if k == "idea" else GLOBAL["factor"].get(val, 1.0)
            parts.append((f, math.log(prior)))
        else:
            parts.append((f, w.get(f, 0.0)))
    return math.exp(b0 + sum(x for _, x in parts)), parts


PRIOR_N = 6          # own videos with an idea/proof value before our numbers replace the prior
IDEA_X = {"1": 0.6, "2": 0.8, "3": 1.0, "4": 1.3, "5": 1.6}
try:
    GLOBAL = json.loads((store.DATA / "scorecard" / "global.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    GLOBAL = {"tags": {}}
GLOBAL["factor"] = {"strong": 1.5, "some": 1.15, "none": 1.0, "past-peak": 0.7, **(GLOBAL.get("factor") or {})}
_IDEAS = None
try:   # ratings given outside the video files (data/scorecard/ideas_rated.json: {id: {score, why}})
    RATED = json.loads((store.DATA / "scorecard" / "ideas_rated.json").read_text(encoding="utf-8")).get("videos", {})
except (OSError, ValueError):
    RATED = {}


def _ideas():
    global _IDEAS
    if _IDEAS is None:
        try:
            _IDEAS = {i["id"]: i for i in json.loads((store.DATA / "ideas.json").read_text(encoding="utf-8")).get("ideas", [])}
        except (OSError, ValueError):
            _IDEAS = {}
    return _IDEAS


def idea_score(v):
    """How good the idea is, 1-5: the writer's own rating ("idea": {"score": 4, "why": ...}) or, for an
    auto-made video, viewers asking for it in comments / a trend breakout. None = not rated (no effect)."""
    i = v.get("idea") or RATED.get(v.get("id"))
    if isinstance(i, dict) and str(i.get("score")) in IDEA_X:
        return str(i["score"]), i.get("why") or "rated by the writer"
    if isinstance(i, (int, str)) and str(i) in IDEA_X:
        return str(i), "rated by the writer"
    a = v.get("auto_idea") or ""
    q = _ideas().get(a)
    if q and (q.get("likes") or 0) >= 20:
        return "4", f"viewers asked in comments ({q.get('likes')} likes)"
    if a.startswith("trend-"):
        return "4", "copies a trend breakout"
    return None, None


def global_proof(v, tags):
    """Is this kind of video proven worldwide: the video's own "global" note, else global.json by tag."""
    g = v.get("global")
    if isinstance(g, dict) and g.get("proof") in GLOBAL["factor"]:
        return g["proof"], g.get("evidence") or ""
    best = None
    order = ["past-peak", "strong", "some", "none"]   # a past-peak tag wins (warning), then the strongest proof
    for d in ("format", "style", "theme"):
        val = (tags.get(d) or "").split("+")[0]
        e = GLOBAL["tags"].get(f"{d}={val}")
        if e and (best is None or order.index(e["proof"]) < order.index(best["proof"])):
            best = e
    return (best["proof"], best["evidence"]) if best else (None, None)


def enrich(v, tags):
    """Add idea + proof to a video's tags (kept apart from the look/theme tags in the report)."""
    t = dict(tags)
    t["idea"], t["idea_why"] = idea_score(v)
    t["proof"], t["proof_why"] = global_proof(v, tags)
    return {k: x for k, x in t.items() if x}


def _why(f, x):
    k, _, val = f.partition("=")
    name = f"idea {val}/5" if k == "idea" else f"worldwide: {val}" if k == "proof" else val
    return f"{name} {math.exp(x):.1f}x"


def grade(mult):
    return "A" if mult >= 2 else "B" if mult >= 1 else "C" if mult >= 0.5 else "D"


def spearman(a, b):
    n = len(a)
    if n < 3:
        return None

    def rank(x):
        order = sorted(range(n), key=lambda i: x[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and x[order[j + 1]] == x[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    ra, rb = rank(a), rank(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return round(num / den, 2) if den else None


def backtest(outs, weeks=6, now=None):
    """Honest check on the past: for each of the last `weeks` weeks, learn only from videos posted before
    that week, then score that week's videos and compare with what they really got."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = {}
    done = [(o["at"], o) for o in outs.values() if (now - o["at"]).total_seconds() / 3600 >= D7]
    monday = (now - dt.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    for k in range(weeks, 0, -1):
        start = monday - dt.timedelta(days=7 * k)
        end = start + dt.timedelta(days=7)
        train = [(features(o["ch"], o["tags"]), o["lift"]) for at, o in done if at < start]
        test = [o for at, o in done if start <= at < end]
        if len(train) < 20 or len(test) < 3:
            continue
        model = fit(train) + (_counts(train),)
        p = [predict(model, o["ch"], o["tags"])[0] for o in test]
        a = [o["mult"] for o in test]
        good = [y for x, y in zip(p, a) if x >= 1]
        bad = [y for x, y in zip(p, a) if x < 1]
        out[start.strftime("%G-W%V")] = {
            "videos": len(test), "rank_agreement": spearman(p, a),
            "ab_picks_x": round(statistics.median(good), 2) if good else None,
            "cd_picks_x": round(statistics.median(bad), 2) if bad else None,
            "within_2x": round(sum(0.5 <= y / x <= 2 for x, y in zip(p, a)) / len(test), 2)}
    return out


# ---------------------------------------------------------------- report
LIVE = {"posted"}
UPCOMING = {"scheduled", "ready", "made", "hold", "on-hold", "idea", "planned"}


def build(stats, history, vids=None, log=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    vids = load_videos() if vids is None else vids
    log = {"videos": {}, "weeks": {}} if log is None else log
    rows = posts(stats, history, now)
    match_captions(rows, vids)
    base = baselines(rows, now)
    rolling_base(rows, base)
    outs = video_outcomes(rows, base, vids)
    samples, scored = [], []
    for key, o in outs.items():
        tags = tags_for(key, o, vids)
        o["tags"] = tags
        samples.append((features(o["ch"], tags), o["lift"]))
    model = fit(samples) + (_counts(samples),)

    # what works: average multiple per tag (raw, not the model) + learned effect
    w = model[1]
    table = {}
    for key, o in outs.items():
        for d in DIMS:
            val = o["tags"].get(d)
            if not val:
                continue
            t = table.setdefault((d, val), {"n": 0, "logs": [], "best": None, "views": 0, "hold": [], "vv": []})
            t["vv"].append(o["views"])
            t["n"] += 1
            t["logs"].append(o["lift"])
            t["views"] += o["views"]
            t["hold"] += o["hold"]
            title = vids.get(key, {}).get("title") or o["caption"].split("\n")[0][:60]
            if t["best"] is None or o["mult"] > t["best"][1]:
                t["best"] = (title, o["mult"])
    works = []
    for (d, val), t in table.items():
        m = math.exp(statistics.mean(t["logs"]))
        works.append({"group": d, "tag": val, "videos": t["n"], "typical_x": round(m, 2),
                      "effect_x": round(math.exp(w.get(f"{d}={val}", 0.0)), 2),
                      "typical_views": int(statistics.median(t["vv"])),
                      "hold_3s": round(statistics.mean(t["hold"]), 1) if t["hold"] else None,
                      "verdict": ("too few" if t["n"] < MIN_N else "works" if m >= 1.5 else "ok" if m >= 0.8 else "weak"),
                      "best": t["best"][0], "best_x": round(t["best"][1], 1)})
    works.sort(key=lambda r: (DIMS.index(r["group"]), -r["typical_x"]))

    # score everything not live yet
    med_ch = {}
    for (ch, plat), m in base.items():
        med_ch.setdefault(ch, {})[plat] = m
    queue = []
    for vid, v in vids.items():
        if v.get("status") not in UPCOMING or group_id(vid, vids) != vid:
            continue
        ch = CHANNEL.get(v.get("profile"))
        if not ch:
            continue
        tags = enrich(v, guess_tags(v))
        mult, parts = predict(model, ch, tags)
        plats = [p for p in (v.get("autopilot_platforms") or []) if p in med_ch.get(ch, {})]
        twin = next((k for k, x in vids.items() if x.get("source_video") == vid), None)
        if twin and "tiktok" not in plats and "tiktok" in med_ch.get(ch, {}):
            plats.append("tiktok")
        exp_views = int(sum(med_ch[ch][p] for p in plats) * mult) if plats else None
        queue.append({"id": vid, "title": v.get("title"), "channel": NAMES.get(ch, ch), "status": v["status"],
                      "slot": v.get("scheduled") if v["status"] == "scheduled" or (v.get("scheduled") or "") >= now.strftime("%Y-%m-%d") else None,
                      "tags": tags, "x": round(mult, 2), "grade": grade(mult),
                      "expected_views": exp_views,
                      "why": [_why(f, x) for f, x in sorted(parts, key=lambda p: -abs(p[1]))
                              if abs(x) > 0.1 and not f.startswith("channel=")][:4],
                      "idea": tags.get("idea"), "idea_why": tags.get("idea_why"),
                      "proof": tags.get("proof"), "proof_why": tags.get("proof_why")})
        # freeze the first guess before it goes live
        e = log["videos"].setdefault(vid, {})
        if "predicted_x" not in e:
            e.update({"predicted_x": round(mult, 2), "grade": grade(mult), "predicted_on": now.strftime("%Y-%m-%d"),
                      "model": MODEL_VERSION, "tags": tags})
    queue.sort(key=lambda q: (q["channel"], -q["x"]))

    # fill in the truth for logged guesses, and the weekly accuracy
    for key, o in outs.items():
        e = log["videos"].get(key)
        if e and "predicted_x" in e and "actual_x" not in e and e["predicted_on"] <= o["at"].strftime("%Y-%m-%d") \
                and (now - o["at"]).total_seconds() / 3600 >= D7:
            e.update({"actual_x": round(o["mult"], 2), "actual_views_7d": int(o["views"]),
                      "posted": o["at"].strftime("%Y-%m-%d"), "week": o["at"].strftime("%G-W%V")})
    weeks = {}
    for vid, e in log["videos"].items():
        if "actual_x" in e:
            weeks.setdefault(e["week"], []).append(e)
    for wk, es in sorted(weeks.items()):
        p = [e["predicted_x"] for e in es]
        a = [e["actual_x"] for e in es]
        good = [e["actual_x"] for e in es if e["grade"] in "AB"]
        bad = [e["actual_x"] for e in es if e["grade"] in "CD"]
        log["weeks"][wk] = {"videos": len(es), "rank_agreement": spearman(p, a),
                            "ab_picks_x": round(statistics.median(good), 2) if good else None,
                            "cd_picks_x": round(statistics.median(bad), 2) if bad else None,
                            "within_2x": round(sum(0.5 <= x / y <= 2 for x, y in zip(a, p)) / len(es), 2)}

    # how good would this model have been on what is already live (in-sample, optimistic)
    fitted = [(predict(model, o["ch"], o["tags"])[0], o["mult"]) for o in outs.values()]
    top = sorted(((k, o) for k, o in outs.items()), key=lambda kv: -kv[1]["mult"])
    return {"at": now.strftime("%Y-%m-%d %H:%M UTC"), "model": MODEL_VERSION, "videos_scored": len(outs),
            "waiting": sum(1 for r in rows if r["how"] == "waiting"),
            "normal_7d_views": {f"{NAMES.get(c, c)} {p}": int(m) for (c, p), m in sorted(base.items())},
            "fit_rank_agreement": spearman([f for f, _ in fitted], [a for _, a in fitted]),
            "what_works": works, "queue": queue, "weeks": log["weeks"], "backtest": backtest(outs, now=now),
            "top": [{"id": k, "title": vids.get(k, {}).get("title") or o["caption"].split("\n")[0][:60],
                     "channel": NAMES.get(o["ch"], o["ch"]), "x": round(o["mult"], 1), "views_7d": int(o["views"]),
                     "tags": o["tags"]} for k, o in top[:15]]}, log


def markdown(rep):
    L = [f"# Scorecard ({rep['at']})", "",
         "1.0x = a normal post on that channel and platform (median views at 7 days). "
         f"{rep['videos_scored']} videos scored, {rep['waiting']} posts still under 48 h.", ""]
    L += ["## What works", "", "| Group | Tag | Videos | Typical | Views at 7 d | Verdict | Best example |", "|---|---|---|---|---|---|---|"]
    for r in rep["what_works"]:
        L.append(f"| {r['group']} | {r['tag']} | {r['videos']} | {r['typical_x']}x | {r['typical_views']:,} | {r['verdict']} | {r['best']} ({r['best_x']}x) |")
    L += ["", "## Planned videos, best bet first", "", "| Channel | Grade | Score | Video | Slot | Why |", "|---|---|---|---|---|---|"]
    for q in rep["queue"]:
        L.append(f"| {q['channel']} | {q['grade']} | {q['x']}x | {q['title']} | {q['slot'] or '–'} | {', '.join(q['why'])} |")
    L += ["", "## How good the guesses are (frozen before posting, checked at 7 days)", ""]
    if rep["weeks"]:
        L += ["| Week | Videos | Rank agreement (-1..1) | A/B picks got | C/D picks got | Within 2x |", "|---|---|---|---|---|---|"]
        for wk, s in sorted(rep["weeks"].items()):
            L.append(f"| {wk} | {s['videos']} | {s['rank_agreement']} | {s['ab_picks_x']}x | {s['cd_picks_x']}x | {s['within_2x']:.0%} |")
    else:
        L.append("No checked guesses yet: the first frozen scores are checked 7 days after those videos go live.")
    if rep.get("backtest"):
        L += ["", "Backtest on past weeks (learned only from older videos, then guessed that week):", "",
              "| Week | Videos | Rank agreement | A/B picks got | C/D picks got | Within 2x |", "|---|---|---|---|---|---|"]
        for wk, s in sorted(rep["backtest"].items()):
            L.append(f"| {wk} | {s['videos']} | {s['rank_agreement']} | {s['ab_picks_x']}x | {s['cd_picks_x']}x | {s['within_2x']:.0%} |")
    L += ["", f"In-sample fit (optimistic): rank agreement {rep['fit_rank_agreement']}.", ""]
    return "\n".join(L)


def load_log():
    p = OUT / "log.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"videos": {}, "weeks": {}}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="autopilot.scorecard")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--stats")
    ap.add_argument("--history")
    ap.add_argument("--score")
    a = ap.parse_args(argv)
    stats = json.load(open(a.stats, encoding="utf-8")) if a.stats else fetch("stats.json")
    history = json.load(open(a.history, encoding="utf-8")) if a.history else fetch("history.json")
    log = load_log()
    rep, log = build(stats, history, log=log if a.save else json.loads(json.dumps(log)))
    if a.score:
        q = next((q for q in rep["queue"] if q["id"] == a.score), None)
        print(json.dumps(q, ensure_ascii=False, indent=1) if q else f"{a.score}: not in the planned queue")
        return 0
    md = markdown(rep)
    print(md)
    if a.save:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        (OUT / "report.md").write_text(md, encoding="utf-8")
        (OUT / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
