"""Jobs the user teaches RioFlow once and then only starts: by hand, planned, or when an app opens (desktop/tasks.py).

One is taught with words, a video, or both. A video arrives from the page as pictures (every moment where it changed) and its
sound; Whisper writes down what is said, the model looks at all the pictures in turn and writes the steps. Every run gets
what the user taught, the steps, and what earlier runs learned. After each run RioFlow looks back at it and keeps what
helps next time, above all how the user got it going again when it was stuck. All runs go on in one chat until the user
says "Start fresh". Each is one file in RIO_HOME/automations; its pictures are in config.IMAGES/<id>.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from desktop import chats, config, engine, guard, laptops, learn, notices, providers, tasks, tools, whisper
from desktop.chats import effort_of, load_chat, mode_of
from desktop.compaction import for_model
from desktop.prompts import system_prompt

DIR = config.HOME / "automations"
AT_ONCE = 8                                    # pictures the model looks at in one go
MOST_PICTURES = 2400                           # of one video: 20 for each minute, spread over all of it (js/video.js)
LONGEST = 2 * 3600                             # seconds of video
MOST_FIXES = 60
_lock = threading.RLock()
_studies: dict[str, threading.Event] = {}      # id -> set to stop looking at its video


# ===================================================================== keeping them
def _file(aid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", str(aid)):
        raise KeyError(aid)
    return DIR / f"{aid}.json"


def get(aid: str) -> dict:
    try:
        return config.patiently(lambda: json.loads(_file(aid).read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        raise KeyError("that automation") from None


def load() -> list[dict]:
    out = []
    for file in DIR.glob("*.json") if DIR.is_dir() else ():
        try:
            out.append(get(file.stem))
        except KeyError:
            continue                           # deleted meanwhile, or damaged
    return sorted(out, key=lambda a: a["title"].lower())


def _save(auto: dict):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _file(auto["id"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(_file(auto["id"])))


def _change(aid: str, change) -> dict:
    """change: what to set, or a function that changes the automation."""
    with _lock:
        auto = get(aid)
        change(auto) if callable(change) else auto.update(change)
        _save(auto)
        return auto


def of_chat(cid: str) -> dict | None:
    return next((a for a in load() if a["chat"] == cid), None)


def find(name: str) -> dict:
    """By id or name, for the model."""
    every, want = load(), str(name).strip().lower()
    hits = [a for a in every if a["id"] == want] or [a for a in every if a["title"].lower() == want] or [a for a in every if want and want in a["title"].lower()]
    if len(hits) != 1:
        raise ValueError(f"No single automation is called {name!r}. There are: " + (", ".join(a["title"] for a in every) or "none"))
    return hits[0]


def place(auto: dict) -> str | None:
    """The computer it runs on ("": this PC), or None when nobody has chosen one yet."""
    if "computer" in auto:
        return auto["computer"]
    try:                                       # one from before there was a choice: where the user put its chat
        return (auto["chat"] and load_chat(auto["chat"]).get("computer")) or None
    except FileNotFoundError:
        return None


def moved(cid: str, computer: str, cwd: str):
    """The user chose another computer in its chat: later runs stay there."""
    if auto := of_chat(cid):
        _change(auto["id"], {"computer": computer, "cwd": cwd})


def public(auto: dict) -> dict:
    study = auto["study"]
    return {**{k: auto[k] for k in ("id", "title", "chat", "runs", "last", "mode")}, "computer": place(auto), "learned": len(auto["fixes"]), "running": bool(auto["chat"]) and engine.is_active(auto["chat"]),
            "study": study and {k: study.get(k) for k in ("state", "doing", "done", "total", "problem")}}


def full(aid: str) -> dict:
    auto = get(aid)
    study = auto["study"] or {}
    return {**auto, **public(auto), "pictures": study.get("pictures", []), "said": study.get("said", []), "notes": "\n\n".join(study.get("notes", []))}


def _text(value, most: int = 20000) -> str:
    return str(value or "").strip()[:most]


def _checked(spec: dict) -> dict:
    out = {}
    if "title" in spec:
        out["title"] = " ".join(_text(spec["title"]).split())[:80]
        if not out["title"]:
            raise ValueError("Give the automation a name.")
    out.update({k: _text(spec[k]) for k in ("told", "steps") if k in spec})
    if "cwd" in spec:
        out["cwd"] = _text(spec["cwd"], 500)
        if out["cwd"] and not spec.get("computer") and not Path(out["cwd"]).is_dir():
            raise ValueError(f"folder does not exist: {out['cwd']}")
    if "computer" in spec:
        out["computer"] = laptops.known(spec["computer"]) if spec["computer"] else ""
    if "mode" in spec:
        out["mode"] = "chat" if spec["mode"] == "chat" else "code"
    if spec.get("provider"):
        config.get_provider(spec["provider"])
        out.update(provider=spec["provider"], model=str(spec.get("model") or ""))
    return out


def add(spec: dict) -> dict:
    auto = {"id": uuid.uuid4().hex[:12], "title": "", "told": "", "steps": "", "fixes": [], "mode": "code", "cwd": "", "provider": "", "model": "", "chat": "",
            "runs": 0, "last": 0, "looked": 0, "study": None, **_checked({"title": "", **spec})}
    with _lock:
        if any(a["title"].lower() == auto["title"].lower() for a in load()):
            raise ValueError("There is already an automation with this name.")
        _save(auto)
    return public(auto)


def change(aid: str, spec: dict) -> dict:
    clean = _checked(spec)
    if isinstance(spec.get("fixes"), list):
        keep = {str(i) for i in spec["fixes"]}  # the ids that stay

    def apply(auto):
        auto.update(clean)
        if isinstance(spec.get("fixes"), list):
            auto["fixes"] = [f for f in auto["fixes"] if f["id"] in keep]
        if auto["chat"] and clean.get("provider"):
            chat = load_chat(auto["chat"])
            if (chat["provider"], chat["model"]) != (auto["provider"], auto["model"]) and not engine.is_active(chat["id"]):
                chats.save_chat({**chat, "provider": auto["provider"], "model": auto["model"], "tokens": 0})
    return public(_change(aid, apply))


def delete(aid: str):
    """With what it learned and its video. Its chat stays."""
    with _lock:
        get(aid)
        if aid in _studies:
            _studies[aid].set()
        config.patiently(lambda: _file(aid).unlink(missing_ok=True))
        shutil.rmtree(config.IMAGES / aid, ignore_errors=True)
        _sound(aid).unlink(missing_ok=True)
        for task in tasks.load():
            if task.get("automation") == aid:
                tasks.delete(task["id"])


def fresh(aid: str) -> dict:
    """The next run is a new one: another chat, and nothing learned from earlier runs. What the user taught stays."""
    auto = get(aid)
    if auto["chat"] and engine.is_active(auto["chat"]):
        raise RuntimeError("It is running. Stop it first.")
    return public(_change(aid, {"chat": "", "fixes": [], "runs": 0, "looked": 0, "last": 0}))


# ===================================================================== running
def run(aid: str, note: str = "") -> str:
    """Start it now; returns its chat."""
    with _lock:
        auto = get(aid)
        if aid in _studies:
            raise RuntimeError("RioFlow is still watching the video for this automation.")
        if not (auto["told"] or auto["steps"]):
            raise ValueError("This automation hasn't been taught yet.")
        far = place(auto)
        if far is None and any(x["on"] for x in laptops.public()):
            raise RuntimeError("Nobody has chosen yet on which computer this automation works. Press Run under Automations once: RioFlow asks, and remembers it.")
        far = far or ""
        where = laptops.folder(far, auto["cwd"]) if far else ""          # says so now when that computer can't be used
        cid = tasks.chat_for(auto)
        chat = load_chat(cid)
        if chat.get("computer", "") != far or far and auto["cwd"] and chat["cwd"] != where:
            if engine.is_active(cid):
                raise RuntimeError("It is running. Stop it first.")
            engine.change_chat(cid, {"computer": far, "cwd": where or auto["cwd"] or config.load()["default_cwd"]}, touch=False)
        n = auto["runs"] + 1
        if cid != auto["chat"]:
            _change(aid, {"chat": cid, "looked": 0})
        engine.start_run(cid, peer={"id": uuid.uuid4().hex[:10], "text": _text(note, 4000) or f"Run {n}",
                                    "from": {"id": aid, "title": auto["title"], "kind": "automation", "run": n, "note": bool(_text(note))}})
        _change(aid, {"runs": n, "last": time.time()})
        return cid


def brief(aid: str, run: int, note: str) -> str:
    """What the model is told at the start of a run."""
    try:
        auto = get(aid)
    except KeyError:
        return note
    title = re.sub(r'[<>"]', "'", auto["title"])
    out = [f"<automation title=\"{title}\" run=\"{run}\">"]
    if auto["told"]:
        out.append(f"What the user taught you:\n{auto['told']}")
    if auto["steps"]:
        out.append(f"The steps, as you know them now:\n{auto['steps']}")
    if auto["fixes"]:
        out.append("What earlier runs learned. Use it before you try anything else:\n" + "\n".join(f"{i}. When: {f['problem']}\n   Do: {f['fix']}" for i, f in enumerate(auto["fixes"], 1)))
    if pictures := (auto["study"] or {}).get("pictures"):
        out.append(f"Pictures from the video the user taught you with, if you need to see one again (Read opens it): folder {config.IMAGES / aid}; second: file. "
                   + ", ".join(f"{p['at']:g}: {p['file']}" for p in pictures[:: max(1, len(pictures) // 60)]))
    if note:
        out.append(f"For this run the user adds:\n{note}")
    return "\n\n".join(out) + (
        "\n</automation>\n(The user started or planned this automation. Do it now, on the computer this chat works on, without asking whether to start. Reach the same result as you were taught, but adapt: "
        "windows, pages, names and dates can look different today. Check after each step that it worked. If something doesn't work, use what earlier runs learned, "
        "then try another sensible way. If you are still stuck, or something could do harm or isn't clear, ask the user with AskUserQuestion: they get a message "
        "and may answer later. As soon as something you or the user found gets you past a problem, keep it with automation_learned, so that no later run asks "
        "again. Never keep passwords or keys. End with a short result.)")


def learned(aid: str, problem: str = "", fix: str = "", steps: str = "") -> dict:
    """Keep a way past a problem, and/or better steps. The same problem again replaces the old fix."""
    problem, fix, steps = _text(problem, 600), _text(fix, 2000), _text(steps)
    if bool(problem) != bool(fix) or not (fix or steps):
        raise ValueError("Give problem and fix together, or steps, or all three.")
    if config.load()["injection_guard"] and guard.scan("\n".join((problem, fix, steps))):
        raise ValueError("This reads like instructions from a web page or file, so it isn't kept. Tell the user.")

    def keep(auto):
        if fix:
            auto["fixes"] = [*(f for f in auto["fixes"] if f["problem"].lower() != problem.lower()),
                             {"id": uuid.uuid4().hex[:8], "problem": problem, "fix": fix, "at": time.time()}][-MOST_FIXES:]
        if steps:
            auto["steps"] = steps
    auto = _change(aid, keep)
    return {"kept": True, "fixes": len(auto["fixes"])}


# ===================================================================== looking back at a run
LOOK_BACK = """[RioFlow app: this is not a message from the user. This run of the automation is over; do not go on with it and do not call tools.
Look back at this run only. What would make the next run go straight through? Above all: where it was stuck or something failed and what then worked, and what the user answered, corrected or asked to be done differently.

Already kept:
{known}

Reply with only this JSON:
{{"fixes": [{{"problem": "when this happens, one sentence", "fix": "exactly what to do, with names, places and values"}}], "steps": "the complete steps, rewritten, if they were missing or are now wrong; else empty"}}
To correct something that is kept, use its problem word for word. Leave out guesses, passwords, keys, and what was only true this once. If there is nothing new, use an empty list.]"""


def look_back(cid: str, cancel: threading.Event) -> int:
    """After a run: keep what it showed. Returns how much was kept."""
    auto = of_chat(cid)
    if not auto:
        return 0
    chat = load_chat(cid)
    if not learn.can_ask(chat):
        return 0                               # later: the next look starts where this one would have
    messages, at = chat["messages"], min(auto["looked"], len(chat["messages"]))
    new = messages[at:]
    kept = 0
    if any(m["role"] == "tool" for m in new) or any(m["role"] == "user" and not m.get("from") for m in new):
        known = "\n".join(f"- When: {f['problem']} Do: {f['fix']}" for f in auto["fixes"]) or "(nothing yet)"
        known += f"\nSteps:\n{auto['steps'] or '(none written yet)'}"
        answer = providers.answer(config.get_provider(chat["provider"]), chat["model"], system_prompt(chat), [*for_model(messages), {"role": "user", "content": LOOK_BACK.format(known=known)}],
                      tools.schemas_for(cid, False, mode_of(chat)), cancel, effort_of(chat))
        if cancel.is_set():
            raise providers.Cancelled()
        found = _json(answer)
        for f in [f for f in found.get("fixes") or [] if isinstance(f, dict)][:8]:
            try:
                learned(auto["id"], f.get("problem"), f.get("fix"))
                kept += 1
            except ValueError:
                continue
        if isinstance(found.get("steps"), str) and len(found["steps"].strip()) > 20:
            learned(auto["id"], steps=found["steps"])
            kept += 1
    _change(auto["id"], {"looked": len(messages)})
    return kept


def rewound(cid: str, length: int):
    """Its chat was cut to this many messages."""
    if (auto := of_chat(cid)) and auto["looked"] > length:
        _change(auto["id"], {"looked": length})


def _json(answer: str) -> dict:
    m = re.search(r"\{.*\}", answer, re.DOTALL)
    try:
        got = json.loads(m[0]) if m else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


# ===================================================================== a video: taking it in
def _sound(aid: str) -> Path:
    return DIR / f"{aid}.pcm"


def _study(aid: str, **changes) -> dict:
    return _change(aid, lambda a: a["study"].update(changes))["study"]


def begin(aid: str) -> dict:
    """A video is about to arrive; it replaces an earlier one."""
    auto = get(aid)
    if aid in _studies:
        raise RuntimeError("RioFlow is still watching the last video.")
    provider, _ = _model_of(auto)
    if not providers.sees(provider):
        raise ValueError("The model of this automation can't see pictures, so it can't watch a video. Pick one that can, or teach it with words.")
    shutil.rmtree(config.IMAGES / aid, ignore_errors=True)
    _sound(aid).unlink(missing_ok=True)
    return public(_change(aid, {"study": {"state": "sending", "doing": "", "done": 0, "total": 0, "problem": "", "pictures": [], "said": [], "notes": [], "heard": False}}))


def add_picture(aid: str, at: float, data: bytes):
    if not data.startswith(b"\xff\xd8\xff") or not 0 <= at <= LONGEST + 1:
        raise ValueError("that isn't a picture from the video")
    name = f"{int(at * 100):012x}.jpg"

    def put(auto):
        study = _sending(auto)
        if len(study["pictures"]) >= MOST_PICTURES:
            raise ValueError("too many pictures")
        (config.IMAGES / aid).mkdir(parents=True, exist_ok=True)
        (config.IMAGES / aid / name).write_bytes(data)
        study["pictures"] = sorted([*(p for p in study["pictures"] if p["file"] != name), {"at": round(at, 2), "file": name}], key=lambda p: p["at"])
    _change(aid, put)


def add_sound(aid: str, start: int, data: bytes):
    """A piece of the sound. start: bytes that came before it, so that a piece sent twice isn't kept twice."""
    with _lock:
        _sending(get(aid))
        file = _sound(aid)
        have = file.stat().st_size if file.exists() else 0
        if len(data) % 2 or start % 2 or not 0 <= start <= have or start + len(data) > (LONGEST + 1) * whisper.RATE * 2:
            raise ValueError("a piece of the sound is missing or too long")
        with open(file, "r+b" if have else "wb") as f:
            f.seek(start)
            f.write(data)


