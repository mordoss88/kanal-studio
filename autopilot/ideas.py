"""Idea queue for auto-made videos (Milos 2026-12-20: "make you auto make videos based on analytics and comments").

  python3 -m autopilot.ideas                 # print the ranked list (reads the live stats.json)
  python3 -m autopilot.ideas --save          # also write data/ideas.json (keeps statuses already set)
  python3 -m autopilot.ideas --stats FILE    # use a local stats.json instead of the dashboard's
  python3 -m autopilot.ideas --mark ID made|queued|skipped [--video VIDEO_ID]

No Claude and no logins: everything comes from the public dashboard file stats.json (posts with views,
retention and the most liked comments), data/videos (what we already made) and data/trends.json.

What it ranks (Poljo first: it is where the growth is, coordinator analysis 2026-12-20):
  - matchup: a comment names two machines with "protiv / vs / i / sa / uporedi" ("Može rakovica 60 protiv
    55i8", 54 likes). Weight = sum over comments of (1 + likes).
  - kako_radi: one machine asked for ("Može li da opišeš imt 558").
  - trend: a breakout from the daily trend scan in an ex-YU niche.
Each weight is multiplied by how that FORMAT performed on Poljo in the last 30 days (median views of the
format / median of all posts), so the loop leans toward what the numbers say works. Ideas whose machines
we have no 3D model for are kept but marked need_model (Milos sends the FS mod zip) and score half.

The daily Claude run ("auto video maker") takes the top idea with status "new" and ready true, makes it,
hands it off and calls --mark ID made --video <id>.
"""
import datetime as dt
import json
import re
import statistics
import sys
import urllib.request

from . import store

STATS_URL = "https://autopilot-istorija.netlify.app/stats-x7k2/stats.json"
IDEAS = store.DATA / "ideas.json"
FORMAT_DAYS = 30
TOP = 15

# 3D models already built in /mnt/project-files/shorts/*/model (canonical machine names below).
MODELS = {
    "IMT 533": "shorts/imt533-3d/model", "IMT 539": "shorts/imt539-3d/model", "IMT 560": "shorts/imt560-3d/model",
    "IMT 558": "shorts/imt558-fs25/model",
    "IMT 565": "shorts/imt565-fs25/model", "IMT 577": "shorts/imt577-fs25/model",
    "Rakovica 65": "shorts/rakovica-fs25/model", "Rakovica 60": "shorts/rakovica-fs25/model (mod has 60/65/76 configs)",
    "Rakovica 76": "shorts/rakovica-fs25/model (mod has 60/65/76 configs)",
    "Tomo Vinković 420": "shorts/tomo-vinkovic-3d/model", "Ursus C-360": "shorts/ursus-c360/model",
    "Zmaj 142": "shorts/zmaj142-3d/model", "Zastava Yugo": "shorts/yugo-3d/model",
}

# brand words -> canonical brand; a number right after the brand (or a bare 5xx in tractor talk) is the model.
BRANDS = [
    (r"imt", "IMT"), (r"rakovic\w*|rajk\w*|imr", "Rakovica"), (r"tom[oa]\s+vinkovi\w*|tomo|toma|tv", "Tomo Vinković"),
    (r"zetor\w*", "Zetor"), (r"ursus\w*", "Ursus"), (r"torped\w*", "Torpedo"), (r"belarus\w*|mtz", "Belarus"),
    (r"massey\s+ferguson|ferguson\w*|fergo|mf", "Massey Ferguson"), (r"john\s+deere|jd", "John Deere"),
    (r"fendt\w*", "Fendt"), (r"deutz\w*", "Deutz"), (r"landini\w*", "Landini"), (r"steyr\w*", "Steyr"),
    (r"zmaj\w*", "Zmaj"), (r"fap\w*", "FAP"), (r"tam\b|tamić\w*|tamic\w*", "TAM"), (r"yugo|jugo|zastava\s+yugo|zastava\s+101|zastava\s+750", "Zastava Yugo"),
    (r"motokultivator\w*", "Motokultivator"), (r"vladimirac", "Vladimirac"),
]
NUM = r"(?:\s*[-]?\s*)(c\s*-?\s*)?(\d{2,4}(?:\s*dv|\s*dl|\s*deluxe)?)"
BARE_IMT = re.compile(r"(?<![\d.,])(5[0-9]{2}|5i8|55i8)(?![\d.,]|\s*(?:€|eur|evra|din|km|kg|l\b|lit|ks|god|sati))", re.I)
PAIR_WORD = re.compile(r"\b(protiv|vs\.?|versus|naspram|uporedi\w*|uparite|i|sa|pa|ili|a)\b", re.I)
STRONG_PAIR = re.compile(r"\b(protiv|vs\.?|versus|naspram|uporedi\w*|uparite|testirajte)\b", re.I)
# a brand without a model number is too vague for a matchup, except these (one model, or the series default)
DEFAULT_MODEL = {"Rakovica": "Rakovica 65"}
NUMBERLESS_OK = {"Motokultivator", "TAM", "FAP", "Zastava Yugo", "Torpedo", "Vladimirac"}
ASK_WORD = re.compile(r"(\?|\bmo[zž]e\b|\bnapravi\w*|\buradi\w*|\bopi[sš]\w*|\bsledeć\w*|\bsledec\w*|\baj\b|\bajde\b|\bprobaj\w*)", re.I)


