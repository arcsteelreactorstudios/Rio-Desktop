"""Messages that reach the user when they aren't looking: by the clock on the PC, and on the phone.

RioFlow needs an answer, RioFlow is done, or RioFlow itself has something to say (the notify_user tool). The tray shows them on the
PC (desktop/tray.py); the phone app keeps a request open for them (/api/notices) and shows them as notifications.
"""
from __future__ import annotations

import ctypes
import threading
import time

from desktop import chats, engine, tasks

KEEP = 50
AWAY = 120                                     # seconds without mouse or keyboard: the user isn't at the PC
_items: list[dict] = []
_lock = threading.Lock()


def push(kind: str, title: str, text: str, chat: str = "", pc: bool = True, picture: str = "") -> dict:
    """kind: "needs" (the user has to do something), "done" or "message". pc: show it on the PC as well.
    picture: a file that goes along to the messengers."""
    with _lock:
        nid = max(int(time.time() * 1000), _items[-1]["id"] + 1 if _items else 0)      # goes on rising after a restart
        item = {"id": nid, "kind": kind, "title": title[:100], "text": text[:500], "chat": chat, "pc": pc, "picture": picture, "who": chats.owner(chat) or "" if chat else ""}
        _items.append(item)
        del _items[:-KEEP]
        return item


def since(after: int, who: str = "") -> list[dict]:
    """One person's messages; the ones that belong to no chat are the admin's."""
    with _lock:
        return [n for n in _items if n["id"] > after and n["who"] == who]


def latest() -> int:
    with _lock:
        return _items[-1]["id"] if _items else int(time.time() * 1000) - 1


class _Input(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("at", ctypes.c_uint)]


def idle() -> float:
    """Seconds since the mouse or keyboard was last used."""
    info = _Input(ctypes.sizeof(_Input))
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return ((ctypes.windll.kernel32.GetTickCount() - info.at) & 0xFFFFFFFF) / 1000


def _title(cid: str) -> str:
    try:
        return chats.load_chat(cid)["title"] or "RioFlow"
    except (KeyError, OSError, ValueError):
        return "RioFlow"


class Watcher:
    """Notices what the user should hear about. Asked again and again by the tray."""

    def __init__(self):
        self.asked, self.working = set(), {}

    def look(self, hidden: bool):
        """hidden: RioFlow's window isn't open, so nothing on the PC shows it."""
        away = hidden or idle() > AWAY
        runs = {r.chat_id: r for r in list(engine.RUNS.values()) if not r.done}
        for cid, run in runs.items():
            for aid in list(run.approvals):
                if aid not in self.asked:
                    self.asked.add(aid)
                    push("needs", "RioFlow needs you", _title(cid), cid, pc=away or run.alone)
        for cid in set(self.working) - set(runs):
            run = self.working[cid]
            if run.alone in ("helper", "plan"):
                continue                       # its chat or its plan gets the report
            if (away or run.alone or chats.owner(cid)) and not run.cancel.is_set() and not tasks.waking(cid) and not engine.helpers(cid):      # else it goes on by itself later
                push("done", {"task": "Scheduled task finished", "automation": "Automation finished"}.get(run.alone, "RioFlow has finished"), _title(cid), cid)
        self.working = runs
