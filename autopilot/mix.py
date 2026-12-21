"""Content mix and spacing rules for the posting queue (Milos, 2026-12-17).

1. Proven formats first, 70:30. Videos of a format that is proven to work on a channel get ~70% of
   the slots, everything else ~30%. Both are kept; the weaker format is spread out, never dropped.
   Poljo: 3D tractor/machine videos (and other tractor/machine videos) are proven; the photo
   stories (numbered "Zanimljiva poljoprivreda" explainers) are the 30%.
2. Spacing. Two posts on the same account (channel + platform) are never closer than
   min_gap_hours (default 3 h, the common advice for Reels/Shorts on one account).

channels.json, per channel (only channels with "mix" are re-planned; the gap check runs everywhere):
  "mix": {
    "proven_share": 0.7,
    "formats": {"masine-3d": "regex on id + title + file", ...},   first match wins, else "ostalo"
    "proven": ["masine-3d"],
    "times": ["12:00", "16:00", "19:30"],     daily slot grid, must be >= min_gap_hours apart
    "min_gap_hours": 3
  }

  python3 -m autopilot mix [--channel poljoprivreda] [--days 14]   share, format views, gap clashes
  python3 -m autopilot mix [--channel X] --rebalance [--apply]   re-plan future slots (mix channels)
                                                                  or only fix gap clashes (the others)

Re-planning only moves videos that nothing has touched yet: status scheduled, runner actions, no
platform result at all (a YouTube upload with a publishAt stays where it is), slot after today,
and no "pin": true. Fixed videos keep their slot and count toward the mix and the gaps.
Proven videos go first (Milos 2026-12-21: "3D videos go first, at least 2 3D and one photo story"):
per account (channel + platform) each day gets up to 2 proven videos in the earliest slots and 1 other
in the latest slot; new videos for several platforms are placed before single-platform backfills.
Videos for different platforms may share a slot. When the proven videos run out, the other format
keeps its one slot a day and the proven slots stay empty; the report says how many proven videos
the next week still needs.
"""
import json
import re
import statistics
from datetime import datetime, time, timedelta

from . import store

DEFAULT_GAP_H = 3
OTHER = "ostalo"


def conf(channel):
    return store.channels()[channel].get("mix") or {}


def gap_hours(ch):
    return (ch.get("mix") or {}).get("min_gap_hours", ch.get("min_gap_hours", DEFAULT_GAP_H))


def fmt(v, mix):
    text = " ".join(str(v.get(k) or "") for k in ("id", "title", "file", "format")).lower()
    for name, rx in (mix.get("formats") or {}).items():
        if re.search(rx, text):
            return name
    return OTHER


def is_proven(v, mix):
    return fmt(v, mix) in set(mix.get("proven") or [])


def platforms(v, ch):
    return set(v.get("autopilot_platforms") or ch.get("platforms") or [])


def views(v):
    st = v.get("stats") or {}
    return sum((s.get("views") or 0) for s in st.values() if isinstance(s, dict))


def _channel_videos(channel):
    ch = store.channels()[channel]
    profs = set(ch.get("tracker_profiles") or [])
    return ch, [v for v in store.tracker()["videos"] if v.get("profile") in profs]


def format_views(channel):
    """Median views (all platforms summed) of posted videos per format: the proof behind "proven"."""
    ch, vids = _channel_videos(channel)
    mix = ch.get("mix") or {}
    by = {}
    for v in vids:
        if v.get("status") == "posted" and v.get("stats") and not v["id"].startswith("pfb-"):
            by.setdefault(fmt(v, mix), []).append(views(v))
    return {f: {"posted": len(x), "median_views": int(statistics.median(x))} for f, x in sorted(by.items())}


def _scheduled(vids):
    out = []
    for v in vids:
        slot = store.parse_slot(v.get("scheduled"))
        if slot and v.get("status") == "scheduled":
            out.append((slot, v))
    return sorted(out, key=lambda t: (t[0], t[1]["id"]))