def _fold(text):
    return (text or "").lower().replace("\n", " ")


def canon(brand, num=None):
    num = (num or "").replace(" ", "").replace("deluxe", "").upper().rstrip("-")
    if brand == "IMT" and num in ("5I8", "55I8"):
        num = "558"
    if brand == "Ursus" and num and not num.startswith("C"):
        num = "C-" + num
    if brand == "Ursus" and num.startswith("C") and not num.startswith("C-"):
        num = "C-" + num[1:]
    if brand == "Zastava Yugo":
        return brand
    return f"{brand} {num}".strip()


def machines(text):
    """Machine names in a comment, canonical ("IMT 558", "Rakovica 60"), in order of first mention."""
    return [n for _, _, n in machines_at(text)]


def machines_at(text):
    """[(start, end, name)] for machines(), one entry per distinct name (its first mention)."""
    t = _fold(text)
    found = []   # (pos, name)
    taken = []
    for pat, brand in BRANDS:
        for m in re.finditer(rf"\b(?:{pat})\b{NUM}?", t):
            num = (m.group(1) or "") + (m.group(2) or "") if m.group(2) else ""
            if brand == "Tomo Vinković" and m.group(0).strip() in ("tv",) and not num:
                continue   # "tv" alone is television
            if brand in ("Massey Ferguson", "John Deere") and m.group(0).strip() in ("mf", "jd") and not num:
                continue
            found.append((m.start(), m.end(), canon(brand, num)))
            taken.append((m.start(), m.end()))
    for m in BARE_IMT.finditer(t):
        if any(a <= m.start() < b for a, b in taken):
            continue
        found.append((m.start(), m.end(), canon("IMT", m.group(1))))
    out = []
    for a, b, name in sorted(found):
        names = [o[2] for o in out]
        # "Rakovica" after "Rakovica 60" in the same comment adds nothing; "Rakovica" then "Rakovica 60" -> keep the 60
        if name not in names and not any(o.startswith(name + " ") for o in names):
            out = [o for o in out if not name.startswith(o[2] + " ")] + [(a, b, name)]
    return out


def pair(text):
    """The two machines a comment wants compared, or None. Needs a strong word (protiv, vs, uporedite) anywhere,
    or a weak one (i, sa, pa, ili) right between the two names ("imt577 i rakovica 65")."""
    ms = []
    for a, b, n in machines_at(text):
        n = DEFAULT_MODEL.get(n, n)
        if (re.search(r"\d", n) or n in NUMBERLESS_OK) and n not in [m[2] for m in ms]:
            ms.append((a, b, n))
    if len(ms) < 2:
        return None
    (a1, b1, n1), (a2, b2, n2) = ms[:2]
    between = _fold(text)[b1:a2]
    if STRONG_PAIR.search(text) or (len(between) <= 25 and PAIR_WORD.search(between)):
        return sorted([n1, n2])
    return None


def classify_post(caption, channel):
    """Format of one of our posts, from its caption."""
    if channel != "poljoprivreda":
        return channel
    c = _fold(caption)
    first = c.split("  ")[0][:160]
    if re.search(r"\bvs\b|\bprotiv\b|epizoda \d", first) or (len(machines(first)) >= 2 and "?" in first):
        return "matchup"
    if re.search(r"\bmin[aue]\b|mesec|šta ostane|sta ostane|šta ako|sta ako|nizbrdo", first):
        return "whatif"
    if re.search(r"\b3d\b|kako radi|unutra|rastavi", c[:400]):
        return "kako_radi"
    if re.search(r"\btop ?\d|\b\d+ (najbolj|jeftin|traktor|auta)", first):
        return "toplist"
    return "advice"


