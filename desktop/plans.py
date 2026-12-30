"""Big jobs that are worked off as a plan.

A plan document becomes tasks that depend on each other (a graph without circles). A coordinator hands each task to a worker:
a new chat that knows nothing but its task and the results it builds on, so a long job never drags a long chat along. Workers
write what they did to the plan's file, RIO_HOME/plans/<id>.json, and read each other's results there. The file is saved after
every change: when RioFlow was closed or crashed, the plan goes on from there. The coordinator's model plans, decides what to do
about a task that failed, and reports at the end; the workers' model may be a cheaper one.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from desktop import chats, config, engine, local_server, notices, providers

DIR = config.HOME / "plans"
MOST_TASKS, MOST_TEXT = 60, 200_000
AT_ONCE = 3                                    # workers side by side with an online model; a model on this PC does one at a time
TRIES = 3                                      # of one task before the user is asked
LOST = (10, 60, 180)                           # seconds to wait when the model's server failed, before the task starts again
CLOSED = 2                                     # how often a plan goes on by itself after RioFlow ended in the middle of the same task
LOOK = 2                                       # seconds between two looks for plans from the command line
OVER = ("done", "skipped")

_lock = threading.RLock()
_changed = threading.Condition(_lock)
_drivers: dict[str, threading.Event] = {}      # plan id -> set to stop its coordinator
_workers: set[str] = set()                     # the chats of workers since RioFlow started
_started = False


# ===================================================================== the store
def _file(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{8,32}", str(pid)):
        raise KeyError("that plan")
    return DIR / f"{pid}.json"


def get(pid: str) -> dict:
    try:
        return json.loads(config.patiently(lambda: _file(pid).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise KeyError("that plan") from exc


def _write(file: Path, data: dict):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(file))


def _save(plan: dict):
    """Call with the lock held."""
    plan["updated"] = time.time()
    _write(_file(plan["id"]), plan)
    _changed.notify_all()


def _change(pid: str, **changes) -> dict:
    with _lock:
        plan = get(pid)
        plan.update(changes)
        _save(plan)
        return plan


def _task(plan: dict, tid: str) -> dict:
    task = next((t for t in plan["tasks"] if t["id"] == tid), None)
    if not task:
        raise KeyError("that task")
    return task


def _change_task(pid: str, tid: str, **changes) -> dict:
    with _lock:
        plan = get(pid)
        _task(plan, tid).update(changes)
        _save(plan)
        return plan


def every() -> list[dict]:
    out = []
    for f in DIR.glob("*.json"):
        try:
            out.append(get(f.stem))
        except KeyError:
            continue
    return sorted(out, key=lambda p: p["created"], reverse=True)


def public(plan: dict) -> dict:
    """Its line in the list."""
    return {**{k: plan[k] for k in ("id", "name", "state", "problem", "updated")}, "done": sum(t["state"] in OVER for t in plan["tasks"]),
            "tasks": len(plan["tasks"]), "doing": [t["title"] for t in plan["tasks"] if t["state"] == "running"]}


SECRETS = [(re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[left out]"),
           (re.compile(r"\b(sk-|gh[pousr]_|github_pat_|hf_|xox[abprs]-|rf-|AKIA|AIza|glpat-)[A-Za-z0-9_\-]{8,}"), "[left out]"),
           (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"), "[left out]"),
           (re.compile(r"(?i)\b(authorization\s*:\s*(?:bearer|basic)|bearer)\s+[^\s\"',;]+"), r"\1 [left out]"),
           (re.compile(r"(://[^/\s:@]+):[^/\s@]+@"), r"\1:[left out]@"),
           (re.compile(r"(?i)([\w\-]{0,40}(?:passw(?:or)?d|passphrase|passwd|api[_\-]?key|secret|token|cookie|session[_\-]?id)[\w\-]{0,40}[\"']?\s*[:=]\s*)(?!\d+\b)(\"[^\"]+\"|'[^']+'|[^\s,;}]+)"), r"\1[left out]")]


def clean(text, most: int = 4000) -> str:
    """Text for the store: results, never passwords, keys or sessions."""
    text = str(text or "").strip()[:most * 4]
    for pattern, instead in SECRETS:
        text = pattern.sub(instead, text)
    return text if len(text) <= most else text[:most] + " …"


def _lines(value, most: int = 20) -> list[str]:
    value = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [clean(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), 800) for v in value[:most] if v]


# ===================================================================== tasks and what they depend on
def checked(tasks, known: set[str] = frozenset()) -> list[dict]:
    """The model's list of tasks in this module's form. known: ids of tasks that are there already. ValueError says what is wrong."""
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("there are no tasks")
    if len(tasks) + len(known) > MOST_TASKS:
        raise ValueError(f"these are too many tasks; {MOST_TASKS} is the most")
    out = []
    for t in tasks:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip() or not str(t.get("work") or "").strip():
            raise ValueError("every task needs an id, a title and its work")
        needs, files = t.get("needs") or [], t.get("files")
        if not isinstance(needs, list) or not isinstance(files if files is not None else [], list):
            raise ValueError("needs and files must be lists")
        out.append({"id": re.sub(r"[^\w\-]", "-", str(t.get("id") or ""))[:40], "title": " ".join(str(t["title"]).split())[:100], "work": str(t["work"]).strip()[:20000],
                    "done_when": str(t.get("done_when") or "").strip()[:3000], "needs": list(dict.fromkeys(re.sub(r"[^\w\-]", "-", str(n))[:40] for n in needs)),
                    "files": [str(f)[:300] for f in files] if files is not None else ["*"],
                    "state": "waiting", "tries": 0, "lost": 0, "after": 0, "notes": [], "chats": [], "result": None})
    ids = [t["id"] for t in out]
    if not all(ids) or len(set(ids)) != len(ids) or set(ids) & set(known):
        raise ValueError("every task needs an id of its own")
    for t in out:
        if unknown := [n for n in t["needs"] if n not in ids and n not in known]:
            raise ValueError(f"task {t['id']} needs {unknown[0]}, which doesn't exist")
    order(out)
    return out


def order(tasks: list[dict]) -> list[list[str]]:
    """The ids in rows: each row only needs tasks of the rows before it."""
    left, rows = {t["id"]: {n for n in t["needs"] if any(o["id"] == n for o in tasks)} for t in tasks}, []
    while left:
        row = [i for i, needs in left.items() if not needs & left.keys()]
        if not row:
            raise ValueError("these tasks wait for each other in a circle: " + ", ".join(left))
        rows.append(row)
        for i in row:
            del left[i]
    return rows


def _collide(a: dict, b: dict) -> bool:
    """Whether two tasks may change the same files. "*": it isn't known which."""
    if not a["files"] or not b["files"]:
        return False
    if "*" in a["files"] or "*" in b["files"]:
        return True
    parts = lambda f: [p for p in f.replace("\\", "/").lower().split("/") if p not in ("", ".")]
    return any(x[:len(y)] == y[:len(x)] for x in map(parts, a["files"]) for y in map(parts, b["files"]))


