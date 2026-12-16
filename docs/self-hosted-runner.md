# Stats on Milos's PC (self-hosted runner)

Why: the private repo's free GitHub Actions minutes (2,000 a month) ran out mid-December 2026.
`stats` used over half of them. A self-hosted runner runs jobs on Milos's Linux PC for free.

What runs where:

| Job | Where | Why |
| --- | --- | --- |
| stats (dashboard) | GitHub about every 4 h (Update button any time); a self-hosted runner, if ever added, hourly | heavy, not critical |
| post, watchdog, alerts, comments, runway, ingest, tests | GitHub only | must work when the PC is off |

The hourly Netlify tick (`netlify/functions/refresh.js`) decides: a run titled `stats (pc)` waits for the PC;
a run titled `stats (github)` uses minutes. While the PC is off, at most one `stats (pc)` run waits in the queue.

## Install (once, about 5 minutes)

1. Needs `python3` with venv: `sudo apt install python3-venv` (Debian/Ubuntu/Mint).
2. Open https://github.com/mordoss88/kanal-studio/settings/actions/runners/new, pick **Linux** / **x64**.
   Keep the page open: it shows a registration token valid for 1 hour.
3. In a terminal, run the page's **Download** commands, but in `~/Projects/actions-runner`:
   ```
   mkdir -p ~/Projects/actions-runner && cd ~/Projects/actions-runner
   # curl -o actions-runner-linux-x64-<ver>.tar.gz -L <url from the page>
   # tar xzf ./actions-runner-linux-x64-<ver>.tar.gz
   ```
4. Configure with the label `kanal` (the workflow looks for it):
   ```
   ./config.sh --url https://github.com/mordoss88/kanal-studio --token <TOKEN FROM THE PAGE> \
     --name milos-pc --labels kanal --unattended
   ```
5. Run it as a service so it starts with the PC:
   ```
   sudo ./svc.sh install $USER
   sudo ./svc.sh start
   sudo ./svc.sh status
   ```
6. Check: the runner shows **Idle** on https://github.com/mordoss88/kanal-studio/settings/actions/runners.
   Then Actions > stats > Run workflow > runner `pc`. It should finish green in ~1-2 minutes.

## Safety

- Only for this **private** repo. Never add a self-hosted runner to a public repo (anyone's PR could run code on the PC).
- The job writes tokens to `secrets/` in the runner's work folder and deletes them at the end of every run.
- Stop: `sudo ./svc.sh stop`. Remove: `sudo ./svc.sh uninstall && ./config.sh remove --token <removal token from the runners page>`.