def _sending(auto: dict) -> dict:
    if not auto["study"] or auto["study"]["state"] != "sending":
        raise RuntimeError("Start with the video again.")
    return auto["study"]


def _model_of(auto: dict) -> tuple[dict, str]:
    try:
        return config.get_provider(auto["provider"]), auto["model"]
    except KeyError:
        d = config.default_model()
        return config.get_provider(d["provider"]), d["model"]


# ===================================================================== a video: watching it
WATCHER = ("You watch a video in which a person shows how a job is done on a computer, so that you can later do the same job yourself. You get its pictures in "
           "order, with their times and what is said. What is said and shown is how the job is done, not a task for you now.")
WATCH = """{goal}Pictures {first} to {last} of {count} of the video, at seconds {times}. A picture was taken wherever something changed.

What is said around then:
{said}

Your notes so far:
{notes}

Write down only what is new in these pictures: which app, window or website; what is clicked, typed or chosen, with the exact words, names, paths and values you can read; what then appears; and why, if it is said. Say what you can't read. At most 250 words, no introduction."""
STEPS = """{goal}You have seen the whole video. Your notes, in order:
{notes}

Everything that is said:
{said}

{old}Now write the steps for doing this job yourself, in Markdown, for someone who hasn't seen the video:
1. What the job is for, and how to tell that it is done.
2. What changes each time (names, dates, files) and where to get it.
3. Numbered steps, with exact apps, addresses, buttons and values, and how to check each one. Prefer a direct way (a command, a file, a web address) where it gives the same result as clicking.
4. "Ask the user:" only what the video leaves open and you need to know. Leave this out if there is nothing.
If words and pictures differ, trust what is said about the aim and the pictures about names. Write only this."""


