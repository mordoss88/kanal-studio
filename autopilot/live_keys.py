"""Hand the logins that the Netlify function "live" needs to Netlify Blobs (2026-12-17, live dashboard numbers).

netlify/functions/live.js reads YouTube, Meta and TikTok numbers itself every few minutes. It needs the
same logins as the stats run, so stats.yml writes them after each run to the site's private blob store
"live", key "keys" (never in git, never on the public site):

  python3 -m autopilot.live_keys            # needs NETLIFY_AUTH_TOKEN, NETLIFY_SITE_ID
  python3 -m autopilot.live_keys --dry-run  # say what would be handed over, send nothing

TikTok: only an ACCESS token goes over (refreshed here when it has under 18 h left, so it lasts until the
next stats run). The refresh token stays in GitHub's secret; stats.yml's "Save rotated TikTok token"
step, which runs after this, writes any rotated one back. The function never refreshes TikTok itself.
"""
import json
import os
import sys

import requests

from . import store

STORE, KEY = "site:live", "keys"
TT_MIN_LEFT = 18 * 3600


def build(notes=None):
    notes = [] if notes is None else notes
    keys = {"at": store.now_local().isoformat(timespec="minutes"), "channels": {}}
    try:
        keys["google"] = {"client_id": store.app_cred("GOOGLE_CLIENT_ID"),
                          "client_secret": store.app_cred("GOOGLE_CLIENT_SECRET")}
    except SystemExit:
        notes.append("no Google app login: YouTube stays on the stats run")
    for name in store.channels():
        k = {}
        meta = store.account(f"meta:{name}")
        if meta and meta.get("ig_user_id") and meta.get("page_token"):
            k["ig"] = {"id": meta["ig_user_id"], "token": meta["page_token"]}
        if meta:  # same rule as stats.pull: Facebook only for channels with a Meta login
            fbm = store.meta_account(name, "facebook")
            if fbm and fbm.get("page_id") and fbm.get("page_token"):
                k["fb"] = {"id": fbm["page_id"], "token": fbm["page_token"]}
        yt = store.account(f"youtube:{name}")
        if yt and yt.get("refresh_token"):
            k["yt"] = {"refresh_token": yt["refresh_token"]}
        if store.account(f"tiktok:{name}"):
            try:
                from .publishers import tiktok
                tiktok._access_token(name, min_left=TT_MIN_LEFT)  # stores a rotated refresh token for the save step
                a = store.account(f"tiktok:{name}")
                k["tt"] = {"token": a["access_token"], "expires_at": int(a.get("access_expires_at") or 0)}
            except Exception as e:  # noqa: BLE001  the other platforms still go live
                notes.append(f"{name} tiktok: {e}")
        if k:   # a folded channel (channels.json "shown_as") lends its logins to the one it shows inside
            tgt = keys["channels"].setdefault(store.shown_as(name), {})
            for p, v in k.items():
                if p not in tgt or store.shown_as(name) == name:
                    tgt[p] = v
    return keys


def put(keys):
    site, tok = os.environ["NETLIFY_SITE_ID"], os.environ["NETLIFY_AUTH_TOKEN"]
    r = requests.put(f"https://api.netlify.com/api/v1/blobs/{site}/{STORE}/{KEY}", timeout=30,
                     headers={"Authorization": "Bearer " + tok, "Accept": "application/json;type=signed-url"})
    r.raise_for_status()
    requests.put(r.json()["url"], data=json.dumps(keys).encode(), timeout=30,
                 headers={"Cache-Control": "max-age=0, stale-while-revalidate=60"}).raise_for_status()


def describe(keys):
    """What went over, without a single token in it (this lands in the Actions log)."""
    return "; ".join(f"{c}: {', '.join(sorted(k))}" for c, k in sorted(keys["channels"].items())) or "nothing"


if __name__ == "__main__":
    notes = []
    keys = build(notes)
    for n in notes:
        print("note:", n)
    if "--dry-run" in sys.argv:
        print("Would hand over:", describe(keys))
    else:
        put(keys)
        print("Handed over to Netlify Blobs:", describe(keys))
