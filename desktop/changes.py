"""What changed in a project that uses git: the list, each file's differences, committing, and a separate copy to work in.

It only looks and does what the user clicks. A separate copy is a git worktree: the same project in a folder of its own, on
its own branch, so that two chats can work on it without getting in each other's way.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MOST = 200_000                                 # characters of one file's differences
# a project can name programs in its own git settings; only looking must not start them
SAFE = ["-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-c", "diff.external="]


def _git(cwd: str, *args: str, ok=(0,), text: str | None = None) -> str:
    if not Path(cwd).is_dir():
        raise ValueError(f"folder does not exist: {cwd}")
    try:
        r = subprocess.run(["git", *SAFE, *args], cwd=cwd, input=text, capture_output=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise ValueError("Git isn't installed on this PC.") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("Git took too long.") from None
    if r.returncode not in ok:
        raise RuntimeError((r.stderr or r.stdout).strip()[-500:] or "Git couldn't do that.")
    return r.stdout


def top(cwd: str) -> str:
    try:
        return _git(cwd, "rev-parse", "--show-toplevel").strip()
    except RuntimeError as exc:
        if "not a git repository" in str(exc).lower():
            raise ValueError("This folder isn't a git project. Ask RioFlow in the chat to set up git here.") from None
        raise


def _status(root: str) -> list[dict]:
    parts = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    out, i = [], 0
    while i < len(parts):
        line = parts[i]
        i += 1
        if len(line) < 4:
            continue
        code, path = line[:2], line[3:]
        if "R" in code or "C" in code:         # the old name follows
            i += 1
        out.append({"path": path, "how": "new" if "?" in code or "A" in code else "deleted" if "D" in code else "conflict" if "U" in code else "renamed" if "R" in code else "changed"})
    return out


def _head(root: str) -> bool:
    try:
        _git(root, "rev-parse", "--verify", "-q", "HEAD")
        return True
    except RuntimeError:
        return False


def look(cwd: str) -> dict:
    root = top(cwd)
    files = _status(root)
    counts = {}
    if _head(root):
        for row in _git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--numstat", "-z", "HEAD").split("\0"):
            bits = row.split("\t")
            if len(bits) == 3:
                counts[bits[2]] = (int(bits[0]) if bits[0].isdigit() else 0, int(bits[1]) if bits[1].isdigit() else 0)
    for f in files:
        f["added"], f["removed"] = counts.get(f["path"], (0, 0))
    log = _git(root, "log", "-5", "--format=%h%x09%ar%x09%s").splitlines() if _head(root) else []
    return {"root": root, "branch": _git(root, "branch", "--show-current").strip(), "files": files, "log": [dict(zip(("id", "when", "text"), x.split("\t", 2))) for x in log]}


def _one(root: str, path: str) -> dict:
    hit = next((f for f in _status(root) if f["path"] == path), None)
    if not hit:                                # only files git lists as changed: never any path
        raise KeyError(path)
    return hit


def diff(cwd: str, path: str) -> dict:
    root = top(cwd)
    f = _one(root, path)
    flags = ["--no-ext-diff", "--no-textconv", "--no-color"]
    tracked = _head(root) and _git(root, "ls-tree", "-z", "--name-only", "HEAD", "--", f":(literal){path}")
    text = _git(root, "diff", *flags, "HEAD", "--", f":(literal){path}") if tracked else _git(root, "diff", *flags, "--no-index", "--", "/dev/null", path, ok=(0, 1))
    return {"path": path, "how": f["how"], "diff": text[:MOST], "cut": len(text) > MOST}


def commit(cwd: str, message: str, paths: list) -> dict:
    root, message = top(cwd), str(message or "").strip()
    if not message:
        raise ValueError("Write what you changed first.")
    known = {f["path"] for f in _status(root)}
    paths = [p for p in paths or [] if isinstance(p, str)]
    if not paths or not set(paths) <= known:
        raise ValueError("Choose the files to commit.")
    spec = [f":(literal){p}" for p in paths]
    _git(root, "add", "-A", "--", *spec)
    _git(root, "commit", "-F", "-", "--only", "--", *spec, text=message)
    return {"id": _git(root, "rev-parse", "--short", "HEAD").strip()}


def separate(cwd: str, name: str) -> dict:
    """A copy of the project's last commit in a new folder beside it, on a branch of its own."""
    root = Path(top(cwd))
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:40]
    if not slug:
        raise ValueError("Give the copy a short name.")
    if not _head(str(root)):
        raise ValueError("This project has no commit yet. Commit something first.")
    target = root.parent / f"{root.name}-{slug}"
    if target.exists():
        raise ValueError(f"There is already a folder {target.name}. Choose another name.")
    _git(str(root), "worktree", "add", "-b", f"rioflow/{slug}", str(target))
    return {"cwd": str(target), "branch": f"rioflow/{slug}", "left": len(_status(str(root)))}
