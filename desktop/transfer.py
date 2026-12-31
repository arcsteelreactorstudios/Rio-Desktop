"""Chats in and out: one chat as a file, chats exported from other AI apps, and a backup of what the user made here.

A backup goes to the Downloads folder. It never holds keys, passwords, sign-ins, models or programs. Bringing one back only
adds what is missing: nothing that is here now is changed or replaced.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from desktop import chats, config
from desktop.prompts import RESEARCH_NOTE, VOICE_NOTE

EXPORTS = ("md", "html", "json")
BIGGEST = 1_500_000_000                        # bytes of unpacked chats that are read from one export
KEPT = ("chats", "images", "artifacts", "automations", "knowledge", "study", "skills")          # folders of a backup
KEPT_FILES = ("library.json", "tasks.json", "identity/MEMORY.md")
ONLY_LOOK = ("settings.json",)                 # is in the backup to look things up, and never brought back


def _downloads(name: str) -> Path:
    """A file name in Downloads that isn't taken."""
    folder = Path.home() / "Downloads"
    folder.mkdir(exist_ok=True)
    stem, ext = name.rsplit(".", 1)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", stem).strip(" .")[:80] or "RioFlow"
    target, n = folder / f"{stem}.{ext}", 2
    while target.exists():
        target, n = folder / f"{stem} ({n}).{ext}", n + 1
    return target


# ===================================================================== one chat as a file
def _parts(chat: dict) -> list[tuple[str, float, str]]:
    """[(who, when, what they said)]: the conversation, with a line for the tools that were used."""
    out, name = [], (chat.get("assistant") or {}).get("name") or "RioFlow"
    for m in chat["messages"]:
        text = str(m.get("text") or m.get("content") or "").strip()
        if m["role"] == "user" and not m.get("from"):
            text = text.replace(VOICE_NOTE.strip(), "").replace(RESEARCH_NOTE.strip(), "").strip()
            out.append(("You", m.get("ts", 0), text + ("\n\n(with a picture)" if m.get("images") else "")))
        elif m["role"] == "assistant":
            used = ", ".join(dict.fromkeys(c["function"]["name"] for c in m.get("tool_calls") or []))
            text = "\n\n".join(x for x in (text, f"*Used: {used}*" if used else "") if x)
            if out and out[-1][0] == name:
                out[-1] = (name, out[-1][1], "\n\n".join(x for x in (out[-1][2], text) if x))
            elif text:
                out.append((name, m.get("ts", 0), text))
    return out


