# box: one small backend for several projects

Runs scheduled jobs and a small web API for any project that is a git repo. It replaces GitHub Actions for work that
runs on a timer. One Python file ([box.py](box.py)), no packages to install, made for one cheap Linux server.

What a project gets:

- **Timer and jobs.** Listed in the project's `box.toml`. Each run gets a fresh checkout, a time limit and a log.
- **Secrets.** Kept on the server, given to jobs as env vars, hidden in logs.
- **Web API.** Start a job, read runs, store JSON values.
- **Alerts.** The `notify` command runs once when a job starts failing and once when it works again.

## Set up the server (once)

Ubuntu 24.04, or Debian 12/13. The same command installs updates later (`git -C kanal-studio pull` first):

```
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/mordoss88/kanal-studio
sudo bash kanal-studio/server/install.sh
```

It prints the web address. Without a domain that is `https://<ip-with-dashes>.sslip.io`; to use your own domain, point it at
the server and pass it: `sudo bash kanal-studio/server/install.sh api.example.com`.

## Add a project

1. Put a `box.toml` in the root of its repo:

   ```toml
   timezone = "Europe/Belgrade"
   notify = "bash alert.sh"        # optional; gets BOX_EVENT (failed/recovered), BOX_JOB, BOX_LOG_TAIL

   [jobs.report]
   cron = "0 9 * * 1-5"            # leave out for a job that only starts on request; a list of lines works too
   run = "python3 report.py"
   timeout = 10                    # minutes, default 15
   lock = "db"                     # optional: jobs with the same lock never run at the same time
   inputs = ["day"]                # optional: allowed inputs, seen by the job as INPUT_DAY
   ```

2. On the server:

   ```
   sudo box add myproject https://github.com/me/myproject
   sudo box secret myproject GH_TOKEN      # only for a private repo, or jobs that push
   sudo box secret myproject API_KEY       # paste, Enter, Ctrl+D
   ```

Jobs also see `BOX_DATA` (a folder that stays between runs), `BOX_TMP` (deleted after the run), `BOX_CAUSE` (timer/api) and `BOX_RUN_ID`.

## Daily use

`sudo box jobs`, `sudo box runs`, `sudo box log 12`, `sudo box run myproject report day=monday`.

Web API, with `Authorization: Bearer <sudo box token myproject>`:

| Call | Does |
|---|---|
| `POST /myproject/jobs/report/run` body `{"inputs": {"day": "monday"}}` | starts a job, returns its run id |
| `GET /myproject/runs?job=report`, `/runs/12`, `/runs/12/log` | last runs, one run, its log |
| `PUT` / `GET` / `DELETE /myproject/data/<key>` | stores, reads, removes a JSON value (up to 1 MB) |
| `GET /myproject/data?prefix=a/` | lists keys |
| `GET /health` (no token) | 200 when the timer runs and every project loads, else 503 |

Keep the token on a server (a Netlify function, for example), never in a web page.

## Good to know

- All projects share one Linux user, so add only repos you control.
- A restart waits for running jobs. Slots missed by up to 10 minutes run once afterwards.
- The database is copied daily to `/srv/box/backups` (7 days), on the same server. The provider's backup covers losing the server.
- Logs and run history are kept for 30 days.

## Kanal Studio on it

[box.toml](../box.toml) and [jobs/](jobs) mirror `.github/workflows`. **Everything is a dry run until the server secret
`KANAL_LIVE` is `1`**, so it can run next to GitHub: no posts, pushes or deploys, and TikTok logins are left alone.

Secrets: `TOKENS_JSON`, `NETLIFY_AUTH_TOKEN`, `GH_TOKEN` (fine-grained, this repo only, Contents and Issues read/write).

Going live, in this order (not done yet):

1. Compare a few days of dry runs (`sudo box runs kanal`) with what GitHub posted.
2. Point the dashboard's Netlify functions (Update, Post it, TikTok login) and timers at the server.
3. Disable post, stats, ingest, comments, runway, trends, ideas and weekly-picks on GitHub's Actions page. Two live posters
   could post the same video twice, so this comes before step 5. `watchdog` and `tests` stay on GitHub.
4. Move the TikTok logins to `/srv/box/projects/kanal/data/tiktok.json`. They must never be used from two places.
5. `sudo box secret kanal KANAL_LIVE`, value `1`.
