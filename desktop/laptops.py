"""Working on another computer: files, commands and apps of a laptop whose user switched that on in RioFlow Companion.

The laptop always asks, RioFlow never connects to it: its helper program (packaging/companion/helper.py) signs in with the
laptop's own device key (desktop/devices.py) and fetches what to do. It only does so while the switch on the laptop is on, and
the user there can end it at any moment. A chat with a "computer" does everything in FAR there; the model itself, the browser
pane and the connected programs stay on this PC.
"""
from __future__ import annotations

import base64
import tempfile
import threading
import time
import uuid
from pathlib import Path

from desktop import chats, config, devices

APPS = {"desktop_snapshot", "desktop_look", "desktop_click", "desktop_type", "desktop_press_keys", "desktop_scroll", "desktop_focus_window", "launch_app"}
FAR = {"Read", "Write", "Edit", "Glob", "Grep", "Bash", "PowerShell", "BashOutput", "KillShell", "run_python"} | APPS
TOO_LONG = 110                                  # seconds for something in a window there; its own limit is shorter
HOLD, GONE = 20, 45                             # seconds a laptop waits for work at a time, and after which it counts as away
_all: dict[str, "Laptop"] = {}
_sky = ""                                       # the laptop that Sky Wave is on for


class Away(RuntimeError):
    pass


class Laptop:
    def __init__(self, lid: str, session: str, home: str, version: str):
        self.id, self.session, self.home, self.version = lid, session, home, version
        self.news = threading.Condition()
        self.jobs: dict[str, dict] = {}         # not fetched for sure yet
        self.waiting: dict[str, dict] = {}      # id -> {"done": Event, "answer"}
        self.cancel: set[str] = set()
        self.seen, self.over = time.time(), ""

    def here(self) -> bool:
        return not self.over and time.time() - self.seen < GONE

    def end(self, why: str):
        with self.news:
            self.over = why
            for box in self.waiting.values():
                box["answer"] = {"error": why}
                box["done"].set()
            self.jobs.clear()
            self.news.notify_all()


# ===================================================================== what the app asks
def name(lid: str) -> str:
    return next((d["name"] for d in devices.public() if d["id"] == lid), "a laptop that was removed") if lid else "this PC"


def public() -> list[dict]:
    """Every computer that let RioFlow work on it since RioFlow started, and whether it does now."""
    return [{"id": x.id, "name": name(x.id), "home": x.home, "on": x.here()} for x in list(_all.values()) if any(d["id"] == x.id for d in devices.public())]


def _need(lid: str) -> Laptop:
    x = _all.get(lid)
    if not x or not x.here():
        raise Away(f"RioFlow can't work on {name(lid)} right now. There, RioFlow Companion has to be open, connected, and allowed to use the computer "
                   "(the switch at the bottom of its window). Nothing was done, and nothing was done on this PC instead.")
    return x


def call(lid: str, tool: str, args: dict, cwd: str = "", chat: str = "", stopped=lambda: False):
    """Have the laptop do one thing and wait for its answer. RuntimeError when it can't."""
    x, jid = _need(lid), uuid.uuid4().hex
    box = {"done": threading.Event(), "answer": None}
    with x.news:
        if x.over:
            raise Away(x.over)
        x.waiting[jid] = box
        x.jobs[jid] = {"id": jid, "tool": tool, "args": args, "cwd": cwd or x.home, "chat": chat}
        x.news.notify_all()
    end = time.time() + TOO_LONG + len(str(args.get("text") or "")) / 50 if tool in APPS else None
    try:
        while not box["done"].wait(0.2):
            if end and time.time() > end:
                raise RuntimeError(f"{name(lid)} didn't finish this: a program there is probably frozen. It is not known whether it was done. Tell the user to look at that "
                                   "program, and to close RioFlow Companion there and open it again if this keeps happening.")
            if stopped():
                with x.news:
                    x.jobs.pop(jid, None)
                    x.cancel.add(jid)
                    x.news.notify_all()
                raise RuntimeError("Stopped by the user.")
            if not x.here():
                raise Away(f"The connection to {name(lid)} was lost. It is not known whether this was done there: check before you do it again.")
    finally:
        x.waiting.pop(jid, None)
    answer = box["answer"] or {}
    if answer.get("error"):
        raise RuntimeError(str(answer["error"])[:2000])
    return answer.get("out")


def known(lid: str) -> str:
    """The id of a computer that is signed in, whether or not it can be used right now."""
    if not any(d["id"] == lid and not d["person"] for d in devices.public()):
        raise ValueError("That computer isn't connected to RioFlow any more.")
    return lid


def move(chat: dict, lid: str, path: str = "") -> dict:
    """The changes that make a chat work on another computer (lid "": this PC), in this folder there."""
    if lid:
        return {"computer": known(lid), "cwd": folder(lid, path)}
    path = path or config.load()["default_cwd"]
    if not Path(path).is_dir():
        raise ValueError(f"folder does not exist: {path}")
    return {"computer": "", "cwd": path}


