# Auto video maker

Milos, 2026-12-20: "we need to make you auto make videos based on analytics and comments".

Two halves:

1. **Idea queue (no Claude, free).** `.github/workflows/ideas.yml` runs `python -m autopilot.ideas --save`
   every morning at 08:30 Belgrade and commits `data/ideas.json`. It ranks ideas from the public dashboard
   file `stats.json` (views, retention, the most liked comments), `data/videos` (what was already made)
   and `data/trends.json`:
   - `matchup`: a comment asks for two machines against each other ("Može rakovica 60 protiv 55i8").
   - `kako_radi`: a comment asks about one machine.
   - `trend`: an ex-YU breakout from the daily trend scan.
   Weight = sum of (1 + likes) of the comments, times how that format did on Poljo in the last 30 days
   (median views of the format / median of all posts). Ideas whose machines have no 3D model yet
   (`MODELS` in ideas.py) score half and are listed in `models_wanted`.
2. **Maker (Claude, daily scheduled task).** Reads the queue, makes the top idea, hands it off. Settings
   in `data/auto_maker.json`.

## Settings: data/auto_maker.json

- `mode`: `"approve"` = the video is handed off with `"status": "ready"`, `"autopilot": false` and no slot
  (shows as "Made" in Kanal Studio); it posts only after Milos says OK in the thread (then set the slot,
  `"status": "scheduled"`, `"autopilot": true`, the same for the ktt- twin).
  `"veto"` = handed off queued into the next free slot at least `veto_hours` ahead; Milos can say stop.
- `per_run`: videos per run (start 1).
- `channel`, `slot`: where it goes (Poljo, 18:00 Belgrade, FB + IG + YouTube via Actions, TikTok inbox twin).
- `picks`: hand-picked videos, made in order before anything from the idea queue. Remove an entry once it is made.
- `paused`: true = the run only reports the queue and makes nothing.

## What one run does

1. Fresh clone of main. Read `data/auto_maker.json` and `data/ideas.json`. If `paused`, stop.
2. If `picks` in `data/auto_maker.json` is not empty, make the first one and remove it from the list (push the file with
   step 8). Its machines have a model in `MODELS`, or `reuse` says which finished English video to redo in Serbian. Instagram needs a machine reel every day (goal: 10k followers), so
   slot it on the first day without one. Otherwise pick the first idea with `"status": "new"` and `"ready": true`. If none is ready, or a
   needs-model idea scores more than 2x the best ready one, tell Milos which FS mod zip to drop in
   ~/Downloads (see docs/MODEL_BACKLOG.md) and make the best ready idea anyway if there is one.
   Don't make another IMT vs Rakovica episode while it is in `tired_series`: use a new pair or machine type.
   Milos 2026-12-24: when an idea doesn't need a specific tractor, use the one viewers like most (3D teardowns, FB+IG+YT
   views on Dec 24: Tomo Vinković ~912K, IMT 539 ~783K, Rakovica 65 ~411K, IMT 560 ~353K; re-check stats.json). Vary the
   drivers: a small set of recurring drivers, each tied to one tractor, not the same one on every machine (today only
   jungle_jim's model exists; new ones = CC BY Sketchfab characters, credited on the end frame, clothed on Poljo).
   Also test new models now and then (about one video in four): a tractor/machine from MODELS or docs/MODEL_BACKLOG.md
   that has no video yet, so new favourites can show up. These rules are for new videos only; finished ones stay as made.
3. Read project memory first: `imt-vs-rakovica.md`, `blender-kako-radi.md`, `guides/tractor-3d-realism.md`,
   and the skill `ex-yu-3d-kako-radi`. House rules that always apply: hook in the first 2 s, everything in
   the TikTok safe zone, real specs with sources ("simulacija po fabričkim podacima"), clothed drivers on
   Poljo, mod creators credited on the end frame, vehicle prices in EUR only, caption = specs + real price
   + a "koji je bolji?" question, at most 5 hashtags on TikTok, AI label on, delivered file 720p under 20 MB.
   FACTS (Milos 2026-12-26): check every on-screen and spoken claim against its source before rendering (years,
   names, specs, prices for the exact model). Something invented on purpose for fun is allowed only if the caption
   says it is a joke.
4. Voice: `python3 /mnt/project-files/tools/video/voice.py <video dir>`. It batches lines (2-4 of the 100 daily Gemini
   requests per video) and, when the daily quota is gone (Milos 2026-12-22), re-voices the whole script with ElevenLabs:
   the account's own credits first, then through fal.ai (~0.10 EUR per video). It stops with an error if a line is
   missing. Voice first thing in the run: other threads use the same quota. Don't copy an old per-project voice.py.
5. Script with Opus (or Fable), execution can go to Sonnet. One discipline per matchup video, 45-75 s.
6. Render (Blender in the cloud; keep long renders alive in ~9 min foreground waits, relaunch skipping
   existing frames). Save to `/mnt/project-files/ready/other/<slug>.mp4` + `-opis.txt`.
7. Hand off with `handoff.py <id> --from entry.json --runner actions` (profile poljoprivreda) plus the TikTok
   twin `ktt-<slug>` (profile kombend, autopilot_platforms ["tiktok"], tiktok "inbox"), one minute apart.
   Add `"auto_idea": "<idea id>"` to both entries.
8. `python -m autopilot.ideas --mark <idea id> made --video <id>` and push `data/ideas.json`.
9. Post in the thread: the file, the caption, why this idea (comments + likes), and the ask (approve mode)
   or the slot and how to stop it (veto mode).

## Checking that it works

`data/ideas.json` + `stats.json`: auto-made videos carry `auto_idea`, so their views can be compared with
hand-picked ones after two weeks.


## Scorecard (2027-01-01)
Before choosing among ideas, check data/scorecard/report.json (dashboard tab "What works"): prefer themes/styles/formats marked works, and put A/B-graded videos in the earlier slots. See docs/SCORECARD.md.
