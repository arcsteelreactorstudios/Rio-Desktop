"""Other computers (and phones without the app) that use RioFlow in their web browser.

They open this PC's address (desktop/phone.py serves it) and sign in with a code that RioFlow shows on the PC: it works
once, for ten minutes. Someone with an account of their own (desktop/people.py) signs in with their name and password.
Each device then gets a key of its own, which the user can take back. RIO_HOME/devices.json holds only the keys' SHA-256.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
import uuid

from desktop import config

FILE = config.HOME / "devices.json"
VALID, TRIES = 600, 5                          # seconds a code works, and how many wrong ones end it
_lock = threading.RLock()
_devices: list[dict] | None = None
_offer: dict = {}


def _load() -> list[dict]:
    global _devices
    if _devices is None:
        try:
            _devices = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _devices = []
    return _devices


def _save(devices: list[dict]):
    global _devices
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(devices, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(FILE))
    _devices = devices


def public() -> list[dict]:
    return [{"id": d["id"], "name": d["name"], "added": d["added"], "person": d.get("person", "")} for d in _load()]


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def find(key: str) -> dict | None:
    """The device with this key: {"id", "name", "person": whose it is ("" is the admin), ...}."""
    if not key:
        return None
    sent = _hash(key)
    hits = [d for d in _load() if secrets.compare_digest(sent, d["key"])]
    return {**hits[0], "person": hits[0].get("person", "")} if hits else None


def add(name: str, person: str = "") -> str:
    """The key of a new device."""
    key = secrets.token_urlsafe(32)
    with _lock:
        _save([*_load(), {"id": uuid.uuid4().hex[:10], "name": " ".join(str(name).split())[:40] or "A browser", "added": time.time(),
                          "person": person, "key": _hash(key)}])
    return key


def offer() -> str:
    """A new code to show on the PC; an earlier one stops working."""
    code = f"{secrets.randbelow(10 ** 8):08d}"
    with _lock:
        _offer.clear()
        _offer.update(code=code, until=time.time() + VALID, left=TRIES)
    return f"{code[:4]} {code[4:]}"


def pair(code: str, name: str) -> str:
    """The new device's key, for the right code."""
    digits = "".join(c for c in str(code) if c.isascii() and c.isdigit())
    with _lock:
        if not _offer or time.time() > _offer["until"]:
            _offer.clear()
            raise ValueError("There is no code to use right now. Make a new one in RioFlow on your PC.")
        if not secrets.compare_digest(digits, _offer["code"]):
            _offer["left"] -= 1
            if not _offer["left"]:
                _offer.clear()
                raise ValueError("Too many wrong codes. Make a new one in RioFlow on your PC.")
            raise ValueError("That code isn't right.")
        _offer.clear()
        return add(name)


def remove(did: str):
    with _lock:
        if not any(d["id"] == did for d in _load()):
            raise KeyError(did)
        _save([d for d in _load() if d["id"] != did])


def sign_out(person: str, keep: str = ""):
    """Every device of one person, except the one with this id."""
    with _lock:
        _save([d for d in _load() if d.get("person", "") != person or d["id"] == keep])