def _when(text):
    try:
        return dt.datetime.fromisoformat((text or "").replace("Z", "+00:00").replace("+0000", "+00:00"))
    except ValueError:
        return None


def format_strength(stats, days=FORMAT_DAYS, now=None):
    """{format: median views of the format / median of all Poljo posts} over the last `days`."""
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = []
    for plat, posts in (stats.get("channels", {}).get("poljoprivreda") or {}).items():
        for p in posts or []:
            at = _when(p.get("at"))
            if at and (now - at).days <= days and p.get("views"):
                rows.append((classify_post(p.get("caption"), "poljoprivreda"), p["views"]))
    if not rows:
        return {}
    base = statistics.median(v for _, v in rows) or 1
    out = {}
    for f in {f for f, _ in rows}:
        vals = [v for g, v in rows if g == f]
        out[f] = {"x": round(statistics.median(vals) / base, 2), "posts": len(vals), "median": int(statistics.median(vals))}
    return out


def made_pairs(videos):
    """Machine sets of what we already made (titles + first caption line), so a done matchup isn't re-proposed."""
    done = []
    for v in videos:
        if v.get("status") in ("dropped",):
            continue
        lines = [ln for ln in (v.get("caption") or "").splitlines() if ln.strip()][:5]
        ms = {DEFAULT_MODEL.get(n, n) for n in machines(" ".join([v.get("title", "")] + lines))}
        if ms:
            done.append((ms, v.get("id")))
    return done


def _key(names):
    return "-".join(re.sub(r"[^a-z0-9]+", "", n.lower().replace("ć", "c").replace("č", "c")) for n in names)


def series_fade(videos, stats):
    """Views per episode for each series in data/videos (summed over platforms, matched by post id)."""
    views = {}
    for plat, posts in (stats.get("channels", {}).get("poljoprivreda") or {}).items():
        for p in posts or []:
            views[str(p.get("id"))] = p.get("views") or 0
    series = {}
    for v in videos:
        if not v.get("series") or not v.get("episode"):
            continue
        n = sum(views.get(str((r or {}).get("id")), 0) for r in (v.get("publish") or {}).values() if isinstance(r, dict))
        s = series.setdefault(v["series"], {})
        s[v["episode"]] = s.get(v["episode"], 0) + n
    out = {}
    for name, eps in series.items():
        seq = [eps[k] for k in sorted(eps) if eps[k]]
        if len(seq) >= 2:
            out[name] = {"views": seq, "last_vs_first": round(seq[-1] / seq[0], 2)}
    return out