def ready(plan: dict, now: float) -> list[dict]:
    """The tasks that can start now, beside the ones that are running."""
    over = {t["id"] for t in plan["tasks"] if t["state"] in OVER}
    busy = [t for t in plan["tasks"] if t["state"] == "running"]
    room, out = (1 if _on_this_pc(plan["worker"]) else AT_ONCE) - len(busy), []
    for t in plan["tasks"]:
        if len(out) < room and t["state"] == "waiting" and t["after"] <= now and set(t["needs"]) <= over and not any(_collide(t, o) for o in busy + out):
            out.append(t)
    return out


# ===================================================================== models
def _on_this_pc(pick: dict) -> bool:
    p = config.get_provider(pick["provider"])
    return p["id"] in config.IN_RIO or local_server.is_local(p["base_url"])


def _pick(pick, instead: dict) -> dict:
    pick = pick if isinstance(pick, dict) and pick.get("provider") else instead
    config.get_provider(pick["provider"])                    # KeyError: it is gone
    return {"provider": pick["provider"], "model": str(pick.get("model") or "")}


def models(coordinator=None, worker=None) -> tuple[dict, dict]:
    boss = _pick(coordinator, config.default_model())
    hand = _pick(worker, engine.helper_model(boss))
    if boss != hand and _on_this_pc(boss) and _on_this_pc(hand):
        raise ValueError("Two different models on this PC don't fit on the graphics card together. Use the same one for both, or an online model for one of them.")
    return boss, hand


def named(name: str) -> dict:
    """A model by the name the user sees, for the command line."""
    want, hits = name.strip().lower(), []
    for p in config.providers():
        for m in p.get("models") or []:
            if want in (m.lower(), f"{p['id']}|{m}".lower(), (config.model_prefs(p["id"], m).get("name") or "").lower()):
                hits.append({"provider": p["id"], "model": m})
    if len(hits) != 1:
        raise ValueError(f"{'Several models are' if hits else 'No model is'} called {name!r}.")
    return hits[0]


