"""The saved chats: one JSON file each in RIO_HOME/chats, with their pictures in RIO_HOME/images."""
from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from desktop import config, undo

_chat_locks: dict[str, threading.Lock] = {}


# ===================================================================== chat store
def _file(cid: str) -> Path:
    if not cid.replace("-", "").isalnum():
        raise ValueError("bad chat id")
    return config.CHATS / f"{cid}.json"


def new_chat(cwd: str | None = None, provider: str | None = None, model: str | None = None,
             effort: str | None = None, mode: str | None = None, owner: str = "", **more) -> dict:
    """owner: whose chat it is (desktop/people.py); "" is the admin. more: "temporary", "assistant"."""
    now = time.time()
    if not provider:
        provider, model = config.default_model().values()
    chat = {"id": uuid.uuid4().hex[:12], "title": "New chat", "created": now, "updated": now,
            "provider": provider, "model": model or "",
            "cwd": cwd or config.load()["default_cwd"], "messages": [], "todos": [],
            "effort": effort if effort in EFFORTS else config.load().get("effort", "medium"),
            "mode": mode if mode in ("chat", "code") else "code", **({"owner": owner} if owner else {}), **{k: v for k, v in more.items() if v}}
    _owners[chat["id"]] = owner
    save_chat(chat)
    return chat


def load_chat(cid: str) -> dict:
    chat = json.loads(config.patiently(lambda: _file(cid).read_text(encoding="utf-8")))
    if chat.get("provider") == "rio":                # Rio 9B, which older versions came with
        chat.update(config.default_model())
    return chat


def save_chat(chat: dict, touch: bool = True):
    """touch: something was said in it, so it goes to the top of the list."""
    lock = _chat_locks.setdefault(chat["id"], threading.Lock())
    with lock:
        if chat["id"] in _gone:                      # deleted while its reply was still being written
            return
        if touch:
            chat["updated"] = time.time()
        tmp = _file(chat["id"]).with_suffix(".tmp")
        tmp.write_text(json.dumps(chat, ensure_ascii=False), encoding="utf-8")
        config.patiently(lambda: tmp.replace(_file(chat["id"])))


_gone: set[str] = set()                           # deleted chats: nothing may save them again
_owners: dict[str, str] = {}                       # chat id -> whose it is. That never changes, also not when it is deleted


def owner(cid: str) -> str | None:
    """Whose chat this is: a person's id, "" for the admin, or None when there is no such chat."""
    if cid not in _owners:
        try:
            _owners[cid] = load_chat(cid).get("owner", "")
        except (OSError, ValueError):
            return None
    return _owners[cid]


_summaries: dict[str, tuple[tuple, dict]] = {}     # chat id -> its file's (time, size) and its line in the list


def list_saved(who: str = "") -> list[dict]:
    """One person's chats without their messages, newest first. Only files that changed since the last call are read again:
    long chats take megabytes, and the app asks every few seconds."""
    out = []
    for f in config.CHATS.glob("*.json"):
        try:
            info = f.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            if owner(f.stem) != who:
                continue
            if _summaries.get(f.stem, (None,))[0] != stamp:
                c = load_chat(f.stem)
                _summaries[f.stem] = (stamp, {**{k: c[k] for k in ("id", "title", "updated", "cwd", "provider", "model")}, "computer": c.get("computer", ""),
                                              "mode": mode_of(c), "helper_of": c.get("helper_of", ""), "unfinished": bool(unanswered(c)),
                                              "pinned": bool(c.get("pinned")), "archived": bool(c.get("archived")), "temporary": bool(c.get("temporary")),
                                              "folder": c.get("folder", ""), "assistant": (c.get("assistant") or {}).get("name", "")})
            out.append(dict(_summaries[f.stem][1]))
        except (json.JSONDecodeError, KeyError, OSError):
            continue
    return sorted(out, key=lambda c: c["updated"], reverse=True)


