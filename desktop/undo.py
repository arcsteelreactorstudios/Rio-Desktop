"""Going back on file changes: before RioFlow writes or edits a file, the file as it was is kept per chat in RIO_HOME/undo.

Only the Write and Edit tools go through here. What a command changes can't be undone this way.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import uuid
from pathlib import Path

from desktop import config

DIR = config.HOME / "undo"
MOST, MOST_BIG = 300, 20                      # versions of one file in one chat, and of a file over BIG bytes
BIG = 200_000
BIGGEST = 20_000_000
_lock = threading.RLock()


def _hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest() if path.is_file() else ""


def _index(chat_id: str) -> list[dict]:
    """[{"path", "copy" ("" = the file didn't exist), "after": what RioFlow left behind}], oldest first."""
    try:
        return json.loads((DIR / chat_id / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(chat_id: str, index: list[dict]):
    (DIR / chat_id).mkdir(parents=True, exist_ok=True)
    tmp = DIR / chat_id / "index.tmp"
    tmp.write_text(json.dumps(index), encoding="utf-8")
    config.patiently(lambda: tmp.replace(DIR / chat_id / "index.json"))


def change(chat_id: str, path: Path, write) -> None:
    """Keep the file as it is, then let write() change it."""
    path = path.resolve()
    copy = ""
    if path.is_file():
        if path.stat().st_size > BIGGEST:
            return write()
        copy = uuid.uuid4().hex
        (DIR / chat_id).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, DIR / chat_id / copy)
    write()
    with _lock:
        index = _index(chat_id) + [{"path": str(path), "copy": copy, "after": _hash(path), "at": time.time()}]
        same = [e for e in index if e["path"] == str(path)]
        for old in (gone := same[:-(MOST_BIG if path.is_file() and path.stat().st_size > BIG else MOST)]):
            index.remove(old)
            if old["copy"]:
                (DIR / chat_id / old["copy"]).unlink(missing_ok=True)
        if gone:                               # a rewind to before this can only go back to the oldest version left
            same[len(gone)]["lost"] = gone[-1]["at"]
        _save(chat_id, index)


def steps(chat_id: str) -> dict[str, int]:
    """How many of RioFlow's changes to each file can be undone."""
    out: dict[str, int] = {}
    for e in _index(chat_id):
        out[e["path"]] = out.get(e["path"], 0) + 1
    return out


def back(chat_id: str, path: str, anyway: bool = False) -> dict:
    """Take back RioFlow's last change to this file. When someone changed it since, that needs `anyway`."""
    with _lock:
        index = _index(chat_id)
        entry = next((e for e in reversed(index) if e["path"] == str(Path(path).resolve())), None)
        if not entry:
            raise KeyError(path)
        file = Path(entry["path"])
        if _hash(file) != entry["after"] and not anyway:
            return {"changed": True}
        if file.is_file():                     # what is there now is kept too, so nothing is ever lost
            shutil.copyfile(file, DIR / chat_id / f"undone-{uuid.uuid4().hex[:8]}-{file.name}")
        if entry["copy"]:
            file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DIR / chat_id / entry["copy"], file)
            (DIR / chat_id / entry["copy"]).unlink(missing_ok=True)
        else:
            file.unlink(missing_ok=True)       # RioFlow had created it
        index.remove(entry)
        _save(chat_id, index)
        return {"changed": False, "deleted": not entry["copy"], "left": steps(chat_id).get(entry["path"], 0)}


def _since(chat_ids: list[str], at: float) -> dict[str, list[tuple[str, dict]]]:
    """{path: [(chat, change), ...]} of everything these chats changed from this moment on, oldest first."""
    found = sorted(((c, e) for c in chat_ids for e in _index(c) if e.get("at", 0) >= at), key=lambda x: x[1]["at"])
    out: dict[str, list] = {}
    for c, e in found:
        out.setdefault(e["path"], []).append((c, e))
    return out


def since(chat_ids: list[str], at: float) -> list[dict]:
    """What rewind() would do: [{"path", "deletes", "changed": by someone else since, "partly"}]"""
    return [{"path": p, "deletes": not es[0][1]["copy"], "changed": _hash(Path(p)) != es[-1][1]["after"], "partly": es[0][1].get("lost", 0) >= at}
            for p, es in _since(chat_ids, at).items()]


def rewind(chat_ids: list[str], at: float) -> tuple[int, list[str]]:
    """Put every file these chats changed from this moment on back to how it was. Returns how many, and the ones that failed."""
    done, failed = 0, []
    with _lock:
        for p, es in _since(chat_ids, at).items():
            file, (first, entry) = Path(p), es[0]
            try:
                if file.is_file():             # what is there now is kept too
                    shutil.copyfile(file, DIR / first / f"undone-{uuid.uuid4().hex[:8]}-{file.name}")
                if entry["copy"]:
                    file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(DIR / first / entry["copy"], file)
                else:
                    file.unlink(missing_ok=True)
            except OSError:                    # open in another program
                failed.append(file.name)
                continue
            done += 1
            for c in {c for c, _ in es}:
                mine = [e for x, e in es if x == c]
                _save(c, [e for e in _index(c) if e not in mine])
                for e in mine:
                    if e["copy"]:
                        (DIR / c / e["copy"]).unlink(missing_ok=True)
    return done, failed


def forget(chat_id: str):
    if chat_id.isalnum():
        shutil.rmtree(DIR / chat_id, ignore_errors=True)