# ===================================================================== what the models are told
PLANNER = """You are the coordinator of a big job. You turn a plan document into tasks for workers. You do none of the work yourself.
Every task goes to a new worker with an empty memory. A worker sees the goal, its own task and the results of the tasks it needs, nothing else. It can read and change files, run commands and tests, and look things up.
Rules:
- A task is one piece of work that a careful worker finishes in one sitting: not a single small step, not half the project. Most plans need 3 to 15 tasks, at most 40.
- Write `work` so that it can be done without the plan document: what to make or find out, every requirement and exact name that matters for it, and where things are.
- `done_when` says how the worker can prove it is done: a test that passes, a command and its result, a file that exists.
- `needs` holds the ids of the tasks whose results it builds on. Leave it empty when it can start at once. No circles.
- `files` holds the files or folders it will change, relative to the working folder. Use [] when it changes nothing and ["*"] when you can't know.
- End with a task that checks the whole result against the plan.
- Never put passwords, keys or tokens into a task. Say where the worker finds them.
Reply with only this JSON:
{"goal": "one or two sentences", "tasks": [{"id": "t1", "title": "short name", "work": "...", "done_when": "...", "needs": [], "files": []}]}"""

JUDGE = """You are the coordinator of a big job that workers do task by task. One task didn't work out. Decide what happens now. Every try goes to a new worker with an empty memory, so say everything it has to know.
Reply with only one JSON object, one of these:
{"action": "retry", "instructions": "what the next worker has to do differently, and what is already known"}
{"action": "change", "tasks": [tasks that replace this one, each with id, title, work, done_when, needs and files; new ids]}
{"action": "skip", "why": "only when the goal can be reached without this task"}
{"action": "ask", "question": "one clear question, when only the user can decide or provide something"}
Don't repeat something that failed without changing it. Never tell a worker to leave out a check so that it passes."""

REPORT = """You are the coordinator of a big job. All of its tasks are over. Write the user a short report in Markdown from the results you are given: what was made and where it is, what was checked and how that went, and plainly what was skipped, failed or wasn't checked. Use only what the results say."""


def _parse(text: str) -> dict:
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    start = text.find("{")
    if start < 0:
        raise ValueError("there was no JSON in the answer")
    data, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(data, dict):
        raise ValueError("the answer must be a JSON object")
    return data


def _ask(plan: dict, system: str, text: str, cancel: threading.Event, use=None):
    """One question to the coordinator, always in a conversation of its own. use(answer) may raise ValueError: then it is told and asked again."""
    provider, messages, wrong = config.get_provider(plan["coordinator"]["provider"]), [{"role": "user", "content": text}], ""
    for _ in range(3):
        answer = _patient(lambda: providers.answer(provider, plan["coordinator"]["model"], system, messages, [], cancel, "high"), cancel)
        if not use:
            return answer
        try:
            return use(_parse(answer))
        except ValueError as exc:                            # also a JSON error
            wrong = str(exc)
            messages += [{"role": "assistant", "content": answer or "(nothing)"}, {"role": "user", "content": f"That can't be used: {wrong}. Send the whole corrected JSON object, and nothing else."}]
    raise RuntimeError(f"The coordinator's model didn't give a usable answer ({wrong}). Press Continue to ask it again, or choose a stronger model.")


def _patient(action, cancel: threading.Event):
    """Its server may crash and start again: wait and ask again before giving up."""
    for wait in (*LOST, None):
        try:
            return action()
        except providers.Cancelled:
            raise
        except (RuntimeError, OSError):
            if wait is None or cancel.wait(wait):
                raise


def _result_text(t: dict, most: int = 4000) -> str:
    r = t["result"] or {}
    if t["state"] == "skipped":
        return f"(skipped: {r.get('summary') or 'no reason given'})"
    out = [r.get("summary") or "(no summary)"]
    for key, name in (("findings", "Findings"), ("files", "Files it changed"), ("checks", "Checks")):
        if r.get(key):
            out.append(f"{name}:\n" + "\n".join("- " + (f"{x['what']}: {'passed' if x['passed'] else 'FAILED'}" if key == "checks" else x) for x in r[key]))
    text = "\n".join(out)
    return text if len(text) <= most else text[:most] + "\n… (plan_results has all of it)"


