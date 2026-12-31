"""The people who use this RioFlow. The PC's owner is the admin and needs no entry here: RioFlow's own window, the owner's phone
and the devices that signed in with a code belong to them, and their data stays where it always was. Everyone else gets
an account: a name and a password, chats and a memory of their own, and nothing of anyone else's.

Whose something is, is written as a person's id, or "" for the admin. RioFlow's tools run on the PC as its Windows user, so
the others only get tools that can't reach the PC (tools.MEMBER_TOOLS) and only the requests in MAY; every other
request is refused, also ones that are added to RioFlow later. RIO_HOME/people.json holds the names and scrypt hashes.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path

from desktop import config, local_server

FILE, FOLDER = config.HOME / "people.json", config.HOME / "people"
LEAST = 8                                      # characters of a password
TRIES, PAUSE = 5, 300                          # wrong passwords for one name, and how many seconds it then waits
PREFS = {"effort": "medium", "learn": True, "voice": ""}      # what a person sets for themself
_lock = threading.RLock()
_people: list[dict] | None = None
_wrong: dict[str, list] = {}                   # name -> [how many, when it may be tried again]

# What someone who isn't the admin may ask for. {cid}: a chat of their own (checked in server.py).
MAY = [(m, re.compile(p.replace("{cid}", "[^/]+") + "$")) for m, p in (
    ("GET", "/api/state"), ("GET", "/api/chats"), ("POST", "/api/chats"), ("GET", "/api/chats/find"),
    ("GET", "/api/chats/{cid}"), ("PATCH", "/api/chats/{cid}"), ("DELETE", "/api/chats/{cid}"),
    ("GET", "/api/chats/{cid}/(version|details|context|events|rewind|export)"), ("POST", "/api/chats/{cid}/(rewind|send|retry|compact|stop|branch)"),
    ("(GET|POST)", "/api/library/(prompts|assistants|notes)"), ("(GET|PUT|DELETE)", "/api/library/(prompts|assistants|notes)/[^/]+"),
    ("DELETE", "/api/chats/{cid}/queue/[^/]+"), ("POST", "/api/chats/{cid}/approvals/[^/]+"),
    ("GET", "/api/artifacts/{cid}/[^/]+"), ("GET", "/api/images/{cid}/[^/]+"),
    ("GET", "/api/memory"), ("POST", "/api/memory"), ("DELETE", "/api/memory/[^/]+"),
    ("POST", "/api/runtime/retry"), ("GET", "/api/voice"), ("POST", "/api/voice/(warm|say|hear)"), ("GET", "/api/notices"),
    ("PATCH", "/api/settings"), ("POST", "/api/me/(password|out)"))]


def may(method: str, path: str) -> bool:
    return any(re.fullmatch(m, method) and p.match(path) for m, p in MAY)


def _load() -> list[dict]:
    global _people
    if _people is None:
        try:
            _people = json.loads(FILE.read_text(encoding="utf-8"))
        except OSError:
            _people = []
        except ValueError:                     # damaged: nobody but the admin gets in, and the file is kept
            FILE.replace(FILE.with_suffix(".broken"))
            _people = []
    return _people


def _save(people: list[dict]):
    global _people
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(people, indent=1, ensure_ascii=False), encoding="utf-8")
    config.patiently(lambda: tmp.replace(FILE))
    _people = people


def public() -> list[dict]:
    return [{k: p[k] for k in ("id", "name", "online", "added")} for p in _load()]


def get(who: str) -> dict:
    """KeyError when there is no such person (any more)."""
    return next((p for p in _load() if p["id"] == who), None) or _missing(who)


def _missing(who: str):
    raise KeyError(who)


def exists(who: str) -> bool:
    return any(p["id"] == who for p in _load())


def folder(who: str) -> Path:
    """Where this person's own files are."""
    path = FOLDER / get(who)["id"]
    path.mkdir(parents=True, exist_ok=True)
    return path


