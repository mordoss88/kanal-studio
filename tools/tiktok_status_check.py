"""One-off: ask TikTok what happened to recent inbox uploads (read-only, prints only)."""
import glob, json, sys
from autopilot.publishers import tiktok

since = sys.argv[1] if len(sys.argv) > 1 else "2026-12-14"
rows = []
for f in sorted(glob.glob("data/videos/*.json")):
    v = json.load(open(f))
    tt = (v.get("publish") or {}).get("tiktok") or {}
    pid = tt.get("publish_id")
    if not pid:
        continue
    ch = v.get("tiktok_account") or v["profile"]
    if ch == "kiki":
        ch = "lovelies"
    rows.append((str(v.get("scheduled")), v["id"], ch, pid))
for s, vid, ch, pid in sorted(rows):
    if s[:10] < since or len(sys.argv) > 2:
        continue
    try:
        r = tiktok.check_status(ch, pid)
    except Exception as e:  # noqa
        r = {"exception": str(e)}
    print(json.dumps({"slot": s, "id": vid, "account": ch, "resp": r}, ensure_ascii=False))

for ch in ("kombend",):
    for x in tiktok.list_videos(ch, pages=1):
        print(json.dumps({"live": ch, "t": x.get("create_time"), "views": x.get("view_count"),
                          "desc": (x.get("video_description") or x.get("title") or "")[:70]}, ensure_ascii=False))
