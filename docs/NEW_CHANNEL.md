# New channel: from idea to autopilot

No platform lets an app create a Facebook Page, Instagram account, YouTube channel or
TikTok account, so every new channel has **one short manual part (Milos, ~5 min per
platform)** and everything else is scripted. Claude runs the commands; Milos only does
the steps marked 👤.

## 1. Name and handles (Claude)

```
python3 -m autopilot channel handles <handle> [<other> ...]
```
Checks TikTok and YouTube. Convention: display name = brand ("Koma Trans"), handle =
brand + `tv` when the plain one is taken (`@komatranstv`, like Istorija bez filtera TV and
Zanimljiva poljoprivreda TV). Use the same handle everywhere (FB username, IG, YT, TikTok).

## 2. Config + branding (Claude)

```
python3 -m autopilot channel new <id> --name "<Exact Page name>" --handle <handle> \
    --platforms facebook,youtube[,instagram,tiktok] --slots 13:00,18:00
```
Writes the `channels.json` entry (FB page-name guard on). Branding goes to
`/mnt/project-files/channels/<slug>/branding/`: `avatar.jpg` 1080², `fb-cover.jpg`
1640×624, `yt-banner.jpg` 2560×1440 (text inside the centre 1546×423). Bio: one Serbian
line, what + for whom.

TikTok is in `platforms` only if videos should reach the TikTok inbox automatically
(Milos still finishes them in the app with a sound). Leave it out for hand-posted channels.

## 3. Accounts 👤 (Milos)

| Platform | Where | Steps |
|---|---|---|
| Facebook page | Chrome profile that made Poljo TV | facebook.com/pages/create → name, category *Video creator*, username = handle, photo + cover from branding |
| Instagram | phone app | new account → Professional → Creator → link to the FB page in Accounts Center |
| YouTube | signed in as the channel's Google account | youtube.com → avatar → Create a channel → name + handle, picture + banner |
| TikTok | phone app | sign up with email (Google sign-up is refused), set name, handle, bio, photo |

## 4. Logins (Milos clicks, Claude finishes)

```
python3 -m autopilot channel status <id>
```
prints, per platform, `linked` or the exact next step with the login link:

- **Facebook/Instagram**: Graph API Explorer → app *Autopilot* → Get Page Access Token →
  tick the page → Generate → Milos pastes the token → `auth meta <id> --user-token …`.
  Always name the channel: a bare `auth meta` relinks every channel.
- **YouTube**: Milos opens the link as the channel's Google account and pastes back the
  `http://localhost/?code=…` address → `auth youtube <id> --url '…'`.
- **TikTok**: Milos opens the link logged in as the account; the callback saves the login
  into the `TIKTOK_TOKENS` secret by itself (tiktok-auth.yml).

Then 👤 Milos updates the repo secret `TOKENS_JSON` with the new `secrets/tokens.json`
(Settings → Secrets → Actions), because sessions can't set secrets.

## 5. Queue and go live (Claude)

Queue videos as tracker entries with `profile: <id>`, `runner: actions`,
`autopilot: false`, a slot, and `python3 -m autopilot.handoff <video-id>`. Then:

```
python3 -m autopilot channel go-live <id> [--dry-run] [--only-linked]
```
turns autopilot on for the channel's future queued videos whose platforms are all linked
(`--only-linked` posts on the linked ones now and skips the rest).

## 6. Watch (Claude)

- First 2-3 posts: check each one has reach within ~3 h (FB `fb_reels_total_plays`,
  YT views) via `python3 -m autopilot stats`. A reel stuck under ~50 plays means a page
  or app problem (see the Dec 14 Autopilot-app lesson), not content.
- Add the channel to the runway check (`runway.py`) once it posts regularly.
- Add YouTube playlists for series in `playlists.json`.
