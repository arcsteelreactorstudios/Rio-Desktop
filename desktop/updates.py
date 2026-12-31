"""RioFlow updating itself from its releases page on GitHub.

Every release carries update.signed (packaging/release.py): what the newest version is, signed with a key that only the maker has. Nothing is
downloaded or started that this signature doesn't cover, so neither the network nor someone in the GitHub account can put a program here.
The update is installed when nothing is running and nobody is using RioFlow. Setup closes RioFlow and opens it again.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from desktop import automations, compare, config, engine, knowledge, notices, plans, safety, share, study
from desktop.kalibridge import KALI
from desktop.remote import REMOTE

RELEASES = "https://github.com/arcsteelreactorstudios/RioFlow/releases"
KEY = rsa.RSAPublicNumbers(65537, int(                     # also in packaging/companion/Companion.cs
    "ae2920da30a06a0c76af3ea65a61b46f2185e3153cae582646b7195271e5cf5bf84612c50419493fce06dae7deb98e775d2128418f4f27b0421c9ded9eec32ed"
    "165250a29dab851eaddd9f8b89c2313d49339a351a89564e90f3ae69ebc98fd05139943bb923e5a516c5c6ef1f28e38c778b200772ef58ff91f0288b1b2f2830"
    "669191402bfa6993e85ab74f145ed31170c5b56cd1478593ebe841a835067bdfac5e340b4317e4d6f62d7afd6ddafed4dc06b3106ed6dbc0a93679158fc39a39"
    "86fb26fa23d31cc28667306770ce7c8d36f7b9b199cbb5ea27beea305e45f178c336ed5f4a11f0885fcc01aec536a42a6cce37fef46d577de271982f6c576284"
    "59c6179a221388d8f4b6befd2e49fed28b5e298695a059f885f2c20ed11da2b6c5e0ed4d60a2731de5da001a7693559d1ed30ca5bef21badf15f66e248b5f1bb"
    "cc285f31f19908bc2572298f70af9b4063093c83830f190b3a12e16b4f0d6ab7d9bbdfe0787a3bda9e7acb9461d1dab1537519eab3a38bf9b421b4bc3a2be01b", 16)).public_key()
DIR = config.HOME / "updates"
TRIED = DIR / "tried.json"                     # {"version", "times"}: an installation that was started
FLAG = "--updated"                             # how setup opens RioFlow again: in the background when it was there before
EVERY = 6 * 3600                               # seconds between two looks
QUIET = 10 * 60                                # nothing has run for this long, and nobody was at the window
TRIES = 2                                      # a version that couldn't be installed this often waits for the user
PATIENCE = 180                                 # setup should have closed RioFlow by then

_lock = threading.Lock()
_status = {"state": "", "new": "", "problem": ""}      # state: "", checking, downloading, ready, installing
_tray = None


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))


def read(data: bytes) -> dict:
    """What update.signed says, when the signature is right. ValueError otherwise."""
    try:
        signature, text = data.split(b"\n", 1)
        KEY.verify(base64.b64decode(signature, validate=True), text, padding.PKCS1v15(), hashes.SHA256())
    except (ValueError, InvalidSignature):
        raise ValueError("The update isn't signed by RioFlow's maker, so it was left alone.") from None
    about = json.loads(text)
    new = about["rioflow"]
    if not re.fullmatch(r"v[\d.]+", about["tag"]) or not re.fullmatch(r"\d+(\.\d+)+", new["version"]) or not re.fullmatch(r"[\w.-]+\.exe", new["file"]):
        raise ValueError("The update's description is damaged.")
    return about


def _right(file: Path, new: dict) -> bool:
    if not file.is_file() or file.stat().st_size != new["size"]:
        return False
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == new["sha256"]


def _fetch(url: str, most: int, put):
    with requests.get(url, stream=True, timeout=(15, 60), headers={"User-Agent": "RioFlow"}) as r:
        r.raise_for_status()
        got = 0
        for piece in r.iter_content(1 << 18):
            got += len(piece)
            if got > most:
                raise ValueError("The update is bigger than it should be.")
            put(piece)


def _look() -> dict | None:
    """The newest version, when it is newer than this one."""
    data = bytearray()
    _fetch(f"{RELEASES}/latest/download/update.signed", 20_000, data.extend)
    about = read(bytes(data))
    return about if _number(about["rioflow"]["version"]) > _number(config.VERSION) else None


def _say(state: str, problem: str = "", **more):
    _status.update(state=state, problem=problem, **more)


def _tidy(keep: str = ""):
    for file in [*DIR.glob("*.exe"), *DIR.glob("*.part")]:
        if file.name != keep:
            try:
                file.unlink()
            except OSError:
                pass                                       # setup is just ending: next time


def check() -> bool:
    """Look for a new version and download it. True when one is ready to be installed."""
    if _status["state"] == "installing" or not _lock.acquire(blocking=False):
        return False                                       # already looking, or installing
    was = "ready" if _status["state"] == "ready" else ""
    try:
        _say("checking")
        about = _look()
        _tidy(about["rioflow"]["file"] if about else "")
        if not about:
            _say("", new="")
            return False
        new = about["rioflow"]
        file = DIR / new["file"]
        if not _right(file, new):
            _say("downloading", new=new["version"])
            DIR.mkdir(exist_ok=True)
            part = file.with_suffix(".part")
            with part.open("wb") as f:
                _fetch(f"{RELEASES}/download/{about['tag']}/{new['file']}", new["size"], f.write)
            if not _right(part, new):
                part.unlink()
                raise ValueError("The update didn't arrive whole.")
            part.replace(file)
        _status["file"] = new
        _say("ready", new=new["version"])
        return True
    except requests.RequestException:
        _say(was, "GitHub can't be reached at the moment.")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        _say("", str(exc) if type(exc) is ValueError else f"The update couldn't be fetched ({type(exc).__name__}).")
    finally:
        _lock.release()
    return False


# ===================================================================== installing
def working() -> str:
    """What closing RioFlow now would break off, or ""."""
    if any(not r.done for r in list(engine.RUNS.values())):
        return "a chat"
    if any(s["status"] == "running" for cid in list(engine.SHELLS) for s in engine.shells(cid)):
        return "a command in the background"
    if plans._drivers:
        return "a plan"
    if automations._studies:
        return "a video"
    if knowledge._now["source"]:
        return "Knowledge"
    if any(i["state"] in ("waiting", "working") for i in study.every()):
        return "Study"
    if any(a["state"] in ("waiting", "writing") for job in list(compare._all.values()) for a in job["answers"]):
        return "a comparison"
    if share._requests:
        return "a request of another program"
    if KALI.busy:
        return "KaliBridge"
    return "the remote control" if REMOTE.on else ""


def _tried() -> dict:
    try:
        return json.loads(TRIED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _stuck() -> bool:
    tried = _tried()
    return tried.get("version") == _status["new"] and tried.get("times", 0) >= TRIES


def install():
    """Start setup, which closes RioFlow. Returns at once."""
    if not _tray:
        raise ValueError("Only the installed RioFlow can update itself.")
    if _status["state"] != "ready":
        raise RuntimeError("There is no update to install.")
    if what := working():
        raise RuntimeError(f"RioFlow is still working on {what}. The update is installed when that is done.")
    if not _lock.acquire(blocking=False):
        raise RuntimeError("RioFlow is looking for updates. Try again in a moment.")
    try:
        new = _status["file"]
        file = DIR / new["file"]
        if not _right(file, new):
            _say("", "The downloaded update was changed or deleted. RioFlow gets it again.")
            raise RuntimeError(_status["problem"])
        before = _tried()
        TRIED.write_text(json.dumps({"version": new["version"], "times": 1 + (before.get("times", 0) if before.get("version") == new["version"] else 0)}), encoding="utf-8")
        _say("installing")
        # the new RioFlow must not take this one's unpacked files for its own (PyInstaller)
        subprocess.Popen([str(file), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/MERGETASKS=!desktopicon,!kalibridge",
                          f"/UPDATE={'hidden' if _tray.hidden else 'window'}"], cwd=DIR, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError as exc:
        _say("ready", f"Setup couldn't start: {exc.strerror}")
        raise RuntimeError(_status["problem"]) from None
    finally:
        _lock.release()
    threading.Thread(target=_still_here, daemon=True, name="update-wait").start()


def _still_here():
    time.sleep(PATIENCE)
    _say("ready", "The update couldn't be installed. Quit RioFlow, then run the setup from its page on GitHub.")


def _after():
    """Say it when this start is the first one of a new version."""
    tried = _tried()
    if tried and _number(tried["version"]) <= _number(config.VERSION):
        TRIED.unlink()
        if tried["version"] == config.VERSION:
            notices.push("message", "RioFlow was updated", f"This is version {config.VERSION} now.")


def _watch():
    looked, quiet = 0.0, time.monotonic()
    time.sleep(15)                                         # the icon by the clock has to be there for the message
    try:
        _after()
    except (OSError, ValueError, KeyError) as exc:
        print(f"updates: {type(exc).__name__}: {exc}", flush=True)
    time.sleep(45)                                         # after the start there is enough to do
    while True:
        try:
            looked, quiet = _step(looked, quiet)
        except Exception as exc:                           # one bad moment must not end the updates for good
            print(f"updates: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(30)


def _step(looked: float, quiet: float) -> tuple[float, float]:
    if config.load()["auto_update"]:
        if not looked or time.monotonic() - looked > EVERY:
            looked = time.monotonic()
            if not check() and _status["problem"]:
                looked -= EVERY - 1800                 # no connection, perhaps: again in half an hour
        if working() or safety.full_screen() or not (_tray.hidden or notices.idle() > QUIET):
            quiet = time.monotonic()
        if _status["state"] == "ready" and not _stuck() and time.monotonic() - quiet > QUIET and not _tray.unsent():
            try:
                install()
            except RuntimeError:
                pass                                   # something began just now: later
    return looked, quiet


def begin(tray):
    """With the window of the installed app (desktop/main.py)."""
    global _tray
    if not config.FROZEN:
        return
    _tray = tray
    threading.Thread(target=_watch, daemon=True, name="updates").start()


def public() -> dict:
    return {"version": config.VERSION, "can": bool(_tray), "auto": config.load()["auto_update"], "working": working() if _status["state"] == "ready" else "",
            "stuck": _stuck(), **{k: _status[k] for k in ("state", "new", "problem")}}