def find(query: str, limit: int = 30, who: str = "") -> list[dict]:
    """One person's chats with a message that contains this text, or all of its words: [{"id", "title", "text": the words around
    it}], newest first."""
    q = " ".join(query.lower().split())
    words = q.split()
    out = []
    for c in list_saved(who) if len(q) > 1 else ():
        try:
            messages = load_chat(c["id"])["messages"]
        except (OSError, ValueError):
            continue
        for m in reversed(messages):
            text = " ".join(str(m.get("text") or m.get("content") or "").split()) if m["role"] in ("user", "assistant") else ""
            low = text.lower()
            at = low.find(q)
            if at < 0 and all(w in low for w in words):
                at = low.find(max(words, key=len))
            if at >= 0:
                out.append({"id": c["id"], "title": c["title"], "text": ("…" if at > 30 else "") + text[max(0, at - 30):at + 90]})
                break
        if len(out) >= limit:
            break
    return out


def remove_chat(cid: str):
    with _chat_locks.setdefault(cid, threading.Lock()):
        _gone.add(cid)
        config.patiently(lambda: _file(cid).unlink(missing_ok=True))     # the sidebar or a phone may be reading it
    _summaries.pop(cid, None)
    undo.forget(cid)
    for kept in (config.IMAGES, config.HOME / "artifacts"):
        shutil.rmtree(kept / cid, ignore_errors=True)


def branch(cid: str, ts: float | None = None, again: bool = False) -> dict:
    """A copy that goes its own way. ts: only up to the reply to this message of the user; again: without that reply."""
    chat = load_chat(cid)
    messages = chat["messages"]
    mine = [i for i, m in enumerate(messages) if m["role"] == "user" and not m.get("from")]
    if again and not mine:
        raise ValueError("There is no message to answer again.")
    if ts is not None or again:
        at = next((i for i in mine if ts is not None and abs(messages[i].get("ts", 0) - ts) < 0.0005), None) if ts is not None else mine[-1]
        if at is None:
            raise KeyError("that message")
        messages = messages[:at + 1] if again else messages[:next((i for i in mine if i > at), len(messages))]
    new = uuid.uuid4().hex[:12]
    copy = {k: v for k, v in chat.items() if k in ("provider", "model", "cwd", "computer", "effort", "mode", "owner", "folder", "assistant", "temporary")}
    copy.update(id=new, title=(re.sub(r" \(copy\)$", "", chat["title"])[:70] + " (copy)"), titled="user", created=time.time(), todos=[],
                messages=json.loads(json.dumps(messages).replace(cid, new)))          # its pictures are copied too
    for kept in (config.IMAGES, config.HOME / "artifacts"):
        if (kept / cid).is_dir():
            shutil.copytree(kept / cid, kept / new)
    repair(copy)
    _owners[new] = copy.get("owner", "")
    save_chat(copy)
    return copy


def clear_temporary():
    """When RioFlow starts: the temporary chats of last time go."""
    for f in list(config.CHATS.glob("*.json")):
        try:
            if load_chat(f.stem).get("temporary"):
                remove_chat(f.stem)
        except (OSError, ValueError):
            continue


def saved_at(cid: str) -> int:
    return _file(cid).stat().st_mtime_ns


EFFORTS = {                                 # level -> (most model turns of a sub-agent, how to work)
    "low": (15, "Effort: LOW. Be quick and brief. Do the simplest thing that works, explore as little as "
                "possible, and only check what is essential."),
    "medium": (50, "Effort: MEDIUM. Balance speed and care. Look before you change things, and when you write "
                   "code run a quick test of it."),
    "high": (80, "Effort: HIGH. Be thorough. Read the relevant code first, think through edge cases, write and "
                 "run tests, and review your changes before you finish."),
    "extra": (120, "Effort: EXTRA. Be very thorough. Plan with TodoWrite, test edge cases and failure paths, "
                   "re-read every change, and run the whole test suite again after each fix."),
    "max": (200, "Effort: MAX. Correctness matters more than time. Plan with TodoWrite, research what you are "
                 "unsure of, test exhaustively, have an Agent sub-agent independently review the work, and keep "
                 "fixing until every check passes."),
}


