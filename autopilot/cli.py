"""autopilot: post one finished video everywhere from the tracker.

  python3 -m autopilot check                       which channels have which logins
  python3 -m autopilot post ist-zubi --dry-run     show what would be posted
  python3 -m autopilot post ist-zubi               post to every platform of its channel
  python3 -m autopilot post ist-zubi --only instagram,facebook
  python3 -m autopilot queue ist-zubi               opt a video in to automatic posting at its slot
  python3 -m autopilot seo suggest "imt traktor" [--lang sr] [--expand]   real search phrases (free autocomplete)
  python3 -m autopilot seo brief VIDEO_ID "topic"   save the best phrases on the video
  python3 -m autopilot seo check VIDEO_ID [--script script.json]   caption/hook/voice use them?
  python3 -m autopilot queue ist-zubi --runner actions   ...and let GitHub Actions (post.yml) post it
  python3 -m autopilot plan [--channel istorija] [--apply]   next free slots for ready videos
  python3 -m autopilot mix [--channel poljoprivreda] [--rebalance [--apply]]   70:30 proven mix + post gaps
  python3 -m autopilot run [--dry-run]             post everything queued and due (scheduler)
  python3 -m autopilot playlists [--channel X] [--dry-run]   create/fill YouTube playlists
  python3 -m autopilot stats                       pull views/likes/comments
  python3 -m autopilot due                         queued videos whose slot has come and aren't posted
  python3 -m autopilot channel handles|new|status|go-live ...   new channel setup (docs/NEW_CHANNEL.md)
  python3 -m autopilot auth meta [kombend] --user-token EAAB...   (naming a channel links only that one)
  python3 -m autopilot inbox new | send PLATFORM RECIPIENT "text" --mark MIDS | skip MIDS   Poljo DMs (approved replies only)
  python3 -m autopilot auth meta-refresh --user-token EAAB... --accounts meta:poljo-fb meta:poljoprivreda
  python3 -m autopilot auth youtube istorija [--url 'http://localhost/?code=...']
  python3 -m autopilot auth tiktok istorija  [--url 'https://.../?code=...']
"""
import argparse
import json
import os
import sys
import traceback
from datetime import timedelta

from . import ledger, store
from .publishers import meta, tiktok, youtube

PLATFORMS = ["instagram", "facebook", "youtube", "tiktok"]
DONE = {"published", "scheduled", "private-needs-tap", "in-inbox-needs-tap", "manual"}
# Nothing left to do. 2026-12-23: a duplicate skip was never stored, so the video stayed "due" for days:
# a post run every hour and an overdue alert that never closed.
SETTLED = DONE | {"skipped-duplicate"}


def settled(v, p, statuses=SETTLED):
    """True when platform p of video v needs no post. 2026-12-27 (Zaljubila se u Kineza): a Facebook reel
    scheduled for an OLD slot (Dec 9) was deleted on Dec 13 and the video moved to Dec 26, but its
    "scheduled" record stayed, so the runner skipped Facebook and the reel never went out. A Meta
    "scheduled" record whose time is more than 30 min off the video's current slot belongs to an
    old slot: treat it as not done (the FB/IG duplicate guard still checks for a live copy)."""
    prev = (v.get("publish") or {}).get(p) or {}
    if prev.get("status") not in statuses:
        return False
    if p in ("facebook", "instagram") and prev.get("status") == "scheduled" and prev.get("scheduled_for"):
        from datetime import datetime
        slot = store.parse_slot(v.get("scheduled"))
        try:
            when = datetime.fromisoformat(prev["scheduled_for"])
        except ValueError:
            return True
        if slot and abs((when - slot).total_seconds()) > 30 * 60:
            return False
    return True
# GitHub Actions (post.yml) sets these. AUTOPILOT_RUNNER=actions: only videos marked
# "runner": "actions" are posted, so the Video generation copy and Actions never post the
# same video. AUTOPILOT_SKIP=tiktok: platforms this runner leaves alone (post.yml sets it when
# the TikTok secrets aren't there; see tiktok_tokens.py).


def _runner_ok(v):
    """Each video has one runner. With AUTOPILOT_RUNNER set (post.yml: actions) only that runner's videos;
    without it (the copy in project files) only videos that have NO runner. Before 2026-12-15 an unset
    runner took every video, so `autopilot run` in project files listed Actions videos as due again
    (their results live in the repo, not in tracker.json) and could post them twice."""
    want = os.environ.get("AUTOPILOT_RUNNER")
    return v.get("runner") == want if want else not v.get("runner")


