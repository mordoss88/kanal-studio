# Kanal Studio: hand-off for the new project (2026-12-05)

## 1. Paste into the new project's description / instructions

```
Project: Kanal Studio (repo mordoss88/kanal-studio, private). Owner: Milos (Belgrade, Europe/Belgrade time).

What it is: Python tool ("autopilot") that posts finished short videos and pulls stats for Milos's
social channels through official APIs only, plus a token-free stats dashboard. It may become a
product later (Balkan-language short-video studio). Video production itself (scripts, images, voice,
renders) stays in the separate "Video generation" project.

Channels (key in channels.json -> platforms):
- istorija = "Istorija bez filtera" (FB page 1478540475350326, IG @istorijabezfiltera,
  YouTube "Istorija bez filtera TV" @istorijabezfiltera, TikTok @istorijabezfiltera)
- lovelies = "Kiki Tells" (FB page 1491062974088781, IG @dramalovelies, YouTube @kikitellsdrama,
  TikTok @lovelies.drama). Also covers tracker profile "kiki".
- poljoprivreda = "Zanimljiva poljoprivreda" (FB page 1211224129031170, IG @zanimljivapoljoprivreda),
  FB + IG only.
- kombend = Koma Trans Bend: stays MANUAL, never automated.

Platform facts:
- Meta: app "Autopilot" (id 1879960539826657), permanent page tokens (comments read/reply/hide,
  insights). IG can't be scheduled via API (a scheduled run posts it at the slot); FB schedules
  natively. Meta API can't add music-library sounds.
- YouTube: Google Cloud project "Autopilot Uploader" (Milos's main account, in production), full
  youtube scope; native publishAt scheduling works; playlists auto-filled (playlists.json).
- TikTok: sandbox app, inbox (upload) mode only; Milos finishes posts in the phone app with a
  trending sound. No audit (TikTok rejects personal tools). TikTok stats need video.list scope.
- Netlify site autopilot-istorija.netlify.app (TikTok privacy/terms/callback pages + dashboard at
  /stats-x7k2/). FREE PLAN = 300 credits/month, 15 per production deploy (~20 deploys/month):
  never deploy on a timer or on every push. Planned fix: hourly stats JSON to a GitHub Gist,
  page reads it, Netlify only on design changes (needs GIST_TOKEN secret).

Rules:
- Official APIs only; no browser posting by Claude (token cost); no paid schedulers; no upload bots.
- Never hide/delete comments without Milos's OK; never reply to political/side-picking comments.
- Secrets never in git. Repo Actions secrets: TOKENS_JSON (= secrets/tokens.json), NETLIFY_AUTH_TOKEN.
- Keep tokens cheap: Sonnet for routine work; batch changes.
- Dashboard style: neumorphic dark with Spotify-Wrapped lime/pastel gradients; retro 90s gray light
  theme with palette #ffcdb2 #ffb4a2 #e5989b #b5838d #6d6875; clear grids, roomy, responsive.

Open work: Gist-based hourly stats; TikTok stats; one-tap refresh from the page; code-health pass
(tests beyond offline flows, lint/type check, fold yt_one.py / yt_drama.py / fb_photo.py into the
package); move tracker.json + posting runs into the repo so it no longer depends on the Video
generation project folder.
```

## 2. Where things live now and where they go

| Thing | Now | New project |
|---|---|---|
| Code | `/mnt/project-files/tools/autopilot/` (Video generation) and repo `mordoss88/kanal-studio` | Repo is the source of truth. Attach it to the new project. |
| Not yet in repo | `fb_photo.py`, `photo_posts.json`, latest `material.json` (only in the project-folder copy) | Copy into the repo (I can push them). |
| Secrets | `tools/autopilot/secrets/tokens.json` (+ `.bak` copies in `secrets/` and `state/`) | Already in GitHub as `TOKENS_JSON`. New Claude sessions need the file too: copy it into the new project's files, never into git. |
| State | `state/comments_seen.json`, `runs.log` | Copy with the code to wherever posting runs. |
| Video data the tool reads | `tracker/tracker.json`, `dramas/kampala-hearts/manifest.json`, `ready/<channel>/*.mp4`, `ready/*/raspored.md`, `shorts/srpska-istorija/BATCH-*.md` | STAY in Video generation. The tool needs them to post and to build the Planned tab. |
| Netlify site source | `tools/autopilot/site/` (in repo) | Repo. |
| Dashboard | https://autopilot-istorija.netlify.app/stats-x7k2/ | Same URL. |
| Plan doc | https://claude.ai/artifact/KnHHLrJoNJywJ8xK6Mw5MJ | Link from the new project. |

## 3. Important: what must NOT move yet

These scheduled tasks live in Video generation and run `cd /mnt/project-files/tools/autopilot && python3 -m autopilot ...`. Each project has its own files folder, so if the folder moves or is deleted, they break:

- Daily Meta comment check, 19:47 (`autopilot comments`)
- Low schedule reminder, 08:47 (`autopilot runway`)
- One-shot Instagram posts: Lažni kralj Dec 6, Sveti Sava Dec 7, Žozefina Bejker Dec 8, Kokoške Dec 8, Udaja za Kineza Dec 9, Pčele Dec 9, Viljuške Dec 10, Pšenica Dec 10, Kit Dec 11, Krompir Dec 11, Ajnštajn Dec 12, Iriška kuga Dec 13
- Africa daily (currently stopped) posts through `autopilot post`

So: develop the code in the new project via the repo, but keep `tools/autopilot` in Video generation as the running copy until posting moves to GitHub Actions (or the scheduled tasks are recreated in Kanal Studio with access to the video files). After each repo change, the running copy needs updating.

## 4. Memory notes to carry over (Video generation project memory)

`kanal-studio.md`, `automation-tool.md`, `tiktok-autopilot.md`, `runway-check.md`, `youtube-accounts.md`, `instagram-accounts.md`, `meta-followers-baseline.md`, `channel-tracker.md`, `api-spend.md`. Paste the relevant parts into the new project's memory or instructions; section 1 above already condenses them.
