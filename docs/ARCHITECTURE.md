# Kanal Studio: GitHub-only backend (plan, 2026-12-05)

Milos chose "GitHub only": the repo is the database and the queue, GitHub Releases hold the videos,
GitHub Actions does all scheduled work. No new accounts, no Claude tokens for routine runs.

> **2026-12-16: one list.** `data/videos/<id>.json` is the only list of videos. tracker.json in the
> Video generation project is retired (never read or written), `autopilot.migrate` is gone, and
> `handoff.py <id> --from entry.json` is how a session adds or changes a video. Where the text below
> still says "tracker", read "data/videos".

## Who does what

| Side | Job |
|---|---|
| Video generation project (Claude sessions) | Makes videos. Hands over finished video + plan to Kanal Studio by `git push`. Reads stats back over HTTPS. |
| Kanal Studio repo + Actions | Stores tracker/queue, posts at slot times, pulls stats, checks comments, runway alert, dashboard data. |
| Milos | Approves, finishes TikTok inbox posts on his phone. |

## Data layout in the repo (`data/`, the "database")

- `data/videos/<id>.json` – one file per video (same fields as today's tracker entry: profile, title,
  caption, platforms, slot, status, publish results, stats). One file per video = no merge conflicts
  between threads.
- `data/channels.json`, `data/playlists.json`, `data/photo_posts.json` – config (moved from root).
- `data/state/` – comments_seen.json, runs log.
- The Planned tab and the TikTok-to-post list are built at each stats run (`publish_stats.build_planned`, `build_tiktok`); nothing is stored. "Waiting on TikTok" = sent to the TikTok inbox but not among the account's public posts, for up to 30 days.
- Live numbers (2026-12-17): Netlify function `live` (netlify/functions/live.js) reads views, likes, comments and followers straight from YouTube, Meta and TikTok on dashboard open, on ↻ and every 10 min (`live-tick`), and keeps them in Netlify Blobs (store `live`). The page lays them over the last full build (never lower than it). Logins reach it through blob `keys`, written by `autopilot/live_keys.py` at the end of each stats run (TikTok: access token only). YouTube live refreshes stop at 1,500 quota units a day. Planned, Top comments, breakouts and watch time still come from the full stats run.

## Handing over a video (the "API")

Claude sessions can `git push` but can't create Releases, so:

1. The Video generation session runs `handoff.py <id>`: it writes `data/videos/<id>.json` on `main`
   and pushes the mp4 (+ optional TikTok cut) to the orphan branch `media-inbox` as
   `inbox/<id>/<file>.mp4` (<100 MB per file, GitHub's limit).
2. Workflow `ingest.yml` (started by handoff's push of `data/videos/<id>.json` to `main`; a push to
   `media-inbox` itself can't start it, because GitHub reads a push workflow from the pushed branch
   and the orphan branch has no workflows) uploads each file as an asset of the Release
   `media-<id>` (private, free, 2 GB/file), writes the asset URL into `data/videos/<id>.json`,
   then force-resets `media-inbox` to empty so the repo stays small.
3. Posting reads the video from the Release asset.

Read-back: the Video generation project reads `stats.json` / per-video stats from the Gist (below)
or from `data/videos/<id>.json` via a raw GitHub URL with a read token.

## Scheduled work (Actions, private repo = 2,000 free minutes/month)

| Workflow | When | Cost |
|---|---|---|
| `post.yml` – `autopilot run` | Only at slot minutes: 11:01, 15:31, 18:01, 18:31, 19:01, 19:31 Belgrade (cron in UTC) | ~6 short runs/day |
| `stats.yml` – pull stats, write JSON to a Gist | Hourly | ~720 runs/month × <1 min |
| `comments.yml` – fetch new comments, like obvious ones, list the rest | Daily 19:47 | small |
| `runway.yml` – low-schedule/material alert | Daily 08:47 | small |
| Netlify dashboard deploy | With each hourly stats run (06:07-00:07 Belgrade) | Free: team is on the legacy Free plan (300 build minutes, 100 GB bandwidth, resets on the 1st); API zip deploys use no build minutes |

Alerts and "needs Milos" items: an Action opens/updates a GitHub issue (notifies his phone through the
GitHub app) – no Claude needed. Judgement calls (comment replies, fact checks) stay in a cheap
weekly or on-demand Claude run.

## Secrets needed

`TOKENS_JSON` (have), `NETLIFY_AUTH_TOKEN` (have), `GIST_TOKEN` (new, gist scope only).
TikTok refresh tokens rotate, so workflows write the new token back (decided 2026-12-07): TikTok
logins live in their own secret `TIKTOK_TOKENS`, saved with `gh secret set` using `TIKTOK_SECRETS_PAT`
(fine-grained, this repo, Secrets read/write). Access tokens are cached ~24 h, so most runs don't
refresh. Logins: link from `autopilot auth tiktok <channel>` → callback.html → Netlify function
`tiktok-auth` → `tiktok-auth.yml`. See `autopilot/tiktok_tokens.py`.

## Build status

- Step 1 done in code (2026-12-05): `autopilot/store.py` reads `data/videos/*.json` and the legacy
  tracker.json together (repo copy wins; writes go back where the video lives). Copy with
  `python3 -m autopilot.migrate --tracker <path to tracker.json>`.
- Step 3 in code: `.github/workflows/post.yml` + `autopilot/actions_post.py`. Only videos with
  `"runner": "actions"` are posted; scheduled runs stay dry until repo variable `AUTOPILOT_LIVE=true`;
  TikTok inbox uploads run in Actions once `TIKTOK_TOKENS` and `TIKTOK_SECRETS_PAT` exist. Videos come from their Release asset.
  Cutover per video: `handoff.py <id> --runner actions` in Video generation, stop that video's
  one-shot scheduled task, then (once) set `AUTOPILOT_LIVE=true`.
- Step 5 in code: `runway.yml` (08:47) and `comments.yml` (19:47) via `autopilot/alerts.py`. One
  open issue per label (`alert-runway`, `alert-comments`); comments are only listed, never acted on.
  Runway reads data/videos, so it is only as fresh as the last migrate/handoff.
- Step 2 done in code: `handoff.py` / `autopilot/handoff.py`, `autopilot/ingest.py`, `.github/workflows/ingest.yml`.

## Build order (weekend)

1. Move tracker entries to `data/videos/*.json` (script), keep tools reading both during transition.
2. `handoff.py` + `ingest.yml`; test with one small video.
3. `post.yml` at slot times; dry-run first, then replace the one-shot Claude scheduled tasks one by one.
4. Stats to Gist + dashboard reading it; Netlify deploys only on design change.
5. `runway.yml` + `comments.yml` with GitHub issue alerts.
6. Then retire `tools/autopilot` in the Video generation project.
