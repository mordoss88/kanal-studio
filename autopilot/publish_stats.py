"""Token-free stats dashboard: pull stats, build a static page, deploy it to Netlify.

Runs from GitHub Actions or cron with no Claude involved:
  python3 -m autopilot.publish_stats            # pull + build + deploy
  python3 -m autopilot.publish_stats --no-deploy  # pull + build only (out dir: build/)
Env: NETLIFY_AUTH_TOKEN, NETLIFY_SITE_ID (deploy); AUTOPILOT_SECRETS (tokens.json path);
STATS_PATH (obscure folder name on the site, default 'stats-x7k2'). --draft: draft deploy for testing.
"""
import difflib
import html
from datetime import timedelta
import io
import json
import os
import re
import shutil
import sys
import textwrap
import zipfile
from pathlib import Path

import requests

from . import stats, store

BUILD = store.TOOL_DIR / "build"
PATH = os.environ.get("STATS_PATH", "stats-x7k2")
NAMES = {"istorija": "Istorija bez filtera", "lovelies": "Kiki Tells", "poljoprivreda": "Zanimljiva poljoprivreda",
         "tractoranatomy": "Tractor Anatomy", "jugolab": "Jugo Lab"}
# kombend (ex Koma TikTok) shows inside poljoprivreda since 2026-12-21: channels.json "shown_as".


def _n(v):
    return "–" if v is None else f"{v:,}"