def _skipped():
    return {p.strip() for p in os.environ.get("AUTOPILOT_SKIP", "").split(",") if p.strip()}


def _video_ctx(video_id, dry_run=False):
    v = store.find_video(video_id)
    name, ch = store.channel_for_profile(v["profile"])
    path = store.media_path(v)
    if path is None:
        if not dry_run:
            raise SystemExit(f"File missing for '{video_id}': not in project files and no ingested release asset")
        path = store.ROOT / (v.get("file") or "missing")   # dry run still checks logins and caption
    caption = v.get("caption") or ""
    if not caption and v.get("caption_file"):
        caption = (store.ROOT / v["caption_file"]).read_text(encoding="utf-8").strip()
    if not caption:
        raise SystemExit(f"Video '{video_id}' has no caption in the tracker")
    return v, name, ch, path, caption


def seo_note(v, caption):
    """Search-phrase check of the caption (TikTok/YouTube search SEO, Milos 2026-12-09)."""
    from . import seo
    phrases = (v.get("seo") or {}).get("phrases") or []
    res = seo.check(caption, phrases)
    return {"ok": res["ok"], "problems": res["problems"]}


def tiktok_caption(caption, max_tags=5):
    """TikTok takes at most 5 hashtags (Milos rule 2026-12-03): keep the first 5, drop the rest."""
    import re
    seen = 0
    def keep(m):
        nonlocal seen
        seen += 1
        return m.group(0) if seen <= max_tags else ""
    out = re.sub(r"#\w+", keep, caption)
    return re.sub(r"[ \t]+\n", "\n", re.sub(r"[ \t]{2,}", " ", out)).strip()


def tiktok_message(video_id, title, caption):
    """Chat message for Milos, sent when a video lands in his TikTok inbox."""
    return (f"TikTok inbox: {title or video_id}\n"
            "Open TikTok, tap the inbox notification, paste this caption, add a sound, "
            "turn the AI label ON (mandatory, never skip it), check Stitch/Duet/Comments are ON, Post.\n\n"
            + tiktok_caption(caption))


TIKTOK_MODES = ("inbox", "hand", "no")


def tiktok_mode(v, ch):
    """How this video reaches TikTok: "inbox" (the robot uploads it to the TikTok inbox ~1 h before the
    slot and Milos finishes it in the app), "hand" (Milos posts the file himself) or "no".
    The video's own "tiktok" field decides when it is set (2026-12-16: after a Facebook catch-up moved
    Facebook out of autopilot_platforms, Kampala Hearts episodes silently lost their inbox upload).
    Without it: a channel with TikTok sends every video to the inbox, except a video whose
    autopilot_platforms leaves TikTok out (FB-only repost entries kfb-*/ifb-*/pfb-*) or that has
    tiktok_inbox=false."""
    mode = v.get("tiktok")
    if mode in TIKTOK_MODES:
        return mode
    if "tiktok" not in ch.get("platforms", []):
        return "no"
    if v.get("tiktok_inbox") is False:
        return "hand"
    plats = v.get("autopilot_platforms")
    return "no" if plats and "tiktok" not in plats else "inbox"


def tiktok_wanted(v, ch, name):
    """True when the robot should upload this video to the channel's TikTok inbox."""
    return (tiktok_mode(v, ch) == "inbox" and "tiktok" in ch.get("platforms", [])
            and bool(store.account(f"tiktok:{name}")))


def _replace_fb(name, v):
    """Repost entries (2026-12-14): v["replaces_fb"] = {"video": source id, "id": old FB reel id}.
    Reels posted while the Meta app was unpublished reached nobody; delete the old reel right
    before the new post and forget it in the ledger so the same file may go up again."""
    rep = v["replaces_fb"]
    if rep.get("deleted"):
        return
    state = meta.delete_facebook(name, rep["id"])
    ledger.forget(name, "facebook", rep["video"])
    try:
        src = store.find_video(rep["video"])
        old = dict((src.get("publish") or {}).get("facebook") or {})
        old.update(status="deleted", note=f"deleted {store.now_local():%Y-%m-%d %H:%M}, reposted as {v['id']}")
        store.record_publish(rep["video"], "facebook", old)
    except SystemExit:
        pass
    data = store.tracker()
    for x in data["videos"]:
        if x["id"] == v["id"]:
            x["replaces_fb"]["deleted"] = state
    store.save_tracker(data)
    rep["deleted"] = state


