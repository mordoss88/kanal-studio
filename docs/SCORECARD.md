# Scorecard: what works, best bets, and how good the guesses are

Milos 2027-01-01: "we need a system to prioritize most likely better videos sooner ... keep improving that
skill based on views and track that progress, along with what is successful and what is not, based on
themes, ideas, video style etc."

- Code: `autopilot/scorecard.py` (pure Python, reads the public stats.json + history.json).
- Runs: `.github/workflows/scorecard.yml`, daily 08:15 Belgrade, commits `data/scorecard/`.
- Shown: dashboard tab "🎯 What works" (publish_stats `add_scorecard` puts report.json into stats.json).

## Files
- `data/scorecard/report.json` / `report.md`: what works per tag, planned videos ranked, accuracy.
- `data/scorecard/log.json`: the learning log. `videos[id]` = first score frozen before the video went
  live (`predicted_x`, `grade`, `tags`, `model`) and, 7 days after posting, `actual_x` / `actual_views_7d`.
  `weeks[YYYY-Www]` = rank agreement, what A/B picks vs C/D picks really got, share within 2x.

## The measure
Views at 7 days per post, divided by the median of the same channel + platform (last 90 days).
1.0x = normal. One video = geometric mean over its platforms; TikTok twins (ktt-) and FB copies count with
their source video.

## Tags
Four groups, guessed from id/title/series/length: theme, style, format, length (+ machines on Poljo).
Override on any video: `"score_tags": {"style": "cel-shade-3d", "format": "what-if"}` in data/videos/<id>.json.
New style or format? Add it to `guess_tags` or set `score_tags`, otherwise it is lumped in with an old one.

## Rules for video threads and the auto video maker
- Before picking the next video to make, look at the "What works" tab / report.json: prefer tags marked
  works, and avoid a weak tag unless it is a deliberate test (then say so).
- Experiments (Jugo Lab, the Sunday viral research run) go into data/videos with `score_tags` like every
  video, so they land in the same log: one log for everything.
- When the weekly rank agreement stays under ~0.3, improve `guess_tags` / features and bump MODEL_VERSION.

## Baseline (2027-01-01, backtest: learned only from older videos)
W50 0.30, W51 0.70, W52 -0.18 rank agreement (the royal-scandal surge and strong-claim farm tips beat
their guesses in W52).