PAGE = r"""<!doctype html><html lang=en><script>document.documentElement.dataset.theme=localStorage.theme||"dark"</script><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta name=robots content=noindex>
<title>Kanal Studio</title>
<style>
:root{--bg:#090a0e;--sf:#1a1d27;--tx:#f8f9fc;--mu:#b4bacb;--lime:#d9f67a;--pink:#ff5c8a;--red:#ff4d4d;--grn:#3ddc97;--lil:#c4a7ff;--yel:#ffe08a;--fb:#6ea8ff;--ig:#ff5c8a;--yt:#ff6b6b;
--neo:inset 0 0 0 1px rgba(255,255,255,.08),inset 0 1px 0 rgba(255,255,255,.06),8px 8px 20px rgba(0,0,0,.7),-6px -6px 14px rgba(255,255,255,.03);--neoin:inset 0 0 0 1px rgba(255,255,255,.07),inset 5px 5px 10px rgba(0,0,0,.6),inset -4px -4px 9px rgba(255,255,255,.04)}
*{box-sizing:border-box}
body{margin:0;color:var(--tx);font:15px/1.4 system-ui,-apple-system,sans-serif;min-height:100vh;
background:radial-gradient(900px 500px at 12% -5%,rgba(255,92,138,.30),transparent 60%),radial-gradient(800px 500px at 100% 8%,rgba(196,167,255,.22),transparent 60%),radial-gradient(900px 600px at 50% 105%,rgba(61,220,151,.16),transparent 60%),var(--bg);background-attachment:fixed}

h1x{font-size:34px;line-height:1.05;margin:4px 0 4px;letter-spacing:-1px;color:var(--lime);font-weight:900}
.mu,.meta{color:var(--mu);font-size:13px}
.cost{display:inline-block;font-size:12px;font-weight:700;color:var(--yel);white-space:nowrap}.pls .cost{margin-left:2px;vertical-align:middle}.cost.est{font-weight:600;opacity:.85}[data-theme=light] .cost{color:#8a6a00}
.tabs{display:flex;gap:10px;overflow-x:auto;padding:12px 4px 16px}
.tab{background:var(--sf);border:0;color:var(--mu);padding:10px 16px;font:inherit;font-weight:700;white-space:nowrap;cursor:pointer;border-radius:14px;box-shadow:var(--neo);display:flex;align-items:center}
.tab.on{color:#101010;background:linear-gradient(135deg,var(--lime),var(--grn));box-shadow:var(--neoin),0 0 0 1px rgba(217,246,122,.4)}
.kpi{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:6px 0 18px}

.k{background:var(--sf);border-radius:18px;padding:14px 14px 12px;box-shadow:var(--neo);position:relative;overflow:hidden}
.k:before{content:"";position:absolute;inset:0;background:linear-gradient(135deg,rgba(217,246,122,.10),transparent 55%);pointer-events:none}
.k b{display:block;font-size:26px;line-height:1.1;color:var(--lime);font-weight:900;letter-spacing:-.5px}
.k span{color:var(--mu);font-size:11.5px;text-transform:uppercase;letter-spacing:.8px}
.bar{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 16px;padding:12px;border-radius:18px;background:var(--sf);box-shadow:var(--neo)}
#chips{grid-column:1/-1}input{grid-column:1/-1}
@media(min-width:760px){.bar{grid-template-columns:1fr auto auto 150px 150px 150px}#chips{grid-column:1/-1}input{grid-column:auto}}
#chips{display:flex;flex-wrap:wrap;gap:8px}
.chip{border:0;background:var(--sf);color:var(--mu);border-radius:12px;padding:8px 13px;font:inherit;font-size:13px;font-weight:600;cursor:pointer;box-shadow:var(--neo)}
.chip.on{color:var(--lime);box-shadow:var(--neoin)}
input,select{background:var(--sf);border:0;color:var(--tx);border-radius:12px;padding:10px 12px;font:inherit;font-size:14px;box-shadow:var(--neoin);min-width:0;width:100%}
.list{display:grid;gap:12px}
.row{display:grid;grid-template-columns:1fr auto;gap:6px 14px;align-items:center;background:var(--sf);border-radius:16px;padding:12px 14px;box-shadow:var(--neo);border-left:4px solid var(--c,var(--lime))}
.row.Facebook{--c:var(--fb)}.row.Instagram{--c:var(--ig)}.row.YouTube{--c:var(--yt)}.row.TikTok{--c:var(--tx)}
.row{transition:transform .18s,box-shadow .18s}.row:hover{transform:translateY(-3px);box-shadow:var(--neo),0 0 0 1px rgba(217,246,122,.35),0 10px 30px rgba(217,246,122,.08)}
.row a{color:var(--tx);text-decoration:none;font-weight:700}.row a:hover{color:var(--lime)}
.tag{display:inline-block;font-size:10.5px;font-weight:800;text-transform:uppercase;letter-spacing:.6px;border-radius:8px;padding:2px 8px;margin-right:8px;color:#0b0c10}
.tag.Facebook{background:var(--fb)}.tag.Instagram{background:var(--ig)}.tag.YouTube{background:var(--yt)}.tag.TikTok{background:#fff}
.st{display:inline-block;font-size:10.5px;font-weight:800;text-transform:uppercase;letter-spacing:.6px;border-radius:8px;padding:2px 8px;margin-right:8px;color:#0b0c10}
.s-hot{background:linear-gradient(135deg,var(--yel),var(--pink))}.s-Planned{background:#aab3c5}.s-Scripted{background:var(--lil)}.s-Made{background:var(--yel)}.s-Waiting{background:#ff9f6e}.s-Scheduled{background:var(--grn)}
.num{text-align:right;font-weight:900;font-size:24px;color:var(--lime);letter-spacing:-.5px}.num small{display:block;color:var(--mu);font-weight:500;font-size:11px;letter-spacing:0}
.av{width:30px;height:30px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:8px;background:#333;box-shadow:var(--neo)}
.tab .av{width:24px;height:24px;margin-right:8px}.mini{width:18px;height:18px;border-radius:50%;vertical-align:middle;margin-right:6px}
.empty{color:var(--mu);text-align:center;padding:34px}

.app{display:grid;grid-template-columns:1fr;gap:18px;max-width:1400px;margin:auto;padding:16px}
@media(min-width:900px){.app{grid-template-columns:300px 1fr}.side{align-self:start}
 .tabs{flex-direction:column;overflow:visible;padding:4px 2px 14px}.tab{width:100%}}
.logo{display:flex;align-items:center;gap:12px;padding:4px 2px 14px;font-size:26px;font-weight:900;letter-spacing:-1.2px;line-height:1;text-transform:uppercase}.logo svg{flex:none}.logo i{font-style:normal;color:var(--lime)}
.upd{display:flex;gap:10px;align-items:center;background:var(--sf);border-radius:16px;padding:12px 14px;box-shadow:var(--neo);margin-bottom:6px}
.upd small{display:block;color:var(--mu);font-size:11px;text-transform:uppercase;letter-spacing:.8px}.upd b{font-size:17px;color:var(--lime)}
.upd i.late{background:var(--yel);box-shadow:0 0 0 4px rgba(255,224,138,.18),0 0 12px var(--yel)}.upd i{width:10px;height:10px;border-radius:50%;background:var(--grn);box-shadow:0 0 0 4px rgba(61,220,151,.18),0 0 12px var(--grn);flex:none}
.side .kpi{grid-template-columns:1fr 1fr!important;margin:0}
.chips{display:flex;flex-wrap:wrap;gap:8px;grid-column:1/-1}.chips:empty{display:none}
.list{grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}
.row{grid-template-columns:1fr;align-content:space-between;min-height:150px;border-left:0;border-top:4px solid var(--c,var(--lime))}
.row b,.row a{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;margin-top:8px}
.num{text-align:left;display:flex;align-items:baseline;gap:6px}.num small{display:inline}
.row.s-Planned,.row.s-Scripted,.row.s-Made,.row.s-Waiting,.row.s-Scheduled{background:var(--sf)}
.pls{margin-top:8px}.pls .tag{font-size:9.5px;padding:1px 6px}

/* spacing + responsive */
.side{scrollbar-width:none}.side::-webkit-scrollbar{display:none}
@media(max-width:899px){.side{display:flex;flex-direction:column}.side>*{order:2}.side>.logo{order:0}.side>.tabs{order:1;margin:0 0 8px;padding:6px 0 14px;flex-wrap:wrap;overflow:visible}.side>.tabs .tab{flex:1 1 auto;justify-content:center;padding:9px 12px}}
/* big, easy scrollbars (2026-12-17): page + tab strip + tables, lime thumb you can grab */
html{scrollbar-width:auto;scrollbar-color:var(--lime) var(--sf)}
::-webkit-scrollbar{width:16px;height:12px}
::-webkit-scrollbar-track{background:var(--sf)}
::-webkit-scrollbar-thumb{background:var(--lime);border-radius:10px;border:3px solid var(--sf);min-height:60px}
::-webkit-scrollbar-thumb:hover{background:var(--grn)}
.tabs{scrollbar-color:var(--lime) transparent}
#top{position:fixed;right:18px;bottom:18px;z-index:8;width:56px;height:56px;border:0;border-radius:50%;font:900 24px/1 system-ui;color:#101010;background:linear-gradient(135deg,var(--lime),var(--grn));box-shadow:0 6px 24px rgba(0,0,0,.5);cursor:pointer;opacity:0;transform:translateY(20px);pointer-events:none;transition:.2s}
#top.on{opacity:1;transform:none;pointer-events:auto}
.app>*,.side>*,.bar>*{min-width:0}body{overflow-x:clip}
.app{gap:28px;padding:24px}
.side>*{margin-bottom:16px}
.tabs{gap:12px}.kpi{gap:14px}
.bar{gap:12px;padding:16px;margin-bottom:24px}
.list{gap:20px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}
.row{padding:18px;gap:10px}
@media(max-width:899px){.app{padding:14px;gap:16px}.tabs{padding:4px 2px 10px}.side .kpi{grid-template-columns:repeat(3,1fr)!important}.list{gap:14px}}
@media(max-width:520px){.side .kpi{grid-template-columns:1fr 1fr!important}.k b{font-size:21px}.bar{grid-template-columns:1fr 1fr}.bar select{grid-column:auto}.list{grid-template-columns:1fr}#view{display:none}.seg button{padding:10px 8px}}
.theme{display:flex;align-items:center;justify-content:space-between;width:100%;background:var(--sf);border:0;color:var(--tx);font:inherit;font-weight:700;border-radius:14px;padding:11px 14px;box-shadow:var(--neo);cursor:pointer}
.theme span{font-size:12px;color:var(--mu);font-weight:600}
/* light = retro 90s */
[data-theme=light]{--bg:#c0c0c0;--sf:#d4d0c8;--tx:#111;--mu:#4a4a4a;--lime:#6d6875;--grn:#e5989b;--pink:#e5989b;--lil:#b5838d;--yel:#ffcdb2;--fb:#6d6875;--ig:#e5989b;--yt:#ffb4a2;
--neo:inset -2px -2px 0 #808080,inset 2px 2px 0 #fff,inset -3px -3px 0 #a0a0a0,1px 1px 0 #404040;--neoin:inset 2px 2px 0 #808080,inset -2px -2px 0 #fff,inset 3px 3px 0 #404040}
[data-theme=light] body{background:#c0c0c0 repeating-linear-gradient(0deg,transparent 0 3px,rgba(0,0,0,.025) 3px 4px);font-family:Tahoma,Verdana,"Segoe UI",sans-serif}
[data-theme=light] .tab,[data-theme=light] .k,[data-theme=light] .bar,[data-theme=light] .row,[data-theme=light] .chip,[data-theme=light] input,[data-theme=light] select,[data-theme=light] .upd,[data-theme=light] .theme,[data-theme=light] .av,[data-theme=light] .tag,[data-theme=light] .st{border-radius:0}
[data-theme=light] input,[data-theme=light] select{background:#fff}
[data-theme=light] .tab.on{background:linear-gradient(90deg,#6d6875,#b5838d);color:#fff;box-shadow:var(--neoin)}
[data-theme=light] .chip.on{color:#111;background:#ffcdb2}
[data-theme=light] .k:before{background:linear-gradient(90deg,#6d6875,#b5838d,#e5989b,#ffb4a2,#ffcdb2);inset:0 0 auto 0;height:5px}
[data-theme=light] .k b,[data-theme=light] .num{color:#6d6875;font-family:"Courier New",monospace;letter-spacing:-1px}
[data-theme=light] .logo{background:linear-gradient(90deg,#6d6875,#b5838d,#e5989b);color:#fff;padding:8px 12px;box-shadow:var(--neo)}
[data-theme=light] .logo i{color:#ffcdb2}[data-theme=light] .logo rect{fill:#111}[data-theme=light] .logo path{fill:#ffcdb2}
[data-theme=light] .upd b{color:#6d6875;font-family:"Courier New",monospace}
[data-theme=light] .upd i.late{background:var(--yel);box-shadow:0 0 0 4px rgba(255,224,138,.18),0 0 12px var(--yel)}.upd i{background:#e5989b;box-shadow:0 0 0 3px #ffcdb2}
[data-theme=light] .tag.Facebook{color:#fff}
[data-theme=light] .row:hover{box-shadow:var(--neo)}[data-theme=light] .row a{color:#111}[data-theme=light] .row a:hover{color:#b5838d}

#view{white-space:nowrap}
.list.one{grid-template-columns:1fr;gap:12px}
.list.one .row{min-height:0;grid-template-columns:1fr auto;align-items:center}
.list.one .row b,.list.one .row a{-webkit-line-clamp:1}
.list.one .num{justify-content:flex-end}
@media(max-width:520px){.list.one .row{grid-template-columns:1fr}.list.one .num{justify-content:flex-start}}

.upd{position:relative}.refresh{margin-left:auto;border:0;background:var(--sf);color:var(--lime);font-size:20px;width:40px;height:40px;border-radius:12px;box-shadow:var(--neo);cursor:pointer}
.refresh:disabled{cursor:progress;opacity:.8}.prog{position:absolute;left:14px;right:14px;bottom:6px;height:3px;border-radius:3px;overflow:hidden}.prog b{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--lime),var(--grn));transition:width .8s}
.refresh{position:relative;display:grid;place-items:center;flex:none}.refresh .ri{width:20px;height:20px;transition:opacity .2s,transform .4s}.refresh:hover:not(:disabled) .ri{transform:rotate(-60deg)}
.refresh .ld{position:absolute;inset:9px;border-radius:50%;border:2.5px solid color-mix(in srgb,var(--lime) 20%,transparent);border-top-color:var(--lime);border-right-color:var(--lime);opacity:0;transition:opacity .2s;animation:sp .75s cubic-bezier(.5,.15,.5,.85) infinite}
.refresh:active,.refresh.spin{box-shadow:var(--neoin)}.refresh.spin .ri{opacity:0;transform:scale(.4)}.refresh.spin .ld{opacity:1}@keyframes sp{to{transform:rotate(360deg)}}
.prog b{background:linear-gradient(90deg,var(--lime),var(--grn),var(--lime));background-size:200% 100%;animation:sh 1.4s linear infinite}@keyframes sh{to{background-position:-200% 0}}
.upd:has(.spin) i{animation:pu 1.2s ease-in-out infinite}@keyframes pu{50%{transform:scale(.6);opacity:.5}}
@media(prefers-reduced-motion:reduce){.refresh .ld{animation-duration:2s}.prog b,.upd:has(.spin) i{animation:none}}
.runnow{display:block;font-size:12px;color:var(--mu);padding:0 4px}.runnow a{color:var(--mu)}.runnow a:hover{color:var(--lime)}
[data-theme=light] .refresh{border-radius:0;color:#6d6875}

.pcard{display:flex!important;flex-direction:column;align-items:stretch;text-align:left;gap:8px;min-height:0!important}.pcard>*{text-align:left}
.ph{justify-content:flex-start}
.ph{display:flex;align-items:center;gap:0;font-size:12.5px;color:var(--mu)}.ph .av{width:24px;height:24px}
.pch{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ph .st{margin:0 0 0 8px}
.pt{font-size:16px;line-height:1.3;margin:2px 0 0!important}
.pw{font-size:12.5px;color:var(--mu)}.pw b{color:var(--lime);display:inline;margin:0;-webkit-line-clamp:unset}
.pn{font-size:12.5px;color:var(--mu);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pcard .pls{margin-top:auto;display:flex;flex-wrap:wrap;gap:6px}.pcard .pls .tag{margin:0}
.chip .av{width:18px;height:18px;margin-right:6px;box-shadow:none}
.play{color:#101010!important;background:linear-gradient(135deg,var(--lime),var(--grn))}[data-theme=light] .play{color:#fff!important;background:linear-gradient(90deg,#6d6875,#b5838d)}
.num .play{margin-left:auto;align-self:center;letter-spacing:0}.list.one .num .play{margin-left:10px}
#wv{position:fixed;inset:0;z-index:20;background:rgba(0,0,0,.86);display:none;align-items:center;justify-content:center;padding:12px}#wv.on{display:flex}
#wv .wb{display:flex;flex-direction:column;gap:10px;max-width:100%;max-height:100%;min-width:min(340px,100%)}
#wv .wh{display:flex;align-items:center;gap:12px;color:#fff;font-weight:700;width:0;min-width:100%}#wv .wh span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#wv .wx{flex:none;width:44px;height:44px;border:0;border-radius:50%;background:#fff;color:#101010;font:900 18px/1 system-ui;cursor:pointer}
#wv video{display:block;margin:auto;max-width:100%;height:calc(100dvh - 150px);min-height:200px;background:#000;border-radius:14px;object-fit:contain}
#wv iframe{display:block;margin:auto;border:0;width:min(420px,calc(100vw - 24px));height:min(747px,calc(100dvh - 150px));background:#000;border-radius:14px}
#wv .wm{color:#fff;font-size:14px;max-width:420px}#wv .bts{justify-content:center}#wv .chip{color:#fff;background:#262a36;box-shadow:none}
.fl{align-self:center;font-size:12px;font-weight:700;color:var(--mu)}.fch b{margin-left:3px;opacity:.75}
.sep{display:inline-block;width:12px}
.dh{grid-column:1/-1;margin:14px 4px 0;font-size:13px;font-weight:800;text-transform:uppercase;letter-spacing:.8px;color:var(--lime)}.dh:first-child{margin-top:0}
.pvb{font-size:14px;padding:10px 15px}.pvb b{margin-left:4px;opacity:.8}.pvb .ic{display:inline-block;width:15px;height:15px;vertical-align:-2px}
.cap{white-space:pre-wrap;font-size:14px;line-height:1.45;padding:12px;border-radius:12px;box-shadow:var(--neoin);overflow-wrap:anywhere;user-select:all}
a.chip{text-decoration:none;display:inline-flex;align-items:center}.chip.warn{background:var(--pink);color:#fff;border-color:var(--pink)}.pcard .bts .chip[disabled]{opacity:.7}
.snd{font-size:13px;color:var(--mu)}.snd b{color:var(--tx);display:inline;margin:0}.bts{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}
.tt.dn{opacity:.45}.pn.mb{display:block;color:var(--tx);border-left:3px solid var(--yel);padding-left:10px}.pn.mb a{display:inline;color:var(--lime);text-decoration:underline}.tip2{grid-column:1/-1;font-size:12.5px;color:var(--mu);padding:0 4px}.s-Onhold,.s-Overdue{background:var(--pink)}.s-Idea{background:#aab3c5}
[data-theme=light] .dh{color:#6d6875}
.cm .ctx{font-size:15px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:6;-webkit-box-orient:vertical;overflow:hidden}
.cm .lk{margin-left:8px;font-weight:800;color:var(--pink);white-space:nowrap}.cm .ph .tag{margin:0 0 0 8px}.cm .pn a{color:var(--mu);display:inline;-webkit-line-clamp:unset;font-weight:600}.cm .pn a:hover{color:var(--lime)}
[data-theme=light] .cm .lk{color:#b5838d}

.pchip{display:inline-flex;align-items:center;justify-content:center;min-width:40px;height:36px;padding:0 12px}.ic{width:18px;height:18px;display:block}
.pchip.facebook.on{color:var(--fb)}.pchip.instagram.on{color:var(--ig)}.pchip.youtube.on{color:var(--yt)}.pchip.tiktok.on{color:var(--tx)}
.seg{display:flex;gap:4px;padding:4px;border-radius:12px;box-shadow:var(--neoin);background:var(--sf)}
.seg button{flex:1;border:0;background:none;color:var(--mu);font:inherit;font-size:13px;font-weight:700;padding:6px 12px;border-radius:9px;cursor:pointer;white-space:nowrap}
.seg button.on{color:#101010;background:linear-gradient(135deg,var(--lime),var(--grn))}
[data-theme=light] .seg,[data-theme=light] .seg button{border-radius:0}[data-theme=light] .seg button.on{color:#fff;background:linear-gradient(90deg,#6d6875,#b5838d)}
.list.one .pcard .pt{-webkit-line-clamp:2}
:root{--v-facebook:#338ced;--v-youtube:#eb6263;--v-instagram:#9887ef;--v-tiktok:#00a888;--grid:rgba(255,255,255,.09)}
[data-theme=light]{--v-facebook:#1f6fd0;--v-youtube:#d63a3b;--v-instagram:#6a4ce2;--v-tiktok:#00866a;--grid:rgba(0,0,0,.12)}
.list.gr{display:block;columns:auto}.charts>.cc:first-child{grid-column:1/-1}.charts{display:grid;gap:14px}@media(min-width:1200px){.charts{grid-template-columns:1fr 1fr}}
.cc{background:var(--sf);border-radius:18px;padding:14px 16px 10px;box-shadow:var(--neo);min-width:0;position:relative}
.cc h3{margin:0;font-size:16px}.cc .sub{color:var(--mu);font-size:12.5px;margin:2px 0 8px}
.cc svg.ch{display:block;width:100%;overflow:visible}.cc svg text{fill:var(--mu);font-size:11px}.cc svg text.el{fill:var(--tx);font-weight:700}
.lg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--tx);margin:0 0 6px}.lg span{display:inline-flex;align-items:center;gap:6px}.lg i{width:10px;height:10px;border-radius:50%;background:var(--c)}
.cc details{margin-top:6px;font-size:12.5px;color:var(--mu)}.cc summary{cursor:pointer}
.cc table{border-collapse:collapse;width:100%;margin-top:6px;font-variant-numeric:tabular-nums}.cc td,.cc th{padding:3px 6px;text-align:right;border-bottom:1px solid var(--grid)}.cc td:first-child,.cc th:first-child{text-align:left}
.cc .tw{overflow:visible}.cc table{table-layout:fixed}.cc td,.cc th{overflow-wrap:anywhere}@media(max-width:600px){.cc table{font-size:11.5px}.cc td,.cc th{padding:3px 3px}}
.cnote{color:var(--mu);font-size:13px;padding:26px 8px;text-align:center}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--sf);color:var(--tx);border-radius:10px;padding:8px 10px;font-size:12.5px;box-shadow:0 6px 24px rgba(0,0,0,.45),inset 0 0 0 1px var(--grid);display:none;min-width:140px}
#tip b{display:block;margin-bottom:4px}#tip div{display:flex;align-items:center;gap:6px;justify-content:space-between}#tip i{width:8px;height:8px;border-radius:50%;background:var(--c);display:inline-block;margin-right:6px}
[data-theme=light] .cc,[data-theme=light] #tip{border-radius:0}
.tag.pdone{opacity:.45;text-decoration:line-through}
/* ---- Records tab (2026-12-24, Milos: "numbers that boost my morale") */
.rec{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(270px,1fr))}
.rec .hero{grid-column:1/-1;background:var(--sf);border-radius:22px;padding:22px 22px 18px;box-shadow:var(--neo);position:relative;overflow:hidden}
.rec .hero:before{content:"";position:absolute;inset:0;background:radial-gradient(circle at 100% 0,rgba(217,246,122,.22),transparent 55%),radial-gradient(circle at 0 100%,rgba(196,167,255,.18),transparent 50%);pointer-events:none}
.rec .hero small{color:var(--mu);font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.8px}
.rec .big{font-size:clamp(44px,9vw,76px);font-weight:900;line-height:1;margin:6px 0 4px;background:linear-gradient(90deg,var(--lime),var(--grn),var(--lil));-webkit-background-clip:text;background-clip:text;color:transparent;font-variant-numeric:tabular-nums}
.rec .hero p{margin:4px 0 0;color:var(--tx);font-size:15px}.rec .hero p b{color:var(--lime)}
.rec .hs{display:flex;flex-wrap:wrap;gap:10px 22px;margin-top:14px}.rec .hs div{font-size:13px;color:var(--mu)}.rec .hs b{display:block;font-size:22px;color:var(--tx);font-variant-numeric:tabular-nums}
.rc{background:var(--sf);border-radius:18px;padding:16px;box-shadow:var(--neo);display:flex;flex-direction:column;gap:6px;min-width:0;position:relative}
.rc .rl{font-size:12.5px;font-weight:800;text-transform:uppercase;letter-spacing:.7px;color:var(--mu);display:flex;align-items:center;gap:8px}.rc .rl i{font-style:normal;font-size:18px}
.rc .rv{font-size:34px;font-weight:900;color:var(--lime);line-height:1.05;font-variant-numeric:tabular-nums}.rc .rv small{font-size:14px;color:var(--mu);font-weight:700;margin-left:6px}
.rc .rt{font-size:15px;font-weight:700;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;color:var(--tx);text-decoration:none}.rc a.rt:hover{color:var(--lime)}
.rc .rm{font-size:12.5px;color:var(--mu);display:flex;align-items:center;flex-wrap:wrap;gap:4px 6px}.rc .rm .av{width:20px;height:20px;margin:0;flex:none}.rc .rm span:not(.tag){flex:0 1 auto;min-width:0}.rc .rm .tag{margin:0}
.sct{grid-column:1/-1;overflow-x:auto}.sct table{border-collapse:collapse;width:100%;font-size:13.5px;font-variant-numeric:tabular-nums}.sct td,.sct th{padding:6px 8px;text-align:left;border-bottom:1px solid var(--grid);vertical-align:top}.sct th{color:var(--mu);font-size:12px;font-weight:700}.sct td.x{text-align:right;font-weight:800;white-space:nowrap}.gA{color:var(--lime)}.gB{color:var(--grn)}.gC{color:var(--yel)}.gD{color:var(--pink)}.sct small{color:var(--mu)}
.rsec{grid-column:1/-1;margin:10px 4px 0;font-size:13px;font-weight:800;text-transform:uppercase;letter-spacing:.8px;color:var(--lime)}
.mile{display:flex;flex-direction:column;gap:6px}.mile .bar2{height:12px;border-radius:8px;box-shadow:var(--neoin);overflow:hidden}.mile .bar2 b{display:block;height:100%;border-radius:8px;background:linear-gradient(90deg,var(--lime),var(--grn))}
.mile .mt{display:flex;justify-content:space-between;font-size:12.5px;color:var(--mu)}.mile .mt b{color:var(--tx)}
.tops{grid-column:1/-1;display:flex;flex-direction:column;gap:8px}
.tr{background:var(--sf);border-radius:14px;padding:10px 14px;box-shadow:var(--neo);display:grid;grid-template-columns:34px 1fr auto;gap:10px;align-items:center}
.tr .no{font-size:20px;font-weight:900;color:var(--mu);text-align:center}.tr:nth-child(1) .no{color:var(--yel)}.tr:nth-child(2) .no{color:#d7dbe6}.tr:nth-child(3) .no{color:#e0a36b}
.tr .tt2{font-weight:700;font-size:14.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tr .pp{display:flex;flex-wrap:wrap;gap:4px 10px;font-size:12px;color:var(--mu);margin-top:3px}.tr .pp a{color:var(--mu);text-decoration:none;display:inline-flex;align-items:center;gap:4px}.tr .pp a:hover{color:var(--lime)}.tr .pp .ic{width:13px;height:13px}
.tr .vv{font-size:18px;font-weight:900;color:var(--lime);text-align:right;font-variant-numeric:tabular-nums}.tr .vv small{display:block;font-size:11px;color:var(--mu);font-weight:700}
.aud h3{display:flex;align-items:center;gap:8px}.aud h3 .av{width:24px;height:24px;margin:0;flex:none}
.ag{display:grid;gap:14px 26px;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr))}.ab h4{margin:4px 0 6px;font-size:13px;color:var(--mu)}
.al{display:grid;grid-template-columns:1fr auto;gap:2px 8px;font-size:13.5px;margin:0 0 7px}.al span{min-width:0;overflow-wrap:anywhere}.al em{font-style:normal;font-weight:700;font-variant-numeric:tabular-nums}
.al i{grid-column:1/-1;height:6px;border-radius:4px;background:var(--grid);overflow:hidden}.al i b{display:block;height:100%;border-radius:0 4px 4px 0;background:var(--c)}
.fan a{color:var(--tx);text-decoration:none}.fan a:hover{color:var(--lime)}
.paid{font-size:11px;font-weight:800;padding:2px 7px;border-radius:8px;background:var(--yel);color:#101010}
@media(max-width:520px){.rc .rv{font-size:30px}.tr{grid-template-columns:26px 1fr auto;padding:10px}}
[data-theme=light] .rec .hero,[data-theme=light] .rc,[data-theme=light] .tr,[data-theme=light] .mile .bar2,[data-theme=light] .mile .bar2 b{border-radius:0}
[data-theme=light] .rec .big{background:linear-gradient(90deg,#6d6875,#b5838d,#e5989b);-webkit-background-clip:text;background-clip:text}
[data-theme=light] .rc .rv,[data-theme=light] .tr .vv,[data-theme=light] .rsec{color:#6d6875;font-family:"Courier New",monospace}
</style>
<div class=app>
<aside class=side>
<div class=logo title="Kanal Studio"><svg width=36 height=36 viewBox="0 0 36 36"><rect width=36 height=36 rx=4 fill="#d9f67a"/><path d="M8 7h6v22H8zM15 18L28 7v22z" fill="#0b0c10"/></svg><span>Kanal<i>.</i></span></div>
<button class=theme id=theme></button>
<div class=upd><i></i><div><small>Last updated</small><b id=upd></b></div>
<button class=refresh id=refresh title="Pull the newest numbers now" aria-label="Update now"><svg class=ri viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=2.4 stroke-linecap=round stroke-linejoin=round><path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4v5h-5"/></svg><span class=ld></span></button><div class=prog><b id=prog></b></div></div>
<div class=runnow><span id=rmsg>Numbers update by themselves every few minutes. Tap ↻ for right now.</span> <a href="https://github.com/mordoss88/kanal-studio/actions/workflows/stats.yml" target=_blank rel=noopener>GitHub</a></div>
<nav class=tabs id=tabs></nav>
<div class=kpi id=kpi></div>
</aside>
<main>
<div class=bar><div id=chips class=chips></div><div id=chips2 class=chips></div>
<input id=q placeholder="Search videos..." type=search>
<button class=chip id=view type=button></button>
<select id=psort><option value=when>Soonest first</option><option value=status>By status</option><option value=channel>By channel</option></select>
<div class=seg id=seg><button type=button data-sort=new>Latest</button><button type=button data-sort=views>Top views</button></div>
<select id=sort><option value="" hidden>More sorts…</option><option value=likes>Most likes</option><option value=comments>Most comments</option><option value=hot>Doing better than usual</option><option value=old>Oldest first</option></select>
<select id=live><option value=live>Live videos</option><option value=all>Live + scheduled</option></select>
<select id=grange><option value=30>Last 30 days</option><option value=90 selected>Last 90 days</option><option value=365>Last year</option><option value=0>All time</option></select>
<div class=seg id=gmode><button type=button data-gm=gain>Gained</button><button type=button data-gm=total>Totals</button></div>
<select id=crange><option value=1>Last 24 h</option><option value=7>Last 7 days</option><option value=30 selected>Last 30 days</option><option value=90>Last 90 days</option><option value=0>All time</option></select>
<select id=range><option value=0>All time</option><option value=1>Last 24 h</option><option value=7>Last 7 days</option><option value=30>Last 30 days</option></select>
</div>
<div class=list id=list></div>
</main></div>
<div id=wv role=dialog aria-modal=true aria-label="Video player"></div>
<button id=top type=button title="Back to the top" aria-label="Back to the top">↑</button>
<script>
const D=__DATA__;const NAMES=__NAMES__;
const IC={facebook:'<path d="M13.4 21v-7.3h2.5l.4-2.9h-2.9V9c0-.8.2-1.4 1.4-1.4h1.6V5.1c-.3 0-1.2-.1-2.3-.1-2.2 0-3.8 1.4-3.8 3.9v2.1H7.8v2.9h2.5V21z"/>',
 instagram:'<rect x="3.5" y="3.5" width="17" height="17" rx="5" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="12" r="4" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="17.3" cy="6.7" r="1.3"/>',
 youtube:'<path d="M21.6 7.2a2.5 2.5 0 0 0-1.8-1.8C18.2 5 12 5 12 5s-6.2 0-7.8.4A2.5 2.5 0 0 0 2.4 7.2 26 26 0 0 0 2 12a26 26 0 0 0 .4 4.8 2.5 2.5 0 0 0 1.8 1.8C5.8 19 12 19 12 19s6.2 0 7.8-.4a2.5 2.5 0 0 0 1.8-1.8A26 26 0 0 0 22 12a26 26 0 0 0-.4-4.8zM10 15V9l5.2 3z"/>',
 tiktok:'<path d="M16.6 5.8A4.3 4.3 0 0 1 15.5 3h-3.1v12.4a2.6 2.6 0 1 1-2.6-2.6l.8.1V9.7a5.7 5.7 0 1 0 4.9 5.7V9.1a7.3 7.3 0 0 0 4.3 1.4V7.4a4.3 4.3 0 0 1-3.2-1.6z"/>'};
const ICO=p=>IC[p]?`<svg class=ic viewBox="0 0 24 24" fill="currentColor">${IC[p]}</svg>`:(PL[p]||p);
const pchip=(p,on,key)=>`<button class="chip pchip ${p} ${on?"on":""}" data-${key}="${p}" title="${p=="all"?"All platforms":PL[p]||p}">${p=="all"?"All":ICO(p)}</button>`;const PL={facebook:"Facebook",instagram:"Instagram",youtube:"YouTube",tiktok:"TikTok"};
let sortv="new",ch=location.hash.slice(1)||"all",pl="all",ps="all",pp="all",pc="all";try{pc=sessionStorage.pc||"all"}catch(e){}const isS=r=>r.publish_at&&new Date(r.publish_at)>Date.now();
const fmt=d=>new Date(d).toLocaleString("sv-SE",{timeZone:"Europe/Belgrade"}).slice(0,16);
const AV=(c,p)=>{const a=(D.avatars||{})[c]||{};const u=p?a[p]:(a.instagram||a.facebook||a.youtube);return u?`<img class=${p?"mini":"av"} src="${u}">`:""};
const TZ="Europe/Belgrade";
const off=d=>{const t=new Date(d);return new Date(t.toLocaleString("en-US",{timeZone:TZ}))-new Date(t.toLocaleString("en-US",{timeZone:"UTC"}))};
const asDate=v=>{if(!v)return null;if(/[zZ]|[+-]\d\d:?\d\d$/.test(v))return new Date(v);const u=new Date(v.replace(" ","T")+"Z");return new Date(u-off(u))};
const day=t=>t.toLocaleDateString("en-GB",{timeZone:TZ,weekday:"short",day:"numeric",month:"short"}),hm=t=>t.toLocaleTimeString("en-GB",{timeZone:TZ,hour:"2-digit",minute:"2-digit"});
function ago(t){const s=(Date.now()-t)/1000,a=Math.abs(s),f=s<0;if(a<60)return f?"in a moment":"just now";
 const[v,u]=a<3600?[a/60,"min"]:a<86400?[a/3600,"h"]:a<7*86400?[a/86400,"d"]:a<30*86400?[a/604800,"w"]:a<365*86400?[a/2592000,"mo"]:[a/31536000,"y"];
 const x=Math.floor(v)+" "+u;return f?"in "+x:x+" ago"}
const nice=v=>{const t=asDate(v);return t&&!isNaN(t)?`${ago(t)} · ${day(t)}, ${hm(t)}`:(v||"")};
const fdt=nice;
const ALIAS={LoveLies:"Kiki Tells",Kiki:"Kiki Tells"};const P=(D.planned||[]).map(x=>({...x,channel:ALIAS[x.channel]||x.channel}));const YTS=new Set(P.map(x=>x.yt).filter(Boolean));
for(const c of Object.keys(D.channels))for(const[p,items]of Object.entries(D.channels[c]))for(const r of items)if(isS(r)&&!YTS.has(r.id))
 P.push({title:(r.title||r.caption||"").split("\n")[0].slice(0,90),channel:(NAMES[c]||c),platforms:[p],cid:c,plat:p,status:"Scheduled",when:fmt(r.publish_at).replace("T"," "),note:""});

const $=id=>document.getElementById(id),n=v=>v==null?"–":Number(v).toLocaleString("en");
$("upd").textContent=hm(new Date(D.at))+" · "+ago(new Date(D.at));
const chans=Object.keys(D.channels);
function rows(){const out=[];for(const c of chans){if(ch!="all"&&ch!=c)continue;
 for(const[p,items]of Object.entries(D.channels[c]))for(const r of items)out.push({...r,c,p});}return out}
const chanId=n=>chans.find(c=>NAMES[c]==n)||"";
// ---- Planned tab (2026-12-16): three views. next = only what is still to go out, by day; tiktok = the
// TikTok posts Milos finishes by hand (caption to paste, sound, copy buttons); nodate = made/idea/on hold.
const TT=D.tiktok||[];// Page opens on All channels (latest videos); Planned opens on Waiting on TikTok, or TikTok to post when nothing waits. #waiting / #tiktok / #next / #nodate open those views.
// Waiting on TikTok (2026-12-29, Milos): already in his TikTok inbox but not public; it opens first while it has videos.
let pv="",ttShow=false,TL=[];
if(location.hash=="#watch")ch="library";
if(["#waiting","#tiktok","#next","#nodate"].includes(location.hash)){ch="planned";pv=location.hash.slice(1)}
let ttDone={};try{ttDone=JSON.parse(localStorage.tt_done||"{}")}catch(e){}
// Videos sent with Post it on this device (2026-12-16): hide them from Next up at once, until a page
// built after the post (D.at newer) shows the real state. Kept 2 days at most.
let pnDone={};try{pnDone=JSON.parse(localStorage.pn_done||"{}")}catch(e){}
for(const k in pnDone)if(pnDone[k]<new Date(D.at).getTime()-5*60e3||Date.now()-pnDone[k]>2*864e5)delete pnDone[k];
try{localStorage.pn_done=JSON.stringify(pnDone)}catch(e){}
const isNext=x=>(x.status=="Scheduled"||x.status=="Overdue")&&!pnDone[x.id];
const ymd=t=>t.toLocaleDateString("sv-SE",{timeZone:TZ});
const dayHead=d=>{if(!d)return"No date";const lab=day(asDate(d+" 12:00"));return d==ymd(new Date())?"Today · "+lab:d==ymd(new Date(Date.now()+864e5))?"Tomorrow · "+lab:d<ymd(new Date())?"Earlier · "+lab:lab};
const byDay=(L,card)=>{let out="",cur=null;for(const x of L){const d=(x.when||"").slice(0,10);if(d!==cur){cur=d;out+=`<h3 class=dh>${dayHead(d)}</h3>`}out+=card(x)}return out};
const esc=t=>(t||"").replace(/&/g,"&amp;").replace(/</g,"&lt;");
// Cost to make the video (2026-12-18, Milos): exact when written on the video, else ≈ estimate from costs.json.
const COST=c=>c&&c.usd!=null?`<span class="cost${c.est?" est":""}" title="${c.est?"Estimated cost to make":"Cost to make"}${c.what?": "+esc(c.what).replace(/"/g,"&quot;"):""}${c.est?" (set the exact cost in the video's file)":""}">💰 ${c.est?"≈":""}$${c.usd.toFixed(2)}</span>`:"";
async function copyText(text,btn){let ok=false;try{await navigator.clipboard.writeText(text);ok=true}catch(e){}
 if(!ok){try{const ta=document.createElement("textarea");ta.value=text;ta.style.position="fixed";ta.style.opacity="0";document.body.appendChild(ta);ta.select();ok=document.execCommand("copy");ta.remove()}catch(e){}}
 const o=btn.textContent;btn.textContent=ok?"✓ Copied":"Copy failed";setTimeout(()=>{btn.textContent=o},1400)}
// Post it + Download (2026-12-16). Post it: two taps, then Netlify function post-now starts post.yml for
// this one video (every platform it still misses, now). Download: function video -> GitHub file link.
const PNF="/.netlify/functions/post-now",PN={};
// ---- Watch (2026-12-31, Milos). Our own file plays when Kanal Studio has it (function video -> GitHub file, no
// views counted); a post without a file plays in that platform's own player. LIB = every made video.
const LIB=D.library||[],LIBI=new Map(LIB.map(x=>[x.id,x])),VF="/.netlify/functions/video?id=";
const postsOf={};const mapPosts=()=>{for(const k in postsOf)delete postsOf[k];for(const c of chans)for(const[p,items]of Object.entries(D.channels[c]))for(const r of items)if(r.vid)(postsOf[r.vid]=postsOf[r.vid]||[]).push({...r,c,p})};mapPosts();
const embed=r=>{const id=encodeURIComponent(r.id),u=encodeURIComponent(r.url||"");if(isS(r)||r.p=="youtube"&&r.privacy&&r.privacy=="private")return"";
 return r.p=="youtube"?`https://www.youtube.com/embed/${id}?autoplay=1&playsinline=1&rel=0`:r.p=="tiktok"?`https://www.tiktok.com/player/v1/${id}?autoplay=1`:
 r.p=="facebook"&&r.url?`https://www.facebook.com/plugins/video.php?href=${u}&show_text=false&autoplay=true`:r.p=="instagram"&&/instagram\.com\/(reel|p)\//.test(r.url||"")?r.url.split("?")[0].replace(/\/?$/,"/")+"embed/":""};
const hasFile=id=>!!(LIBI.get(id)||{}).dl;
const canWatch=id=>hasFile(id)||(postsOf[id]||[]).some(embed);
const wbtn=(attr,label="▶ Watch")=>`<button type=button class="chip play" ${attr}>${label}</button>`;
const qa=t=>esc(String(t)).replace(/"/g,"&quot;");
let wOpen=false,wReload=false;
function watch({title,src,frame,dl,links}){wOpen=true;const el=$("wv");
 el.innerHTML=`<div class=wb><div class=wh><span>${esc(title)}</span><button type=button class=wx data-wx=1 aria-label=Close>✕</button></div>
 ${src?`<video controls autoplay playsinline src="${qa(src)}"></video>`:`<iframe src="${qa(frame)}" allow="autoplay; encrypted-media; fullscreen; picture-in-picture" allowfullscreen referrerpolicy=strict-origin-when-cross-origin></iframe>`}
 <div class=wm hidden></div><div class=bts>${(links||[]).map(r=>`<a class=chip href="${qa(r.url)}" target=_blank rel=noopener>${PL[r.p]||r.p} ↗</a>`).join("")}${dl?`<a class=chip href="${qa(src)}" rel=noopener>⬇ Download</a>`:""}</div></div>`;
 const v=el.querySelector("video");if(v)v.onerror=()=>{const m=el.querySelector(".wm");m.hidden=false;m.textContent="This video didn't load. Try again in a minute, or use Download."};
 el.classList.add("on");document.body.style.overflow="hidden";el.querySelector(".wx").focus();history.pushState({w:1},"")}
function wClose(){if(!wOpen)return;wOpen=false;$("wv").classList.remove("on");$("wv").innerHTML="";document.body.style.overflow="";if(wReload)location.reload()}
addEventListener("popstate",wClose);addEventListener("keydown",e=>{if(e.key=="Escape"&&wOpen)history.back()});
function watchVid(id,tt){const x=LIBI.get(id)||(tt?TT:P).find(x=>x.id==id)||{},ps=(postsOf[id]||[]).filter(r=>r.url&&!isS(r)),dl=tt?(TT.find(x=>x.id==id)||{}).dl:x.dl;
 if(dl)return watch({title:x.title||id,src:VF+encodeURIComponent(id)+(tt?"&for=tiktok":""),dl,links:ps});
 const r=(postsOf[id]||[]).find(embed);if(r)watch({title:x.title||id,frame:embed(r),links:ps})}
function watchPost(key){const[c,p,...i]=key.split("|"),r=((D.channels[c]||{})[p]||[]).find(r=>String(r.id)==i.join("|"));if(!r)return;
 if(hasFile(r.vid))return watchVid(r.vid);const f=embed({...r,p});if(f)watch({title:(r.title||r.caption||"").split("\n")[0],frame:f,links:r.url?[{p,url:r.url}]:[]})}
// ---- Watch videos tab: every made video, also the ones with no account yet.
let lg="",lc="all";
const GR=[["none","No account yet"],["made","Not posted yet"],["posted","Posted"],["dropped","Dropped"]];
function renderLibrary(){
 if(!lg)lg=LIB.some(x=>x.group=="none")?"none":"made";
 const q=$("q").value.toLowerCase(),G=LIB.filter(x=>x.group==lg),cs=chans.filter(c=>G.some(x=>x.cid==c));if(lc!="all"&&!cs.includes(lc))lc="all";
 $("chips").innerHTML=GR.map(([k,l])=>`<button class="chip pvb ${k==lg?"on":""}" data-lg="${k}" aria-pressed=${k==lg}>${l} <b>${LIB.filter(x=>x.group==k).length}</b></button>`).join(" ");
 $("chips2").innerHTML=cs.length?'<span class=fl>Channel</span>'+["all",...cs].map(c=>`<button class="chip fch ${c==lc?"on":""}" data-lc="${qa(c)}" aria-pressed=${c==lc}>${c=="all"?"All channels":AV(c)+esc(NAMES[c]||c)} <b>${G.filter(x=>c=="all"||x.cid==c).length}</b></button>`).join(" "):"";
 const L=G.filter(x=>(lc=="all"||x.cid==lc)&&(!q||(x.title+" "+x.id+" "+(NAMES[x.cid]||"")+" "+(x.note||"")).toLowerCase().includes(q))).sort((a,b)=>(b.when||"").localeCompare(a.when||"")||a.title.localeCompare(b.title));
 $("kpi").innerHTML=[["Videos",L.length],["Can watch",L.filter(x=>canWatch(x.id)).length]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
 $("list").innerHTML=L.length?L.map(x=>{const ok=canWatch(x.id),ps=[...new Set((postsOf[x.id]||[]).map(r=>r.p))],t=x.when&&asDate(x.when.length>10?x.when:x.when+" 12:00");
  return `<div class="row pcard" style="--c:var(--${{none:"lil",made:"yel",posted:"grn",dropped:"mu"}[x.group]})">
  <div class=ph>${x.cid?AV(x.cid):""}<span class=pch>${x.cid?esc(NAMES[x.cid]||x.cid):"No account yet"}</span>${x.hold?'<span class="st s-Onhold">On hold</span>':""}</div>
  <b class=pt>${esc(x.title)}</b>
  <div class=pw>${[t&&!isNaN(t)?(x.group=="posted"?"posted ":x.group=="made"&&t>Date.now()?"goes out ":"")+day(t):"",x.len?Math.round(x.len)+" s":""].filter(Boolean).join(" · ")}</div>
  ${x.note?`<div class=pn>${esc(x.note)}</div>`:""}
  ${ps.length?`<div class=pls>${ps.map(p=>`<span class="tag ${PL[p]}">${PL[p]||p}</span>`).join("")}</div>`:""}
  ${ok?`<div class=bts>${wbtn(`data-w="${qa(x.id)}"`)}${x.dl?`<a class=chip href="${VF+encodeURIComponent(x.id)}" rel=noopener>⬇ Download${x.dl.mb?" ("+x.dl.mb+" MB)":""}</a>`:""}</div>`:`<div class=pn>The file isn't in Kanal Studio yet, so it can't play here.</div>`}</div>`}).join(""):`<div class=empty>${q?"No videos match":"Nothing here"}</div>`}
const acts=x=>{if(!x.dl&&!x.can_post)return"";const st=PN[x.id]||{};
 const post=x.can_post&&isNext(x)?`<button class="chip ${st.arm?"warn":"on"}" data-pn="${esc(x.id)}" ${st.busy?"disabled":""}>${st.busy?"⏳ Posting…":st.arm?"Tap again to post now":"▶ Post it now"}</button>`:"";
 const dl=x.dl?`<a class=chip href="/.netlify/functions/video?id=${encodeURIComponent(x.id)}" rel=noopener>⬇ Download${x.dl.mb?" ("+x.dl.mb+" MB)":""}</a>`:"";
 return `<div class=bts>${x.dl?wbtn(`data-w="${qa(x.id)}"`):""}${post}${dl}</div>${st.msg?`<div class=pn>${st.msg}</div>`:""}`};
function pnSet(id,o){PN[id]={...(PN[id]||{}),...o};if(ch=="planned")render()}
async function postNow(id){const st=PN[id]||{};if(st.busy)return;
 if(!st.arm){pnSet(id,{arm:true,msg:"Posts it on every platform still missing, right now instead of at its time."});setTimeout(()=>{if(PN[id]&&PN[id].arm&&!PN[id].busy)pnSet(id,{arm:false,msg:""})},5000);return}
 pnSet(id,{arm:false,busy:true,msg:"Starting…"});
 let s;try{s=await(await fetch(PNF,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({id})})).json()}catch(e){s={state:"error"}}
 if(s.state=="recent"&&s.conclusion=="success"){pnDone[id]=Date.parse(s.started)||Date.now();try{localStorage.pn_done=JSON.stringify(pnDone)}catch(e){}return pnSet(id,{busy:false,msg:""})}
 if(s.state=="recent")return pnSet(id,{busy:false,msg:`Already posted with Post it at ${hm(new Date(s.started))} (${s.conclusion=="success"?"went fine":"<a href='${s.url}' target=_blank rel=noopener>see what happened</a>"}). Tap ↻ to update the list.`});
 if(s.state!="started"&&s.state!="running")return pnSet(id,{busy:false,msg:{not_set_up:"Post it isn't switched on yet (Netlify token missing).",not_allowed:"This video isn't queued for the autopilot, so it can't be posted from here."}[s.state]||"Couldn't start posting. Try again in a minute."});
 const t0=Date.parse(s.started)||Date.now();
 const tick=async()=>{let r={};try{r=await(await fetch(PNF+"?id="+encodeURIComponent(id),{cache:"no-store"})).json()}catch(e){}
  const mine=r.state=="found"&&Date.parse(r.started)>t0-120e3,el=Date.now()-t0;
  if(mine&&r.status=="completed"&&r.conclusion=="success"){pnDone[id]=Date.now();try{localStorage.pn_done=JSON.stringify(pnDone)}catch(e){}
   say("✓ Posted. It left Next up.");return pnSet(id,{busy:false,msg:""})}
  if(mine&&r.status=="completed")return pnSet(id,{busy:false,msg:`✗ Something went wrong. <a href="${r.url}" target=_blank rel=noopener>Open the run</a> (you also get a GitHub alert).`});
  if(el>20*60e3)return pnSet(id,{busy:false,msg:mine?`Still going after 20 min. <a href="${r.url}" target=_blank rel=noopener>Open the run</a>.`:"GitHub hasn't started it yet. Check again later."});
  pnSet(id,{msg:mine&&r.status=="in_progress"?"Posting… usually 2-5 min ("+Math.round(el/60e3)+" min so far)":"Waiting for GitHub to start…"});setTimeout(tick,6000)};
 setTimeout(tick,4000)}
function renderPlanned(){
 const now=Date.now(),NX=P.filter(x=>isNext(x)&&(x.status=="Overdue"||asDate(x.when)>now-6*36e5)),ND=P.filter(x=>!isNext(x));
 const WT=TT.filter(x=>x.inbox),TP=TT.filter(x=>!x.inbox),left=L=>L.filter(x=>!ttDone[x.id]).length;
 // Channel filter (2026-12-30, Milos): one choice for all four lists, with counts; it survives list switches and
 // the page's own reloads (sessionStorage), and a fresh visit starts on All channels.
 const chs=chans.map(c=>NAMES[c]||c).filter(c=>[...P,...TT].some(x=>x.channel==c));for(const x of[...P,...TT])if(!chs.includes(x.channel))chs.push(x.channel);
 if(pc!="all"&&!chs.includes(pc))pc="all";
 const inC=L=>pc=="all"?L:L.filter(x=>x.channel==pc);
 if(!pv)pv=left(inC(WT))?"waiting":left(inC(TP))||pc=="all"?"tiktok":"next";
 const all={waiting:WT,next:NX,tiktok:TP,nodate:ND}[pv]||NX,base=inC(all),num=L=>pv=="waiting"||pv=="tiktok"?left(L):L.length;
 if(!base.some(x=>(x.platforms||[]).includes(pp)))pp="all";
 $("chips").innerHTML=[["waiting","Waiting on TikTok",left(inC(WT))],["tiktok","TikTok to post",left(inC(TP))],["next","Next up",inC(NX).length],["nodate","No date yet",inC(ND).length]].map(([k,l,c])=>`<button class="chip pvb ${k==pv?"on":""}" data-pv="${k}">${k=="tiktok"||k=="waiting"?ICO("tiktok")+" ":""}${l} <b>${c}</b></button>`).join(" ");
 $("chips2").innerHTML='<span class=fl>Channel</span>'+["all",...chs].map(c=>`<button class="chip fch ${c==pc?"on":""}" data-pc="${esc(c)}" aria-pressed=${c==pc}>${c=="all"?"All channels":AV(chanId(c))+esc(c)} <b>${num(c=="all"?all:all.filter(x=>x.channel==c))}</b></button>`).join(" ")
  +(pv=="next"?'<span class=sep></span>'+["all",...new Set(base.flatMap(x=>x.platforms||[]))].map(p=>pchip(p,p==pp,"pp")).join(" "):"")
  +((pv=="tiktok"||pv=="waiting")&&base.length>left(base)?`<span class=sep></span><button class="chip ${ttShow?"on":""}" data-tts=1>Show ticked (${base.length-left(base)})</button>`:"");
 const q=$("q").value.toLowerCase();
 let L=base.filter(x=>(pv!="next"||pp=="all"||(x.platforms||[]).includes(pp))&&(!q||(x.title+" "+x.channel+" "+(x.note||"")+" "+(x.caption||"")).toLowerCase().includes(q)));
 const cmp=(a,b)=>a<b?-1:a>b?1:0;L.sort((a,b)=>cmp(a.when||"9999",b.when||"9999")||cmp(a.channel,b.channel));
 const td=ymd(new Date()),cnt=f=>L.filter(f).length;
 if(pv=="tiktok"||pv=="waiting"){const W=pv=="waiting";
  L=L.filter(x=>ttShow||!ttDone[x.id]);TL=L;
  $("kpi").innerHTML=(W?[["Waiting",cnt(x=>!ttDone[x.id])],["Older than 1 day",cnt(x=>now-asDate(x.sent||x.when)>864e5&&!ttDone[x.id])],["Maybe posted",cnt(x=>x.maybe&&!ttDone[x.id])]]:[["To post",cnt(x=>!ttDone[x.id])],["Today",cnt(x=>x.when.slice(0,10)==td&&!ttDone[x.id])],["By hand",cnt(x=>x.mode=="hand"&&!ttDone[x.id])]]).map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
  $("list").innerHTML=L.length?`<div class=tip2>${W?"These are in your TikTok inbox but not public yet. If the inbox notification is gone, download the video and upload it from your phone. ":""}Posted videos leave this list by themselves at the next update (↻). Tick one to hide it right away. Always: AI label ON · Stitch, Duet, Comments ON · sound from the app · 5 hashtags at most.</div>`+byDay(L,(x)=>{const i=TL.indexOf(x),dn=ttDone[x.id];
   return `<div class="row pcard tt ${dn?"dn":""}" style="--c:var(--lime)">
   <div class=ph>${AV(x.cid,"tiktok")||AV(x.cid)}<span class=pch>${esc(x.channel)}</span><span class="st s-${x.inbox?"Scheduled":x.mode=="hand"?"Made":"Planned"}">${x.inbox?"not public yet":x.mode=="hand"?"post by hand":"inbox ~1 h before"}</span></div>
   <b class=pt>${esc(x.title)}</b>
   <div class=pw>${W&&x.sent?`Sent to your inbox <b>${ago(asDate(x.sent))}</b>`:`<b>${hm(asDate(x.when))}</b> · ${ago(asDate(x.when))}`}${x.len?" · "+Math.round(x.len)+" s":""}${x.cost?" · "+COST(x.cost):""}</div>
   ${x.maybe?`<div class="pn mb">⚠ May already be up with the wrong caption: ${/^https:\/\//.test(x.maybe.url||"")?`<a href="${esc(x.maybe.url).replace(/"/g,"&quot;")}" target=_blank rel=noopener>check this post</a>`:"check the post"} “${esc(x.maybe.caption)}”. If it is this video, tap ✓ Posted.</div>`:""}
   <div class=cap>${esc(x.caption)}</div>
   ${x.tags_cut?`<div class=pn>Cut to 5 hashtags for TikTok (${x.tags_cut} removed).</div>`:""}
   <div class=snd>🎵 ${x.sound?"<b>"+esc(x.sound)+"</b>":"<span>"+esc(x.sound_hint||"Pick a trending sound in the app.")+"</span>"}</div>
   <div class=bts>${x.dl?wbtn(`data-w="${qa(x.id)}" data-wt=1`):""}<button class="chip on" data-cc="${i}">Copy caption</button>${x.sound?`<button class=chip data-cs="${i}">Copy sound name</button>`:""}${x.dl?`<a class=chip href="/.netlify/functions/video?for=tiktok&id=${encodeURIComponent(x.id)}" rel=noopener>⬇ Download${x.dl.mb?" ("+x.dl.mb+" MB)":""}</a>`:""}<button class=chip data-td="${x.id}">${dn?"↩ Not posted":"✓ Posted"}</button></div></div>`}):`<div class=empty>${q?"No videos match":(W?"Nothing is waiting in your TikTok inbox":"Nothing to post on TikTok")+(pc=="all"?"":" for "+esc(pc))+" 🎉"}</div>`;
  return}
 const C={Idea:"mu","On hold":"pink",Made:"yel",Overdue:"pink",Scheduled:"grn"};
 $("kpi").innerHTML=(pv=="next"?[["Coming up",L.length],["Today",cnt(x=>x.when.slice(0,10)==td)],["Overdue",cnt(x=>x.status=="Overdue")]]:[["Made",cnt(x=>x.status=="Made")],["Ideas",cnt(x=>x.status=="Idea")],["On hold",cnt(x=>x.status=="On hold")]]).map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
 const card=x=>{const t=x.when&&asDate(x.when),due=t&&t<now&&x.status=="Scheduled";
  return `<div class="row pcard" style="--c:var(--${C[x.status]||"lime"})">
  <div class=ph>${x.cid?AV(x.cid,x.plat):AV(chanId(x.channel))}<span class=pch>${esc(x.channel)}</span><span class="st s-${due?"Waiting":x.status.replace(" ","")}">${due?"due now":x.status}</span></div>
  <b class=pt>${esc(x.title)}</b>
  ${t?`<div class=pw><b>${hm(t)}</b> · ${ago(t)}${due?" · tap ↻ to see if it went out":""}</div>`:""}
  ${x.note?`<div class=pn>${esc(x.note)}</div>`:""}
  <div class=pls>${(x.platforms||[]).map(p=>{const q=(x.ps||{})[p],m={done:"\u2713 ",inbox:"\u23f3 ",error:"\u2717 ",wait:""}[q]||"";return `<span class="tag ${PL[p]}${q=="done"?" pdone":""}" title="${q=="done"?"already posted":q||""}">${m}${PL[p]||p}</span>`}).join("")}${COST(x.cost)}</div>${acts(x)}</div>`};
 $("list").innerHTML=L.length?(pv=="next"?byDay(L,card):L.map(card).join("")):`<div class=empty>${q?"No videos match":"Nothing here"+(pc=="all"?"":" for "+esc(pc))}</div>`;
}
// ---- Top comments (2026-12-16): most liked comments on FB, IG and YouTube (D.top_comments, autopilot/top_comments.py),
// filtered by when the comment was written. TikTok has no comments API, so it never shows here.
let cmc="all";const POSTS={};for(const c of chans)for(const[p,items]of Object.entries(D.channels[c]))for(const r of items)POSTS[c+"|"+p+"|"+r.id]=r;
function renderComments(){
 const TC=(D.top_comments||{}).items||[],days=+$("crange").value,lim=days?Date.now()-days*864e5:0,q=$("q").value.toLowerCase();
 const inT=TC.filter(x=>!lim||(asDate(x.at)||0)>lim);
 const cs=chans.filter(c=>inT.some(x=>x.c==c));if(cmc!="all"&&!cs.includes(cmc))cmc="all";
 const ps=[...new Set(inT.filter(x=>cmc=="all"||x.c==cmc).map(x=>x.p))];if(pl!="all"&&!ps.includes(pl))pl="all";
 $("chips").innerHTML=["all",...ps].map(p=>pchip(p,p==pl,"p")).join(" ");
 $("chips2").innerHTML=cs.length>1?["all",...cs].map(c=>`<button class="chip ${c==cmc?"on":""}" data-cmc="${c}">${c=="all"?"All channels":AV(c)+esc(NAMES[c]||c)}</button>`).join(" "):"";
 const L=inT.filter(x=>(cmc=="all"||x.c==cmc)&&(pl=="all"||x.p==pl)&&(!q||(x.text+" "+x.by).toLowerCase().includes(q))).sort((a,b)=>b.likes-a.likes||(b.at||"").localeCompare(a.at||""));
 const top=L.slice(0,100),lk=L.reduce((t,x)=>t+x.likes,0);
 $("kpi").innerHTML=[["Liked comments",n(L.length)],["Likes on them",n(lk)],["Most on one",n(L.length?L[0].likes:0)]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
 const span=$("crange").selectedOptions[0].textContent.toLowerCase();
 $("list").innerHTML=(TC.length?`<div class=tip2>Comments with at least 1 like, written ${days?"in the "+span:"at any time"}. Facebook, Instagram and YouTube only (TikTok has no comments API). Updates with the stats.</div>`:"")
  +(top.length?top.map((x,i)=>{const r=POSTS[x.c+"|"+x.p+"|"+x.post]||{},tag=PL[x.p]||x.p,pt=esc((r.title||r.caption||"").split("\n")[0].slice(0,80))||"a post",t=asDate(x.at);
   return `<div class="row pcard cm ${tag}"><div class=ph>${AV(x.c,x.p)}<span class=pch>${esc(NAMES[x.c]||x.c)}</span><span class="tag ${tag}">${tag}</span><span class=lk title="likes on this comment">♥ ${n(x.likes)}</span></div>
   <div class=ctx>${esc(x.text)||"<i>(no text)</i>"}</div>
   <div class=pw>${x.by?"<b>"+esc(x.by)+"</b> · ":""}${t?ago(t):""}${x.reply?" · reply":""}${i<3&&pl=="all"&&cmc=="all"?" · #"+(i+1):""}</div>
   <div class=pn>on ${r.url?`<a href="${r.url}" target=_blank rel=noopener>${pt}</a>`:pt}</div></div>`}).join("")
   :`<div class=empty>${TC.length?"No liked comments "+(days?"in the "+span:"yet")+". Try a longer time.":"Top comments show up after the next stats update (↻)."}</div>`);
}
// ---- Top fans (2026-12-25): who comments most + newest public YouTube subscribers (D.fans, autopilot/fans.py).
function renderFans(){
 const F=D.fans||{},days=$("crange").value,q=$("q").value.toLowerCase(),A=(F.people||{})[days]||[],lim=+days?Date.now()-days*864e5:0;
 const S=(F.subs||[]).filter(x=>!lim||(asDate(x.at)||0)>lim).map(x=>({...x,p:"youtube"}));
 const every=[...((F.people||{})[0]||[]),...(F.subs||[]).map(x=>({c:x.c,p:"youtube"}))];
 const cs=chans.filter(c=>every.some(x=>x.c==c));if(cmc!="all"&&!cs.includes(cmc))cmc="all";
 const ps=[...new Set(every.filter(x=>cmc=="all"||x.c==cmc).map(x=>x.p))];if(pl!="all"&&!ps.includes(pl))pl="all";
 $("chips").innerHTML=["all",...ps].map(p=>pchip(p,p==pl,"p")).join(" ");
 $("chips2").innerHTML=cs.length>1?["all",...cs].map(c=>`<button class="chip ${c==cmc?"on":""}" data-cmc="${c}">${c=="all"?"All channels":AV(c)+esc(NAMES[c]||c)}</button>`).join(" "):"";
 const ok=x=>(cmc=="all"||x.c==cmc)&&(pl=="all"||x.p==pl)&&(!q||x.by.toLowerCase().includes(q));
 const L=A.filter(ok).sort((a,b)=>b.n-a.n||b.likes-a.likes),N=S.filter(ok),span=+days?"in the "+$("crange").selectedOptions[0].textContent.toLowerCase():"all time";
 const who=x=>/^https:\/\//.test(x.url||"")?`<a href="${esc(x.url)}" target=_blank rel=noopener>${esc(x.by)}</a>`:esc(x.by);
 const row=(x,i,meta,val)=>`<div class=tr><span class=no>${i+1}</span><div style="min-width:0"><div class="tt2 fan">${who(x)}</div><div class=pp><span>${ICO(x.p)}</span><span>${esc(NAMES[x.c]||x.c)}</span>${meta}</div></div><div class=vv>${val}</div></div>`;
 const t=x=>asDate(x.at)?ago(asDate(x.at)):"";
 $("kpi").innerHTML=[["Top commenters",n(L.length)],["Their comments",n(L.reduce((s,x)=>s+x.n,0))],["New subscribers shown",n(N.length)]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
 const nl=Object.entries(F.nameless||{}).reduce((s,[c,v])=>s+(cmc=="all"||c==cmc?v:0),0);
 $("list").innerHTML=`<div class=tip2>No platform tells who liked a post. Only YouTube names new followers, and only people who keep their subscriptions public. TikTok shares no comments.${nl?` Facebook hides the names on ${n(nl)} comments, so those people can't be ranked.`:""}</div>
 <div class=rsec>💬 Comment the most · ${span}</div>`+(L.length?`<div class=tops>${L.slice(0,50).map((x,i)=>row(x,i,`<span>♥ ${n(x.likes)} on their comments</span><span>last ${t(x)}</span>`,n(x.n)+"<small>comments</small>")).join("")}</div>`:`<div class=empty>${D.fans?"Nobody with 2 or more comments here. Try a longer time.":"Top fans show up after the next stats update (↻)."}</div>`)
 +`<div class=rsec>🔔 Newest YouTube subscribers · ${span}</div>`+(N.length?`<div class=tops>${N.slice(0,50).map((x,i)=>row(x,i,"",`<small>${t(x)}</small>`)).join("")}</div>`:`<div class=empty>No public subscribers here.</div>`);
}
// ---- Audience (2026-12-29): countries, cities, age, gender per account (D.audience, autopilot/audience.py). Totals only.
const REG=(()=>{try{return new Intl.DisplayNames(["en"],{type:"region"})}catch(e){return null}})();
const cname=k=>{try{return /^[A-Z]{2}$/.test(k)&&k!="ZZ"&&REG?REG.of(k):k=="ZZ"?"Unknown":k}catch(e){return k}};
const AWHY={small:"Not enough people yet. The platforms share this from about 100 followers or viewers.",permission:"The saved login may not read this yet. It needs a new sign-in with the insights permission.",api_off:"The YouTube Analytics API is still switched off in the Google Cloud project.",error:"The platform did not answer. It is tried again at the next update."};
function renderAudience(){
 const A=D.audience||[],cs=chans.filter(c=>A.some(x=>x.c==c));if(cmc!="all"&&!cs.includes(cmc))cmc="all";
 const ps=GP.filter(p=>A.some(x=>x.p==p&&(cmc=="all"||x.c==cmc)));if(pl!="all"&&!ps.includes(pl))pl="all";
 $("chips").innerHTML=["all",...ps].map(p=>pchip(p,p==pl,"p")).join(" ");
 $("chips2").innerHTML=cs.length>1?["all",...cs].map(c=>`<button class="chip ${c==cmc?"on":""}" data-cmc="${c}">${c=="all"?"All channels":AV(c)+esc(NAMES[c]||c)}</button>`).join(" "):"";
 const size=x=>((D.followers||{})[x.c]||{})[x.p]||0;
 const L=A.filter(x=>(cmc=="all"||x.c==cmc)&&(pl=="all"||x.p==pl)).sort((a,b)=>!!(b.country||[]).length-!!(a.country||[]).length||size(b)-size(a));
 const has=L.filter(x=>(x.country||[]).length),none=L.filter(x=>!(x.country||[]).length),top=has[0];
 const pct=v=>(v>=10?Math.round(v):v)+"%";
 const bars=(t,rows,f=x=>x,k=10)=>{if(!(rows||[]).length)return"";const m=Math.max(...rows.map(r=>r[1]));return `<div class=ab><h4>${t}</h4>${rows.slice(0,k).map(([l,v])=>`<div class=al title="${esc(f(l)).replace(/"/g,"&quot;")}: ${v}%"><span>${esc(f(l))}</span><em>${pct(v)}</em><i><b style="width:${Math.max(1,100*v/m)}%"></b></i></div>`).join("")}</div>`};
 const lead=(x,k,f=y=>y)=>x&&(x[k]||[]).length?f([...x[k]].sort((a,b)=>b[1]-a[1])[0][0]):"–";
 $("kpi").innerHTML=[["Top country",lead(top,"country",cname)],["Top city",lead(top,"city",s=>s.split(",")[0])],["Biggest age group",lead(has.find(x=>(x.age||[]).length),"age")],["Mostly",lead(has.find(x=>(x.gender||[]).length),"gender")]].map(([a,b])=>`<div class=k><b style="font-size:20px">${esc(b)}</b><span>${a}</span></div>`).join("");
 $("list").innerHTML=`<div class=charts style="grid-template-columns:1fr">`+has.map(x=>`<div class="cc aud" style="--c:${VC(x.p)}"><h3>${AV(x.c)}${esc(NAMES[x.c]||x.c)} · ${PL[x.p]}</h3><div class=sub>${x.base=="viewers"?"Share of views and viewers, last 90 days":"Share of followers whose details are known ("+n(size(x))+" followers in all)"}${asDate(x.at)?" · read "+ago(asDate(x.at)):""}${x.why?" · "+AWHY[x.why]:""}</div><div class=ag>${bars("Countries",x.country,cname)}${bars("Cities",x.city)}${bars("Age",x.age)}${bars("Gender",x.gender)}</div>${x.p=="facebook"?"<div class=sub>Facebook shows age and gender only on its own site: Meta Business Suite, Insights, Audience.</div>":""}</div>`).join("")
 +(none.length?`<div class=cc><h3>No numbers yet</h3>${none.map(x=>`<div class=sub><b>${esc(NAMES[x.c]||x.c)} · ${PL[x.p]}:</b> ${AWHY[x.why]||AWHY.error}</div>`).join("")}</div>`:"")
 +(D.audience?"":`<div class=empty>The audience shows up after the next stats update (↻).</div>`)
 +`<div class=tip2>These are totals for the whole audience. No platform tells the age or gender of one follower. TikTok keeps this in its app: TikTok Studio, Analytics, Followers.</div></div>`;
}
// ---- Growth charts: followers & totals per day (D.daily, grows run by run) + views/likes by week posted (from posts)
const GP=["facebook","youtube","instagram","tiktok"],VC=p=>`var(--v-${p})`;let gc="all",gmode=localStorage.gmode||"gain";
const tip=document.createElement("div");tip.id="tip";document.body.appendChild(tip);
const tipShow=(e,h)=>{tip.innerHTML=h;tip.style.display="block";const w=tip.offsetWidth,x=e.clientX+14+w>innerWidth?e.clientX-w-14:e.clientX+14;tip.style.left=x+"px";tip.style.top=Math.max(8,e.clientY-tip.offsetHeight/2)+"px"};
const tipHide=()=>tip.style.display="none";
const cnum=v=>{const a=Math.abs(v);return a>=1e6?(v/1e6).toFixed(a>=1e7?0:1)+"M":a>=1e4?Math.round(v/1e3)+"K":Number(v).toLocaleString("en")};
function ticks(lo,hi){if(hi==lo){hi=lo+1}const raw=(hi-lo)/4,m=10**Math.floor(Math.log10(raw)),st=[1,2,2.5,5,10].map(k=>k*m).find(k=>k>=raw);const a=Math.floor(lo/st)*st,b=Math.ceil(hi/st)*st,t=[];for(let v=a;v<=b+st/2;v+=st)t.push(+v.toFixed(6));return t}
const dlab=d=>new Date(d+"T12:00:00Z").toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"});
const legend=ps=>`<div class=lg>${ps.map(p=>`<span style="--c:${VC(p)}"><i></i>${PL[p]}</span>`).join("")}</div>`;
const table=(head,rows)=>`<details><summary>Show numbers</summary><div class=tw><table><tr>${head.map(h=>`<th>${h}</th>`).join("")}</tr>${rows.map(r=>`<tr>${r.map((c,i)=>`<td>${i&&c!=null?n(c):c==null?"–":c}</td>`).join("")}</tr>`).join("")}</table></div></details>`;
function lineChart(id,xs,S){const el=$(id);const W=Math.max(300,el.clientWidth),H=220,L=46,R=104,T=10,B=24,pw=W-L-R,ph=H-T-B;
 const all=S.flatMap(s=>s.v).filter(v=>v!=null);let lo=Math.min(...all),hi=Math.max(...all);if(gmode=="gain"||lo>=0&&lo<hi*.25)lo=Math.min(0,lo);const tk=ticks(lo,hi);lo=tk[0];hi=tk[tk.length-1];
 const X=i=>L+(xs.length<2?pw/2:i*pw/(xs.length-1)),Y=v=>T+ph-(v-lo)/(hi-lo||1)*ph;
 let g=tk.map(t=>`<line x1=${L} x2=${L+pw} y1=${Y(t)} y2=${Y(t)} stroke="var(--grid)"/><text x=${L-6} y=${Y(t)+4} text-anchor=end>${cnum(t)}</text>`).join("");
 const every=Math.max(1,Math.ceil(xs.length/Math.floor(pw/64)));g+=xs.map((d,i)=>(xs.length-1-i)%every?"":`<text x=${X(i)} y=${H-6} text-anchor=middle>${dlab(d)}</text>`).join("");
 const ends=[];for(const s of S){let path="",pen=false;s.v.forEach((v,i)=>{if(v==null){pen=false;return}path+=(pen?"L":"M")+X(i).toFixed(1)+" "+Y(v).toFixed(1);pen=true});
  g+=`<path d="${path}" fill=none stroke="${VC(s.p)}" stroke-width=2 stroke-linejoin=round stroke-linecap=round />`;
  const li=s.v.map((v,i)=>v==null?-1:i).filter(i=>i>=0).pop();if(li!=null){g+=`<circle cx=${X(li)} cy=${Y(s.v[li])} r=4.5 fill="${VC(s.p)}" stroke="var(--sf)" stroke-width=2 />`;ends.push({p:s.p,x:X(li),y:Y(s.v[li]),v:s.v[li]})}}
 ends.sort((a,b)=>a.y-b.y);for(let i=1;i<ends.length;i++)if(ends[i].y-ends[i-1].y<14)ends[i].y=ends[i-1].y+14;
 g+=ends.map(e=>`<text class=el x=${L+pw+10} y=${e.y+4}>${(gmode=="gain"&&e.v>0?"+":"")+cnum(e.v)} ${PL[e.p]}</text>`).join("");
 el.innerHTML=`<svg class=ch width=${W} height=${H} viewBox="0 0 ${W} ${H}">${g}<line id=${id}x y1=${T} y2=${T+ph} stroke="var(--mu)" stroke-width=1 visibility=hidden /><rect x=${L} y=0 width=${pw} height=${H} fill=transparent /></svg>`;
 const sv=el.firstChild,cx=sv.querySelector("line[id]");
 sv.onmousemove=e=>{const r=sv.getBoundingClientRect(),i=Math.max(0,Math.min(xs.length-1,Math.round((e.clientX-r.left-L)/(pw/Math.max(1,xs.length-1)))));cx.setAttribute("x1",X(i));cx.setAttribute("x2",X(i));cx.setAttribute("visibility","visible");
  tipShow(e,`<b>${day(new Date(xs[i]+"T12:00:00Z"))}</b>`+S.filter(s=>s.v[i]!=null).map(s=>`<div><span><i style="--c:${VC(s.p)}"></i>${PL[s.p]}</span><span>${(gmode=="gain"&&s.v[i]>0?"+":"")+n(s.v[i])}</span></div>`).join(""))};
 sv.onmouseleave=()=>{cx.setAttribute("visibility","hidden");tipHide()}}
function barChart(id,xs,lab,S){const el=$(id);const W=Math.max(300,el.clientWidth),H=220,L=46,R=10,T=18,B=24,pw=W-L-R,ph=H-T-B;
 const tot=xs.map((_,i)=>S.reduce((t,s)=>t+(s.v[i]||0),0)),tk=ticks(0,Math.max(1,...tot)),hi=tk[tk.length-1],Y=v=>T+ph-v/hi*ph,band=pw/xs.length,bw=Math.min(24,band*.62);
 let g=tk.map(t=>`<line x1=${L} x2=${L+pw} y1=${Y(t)} y2=${Y(t)} stroke="var(--grid)"/><text x=${L-6} y=${Y(t)+4} text-anchor=end>${cnum(t)}</text>`).join("");
 const every=Math.max(1,Math.ceil(xs.length/Math.floor(pw/56))),mx=tot.indexOf(Math.max(...tot));
 xs.forEach((x,i)=>{const cx=L+band*(i+.5);if((xs.length-1-i)%every==0)g+=`<text x=${cx} y=${H-6} text-anchor=middle>${lab(x)}</text>`;
  let y0=Y(0);const segs=S.filter(s=>s.v[i]>0);segs.forEach((s,k)=>{const h=s.v[i]/hi*ph,top=k==segs.length-1,gap=k?2:0,hh=Math.max(0,h-gap),y=y0-gap-hh;
   const r=top?Math.min(4,hh,bw/2):0;g+=`<path d="M${cx-bw/2} ${y0-gap}V${y+r}${r?`Q${cx-bw/2} ${y} ${cx-bw/2+r} ${y}`:""}H${cx+bw/2-r}${r?`Q${cx+bw/2} ${y} ${cx+bw/2} ${y+r}`:""}V${y0-gap}Z" fill="${VC(s.p)}"/>`;y0=y});
  if((i==mx||i==xs.length-1)&&tot[i])g+=`<text class=el x=${cx} y=${Y(tot[i])-5} text-anchor=middle>${cnum(tot[i])}</text>`;
  g+=`<rect data-i=${i} x=${cx-band/2} y=${T} width=${band} height=${ph} fill=transparent />`});
 el.innerHTML=`<svg class=ch width=${W} height=${H} viewBox="0 0 ${W} ${H}">${g}</svg>`;
 el.firstChild.onmousemove=e=>{const i=e.target.dataset&&e.target.dataset.i;if(i==null)return tipHide();
  tipShow(e,`<b>${lab(xs[i],1)}</b>`+S.filter(s=>s.v[i]).map(s=>`<div><span><i style="--c:${VC(s.p)}"></i>${PL[s.p]}</span><span>${n(s.v[i])}</span></div>`).join("")+`<div><span>Total</span><span>${n(tot[i])}</span></div>`)};
 el.firstChild.onmouseleave=tipHide}
const bgDay=t=>new Date(t).toLocaleDateString("sv-SE",{timeZone:TZ});
const monday=d=>{const t=new Date(d+"T12:00:00Z");t.setUTCDate(t.getUTCDate()-(t.getUTCDay()+6)%7);return t.toISOString().slice(0,10)};
function renderGrowth(){
 const CH=chans.filter(c=>gc=="all"||gc==c),days=+$("grange").value,from=days?bgDay(Date.now()-days*864e5):"";
 $("chips").innerHTML=["all",...chans].map(c=>`<button class="chip ${c==gc?"on":""}" data-gc="${c}">${c=="all"?"All channels":AV(c)+(NAMES[c]||c)}</button>`).join(" ");
 const present=GP.filter(p=>CH.some(c=>(D.channels[c]||{})[p]||((D.followers||{})[c]||{})[p]!=null));
 $("chips2").innerHTML=["all",...present].map(p=>pchip(p,p==pl,"p")).join(" ");
 const PS=present.filter(p=>pl=="all"||pl==p);document.querySelectorAll("#gmode button").forEach(b=>b.classList.toggle("on",b.dataset.gm==gmode));
 // daily series
 const DY=D.daily||{},xs=Object.keys(DY).sort().filter(d=>d>=from);
 const ser=k=>PS.map(p=>{let v=xs.map(d=>{let t=null;for(const c of CH){const a=((DY[d]||{})[c]||{})[p];if(a&&a[k]!=null)t=(t||0)+a[k]}return t});
  if(gmode=="gain"){const b=v.find(x=>x!=null);v=v.map(x=>x==null?null:x-b)}return{p,v}}).filter(s=>s.v.some(x=>x!=null));
 // views gained each day: today's total minus the day before's, per channel+platform (only for back-to-back days;
 // a drop, e.g. an old video leaving YouTube's 50-upload window or a Meta glitch, counts as 0, never negative)
 const allD=Object.keys(DY).sort(),dx=allD.filter((d,i)=>i&&d>=from&&(new Date(d)-new Date(allD[i-1]))/864e5==1);
 const perDay=k=>PS.map(p=>({p,v:dx.map(d=>{const pv=allD[allD.indexOf(d)-1];let t=0;for(const c of CH){const a=((DY[d]||{})[c]||{})[p],b=((DY[pv]||{})[c]||{})[p];if(a&&b&&a[k]!=null&&b[k]!=null)t+=Math.max(0,a[k]-b[k])}return t})})).filter(s=>s.v.some(x=>x));
 const vday=perDay(1),dlong=(d,long)=>long?day(new Date(d+"T12:00:00Z")):dlab(d);
 // weekly (or monthly over half a year) totals by the date each video was posted
 const posts=[];for(const c of CH)for(const p of PS)for(const r of(D.channels[c]||{})[p]||[])if(r.at&&!isS(r)&&r.views!=null){const d=bgDay(asDate(r.at));if(d>=from)posts.push({...r,p,d})}
 const first=posts.reduce((m,r)=>r.d<m?r.d:m,"9999"),span=(Date.now()-new Date(first))/864e5,monthly=span>200;
 const bucket=d=>monthly?d.slice(0,7)+"-01":monday(d),bx=[];if(posts.length){let t=new Date(bucket(first)+"T12:00:00Z");const end=bucket(bgDay(Date.now()));while(true){const k=t.toISOString().slice(0,10);bx.push(k);if(k>=end)break;monthly?t.setUTCMonth(t.getUTCMonth()+1):t.setUTCDate(t.getUTCDate()+7)}}
 const wk=k=>PS.map(p=>({p,v:bx.map(b=>posts.filter(r=>r.p==p&&bucket(r.d)==b).reduce((t,r)=>t+(r[k]||0),0))})).filter(s=>s.v.some(x=>x));
 const blab=(b,long)=>monthly?new Date(b+"T12:00:00Z").toLocaleDateString("en-GB",{month:long?"long":"short",year:long?"numeric":undefined,timeZone:"UTC"}):(long?"Week of ":"")+dlab(b);
 const since=Object.keys(DY).sort()[0];
 const noteD=`<div class=cnote>Daily totals started on ${since?dlab(since):"the next update"}. This line fills in a little more every day${xs.length==1?" (1 day so far)":""}.</div>`;
 const C=[["gf","Followers","fol",0,"Followers on each platform, per day"],["gl","Likes","lik",2,"All likes on all videos, per day"],["gv","Views","viw",1,"All views on all videos, per day"]];
 const lines=C.map(([id,t,,k,sub])=>{const S=ser(k);return{id,t,S,sub:sub+(gmode=="gain"?" · gained since "+(xs[0]?dlab(xs[0]):"start"):"")}});
 const bars=[["bv","Views by "+(monthly?"month":"week")+" posted","views"],["bl","Likes by "+(monthly?"month":"week")+" posted","likes"]].map(([id,t,k])=>({id,t,k,S:wk(k)}));
 const card=(id,t,sub,ps,body,tb)=>`<div class=cc><h3>${t}</h3><div class=sub>${sub}</div>${ps.length>1?legend(ps):""}<div id=${id}>${body||""}</div>${tb||""}</div>`;
 $("list").innerHTML=`<div class=charts>${card("bd","Views per day","New views each day, all videos together"+(dx.length?" · "+n(vday.reduce((t,s)=>t+s.v.reduce((a,b)=>a+b,0),0))+" in "+dx.length+" days":""),vday.map(s=>s.p),dx.length?"":`<div class=cnote>Needs two days of totals in this range. Daily totals started on ${since?dlab(since):"the next update"}.</div>`,dx.length?table(["Day",...vday.map(s=>PL[s.p]),"Total"],dx.map((d,i)=>[d,...vday.map(s=>s.v[i]),vday.reduce((t,s)=>t+s.v[i],0)]).reverse()):"")}
 ${lines.slice(0,2).map(l=>card(l.id,l.t,l.sub,l.S.map(s=>s.p),xs.length<2?noteD:"",xs.length<2?"":table(["Day",...l.S.map(s=>PL[s.p])],xs.map((d,i)=>[d,...l.S.map(s=>s.v[i])]).reverse()))).join("")}
 ${bars.map(b=>card(b.id,b.t,`Total ${b.k} so far on videos posted in each ${monthly?"month":"week"} · ${posts.length} videos`,b.S.map(s=>s.p),bx.length?"":'<div class=cnote>No posted videos in this range</div>',bx.length?table([monthly?"Month":"Week of",...b.S.map(s=>PL[s.p]),"Total"],bx.map((x,i)=>[x,...b.S.map(s=>s.v[i]),b.S.reduce((t,s)=>t+s.v[i],0)]).reverse()):"")).join("")}
 ${card(lines[2].id,lines[2].t,lines[2].sub,lines[2].S.map(s=>s.p),xs.length<2?noteD:"",xs.length<2?"":table(["Day",...lines[2].S.map(s=>PL[s.p])],xs.map((d,i)=>[d,...lines[2].S.map(s=>s.v[i])]).reverse()))}</div>`;
 if(xs.length>=2)lines.forEach(l=>l.S.length?lineChart(l.id,xs,l.S):$(l.id).innerHTML='<div class=cnote>No numbers for this selection yet</div>');
 if(dx.length)vday.length?barChart("bd",dx,dlong,vday):$("bd").innerHTML='<div class=cnote>No new views for this selection</div>';
 if(bx.length)bars.forEach(b=>b.S.length?barChart(b.id,bx,blab,b.S):$(b.id).innerHTML='<div class=cnote>No numbers for this selection</div>');
 // sidebar: now + last 7 days
 const tot=(d,k)=>{let t=0;for(const c of CH)for(const p of PS){const a=(((DY[d]||{})[c]||{})[p]);if(a&&a[k]!=null)t+=a[k]}return t};
 let fol=0;for(const c of CH)for(const p of PS)fol+=((D.followers||{})[c]||{})[p]||0;
 const all=Object.keys(DY).sort(),last=all[all.length-1],wkAgo=all.filter(d=>d<=bgDay(Date.now()-7*864e5)).pop()||all[0];
 const g=k=>all.length>1&&last!=wkAgo?tot(last,k)-tot(wkAgo,k):null,sg=v=>v==null?"–":(v>0?"+":"")+n(v);
 $("kpi").innerHTML=[["Followers",n(fol)],["Followers, "+(last&&wkAgo&&last!=wkAgo?Math.round((new Date(last)-new Date(wkAgo))/864e5)+" days":"7 days"),sg(g(0))],["Likes, same days",sg(g(2))],["Views, same days",sg(g(1))],["Videos posted",n(posts.length)],["Days recorded",n(all.length)]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
}
// ---- Records (2026-12-24, Milos: "numbers that boost my morale"): all-time bests. Totals count every
// view; the per-video records leave out videos boosted with paid promotion (promoted.json -> D.promoted).
const PAID=new Set((D.promoted||[]).map(x=>x.platform+"|"+x.id)),isPaid=r=>PAID.has(r.p+"|"+r.id);
const rtitle=r=>(r.title||r.caption||"(no caption)").split("\n")[0].slice(0,110);
const pnum=t=>{const m=t.match(/(?:part|deo|epizoda|episode)\s*(\d+)|(\d+)\.\s*deo/i);return m?m[1]||m[2]:""};
const words=r=>new Set(((r.title||"")+" "+(r.caption||"")).toLowerCase().split("#")[0].match(/[\p{L}\d]{4,}/gu)||[]);
// One story = the same video on several platforms: same channel, posted within 4 days, mostly the same words, same part number.
function stories(rows){const G=[];
 for(const r of[...rows].sort((a,b)=>(b.views||0)-(a.views||0))){const T=words(r),t=asDate(r.at).getTime(),pn=pnum(rtitle(r));let best=null,bs=0;
  for(const g of G){if(g.c!=r.c||g.ps[r.p]||Math.abs(t-g.t)>4*864e5||(pn&&g.pn&&pn!=g.pn))continue;let k=0;for(const w of T)if(g.T.has(w))k++;const s=k/Math.max(1,Math.min(T.size,g.T.size));if(s>bs){bs=s;best=g}}
  if(best&&bs>=.35){best.ps[r.p]=r;for(const w of T)best.T.add(w);best.views+=r.views||0;best.likes+=r.likes||0;best.pn=best.pn||pn}
  else G.push({c:r.c,p:r.p,ps:{[r.p]:r},T,t,pn,views:r.views||0,likes:r.likes||0,lead:r})}
 return G.sort((a,b)=>b.views-a.views)}
const nextMile=v=>{for(let m=1;;m*=10)for(const k of[1,2,2.5,5])if(k*m>v)return k*m};
const topBy=(L,f)=>L.reduce((m,r)=>{const v=f(r);return v!=null&&!isNaN(v)&&(!m||v>m.v)?{r,v}:m},null);
const rlink=r=>r.url?`<a class=rt href="${r.url}" target=_blank rel=noopener>${esc(rtitle(r))}</a>`:`<div class=rt>${esc(rtitle(r))}</div>`;
const rwho=(c,p,t)=>`<div class=rm>${AV(c,p)}<span>${esc(NAMES[c]||c)}</span>${p?`<span class="tag ${PL[p]}">${PL[p]}</span>`:""}${t?"<span>· "+t+"</span>":""}</div>`;
const rcard=(icon,label,val,unit,body)=>`<div class=rc><div class=rl><i>${icon}</i>${label}</div><div class=rv>${val}${unit?`<small>${unit}</small>`:""}</div>${body||""}</div>`;
const vcard=(icon,label,hit,unit,fmtv)=>hit?rcard(icon,label,fmtv?fmtv(hit.v):n(hit.v),unit,rlink(hit.r)+rwho(hit.r.c,hit.r.p,day(asDate(hit.r.at)))):"";
function renderRecords(){
 $("chips").innerHTML=$("chips2").innerHTML="";
 const days=+$("range").value,lim=days?Date.now()-days*864e5:0,span=days?$("range").selectedOptions[0].textContent.toLowerCase():"";
 const all=[];for(const c of chans)for(const[p,items]of Object.entries(D.channels[c]))for(const r of items)if(r.at&&!isS(r)&&r.views!=null&&(!lim||asDate(r.at)>lim))all.push({...r,c,p});
 const org=all.filter(r=>!isPaid(r)),S=stories(org),sum=(L,k)=>L.reduce((t,r)=>t+(r[k]||0),0);
 const views=sum(all,"views"),likes=sum(all,"likes");let fol=0;for(const c of chans)for(const v of Object.values((D.followers||{})[c]||{}))fol+=v||0;
 const over=k=>all.filter(r=>r.views>=k).length,first=all.reduce((m,r)=>!m||r.at<m?r.at:m,""),since=first?Math.ceil((Date.now()-asDate(first))/864e5):0;
 // channels and platforms, by views in the chosen time
 const byC={},byP={};for(const r of all){byC[r.c]=(byC[r.c]||0)+(r.views||0);byP[r.p]=(byP[r.p]||0)+(r.views||0)}
 const bestC=Object.entries(byC).sort((a,b)=>b[1]-a[1])[0],bestP=Object.entries(byP).sort((a,b)=>b[1]-a[1])[0];
 const accts=[];for(const c of chans)for(const[p,v]of Object.entries((D.followers||{})[c]||{}))if(v!=null)accts.push({c,p,v});accts.sort((a,b)=>b.v-a.v);
 // best days from the daily totals (only accounts with numbers on both days, so a new account or a 0 from a glitch is not a jump)
 const DY=D.daily||{},dd=Object.keys(DY).sort(),best=[null,null,null];
 for(let i=1;i<dd.length;i++){const a=DY[dd[i-1]],b=DY[dd[i]],g=[0,0,0];
  for(const c in b)for(const p in b[c]){const x=(a[c]||{})[p],y=b[c][p];if(x&&y)for(const k of[0,1,2])if(x[k]>0&&y[k]!=null)g[k]+=y[k]-x[k]}
  g.forEach((v,k)=>{if(!best[k]||v>best[k].v)best[k]={v,d:dd[i]}})}
 const grow=[];if(dd.length>1){const a=DY[dd[0]],b=DY[dd[dd.length-1]];for(const c in b)for(const p in b[c]){const x=(a[c]||{})[p],y=b[c][p];if(x&&y&&x[0]>0&&y[0]!=null)grow.push({c,p,v:y[0]-x[0]})}grow.sort((a,b)=>b.v-a.v)}
 const dlong=d=>day(new Date(d+"T12:00:00Z"));
 const mile=(label,v)=>{const m=nextMile(v),pc=Math.min(100,v/m*100);return `<div class="rc mile"><div class=rl>${label}</div><div class=rv>${cnum(v)}<small>of ${cnum(m)}</small></div><div class=bar2><b style="width:${pc.toFixed(1)}%"></b></div><div class=mt><span>${Math.floor(pc)}% there</span><span><b>${n(m-v)}</b> to go</span></div></div>`};
 const s0=S[0],plats=s=>Object.entries(s.ps).sort((a,b)=>(b[1].views||0)-(a[1].views||0));
 const H=[];
 H.push(`<div class=hero><small>${days?"Views on videos posted in the "+span:"Total views, all channels"}</small><div class=big>${n(views)}</div>
  <p>on <b>${n(all.length)}</b> videos across <b>${Object.keys(byC).length}</b> channels${since&&!days?` in <b>${since}</b> days, that's <b>${n(Math.round(views/Math.max(1,since)))}</b> views a day`:""}.</p>
  <div class=hs><div><b>${n(likes)}</b>likes</div><div><b>${n(sum(all,"comments"))}</b>comments</div><div><b>${n(sum(all,"shares"))}</b>shares</div><div><b>${n(fol)}</b>followers</div><div><b>${n(over(1e5))}</b>videos over 100K</div><div><b>${n(over(1e4))}</b>videos over 10K</div></div></div>`);
 H.push(`<div class=rsec>🏅 Video records</div>`);
 H.push(vcard("👁","Most views on one post",topBy(org,r=>r.views),"views"));
 if(s0&&Object.keys(s0.ps).length>1)H.push(rcard("🌍","Biggest story, all platforms",n(s0.views),"views",rlink(s0.lead)+`<div class=rm>${AV(s0.c)}<span>${esc(NAMES[s0.c]||s0.c)} · ${plats(s0).map(([p,r])=>`${PL[p]} ${cnum(r.views||0)}`).join(" · ")}</span></div>`));
 H.push(vcard("♥","Most likes",topBy(org,r=>r.likes),"likes"));
 H.push(vcard("💬","Most comments",topBy(org,r=>r.comments),"comments"));
 H.push(vcard("↗️","Most shares",topBy(org,r=>r.shares),"shares"));
 H.push(vcard("🔖","Most saves",topBy(org,r=>r.saved),"saves"));
 H.push(vcard("⏱","Longest average watch",topBy(org.filter(r=>r.views>=500),r=>r.avg_watch_s),"seconds",v=>v.toFixed(1)));
 H.push(vcard("🎯","Best like rate (5K+ views)",topBy(org.filter(r=>r.views>=5000&&r.likes!=null),r=>r.likes/r.views*100),"% liked it",v=>v.toFixed(1)));
 const wk=topBy(org.filter(r=>asDate(r.at)>Date.now()-7*864e5),r=>r.views);if(!days||days>7)H.push(vcard("⭐","Star of the last 7 days",wk,"views"));
 H.push(`<div class=rsec>🏆 Channels</div>`);
 if(bestC)H.push(rcard("🏆","Best channel",n(bestC[1]),"views",rwho(bestC[0],"",`${n(all.filter(r=>r.c==bestC[0]).length)} videos · ${n(Object.values((D.followers||{})[bestC[0]]||{}).reduce((t,v)=>t+(v||0),0))} followers`)));
 if(bestP)H.push(rcard(ICO(bestP[0]),"Best platform",n(bestP[1]),"views",`<div class=rm>${PL[bestP[0]]||bestP[0]} · ${Math.round(bestP[1]/Math.max(1,views)*100)}% of all views</div>`));
 if(accts[0])H.push(rcard("👥","Biggest account",n(accts[0].v),"followers",rwho(accts[0].c,accts[0].p)));
 if(grow[0]&&grow[0].v>0)H.push(rcard("🚀","Fastest growing account","+"+n(grow[0].v),"followers",rwho(grow[0].c,grow[0].p,"since "+dlong(dd[0]))));
 for(const c of chans){const L=all.filter(r=>r.c==c);if(!L.length||c==(bestC||[])[0])continue;const s=S.find(g=>g.c==c);
  H.push(rcard("📺",esc(NAMES[c]||c),n(byC[c]||0),"views",(s?rlink(s.lead):"")+rwho(c,"",`${s?"best story · ":""}${n(L.length)} videos`)))}
 if(dd.length>1){H.push(`<div class=rsec>📅 Best days</div>`);
  if(best[1])H.push(rcard("📈","Most views in one day","+"+n(best[1].v),"views",`<div class=rm>${dlong(best[1].d)}</div>`));
  if(best[0])H.push(rcard("🙌","Most new followers in one day","+"+n(best[0].v),"followers",`<div class=rm>${dlong(best[0].d)}</div>`));
  if(best[2])H.push(rcard("❤️","Most likes in one day","+"+n(best[2].v),"likes",`<div class=rm>${dlong(best[2].d)} · daily totals since ${dlong(dd[0])}</div>`))}
 if(!days){H.push(`<div class=rsec>🎯 Next milestones</div>`);H.push(mile("Total views",views)+mile("Followers",fol)+mile("Likes",likes))}
 H.push(`<div class=rsec>🔝 Top 10 stories${days?" · "+span:""}</div><div class=tops>${S.slice(0,10).map((s,i)=>`<div class=tr><div class=no>${i+1}</div><div style="min-width:0"><div class=tt2>${esc(rtitle(s.lead))}</div><div class=pp>${AV(s.c).replace("class=av","class=mini")}${esc(NAMES[s.c]||s.c)}${plats(s).map(([p,r])=>r.url?`<a href="${r.url}" target=_blank rel=noopener>${ICO(p)}${cnum(r.views||0)}</a>`:`<span>${PL[p]} ${cnum(r.views||0)}</span>`).join("")}</div></div><div class=vv>${cnum(s.views)}<small>views</small></div></div>`).join("")||'<div class=empty>No videos in this time</div>'}</div>`);
 const pd=all.filter(isPaid);if(pd.length)H.push(`<div class=tip2><span class=paid>paid</span> ${pd.length} boosted video${pd.length>1?"s are":" is"} left out of the video records and the top 10 (their views still count in the totals): ${pd.map(r=>esc(rtitle(r).slice(0,40))+" ("+PL[r.p]+")").join(", ")}.</div>`);
 $("list").innerHTML=`<div class=rec>${H.join("")}</div>`;
 const tv=topBy(org,r=>r.views);
 $("kpi").innerHTML=[["Views",cnum(views)],["Likes",cnum(likes)],["Followers",n(fol)],["Best video",tv?cnum(tv.v):"–"],["Videos 100K+",n(over(1e5))],[days?"Videos":"Days posting",n(days?all.length:since)]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
}
// ---- Scorecard (2027-01-01, Milos: "prioritize most likely better videos sooner ... track that progress,
// along with what is successful and what is not, based on themes, ideas, video style"). Data: autopilot/scorecard.py
function renderScorecard(){
 $("chips").innerHTML=$("chips2").innerHTML="";const S=D.scorecard;
 if(!S){$("list").innerHTML='<div class=empty>No scorecard yet. It is built each morning by the scorecard workflow.</div>';$("kpi").innerHTML="";return}
 const gc=g=>`<b class=g${g}>${g}</b>`,xx=v=>v==null?"–":v+"x",H=[];
 H.push(`<div class=tip2>1.0x = a normal post on that channel and platform (median views at 7 days). Grade A = 2x normal or more, B = 1-2x, C = half to normal, D = under half. Tags are guessed from the title; set "score_tags" on a video to correct them.</div>`);
 H.push(`<div class=rsec>📋 Planned videos, best bet first</div><div class=sct><table><tr><th>Grade</th><th>Video</th><th>Slot</th><th>Why</th><th>Score</th></tr>${(S.queue||[]).map(q=>`<tr><td>${gc(q.grade)}</td><td>${esc(q.title||q.id)}<br><small>${esc(q.channel)} · ${esc(q.tags.style||"")} · ${esc(q.tags.format||"")}${q.idea?`<br>💡 idea ${q.idea}/5: ${esc(q.idea_why||"")}`:""}${q.proof?`<br>🌍 worldwide ${esc(q.proof)}: ${esc(q.proof_why||"")}`:""}</small></td><td>${esc(q.slot?q.slot.slice(5,16).replace("-","/"):"no date")}</td><td><small>${esc((q.why||[]).join(", "))}</small></td><td class=x>${xx(q.x)}${q.expected_views?`<br><small>~${cnum(q.expected_views)}</small>`:""}</td></tr>`).join("")}</table></div>`);
 const G={theme:"🎭 Themes",style:"🎨 Styles",format:"🧩 Formats",idea:"💡 Idea rating (1-5)",proof:"🌍 Proven worldwide",length:"⏱ Length",machines:"🚜 Machines"};
 for(const[g,lab]of Object.entries(G)){const L=(S.what_works||[]).filter(r=>r.group==g);if(!L.length)continue;
  H.push(`<div class=rsec>${lab}</div><div class=sct><table><tr><th>Tag</th><th>Videos</th><th>Verdict</th><th>Best example</th><th>Typical</th></tr>${L.map(r=>`<tr><td>${esc(r.tag)}</td><td>${r.videos}</td><td>${r.verdict=="works"?"✅ works":r.verdict=="weak"?"❌ weak":r.verdict=="ok"?"🟡 ok":"🧪 too few"}</td><td><small>${esc(r.best)} (${r.best_x}x)</small></td><td class=x>${xx(r.typical_x)}${r.typical_views!=null?`<br><small>~${cnum(r.typical_views)} views</small>`:""}</td></tr>`).join("")}</table></div>`)}
 const W=Object.entries(S.weeks||{}),B=Object.entries(S.backtest||{});
 const wt=(L)=>`<div class=sct><table><tr><th>Week</th><th>Videos</th><th>Rank agreement</th><th>A/B picks got</th><th>C/D picks got</th><th>Within 2x</th></tr>${L.map(([w,s])=>`<tr><td>${w}</td><td>${s.videos}</td><td>${s.rank_agreement??"–"}</td><td>${xx(s.ab_picks_x)}</td><td>${xx(s.cd_picks_x)}</td><td>${Math.round((s.within_2x||0)*100)}%</td></tr>`).join("")}</table></div>`;
 H.push(`<div class=rsec>📈 How good the guesses are</div><div class=tip2>Each video's first score is frozen before it goes live and checked at 7 days. Rank agreement: 1 = ordered videos perfectly, 0 = no better than chance. Goal: A/B picks beat C/D picks every week.</div>`);
 H.push(W.length?wt(W):`<div class=tip2>No checked guesses yet: the first frozen scores are checked 7 days after those videos go live.</div>`);
 if(B.length)H.push(`<div class=tip2>Backtest on past weeks (learned only from older videos):</div>`+wt(B));
 $("list").innerHTML=`<div class=rec>${H.join("")}</div>`;
 const Q=S.queue||[],ra=(W.length?W:B).map(([,s])=>s.rank_agreement).filter(v=>v!=null),skill=ra.length?(ra.reduce((a,b)=>a+b,0)/ra.length).toFixed(2):"–";
 $("kpi").innerHTML=[["Videos learned from",n(S.videos_scored)],["Planned A",n(Q.filter(q=>q.grade=="A").length)],["Planned D",n(Q.filter(q=>q.grade=="D").length)],[W.length?"Guess skill (avg)":"Guess skill (backtest)",skill],["Updated",esc((S.at||"").slice(5,16))]].map(([a,b])=>`<div class=k><b>${b}</b><span>${a}</span></div>`).join("");
}
let rz;addEventListener("resize",()=>{clearTimeout(rz);rz=setTimeout(()=>{if(ch=="growth")renderGrowth()},150)});
function render(){
 $("tabs").innerHTML=["planned","all",...chans,"library","comments","fans","audience","growth","records","scorecard"].map(c=>`<button class="tab ${c==ch?"on":""}" data-c="${c}">${c=="all"||c=="planned"||c=="library"||c=="growth"||c=="comments"||c=="fans"||c=="audience"||c=="records"||c=="scorecard"?"":AV(c)}${c=="all"?"All channels":c=="library"?"🎬 Watch videos":c=="records"?"🏆 Records":c=="scorecard"?"🎯 What works":c=="comments"?"💬 Top comments":c=="fans"?"⭐ Top fans":c=="audience"?"🌍 Audience":c=="growth"?"📈 Growth charts":c=="planned"?"Planned videos ("+P.filter(isNext).length+")":NAMES[c]||c}</button>`).join("");
 const G=ch=="growth",FN2=ch=="fans",CM=ch=="comments"||FN2,R=ch=="records"||ch=="audience"||ch=="scorecard",LB=ch=="library";$("live").style.display=$("sort").style.display=$("seg").style.display=ch=="planned"||G||CM||R||LB?"none":"";$("range").style.display=ch=="planned"||G||CM||LB?"none":"";$("psort").style.display="none";$("crange").style.display=CM?"":"none";$("q").placeholder=FN2?"Search people...":CM?"Search comments...":"Search videos...";
 $("q").style.display=$("view").style.display=G||R?"none":"";if(FN2)$("view").style.display="none";$("grange").style.display=$("gmode").style.display=G?"":"none";$("list").classList.toggle("gr",G||R);
 if(ch=="planned"){return renderPlanned()}
 if(LB){return renderLibrary()}
 if(G){return renderGrowth()}
 if(FN2){return renderFans()}
 if(CM){return renderComments()}
 if(ch=="audience"){$("range").style.display="none";return renderAudience()}
 if(ch=="scorecard"){$("range").style.display="none";return renderScorecard()}
 if(R){return renderRecords()}
 $("chips2").innerHTML="";
 const all=rows();
 const plats=[...new Set(all.map(r=>r.p))];
 $("chips").innerHTML=["all",...plats].map(p=>pchip(p,p==pl,"p")).join(" ");
 const q=$("q").value.toLowerCase(),days=+$("range").value;
 const lim=days?Date.now()-days*864e5:0;
 const lv=$("live").value;
 let L=all.filter(r=>(lv=="all"||!isS(r))&&(pl=="all"||r.p==pl)&&(!q||(r.title||r.caption||"").toLowerCase().includes(q))&&(!lim||new Date(r.at)>lim));
 const s=sortv;$("sort").value=["new","views"].includes(s)?"":s;document.querySelectorAll("#seg button").forEach(b=>b.classList.toggle("on",b.dataset.sort==s));
 L.sort((a,b)=>s=="new"?(b.at||"").localeCompare(a.at||""):s=="old"?(a.at||"").localeCompare(b.at||""):s=="hot"?((b.hot||{}).x||0)-((a.hot||{}).x||0)||(b.at||"").localeCompare(a.at||""):(b[s]||0)-(a[s]||0));
 if(s=="hot")L=L.filter(r=>r.hot);
 const sum=k=>L.reduce((t,r)=>t+(r[k]||0),0);
 let fol=0;for(const c of chans)if(ch=="all"||ch==c)for(const[p,v]of Object.entries((D.followers||{})[c]||{}))if(pl=="all"||pl==p)fol+=v||0;
 $("kpi").innerHTML=[["Videos",L.length],["Views",sum("views")],["Likes",sum("likes")],["Comments",sum("comments")],["Followers",fol],["Avg views",L.length?Math.round(sum("views")/L.length):0]].map(([a,b])=>`<div class=k><b>${n(b)}</b><span>${a}</span></div>`).join("");
 $("list").innerHTML=L.length?L.map(r=>{const t=(r.title||r.caption||"(no caption)").split("\n")[0].slice(0,90).replace(/</g,"&lt;");
  const tag=PL[r.p]||r.p;
  return `<div class="row ${tag}"><div>${AV(r.c,r.p)}<span class="tag ${tag}">${tag}</span>${r.hot?`<span class="st s-hot" title="${r.hot.level}: vs this account's usual on ${tag}">${{viral:"🚀",breakout:"🔥",loved:"💜"}[r.hot.level]} ${r.hot.level=="loved"?"loved":r.hot.x+"×"}</span>`:""}${r.url?`<a href="${r.url}" target=_blank rel=noopener>${t}</a>`:t}
  <div class=meta>${NAMES[r.c]||r.c} · ${fdt(r.at)} · ${n(r.likes)} likes · ${n(r.comments)} comments${r.shares!=null?" · "+n(r.shares)+" shares":""}${r.avg_watch_s!=null?` · <span title="average watched${r.hold_3s!=null?"; "+r.hold_3s+"% still watching at ~3 s":""}">⏱ ${r.avg_watch_s.toFixed(1)} s${r.watched_pct!=null?" ("+Math.round(r.watched_pct)+"%)":""}</span>`:""}${r.cost?" · "+COST(r.cost):""}</div></div>
  <div class=num>${isS(r)?'<span class="st s-Scheduled">Scheduled</span><small>'+nice(r.publish_at)+'</small>':n(r.views)+'<small>views</small>'}${hasFile(r.vid)||embed(r)?wbtn(`data-wp="${qa(r.c+"|"+r.p+"|"+r.id)}"`):""}</div></div>`}).join(""):'<div class=empty>No videos match</div>';
}
document.addEventListener("click",e=>{const t=e.target.closest("button")||e.target;if(t.dataset.wx||t.id=="wv")return history.back();if(t.dataset.w)return watchVid(t.dataset.w,!!t.dataset.wt);if(t.dataset.wp)return watchPost(t.dataset.wp);if(t.dataset.lg){lg=t.dataset.lg;render()}if(t.dataset.lc){lc=t.dataset.lc;render()}if(t.dataset.c){ch=t.dataset.c;pl="all";render()}if(t.dataset.p){pl=t.dataset.p;render()}if(t.dataset.s){ps=t.dataset.s;render()}if(t.dataset.pp){pp=t.dataset.pp;render()}if(t.dataset.pc){pc=t.dataset.pc;try{sessionStorage.pc=pc}catch(e){}render()}if(t.dataset.cmc){cmc=t.dataset.cmc;render()}if(t.dataset.sort){sortv=t.dataset.sort;render()}if(t.dataset.gc){gc=t.dataset.gc;render()}if(t.dataset.gm){gmode=localStorage.gmode=t.dataset.gm;render()}if(t.dataset.pv){pv=t.dataset.pv;pp="all";render()}if(t.dataset.tts){ttShow=!ttShow;render()}if(t.dataset.cc)copyText(TL[+t.dataset.cc].caption,t);if(t.dataset.cs)copyText(TL[+t.dataset.cs].sound.split(/ \(/)[0],t);if(t.dataset.pn)postNow(t.dataset.pn);if(t.dataset.td){const k=t.dataset.td;if(ttDone[k])delete ttDone[k];else ttDone[k]=Date.now();localStorage.tt_done=JSON.stringify(ttDone);render()}});
["q","range","live","psort","grange","crange"].forEach(i=>$(i).addEventListener("input",render));$("sort").addEventListener("input",e=>{sortv=e.target.value||"new";render()});
const FN="/.netlify/functions/refresh";
let busy=false;const say=t=>$("rmsg").textContent=t;const HINT="Numbers update by themselves every few minutes. Tap ↻ for right now.";
// ---- Live numbers (2026-12-17). Function "live" (netlify/functions/live.js) reads YouTube, Meta and TikTok
// itself and keeps the answers in Netlify Blobs. The page opens on the last full build (D) and lays the live
// numbers over it: views/likes/comments never go below the build's (Meta sometimes answers lower), new posts
// are added, followers and today's Growth point are replaced. Planned, Top comments, Top fans, breakouts and watch time
// still come from the full build (stats.yml), which the page reloads into as before when it is newer.
const LF="/.netlify/functions/live",BASE_AT=D.at,NUMS=["views","likes","comments","shares","reach","saved"];let liveAt=null;
function applyLive(L){if(!L||!L.parts||!Object.keys(L.parts).length)return false;const touched=new Set();
 for(const[key,part]of Object.entries(L.parts)){const[c,p]=key.split("|");if(!part||!Array.isArray(part.rows))continue;
  const C=D.channels[c]=D.channels[c]||{},cur=C[p]=C[p]||[],by=new Map(cur.map(r=>[String(r.id),r]));touched.add(key);
  for(const r of part.rows){const b=by.get(String(r.id));if(!b){const x={...r};cur.push(x);by.set(String(r.id),x);continue}
   for(const k of NUMS)if(r[k]!=null&&(b[k]==null||r[k]>b[k]))b[k]=r[k];
   if(p=="youtube"){b.privacy=r.privacy||b.privacy;if(r.publish_at)b.publish_at=r.publish_at;else delete b.publish_at}
   if(p=="facebook"){if(r.publish_at)b.publish_at=r.publish_at;else delete b.publish_at}}}
 const F=D.followers=D.followers||{};for(const[c,ps]of Object.entries(L.followers||{}))for(const[p,v]of Object.entries(ps||{}))if(typeof v=="number"){(F[c]=F[c]||{})[p]=v;touched.add(c+"|"+p)}
 if(D.daily){const td=new Date().toLocaleDateString("sv-SE",{timeZone:TZ}),T=D.daily[td]=D.daily[td]||{};
  for(const key of touched){const[c,p]=key.split("|"),rs=((D.channels[c]||{})[p]||[]).filter(r=>!isS(r)),f=(F[c]||{})[p];
   (T[c]=T[c]||{})[p]=[f==null?null:f,...["views","likes","comments"].map(k=>rs.reduce((t,r)=>t+(r[k]||0),0))]}}
 if(L.at&&(!liveAt||L.at>liveAt))liveAt=L.at;return true}
const newest=()=>new Date(Math.max(Date.parse(BASE_AT),liveAt?Date.parse(liveAt):0));
function showAt(){const t=newest();$("upd").textContent=hm(t)+" · "+ago(t);stale()}
async function live(method){try{const r=await fetch(LF+(method?"":"?t="+Date.now()),{method:method||"GET",cache:"no-store"});
 const L=await r.json();if(applyLive(L)){render();showAt()}return L}catch(e){return null}}
async function newer(){try{const n=await(await fetch("stats.json?"+Date.now(),{cache:"no-store"})).json();if(n.at!==BASE_AT){if(wOpen){wReload=true;return true}say("New data found, loading…");location.reload();return true}}catch(e){}return false}
function done(t){busy=false;const b=$("refresh");b.disabled=false;b.classList.remove("spin");$("prog").style.width="0";if(t)say(t)}
function follow(started){busy=true;const b=$("refresh");b.disabled=true;b.classList.add("spin");const t0=Date.parse(started)||Date.now(),EST=60e3;
 const tick=async()=>{const el=Date.now()-t0;$("prog").style.width=Math.min(95,5+el/EST*90)+"%";
  say(el<EST?"Pulling fresh numbers… about "+Math.max(1,Math.round((EST-el)/1000))+" s left":"Almost there, still pulling…");
  if(el>5*60e3)return done("This is taking longer than usual. Try again in a few minutes.");
  if(await newer())return;setTimeout(tick,2000)};tick()}
// The full build (Planned list, comments) after a tap: checked quietly, the page reloads into it when it lands.
function quiet(started){const t0=Date.parse(started)||Date.now();const q=async()=>{if(Date.now()-t0>6*60e3||await newer())return;setTimeout(q,10e3)};setTimeout(q,20e3)}
async function update(){if(busy)return;busy=true;const b=$("refresh");b.disabled=true;b.classList.add("spin");say("Pulling fresh numbers…");$("prog").style.width="40%";
 const L=await live("POST"),ok=L&&L.parts&&Object.keys(L.parts).length;$("prog").style.width="90%";
 let s;try{s=await(await fetch(FN,{method:"POST"})).json()}catch(e){s={state:"error"}}
 const full=s.state=="started"||s.state=="running";
 if(ok){const bad=Object.keys(L.errors||{}).length;if(full)quiet(s.started);
  return done("Numbers updated "+hm(new Date(L.at||Date.now()))+"."+(bad?" "+bad+" source"+(bad>1?"s":"")+" didn't answer and keep"+(bad>1?"":"s")+" older numbers.":"")+(full?" Planned list and comments follow in about a minute.":""))}
 if(full)return follow(s.started);
 if(await newer())return;
 if(s.state=="recent")return done("Just updated at "+hm(new Date(s.started))+". You can update again in "+Math.ceil(s.wait/60)+" min.");
 done(s.state=="not_set_up"?"One-tap update isn't switched on yet. Use the GitHub link.":"Couldn't start the update. Try again in a minute.")}
let lateSaid=false;
function stale(){const late=Date.now()-newest()>75*60e3;document.querySelector(".upd i").classList.toggle("late",late);
 if(late){say("Data is over an hour old. Tap ↻ to update.");lateSaid=true}else if(lateSaid&&!busy){say(HINT);lateSaid=false}}stale();
$("refresh").onclick=update;setInterval(()=>{if(!busy)newer()},5*60e3);
live();setInterval(()=>{if(!busy&&document.visibilityState=="visible")live()},2*60e3);
document.addEventListener("visibilitychange",()=>{if(document.visibilityState=="visible"&&!busy)live()});
fetch(FN).then(r=>r.json()).then(s=>{if(s.state=="running"&&!busy)follow(s.started)}).catch(()=>{});
function vw(){const one=localStorage.view=="one";$("list").classList.toggle("one",one);$("view").textContent=one?"▦ Grid view":"☰ One per row"}
$("view").onclick=()=>{localStorage.view=localStorage.view=="one"?"grid":"one";vw()};vw();
function th(){const l=document.documentElement.dataset.theme=="light";$("theme").innerHTML=l?"🖥️ Retro light <span>switch to dark</span>":"🌙 Dark <span>switch to retro</span>"}
$("theme").onclick=()=>{const d=document.documentElement;d.dataset.theme=d.dataset.theme=="light"?"dark":"light";localStorage.theme=d.dataset.theme;th()};th();
$("top").onclick=()=>scrollTo({top:0,behavior:"smooth"});addEventListener("scroll",()=>$("top").classList.toggle("on",scrollY>600),{passive:true});
render();
</script></html>"""


