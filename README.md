# autopilot

Posts one finished video from `tracker/tracker.json` to Instagram, Facebook, YouTube Shorts and TikTok with one command, through the official APIs only. Milestone 1 of the [automation plan](https://claude.ai/artifact/KnHHLrJoNJywJ8xK6Mw5MJ).

```
cd /mnt/project-files/tools/autopilot
python3 -m autopilot check                    # which channel has which login
python3 -m autopilot post ist-zubi --dry-run  # what would be sent, nothing posted
python3 -m autopilot post ist-zubi            # post now on every platform of the channel
python3 -m autopilot post ist-zubi --only instagram,facebook
python3 -m autopilot post ist-zubi --schedule # FB schedules natively at the tracker slot
python3 -m autopilot queue ist-zubi           # opt in to automatic posting at its slot (milestone 2)
python3 -m autopilot plan                     # next free slots for ready videos (dry)
python3 -m autopilot plan --apply             # write those slots into the tracker and queue them
python3 -m autopilot run [--dry-run]          # post every queued video whose slot has come
python3 -m autopilot due                      # queued videos whose slot has come
python3 -m autopilot playlists [--dry-run]     # create YouTube playlists + add uploads (playlists.json)
python3 -m autopilot seo suggest "imt traktor"   # real search phrases (free autocomplete), also: seo brief VIDEO "topic", seo check VIDEO --script script.json
python3 -m autopilot runway                   # days of scheduled posts left per profile/platform (daily alert under 3)
python3 -m unittest discover -s tests         # offline tests with faked APIs
```

Only `requests` is needed. Results (status, id, link) are written into the video's `publish` field in tracker.json. Running `post` again skips platforms already done (`--force` to repeat).

## What each platform does today

| Platform | API | Result |
| --- | --- | --- |
| Instagram | Graph API, Reels container, resumable upload, `is_ai_generated` | Public right away. No API scheduling, the scheduler posts at the slot |
| Facebook Page | `video_reels` start / rupload / finish, `is_ai_generated` | Public, or natively scheduled with `--schedule` |
| YouTube | Data API `videos.insert` resumable, `containsSyntheticMedia` | Insert is locked private until the Google API audit; post() then flips it public via videos.update (no Studio tap). Set `youtube.audited: true` in channels.json after approval |
| TikTok | Content Posting API, Upload (inbox) mode | Lands in the TikTok app inbox; Milos taps it, pastes the caption (printed as `caption_to_paste`), AI label on, Post. Max 5 pending per 24 h. Direct Post after TikTok's audit |

## Configuration

- `channels.json`: channel -> tracker profiles, platforms, Facebook Page name, YouTube category.
- App credentials, from env vars or `secrets/tokens.json` `apps`: `META_APP_ID`, `META_APP_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`.
- Per-channel logins in `secrets/tokens.json` `accounts` (git-ignored; TikTok rotates its refresh token on every use, so this must be writable).

## One-time logins

1. **Meta**: in Graph API Explorer pick our app, add `pages_show_list, pages_read_engagement, pages_manage_posts, instagram_basic, instagram_content_publish, business_management` (pages_manage_metadata is not available in the app, 2026-12-03), Generate Access Token, then `python3 -m autopilot auth meta --user-token <token>`. Page tokens made this way don't expire.
2. **YouTube**: `python3 -m autopilot auth youtube istorija` prints a URL; sign in as the channel's Google account; the browser ends on `http://localhost/?code=...` (page won't load, that's fine); `python3 -m autopilot auth youtube istorija --url '<that URL>'`.
3. **TikTok**: `auth tiktok istorija` prints the login link (scopes user.info.basic, user.info.stats, video.list, video.upload). After login, callback.html hands the code to the Netlify function `tiktok-auth`, which starts `tiktok-auth.yml` to save it in secret `TIKTOK_TOKENS` for Actions (`--url` still saves a local login). Stats (views, likes, comments, shares, followers) come from the Display API. There is no TikTok comments API for creator apps.

## Scheduler (milestone 2)

`run` is the whole scheduler: it posts queued videos whose slot (tracker `scheduled`, Belgrade time) has come, only on platforms still missing, logs to `runs.log`, and marks the video posted. Only videos with `"autopilot": true` (set by `queue` or `plan --apply`) are touched, so hand-scheduled posts are never doubled.

Since 2026-12-09 the scheduler is GitHub Actions (`post.yml`), started every 15 minutes around the slot times by the Netlify function `post-tick` (GitHub's own cron drops most runs). It posts videos marked `"runner": "actions"` from their Release media. Guards around it: `python3 -m autopilot.handoff --verify` (queued copy still equals the file in project files; run it after any re-render), `watchdog.yml` (issue when a post is 45+ minutes overdue, weekly login check), and `python3 -m autopilot.reconcile` (marks long-past scheduled videos posted). The copy in `/mnt/project-files/tools/autopilot` is refreshed from main with `python3 tools/sync_running_copy.py --apply`; never edit code there.

Slot times per channel are in `channels.json` `slots`.

## Not yet

- Drama episodes live in `dramas/kampala-hearts/manifest.json`, not tracker videos; `post` reads tracker videos only.
- Scheduler run every 15 min (milestone 2), stats pull (milestone 4).

## YouTube playlists (2026-12-02)

`playlists.json` lists the playlists per channel (Istorija: Kraljevi i skandali, Zločini i misterije, Čudna medicina i običaji, Stari Beograd; Kiki Tells: Kampala Hearts – all episodes). A video goes to the playlists named for its YouTube id under `videos`, else by keywords in its title/description. Every `youtube.post()` adds the new upload right away and `run` syncs all uploads, so hand uploads get sorted too. Needs the `youtube` OAuth scope (added 2026-12-02; re-run `auth youtube <channel>` if a token predates it). Facebook playlists: the Graph API refuses `video_lists` creation for our app ("Application does not have the capability"), so FB playlists are made by hand.

## Drama episode links (2026-12-03)

`python3 -m autopilot links [--dry-run]` writes a link block into every Kampala Hearts caption: Part 1, previous episode, next episode (once posted) and, on YouTube, the all-episodes playlist. Facebook and YouTube only (Instagram links aren't clickable, TikTok has no caption-edit API). It finds post ids from manifest `youtube.id` / `facebook_id`, or by matching "Kampala Hearts ... <episode title>" in the first caption line (season 2 posts must say "S2", e.g. "Kampala Hearts • S2 Part 1: Next Door"). `run` calls it after every scheduler pass, so new episodes get linked and older ones get their "next episode" link automatically. Safe to repeat: the block is replaced, not duplicated.

## Africa daily hype video (2026-12-03)

`shorts/africa-daily/tools/daily.py post <date>` posts tracker video `kiki-daily-<date>` with `post --only instagram,facebook,youtube,tiktok` (Kiki Tells + LoveLies inbox). For that, channel `lovelies` now covers tracker profile `kiki` and lists all four platforms. Daily procedure: `shorts/africa-daily/RUNBOOK.md`; scheduled task fires 16:56 Belgrade, posts at 18:00 Belgrade unless Milos vetoes.

## Token-free stats page
`python3 -m autopilot.publish_stats` pulls FB/IG/YouTube stats (+ followers) for every channel in tokens.json, builds a static page and deploys it to the Netlify site at /stats-x7k2/. `.github/workflows/stats.yml` runs it every 3 h with no Claude. Needs repo secrets TOKENS_JSON (whole secrets/tokens.json) and NETLIFY_AUTH_TOKEN. Use --no-deploy to just build into build/.

## Facebook photo posts (2026-12-04)

`photo_posts.json` lists photo posts (episode reminders, stills with a question). `python3 fb_photo.py [--dry-run]` schedules every `planned` entry natively on the Page (`/photos` with `scheduled_publish_time`), at no cost. Stills come from the drama `episodes/epNN/shots/`. Instagram photo posting is possible via API but can't be scheduled, so it isn't done. They show up in `runway` through Graph `scheduled_posts`.

## Repo database and video hand-over (2026-12-05, docs/ARCHITECTURE.md steps 1-2)

**One list of videos (2026-12-16).** Every video lives in `data/videos/<id>.json` in this repo and
nowhere else: status, slot, caption, sound, what was posted where. The old `tracker/tracker.json` in the
Video generation project files is retired; nothing reads or writes it. Profile and drama-series
descriptions are in `data/tracker_extra.json`. The dashboard's Planned tab (Waiting on TikTok / TikTok to post / Next up /
No date yet) is built from these files plus the platforms' live data at every stats run.

- New video or changed fields: write the entry to a small JSON file and run
  `python3 handoff.py <video-id> --from entry.json [--runner actions]`. Results the robot wrote
  (publish, stats, media, runner, posted) are never wiped by `--from`.
- TikTok per video: `"tiktok": "inbox"` (robot uploads to the TikTok inbox ~1 h before the slot),
  `"hand"` (Milos posts the file himself; `"tiktok_account": "<channel>"` when it goes to another
  channel's TikTok) or `"no"`. Without the field: inbox for channels that have TikTok, unless
  `autopilot_platforms` leaves TikTok out. `"sound": "Artist – Song"` shows on the TikTok list.
- From a session without a clone (scheduled Claude tasks): `bash tools/fresh.sh runway` runs a
  read-only command from a fresh checkout with the tokens kept in project files.
- Hand a finished video over (from a clone of this repo in the Video generation project):
  `python3 handoff.py <video-id>` (`--dry-run` checks files first). It pushes the mp4 (+ TikTok cut)
  to the orphan branch `media-inbox` and `data/videos/<id>.json` (media.status `pending`) to `main`.
  Files must be under 100 MB.
- `.github/workflows/ingest.yml` then uploads the files to the private Release `media-<id>`, writes
  the asset ids into the json (media.status `ready`) and empties `media-inbox`. It uses only
  `GITHUB_TOKEN`. Run it by hand from the Actions tab with "dry run" to see what it would move.
- Tests: `python3 -m unittest discover -s tests` (offline; the hand-over test uses local git repos).

## Posting from GitHub Actions (step 3)

`.github/workflows/post.yml` runs `python -m autopilot.actions_post` a minute after each slot
(08:00, 11:00, 15:30, 18:00, 19:00, 19:30, 20:00 Belgrade) plus a catch-up run 15 minutes later.

- It only posts videos marked `"runner": "actions"` (`handoff.py <id> --runner actions`, or
  `python3 -m autopilot queue <id> --runner actions`). Everything else stays with the old runner.
- Scheduled runs are dry runs until the repo variable `AUTOPILOT_LIVE` is `true`
  (Settings → Secrets and variables → Actions → Variables).
- Run it by hand from the Actions tab: "dry run" (default) or a single `video` id for a dry run of that
  video (checks logins, caption and whether its file is in a Release).
- TikTok: inbox upload at the slot when secrets `TIKTOK_TOKENS` and `TIKTOK_SECRETS_PAT` exist (else skipped);
  each upload opens or comments a `tiktok-inbox` issue with the caption. Results and `data/state/runs.log` are committed back to `main`.
- Cron is in UTC for CET; on 2027-03-28 (CEST) move every hour one earlier.

## Daily checks as GitHub issues (step 5)

- `runway.yml`, 08:47 Belgrade: `python -m autopilot.alerts runway` writes low schedule or material into the
  issue labelled `alert-runway`.
- `comments.yml`, 19:47 Belgrade: `python -m autopilot.alerts comments` lists new Facebook/Instagram
  comments in the issue labelled `alert-comments` and commits the seen list to `data/state/`.
  Nothing is liked, answered or hidden automatically.
- **Emails (2026-12-28).** Runway, comments, breakouts, trends and weekly picks only edit their issue's text,
  which sends no email. `autopilot/digest.py` puts what is new into one comment a day on the issue labelled
  `daily-summary`, from the first stats run after 08:00 Belgrade. TikTok inbox, failed or overdue posts and
  dead logins still email at once. Preview: `python -m autopilot.digest`.
- Locally, without `GITHUB_REPOSITORY`, the text is printed instead.

## Breakout alerts (2026-12-09)

`autopilot/breakout.py` runs inside every stats run. A live post up to 7 days old is compared only with the last 20 posts of the **same account on the same platform**: views at the same age (from `history.json`, which is deployed next to `stats.json` and read back next run), or, while that history is still thin, their median lifetime views. 🔥 breakout = 2x usual (1.5x the lifetime median), 🚀 viral = 5x, 💜 loved = likes+comments+shares per view at 2x usual. Each level is recorded once per post in the GitHub issue labelled `alert-breakout` and emailed in the daily summary; the dashboard shows the badge and has a "Doing better than usual" sort. Tune with env `BREAKOUT_X`, `BREAKOUT_VIRAL_X`, `BREAKOUT_MIN_VIEWS` (default 100).

## Top fans (2026-12-25)

Dashboard tab "Top fans" (`autopilot/fans.py`): people with 2+ comments (Instagram, YouTube, and Facebook when it gives a
name) and the newest YouTube subscribers whose subscriptions are public. No official API tells who liked a post, or who
follows on Facebook, Instagram or TikTok. Every commenter's name sits only in the site's private Netlify Blobs
(store `live`, key `fans`), never in git; `stats.json` gets just the lists the page shows.

## Audience (2026-12-29)

Dashboard tab "Audience" (`autopilot/audience.py`): top countries, cities, age and gender per account, in percent.
Instagram and Facebook describe followers (100+ needed; Facebook's API has no age or gender), YouTube describes viewers of the
last 90 days and needs the YouTube Analytics API switched on in the Google Cloud project. TikTok gives none of it to our
login. Read again every 12 h; when an API refuses, the last good lists stay and the tab says why.

## Watch videos (2026-12-31)

Every card has ▶ Watch, and the dashboard tab "Watch videos" (`#watch`, `publish_stats.build_library`) lists every made video:
No account yet / Not posted yet / Posted / Dropped. Our own file plays when it was handed over (Netlify function `video` ->
Release asset, no views counted); a post without a file plays in the platform's own player.

To show a test or a video that has no account yet, hand it over with profile `none`. No caption is needed and it can never be
queued for posting: `{"profile": "none", "title": "...", "file": "path/in/project/files.mp4"}`, then
`python3 handoff.py <video-id> --from entry.json`. The repo is public, so its Release file is public too.