def post(video_id, only=None, dry_run=False, force=False, schedule=False):
    v, name, ch, path, caption = _video_ctx(video_id, dry_run)
    slot = store.parse_slot(v.get("scheduled"))
    future = slot if (schedule and slot and slot > store.now_local() + timedelta(minutes=12)) else None
    if ch.get("manual"):  # e.g. kombend: logins are for stats only, never post (Milos 2026-12-02, 2026-12-07)
        raise SystemExit(f"Channel '{name}' is manual: autopilot never posts there")
    targets = [p for p in ch.get("platforms", []) if (not only or p in only) and p not in _skipped()]
    already = v.get("publish", {})
    results = {}
    for p in targets:
        prev = already.get(p, {})
        if settled(v, p, DONE) and not force:
            results[p] = {"status": "skipped", "reason": f"already {prev['status']}", "url": prev.get("url")}
            continue
        if p == "facebook" and v.get("replaces_fb") and not dry_run and not future:
            _replace_fb(name, v)
        dup = None if force else ledger.check(name, p, v)
        if dup:   # same video file already live on this account under another id (2026-12-08)
            results[p] = {"status": "skipped-duplicate", "url": dup.get("url"),
                          "reason": f"same video file already {dup.get('status')} here as {dup['video']}"}
            if not dry_run:   # no url: stats must not count the other video's post twice
                store.record_publish(video_id, p, {"status": "skipped-duplicate", "reason": results[p]["reason"],
                                                   "at": store.now_local().strftime("%Y-%m-%d %H:%M")})
            continue
        try:
            if p == "instagram":
                if future:
                    r = {"status": "waiting", "reason": "Instagram API can't schedule; scheduler posts at the slot"}
                else:
                    r = meta.post_instagram(name, path, caption, dry_run)
            elif p == "facebook":
                # Never schedule FB natively: API-scheduled reels got <70 plays vs 2K-34K live
                # (Istorija, Dec 5-13 2026, reports/istorija-motion-hooks-2026-12-13.md).
                if future:
                    r = {"status": "waiting", "reason": "Facebook posts live at the slot (scheduled reels get no reach)"}
                else:
                    r = meta.post_facebook(name, path, caption, None, dry_run)
            elif p == "youtube":
                title = youtube.title_from_caption(caption, v.get("title", video_id))
                r = youtube.post(name, ch, path, caption, title, future, dry_run)
            elif p == "tiktok":
                if future:
                    r = {"status": "waiting", "reason": "inbox upload happens at the slot"}
                else:   # optional short TikTok cut (tracker "file_tiktok")
                    tpath = (store.media_path(v, "file_tiktok") if v.get("file_tiktok") else None) or path
                    r = tiktok.post(name, tpath, dry_run)
                    r["caption_to_paste"] = tiktok_caption(caption)
                    r["chat_message"] = tiktok_message(video_id, v.get("title"), caption)
            else:
                r = {"status": "error", "error": f"unknown platform {p}"}
        except SystemExit as e:
            r = {"status": "not-set-up", "error": str(e)}
        except Exception as e:  # keep going with the other platforms
            r = {"status": "error", "error": f"{type(e).__name__}: {e}"}
            traceback.print_exc(file=sys.stderr)
        if dry_run and r.get("status") == "dry-run" and not path.exists():
            r["media"] = "missing: hand the video over with handoff.py before going live"
        r["at"] = store.now_local().strftime("%Y-%m-%d %H:%M")
        if not dry_run and p in ("instagram", "facebook") and r.get("status") == "published" and r.get("id"):
            text = meta.first_comment_text(v, ch)   # a question under the reel to start comments (2026-12-15)
            if text:
                r["first_comment"] = meta.first_comment(name, p, r["id"], text)
        results[p] = r
        if not dry_run and r["status"] not in ("waiting", "not-set-up"):
            store.record_publish(video_id, p, r)
            ledger.record(name, p, v, r)
    out = {"video": video_id, "channel": name, "file": str(path), "slot": v.get("scheduled"),
           "results": results}
    out["seo"] = seo_note(v, caption)   # warning only: never blocks a post
    return out


STORY_KEYS = {"instagram": "ig_story", "facebook": "fb_story"}