def render(out):
    import json
    data = json.dumps(out, ensure_ascii=False).replace("</", "<\\/")
    return PAGE.replace("__DATA__", data).replace("__NAMES__", json.dumps(NAMES, ensure_ascii=False))


STATUS = {"idea": "Idea", "script": "Idea", "ready": "Made", "scheduled": "Scheduled", "hold": "On hold",
          "on-hold": "On hold"}
TT_DONE = ("published", "manual", "posted-by-hand", "private", "deleted")
TT_BACK = timedelta(days=3)     # a TikTok not sent or hand-posted 3 days after its slot leaves the list
TT_WAIT = timedelta(days=30)    # ... but one that sits in the TikTok inbox stays on "Waiting on TikTok" this long
# Default sound hints per TikTok account (a video's own "sound" field wins). Milos picks the sound in
# the app: sounds added from the web or API get no reach (2026-12-02).
TT_SOUNDS = {
    "istorija": "Trending zvuk iz aplikacije, tiho (10-15%) ispod naracije; za dramu nešto mračno, za smešne priče šaljivo.",
    "lovelies": "Trending ugandski zvuk (pretraga: Uganda, Ugandan afrobeat) ili naša tema serije; uvek iz aplikacije.",
    "kombend": "Stara domaća pesma ili trending zvuk o selu i traktorima, tiho ispod glasa.",
    "jugolab": "Trending zvuk iz aplikacije koji se slaže uz temu videa, tiho ispod glasa.",
}