def home(lid: str) -> str:
    """The folder of the user there, "" when that laptop hasn't been here since RioFlow started."""
    return _all[lid].home if lid in _all else ""


def sky_on() -> str:
    return _sky


def folder(lid: str, path: str = "") -> str:
    """The folder a chat works in there; the user's own folder when none is given."""
    x = _need(lid)
    return call(lid, "folder", {"path": path}) if path else x.home


def use(ctx, tool: str, args: dict):
    """One of the FAR tools, for a chat that works on a laptop."""
    try:
        out = call(ctx.computer, tool, args, ctx.cwd, ctx.chat_id, ctx.stopped)
    except RuntimeError as exc:
        if "bad arguments" in str(exc) and "name" in args and len(args) > 1:            # Companion before 1.5.1 can't check names
            return use(ctx, tool, {k: v for k, v in args.items() if k != "name"})
        if "KeyError" in str(exc) and tool == "desktop_look" or "bad arguments" in str(exc) and ("px" in args or "name" in args):
            raise RuntimeError(f"RioFlow Companion on {name(ctx.computer)} is too old for pictures of windows. Tell the user to update it.") from None
        raise
    if isinstance(out, dict) and "file" in out and "data" in out:          # a picture or document: this PC knows how to read it
        from desktop import tools
        with tempfile.TemporaryDirectory(prefix="rio-far-") as t:
            path = Path(t) / Path(out["file"]).name
            path.write_bytes(base64.b64decode(out["data"]))
            got = tools.t_read(ctx, str(path), args.get("offset"), args.get("limit"))
        return {**got, **{k: v for k, v in out.items() if k != "data"}} if isinstance(got, dict) and "file" in got else got
    return out


def sky(lid: str, on: bool):
    """Sky Wave begins or ends on a laptop, which shows that to its user."""
    global _sky
    if _sky and _sky != lid or not on:
        was, _sky = _sky, ""
        x = _all.get(was)
        if x and x.here():
            with x.news:                        # nobody waits for the answer
                jid = uuid.uuid4().hex
                x.jobs[jid] = {"id": jid, "tool": "sky", "args": {"on": False}, "cwd": "", "chat": ""}
                x.news.notify_all()
    if on:
        call(lid, "sky", {"on": True})
        _sky = lid


def frame(lid: str) -> bytes:
    return base64.b64decode(call(lid, "frame", {}))


# ===================================================================== what the laptop asks
def _own(lid: str, session: str) -> Laptop:
    x = _all.get(lid)
    if not x or x.session != session or x.over:
        raise RuntimeError("start again")       # RioFlow restarted, or the switch was turned off and on
    x.seen = time.time()
    return x


def hello(lid: str, home: str, version: str) -> dict:
    old = _all.get(lid)
    if _sky == lid:                             # the user there has to see it begin again
        from desktop import engine
        engine.stop_skywave()
    if old:
        old.end(f"{name(lid)} started again in the middle of this. Check what was done there.")
    x = _all[lid] = Laptop(lid, uuid.uuid4().hex, str(home)[:500], str(version)[:20])
    return {"session": x.session, "name": name(lid)}


def fetch(lid: str, session: str, got: list) -> dict:
    """What to do next. got: the jobs that arrived last time; one whose way got lost is sent again."""
    x = _own(lid, session)
    until = time.time() + HOLD
    with x.news:
        for jid in got or []:
            x.jobs.pop(str(jid), None)
        while not x.jobs and not x.cancel and not x.over and time.time() < until:
            x.news.wait(until - time.time())
        x.seen = time.time()
        if x.over:
            raise RuntimeError("start again")
        stop, x.cancel = sorted(x.cancel), set()
        return {"jobs": list(x.jobs.values()), "cancel": stop}


def done(lid: str, session: str, jid: str, answer: dict):
    x = _own(lid, session)
    with x.news:
        x.jobs.pop(jid, None)
        if box := x.waiting.get(jid):
            box["answer"] = {k: answer.get(k) for k in ("out", "error")}
            box["done"].set()


def woke(lid: str, session: str, chat: str, sid: str, command: str, text: str):
    """A background command there has news for the chat that started it."""
    _own(lid, session)
    from desktop import engine                  # it imports this module
    if chats.load_chat(chat).get("computer") != lid:
        raise KeyError("that chat")             # a laptop can only speak to chats that work on it
    engine.wake(chat, "command", str(sid)[:40], str(command)[:2000], str(text)[-4000:])


def bye(lid: str, session: str):
    """The user there switched it off, or closed RioFlow Companion."""
    x = _own(lid, session)
    x.end(f"The user stopped RioFlow on {name(lid)}. Don't try again there: say so and wait for the user.")
    if _sky == lid:
        from desktop import engine
        engine.stop_skywave()
