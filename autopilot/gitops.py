"""Small git helpers that build commits without touching the working tree."""
import os
import subprocess
import tempfile

INBOX = "media-inbox"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(repo, *args, env=None, check=True, input=None):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       env={**os.environ, **(env or {})}, input=input, check=False)
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip() if r.returncode == 0 else None


def fetch_inbox(repo, remote="origin"):
    """Return the remote media-inbox tip sha, or None if the branch doesn't exist."""
    r = git(repo, "fetch", "--depth=1", remote, f"+refs/heads/{INBOX}:refs/remotes/{remote}/{INBOX}", check=False)
    if r is None:
        return None
    return git(repo, "rev-parse", f"refs/remotes/{remote}/{INBOX}", check=False)


def inbox_files(repo, tip):
    """{id: [path, ...]} for inbox/<id>/<file> in commit tip."""
    out = {}
    if not tip:
        return out
    for path in (git(repo, "ls-tree", "-r", "--name-only", tip) or "").splitlines():
        parts = path.split("/")
        if len(parts) == 3 and parts[0] == "inbox":
            out.setdefault(parts[1], []).append(path)
    return out


def build_tree(repo, base, add=None, remove=()):
    """Tree = base commit's tree (or empty) + add {path: local file} - remove paths."""
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": os.path.join(d, "index")}
        if base:
            git(repo, "read-tree", base, env=env)
        else:
            git(repo, "read-tree", "--empty", env=env)
        for path in remove:
            git(repo, "update-index", "--force-remove", path, env=env)
        for path, local in (add or {}).items():
            blob = git(repo, "hash-object", "-w", str(local))
            git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        return git(repo, "write-tree", env=env)


def commit_tree(repo, tree, message, parent=None):
    args = ["-c", "user.name=kanal-studio", "-c", "user.email=kanal-studio@users.noreply.github.com"]
    cmd = [*args, "commit-tree", tree, "-m", message] + (["-p", parent] if parent else [])
    return git(repo, *cmd)