def _plat_state(r):
    """done = live or natively scheduled; inbox = in the TikTok inbox waiting for Milos's tap (or private YouTube);
    error = last try failed; wait = nothing yet."""
    st = (r or {}).get("status") if isinstance(r, dict) else None
    if not st:
        return "wait"
    if st in ("published", "scheduled", "manual", "posted-by-hand", "dry-run-ok"):
        return "done"
    if st in ("in-inbox-needs-tap", "private-needs-tap"):
        return "inbox"
    if "error" in st or st == "not-set-up":
        return "error"
    return "wait"


def _channel(profile):
    try:
        return store.channel_for_profile(profile)
    except SystemExit:
        return None, {}


def build_planned(now=None, out=None):
    """Videos that are not out yet, from data/videos only (the one list of videos; 2026-12-16).
    Scheduled = has a future slot; Overdue = an autopilot slot passed in the last 2 days and a platform
    is still missing; Made / Idea / On hold = no date yet (the page shows those only when asked)."""
    from .cli import tiktok_mode
    now = now or store.now_local()
    t = store.tracker()
    names = {p["id"]: p["name"] for p in t.get("profiles", [])}
    on_tiktok = _tiktok_state(out)[1] if out else {}
    items = []
    for v in t["videos"]:
        status = v.get("status")
        if status not in STATUS or v.get("profile") in (None, "none"):
            continue
        cid, ch = _channel(v["profile"])
        cid = store.shown_as(cid) if cid else cid
        base = {"id": v["id"], "title": v.get("title") or v["id"], "cid": cid,
                "channel": NAMES.get(cid) or names.get(v["profile"], v["profile"])}
        platforms = list(v.get("autopilot_platforms") or ch.get("platforms", []))
        pub = v.get("publish") or {}
        if tiktok_mode(v, ch) != "no" and "tiktok" not in platforms:
            platforms.append("tiktok")
        for p in pub:
            if p not in platforms and _plat_state(pub[p]) != "wait":
                platforms.append(p)
        if status != "scheduled":
            note = v.get("hold_reason") or v.get("note") or ""
            items.append({**base, "status": STATUS[status], "when": "", "note": note[:90], "platforms": platforms,
                          **{k: x for k, x in _buttons(v).items() if k == "dl"}})   # no Post it without a slot
            continue
        slot = store.parse_slot(v.get("scheduled"))
        if not slot:
            continue
        ps = {p: _plat_state(pub.get(p)) for p in platforms}
        if v["id"] in on_tiktok:
            ps["tiktok"] = "done"
        late = slot < now
        missing = [p for p, st in ps.items() if st in ("wait", "error") and p != "tiktok"]
        if late and (not v.get("autopilot") or slot < now - timedelta(days=2) or not missing):
            continue   # went out, hand-posted, or too old to chase: not "planned" any more
        yt = pub.get("youtube")
        note = ("slot passed: " + ", ".join(f"{p} {'failed' if ps[p] == 'error' else 'not posted'}" for p in missing)
                if late else "")
        items.append({**base, "status": "Overdue" if late else "Scheduled", "when": slot.strftime("%Y-%m-%d %H:%M"),
                      "note": note, "platforms": platforms, "ps": ps,
                      "yt": yt.get("id") if isinstance(yt, dict) else yt, **_buttons(v)})
    return items