def brief(plan: dict, t: dict) -> str:
    """Everything a new worker gets."""
    over = [o for o in plan["tasks"] if o["state"] in OVER]
    out = [f"<plan_task plan=\"{_plain(plan['name'])}\" task=\"{t['id']}\">", f"The goal of the whole job: {plan['goal']}", f"Your task: {t['title']}\n{t['work']}"]
    if t["done_when"]:
        out.append(f"It is done when: {t['done_when']}")
    if t["files"] and "*" not in t["files"]:
        out.append("Files this task is expected to change: " + ", ".join(t["files"]) + ". Others may work on other files: leave those alone.")
    elif not t["files"]:
        out.append("This task is meant to look, not to change files.")
    if needed := [o for o in over if o["id"] in t["needs"]]:
        out.append("Results you build on:\n\n" + "\n\n".join(f"[{o['id']}] {o['title']}\n{_result_text(o)}" for o in needed))
    if others := [o for o in over if o["id"] not in t["needs"]]:
        out.append("Also finished (plan_results shows what came out): " + "; ".join(f"[{o['id']}] {o['title']}" for o in others))
    if t["notes"]:
        out.append("What happened with this task before you, and what to do about it:\n" + "\n".join(f"- {n}" for n in t["notes"][-8:]))
    out.append("</plan_task>\n(RioFlow app: you are a worker with this one task. Do it completely, check it, and then call task_result once: later workers only know what you write there. "
               "Never put passwords, keys, tokens or cookies in it. If you can't finish, call it with done false and say exactly what is in the way. Nobody answers questions while you work.)")
    return "\n\n".join(out)


def _plain(text: str) -> str:
    return re.sub(r'[<>"\n]', "'", text)


def _overview(plan: dict, full: bool) -> str:
    return f"Goal: {plan['goal']}\n\nTasks:\n" + "\n".join(
        f"[{t['id']}] {t['title']} ({t['state']}{', needs ' + ', '.join(t['needs']) if t['needs'] else ''})" + (f"\n{_result_text(t, 2500)}\n" if full and t["result"] else "") for t in plan["tasks"])


# ===================================================================== a new plan
def _folder(cwd: str) -> str:
    folder = Path(str(cwd or "").strip() or config.load()["default_cwd"]).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError(f"There is no folder {folder}")
    return str(folder)


def add(text: str, cwd: str = "", name: str = "", coordinator=None, worker=None, start_now: bool = False, chat: str = "", pid: str = "") -> dict:
    """start_now: work on the tasks as soon as they are made; otherwise the user looks at them first. chat: hears how it ended."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("The plan is empty")
    if len(text) > MOST_TEXT:
        raise ValueError(f"The plan is too long: {MOST_TEXT:,} characters is the most")
    boss, hand = models(coordinator, worker)
    first = next((x.strip("#* \t") for x in text.splitlines() if x.strip("#* \t")), "Plan")
    plan = {"id": pid or uuid.uuid4().hex[:12], "name": " ".join((str(name or "").strip() or first).split())[:80], "source": text, "cwd": _folder(cwd), "goal": "",
            "coordinator": boss, "worker": hand, "state": "planning", "start_now": bool(start_now), "problem": "", "question": "", "tasks": [], "report": "", "chat": chat,
            "closed": 0, "created": time.time(), "updated": time.time()}
    with _lock:
        _save(plan)
        _go(plan["id"])
    return plan


def _make_tasks(plan: dict, cancel: threading.Event):
    def use(data):
        tasks = checked(data.get("tasks"))
        return str(data.get("goal") or "").strip()[:2000] or plan["name"], tasks
    try:
        there = sorted(p.name + ("/" if p.is_dir() else "") for p in Path(plan["cwd"]).iterdir())[:150]
    except OSError:
        there = []
    goal, tasks = _ask(plan, PLANNER, f"Working folder: {plan['cwd']}\nIn it now: {', '.join(there) or '(nothing)'}\n\n<plan_document>\n{plan['source']}\n</plan_document>", cancel, use)
    with _lock:
        now = get(plan["id"])
        now.update(goal=goal, tasks=tasks)
        if now["state"] == "planning":                       # the user may have paused it meanwhile
            now["state"] = "running" if now["start_now"] else "review"
        _save(now)
    if now["state"] == "review":
        notices.push("needs", "A plan is ready", f"“{now['name']}” has {len(tasks)} tasks. Look at them and press Start.")


# ===================================================================== the coordinator
def _go(pid: str):
    """Call with the lock held."""
    if pid not in _drivers:
        cancel = _drivers[pid] = threading.Event()
        threading.Thread(target=_drive, args=(pid, cancel), daemon=True, name=f"plan-{pid}").start()


def _drive(pid: str, cancel: threading.Event):
    try:
        while not cancel.is_set():
            plan = get(pid)
            if plan["state"] == "planning":
                if plan["tasks"]:
                    _change(pid, state="running" if plan["start_now"] else "review")
                else:
                    _make_tasks(plan, cancel)
                continue
            if plan["state"] != "running":
                return
            if bad := next((t for t in plan["tasks"] if t["state"] == "problem"), None):
                _judge(plan, bad, cancel)
                continue
            if all(t["state"] in OVER for t in plan["tasks"]):
                return _finish(plan, cancel)
            with _lock:
                plan = get(pid)
                if plan["state"] != "running" or cancel.is_set():
                    continue
                now = time.time()
                if starting := ready(plan, now):
                    for t in starting:
                        _start_worker(plan, t)
                    continue
                later = [t["after"] - now for t in plan["tasks"] if t["state"] == "waiting" and t["after"] > now]
                if not later and not any(t["state"] == "running" for t in plan["tasks"]):
                    _pause(plan, "No task can start: they wait for something that isn't there.")
                    continue
                _changed.wait(min([30, *later]) + 0.05)
    except (providers.Cancelled, KeyError):                  # paused, or deleted
        pass
    except Exception as exc:
        with _lock:
            try:
                if not cancel.is_set():
                    _pause(get(pid), str(exc) if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {exc}")
            except KeyError:
                pass
    finally:
        with _lock:
            _drivers.pop(pid, None)
            try:
                again = get(pid)["state"] in ("planning", "running")     # continued while this one was ending
            except KeyError:
                again = False
            if again:
                _go(pid)


def _pause(plan: dict, problem: str, question: str = ""):
    """Call with the lock held: it can't go on without the user."""
    plan.update(state="paused", problem=clean(problem, 1500), question=clean(question, 1500))
    _save(plan)
    notices.push("needs", f"The plan “{plan['name']}” needs you", question or problem)


