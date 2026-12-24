"""TikTok logins for GitHub Actions, kept in their own repo secret TIKTOK_TOKENS.

TikTok can hand out a new refresh token on every refresh, so whatever a workflow
used must be written back, or the next run starts from a dead token. Workflows:

  python3 -m autopilot.tiktok_tokens merge   # after "Write tokens": put TIKTOK_TOKENS into secrets/tokens.json
  python3 -m autopilot.tiktok_tokens save    # at the end: write changed TikTok logins back to the secret
  python3 -m autopilot.tiktok_tokens auth --channel istorija --code CODE   # tiktok-auth.yml
  python3 -m autopilot.tiktok_tokens forget --channel kombend   # tiktok-auth.yml with code "forget"

TIKTOK_TOKENS is JSON: {"tiktok:istorija": {...}, "tiktok:lovelies": {...}}. Any
tiktok:* entry in TOKENS_JSON is dropped in Actions, so Actions never refreshes a
login that another runner also uses. `save` needs GH_TOKEN with Secrets read/write
on this repo (secret TIKTOK_SECRETS_PAT); it runs `gh secret set`, which encrypts.
`auth` refuses a TikTok account that is already saved for another channel, and refuses to
replace a channel's login with a different account unless --force is given or the saved
one was such a duplicate (open_id checks), so a stray code can't swap the account.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

from . import store

SECRET = "TIKTOK_TOKENS"
SNAP = store.SECRETS.parent / ".tiktok_before"


def _tiktok(accounts):
    return {k: v for k, v in (accounts or {}).items() if k.startswith("tiktok:")}


def _digest(d):
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


def merge(raw=None):
    raw = os.environ.get(SECRET, "") if raw is None else raw
    incoming = _tiktok(json.loads(raw)) if raw.strip() else {}
    s = store.secrets()
    acc = {k: v for k, v in s.get("accounts", {}).items() if not k.startswith("tiktok:")}
    acc.update(incoming)
    s["accounts"] = acc
    store.SECRETS.parent.mkdir(parents=True, exist_ok=True)
    store.save_json(store.SECRETS, s)
    os.chmod(store.SECRETS, 0o600)
    SNAP.write_text(_digest(incoming))
    return sorted(incoming)


def changed():
    now = _tiktok(store.secrets().get("accounts"))
    before = SNAP.read_text().strip() if SNAP.exists() else ""
    return now, _digest(now) != before


def save(dry_run=False):
    now, diff = changed()
    if not diff:
        return {"saved": False, "reason": "no TikTok login changed"}
    path = os.environ.get("TIKTOK_TOKENS_FILE")   # own server (server/jobs): a private file instead of the GitHub secret
    if path and not dry_run:
        tmp = f"{path}.new"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(now, f)
        os.replace(tmp, path)
        SNAP.write_text(_digest(now))
        return {"saved": True, "channels": sorted(now)}
    if dry_run or not os.environ.get("GITHUB_REPOSITORY"):
        return {"saved": False, "reason": "dry run", "channels": sorted(now)}
    r = subprocess.run(["gh", "secret", "set", SECRET, "--repo", os.environ["GITHUB_REPOSITORY"]],
                       input=json.dumps(now), capture_output=True, text=True, check=False)
    if r.returncode:
        raise SystemExit(f"Could not save {SECRET} (is TIKTOK_SECRETS_PAT set, Secrets read/write?): "
                         f"{r.stderr.strip()}")
    SNAP.write_text(_digest(now))
    return {"saved": True, "channels": sorted(now)}


def auth(channel, code, force=False):
    from .publishers import tiktok
    if channel not in store.channels() or "tiktok" not in store.channels()[channel].get("platforms", []):
        raise SystemExit(f"'{channel}' is not a channel with TikTok in channels.json")
    t = tiktok.exchange_code(code)
    oid = t.get("open_id")
    others = {k.split(":", 1)[1]: v.get("open_id") for k, v in _tiktok(store.secrets().get("accounts")).items()
              if k != f"tiktok:{channel}"}
    taken = [c for c, o in others.items() if o and o == oid]
    if taken and not force:   # Dec 8: three links opened in one Chrome profile saved one account three times
        raise SystemExit(f"This TikTok account is already saved for '{taken[0]}'. Open the '{channel}' link in the "
                         f"Chrome profile that is logged in to the '{channel}' TikTok account.")
    prev = store.account(f"tiktok:{channel}")
    prev_oid = (prev or {}).get("open_id")
    duplicate = prev_oid and prev_oid in others.values()   # the saved one was that same mix-up: fine to replace
    if prev_oid and prev_oid != oid and not duplicate and not force:
        raise SystemExit(f"This login is a different TikTok account than the one saved for '{channel}'. "
                         "Not replacing it (run with force to replace).")
    store.save_account(f"tiktok:{channel}", tiktok._keep(t))
    return {"channel": channel, "open_id": t.get("open_id"), "scope": t.get("scope")}


def forget(channel):
    """Drop a channel's TikTok login (e.g. one saved with the wrong account) so it can log in again."""
    s = store.secrets()
    gone = s.get("accounts", {}).pop(f"tiktok:{channel}", None)
    store.save_json(store.SECRETS, s)
    return {"channel": channel, "removed": bool(gone)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("merge")
    s = sub.add_parser("save")
    s.add_argument("--dry-run", action="store_true")
    a = sub.add_parser("auth")
    a.add_argument("--channel", required=True)
    a.add_argument("--code", required=True)
    a.add_argument("--force", action="store_true")
    f = sub.add_parser("forget")
    f.add_argument("--channel", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "merge":
        out = {"tiktok_logins": merge()}
    elif args.cmd == "save":
        out = save(args.dry_run)
    elif args.cmd == "forget":
        out = forget(args.channel)
    else:
        out = auth(args.channel, args.code, args.force)
    print(json.dumps(out))


if __name__ == "__main__":
    sys.exit(main())