def _asset(v, *roles):
    """{"asset", "name", "mb"} of the video's Release file with the first of these roles; None without one."""
    media = v.get("media") or {}
    files = [f for f in (media.get("files") or {}).values() if f.get("asset_id")] if media.get("status") == "ready" else []
    f = next((f for role in roles for f in files if f.get("role", "video") == role), None)
    return f and {"asset": f["asset_id"], "name": f.get("name"), "mb": round((f.get("size") or 0) / 1e6, 1)}


def _buttons(v):
    """Planned card buttons (2026-12-16): "dl" = the video's Release asset for Download (Netlify function
    video.js turns it into a short-lived GitHub link), "can_post" = Post it may start post.yml for it
    (queued for the Actions runner, which is the only one post_now accepts)."""
    out = {}
    dl = _asset(v, "video")
    if dl:
        out["dl"] = dl
    if v.get("autopilot") and v.get("runner") == "actions" and out.get("dl"):
        out["can_post"] = True
    return out


def _flat(text, n=None):
    t = " ".join((text or "").lower().split())
    return t[:n] if n else t


def _tiktok_score(v, r, slot=None):
    """How surely live TikTok post r is video v: 3 same opening (any time), 2 similar text or a shared
    sentence in a post made from 7 days before to 3 days after the slot (hand-posted videos often go
    out on TikTok days before the Meta slot), 1 posted near the slot (4 h before to 36 h after) with
    4+ longer words in common (Milos often rewrites the first line in the app), 0 not it.
    Hashtags are ignored: every video of a channel carries the same ones."""
    cap = v.get("caption") or ""
    ours, theirs = _flat(cap), _flat(r.get("caption"))
    if len(ours) < 20 or len(theirs) < 20:
        return 0
    if stats._norm(cap) == stats._norm(r.get("caption")) or theirs[:50] in ours or ours[:50] in theirs:
        return 3
    at = stats_time(r.get("at"))
    if not (slot and at):
        return 0
    # weaker tests only count for a post made around the slot: episodes of a series share whole
    # sentences, and old episodes that are not in data/videos would be taken for new ones
    if not slot - timedelta(days=7) <= at <= slot + timedelta(days=3):
        return 0
    bare = lambda t: re.sub(r"#\w+", "", t)[:300]
    a, b = bare(ours), bare(theirs)
    if stats._similar(cap, r.get("caption")) \
            or difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size >= 30:
        return 2    # similar text, or one whole sentence (30+ characters) is the same
    near = slot - timedelta(hours=4) <= at <= slot + timedelta(hours=36)
    common = len(set(re.findall(r"\w{6,}", a)) & set(re.findall(r"\w{6,}", b)))
    return 1 if near and common >= 4 else 0