def _start_worker(plan: dict, t: dict):
    """A new chat for one task. Call with the lock held."""
    chat = chats.new_chat(plan["cwd"], **plan["worker"], effort="high", mode="code")
    chat.update(title=f"Plan: {t['title']}"[:60], helper_of=f"plan-{plan['id']}", plan={"id": plan["id"], "task": t["id"]})
    chats.save_chat(chat)
    _workers.add(chat["id"])
    _task(plan, t["id"]).update(state="running", result=None, asked=False, tries=t["tries"] + 1, chats=t["chats"] + [chat["id"]], started=time.time())
    _save(plan)                                              # first: a crash from here on finds the task as running
    engine.start_run(chat["id"], peer={"id": uuid.uuid4().hex[:10], "text": brief(plan, t), "from": {"id": plan["id"], "title": t["title"], "kind": "plan"}})


def _of(chat: dict) -> tuple[dict, dict] | None:
    """(plan, task) of a worker's chat, while it is the one that works on it."""
    try:
        plan = get(chat["plan"]["id"])
        t = _task(plan, chat["plan"]["task"])
    except (KeyError, TypeError):
        return None
    return (plan, t) if t["state"] == "running" and t["chats"] and t["chats"][-1] == chat["id"] else None


def task_result(chat_id: str, done: bool, summary: str, findings=None, checks=None) -> dict:
    """The tool a worker ends with. What it changed and ran is read from its chat, not only believed."""
    with _lock:
        chat = chats.load_chat(chat_id)
        if not (mine := _of(chat)):
            raise ValueError("this chat isn't working on a task of a plan")
        if not str(summary or "").strip():
            raise ValueError("write a summary: later workers only know what you say here")
        plan, t = mine
        tests = [{"what": clean(c.get("what"), 300), "passed": c.get("passed") is True} for c in (checks if isinstance(checks, list) else [])[:30] if isinstance(c, dict) and c.get("what")]
        t["result"] = {"done": done is True, "summary": clean(summary, 6000), "findings": _lines(findings), "checks": tests, "files": [], "commands": []}
        _save(plan)
    return {"saved": True, "next": "Now end with one short sentence."}


def _evidence(chat: dict) -> tuple[list[str], list[dict]]:
    """The files a worker changed, and its last commands with how they ended."""
    root, files = Path(chat["cwd"]), []
    for f in chats.outputs(chat):
        try:
            files.append(str(Path(f).relative_to(root)))
        except ValueError:
            files.append(f)
    ended = {m["tool_call_id"]: not m.get("is_error") for m in chat["messages"] if m["role"] == "tool"}
    ran = [{"command": clean(chats.parse_args(c["function"]["arguments"])[0].get("command"), 300), "ok": ended[c["id"]]} for m in chat["messages"] for c in m.get("tool_calls") or []
           if c["function"]["name"] in ("Bash", "PowerShell") and c["id"] in ended]
    return files[-60:], ran[-15:]


