# 3D model backlog

Which machine models to get next for Poljoprivreda, in order (Milos 2026-12-22). Demand = `models_wanted` in
`data/ideas.json` on Dec 21 (comments and likes asking for the machine, weighted by format). Mod pages checked Dec 22.

| Order | Machine | Demand | Best source found | Author on the page | Permission |
| --- | --- | --- | --- | --- | --- |
| done | IMT 558 | 840 | [FS25, MediaFire](https://www.kingmods.net/en/fs25/mods/70222/imt-558), built Dec 22 in `shorts/imt558-fs25/` | AgroSyrmia (modDesc.xml) | credit |
| done | IMT 565 | 387 | [FS25 V1.0, Jun 2026](https://www.kingmods.net/en/fs25/mods/78794/imt-565), built Dec 22 in `shorts/imt565-fs25/` | DiamondModding/Baltich (modDesc.xml) | credit |
| done | IMT 577 | 424 | [FS25 V1.0, Aug 2026](https://www.kingmods.net/en/fs25/mods/81409/imt-577), built Dec 22 in `shorts/imt577-fs25/` | SPL_MODDING (modDesc.xml) | credit |
| next | IMT 5106 | 149 | not searched yet | | |

Rules (Milos 2026-12-22, replaces "ask the author first"): the mod authors' contacts are dead and they released the
mods free to download, so we use them without asking and credit the author (from modDesc.xml) on the end frame and in
the caption. Sketchfab, CGTrader and Free3D have no IMT models at all (checked Dec 13 and Dec 22), so FS mods stay the
source; for a machine with no mod, AI photo-to-3D (Trellis 2 on fal, ~$0.30) gives one fused mesh, fine for driving
shots but not for exploded views. If an author ever objects, take that video down. sharemods.com is behind Cloudflare for curl, but Claude in Chrome works: click "Create download link",
read the signed "Download" href and curl it in the cloud. When a model is built, add it to `MODELS` in `autopilot/ideas.py`.

## Message to a mod author (Serbian, optional, no longer required)

> Pozdrav! Ja sam Miloš sa stranice Zanimljiva poljoprivreda. Pravimo kratke 3D videe o domaćim traktorima i mašinama.
> Tvoj mod [IMT 565] je odlično urađen i pratioci baš traže taj traktor. Da li bih smeo da koristim model u videu
> (Facebook, Instagram, YouTube i TikTok), uz tvoje ime na kraju videa i u opisu? Stranica za sada ne zarađuje, ali
> planiramo sponzore, pa mi je važno da se slažeš i sa tim. Hvala!

## New pairs that need no new model

While these are missing, matchups can use models we already have: Ursus C-360 vs IMT 560, Ursus C-360 vs Rakovica 65,
Tomo Vinković 420 vs IMT 533 (small farm, not power).