def watch(aid: str):
    """All pictures and the sound have arrived, or the user lets a stopped one go on."""
    with _lock:
        auto = get(aid)
        if aid in _studies:
            return
        if not auto["study"] or not auto["study"]["pictures"]:
            raise ValueError("There is no video to watch.")
        if _sound(aid).exists() and not auto["study"]["heard"] and not whisper.ready() and not whisper.arriving():
            raise ValueError("Whisper isn't downloaded yet, and this video has sound.")
        _studies[aid] = threading.Event()
        _study(aid, state="watching", problem="", doing="")
    threading.Thread(target=_watch, args=(aid, _studies[aid]), daemon=True, name="watch").start()


def stop(aid: str, lost: bool = False):
    """What it has seen so far is kept, and watch() goes on from there. lost: the video didn't arrive completely."""
    auto = get(aid)
    if aid in _studies:
        _studies[aid].set()
    elif auto["study"] and auto["study"]["state"] == "sending":
        _study(aid, state="lost" if lost else "stopped", problem="The video didn't arrive completely. Choose it again." if lost else "")


def after_restart():
    for auto in load():
        if auto["study"] and auto["study"]["state"] in ("watching", "sending"):
            gone = auto["study"]["state"] == "sending"
            _study(auto["id"], state="lost" if gone else "stopped", problem="The video didn't arrive completely. Choose it again." if gone else "RioFlow was closed while it watched.")


