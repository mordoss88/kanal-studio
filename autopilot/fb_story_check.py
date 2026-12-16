"""Look at what a Page video story left on the Page (2026-12-16: Milos sees auto Stories on the Poljo timeline).

  python3 -m autopilot.fb_story_check CHANNEL [--hide]

Prints the page's stories, recent feed posts and recent videos with their ids, so we can see which object
shows on the timeline. --hide sets is_hidden=true on recent feed posts that are story copies (their
attached video is one of our story video ids from data/videos/*.json "stories").
"""
import json
import sys

import requests

from . import store
from .publishers import meta


def get(path, tok, **params):
    r = requests.get(f"{meta.GRAPH}/{path}", params={"access_token": tok, **params}, timeout=60)
    return r.json()


def story_ids():
    out = set()
    for v in store.tracker()["videos"]:
        for r in (v.get("stories") or {}).values():
            for k in ("id", "post_id"):
                if r.get(k):
                    out.add(str(r[k]))
    return out


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    ch, hide = argv[0], "--hide" in argv
    a = meta._acct(ch, "facebook")
    tok, page = a["page_token"], a["page_id"]
    ours = story_ids()
    print("our story ids:", sorted(ours))
    print("== stories"); print(json.dumps(get(f"{page}/stories", tok), indent=1)[:3000])
    feed = get(f"{page}/feed", tok, limit=8,
               fields="id,created_time,message,status_type,is_hidden,permalink_url,attachments{type,target,media_type,url}")
    print("== feed"); print(json.dumps(feed, indent=1)[:6000])
    print("== videos"); print(json.dumps(get(f"{page}/videos", tok, limit=6,
                                             fields="id,created_time,published,permalink_url,description"), indent=1)[:3000])
    if not hide:
        return
    for p in feed.get("data", []):
        ids = {p["id"], p["id"].split("_")[-1]}
        for at in (p.get("attachments") or {}).get("data", []):
            tid = ((at.get("target") or {}).get("id"))
            if tid:
                ids.add(str(tid))
        if ids & ours and not p.get("is_hidden"):
            r = requests.post(f"{meta.GRAPH}/{p['id']}", data={"access_token": tok, "is_hidden": "true"}, timeout=60)
            print("hide", p["id"], r.status_code, r.text[:200])


if __name__ == "__main__":
    main()