def worker_done(run, chat: dict, failed: bool):
    """The engine: a worker's chat has stopped."""
    nudge = False
    with _lock:
        if not (mine := _of(chat)):
            return
        plan, t = mine
        files, ran = _evidence(chat)
        result = t["result"]
        touched = f" It had changed: {', '.join(files)}. Look at them first." if files else ""
        if run.quiet:                                        # paused
            t.update(state="waiting", tries=t["tries"] - 1, result=None)
            t["notes"].append("A worker was stopped in the middle of this task." + touched)
        elif run.cancel.is_set() and not result:
            t.update(state="waiting", tries=t["tries"] - 1)
            t["notes"].append("The user stopped a worker in the middle of this task." + touched)
            _pause(plan, f"You stopped the worker of “{t['title']}”.")
        elif result:
            result.update(files=files, commands=ran)
            bad = [c["what"] for c in result["checks"] if not c["passed"]]
            if result["done"] and not bad:
                t.update(state="done", lost=0, ended=time.time())
                plan["closed"] = 0
            else:
                t["state"] = "problem"
        elif failed:                                         # its model or server, not the work
            why = next((e["message"] for e in reversed(run.events) if e["type"] == "error"), "unknown error")
            t["notes"].append("A worker was cut off by an error of the model's server." + touched)
            t.update(state="waiting", tries=t["tries"] - 1, lost=t["lost"] + 1)
            if t["lost"] > len(LOST):
                t["lost"] = 0
                _pause(plan, f"The model failed again and again during “{t['title']}”: {why}")
            else:
                t["after"] = time.time() + LOST[t["lost"] - 1]
        elif not t.get("asked"):
            t["asked"] = nudge = True
        else:
            last = next((m["content"] for m in reversed(chat["messages"]) if m["role"] == "assistant" and (m.get("content") or "").strip()), "")
            t.update(state="problem", result={"done": False, "summary": clean("The worker ended without a result. Its last words: " + (last or "(none)"), 3000), "findings": [], "checks": [], "files": files, "commands": ran})
        _save(plan)
        old = t["chats"] if t["state"] == "done" else []
    if nudge:
        engine.start_run(chat["id"], peer={"id": uuid.uuid4().hex[:10], "from": {"id": plan["id"], "title": t["title"], "kind": "plan"},
                                           "text": "(RioFlow app: you stopped without calling task_result. If the task is finished and checked, call it now. If something is missing, finish it first; if you can't, call it with done false and say why.)"})
    for cid in old:                                          # what counts is in the store now
        engine.delete_chat(cid)


def _judge(plan: dict, t: dict, cancel: threading.Event):
    """A task didn't work out: the coordinator decides."""
    r = t["result"]
    if t["tries"] >= TRIES:
        with _lock:
            now = get(plan["id"])
            return _pause(now, f"“{t['title']}” didn't work out after {t['tries']} tries. {r['summary']}", "How should it go on? You can explain what to do differently.")
    known = {o["id"] for o in plan["tasks"]}

    def use(data):
        what = data.get("action")
        if what == "retry" and str(data.get("instructions") or "").strip() or what == "skip" and str(data.get("why") or "").strip() or what == "ask" and str(data.get("question") or "").strip():
            return data
        if what == "change" and not t.get("new"):
            after = {o["id"] for o in _behind(plan, t["id"])}
            new = checked(data.get("tasks"), known - {t["id"]})
            if any(n["id"] == t["id"] or set(n["needs"]) & (after | {t["id"]}) for n in new):
                raise ValueError("the new tasks need new ids, and may not need the task they replace or one that comes after it")
            return {**data, "tasks": new}
        raise ValueError("this task can't be split again: retry, skip or ask" if what == "change" else "action must be retry, change, skip or ask, with what belongs to it")

    ran = "\n".join(f"- {c['command']}: {'ended well' if c['ok'] else 'FAILED'}" for c in r["commands"]) or "(none)"
    text = (f"{_overview(plan, False)}\n\nThe task that didn't work out, after {t['tries']} of {TRIES} tries:\n[{t['id']}] {t['title']}\n{t['work']}\nIt is done when: {t['done_when'] or '(not said)'}\n\n"
            f"What its worker says:\n{_result_text({**t, 'state': 'problem'}, 8000)}\n\nIts last commands, as RioFlow saw them:\n{ran}" + ("\n\nEarlier notes:\n" + "\n".join(t["notes"][-8:]) if t["notes"] else ""))
    data = _ask(plan, JUDGE, text, cancel, use)
    with _lock:
        plan = get(plan["id"])
        t = _task(plan, t["id"])
        if t["state"] != "problem" or cancel.is_set():
            return
        if data["action"] == "retry":
            t.update(state="waiting", after=0)
            t["notes"].append(f"Try {t['tries']} failed: {clean(r['summary'], 800)} Do this now: {clean(data['instructions'], 3000)}")
        elif data["action"] == "skip":
            t.update(state="skipped", result={**r, "summary": clean(data["why"], 1500)})
        elif data["action"] == "ask":
            return _pause(plan, f"“{t['title']}” is stuck. {r['summary']}", data["question"])
        else:
            _replace(plan, t, data["tasks"])
        _save(plan)
    if data["action"] != "retry":                            # over: what counts is in the store or in the new tasks
        for cid in t["chats"]:
            engine.delete_chat(cid)