def tiktok_matches(videos, rows_by_account):
    """{video id: live TikTok row}. videos = [(video, account, slot)]. Each live post is given to one
    video only: the surest match first, then the one whose slot is nearest to the post time."""
    far = timedelta(days=999)
    cands = []
    for v, acc, slot in videos:
        for r in rows_by_account.get(acc) or []:
            sc = _tiktok_score(v, r, slot)
            if sc:
                at = stats_time(r.get("at"))
                cands.append((-sc, abs(at - slot) if at and slot else far, v["id"], acc, r))
    out, taken = {}, set()
    for _sc, _gap, vid, acc, r in sorted(cands, key=lambda c: c[:3]):
        if vid not in out and (acc, r.get("id")) not in taken:
            out[vid] = r
            taken.add((acc, r.get("id")))
    return out


def stats_time(text):
    """'2026-12-15T19:05:29+0000' -> aware datetime; None when missing or odd."""
    from datetime import datetime
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z")
    except (TypeError, ValueError):
        return None


def _tiktok_state(out):
    """([(video, TikTok account, slot, mode)] for every video meant for TikTok, {video id: live post})."""
    from .cli import tiktok_mode
    cands = []
    for v in store.tracker()["videos"]:
        if v.get("status") in ("dropped", "idea", "script") or v.get("profile") in (None, "none"):
            continue
        cid, ch = _channel(v["profile"])
        mode = tiktok_mode(v, ch)
        acc = v.get("tiktok_account") or cid
        if mode != "no" and acc:
            cands.append((v, acc, store.parse_slot(v.get("scheduled")), mode))
    return cands, tiktok_matches([c[:3] for c in cands], _tiktok_rows(out, {c[1] for c in cands}))


