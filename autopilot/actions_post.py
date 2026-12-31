"""What post.yml runs: the scheduler pass, a job summary, and a red run on errors.

  python3 -m autopilot.actions_post [--live] [--video ID] [--now ID]

Without --live everything is a dry run. --video ID dry-runs that one video
(any runner), to check logins, caption and media before handing it to Actions.
"""
import argparse
import json
import os
import sys

from . import cli

BAD = {"error", "not-set-up"}


def summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def tiktok_inbox_issue(entry):
    """Ping Milos on his phone: a TikTok upload is waiting in the inbox (caption ready to copy)."""
    from . import alerts
    msg = entry["POST_THIS_TO_MILOS_IN_CHAT"]
    head, _, caption = msg.partition("\n\n")
    body = (f"{head}\n\nCaption to paste:\n\n```\n{caption.strip()}\n```\n\n"
            "Close this issue once it is posted.")
    # the title is the email subject: the video's name, not its id (Milos 2026-12-31)
    name = " ".join(head.split("\n")[0].removeprefix("TikTok inbox:").split()) or entry["video"]
    try:
        alerts.report("tiktok-inbox", f"TikTok inbox: {name[:200]}", body, True)
    except BaseException as e:  # noqa: BLE001  a failed ping must not hide the post result
        print(f"tiktok inbox issue failed: {e}", file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--video")
    ap.add_argument("--tiktok", metavar="VIDEO", help="send just this video to the TikTok inbox now (any runner), live")
    ap.add_argument("--early", action="store_true", help="TikTok inbox sends ~75 min before the slot (cli.tiktok_early)")
    ap.add_argument("--now", metavar="VIDEO", help="dashboard Post it: post this queued video now, not at its slot "
                                                   "(live only with --live)")
    a = ap.parse_args(argv)
    if a.now:
        d = cli.post_now(a.now, dry_run=not a.live)
        print(json.dumps(d, ensure_ascii=False, indent=2))
        if a.live and d.get("POST_THIS_TO_MILOS_IN_CHAT"):
            tiktok_inbox_issue(d)
        bad = [p for p, s in d["results"].items() if s in BAD]
        summary([f"## Post it: {a.now} (" + ("LIVE" if a.live else "dry run") + ")", "",
                 *[f"- {p}: {s}" for p, s in d["results"].items()]])
        if bad:
            sys.exit(f"Post it problems: {a.now} " + ", ".join(bad))
        return
    if a.tiktok:
        res = cli.post(a.tiktok, only={"tiktok"}, dry_run=False)
        tk = res["results"].get("tiktok", {})
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
        if tk.get("chat_message") and tk.get("status") == "in-inbox-needs-tap":
            tiktok_inbox_issue({"video": a.tiktok, "POST_THIS_TO_MILOS_IN_CHAT": tk["chat_message"]})
        summary([f"## TikTok inbox: {a.tiktok}", "", f"{tk.get('status')} {tk.get('error') or ''}"])
        if tk.get("status") in BAD:
            sys.exit(f"TikTok problem: {a.tiktok}")
        return
    if a.early:
        done = cli.tiktok_early(dry_run=not a.live)
        print(json.dumps(done, ensure_ascii=False, indent=2))
        lines = ["## autopilot TikTok early (" + ("LIVE" if a.live else "dry run") + ")", ""]
        bad = []
        for d in done:
            if a.live and d.get("POST_THIS_TO_MILOS_IN_CHAT"):
                tiktok_inbox_issue(d)
            lines.append(f"- **{d['video']}** ({d['slot']}): tiktok {d['tiktok']} {d.get('error') or ''}")
            if d["tiktok"] in BAD or d.get("error"):
                bad.append(d["video"])
        summary(lines)
        if bad:
            sys.exit(f"TikTok early problems: {', '.join(bad)}")
        return
    mode = "LIVE" if a.live and not a.video else "dry run"
    lines = [f"## autopilot post ({mode})", ""]
    bad = []
    if a.video:
        os.environ.pop("AUTOPILOT_RUNNER", None)
        res = cli.post(a.video, dry_run=True)
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
        lines.append(f"**{a.video}** slot {res['slot']}")
        for p, r in res["results"].items():
            lines.append(f"- {p}: {r['status']} {r.get('error') or r.get('reason') or r.get('media') or ''}")
            if r["status"] in BAD:
                bad.append(f"{a.video}/{p}")
    else:
        due = cli.due()
        lines.append(f"Due now (runner={os.environ.get('AUTOPILOT_RUNNER') or 'any'}, "
                     f"skipping {os.environ.get('AUTOPILOT_SKIP') or 'nothing'}): {len(due)}")
        done = cli.run(dry_run=not a.live)
        print(json.dumps({"due": due, "done": done}, ensure_ascii=False, indent=2))
        for d in done:
            if a.live and d.get("POST_THIS_TO_MILOS_IN_CHAT"):
                tiktok_inbox_issue(d)
            lines.append(f"- **{d['video']}** ({d['slot']}): " + ", ".join(f"{p} {s}" for p, s in d["results"].items()))
            bad += [f"{d['video']}/{p}" for p, s in d["results"].items() if s in BAD]
    if bad:
        lines += ["", "**Problems:** " + ", ".join(bad)]
    summary(lines)
    if bad:
        sys.exit(f"posting problems: {', '.join(bad)}")


if __name__ == "__main__":
    main()