def _behind(plan: dict, tid: str) -> list[dict]:
    """Every task that needs this one, directly or through others."""
    found, grew = {tid}, True
    while grew:
        more = {t["id"] for t in plan["tasks"] if set(t["needs"]) & found} - found
        found, grew = found | more, bool(more)
    return [t for t in plan["tasks"] if t["id"] in found - {tid}]


def _replace(plan: dict, old: dict, new: list[dict]):
    """New tasks in the place of one: what waited for it waits for all of them."""
    ids = [n["id"] for n in new]
    for n in new:
        n["new"] = True                                      # these can't be split again, so this ends
        if not set(n["needs"]) & set(ids):
            n["needs"] = list(dict.fromkeys(old["needs"] + n["needs"]))
        n["notes"].append(f"It replaces the task “{old['title']}”, which failed: {clean((old['result'] or {}).get('summary'), 800)}")
    for t in plan["tasks"]:
        if old["id"] in t["needs"]:
            t["needs"] = [n for n in t["needs"] if n != old["id"]] + ids
    at = plan["tasks"].index(old)
    plan["tasks"][at:at + 1] = new
    order(plan["tasks"])


def _finish(plan: dict, cancel: threading.Event):
    report = _ask(plan, REPORT, _overview(plan, True)[:120_000], cancel)
    with _lock:
        plan = get(plan["id"])
        if plan["state"] != "running" or cancel.is_set():
            return
        plan.update(state="done", problem="", question="", report=clean(report, 20000))
        _save(plan)
    skipped = sum(t["state"] == "skipped" for t in plan["tasks"])
    notices.push("done", "A plan is finished", f"“{plan['name']}”" + (f", with {skipped} of {len(plan['tasks'])} tasks skipped" if skipped else ""))
    if plan["chat"]:
        engine.wake(plan["chat"], "helper_done", plan["id"], f"Plan: {plan['name']}", plan["report"])


# ===================================================================== what the user does
def start(pid: str, answer: str = "") -> dict:
    """Start it after looking at it, or go on after a pause. answer: what the user says to the question or the problem."""
    answer = str(answer or "").strip()
    with _lock:
        plan = get(pid)
        if plan["state"] not in ("review", "paused"):
            raise RuntimeError("This plan isn't waiting to be started.")
        models(plan["coordinator"], plan["worker"])
        for t in plan["tasks"]:
            if t["state"] == "running" and not engine.is_active(t["chats"][-1]):      # its worker never came to life
                t["state"] = "waiting"
            if t["state"] == "problem" and (answer or t["tries"] >= TRIES):
                t.update(state="waiting", tries=0, after=0)
                t["notes"].append(f"It failed before: {clean((t['result'] or {}).get('summary'), 800)}" + (f" The user says: {clean(answer, 4000)}" if answer else ""))
        plan.update(state="running" if plan["tasks"] else "planning", start_now=plan["start_now"] or bool(plan["tasks"]), problem="", question="", closed=0)
        _save(plan)
        _go(pid)
        return plan


def pause(pid: str) -> dict:
    with _lock:
        plan = get(pid)
        if plan["state"] not in ("planning", "running"):
            return plan
        plan.update(state="paused", problem="You paused it.", question="")
        _save(plan)
        if pid in _drivers:
            _drivers[pid].set()
        _stop_workers(plan)
        return plan