def stories(video_id, platforms, dry_run=False):
    """Share a just-posted reel to the same account's Story (Milos OK 2026-12-15).
    platforms = where the reel went live in this pass. Only channels with "stories": [...] in
    channels.json; AUTOPILOT_NO_STORIES=1 turns it off. The short TikTok cut is preferred (hook
    first, under 60 s); longer files are cut to 59.5 s. Results live in v["stories"], not
    v["publish"], so stats and the dashboard never mistake a story for the reel.
    Returns {"ig_story": status, "fb_story": status} for the run summary."""
    if os.environ.get("AUTOPILOT_NO_STORIES"):
        return {}
    v = store.find_video(video_id)
    name, ch = store.channel_for_profile(v["profile"])
    wanted = [p for p in platforms if p in ch.get("stories", []) and p in STORY_KEYS]
    todo = [p for p in wanted if (v.get("stories") or {}).get(p, {}).get("status") not in DONE]
    if not todo:
        return {}
    out = {}
    src = (store.media_path(v, "file_tiktok") if v.get("file_tiktok") else None) or store.media_path(v)
    clip, cut = None, False
    for p in todo:
        try:
            if src is None:
                raise SystemExit("no video file for the story")
            if dry_run:
                r = (meta.post_instagram_story if p == "instagram" else meta.post_facebook_story)(name, src, True)
            else:
                if clip is None:
                    clip, cut = meta.story_copy(src)
                r = (meta.post_instagram_story if p == "instagram" else meta.post_facebook_story)(name, clip)
                if cut:
                    r["note"] = "cut to 59.5 s (stories max 60 s)"
        except SystemExit as e:
            r = {"status": "not-set-up", "error": str(e)}
        except Exception as e:  # a story must never break the reel results
            r = {"status": "error", "error": f"{type(e).__name__}: {e}"}
            traceback.print_exc(file=sys.stderr)
        r["at"] = store.now_local().strftime("%Y-%m-%d %H:%M")
        out[STORY_KEYS[p]] = r["status"]
        if not dry_run:
            data = store.tracker()
            for x in data["videos"]:
                if x["id"] == video_id:
                    x.setdefault("stories", {})[p] = r
            store.save_tracker(data)
    return out


def due(window_min=15):
    now = store.now_local()
    out = []
    for v in store.tracker()["videos"]:
        slot = store.parse_slot(v.get("scheduled"))
        if not v.get("autopilot") or not _runner_ok(v):  # opt-in: hand-posted videos are never touched
            continue
        if not slot or slot > now + timedelta(minutes=window_min) or v.get("status") == "posted":
            continue
        try:
            cname, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            continue
        if ch.get("manual"):
            continue
        pub = v.get("publish", {})
        allowed = v.get("autopilot_platforms") or ch.get("platforms", [])
        missing = [p for p in allowed if not settled(v, p) and p not in _skipped()]
        if missing and slot > now - timedelta(days=2):
            out.append({"video": v["id"], "slot": v["scheduled"], "missing": missing})
    return out


PLANNABLE = {"ready", "approved"}


def _slots(ch, day):
    conf = ch.get("slots", {})
    days = conf.get("days")  # optional: only these weekdays get a slot, e.g. ["tue", "wed", "fri", "sat"]
    if days and ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()] not in days:
        return []
    times = conf.get("weekend" if day.weekday() >= 5 else "weekdays", [])
    out = []
    for t in times:
        h, m = map(int, t.split(":"))
        out.append(day.replace(hour=h, minute=m, second=0, microsecond=0))
    return out