def _tiktok_rows(out, accounts):
    """{account: its live TikTok posts}, also for an account whose posts show inside another channel."""
    shown = {c: (p or {}).get("tiktok") for c, p in ((out or {}).get("channels") or {}).items()}
    return {acc: shown.get(acc) or shown.get(store.shown_as(acc)) for acc in accounts}


def _maybe_posted(cands, live, rows_by_account):
    """{video id: live post} for inbox videos that may be up under another video's caption (Dec 2026:
    S2 Part 8 went out with Part 9's caption). The sign: more live posts carry one video's caption than
    that video needs. The spare post goes to the inbox video sent last before it, at most 3 days before."""
    taken = {(acc, live[v["id"]].get("id")) for v, acc, _s, _m in cands if v["id"] in live}
    sent = {}
    for v, acc, _slot, _mode in cands:
        res = (v.get("publish") or {}).get("tiktok") or {}
        if v["id"] not in live and res.get("status") == "in-inbox-needs-tap":
            sent.setdefault(acc, []).append((v["id"], store.parse_slot(res.get("at"))))
    out, used = {}, set()
    for v, acc, slot, _mode in cands:
        own = live.get(v["id"])
        if not own:
            continue
        spare = [r for r in rows_by_account.get(acc) or []
                 if (acc, r.get("id")) not in taken | used and _tiktok_score(v, r, slot) >= 2]
        group, pairs = spare + [own], []
        for r in group:
            at = stats_time(r.get("at"))
            pairs += [(at - t, vid, r) for vid, t in sent.get(acc, [])
                      if at and t and timedelta(0) <= at - t <= TT_BACK]
        for _gap, vid, r in sorted(pairs, key=lambda p: p[:2]):
            if len([x for x in group if (acc, x.get("id")) in used]) >= len(spare):
                break
            if vid not in out and (acc, r.get("id")) not in used:
                out[vid] = r
                used.add((acc, r.get("id")))
    return out


