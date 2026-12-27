"""Jobs the user planned: RioFlow starts them by itself at their time, once or again and again.

A task writes its instructions into a chat of its own, so each time can build on the last one. It runs with the same
permissions as any other chat. RioFlow has to be running (in the background is enough); what was missed while it was closed
is done once when it opens again. They are kept in RIO_HOME/tasks.json.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
import uuid
from pathlib import Path

from desktop import chats, config, engine

FILE = config.HOME / "tasks.json"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
REPEATS = ("once", "daily", "weekly", "hours")
LOOK = 15                                      # seconds between two looks at the clock
_lock = threading.RLock()
_started = False


def load() -> list[dict]:
    try:
        return config.patiently(lambda: json.loads(FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _save(tasks: list[dict]):
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(FILE))


def _change(tid: str, **changes) -> dict:
    with _lock:
        tasks = load()
        task = next((t for t in tasks if t["id"] == tid), None)
        if not task:
            raise KeyError(tid)
        task.update(changes)
        _save(tasks)
        return task


# ===================================================================== when
def _clean(spec: dict) -> dict:
    """Check what the user or the model asked for; a ValueError says what is wrong."""
    title, prompt = " ".join(str(spec.get("title") or "").split())[:80], str(spec.get("prompt") or "").strip()[:20000]
    if not title or not prompt:
        raise ValueError("A task needs a name and what RioFlow should do.")
    repeat = spec.get("repeat") or "once"
    if repeat not in REPEATS:
        raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
    out = {"title": title, "prompt": prompt, "repeat": repeat, "time": "", "date": "", "days": [], "every_hours": 0}
    if repeat == "hours":
        try:
            out["every_hours"] = float(spec.get("every_hours") or 0)
        except (TypeError, ValueError):
            out["every_hours"] = 0
        if not 0.25 <= out["every_hours"] <= 720:
            raise ValueError("every_hours must be between 0.25 (15 minutes) and 720 (30 days)")
        return out
    try:
        out["time"] = dt.datetime.strptime(str(spec.get("time") or ""), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise ValueError("time must look like 09:30 (24 hours)") from None
    if repeat == "once":
        try:
            out["date"] = dt.date.fromisoformat(str(spec.get("date") or dt.date.today())).isoformat()
        except ValueError:
            raise ValueError("date must look like 2026-12-31") from None
        if not following(out, time.time()):
            raise ValueError("That time is already over.")
    if repeat == "weekly":
        days = spec.get("days")
        days = {str(d).strip().lower()[:3] for d in ([days] if isinstance(days, str) else days or [])}
        out["days"] = [d for d in DAYS if d in days]
        if not out["days"] or len(out["days"]) != len(days):
            raise ValueError("days must be a list of weekdays such as [\"mon\", \"thu\"]")
    return out


def following(task: dict, after: float) -> float:
    """The next time this task is due after a moment, or 0 when it never is again."""
    if task["repeat"] == "hours":
        return after + task["every_hours"] * 3600
    at = dt.time.fromisoformat(task["time"])
    if task["repeat"] == "once":
        due = dt.datetime.combine(dt.date.fromisoformat(task["date"]), at).timestamp()
        return due if due > after else 0
    first = dt.datetime.fromtimestamp(after).date()
    for n in range(8):                         # by the calendar, so 09:00 stays 09:00 when the clocks change
        day = first + dt.timedelta(days=n)
        due = dt.datetime.combine(day, at).timestamp()
        if due > after and (task["repeat"] == "daily" or DAYS[day.weekday()] in task["days"]):
            return due
    return 0


def when(task: dict) -> str:
    """In words, for the user."""
    if task["repeat"] == "hours":
        n = task["every_hours"]
        return "Every hour" if n == 1 else f"Every {n * 60:g} minutes" if n < 1 else f"Every {n:g} hours"
    if task["repeat"] == "once":
        return f"Once, {dt.date.fromisoformat(task['date']):%a %d %b %Y} at {task['time']}"
    return ("Every day" if task["repeat"] == "daily" else "Every " + ", ".join(d.capitalize() for d in task["days"])) + f" at {task['time']}"


def described(spec: dict) -> str:
    """When a task that is only asked for would run, or what is wrong with it."""
    try:
        return when(_clean(spec))
    except ValueError as exc:
        return str(exc)


# ===================================================================== the user's and the model's changes
def public(task: dict) -> dict:
    return {**{k: task.get(k) for k in ("id", "title", "prompt", "repeat", "time", "date", "days", "every_hours", "mode", "cwd", "on",
                                        "next", "last", "problem", "chat", "wake")}, "when": when(task)}


def put(spec: dict, tid: str = "") -> dict:
    """Add a task, or change the one with this id."""
    clean = _clean(spec)
    if spec.get("cwd") and not Path(spec["cwd"]).is_dir():
        raise ValueError(f"folder does not exist: {spec['cwd']}")
    clean.update({k: spec[k] for k in ("mode", "cwd", "provider", "model") if spec.get(k)}, on=True, problem="",
                 next=following(clean, time.time()))
    if tid:
        if any(t["id"] == tid and t.get("wake") for t in load()):
            raise ValueError("This is RioFlow's own wake-up. You can delete it, but not change it.")
        return public(_change(tid, **clean))
    with _lock:
        task = {"id": uuid.uuid4().hex[:10], "mode": "code", "cwd": "", "provider": "", "model": "", "chat": "", "last": 0, **clean}
        _save([*load(), task])
    return public(task)


def switch(tid: str, on: bool) -> dict:
    task = next((t for t in load() if t["id"] == tid), None)
    if not task:
        raise KeyError(tid)
    due = following(task, time.time()) if on else 0
    if on and not due:
        raise ValueError("That time is over. Edit the task and choose a new one.")
    return public(_change(tid, on=on, next=due, problem=""))


def wake_me(chat: dict, minutes: float, note: str) -> dict:
    """RioFlow asks to go on by itself in this chat later. One per chat: a new one replaces the old one."""
    note, minutes = str(note).strip()[:4000], float(minutes)
    if not note or not 1 <= minutes <= 10080:
        raise ValueError("wake_me needs a note, and minutes between 1 and 10080 (7 days)")
    due = dt.datetime.fromtimestamp(time.time() + minutes * 60)
    task = {"id": uuid.uuid4().hex[:10], "title": chat["title"], "prompt": note, "repeat": "once", "time": f"{due:%H:%M}", "date": f"{due:%Y-%m-%d}",
            "days": [], "every_hours": 0, "mode": chats.mode_of(chat), "cwd": chat["cwd"], "provider": "", "model": "", "chat": chat["id"],
            "last": 0, "problem": "", "on": True, "next": due.timestamp(), "wake": True}
    with _lock:
        _save([*(t for t in load() if not (t.get("wake") and t["chat"] == chat["id"])), task])
    return public(task)


def waking(chat_id: str) -> bool:
    return any(t.get("wake") and t["chat"] == chat_id for t in load())


def delete(tid: str) -> str:
    """Its chat stays."""
    with _lock:
        tasks = load()
        task = next((t for t in tasks if t["id"] == tid), None)
        if not task:
            raise KeyError(tid)
        _save([t for t in tasks if t["id"] != tid])
    return task["title"]


# ===================================================================== running
def run(tid: str) -> str:
    """Start a task now; returns its chat."""
    task = next((t for t in load() if t["id"] == tid), None)
    if not task:
        raise KeyError(tid)
    try:
        cid = chats.load_chat(task["chat"])["id"] if task["chat"] else ""
    except (OSError, ValueError):
        cid = ""                               # the user deleted that chat
    if not cid:
        try:
            config.get_provider(task["provider"])
            provider, model = task["provider"], task["model"]
        except (KeyError, ValueError):
            provider = model = None            # the default one
        chat = chats.new_chat(task["cwd"] or None, provider, model, None, task["mode"])
        chat["title"] = task["title"]
        chats.save_chat(chat)
        cid = chat["id"]
    _change(tid, chat=cid)
    engine.start_run(cid, peer={"id": uuid.uuid4().hex[:10], "text": task["prompt"],
                                "from": {"id": tid, "title": task["title"], "kind": "task"}})
    return cid


def look(now: float):
    """Start what is due. The next time is written down first: a task that takes the PC down doesn't start again with it."""
    for task in load():
        if not task["on"] or not task["next"] or task["next"] > now:
            continue
        if task.get("wake"):
            delete(task["id"])
            engine.wake(task["chat"], "wake", task["id"], "RioFlow woke itself up", task["prompt"])
            continue
        due = following(task, now)
        try:
            _change(task["id"], next=due, last=now, on=bool(due), problem="")
        except KeyError:
            continue
        try:
            run(task["id"])
        except Exception as exc:               # still busy with the last time, or its folder is gone
            busy = task["chat"] and engine.is_active(task["chat"])
            why = "Skipped: it was still working on the last time." if busy else f"It didn't start: {exc}"
            try:
                _change(task["id"], problem=why[:300])
            except KeyError:
                pass


def start():
    global _started
    if _started or config.ATTACH:
        return
    _started = True

    def watch():
        while True:
            time.sleep(LOOK)
            try:
                look(time.time())
            except Exception as exc:           # a full disk, a file held open: the next look tries again
                print(f"tasks: {type(exc).__name__}", flush=True)
    threading.Thread(target=watch, daemon=True, name="tasks").start()
