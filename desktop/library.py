"""What people keep to use again: prompts, assistants (a name, instructions and a model for a chat) and notes.

Everyone has their own. The admin's are in RIO_HOME/library.json, others' beside their memory (desktop/people.py). A chat
keeps a copy of its assistant's instructions, so it doesn't change when the assistant does. Chats can read notes, and write
them with the user's approval (tools read_notes and write_note).
"""
from __future__ import annotations

import json
import threading
import time
import uuid

from desktop import config, people

FILE = config.HOME / "library.json"
KINDS = {                                      # kind -> {field: most characters}; the first two are needed
    "prompts": {"name": 60, "text": 20_000},
    "assistants": {"name": 60, "instructions": 20_000, "about": 200, "provider": 80, "model": 300},
    "notes": {"name": 100, "text": 200_000},
}
MOST = 500                                     # things of one kind
_lock = threading.RLock()


def _file(who: str):
    return people.folder(who) / "library.json" if who else FILE


def _load(who: str) -> dict:
    file = _file(who)
    try:
        data = config.patiently(lambda: json.loads(file.read_text(encoding="utf-8")))
    except FileNotFoundError:
        data = {}
    except ValueError:                         # damaged: start empty, and keep the file
        file.replace(file.with_suffix(".broken"))
        data = {}
    return {k: data.get(k, []) for k in KINDS}


def _save(who: str, data: dict):
    file = _file(who)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(file))


def _kind(kind: str) -> dict:
    if kind not in KINDS:
        raise KeyError(kind)
    return KINDS[kind]


def every(kind: str, who: str = "") -> list[dict]:
    _kind(kind)
    return sorted(_load(who)[kind], key=lambda x: x["name"].lower())


def get(kind: str, iid: str, who: str = "") -> dict:
    hit = next((x for x in every(kind, who) if x["id"] == iid), None)
    if not hit:
        raise KeyError(iid)
    return hit


def put(kind: str, spec: dict, who: str = "", iid: str = "") -> dict:
    """Add one, or change the one with this id."""
    fields = _kind(kind)
    clean = {}
    for field, most in fields.items():
        value = str(spec.get(field) or "").strip()
        if len(value) > most:
            raise ValueError(f"The {field} can have up to {most:,} characters.")
        clean[field] = value
    clean["name"] = " ".join(clean["name"].split())
    if not clean["name"] or kind != "notes" and not all(clean[f] for f in list(fields)[:2]):
        raise ValueError("Give it a name" + ("." if kind == "notes" else " and a text."))
    if clean.get("provider"):
        config.get_provider(clean["provider"])
        people.check_model(who, clean["provider"])
    with _lock:
        data = _load(who)
        items = data[kind]
        if any(x["name"].lower() == clean["name"].lower() and x["id"] != iid for x in items):
            raise ValueError("There is already one with this name.")
        old = next((x for x in items if x["id"] == iid), None)
        if iid and not old:
            raise KeyError(iid)
        if not old:
            if len(items) >= MOST:
                raise ValueError(f"There are {MOST} already. Delete some first.")
            old = {"id": uuid.uuid4().hex[:12]}
            items.append(old)
        old.update(clean, updated=time.time())
        _save(who, data)
        return old


def delete(kind: str, iid: str, who: str = ""):
    get(kind, iid, who)
    with _lock:
        data = _load(who)
        data[kind] = [x for x in data[kind] if x["id"] != iid]
        _save(who, data)


def public(who: str = "") -> dict:
    """For the app's state: all prompts (they are typed with /name), the assistants, and how many notes there are."""
    data = _load(who)
    short = lambda items, *keys: [{k: x[k] for k in ("id", "name", *keys)} for x in sorted(items, key=lambda x: x["name"].lower())]
    return {"prompts": short(data["prompts"], "text"), "assistants": short(data["assistants"], "about", "provider", "model"), "notes": len(data["notes"])}


def for_chat(iid: str, who: str = "") -> dict:
    """What a new chat with this assistant keeps, and "pick": its model, when it has one that is still there."""
    a = get("assistants", iid, who)
    pick = None
    if a["provider"] and any(p["id"] == a["provider"] for p in config.providers()) and people.may_use(who, config.get_provider(a["provider"])):
        pick = {"provider": a["provider"], "model": a["model"]}
    return {"id": a["id"], "name": a["name"], "instructions": a["instructions"], "pick": pick}


# ===================================================================== the tools of a chat
def read_notes(who: str, name: str = "", search: str = "") -> dict:
    notes = every("notes", who)
    if name:
        hit = next((n for n in notes if n["name"].lower() == name.strip().lower()), None)
        if not hit:
            raise ValueError(f"There is no note called {name!r}. There are: " + (", ".join(n["name"] for n in notes[:100]) or "none"))
        return {"name": hit["name"], "text": hit["text"]}
    words = search.lower().split()
    if words:
        notes = [n for n in notes if all(w in f"{n['name']} {n['text']}".lower() for w in words)]
    return {"notes": [{"name": n["name"], "starts": " ".join(n["text"].split())[:120]} for n in notes[:100]]}


def write_note(who: str, name: str, text: str, add: bool = False) -> dict:
    with _lock:
        old = next((n for n in every("notes", who) if n["name"].lower() == str(name).strip().lower()), None)
        if add and old:
            text = old["text"].rstrip() + "\n\n" + str(text).strip()
        note = put("notes", {"name": old["name"] if old else name, "text": text}, who, old["id"] if old else "")
    return {"saved": note["name"], "characters": len(note["text"])}