def build_tiktok(out, now=None):
    """The "TikTok to post" list (replaces the old "TikTok red za objavu" page, 2026-12-16): every
    video that still has to go out on TikTok, soonest first, with the caption to paste (5 hashtags at
    most) and a sound. A video leaves the list by itself once it shows up among the account's live
    TikTok posts (out["channels"][account]["tiktok"], pulled by stats), which was the bug in the old
    page: it could not know what was already posted.
    "inbox" rows are the page's "Waiting on TikTok" view (2026-12-29, Milos: the S2 finale was missing):
    sent to the TikTok inbox but not public. They stay TT_WAIT, as long as the pulled posts reach back
    that far; without pulled posts nothing can be checked, so then the short TT_BACK counts."""
    from .cli import tiktok_caption
    now = now or store.now_local()
    cands, live = _tiktok_state(out)
    posts = _tiktok_rows(out, {c[1] for c in cands})
    oldest = {acc: min((t for t in (stats_time(r.get("at")) for r in rs or []) if t), default=None)
              for acc, rs in posts.items()}
    maybe = _maybe_posted(cands, live, posts)
    rows = []
    for v, acc, slot, mode in cands:
        res = (v.get("publish") or {}).get("tiktok") or {}
        inbox = res.get("status") == "in-inbox-needs-tap"
        first = max(oldest[acc], now - TT_WAIT) if inbox and oldest.get(acc) else now - TT_BACK
        if v.get("status") in ("hold", "on-hold") or not slot or slot < min(first, now - TT_BACK):
            continue
        if v["id"] in live or res.get("status") in TT_DONE:
            continue
        caption = v.get("caption") or ""
        cid = store.shown_as(acc)
        rows.append({"id": v["id"], "cid": cid, "channel": NAMES.get(cid, cid), "title": v.get("title") or v["id"],
                     "when": slot.strftime("%Y-%m-%d %H:%M"), "caption": tiktok_caption(caption),
                     "tags_cut": max(0, len(re.findall(r"#\w+", caption)) - 5),
                     "sound": v.get("sound") or "", "sound_hint": "" if v.get("sound") else TT_SOUNDS.get(acc, ""),
                     "mode": mode, "inbox": inbox,
                     "len": v.get("length_tiktok_s") or v.get("length_s")})
        dl = _asset(v, "tiktok", "video")
        if dl:
            rows[-1]["dl"] = dl
        if inbox and res.get("at"):
            rows[-1]["sent"] = res["at"]
        if v["id"] in maybe:
            r = maybe[v["id"]]
            rows[-1]["maybe"] = {"url": r.get("url"), "at": r.get("at"),
                                 "caption": textwrap.shorten((r.get("caption") or "").split("\n")[0], 60, placeholder="…")}
    return sorted(rows, key=lambda r: r["when"])


def build_library(out, videos=None):
    """Every video that has been made, for the "Watch videos" tab (2026-12-31, Milos: "watching videos from
    kanal studio ... also videos that are not connected to accounts yet, tests etc"). Returns the rows and puts
    "vid" (the video's id) on each posted row in out["channels"], so its card can play our own file.
    group: none = no account yet (profile "none", or one no channel covers), made = not posted yet,
    posted, dropped. "dl" is missing when the file was never handed over to Kanal Studio."""
    from . import costs
    videos = store.tracker()["videos"] if videos is None else videos
    index, rows, live = {}, [], set()
    for v in videos:
        for k in costs._post_keys(v):
            index.setdefault(k, v["id"])
        if v.get("status") in ("idea", "script") or not (v.get("file") or v.get("media") or v.get("publish")):
            continue   # nothing to watch
        cid = store.shown_as(_channel(v.get("profile"))[0] or "") or None
        status = v.get("status")
        group = ("dropped" if status == "dropped" else "none" if not cid else "posted" if status == "posted" else "made")
        row = {"id": v["id"], "title": v.get("title") or v["id"], "cid": cid, "group": group,
               "when": (v.get("posted") or v.get("scheduled") or v.get("made") or "")[:16], "len": v.get("length_s")}
        if status in ("hold", "on-hold"):
            row["hold"] = True
        if group != "posted" and v.get("note"):
            row["note"] = textwrap.shorten(v["note"], 120, placeholder="…")
        dl = _asset(v, "video", "tiktok")
        if dl:
            row["dl"] = dl
        rows.append(row)
    for vid, r in _tiktok_state(out)[1].items():   # inbox uploads give no post id: matched by caption
        if r.get("id"):
            index.setdefault(("tiktok", str(r["id"])), vid)
    for plats in (out.get("channels") or {}).values():
        for p, posts in plats.items():
            for r in posts or []:
                vid = costs.find_post(index, p, r)
                if vid:
                    r["vid"] = vid
                    if r.get("privacy", "public") == "public" and not r.get("publish_at"):
                        live.add(vid)
    for row in rows:   # e.g. YouTube-scheduled videos keep status "scheduled" after they go public
        if row["group"] == "made" and row["id"] in live:
            row["group"] = "posted"
            row.pop("note", None)
    return rows


def add_scorecard(out):
    """data/scorecard/report.json (autopilot/scorecard.py, daily workflow) -> the "What works" tab."""
    p = store.DATA / "scorecard" / "report.json"
    try:
        if p.exists():
            out["scorecard"] = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001  the dashboard deploys anyway
        out.setdefault("notes", []).append(f"scorecard: {e}")


def add_library(out):
    try:
        out["library"] = build_library(out)
    except Exception as e:  # noqa: BLE001  the dashboard deploys anyway
        out.setdefault("notes", []).append(f"library: {e}")


def glance(out):
    """The small part of stats.json that the Android widget reads. The phone takes at most 512 KB in one
    reply, and stats.json is larger (all posts, 800 days of daily totals). Same keys as stats.json, so the
    widget reads it the same way: the last 2 days of `daily`, the planned rows, the YouTube rows that
    are still scheduled, and `views` (all-time views per channel) in place of the other post rows."""
    daily = out.get("daily") or {}
    chans = out.get("channels") or {}
    keep = ("id", "title", "publish_at", "url")
    return {
        "at": out.get("at"),
        "daily": {day: daily[day] for day in sorted(daily)[-2:]},
        "views": {c: sum(r.get("views") or 0 for rows in (ps or {}).values() for r in rows or [])
                  for c, ps in chans.items()},
        "channels": {c: {"youtube": [{k: r.get(k) for k in keep} for r in (ps or {}).get("youtube") or []
                                     if r.get("publish_at")]} for c, ps in chans.items()},
        "planned": [{k: p.get(k) for k in ("title", "channel", "status", "when", "yt")}
                    for p in out.get("planned") or [] if p.get("yt") or p.get("status") == "Scheduled"],
    }


PROMOTED = store.TOOL_DIR / "promoted.json"


def add_promoted(out):
    """Videos boosted with paid promotion (promoted.json). The Records tab leaves them out of the
    per-video records so every record there is organic; their views still count in the totals."""
    rows = store.load_json(PROMOTED, {}) or {}
    out["promoted"] = [{"platform": x["platform"], "id": str(x["id"])} for x in rows.get("videos", [])
                       if x.get("platform") and x.get("id")]


def add_costs(out):
    """Cost to make each video on every card (costs.py): posted rows, Planned and TikTok-to-post cards."""
    from . import costs
    try:
        by_vid = costs.attach(out, tiktok_live=_tiktok_state(out)[1])
        for x in (out.get("planned") or []) + (out.get("tiktok") or []):
            if x.get("id") in by_vid:
                x["cost"] = by_vid[x["id"]]
    except Exception as e:  # noqa: BLE001  the dashboard deploys anyway
        out.setdefault("notes", []).append(f"costs: {e}")


def build(out, history=None):
    if BUILD.exists():
        shutil.rmtree(BUILD)
    shutil.copytree(store.TOOL_DIR / "site", BUILD)
    d = BUILD / PATH
    d.mkdir()
    (d / "index.html").write_text(render(out), encoding="utf-8")
    store.save_json(d / "stats.json", out)
    store.save_json(d / "glance.json", glance(out))  # the Android widget's source
    try:  # slots for the Netlify post/early ticks (autopilot/due.py); they fall back to fixed slots without it
        from . import due
        store.save_json(d / "due.json", due.build())
    except Exception as e:  # noqa: BLE001
        out.setdefault("notes", []).append(f"due.json: {e}")
    try:  # sponsor media kit at /kit/ (autopilot/kit.py, kit.json)
        from . import kit
        page = kit.render(out)
        if page:
            (BUILD / "kit").mkdir(exist_ok=True)
            (BUILD / "kit" / "index.html").write_text(page, encoding="utf-8")
    except Exception as e:  # noqa: BLE001  the dashboard deploys anyway
        out.setdefault("notes", []).append(f"media kit: {e}")
    if history is not None:  # breakout.py reads it back from the live site next run
        store.save_json(d / "history.json", history)
    # Let the Channel Tracker artifact (claude.ai) read stats.json live; the data is already public by URL.
    (BUILD / "_headers").write_text(
        f"/{PATH}/stats.json\n  Access-Control-Allow-Origin: *\n  Cache-Control: no-store\n"
        f"/{PATH}/glance.json\n  Cache-Control: no-store\n"
        f"/{PATH}/history.json\n  Cache-Control: no-store\n"
        f"/{PATH}/due.json\n  Cache-Control: no-store\n", encoding="utf-8")


FUNCTIONS = store.TOOL_DIR / "netlify" / "functions"
API = "https://api.netlify.com/api/v1"
# Netlify blocks URL calls to a scheduled function in production, so the same code ships twice:
# "refresh" for the Update button, "tick" on Netlify's scheduler.
ALIASES = {"tick": "refresh", "post-tick": "post-run", "early-tick": "post-early", "live-tick": "live"}
SCHEDULES = {"tick": "7 5-23 * * *",  # hourly 06:07-00:07 Belgrade in winter (was twice an hour; Actions minutes)
             # Every 15 min all day; post-run.js starts post.yml only when due.json shows a queued slot
             # in the last 40 min (or an overdue one, hourly). Without due.json: fixed Belgrade slots (DST-safe).
             "post-tick": "1,16,31,46 * * * *",
             # TikTok inbox send ~60-90 min before a slot that still needs TikTok (post-early.js, same rules)
             "early-tick": "8,23,38,53 * * * *",
             # Live numbers (live.js -> Netlify Blobs) every 10 min, 06:00-23:50 Belgrade in winter. The page
             # also refreshes them on open and on ↻; YouTube is capped per day inside live.js.
             "live-tick": "*/10 5-22 * * *"}


def _zip_one(name, code):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo(name + ".js", date_time=(2020, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        z.writestr(info, code)
    return buf.getvalue()


def _function_zips():
    """Each netlify/functions/<name>.js as a zip Netlify can run as-is (one self-contained file, no deps)."""
    src = {f.stem: f.read_bytes() for f in sorted(FUNCTIONS.glob("*.js"))} if FUNCTIONS.exists() else {}
    src.update({alias: src[orig] for alias, orig in ALIASES.items() if orig in src})
    return {name: _zip_one(name, code) for name, code in src.items()}


def deploy(draft=False):
    """File-digest deploy: site files (SHA-1) plus functions (SHA-256 of their zip), uploading only what Netlify lacks."""
    import hashlib
    auth = {"Authorization": "Bearer " + os.environ["NETLIFY_AUTH_TOKEN"]}
    files = {"/" + f.relative_to(BUILD).as_posix(): f for f in BUILD.rglob("*") if f.is_file()}
    fns = _function_zips()
    body = {"files": {k: hashlib.sha1(v.read_bytes()).hexdigest() for k, v in files.items()},
            "functions": {k: hashlib.sha256(v).hexdigest() for k, v in fns.items()},
            "draft": draft,
            # Netlify runs the refresh function on this schedule (UTC). GitHub's own cron drops most runs.
            "function_schedules": [{"name": n, "cron": c} for n, c in SCHEDULES.items() if n in fns]}
    r = requests.post(f"{API}/sites/{os.environ['NETLIFY_SITE_ID']}/deploys", headers=auth, json=body)
    r.raise_for_status()
    dep = r.json()
    by_sha = {}
    for k, v in body["files"].items():
        by_sha.setdefault(v, k)
    for sha in dep.get("required") or []:
        path = by_sha[sha]
        requests.put(f"{API}/deploys/{dep['id']}/files{path}", headers={**auth, "Content-Type": "application/octet-stream"},
                     data=files[path].read_bytes()).raise_for_status()
    need = set(dep.get("required_functions") or [])
    for name, data in fns.items():
        if body["functions"][name] in need:
            requests.put(f"{API}/deploys/{dep['id']}/functions/{name}?runtime=js",
                         headers={**auth, "Content-Type": "application/octet-stream"}, data=data).raise_for_status()
    return dep.get("deploy_ssl_url" if draft else "ssl_url") or dep.get("url")


def hold_last_good(out):
    """Keep the last good numbers when a platform answers lower ones (see breakout.hold_last_good)."""
    from . import breakout
    try:
        hist, _ = breakout.fetch_history(PATH)
        n = breakout.hold_last_good(out, hist, breakout.fetch_stats(PATH))
        if n:
            out["notes"].append(f"{n} posts got lower numbers than before from the platform API "
                                "(usually a Meta glitch); showing the last good numbers for them")
            print(f"Held last good numbers for {n} posts")
    except Exception as e:  # noqa: BLE001
        out["notes"].append(f"hold last good: {e}")


def breakouts(out):
    """Mark hot posts for the dashboard and alert new ones (breakout.py). Never stops the deploy."""
    from datetime import datetime, timezone
    from . import breakout
    try:
        hist, err = breakout.fetch_history(PATH)
        now = datetime.now(timezone.utc)
        breakout.update_history(hist, out, now)
        prev = breakout.fetch_stats(PATH) if err or not hist.get("daily") else None
        breakout.update_daily(hist, out, now, (prev or {}).get("daily"))
        found = breakout.check(out, hist, now)
        if err:  # history lost: remember today's hot posts without re-alerting old ones
            out["notes"].append(err + " (no alerts this run)")
        elif found and "--draft" not in sys.argv:
            print("Breakouts:", breakout.alert(found))
        print("\n".join(breakout.text(found)) or "No new breakouts")
        return hist
    except Exception as e:  # noqa: BLE001
        out["notes"].append(f"breakout check: {e}")
        print("breakout check failed:", e)
        return None


def top_comments(out):
    """Most liked comments (top_comments.py) and top fans (fans.py) for the dashboard, reusing last run's
    comments where nothing changed."""
    from . import breakout, fans, top_comments as tc
    prev = breakout.fetch_stats(PATH) or {}
    notes, old = out.setdefault("notes", []), prev.get("fans") or {}
    cache = None
    try:
        cache = fans.load()
    except Exception as e:  # noqa: BLE001  last run's lists stay
        notes.append(f"top fans: {type(e).__name__}, showing the last list")
    try:
        out["top_comments"] = tc.build(out, prev.get("top_comments"), cache=cache)
        print(f"Top comments: {len(out['top_comments']['items'])} kept, {out['top_comments']['fetched']} posts read")
    except Exception as e:  # noqa: BLE001  the dashboard deploys anyway
        notes.append(f"top comments: {e}")
    out["fans"] = {"people": old.get("people") or {}, "nameless": old.get("nameless") or {}, "subs": old.get("subs") or []}
    try:
        if cache is not None:
            out["fans"]["people"], out["fans"]["nameless"] = fans.people(cache)
            fans.save(cache)
    except Exception as e:  # noqa: BLE001  the type only: a request error's text can hold a signed URL
        notes.append(f"top fans: {type(e).__name__}")
    try:
        out["fans"]["subs"] = fans.subscribers(old.get("subs"), notes)
    except Exception as e:  # noqa: BLE001
        notes.append(f"youtube subscribers: {type(e).__name__}")
    print(f"Top fans: {len(out['fans']['people'].get('0', []))} commenters, {len(out['fans']['subs'])} subscribers")


def audience(out):
    """Countries, cities, age and gender per account (audience.py). Never stops the deploy."""
    from . import audience as aud, breakout
    prev = []
    try:
        prev = (breakout.fetch_stats(PATH) or {}).get("audience") or []
        out["audience"] = aud.build(out, prev)
        print("Audience:", ", ".join(f"{r['c']}/{r['p']} {r.get('why') or 'ok'}" for r in out["audience"]) or "no logins")
    except Exception as e:  # noqa: BLE001
        out["audience"] = prev
        out.setdefault("notes", []).append(f"audience: {type(e).__name__}")


if __name__ == "__main__":
    out = stats.pull(write_tracker=False)   # the page build never rewrites data/videos
    out["planned"] = build_planned(out=out)
    out["tiktok"] = build_tiktok(out)
    add_costs(out)
    add_promoted(out)
    hold_last_good(out)
    add_scorecard(out)
    add_library(out)   # after hold_last_good: posts kept from the last good run get their video too
    top_comments(out)
    audience(out)
    history = breakouts(out)
    build(out, history)
    print(stats.summary(out)[-600:])
    for c, plats in out["channels"].items():  # newest posts per platform, for checking the dashboard from the log
        for pl, rows in plats.items():
            new = sorted(rows, key=lambda r: r.get("at") or "", reverse=True)[:3]
            print(f"{c}/{pl}: {len(rows)} posts; newest:",
                  "; ".join(f"{(r.get('at') or '')[:16]} {(r.get('title') or r.get('caption') or '')[:30]!r}" for r in new))
    if "--no-deploy" not in sys.argv:
        print("Deployed:", deploy(draft="--draft" in sys.argv), "-> /" + PATH + "/")
        if "--draft" not in sys.argv:
            from . import digest
            try:
                print("Daily summary:", digest.send_if_due())
            except (Exception, SystemExit) as e:  # noqa: BLE001  the next hourly run tries again
                print("Daily summary failed:", e, file=sys.stderr)