def plan(channel=None, days=14, apply=False):
    """Give every ready/approved video without a slot the next free slot of its
    channel, oldest video first. Dry unless apply=True; applying also queues them."""
    from . import mix
    data = store.tracker()
    now = store.now_local()
    taken, todo, busy = {}, [], {}
    for v in data["videos"]:
        try:
            name, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            continue
        if channel and name != channel:
            continue
        slot = store.parse_slot(v.get("scheduled"))
        if slot:
            taken.setdefault(name, set()).add(slot.strftime("%Y-%m-%d %H:%M"))
            busy.setdefault(name, []).append((slot, mix.platforms(v, ch)))
        elif v.get("status") in PLANNABLE and store.has_media(v):
            todo.append((name, ch, v))
    todo.sort(key=lambda t: (t[0], t[2].get("made", ""), t[2]["id"]))
    out = []
    # channels with a "mix" rule (Poljo, 70:30 proven formats): the mix planner places them
    for name in sorted({t[0] for t in todo if t[1].get("mix")}):
        r = mix.rebalance(name, apply=apply, now=now, extra=[t[2] for t in todo if t[0] == name])
        for m in r["moves"]:
            out.append({"video": m["video"], "channel": name, "slot": m["to"], "from": m["from"]} if m["to"]
                       else {"video": m["video"], "channel": name, "slot": None, "note": "no slot in 90 days"})
    todo = [t for t in todo if not t[1].get("mix")]
    cursor = {}

    def gap_ok(name, ch, v, s):
        gap = timedelta(hours=mix.gap_hours(ch))
        plats = mix.platforms(v, ch)
        return all(abs(s - b) >= gap or not (plats & p) for b, p in busy.get(name, []))
    for name, ch, v in todo:
        day = cursor.get(name, now)
        found = None
        for i in range(days + 1):
            d = (now + timedelta(days=i))
            for s in _slots(ch, d):
                key = s.strftime("%Y-%m-%d %H:%M")
                if (s > now + timedelta(minutes=30) and s >= day and key not in taken.setdefault(name, set())
                        and gap_ok(name, ch, v, s)):
                    found = s
                    break
            if found:
                break
        if not found:
            out.append({"video": v["id"], "channel": name, "slot": None, "note": f"no free slot in {days} days"})
            continue
        key = found.strftime("%Y-%m-%d %H:%M")
        taken[name].add(key)
        busy.setdefault(name, []).append((found, mix.platforms(v, ch)))
        cursor[name] = found
        out.append({"video": v["id"], "channel": name, "slot": key + " CET"})
    if apply:
        fresh = store.tracker()
        by_id = {o["video"]: o for o in out if o.get("slot") and "from" not in o}
        for v in fresh["videos"]:
            if v["id"] in by_id and not v.get("scheduled"):
                v["scheduled"] = by_id[v["id"]]["slot"]
                v["status"] = "scheduled"
                v["autopilot"] = True
        store.save_tracker(fresh)
    return out


def run(dry_run=False):
    """What the scheduler calls: post every queued video whose slot has come,
    only on the platforms still missing. Appends a line per post to runs.log."""
    done = [_post_item(item, dry_run) for item in due()]
    if not dry_run:
        _after_posting()
    return done


def post_now(video_id, dry_run=False):
    """Dashboard "Post it" (Milos 2026-12-16): post a queued video right now instead of at its slot,
    on every platform it still misses, the same way the slot pass would (stories, runs.log, "posted").
    A YouTube Short already uploaded with a later publishAt is made public now. Only videos this
    runner owns (post.yml: runner "actions"), so the project-files copy never posts it a second time."""
    from .publishers import youtube
    v = store.find_video(video_id)
    if not v.get("autopilot") or not _runner_ok(v):
        raise SystemExit(f"'{video_id}' is not queued for this runner, so Post it can't send it")
    if v.get("status") == "posted":
        raise SystemExit(f"'{video_id}' is already posted")
    name, ch = store.channel_for_profile(v["profile"])
    if ch.get("manual"):
        raise SystemExit(f"Channel '{name}' is manual: autopilot never posts there")
    pub = v.get("publish", {})
    allowed = v.get("autopilot_platforms") or ch.get("platforms", [])
    missing = [p for p in allowed if not settled(v, p) and p not in _skipped()]
    extra = {}
    yt = pub.get("youtube") or {}
    if "youtube" in allowed and yt.get("status") == "scheduled" and yt.get("id"):
        if dry_run:
            extra["youtube"] = "dry-run"
        else:
            token, _ = youtube._access_token(name)
            if youtube.make_public(token, yt["id"]):
                store.record_publish(video_id, "youtube", {**yt, "status": "published", "publish_at": None,
                                                          "at": store.now_local().strftime("%Y-%m-%d %H:%M"),
                                                          "note": "made public early (Post it)"})
                extra["youtube"] = "published"
            else:
                extra["youtube"] = "error"
    if not missing and not extra:
        raise SystemExit(f"'{video_id}' has nothing left to post")
    entry = _post_item({"video": video_id, "slot": v.get("scheduled"), "missing": missing, "extra": extra}, dry_run)
    if not dry_run:
        _after_posting()
    return entry