def gap_clashes(channel, start=None, days=14):
    """Pairs of upcoming posts on the same account closer than the channel's gap."""
    ch, vids = _channel_videos(channel)
    if ch.get("manual"):
        return []
    gap = timedelta(hours=gap_hours(ch))
    start = start or store.now_local()
    end = start + timedelta(days=days)
    rows = [(s, v) for s, v in _scheduled(vids) if start <= s <= end]
    out = []
    for i, (s1, a) in enumerate(rows):
        for s2, b in rows[i + 1:]:
            if s2 - s1 >= gap:
                break
            both = sorted(platforms(a, ch) & platforms(b, ch))
            if both:
                out.append({"a": a["id"], "a_slot": s1.strftime("%Y-%m-%d %H:%M"), "b": b["id"],
                            "b_slot": s2.strftime("%Y-%m-%d %H:%M"), "platforms": both,
                            "minutes": int((s2 - s1).total_seconds() // 60)})
    return out


def share(channel, start=None, days=7):
    ch, vids = _channel_videos(channel)
    mix = ch.get("mix") or {}
    start = start or store.now_local()
    rows = [v for s, v in _scheduled(vids) if start <= s < start + timedelta(days=days)]
    p = sum(1 for v in rows if is_proven(v, mix))
    return {"days": days, "proven": p, "other": len(rows) - p,
            "share": round(p / len(rows), 2) if rows else None, "target": mix.get("proven_share")}


def movable(v, first_day):
    slot = store.parse_slot(v.get("scheduled"))
    return (v.get("status") == "scheduled" and v.get("runner") == "actions" and v.get("autopilot")
            and not v.get("publish") and not v.get("pin") and slot is not None and slot.date() >= first_day)


def rebalance(channel, apply=False, now=None, extra=()):
    """Re-plan the channel's movable future slots by the mix rules. extra = unscheduled ready videos
    (plan) to place as well. Returns {moves, unplaced, share, need_proven_next_week}."""
    ch, vids = _channel_videos(channel)
    mix = ch.get("mix") or {}
    if not mix.get("times"):
        raise SystemExit(f"Channel '{channel}' has no mix.times in channels.json")
    now = now or store.now_local()
    first = (now + timedelta(days=1)).date()
    gap = timedelta(hours=gap_hours(ch))
    target = mix.get("proven_share", 0.7)
    times = sorted(time(*map(int, t.split(":"))) for t in mix["times"])
    n = len(times)
    other_cap = max(1, round(n * (1 - target)))
    proven_cap = n - other_cap

    move = [v for v in vids if movable(v, first)] + list(extra)
    move_ids = {v["id"] for v in move}
    fixed = [(s, v) for s, v in _scheduled(vids) if v["id"] not in move_ids and s >= now - gap]
    placed = [(s, platforms(v, ch)) for s, v in fixed]

    # 3D first (Milos 2026-12-21): new multi-platform videos before single-platform backfills,
    # then by their old slot. Each account (channel + platform) gets per day up to proven_cap
    # proven videos in the EARLIEST slots and other_cap others in the LATEST slot, so the day
    # opens with 3D and ends with the photo story. Videos on different platforms can share a slot.
    def order(v):
        return (-len(platforms(v, ch)), store.parse_slot(v.get("scheduled")) or datetime.max.replace(tzinfo=store.TZ),
                v.get("made", ""), v["id"])
    proven = sorted((v for v in move if is_proven(v, mix)), key=order)
    other = sorted((v for v in move if not is_proven(v, mix)), key=order)

    def fits(slot, plats):
        if slot <= now + timedelta(minutes=30):
            return False
        return all(abs(slot - s) >= gap or not (plats & p) for s, p in placed)

    new = {}
    day = first
    for _ in range(90):
        if not proven and not other:
            break
        count = {}
        for s, v in fixed:
            if s.date() == day:
                for p in platforms(v, ch):
                    k = (p, is_proven(v, mix))
                    count[k] = count.get(k, 0) + 1
        slots = [datetime.combine(day, t, store.TZ) for t in times]
        for queue, kind, cap, slot_order in ((proven, True, proven_cap, slots), (other, False, other_cap, slots[::-1])):
            for s in slot_order:
                for v in list(queue):
                    plats = platforms(v, ch)
                    if all(count.get((p, kind), 0) < cap for p in plats) and fits(s, plats):
                        queue.remove(v)
                        new[v["id"]] = s
                        placed.append((s, plats))
                        for p in plats:
                            count[(p, kind)] = count.get((p, kind), 0) + 1
        day += timedelta(days=1)

    moves = []
    for v in move:
        s = new.get(v["id"])
        old = v.get("scheduled")
        key = s.strftime("%Y-%m-%d %H:%M") + " CET" if s else None
        if key != old:
            moves.append({"video": v["id"], "format": fmt(v, mix), "from": old, "to": key})
    if apply:
        data = store.tracker()
        for v in data["videos"]:
            if v["id"] in new:
                key = new[v["id"]].strftime("%Y-%m-%d %H:%M") + " CET"
                if v.get("scheduled") != key:
                    v["scheduled"] = key
                    v["status"] = "scheduled"
                    v["autopilot"] = True
        store.save_tracker(data)
    week_slots = 7 * proven_cap
    by_id = {v["id"]: v for v in move}
    final = [(s, v) for s, v in fixed] + [(s, by_id[i]) for i, s in new.items()]
    have = sum(1 for s, v in final if first <= s.date() < first + timedelta(days=7) and is_proven(v, mix))
    return {"channel": channel, "rule": f"{proven_cap} proven + {other_cap} other a day at {', '.join(mix['times'])}, "
                                       f">= {gap_hours(ch)} h apart per account",
            "moves": moves, "unplaced": [v["id"] for v in proven + other],
            "need_proven_next_week": max(0, week_slots - have)}


def fix_gaps(channel, apply=False, now=None, days=30):
    """Channels without "mix": move a movable post that sits too close to another post on the same
    account to the nearest time on the same day that keeps the gap (earlier first, 09:00-22:30,
    30-minute steps). The other post keeps its slot. Returns the moves; clashes it can't fix stay
    in the daily runway issue."""
    ch, vids = _channel_videos(channel)
    if ch.get("manual"):
        return {"channel": channel, "moves": []}
    now = now or store.now_local()
    first = (now + timedelta(days=1)).date()
    gap = timedelta(hours=gap_hours(ch))
    rows = [(s, v) for s, v in _scheduled(vids) if now - gap <= s <= now + timedelta(days=days)]
    at = {v["id"]: s for s, v in rows}

    def clash(v, s):
        return any(o["id"] != v["id"] and abs(at[o["id"]] - s) < gap and platforms(o, ch) & platforms(v, ch)
                   for _, o in rows)
    moves = []
    for _, v in rows:
        s = at[v["id"]]
        if not movable(v, first) or not clash(v, s):
            continue
        day0 = s.replace(hour=9, minute=0)
        cands = [day0 + timedelta(minutes=30 * i) for i in range(28)]
        cands.sort(key=lambda c: (c > s, abs(c - s)))
        for c in cands:
            if c > now + timedelta(minutes=30) and not clash(v, c):
                moves.append({"video": v["id"], "from": v["scheduled"], "to": c.strftime("%Y-%m-%d %H:%M") + " CET"})
                at[v["id"]] = c
                break
    if apply and moves:
        data = store.tracker()
        to = {m["video"]: m["to"] for m in moves}
        for v in data["videos"]:
            if v["id"] in to:
                v["scheduled"] = to[v["id"]]
        store.save_tracker(data)
    return {"channel": channel, "rule": f">= {gap_hours(ch)} h apart per account", "moves": moves}


def report(channel=None, days=14):
    out = {}
    for name, ch in store.channels().items():
        if (channel and name != channel) or ch.get("manual"):
            continue
        r = {"gap_clashes": gap_clashes(name, days=days)}
        if ch.get("mix"):
            r["share_7d"] = share(name)
            r["format_views"] = format_views(name)
        out[name] = r
    return out


def alert_lines(rep):
    """Lines for the daily runway issue: gap clashes and a mix below target."""
    lines = []
    for name, r in rep.items():
        for c in r.get("gap_clashes", []):
            lines.append(f"- **{name}** {'/'.join(c['platforms'])}: {c['a']} {c['a_slot']} and {c['b']} "
                         f"{c['b_slot']} are only {c['minutes']} min apart")
        sh = r.get("share_7d") or {}
        if sh.get("share") is not None and sh.get("target") and sh["share"] < sh["target"] - 0.05:
            lines.append(f"- **{name}** mix next 7 days: {sh['proven']} proven vs {sh['other']} other "
                         f"({int(sh['share'] * 100)}%, target {int(sh['target'] * 100)}%). Make more proven-format videos.")
    return lines


def main(args):
    if args.rebalance:
        out = []
        for name, ch in store.channels().items():
            if (args.channel and name != args.channel) or ch.get("manual"):
                continue
            out.append(rebalance(name, apply=args.apply) if ch.get("mix") else fix_gaps(name, apply=args.apply))
        return out
    return report(args.channel, args.days)


if __name__ == "__main__":
    import sys
    print(json.dumps(report(sys.argv[1] if len(sys.argv) > 1 else None), ensure_ascii=False, indent=1))