def export(cid: str, kind: str) -> dict:
    if kind not in EXPORTS:
        raise ValueError(f"kind must be one of {', '.join(EXPORTS)}")
    chat = chats.load_chat(cid)
    title, when = chat["title"], lambda ts: f"{dt.datetime.fromtimestamp(ts):%d %b %Y, %H:%M}" if ts else ""
    if kind == "json":
        text = json.dumps({"app": "RioFlow", "chats": [{"title": title, "created": chat["created"], "updated": chat["updated"],
                          "messages": [{"role": "user" if who == "You" else "assistant", "text": said, "at": ts} for who, ts, said in _parts(chat)]}]}, ensure_ascii=False, indent=1)
    elif kind == "md":
        text = f"# {title}\n\n" + "\n\n".join(f"## {who}{f' ({when(ts)})' if ts else ''}\n\n{said}" for who, ts, said in _parts(chat)) + "\n"
    else:
        text = ("<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                f"<title>{html.escape(title)}</title><style>body{{max-width:760px;margin:40px auto;padding:0 16px;font:16px/1.6 system-ui,sans-serif;color:#1b1c1e}}"
                "section{margin:22px 0}h2{font-size:14px;color:#667;margin:0 0 4px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;margin:0}"
                f".you{{background:#eef4f7;border-radius:12px;padding:12px 16px}}</style></head><body><h1>{html.escape(title)}</h1>"
                + "".join(f"<section class=\"{'you' if who == 'You' else ''}\"><h2>{html.escape(who)} {when(ts)}</h2><pre>{html.escape(said)}</pre></section>" for who, ts, said in _parts(chat))
                + "</body></html>")
    return {"name": f"{title}.{kind}", "text": text}


def export_file(cid: str, kind: str) -> Path:
    made = export(cid, kind)
    target = _downloads(made["name"])
    target.write_text(made["text"], encoding="utf-8")
    return target


# ===================================================================== chats from other apps
def _from_chatgpt(c: dict) -> list[dict]:
    """Its messages are a tree; the branch that was open last is the conversation."""
    nodes, at, out = c["mapping"], c.get("current_node"), []
    seen = set()
    while at in nodes and at not in seen:
        seen.add(at)
        m = nodes[at].get("message") or {}
        content = m.get("content") or {}
        parts = content.get("parts") or []
        text = "\n\n".join(p if isinstance(p, str) else "(picture)" if "image" in str(p.get("content_type")) else str(p.get("text") or "") for p in parts if isinstance(p, (str, dict)))
        hidden = (m.get("metadata") or {}).get("is_visually_hidden_from_conversation")
        if (m.get("author") or {}).get("role") in ("user", "assistant") and content.get("content_type") in ("text", "multimodal_text") and not hidden:
            out.append({"role": m["author"]["role"], "text": text, "at": m.get("create_time")})
        at = nodes[at].get("parent")
    return out[::-1]


def _stamp(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def _read(c) -> dict | None:
    """One exported conversation: {"app", "key", "title", "created", "updated", "messages": [{"role", "text", "at"}]}."""
    if not isinstance(c, dict):
        return None
    if isinstance(c.get("mapping"), dict):
        app, messages, title, times = "ChatGPT", _from_chatgpt(c), c.get("title"), (c.get("create_time"), c.get("update_time"))
    elif isinstance(c.get("chat_messages"), list):
        app, title, times = "Claude", c.get("name"), (c.get("created_at"), c.get("updated_at"))
        messages = [{"role": "user" if m.get("sender") == "human" else "assistant", "at": m.get("created_at"),
                     "text": m.get("text") or "\n\n".join(b.get("text") or "" for b in m.get("content") or [] if isinstance(b, dict) and b.get("type") == "text")}
                    for m in c["chat_messages"] if isinstance(m, dict)]
    elif isinstance(c.get("messages"), list):
        app, messages, title, times = "RioFlow", [m for m in c["messages"] if isinstance(m, dict)], c.get("title"), (c.get("created"), c.get("updated"))
    else:
        return None
    clean: list[dict] = []
    for m in messages:
        text = str(m.get("text") or "").strip()
        if m.get("role") not in ("user", "assistant") or not text:
            continue
        if clean and clean[-1]["role"] == m["role"]:           # some models want the two to take turns
            clean[-1]["content"] += "\n\n" + text
        else:
            clean.append({"role": m["role"], "content": text, "ts": _stamp(m.get("at"))})
    while clean and clean[0]["role"] != "user":
        clean.pop(0)
    if not clean:
        return None
    created = _stamp(times[0]) or clean[0]["ts"] or time.time()
    last = created
    for m in clean:                                            # each its own time: rewinding finds a message by it
        last = m["ts"] = max(m["ts"], last + 0.01)
    return {"app": app, "key": str(c.get("id") or c.get("conversation_id") or c.get("uuid") or f"{title}{created}"), "title": " ".join(str(title or "").split())[:80] or "Imported chat",
            "created": created, "updated": max(_stamp(times[1]), last), "messages": clean}


def _documents(file: Path):
    """The JSON documents with conversations in an export: the file itself, or those inside a zip."""
    if not zipfile.is_zipfile(file):
        yield json.loads(file.read_text(encoding="utf-8-sig"))
        return
    with zipfile.ZipFile(file) as z:
        found = [i for i in z.infolist() if re.fullmatch(r"conversations([-_ ]?\d+)?\.json", PurePosixPath(i.filename).name)]
        if sum(i.file_size for i in found) > BIGGEST:
            raise ValueError("This export is too big to read.")
        for i in found:
            yield json.loads(z.read(i))


def bring_in(file: Path) -> dict:
    """Add the chats of an export. A chat that was brought in before is left out."""
    have = set()
    for c in chats.list_saved():
        if c["folder"].startswith("From "):
            try:
                have.add(chats.load_chat(c["id"]).get("came_from"))
            except (OSError, ValueError):
                continue
    added = known = 0
    apps = set()
    pick = config.default_model()
    try:
        for data in _documents(file):
            for raw in data.get("chats") or data.get("conversations") or [data] if isinstance(data, dict) else data:
                c = _read(raw)
                if not c:
                    continue
                apps.add(c["app"])
                mark = f"{c['app']}:{c['key']}"
                if mark in have:
                    known += 1
                    continue
                have.add(mark)
                chat = {"id": uuid.uuid4().hex[:12], "title": c["title"], "titled": "user", "created": c["created"], "updated": c["updated"], "provider": pick["provider"], "model": pick["model"],
                        "cwd": config.load()["default_cwd"], "messages": c["messages"], "todos": [], "effort": config.load()["effort"], "mode": "code",
                        "folder": f"From {c['app']}", "came_from": mark}
                if c["messages"][-1]["role"] == "user":        # it was never answered there; nobody waits for it here
                    chat["messages"].append({"role": "assistant", "content": "(no reply in the export)", "ts": c["messages"][-1]["ts"] + 0.01})
                chats.save_chat(chat, touch=False)
                added += 1
    except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, UnicodeDecodeError) as exc:
        if not added:
            raise ValueError("RioFlow can't read this file. It needs the export of ChatGPT or Claude (the .zip, or conversations.json in it), or a chat that RioFlow exported as JSON.") from exc
    if not added and not known:
        raise ValueError("There are no chats in this file.")
    return {"added": added, "known": known, "from": sorted(apps)}


# ===================================================================== a backup
def _kept(home: Path):
    for name in (*KEPT_FILES, *ONLY_LOOK):
        if (home / name).is_file():
            yield home / name
    for folder in KEPT:
        for file in (home / folder).rglob("*") if (home / folder).is_dir() else ():
            of = file.stem if folder == "chats" else file.parent.name if folder in ("images", "artifacts") else ""
            if of and chats.owner(of):                         # someone else's chat is not the admin's to take along
                continue
            if file.is_file() and file.suffix != ".tmp" and not re.search(r"-(wal|shm)$", file.name):
                yield file


def _settings() -> str:
    """Without what only this PC needs. Keys are never in it: they are in Windows Credential Manager."""
    s = config.load()
    return json.dumps({k: s[k] for k in ("effort", "mode", "voice", "learn", "instructions", "models", "default_model", "permission_mode") if k in s}, ensure_ascii=False, indent=1)


def backup() -> Path:
    from desktop import knowledge
    target = _downloads(f"RioFlow backup {dt.date.today()}.zip")
    half = target.with_suffix(".part")
    try:
        with zipfile.ZipFile(half, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for file in _kept(config.HOME):
                name = file.relative_to(config.HOME).as_posix()
                if name == "settings.json":
                    z.writestr(name, _settings())
                elif file == knowledge.FILE:
                    if data := knowledge.snapshot():           # it may be written to right now
                        z.writestr(name, data)
                else:
                    try:
                        z.writestr(name, config.patiently(file.read_bytes))
                    except FileNotFoundError:                  # deleted meanwhile
                        continue
        half.replace(target)
    finally:
        half.unlink(missing_ok=True)
    return target


def restore(file: Path) -> dict:
    """Put back what is missing. Returns how many files and chats were added and how many were here already."""
    if not zipfile.is_zipfile(file):
        raise ValueError("This isn't a backup of RioFlow.")
    added = here = found = 0
    with zipfile.ZipFile(file) as z:
        if "settings.json" not in z.namelist():
            raise ValueError("This isn't a backup of RioFlow.")
        for i in z.infolist():
            path = PurePosixPath(i.filename)
            if i.is_dir() or not (i.filename in KEPT_FILES or path.parts[0] in KEPT and len(path.parts) > 1):
                continue
            if ".." in path.parts or re.search(r'[<>:"\\|?*\x00-\x1f]', i.filename):
                raise ValueError("This backup has a file name that isn't allowed.")
            target = config.HOME.joinpath(*path.parts)
            is_chat = path.parts[0] == "chats"
            if is_chat and not re.fullmatch(r"[0-9a-z-]{1,60}\.json", path.name):
                continue
            if target.exists():
                here += is_chat
                continue
            data = z.read(i)
            if is_chat:
                chat = json.loads(data)
                if chat.get("owner") or chat.get("id") != target.stem:         # chats of other people go back only with their account
                    continue
                found += 1
            elif i.filename == "tasks.json":                   # nothing starts by itself because of a backup
                data = json.dumps([{**t, "on": False} for t in json.loads(data)], ensure_ascii=False, indent=1).encode()
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
            if is_chat:
                chats._owners.pop(target.stem, None)
                chats._gone.discard(target.stem)
            added += 1
    return {"added": added, "chats": found, "here": here}
