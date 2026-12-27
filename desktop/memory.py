"""The assistant's long-term memory: short facts kept across chats, one "- fact" line each in RIO_HOME/identity/MEMORY.md.

Every chat's system prompt carries them, the assistant adds to them with save_memory, and the user can read and
delete them in the side panel or edit the file. "who" is whose memory it is (desktop/people.py): "" is the admin.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading

from desktop import config, people

FILE = config.IDENTITY / "MEMORY.md"
OLD_FILE = config.HOME / "memory.json"         # up to RioFlow 1.0.20
MAX_IN_PROMPT = 80                     # the newest facts go into the system prompt
_lock = threading.RLock()


def _move_old():
    """Bring the facts of an older RioFlow over, once; its file stays next to it as a backup."""
    with _lock:
        if FILE.exists() or not OLD_FILE.exists():
            return
        try:
            raw = json.loads(OLD_FILE.read_text(encoding="utf-8"))
            facts = [" ".join(str(f["text"] if isinstance(f, dict) else f).split()) for f in raw]
        except (OSError, ValueError, KeyError, TypeError):
            return                              # unreadable: leave it alone
        _save([f"- {f}" for f in facts if f])
        OLD_FILE.replace(OLD_FILE.with_suffix(".json.bak"))


def _file(who: str):
    return people.folder(who) / "MEMORY.md" if who else FILE


def _lines(who: str) -> list[str]:
    if not who:
        _move_old()
    try:
        return _file(who).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return []


def _save(lines: list[str], who: str = ""):
    """Only fact lines are ever added or taken out: anything else the user wrote in the file stays."""
    file = _file(who)
    file.parent.mkdir(parents=True, exist_ok=True)
    if not any(line.startswith("# ") for line in lines):
        lines = ["# Memory", "", *lines]
    tmp = file.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    config.patiently(lambda: tmp.replace(file))


def _id(line: str) -> str:
    return hashlib.sha1(line[2:].strip().encode()).hexdigest()[:12]


def load(who: str = "") -> list[dict]:
    """[{"id", "text"}], oldest first."""
    return [{"id": _id(line), "text": line[2:].strip()} for line in _lines(who) if line.startswith("- ") and line[2:].strip()]


def add(text: str, who: str = "") -> dict:
    text = " ".join(str(text).split())[:500]
    if not text:
        raise ValueError("empty memory")
    with _lock:
        for f in load(who):
            if f["text"].lower() == text.lower():
                return f
        _save([*_lines(who), f"- {text}"], who)
        return {"id": _id(f"- {text}"), "text": text}


def remove(fid: str, who: str = "") -> bool:
    with _lock:
        lines = _lines(who)
        kept = [line for line in lines if not (line.startswith("- ") and _id(line) == fid)]
        if len(kept) != len(lines):
            _save(kept, who)
        return len(kept) != len(lines)


def _alike(a: str, b: str) -> bool:
    """The same word, or two forms of it: goat and goats, train and training."""
    n = min(len(a), len(b))
    return a == b or (n >= 4 and a[:n] == b[:n]) or (n >= 6 and a[:5] == b[:5])


def search(query: str, limit: int = 10, who: str = "") -> list[str]:
    """The facts that fit best, first. A word that few facts have says more than one that is everywhere."""
    facts = [f["text"] for f in load(who)]
    has = [set(re.findall(r"\w+", f.lower())) for f in facts]
    score = [0.0] * len(facts)
    for w in {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2}:
        hits = [i for i, words in enumerate(has) if any(_alike(w, x) for x in words)]
        for i in hits:
            score[i] += math.log(1 + len(facts) / len(hits))
    best = sorted((i for i in range(len(facts)) if score[i]), key=lambda i: (score[i], i), reverse=True)
    return [facts[i] for i in best][:limit] or facts[-limit:]


def in_prompt(who: str = "") -> list[str]:
    return [f["text"] for f in load(who)[-MAX_IN_PROMPT:]]


def prompt_block(facts: list[str]) -> str:
    if not facts:
        return ""
    return ("What you remember about the user from earlier chats (use it naturally, don't recite it):\n"
            + "\n".join(f"- {f}" for f in facts))