def one_kind(limited: set[str]):
    """Once, after Chat mode went away: the admin's chats from it can do everything now. limited: the ones that stay talk-only."""
    if config.load()["one_kind"]:
        return
    for c in list_saved():
        if c["mode"] == "chat" and c["id"] not in limited:
            save_chat({**load_chat(c["id"]), "mode": "code"}, touch=False)
    config.update(one_kind=True)


def mode_of(chat: dict) -> str:
    """"chat" is talk-only: for other people's accounts, messengers and jobs without files and commands."""
    return "chat" if chat.get("mode") == "chat" else "code"     # chats from before modes were Code chats


def effort_of(chat: dict) -> str:
    e = chat.get("effort") or config.load().get("effort", "medium")
    return e if e in EFFORTS else "medium"


def parse_args(raw: str):
    try:
        args = json.loads(raw or "{}")
        return (args, None) if isinstance(args, dict) else ({}, "arguments must be a JSON object")
    except json.JSONDecodeError as exc:
        return {}, f"arguments were not valid JSON ({exc}); send them again"


def unanswered(chat: dict) -> bool:
    """The chat ends without RioFlow's reply (the engine crashed or the app closed)."""
    last = next((m for m in reversed(chat["messages"]) if m["role"] != "compact"), None)
    return bool(last) and (last["role"] != "assistant" or bool(last.get("tool_calls")))


def outputs(chat: dict) -> list[str]:
    """Files RioFlow created or changed in this chat, newest last. Not those on a laptop: they can't be opened here."""
    if chat.get("computer"):
        return []
    ok = {m["tool_call_id"] for m in chat["messages"] if m["role"] == "tool" and not m.get("is_error")}
    seen: dict[str, None] = {}
    for m in chat["messages"]:
        for c in m.get("tool_calls") or []:
            if c["function"]["name"] in ("Write", "Edit") and c["id"] in ok:
                path = (parse_args(c["function"]["arguments"])[0]).get("file_path")
                if path:
                    full = Path(path) if Path(path).is_absolute() else Path(chat["cwd"]) / path
                    seen.pop(str(full), None)
                    seen[str(full)] = None
    return list(seen)


def repair(chat: dict):
    """A stop can leave tool calls without results; every call needs one or the next request fails."""
    msgs = chat["messages"]
    answered = {m.get("tool_call_id") for m in msgs if m["role"] == "tool"}
    fixed = []
    for m in msgs:
        fixed.append(m)
        if m["role"] == "assistant":
            for c in m.get("tool_calls") or []:
                if parse_args(c["function"]["arguments"])[1]:
                    c["function"]["arguments"] = "{}"           # servers reject history with broken JSON
                if c["id"] not in answered:
                    fixed.append({"role": "tool", "tool_call_id": c["id"], "name": c["function"]["name"],
                                  "content": json.dumps({"error": "Stopped before this ran."}), "is_error": True})
    chat["messages"] = fixed


PICTURE = re.compile(r"data:image/(?:jpeg|png|webp);base64,(.+)", re.DOTALL)
PICTURE_TYPES = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png", b"RIFF": "webp"}      # by the file's first bytes
MAX_PICTURE = 10_000_000


def save_picture(chat_id: str, data_url: str) -> str:
    """Keep an attached picture beside the chat; returns "<chat id>/<file name>" under config.IMAGES."""
    _file(chat_id)                                           # refuses a bad id
    m = PICTURE.fullmatch(data_url) if isinstance(data_url, str) else None
    try:
        data = base64.b64decode(m[1], validate=True) if m else b""
    except binascii.Error:
        data = b""
    kind = next((k for magic, k in PICTURE_TYPES.items() if data.startswith(magic)), None)
    if not kind:
        raise ValueError("that isn't a JPEG, PNG or WebP picture")
    if len(data) > MAX_PICTURE:
        raise ValueError("that picture is too big (over 10 MB)")
    folder = config.IMAGES / chat_id
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex[:12]}.{kind}"
    (folder / name).write_bytes(data)
    return f"{chat_id}/{name}"
