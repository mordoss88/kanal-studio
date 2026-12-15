"""Weekly picks (growth plan 2026-12-15): what to make next week, from our own comments + trends.

  python3 -m autopilot.picks            # print
  python3 -m autopilot.picks --report   # also open/comment the GitHub issue labelled "weekly-picks"

Reads (no Claude, read-only on the platforms):
  1. comments of the last 7 days on Poljo (FB + IG) and Istorija (comments.collect):
     - buyer intent: someone asks a price, where to buy, sells or looks for a machine/part.
       These are sponsor leads (a dealer or parts shop wants exactly these viewers).
     - questions and requests ("napravite ...", "a ...?"): the next video topics.
     - machine names counted across all comments: what people talk about most.
  2. data/trends.json (the daily trend scan): breakout videos of the week in our niches.
Then proposes 3 picks with a hook line each. Milos picks; the 3D thread makes them.
"""
import datetime as dt
import re
import sys
from collections import Counter

from . import store

PAGES = ("poljoprivreda", "istorija")
DAYS = 7
BUY = re.compile(r"\b(cen[aeu]|koliko (je )?ko[sš]t|ko[sš]ta|gde (da )?kupi|gde se kupuje|prodaj|prodajem|kupujem|kupio bih|"
                 r"tra[zž]im|delov[ie]|rezervn|polovn|kredit|lizing|evra|€|eur\b|dinara|km\b|kuna)", re.I)
ASK = re.compile(r"(\?|\bnapravite\b|\buradite\b|\bmo[zž]e li\b|\bmo[zž]ete li\b|\bobjasnite\b|\ba [a-zčćšđž]+ ?\?)", re.I)
MACHINES = ["imt 533", "imt 539", "imt 540", "imt 542", "imt 549", "imt 560", "imt 577", "imt", "rakovica", "zetor",
            "tomo vinković", "tomo", "torpedo", "ursus", "belarus", "mtz", "ferguson", "massey", "deutz", "fendt",
            "john deere", "new holland", "landini", "steyr", "zmaj", "kombajn", "fap", "zastava", "apn"]


def _since(days=DAYS):
    return dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)


def _when(text):
    try:
        return dt.datetime.fromisoformat((text or "").replace("Z", "+00:00").replace("+0000", "+00:00"))
    except ValueError:
        return None


def _stem(w):
    return w if len(w) <= 4 or w.isdigit() else w[:-1]   # "vinković"/"vinkovića"; short words exact ("tomo", not "tome")


def machines_in(text):
    """Machine names in a comment, any case ending; the most specific first ("imt 539" stops a second "imt")."""
    words = re.sub(r"[^a-z0-9čćšđž ]+", " ", (text or "").lower()).split()
    found = []
    for m in MACHINES:
        want = [_stem(w) for w in m.split()]
        hit = any(all(words[i + j].startswith(w) for j, w in enumerate(want))
                  for i in range(len(words) - len(want) + 1))
        if hit and not any(m in f for f in found):
            found.append(m)
    return found


def classify(rows):
    """-> {"buy": [...], "ask": [...], "machines": Counter} from comment rows (comments.collect shape)."""
    out = {"buy": [], "ask": [], "machines": Counter()}
    for r in rows:
        if r.get("ours") or r.get("hidden"):
            continue
        text = re.sub(r"https?://\S+|@\S+", "", r.get("text") or "").strip()   # links and @mentions say nothing
        if not text:
            continue
        for m in machines_in(text):
            out["machines"][m] += 1
        if BUY.search(text):
            out["buy"].append(r)
        elif ASK.search(text) and len(text) > 12:
            out["ask"].append(r)
    return out


def trend_rows(report, top=5):
    rows = [r for g in (report or {}).get("groups", {}).values() for r in g]
    return sorted(rows, key=lambda r: -r.get("views_per_day", 0))[:top]


def _name(m):
    return m.upper() if len(m) <= 4 or m.startswith("imt") else m.title()


def picks(cls, trends, top=3):
    """Up to three proposals: the most-named machine, the first viewer question, the best trend
    breakout; free places go to the next machine, then the next trends."""
    machines = [{"pick": f"{_name(m)}: 3D kako radi + cena danas", "why": f"{n} comments named it this week",
                 "hook": f"{_name(m)}: šta je unutra i koliko danas vredi?"}
                for m, n in cls["machines"].most_common(3)]
    asks = [{"pick": "Answer a viewer question", "why": f"asked on {q['page']} {q['platform']}: {q['text'][:120]}",
             "hook": "Pitali ste u komentarima, evo odgovora."} for q in cls["ask"][:2]]
    hot = [{"pick": f"Our take on: {t['title'][:70]}", "why": f"trend breakout, {t.get('views_per_day', 0):,} views/day ({t['url']})",
            "hook": "Isti test, ali na našem traktoru."} for t in trends]
    out = [x[0] for x in (machines, asks, hot) if x]
    rest = machines[1:] + hot[1:] + asks[1:]
    return (out + rest)[:top]


def text(cls, trends, chosen, since):
    lines = [f"Weekly picks, comments since {since:%Y-%m-%d} (Poljo FB+IG, Istorija FB+IG) and the trend scan.", "",
             "### Picks for next week"]
    lines += [f"{i}. **{p['pick']}** ({p['why']})\n   Hook: _{p['hook']}_" for i, p in enumerate(chosen, 1)] or ["- nothing strong this week"]
    lines += ["", f"### Buyer intent ({len(cls['buy'])}): sponsor leads, reply with facts only"]
    lines += [f"- {r['page']} {r['platform']} `{r['id']}` on _{r['post'][:40]}_: {(r['text'] or '').replace(chr(10), ' ')[:160]}"
              for r in cls["buy"][:15]] or ["- none"]
    lines += ["", f"### Questions and requests ({len(cls['ask'])})"]
    lines += [f"- {r['page']} {r['platform']}: {(r['text'] or '').replace(chr(10), ' ')[:160]}" for r in cls["ask"][:15]] or ["- none"]
    if cls["machines"]:
        lines += ["", "### Machines named in comments", ", ".join(f"{m} {n}" for m, n in cls["machines"].most_common(10))]
    if trends:
        lines += ["", "### Trend breakouts this week"]
        lines += [f"- [{t['title'][:70]}]({t['url']}) {t.get('views_per_day', 0):,}/day | {t.get('channel', '')}" for t in trends]
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from . import comments
    since = _since()
    errors = []
    try:
        rows = [r for r in comments.collect(PAGES) if (_when(r.get("time")) or since) >= since]
    except Exception as e:  # noqa: BLE001  trends alone are still worth a report
        rows, errors = [], [f"comments: {type(e).__name__}: {e}"]
    cls = classify(rows)
    trends = trend_rows(store.load_json(store.DATA / "trends.json", {}))
    body = text(cls, trends, picks(cls, trends), since)
    if errors:
        body += "\n\n### Errors\n" + "\n".join(f"- {e}" for e in errors)
    print(body)
    if "--report" in argv:
        from . import alerts
        alerts.report("weekly-picks", f"Weekly picks {store.now_local():%Y-%m-%d}", body, True)
    return cls


if __name__ == "__main__":
    main()