def prefs(who: str) -> dict:
    return {**PREFS, **get(who)["prefs"]}


# ===================================================================== passwords
def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def _new_password(password) -> dict:
    if not isinstance(password, str) or not LEAST <= len(password) <= 200:
        raise ValueError(f"A password needs at least {LEAST} characters.")
    salt = secrets.token_hex(16)
    return {"salt": salt, "hash": _hash(password, salt)}


def _right(person: dict, password) -> bool:
    return isinstance(password, str) and len(password) <= 200 and secrets.compare_digest(_hash(password, person["salt"]), person["hash"])


NOBODY = {"id": "", "salt": "00" * 16, "hash": "00" * 64}


def sign_in(name, password) -> str:
    """The person's id. It takes as long, and says the same, whether the name or the password is wrong."""
    name = _clean(name).lower()
    with _lock:
        count, until = _wrong.get(name, [0, 0])
        if time.time() < until:
            raise ValueError("Too many wrong passwords. Try again in a few minutes.")
        person = next((p for p in _load() if p["name"].lower() == name), NOBODY)
        if not _right(person, password) or person is NOBODY:
            _wrong.pop(name, None)
            _wrong[name] = [0, time.time() + PAUSE] if count + 1 >= TRIES else [count + 1, 0]
            while len(_wrong) > 1000:
                del _wrong[next(iter(_wrong))]
            raise ValueError("That name and password don't fit together.")
        _wrong.pop(name, None)
        return person["id"]


# ===================================================================== changing accounts
def _clean(name) -> str:
    return " ".join(str(name).split())[:40]


def add(name, password, online: bool = False) -> dict:
    name = _clean(name)
    if not name:
        raise ValueError("Give the account a name.")
    with _lock:
        if any(p["name"].lower() == name.lower() for p in _load()):
            raise ValueError(f"There is already an account called {name}.")
        person = {"id": uuid.uuid4().hex[:12], "name": name, "online": online is True, "added": time.time(), "prefs": {}, **_new_password(password)}
        _save([*_load(), person])
        return next(p for p in public() if p["id"] == person["id"])


def _change(who: str, changes: dict):
    with _lock:
        get(who)
        _save([{**p, **changes} if p["id"] == who else p for p in _load()])


def change(who: str, password=None, online=None):
    """What the admin can change."""
    if password is not None:
        _change(who, _new_password(password))
        _wrong.pop(get(who)["name"].lower(), None)
    if online is not None:
        _change(who, {"online": online is True})


def own_password(who: str, old, new):
    with _lock:
        if not _right(get(who), old):
            time.sleep(1)                      # one at a time: guessing on a device that was left open is slow
            raise ValueError("The current password isn't right.")
        _change(who, _new_password(new))


def set_prefs(who: str, changes: dict):
    if bad := set(changes) - set(PREFS):
        raise ValueError(f"You can't change this here: {', '.join(sorted(bad))}")
    _change(who, {"prefs": {**get(who)["prefs"], **changes}})


def remove(who: str):
    with _lock:
        get(who)
        _save([p for p in _load() if p["id"] != who])
        shutil.rmtree(FOLDER / who, ignore_errors=True)


# ===================================================================== models
def may_use(who: str, provider: dict) -> bool:
    """Models on this PC are for everyone. The online ones cost the admin money, so they are switched on per person."""
    return not who or provider["id"] == config.DOWNLOADS_ID or local_server.is_local(provider["base_url"]) or get(who)["online"]


def providers(who: str) -> list[dict]:
    return [p for p in config.providers() if may_use(who, p)]


def check_model(who: str, provider_id: str):
    if not may_use(who, config.get_provider(provider_id)):
        raise ValueError("This account can only use the models on the PC. Pick another one.")


def default_model(who: str) -> dict:
    pick = config.default_model()
    return pick if may_use(who, config.get_provider(pick["provider"])) else config.local_default()