def _post_item(item, dry_run=False):
    """One video of a posting pass: post the missing platforms, log it, mark it posted, share stories."""
    # only=set() would mean "every platform", so an empty list posts nothing
    res = post(item["video"], only=set(item["missing"]), dry_run=dry_run) if item["missing"] else {"results": {}}
    statuses = {p: r["status"] for p, r in res["results"].items()}
    statuses.update(item.get("extra") or {})
    entry = {"video": item["video"], "slot": item["slot"], "results": statuses}
    tk = res["results"].get("tiktok", {})
    if tk.get("chat_message") and tk.get("status") == "in-inbox-needs-tap":
        entry["POST_THIS_TO_MILOS_IN_CHAT"] = tk["chat_message"]
    live = [p for p, r in res["results"].items() if r.get("status") in ("published", "dry-run")]
    story = stories(item["video"], live, dry_run)
    if not dry_run:
        store.RUNLOG.parent.mkdir(parents=True, exist_ok=True)
        with open(store.RUNLOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": store.now_local().isoformat(timespec="minutes"),
                                "video": item["video"], "results": statuses}, ensure_ascii=False) + "\n")
        if all(s in SETTLED for s in statuses.values()):
            data = store.tracker()
            for v in data["videos"]:
                if v["id"] == item["video"] and v.get("status") != "posted":
                    if any((r or {}).get("status") in DONE for r in (v.get("publish") or {}).values()):
                        v["status"] = "posted"
                        v["posted"] = store.now_local().strftime("%Y-%m-%d %H:%M CET")
                    else:   # only duplicate skips: it never went out under this id
                        v["status"] = "dropped"
            store.save_tracker(data)
    entry["results"].update(story)   # after the "posted" check: a failed story doesn't re-post the reel
    return entry


def _after_posting():
    """Catch videos uploaded by hand or by other scripts; fix drama caption links."""
    try:
        from . import playlists
        playlists.sync()
    except BaseException as e:  # noqa: BLE001  never break the scheduler
        print(f"playlists sync skipped: {e}", file=sys.stderr)
    try:  # drama captions: previous / next / Part 1 / playlist links (episode_links.py)
        from . import episode_links
        episode_links.run(log=lambda m: print(m, file=sys.stderr))
    except BaseException as e:  # noqa: BLE001
        print(f"episode links skipped: {e}", file=sys.stderr)


def tiktok_early(dry_run=False, lead_min=90):
    """TikTok inbox deliveries arrive ~1 h late (Milos 2026-12-06), so send them ~75 min BEFORE the
    slot: every queued video (of this runner) whose slot is within lead_min and not yet in the inbox.
    Separate from `run` (FB/IG/YouTube at the slot)."""
    now = store.now_local()
    done = []
    for v in store.tracker()["videos"]:
        slot = store.parse_slot(v.get("scheduled"))
        if not v.get("autopilot") or not _runner_ok(v) or not slot or v.get("status") == "posted":
            continue
        if not (now - timedelta(hours=1) < slot <= now + timedelta(minutes=lead_min)):
            continue
        try:
            name, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            continue
        if v.get("publish", {}).get("tiktok", {}).get("status") in SETTLED or not tiktok_wanted(v, ch, name) \
                or "tiktok" in _skipped():
            continue
        res = post(v["id"], only={"tiktok"}, dry_run=dry_run)
        tk = res["results"].get("tiktok", {})
        entry = {"video": v["id"], "slot": v["scheduled"], "tiktok": tk.get("status"), "error": tk.get("error")}
        if tk.get("chat_message") and tk.get("status") == "in-inbox-needs-tap":
            entry["POST_THIS_TO_MILOS_IN_CHAT"] = tk["chat_message"]
        done.append(entry)
    return done


def set_queue(video_id, on=True, runner=None):
    data = store.tracker()
    for v in data["videos"]:
        if v["id"] == video_id:
            v["autopilot"] = on
            if runner is not None:
                if runner:
                    v["runner"] = runner
                else:
                    v.pop("runner", None)
            store.save_tracker(data)
            return {"video": video_id, "autopilot": on, "runner": v.get("runner"), "slot": v.get("scheduled")}
    raise SystemExit(f"Video '{video_id}' not found")


def check():
    rows = {}
    for name, ch in store.channels().items():
        rows[name] = {}
        for p in ch.get("platforms", []):
            key = {"instagram": "meta", "facebook": "meta"}.get(p, p)
            a = store.account(f"{key}:{name}")
            rows[name][p] = "ready" if a else "needs login"
    return rows


