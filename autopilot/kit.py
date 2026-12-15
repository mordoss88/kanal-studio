"""Media kit page for sponsors (growth plan 2026-12-15): /kit/ on the dashboard site, live numbers.

Built by publish_stats.build from the same stats as the dashboard; config in kit.json (packages,
contact, show_prices). Serbian, because the buyers are ex-YU agro businesses. Prices stay hidden
until Milos confirms them (show_prices: true).
"""
import html
from datetime import datetime

from . import store

CONFIG = store.TOOL_DIR / "kit.json"
NAMES = {"facebook": "Facebook", "instagram": "Instagram", "youtube": "YouTube", "tiktok": "TikTok"}


def _n(x):
    x = int(x or 0)
    if x >= 1_000_000:
        return f"{x / 1e6:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " mil."
    if x >= 10_000:
        return f"{round(x / 1000)} hilj."
    return f"{x:,}".replace(",", ".")


def numbers(out, conf):
    rows, followers, per = [], 0, []
    for ch, plats in conf["channels"].items():
        for p in plats:
            rs = [r for r in (out.get("channels", {}).get(ch, {}).get(p) or []) if r.get("views") and not r.get("publish_at")]
            f = (out.get("followers", {}).get(ch) or {}).get(p) or 0
            followers += f
            v = sum(r["views"] for r in rs)
            per.append({"platform": NAMES.get(p, p), "followers": f, "views": v, "videos": len(rs)})
            rows += [dict(r, p=p) for r in rs]
    views = sum(r["views"] for r in rows)
    eng = sum((r.get("likes") or 0) + (r.get("comments") or 0) + (r.get("shares") or 0) for r in rows)
    top = sorted(rows, key=lambda r: -r["views"])[:5]
    return {"views": views, "followers": followers, "videos": len(rows), "per": per, "top": top,
            "eng_pct": round(100 * eng / views, 1) if views else 0}


def render(out, conf=None):
    conf = store.load_json(CONFIG, {}) if conf is None else conf
    if not conf.get("channels"):
        return None
    k = numbers(out, conf)
    e = html.escape
    at = (out.get("at") or datetime.now().isoformat())[:10]
    rate = conf.get("rsd_per_eur", 117)
    per = "".join(f"<div class=c><b>{_n(x['followers'])}</b><span>pratilaca na {e(x['platform'])}</span>"
                  f"<small>{_n(x['views'])} pregleda, {x['videos']} videa</small></div>" for x in k["per"] if x["videos"] or x["followers"])
    top = "".join(f"<li><a href='{e(r.get('url') or '#')}' target=_blank rel=noopener>"
                  f"{e(((r.get('title') or r.get('caption') or '').splitlines() or [''])[0][:80])}</a>"
                  f"<span>{_n(r['views'])} · {NAMES.get(r['p'], r['p'])}</span></li>" for r in k["top"])
    pk = ""
    for p in conf.get("packages", []):
        price = (f"<b class=pr>{p['eur']} € <small>({p['eur'] * rate:,} RSD)</small></b>".replace(",", ".")
                 if conf.get("show_prices") and p.get("eur") else "<b class=pr>cena na upit</b>")
        pk += f"<div class=c><h3>{e(p['name'])}</h3><p>{e(p['what'])}</p>{price}</div>"
    c = conf.get("contact", {})
    return f"""<!doctype html><html lang=sr><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{e(conf.get('brand', ''))}: saradnja</title><meta name=robots content=noindex>
<style>
body{{margin:0;font:16px/1.5 system-ui,sans-serif;background:#16181d;color:#eef0f3}}
main{{max-width:880px;margin:auto;padding:32px 20px 60px}}
h1{{font-size:30px;margin:0 0 6px;background:linear-gradient(90deg,#c6f432,#a8e6cf,#ffd3b6);-webkit-background-clip:text;background-clip:text;color:transparent}}
h2{{margin:40px 0 14px;font-size:20px}} .sub{{color:#aab;margin:0}}
.g{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:16px}}
.c{{background:#1e2128;border-radius:18px;padding:18px;box-shadow:6px 6px 14px #0f1014,-4px -4px 12px #262a33}}
.c b{{display:block;font-size:26px;color:#c6f432}} .c span{{display:block}} .c small{{color:#99a}}
.c h3{{margin:0 0 6px}} .c p{{margin:0 0 12px;color:#ccd}} .pr{{font-size:20px!important}}
ol{{padding-left:20px}} li{{margin:8px 0}} li span{{color:#99a;margin-left:8px;white-space:nowrap}} a{{color:#a8e6cf}}
.btn{{display:inline-block;margin-top:12px;padding:12px 22px;border-radius:14px;background:#c6f432;color:#16181d;font-weight:700;text-decoration:none}}
footer{{margin-top:40px;color:#778;font-size:13px}}
</style></head><body><main>
<h1>{e(conf.get('brand', ''))}</h1><p class=sub>{e(conf.get('tagline', ''))}</p>
<h2>Publika</h2>
<div class=g><div class=c><b>{_n(k['views'])}</b><span>pregleda ukupno</span><small>{k['videos']} videa</small></div>
<div class=c><b>{_n(k['followers'])}</b><span>pratilaca</span><small>Srbija i region (ex-YU)</small></div>
<div class=c><b>{str(k['eng_pct']).replace('.', ',')}%</b><span>angažovanje</span><small>lajkovi, komentari i deljenja / pregledi</small></div></div>
<div class=g style="margin-top:16px">{per}</div>
<h2>Najgledaniji videi</h2><ol>{top}</ol>
<h2>Ko gleda</h2><p>Poljoprivrednici, vlasnici i kupci traktora i mašina, ljubitelji domaćih mašina (IMT, Rakovica, Tomo Vinković, Zetor). U komentarima se pita za cene, delove i prodaju, pa je ovo publika koja kupuje.</p>
<h2>Saradnja</h2><div class=g>{pk}</div>
<a class=btn href="{e(c.get('url', '#'))}" target=_blank rel=noopener>{e(c.get('label', 'Kontakt'))}</a>
<footer>Brojke se osvežavaju automatski, poslednje {at}. Svi videi su označeni kao sadržaj napravljen uz pomoć AI.</footer>
</main></body></html>"""