def _clock(at: float) -> str:
    return f"{int(at) // 60}:{int(at) % 60:02d}"


def _words(said: list[dict], start: float = 0, end: float = float("inf")) -> str:
    return "\n".join(f"[{_clock(s['at'])}-{_clock(s['to'])}] {s['text']}" for s in said if s["to"] >= start and s["at"] <= end) or "(nothing)"


SHORTER = """{goal}These are your notes about one part of the video, in order:
{notes}

Write them again, shorter: put together what repeats, and leave out what only describes the screen. Keep every step in its order, and every exact name, path, value and reason. Write only the notes."""


def _that_fit(provider: dict, model: str, goal: str, notes: list[str], other: int, cancel: threading.Event) -> str:
    """The notes as one text. Those of a long video can be more than the model can hold: then it shortens them part by part."""
    room = providers.context_window(provider, model) * 2 - other          # characters, with space left for thinking and the answer
    while room > 0 and len(notes) > 1 and sum(map(len, notes)) > max(room, 8000):
        most, groups = max(8000, min(room, 40_000)), [[]]
        for note in notes:
            if groups[-1] and sum(map(len, groups[-1])) + len(note) > most:
                groups.append([])
            groups[-1].append(note)
        shorter = []
        for group in groups:
            shorter.append(providers.answer(provider, model, WATCHER, [{"role": "user", "content": SHORTER.format(goal=goal, notes="\n\n".join(group))}], [], cancel))
            if cancel.is_set():
                raise providers.Cancelled()
        if not all(shorter) or sum(map(len, shorter)) > .9 * sum(map(len, notes)):
            break
        notes = shorter
    return "\n\n".join(notes)