def _stop_workers(plan: dict):
    for t in plan["tasks"]:
        run = engine.RUNS.get(t["chats"][-1]) if t["state"] == "running" and t["chats"] else None
        if run and not run.done:
            run.quiet = True
            run.stop()


def change_task(pid: str, tid: str, changes: dict) -> dict:
    """The user's own words for a task that hasn't started."""
    with _lock:
        plan = get(pid)
        t = _task(plan, tid)
        if t["state"] not in ("waiting", "problem"):
            raise RuntimeError("This task has started already.")
        for key, most in (("title", 100), ("work", 20000), ("done_when", 3000)):
            if key in changes:
                value = str(changes[key]).strip()[:most]
                if not value and key != "done_when":
                    raise ValueError("A task needs a name and its work")
                t[key] = value
        _save(plan)
        return plan


def delete(pid: str):
    """The plan and its workers' chats. What they made in the folder stays."""
    with _lock:
        plan = get(pid)
        if pid in _drivers:
            _drivers[pid].set()
        _stop_workers(plan)
        config.patiently(lambda: _file(pid).unlink(missing_ok=True))
        _changed.notify_all()
    for t in plan["tasks"]:
        for cid in t["chats"]:
            engine.delete_chat(cid)


def works(chat_id: str) -> bool:
    return chat_id in _workers


def results(chat_id: str, task: str = "") -> dict:
    """The tool that reads the store."""
    plan = get((chats.load_chat(chat_id).get("plan") or {}).get("id"))
    if task:
        t = _task(plan, str(task).strip("[] "))
        return {"task": t["id"], "title": t["title"], "state": t["state"], **(t["result"] or {})}
    return {"goal": plan["goal"], "tasks": [{"task": t["id"], "title": t["title"], "state": t["state"], "summary": ((t["result"] or {}).get("summary") or "")[:300]} for t in plan["tasks"]]}


# ===================================================================== after a restart, and from the command line
def _recover(plan: dict) -> bool:
    """RioFlow ended while this plan was at work. Returns whether it goes on by itself."""
    for t in plan["tasks"]:
        if t["state"] != "running":
            continue
        try:
            files = _evidence(chats.load_chat(t["chats"][-1]))[0]
        except (OSError, ValueError, IndexError):
            files = []
        if (t["result"] or {}).get("done") and not any(not c["passed"] for c in t["result"]["checks"]):
            t["result"]["files"] = files                     # it had handed in its result: only its last words are missing
            t["state"] = "done"
            continue
        t.update(state="waiting", tries=max(0, t["tries"] - 1), result=None, after=0)
        t["notes"].append("RioFlow was closed in the middle of this task." + (f" It had changed: {', '.join(files)}. Look at them first: they may be half done." if files else ""))
    plan["closed"] += 1
    return plan["closed"] <= CLOSED


def after_restart():
    with _lock:
        for plan in every():
            if plan["state"] not in ("planning", "running"):
                continue
            if _recover(plan):
                _save(plan)
                _go(plan["id"])
            else:                                            # it may be what crashes the PC: the user decides
                _pause(plan, f"RioFlow ended {plan['closed']} times while it worked on the same task, so it doesn't go on by itself.")


def hand_in(text: str, cwd: str, coordinator: str = "", worker: str = "", review: bool = False) -> str:
    """From another process: leave a plan for the RioFlow that is running, or that starts now. Returns its id."""
    pid = uuid.uuid4().hex[:12]
    _write(DIR / f"{pid}.new", {"text": text, "cwd": cwd, "coordinator": coordinator, "worker": worker, "review": review})
    return pid


def _take(file: Path):
    pid = file.stem
    try:
        asked = json.loads(config.patiently(lambda: file.read_text(encoding="utf-8")))
        file.unlink()
        boss, hand = (named(asked[k]) if asked.get(k) else None for k in ("coordinator", "worker"))
        add(asked["text"], asked["cwd"], coordinator=boss, worker=hand, start_now=not asked.get("review"), pid=pid)
    except Exception as exc:
        why = str(exc) or type(exc).__name__
        _write(DIR / f"{pid}.failed", {"problem": why})      # the command line reads it
        notices.push("needs", "A plan couldn't start", why)


def begin():
    """Go on with what was at work, and look for plans from the command line."""
    global _started
    if _started or config.ATTACH:
        return
    _started = True
    after_restart()

    def watch():
        while True:
            for f in DIR.glob("*.new"):
                _take(f)
            time.sleep(LOOK)
    threading.Thread(target=watch, daemon=True, name="plans").start()
