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
- `paused`: true = the run only reports the queue and makes nothing.

## What one run does

1. Fresh clone of main. Read `data/auto_maker.json` and `data/ideas.json`. If `paused`, stop.
2. Pick the first idea with `"status": "new"` and `"ready": true`. If none is ready, or a
   needs-model idea scores more than 2x the best ready one, tell Milos which FS mod zip to drop in
   ~/Downloads (top of `models_wanted`) and make the best ready idea anyway if there is one.
3. Read project memory first: `imt-vs-rakovica.md`, `blender-kako-radi.md`, `guides/tractor-3d-realism.md`,
   and the skill `ex-yu-3d-kako-radi`. House rules that always apply: hook in the first 2 s, everything in
   the TikTok safe zone, real specs with sources ("simulacija po fabričkim podacima"), clothed drivers on
   Poljo, mod creators credited on the end frame, vehicle prices in EUR only, caption = specs + real price
   + a "koji je bolji?" question, at most 5 hashtags on TikTok, AI label on, delivered file 720p under 20 MB.
4. Voice: Gemini first. If its daily quota is used up (HTTP 429, GenerateRequestsPerDay), switch to ElevenLabs
   (Milos 2026-12-22); if the free ElevenLabs credits are out too, use ElevenLabs through fal.ai (~0.10 EUR per video).
   Never ship a video with missing voice lines. Voice first thing in the run: other threads use the same quota.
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