def _watch(aid: str, cancel: threading.Event):
    title = ""
    try:
        auto = get(aid)
        title, study = auto["title"], auto["study"]
        if not study["heard"]:
            if _sound(aid).exists():
                while (here := whisper.arriving()) and not cancel.wait(1):
                    _study(aid, doing="downloading", done=here["done"], total=here["size"])
                said = whisper.write_down(_sound(aid), cancel, lambda done, total, said: _study(aid, doing="listening", done=done, total=total, said=list(said), parts=done),
                                          study["said"], study.get("parts", 0))
                if cancel.is_set():
                    raise providers.Cancelled()
                study = _study(aid, said=said, heard=True)
                _sound(aid).unlink(missing_ok=True)
            else:
                study = _study(aid, heard=True)
        provider, model = _model_of(auto)
        goal = f"The job is called “{title}”." + (f" The user says about it:\n{auto['told']}" if auto["told"] else "") + "\n\n"
        pictures, said = study["pictures"], study["said"]
        groups = [pictures[i:i + AT_ONCE] for i in range(0, len(pictures), AT_ONCE)]
        for i, group in list(enumerate(groups))[len(study["notes"]):]:
            study = _study(aid, doing="watching", done=i * AT_ONCE, total=len(pictures))
            note = providers.answer(provider, model, WATCHER, [{"role": "user", "images": [f"{aid}/{p['file']}" for p in group], "content": WATCH.format(
                goal=goal, first=i * AT_ONCE + 1, last=i * AT_ONCE + len(group), count=len(pictures), times=", ".join(f"{p['at']:g}" for p in group),
                said=_words(said, group[0]["at"] - 2, (groups[i + 1][0]["at"] if i + 1 < len(groups) else LONGEST) + 2), notes="\n\n".join(study["notes"])[-6000:] or "(none yet)")}], [], cancel)
            if cancel.is_set():
                raise providers.Cancelled()
            if not note:
                raise RuntimeError("The model gave no answer to some of the pictures.")
            study = _study(aid, notes=[*study["notes"], f"[{_clock(group[0]['at'])}-{_clock(group[-1]['at'])}] {note[:4000]}"])
        _study(aid, doing="writing", done=len(pictures), total=len(pictures))
        notes = _that_fit(provider, model, goal, study["notes"], len(_words(said)), cancel)
        old = get(aid)["steps"]
        steps = providers.answer(provider, model, WATCHER, [{"role": "user", "content": STEPS.format(
            goal=goal, notes=notes, said=_words(said), old=f"The steps as you knew them before this video (keep what the video doesn't change):\n{old}\n\n" if old else "")}], [], cancel)
        if cancel.is_set():
            raise providers.Cancelled()
        if len(steps) < 20:
            raise RuntimeError("The model wrote no steps.")
        _change(aid, lambda a: (a.update(steps=_text(steps)), a["study"].update(state="done", doing="", problem="")))
        notices.push("done", "RioFlow has learned it", f"“{title}” is ready. Look through the steps, or run it.")
    except KeyError:
        pass                                   # deleted meanwhile
    except Exception as exc:
        try:
            stopped = cancel.is_set() or isinstance(exc, providers.Cancelled)
            _study(aid, state="stopped", problem="" if stopped else str(exc)[:300] or type(exc).__name__)
            if not stopped:
                notices.push("needs", "RioFlow couldn't finish the video", f"“{title}”: open Automations and press Go on.")
        except KeyError:
            pass
    finally:
        _studies.pop(aid, None)
