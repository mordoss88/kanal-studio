import sys, json, copy, requests
from datetime import datetime, timedelta
sys.path.insert(0, '/mnt/project-files/tools/autopilot')
from autopilot import store
from autopilot.publishers import youtube
ROOT = store.ROOT
MAN = ROOT / "dramas/kampala-hearts/manifest.json"
a = store.account("meta:lovelies")
r = requests.get(f"https://graph.facebook.com/v27.0/{a['page_id']}/videos",
                 params={"fields": "description", "limit": 50, "access_token": a["page_token"]}).json()
descs = [x.get("description", "") for x in r["data"]]
def find(pred):
    for d in descs:
        if pred(d): return d
    raise SystemExit("no caption")
_, ch = store.channel_for_profile("lovelies")
ch2 = copy.deepcopy(ch); y = ch2.setdefault("youtube", {}); y["audited"] = True; y["category_id"] = 24
ch2["language"] = "en"
m = store.load_json(MAN)
start = datetime(2026, 12, 2, 15, 30, tzinfo=store.TZ)
dry = "--dry" in sys.argv
for i, e in enumerate(m["episodes"]):
    n, t = e["n"], e["title"]
    if e.get("youtube", {}).get("id"): print(n, "skip, already", e["youtube"]["id"]); continue
    if n == 1: cap = find(lambda d: d.startswith("She saved a stranger"))
    elif n == 2: cap = find(lambda d: d.startswith("Never!"))
    elif n == 11: cap = find(lambda d: "Grand Finale" in d)
    else: cap = find(lambda d, t=t: f": {t}" in d.split("\n")[0])
    title = f"Kampala Hearts • Part {n}: {t}" if n < 11 else "Kampala Hearts • Grand Finale: I Object"
    when = start + timedelta(days=i)
    path = ROOT / e["outputs"][0]
    if dry: print(n, when, title, "|", cap[:60]); continue
    res = youtube.post("lovelies", ch2, path, cap, title, True, when, False)
    res["publish_at"] = when.strftime("%Y-%m-%d %H:%M")
    fresh = store.load_json(MAN); fresh["episodes"][i]["youtube"] = res; store.save_json(MAN, fresh)
    print(n, json.dumps(res, ensure_ascii=False))