def build(stats, videos, trends, prev=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    fmt = format_strength(stats, now=now)
    done = made_pairs(videos)
    ideas = {}

    def add(kind, names, c, weight):
        key = f"{kind}-{_key(names)}" if names else f"{kind}-{c.get('id')}"
        it = ideas.setdefault(key, {"id": key, "kind": kind, "channel": "poljoprivreda", "machines": names,
                                    "comments": 0, "likes": 0, "weight": 0.0, "quotes": []})
        it["comments"] += 1
        it["likes"] += c.get("likes", 0)
        it["weight"] += weight
        if len(it["quotes"]) < 3:
            it["quotes"].append({"text": (c.get("text") or "")[:160], "likes": c.get("likes", 0), "on": c.get("p")})

    for c in (stats.get("top_comments") or {}).get("items", []):
        if c.get("c") != "poljoprivreda":
            continue
        text = c.get("text") or ""
        names = machines(text)
        w = 1 + (c.get("likes") or 0)
        two = pair(text)
        if two:
            add("matchup", two, c, w)
        elif len(names) == 1 and ASK_WORD.search(text) and re.search(r"\d", names[0]):
            add("kako_radi", names, c, w)

    for r in sorted((r for g, rows in ((trends or {}).get("groups") or {}).items() if "ex-YU" in g for r in rows),
                    key=lambda r: -r.get("views_per_day", 0))[:3]:
        key = f"trend-{r.get('id')}"
        ideas[key] = {"id": key, "kind": "trend", "channel": "poljoprivreda", "machines": machines(r.get("title")),
                      "comments": 0, "likes": 0, "weight": r.get("views_per_day", 0) / 2000,
                      "quotes": [{"text": r.get("title", "")[:160], "likes": 0, "on": r.get("url")}]}

    fmt_of = {"matchup": "matchup", "kako_radi": "kako_radi", "trend": "matchup"}
    fade = series_fade(videos, stats)
    tired = [n for n, s in fade.items() if s["last_vs_first"] < 0.5]
    out = []
    prev_by = {i["id"]: i for i in (prev or {}).get("ideas", [])}
    for it in ideas.values():
        names = it["machines"]
        made = [vid for ms, vid in done if names and set(names) <= ms]
        need = [n for n in names if n not in MODELS]
        x = (fmt.get(fmt_of[it["kind"]]) or {}).get("x", 1.0)
        score = it["weight"] * x * (0.5 if need else 1.0)
        if it["kind"] == "matchup" and tired:
            score *= 1.3   # the running series is fading: fresh matchups are worth more
        old = prev_by.get(it["id"], {})
        status = old.get("status") or ("made" if made else "new")
        out.append({**it, "weight": round(it["weight"], 1), "format_x": x, "score": round(score, 1),
                    "title": title(it), "have_model": [n for n in names if n in MODELS], "need_model": need,
                    "ready": not need and status == "new", "made_as": old.get("video") or (made[0] if made else None),
                    "status": status, "first_seen": old.get("first_seen") or now.strftime("%Y-%m-%d")})
    out.sort(key=lambda i: (i["status"] != "new", -i["score"]))
    wanted = {}
    for i in out:
        if i["status"] == "new":
            for n in i["need_model"]:
                wanted[n] = round(wanted.get(n, 0) + i["score"], 1)
    return {"at": now.strftime("%Y-%m-%dT%H:%M+00:00"), "formats": fmt, "series": fade, "tired_series": tired,
            "models_wanted": dict(sorted(wanted.items(), key=lambda kv: -kv[1])),
            "ideas": out[:TOP] + [i for i in out[TOP:] if i["status"] != "new"]}


def title(it):
    m = it["machines"]
    if it["kind"] == "matchup":
        return f"{m[0]} vs {m[1]}: 3D duel"
    if it["kind"] == "kako_radi":
        return f"{m[0]}: 3D kako radi"
    return f"Our 3D take on: {it['quotes'][0]['text'][:70]}"


def text(report):
    lines = [f"Idea queue {report['at']}", "", "Format strength on Poljo (median views vs all posts, 30 days):"]
    lines += [f"- {f}: x{s['x']} ({s['posts']} posts, median {s['median']:,})"
              for f, s in sorted(report["formats"].items(), key=lambda kv: -kv[1]["x"])]
    for n, s in report["series"].items():
        lines.append(f"- series {n}: {' > '.join(f'{v:,}' for v in s['views'])} (last/first {s['last_vs_first']})")
    if report.get("models_wanted"):
        lines += ["", "3D models viewers want that we don't have (sum of idea scores): "
                  + ", ".join(f"{n} {v}" for n, v in list(report["models_wanted"].items())[:6])]
    lines += ["", "Ideas (score, status):"]
    for i in report["ideas"]:
        flag = "READY" if i["ready"] else (f"needs model: {', '.join(i['need_model'])}" if i["need_model"] else i["status"])
        q = i["quotes"][0]["text"].replace("\n", " ")[:90] if i["quotes"] else ""
        lines.append(f"- {i['score']:>6} {i['title']} [{flag}] {i['comments']} comments, {i['likes']} likes | \"{q}\"")
    return "\n".join(lines)


def load_stats(path=None):
    if path:
        return json.loads(open(path, encoding="utf-8").read())
    with urllib.request.urlopen(STATS_URL, timeout=60) as r:
        return json.load(r)


def mark(idea_id, status, video=None):
    rep = store.load_json(IDEAS, {"ideas": []})
    for i in rep["ideas"]:
        if i["id"] == idea_id:
            i["status"] = status
            i["ready"] = False if status != "new" else not i.get("need_model")
            if video:
                i["video"] = video
                i["made_as"] = video
            store.save_json(IDEAS, rep)
            return i
    raise SystemExit(f"no idea {idea_id}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--mark"]:
        video = argv[argv.index("--video") + 1] if "--video" in argv else None
        print(json.dumps(mark(argv[1], argv[2], video), ensure_ascii=False, indent=1))
        return
    stats = load_stats(argv[argv.index("--stats") + 1] if "--stats" in argv else None)
    videos = [store.load_json(p, {}) for p in sorted(store.VIDEOS_DIR.glob("*.json"))]
    rep = build(stats, videos, store.load_json(store.DATA / "trends.json", {}), store.load_json(IDEAS, {}))
    print(text(rep))
    if "--save" in argv:
        store.save_json(IDEAS, rep)
    return rep


if __name__ == "__main__":
    main()