def seo_cmd(args):
    from . import seo
    if args.action == "suggest":
        return seo.suggest(" ".join(args.args), args.lang, args.expand)[:args.top * 3]
    if args.action == "brief":
        video_id, topic = args.args[0], " ".join(args.args[1:])
        if not topic:
            raise SystemExit('Usage: seo brief VIDEO_ID "topic words"')
        found = seo.suggest(topic, args.lang, args.expand)[:args.top]
        v = store.find_video(video_id)
        v["seo"] = {"topic": topic, "lang": args.lang, "phrases": [f["phrase"] for f in found],
                    "at": store.now_local().strftime("%Y-%m-%d")}
        data = store.tracker()
        for i, x in enumerate(data["videos"]):
            if x["id"] == video_id:
                data["videos"][i] = v
        store.save_tracker(data)
        return v["seo"]
    v = store.find_video(args.args[0])   # no media file needed for a text check
    caption = v.get("caption") or ""
    if not caption and v.get("caption_file"):
        caption = (store.ROOT / v["caption_file"]).read_text(encoding="utf-8").strip()
    hook = voice = ""
    if args.script:
        hook, voice = seo.script_texts(args.script)
    return seo.check(caption, (v.get("seo") or {}).get("phrases") or [], hook, voice)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="autopilot", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post")
    p.add_argument("video")
    p.add_argument("--only", help="comma list: " + ",".join(PLATFORMS))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="post again even if already done")
    p.add_argument("--schedule", action="store_true",
                   help="use native scheduling for the tracker slot where the platform has it")
    q = sub.add_parser("queue", help="let the scheduler post this video at its tracker slot")
    q.add_argument("video")
    q.add_argument("--off", action="store_true")
    q.add_argument("--runner", help="who posts it: 'actions' = GitHub Actions post.yml; '' = clear")
    pl = sub.add_parser("plan", help="give ready videos the next free slots (dry unless --apply)")
    pl.add_argument("--channel")
    pl.add_argument("--days", type=int, default=14)
    pl.add_argument("--apply", action="store_true")
    rn = sub.add_parser("run", help="post everything queued and due (what the scheduler calls)")
    rn.add_argument("--dry-run", action="store_true")
    te = sub.add_parser("tiktok-early", help="send TikTok inbox uploads ~75 min before the slot")
    te.add_argument("--dry-run", action="store_true")
    sub.add_parser("due")
    so = sub.add_parser("seo", help="search phrases for captions/hooks/voiceover (free autocomplete)")
    so.add_argument("action", choices=["suggest", "brief", "check"])
    so.add_argument("args", nargs="+")
    so.add_argument("--lang", default="sr")
    so.add_argument("--expand", action="store_true", help="also try 'topic a'..'topic z' (slower)")
    so.add_argument("--top", type=int, default=8)
    so.add_argument("--script", help="render script.json to check hook + voiceover")
    sub.add_parser("stats", help="pull views/likes/comments into stats/stats.json and the tracker")
    sub.add_parser("check")
    ps = sub.add_parser("playlists", help="create YouTube playlists and add uploads to them (playlists.json)")
    ps.add_argument("--channel")
    ps.add_argument("--dry-run", action="store_true")
    lk = sub.add_parser("links", help="add previous/Part 1/playlist links to drama captions (YouTube, Facebook)")
    lk.add_argument("--dry-run", action="store_true")
    mx = sub.add_parser("mix", help="proven-format share (70:30) and same-account gaps; --rebalance re-plans slots")
    mx.add_argument("--channel")
    mx.add_argument("--days", type=int, default=14)
    mx.add_argument("--rebalance", action="store_true")
    mx.add_argument("--apply", action="store_true")
    sub.add_parser("runway", help="days of scheduled content left per profile/platform (alerts under 3)")
    cm = sub.add_parser("comments", help="Meta comments: new | seen IDS | like ID | reply ID TEXT | hide ID")
    cm.add_argument("action", choices=["new", "seen", "like", "reply", "hide"])
    cm.add_argument("args", nargs="*")
    cm.add_argument("--ig", action="store_true")
    cs = sub.add_parser("channel", help="new channel setup: handles | new | status | go-live (docs/NEW_CHANNEL.md)")
    cs.add_argument("action", choices=["handles", "new", "status", "go-live"])
    cs.add_argument("args", nargs="+", help="channel id (handles: one or more handles)")
    cs.add_argument("--name")
    cs.add_argument("--handle")
    cs.add_argument("--platforms", default="facebook,youtube")
    cs.add_argument("--slots", default="13:00,18:00")
    cs.add_argument("--language", default="sr")
    cs.add_argument("--only-linked", action="store_true", help="go-live: post on the linked platforms, skip the rest")
    cs.add_argument("--dry-run", action="store_true")
    ib = sub.add_parser("inbox", help="Meta DMs: new [CHANNEL] | send PLATFORM RECIPIENT TEXT --mark MIDS | skip MIDS")
    ib.add_argument("action", choices=["new", "send", "skip"])
    ib.add_argument("args", nargs="*")
    ib.add_argument("--channel", default="poljoprivreda")
    ib.add_argument("--mark", nargs="*", default=[], help="send: message ids this reply answers")
    a = sub.add_parser("auth")
    a.add_argument("platform", choices=["meta", "meta-refresh", "youtube", "tiktok"])
    a.add_argument("--accounts", nargs="*", default=[], help="meta-refresh: saved logins to update, e.g. meta:poljo-fb")
    a.add_argument("channel", nargs="?")
    a.add_argument("--user-token")
    a.add_argument("--url", help="the URL the browser landed on after login")
    args = ap.parse_args(argv)

    if args.cmd == "post":
        only = set(args.only.split(",")) if args.only else None
        out = post(args.video, only, args.dry_run, args.force, args.schedule)
    elif args.cmd == "queue":
        out = set_queue(args.video, not args.off, args.runner)
    elif args.cmd == "mix":
        from . import mix
        out = mix.main(args)
    elif args.cmd == "plan":
        out = plan(args.channel, args.days, args.apply)
    elif args.cmd == "tiktok-early":
        out = tiktok_early(args.dry_run)
    elif args.cmd == "run":
        out = run(args.dry_run)
    elif args.cmd == "stats":
        from . import stats
        print(stats.summary(stats.pull()))
        return
    elif args.cmd == "seo":
        out = seo_cmd(args)
    elif args.cmd == "due":
        out = due()
    elif args.cmd == "runway":
        from . import runway
        out = runway.check()
        out["material"], out["material_low"] = runway.material(out)
    elif args.cmd == "playlists":
        from . import playlists
        out = playlists.sync(args.channel, args.dry_run)
    elif args.cmd == "links":
        from . import episode_links
        log = []
        episode_links.run(args.dry_run, log.append)
        out = {"links": log}
    elif args.cmd == "comments":
        from . import comments as C
        if args.action == "new":
            out = C.new()
        elif args.action == "seen":
            out = C.mark_seen(args.args)
        elif args.action == "like":
            out = C.like(args.args[0])
        elif args.action == "reply":
            out = C.reply(args.args[0], " ".join(args.args[1:]), args.ig)
        else:
            out = C.hide(args.args[0], args.ig)
    elif args.cmd == "inbox":
        from . import inbox as I
        if args.action == "new":
            out = I.new(args.args or None)
        elif args.action == "skip":
            out = I.mark(args.args)
        else:
            if len(args.args) < 3:
                raise SystemExit('inbox send PLATFORM RECIPIENT "text" --mark MID [MID..]')
            out = I.send(args.channel, args.args[0], args.args[1], " ".join(args.args[2:]), args.mark)
    elif args.cmd == "check":
        out = check()
    elif args.cmd == "channel":
        from . import channel_setup as CS
        cid = args.args[0]
        if args.action == "handles":
            out = {h: CS.handle_free(h) for h in args.args}
        elif args.action == "new":
            if not args.name:
                raise SystemExit("--name is required (exact FB page / channel name)")
            out = CS.new(cid, args.name, args.platforms.split(","), args.slots.split(","), args.language, args.handle)
        elif args.action == "status":
            out = CS.status(cid)
        else:
            out = CS.go_live(cid, args.dry_run, args.only_linked)
    else:
        if args.platform == "meta-refresh":
            from . import inbox as I
            if not (args.user_token and args.accounts):
                raise SystemExit("Need --user-token and --accounts meta:<name> ...")
            out = I.refresh_tokens(args.user_token, args.accounts)
        elif args.platform == "meta":
            if not args.user_token:
                raise SystemExit("Need --user-token from Graph API Explorer")
            found, pages = meta.auth(args.user_token, args.channel)
            out = {"linked": found, "pages_seen": pages}
        elif not args.channel:
            raise SystemExit("Name the channel, e.g. istorija")
        elif args.platform == "youtube":
            out = ({"channel_title": youtube.auth_finish(args.channel, args.url)} if args.url
                   else {"open_this": youtube.auth_url()})
        else:
            out = ({"open_id": tiktok.auth_finish(args.channel, args.url)} if args.url
                   else {"open_this": tiktok.auth_url(args.channel)})
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
