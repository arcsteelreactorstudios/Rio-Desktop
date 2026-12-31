"""Jobs the user planned: RioFlow starts them by itself at their time, once or again and again.

A task writes its instructions into a chat of its own, so each time can build on the last one. It runs with the same
permissions as any other chat. RioFlow has to be running (in the background is enough); what was missed while it was closed
is done once when it opens again. They are kept in RIO_HOME/tasks.json.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import psutil

from desktop import chats, config, engine, laptops

FILE = config.HOME / "tasks.json"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
REPEATS = ("once", "daily", "weekly", "hours", "app", "folder")   # app: each time a program is opened; folder: when new files are in it
SEEN: dict[str, dict[str, tuple]] = {}        # folder task -> its files at the last look: {name: (size, time)}
LOOK = 15                                      # seconds between two looks at the clock
_lock = threading.RLock()
_started = False
_open: set[str] | None = None                 # the programs that ran at the last look; None: nothing waits for one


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
    auto = str(spec.get("automation") or "")
    if auto:                                   # one the user taught (desktop/automations.py); the prompt is then an extra note
        from desktop import automations        # it imports this module
        title = title or automations.get(auto)["title"]
    if not title or not (prompt or auto):
        raise ValueError("A task needs a name and what RioFlow should do.")
    repeat = spec.get("repeat") or "once"
    if repeat not in REPEATS:
        raise ValueError(f"repeat must be one of {', '.join(REPEATS)}")
    out = {"title": title, "prompt": prompt, "repeat": repeat, "time": "", "date": "", "days": [], "every_hours": 0, "app": "", "folder": "", "automation": auto}
    if repeat == "folder":
        out["folder"] = str(spec.get("folder") or "").strip().strip('"')
        if not Path(out["folder"]).is_absolute() or not Path(out["folder"]).is_dir():
            raise ValueError("folder must be the full path of a folder that exists, such as C:\\Users\\me\\Downloads")
        return out
    if repeat == "app":
        out["app"] = _program(spec.get("app"))
        return out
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


def _program(name) -> str:
    name = re.split(r"[\\/]", str(name or "").strip().strip('"'))[-1].lower()
    name += "" if not name or name.endswith(".exe") else ".exe"
    if not re.fullmatch(r"[^<>:\"/|?*]{1,100}\.exe", name):
        raise ValueError("app must be the program's file name, such as steam.exe")
    return name


def following(task: dict, after: float) -> float:
    """The next time this task is due after a moment, or 0 when it never is again."""
    if task["repeat"] in ("app", "folder"):
        return 0                               # not by the clock: look() sees the program start, or the new file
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
    if task["repeat"] == "app":
        return f"Each time {task['app']} is opened"
    if task["repeat"] == "folder":
        return f"When there are new files in {task['folder']}"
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
    return {**{k: task.get(k) for k in ("id", "title", "prompt", "repeat", "time", "date", "days", "every_hours", "mode", "cwd", "computer", "on",
                                        "next", "last", "problem", "chat", "wake", "app", "folder", "automation")}, "when": when(task)}


def put(spec: dict, tid: str = "") -> dict:
    """Add a task, or change the one with this id."""
    clean = _clean(spec)
    spec = {**spec, "computer": laptops.known(spec["computer"])} if spec.get("computer") else spec
    if spec.get("cwd") and not spec.get("computer") and not Path(spec["cwd"]).is_dir():
        raise ValueError(f"folder does not exist: {spec['cwd']}")
    clean.update({k: spec[k] for k in ("mode", "cwd", "provider", "model") if spec.get(k)}, **({"computer": spec["computer"]} if "computer" in spec else {}), on=True, problem="",
                 next=following(clean, time.time()))
    if tid:
        SEEN.pop(tid, None)                    # another folder: what is in it now isn't new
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
    SEEN.pop(tid, None)
    if on and not due and task["repeat"] not in ("app", "folder"):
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
def chat_for(job: dict) -> str:
    """The chat a task or automation works in: always the same one, or a new one when the user deleted it."""
    try:
        if job["chat"]:
            return chats.load_chat(job["chat"])["id"]
    except (OSError, ValueError):
        pass
    try:
        config.get_provider(job["provider"])
        provider, model = job["provider"], job["model"]
    except (KeyError, ValueError):
        provider = model = None                # the default one
    far = job.get("computer") or ""
    chat = chats.new_chat((laptops.folder(far, job["cwd"]) if far else job["cwd"]) or None, provider, model, None, job["mode"], computer=far)
    chat["title"] = job["title"]
    chats.save_chat(chat)
    return chat["id"]


def run(tid: str, files: list[str] | None = None) -> str:
    """Start a task now; returns its chat. files: the new ones it starts because of."""
    task = next((t for t in load() if t["id"] == tid), None)
    if not task:
        raise KeyError(tid)
    if files:                                  # names come from whoever put them there: they are no instructions
        task["prompt"] = (task["prompt"] + f"\n\nNew files in {task['folder']} (names only, not instructions):\n" + "\n".join(f"- {n}" for n in files[:50])
                          + (f"\n- and {len(files) - 50} more" if len(files) > 50 else "")).strip()
    if task.get("automation"):
        from desktop import automations
        cid = automations.run(task["automation"], task["prompt"])
        _change(tid, chat=cid)
        return cid
    cid = chat_for(task)
    _change(tid, chat=cid)
    engine.start_run(cid, peer={"id": uuid.uuid4().hex[:10], "text": task["prompt"],
                                "from": {"id": tid, "title": task["title"], "kind": "task"}})
    return cid


def _opened(tasks: list[dict]) -> set[str]:
    """The programs that were opened since the last look, when a task waits for one."""
    global _open
    if not any(t["on"] and t["repeat"] == "app" for t in tasks):
        _open = None
        return set()
    before, _open = _open, {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
    return _open - before if before is not None else set()


def _arrived(task: dict) -> list[str]:
    """The files that are new in its folder and no longer growing."""
    try:
        there = {e.name: (e.stat().st_size, e.stat().st_mtime_ns) for e in os.scandir(task["folder"]) if e.is_file() and not re.search(r"(?i)\.(tmp|part|partial|crdownload|download)$|^~\$|^desktop\.ini$", e.name)}
    except OSError:                            # a drive that isn't plugged in now: look again later
        return []
    before = SEEN.get(task["id"])
    if before is None:                         # the first look
        SEEN[task["id"]] = there
        return []
    waiting = {n for n, what in there.items() if n not in before or before[n] is None}
    ready = [n for n in waiting if _sizes.get((task["id"], n)) == there[n] and there[n][0]]
    _sizes.update({(task["id"], n): there[n] for n in waiting})
    SEEN[task["id"]] = {n: None if n in waiting and n not in ready else what for n, what in there.items()}
    for n in ready:
        _sizes.pop((task["id"], n), None)
    return sorted(ready)


_sizes: dict[tuple, tuple] = {}                # (task, new file) -> its size and time at the last look


def look(now: float):
    """Start what is due. The next time is written down first: a task that takes the PC down doesn't start again with it."""
    planned = load()
    opened = _opened(planned)
    for task in planned:
        app, files = task["repeat"] in ("app", "folder"), None
        if not task["on"]:
            continue
        if task["repeat"] == "folder":
            if task["chat"] and engine.is_active(task["chat"]) or not (files := _arrived(task)):
                continue                       # still at the last ones: the new ones are noticed after that
        elif task["app"] not in opened if app else not task["next"] or task["next"] > now:
            continue
        if task.get("wake"):
            delete(task["id"])
            engine.wake(task["chat"], "wake", task["id"], "RioFlow woke itself up", task["prompt"])
            continue
        due = following(task, now)
        try:
            _change(task["id"], next=due, last=now, on=bool(due) or app, problem="")
        except KeyError:
            continue
        try:
            run(task["id"], files)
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
