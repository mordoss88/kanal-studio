import sys, json, copy
sys.path.insert(0, '/mnt/project-files/tools/autopilot')
from autopilot import store, cli
from autopilot.publishers import youtube
vid, slot = sys.argv[1], sys.argv[2]
v, name, ch, path, caption = cli._video_ctx(vid)
ch2 = copy.deepcopy(ch); ch2.setdefault("youtube", {})["audited"] = True
title = youtube.title_from_caption(caption, v.get("title", vid))
r = youtube.post(name, ch2, path, caption, title, True, store.parse_slot(slot), False)
r["at"] = store.now_local().strftime("%Y-%m-%d %H:%M"); r["publish_at"] = slot
store.record_publish(vid, "youtube", r)
print(json.dumps(r, ensure_ascii=False))
