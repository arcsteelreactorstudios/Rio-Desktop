"""Model servers on this PC that RioFlow did not start itself: launch them, and change their context window.

Launching runs the command the user saved for that provider ("launch"), in its own window.

llama.cpp fixes the context size when it starts, so resizing means restarting the same command with a new -c.
If the new size does not load, the server comes back at its old size. The size that worked is written to
RIO_HOME/context-<alias>.txt, which the start-*.bat files read, so it is kept the next time they run.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import requests

from desktop import config

MIN_CONTEXT = 4096
FLAGS = ("-c", "--ctx-size")
_lock = threading.Lock()


def _root(base_url: str) -> str:
    return base_url.rstrip("/").removesuffix("/v1")


# ------------------------------------------------------------------ the Launch button
LAUNCH_TIME = 600                                              # a big model can take minutes to load
_answers: dict[str, str] = {}                                  # provider id -> "running", "starting" or "off"
_launched: dict[str, tuple[subprocess.Popen, float]] = {}      # until the server answers
_checking, _checked = threading.Lock(), [0.0]


def is_local(base_url: str) -> bool:
    return urlsplit(base_url).hostname in ("127.0.0.1", "localhost", "::1")


def on_this_pc() -> str:
    """The name of a model server that runs on this PC beside RioFlow's own engine, or "". Ollama and LM Studio only hold
    a model while they answer, so they don't count."""
    return next((p["label"] for p in config.load()["providers"] if is_local(p["base_url"]) and _listening(p["base_url"])
                 and (p.get("launch") or is_llama(p["base_url"]))), "")


def _answer(base_url: str) -> str:
    try:
        code = requests.get(base_url + "/models", timeout=2).status_code
    except requests.ReadTimeout:
        return "running"                                       # it took the call but is too busy to answer
    except requests.RequestException:
        return "off"
    return "starting" if code == 503 else "running"            # llama-server says 503 while it loads


def _check_all():
    try:
        for p in config.load()["providers"]:
            if p.get("launch"):
                _answers[p["id"]] = _answer(p["base_url"])
                if _answers[p["id"]] == "running":
                    _launched.pop(p["id"], None)
    finally:
        _checked[0] = time.time()
        _checking.release()


def status(p: dict) -> dict | None:
    """{"state", "message"} of a provider with a launch command. Never waits: the servers are asked in the background."""
    if not p.get("launch"):
        return None
    if time.time() - _checked[0] > 2 and _checking.acquire(blocking=False):
        threading.Thread(target=_check_all, daemon=True, name="server-check").start()
    state = _answers.get(p["id"], "checking")
    proc, at = _launched.get(p["id"], (None, 0.0))
    if state in ("running", "starting") or not proc:
        return {"state": state, "message": ""}
    code, waited = proc.poll(), time.time() - at
    # a launcher may finish after starting the server in the background: give that a minute
    if code or (code == 0 and waited > 60) or waited > LAUNCH_TIME:
        return {"state": "error", "message": "It closed before it was ready." if code is not None else "It is taking too long to answer."}
    return {"state": "starting", "message": ""}


def launch(p: dict):
    command = (p.get("launch") or "").strip()
    if not command:
        raise ValueError(f"Set what launches {p['label']} first, in Settings > Models.")
    if _answer(p["base_url"]) != "off" or (status(p) or {}).get("state") == "starting":
        return                                                 # a second start would close or fight the first
    file = Path(os.path.expandvars(command.strip('"')))
    if file.is_file():
        command = f'"{file}"'
        if file.suffix.lower() == ".ps1":
            command = f"powershell -ExecutionPolicy Bypass -File {command}"
    # its own window: closing RioFlow leaves the server running, closing the window stops it
    proc = subprocess.Popen(f'cmd /d /s /c "{command}"', cwd=file.parent if file.is_file() else Path.home(),
                            env={**os.environ, "RIO_LAUNCH": "1"}, **_own_window())
    _launched[p["id"]] = (proc, time.time())


def _own_window() -> dict:
    """Popen options: a window of its own in the taskbar that doesn't jump in front of what the user is doing."""
    look = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=7)      # SW_SHOWMINNOACTIVE
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": look}


# ------------------------------------------------------------------ keeping a launched server up
CRASHES, CRASH_TIME = 2, 1800                                  # restarts allowed in this many seconds: each stop can be a
                                                               # graphics driver fault, and many in a row crash the PC
FROZEN, FROZEN_PICTURES = 60, 300                              # seconds without any progress; pictures are read in one go
WATCH_EVERY = 10
_stops: dict[str, list[float]] = {}                            # provider id -> when it stopped in the middle of a reply
_asking: dict[str, int] = {}                                 # server -> replies asked of it right now
_stopped_pid: dict[str, int | None] = {}                      # provider id -> the process that stopped last
_reviving = threading.Lock()                                   # several chats may notice the same crash


def _listening(base_url: str) -> bool:
    """Something holds the server's port. A frozen or very busy server must not be mistaken for one that is gone."""
    port = urlsplit(base_url).port or 80
    try:
        return any(c.status == psutil.CONN_LISTEN and c.laddr.port == port for c in psutil.net_connections("tcp"))
    except psutil.Error:
        return True


def keeps_up(p: dict) -> bool:
    return bool(p.get("launch")) and is_local(p["base_url"])


def is_off(p: dict) -> bool:
    return not _listening(p["base_url"]) or _answer(p["base_url"]) != "running"


def stopped(p: dict, pid: int | None = None) -> bool:
    """Note that this server broke off a reply. False when it keeps doing that, so starting it again won't help.
    pid: the process that stopped. Several chats can lose the same one, which counts once."""
    now = time.time()
    if pid and _stopped_pid.get(p["id"]) == pid:
        return len(_stops[p["id"]]) <= CRASHES
    _stopped_pid[p["id"]] = pid
    _stops[p["id"]] = [t for t in _stops.get(p["id"], []) if now - t < CRASH_TIME] + [now]
    return len(_stops[p["id"]]) <= CRASHES


def _progress(base_url: str) -> list | None:
    """How far each busy slot is, None when it can't say. Raises requests.RequestException when it doesn't answer."""
    r = requests.get(_root(base_url) + "/slots", timeout=8)
    if not r.ok:
        return None
    try:
        return [(s["id"], s.get("id_task"), s.get("n_prompt_tokens_processed"),
                 [t.get("n_decoded") for t in s.get("next_token") or []]) for s in r.json() if s["is_processing"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def is_llama(base_url: str) -> bool:
    return _process(base_url) is not None


@contextmanager
def watched(p: dict, pictures: bool):
    """While a reply is being written (yields the server's process id, and whether it
    does another reply first): close a llama-server that froze. It keeps its port and says it is healthy, so
    nothing else ends the wait. Closing it breaks the connection, and the reply is then done again like after a crash."""
    done, proc, root = threading.Event(), _process(p["base_url"]), _root(p["base_url"])
    with _moved:
        others = _asking.get(root, 0)
        _asking[root] = others + 1

    def watch():
        last, since = None, time.time()
        while not done.wait(WATCH_EVERY):
            try:
                now = _progress(p["base_url"])
                if now is None:
                    return
            except requests.Timeout:
                now = last                                     # too stuck to say: no progress either
            except requests.RequestException:
                return                                         # it is gone, which the reply notices by itself
            if now != last or now == []:
                last, since = now, time.time()
            elif time.time() - since > (FROZEN_PICTURES if pictures else FROZEN) and not done.is_set():
                try:
                    proc.kill()
                except psutil.Error:
                    pass
                return
    if proc:
        threading.Thread(target=watch, daemon=True, name="freeze-watch").start()
    try:
        yield proc.pid if proc else None, others > 0 and not _shared_window(root)
    finally:
        done.set()
        with _moved:
            _asking[root] -= 1


def bring_up(p: dict, cancel: threading.Event, free_gpu) -> bool:
    """Start this server if it is off, and wait until it answers. False when it was cancelled.
    free_gpu is called first: two models on the graphics card at once can crash the PC."""
    end = time.time() + LAUNCH_TIME
    while not cancel.is_set():
        with _reviving:
            state = _answer(p["base_url"]) if _listening(p["base_url"]) else "gone"
            if state == "gone":
                now = status(p) or {}
                if now.get("state") == "error":
                    _launched.pop(p["id"], None)
                    raise RuntimeError(f"{p['label']} didn't start. {now['message']}")
                if p["id"] not in _launched:
                    try:
                        free_gpu()
                    except ValueError as exc:                  # RioFlow's own model is busy with another chat
                        raise RuntimeError(str(exc)) from exc
                    launch(p)
        if state == "running":
            _answers[p["id"]] = state
            _launched.pop(p["id"], None)
            return True
        if time.time() > end:
            raise RuntimeError(f"{p['label']} is taking too long to start.")
        cancel.wait(1)
    return False


# ------------------------------------------------------------------ several chats at once
# A llama-server with more than one slot answers that many chats together, but they share its context window. When they
# overfill it, one of them can hang. So a request only starts while it fits beside the ones already running; else it waits.
REPLY_ROOM = 16384                                             # the most one reply may add, while others share the window
PATIENCE = 60                                                  # seconds a request lets smaller, later ones go first
PICTURE_TOKENS = 2000
_queues: dict[str, list[dict]] = {}                            # server -> its requests, in order of arrival
_moved = threading.Condition()


def _shared_window(root: str) -> int:
    """The context window its slots share, or 0 when this server answers one request at a time."""
    try:
        props = requests.get(root + "/props", timeout=5).json()
        return props["default_generation_settings"]["n_ctx"] if props["total_slots"] > 1 else 0
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return 0


def _size(root: str, body: dict) -> int:
    """How many tokens this request takes, pictures included. Counted by the server, a little on the high side."""
    pictures = 0

    def text(part):
        nonlocal pictures
        if part.get("type") == "image_url":
            pictures += 1
            return {}
        return part
    messages = [{**m, "content": [text(p) for p in m["content"]]} if isinstance(m["content"], list) else m
                for m in body["messages"]]
    sent = json.dumps([messages, body.get("tools")], ensure_ascii=False)
    try:
        r = requests.post(root + "/tokenize", json={"content": sent}, timeout=30)
        r.raise_for_status()
        count = len(r.json()["tokens"])
    except (requests.RequestException, ValueError, KeyError):
        count = len(sent) // 2
    return count + pictures * PICTURE_TOKENS


@contextmanager
def room(base_url: str, body: dict):
    """A place for this request beside the others on its server. Yields a function that waits a moment and says whether
    the request may start: ask it until it does. One that doesn't fit yet lets later ones that do go first, for a while."""
    root = _root(base_url)
    window = _shared_window(root) if is_local(base_url) else 0
    if not window:
        yield lambda: True
        return
    body.setdefault("max_tokens", REPLY_ROOM)
    mine = {"size": _size(root, body) + body["max_tokens"], "since": time.time(), "runs": False}
    with _moved:
        queue = _queues.setdefault(root, [])
        queue.append(mine)

    def fits() -> bool:
        running = sum(r["size"] for r in queue if r["runs"])
        earlier = [r for r in queue[:next(i for i, r in enumerate(queue) if r is mine)] if not r["runs"]]
        if not running and not earlier:
            return True                                        # alone it always goes, whatever its size
        return running + mine["size"] <= window and not any(time.time() - r["since"] > PATIENCE for r in earlier)

    def may_start() -> bool:
        with _moved:
            if not fits():
                _moved.wait(0.3)
            mine["runs"] = fits()
            return mine["runs"]
    try:
        yield may_start
    finally:
        with _moved:
            queue[:] = [r for r in queue if r is not mine]
            _moved.notify_all()


# ------------------------------------------------------------------ the context window
def _process(base_url: str) -> psutil.Process | None:
    """The llama-server behind this address, or None when it is another program or another computer."""
    url = urlsplit(base_url)
    if url.hostname not in ("127.0.0.1", "localhost", "::1") or not url.port:
        return None
    try:
        for c in psutil.net_connections("tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr.port == url.port and c.pid:
                proc = psutil.Process(c.pid)
                return proc if proc.name().lower() in ("llama-server.exe", "llama-server") else None
    except psutil.Error:
        pass
    return None


def _model(base_url: str) -> dict:
    r = requests.get(_root(base_url) + "/v1/models", timeout=5)
    r.raise_for_status()
    return r.json()["data"][0]


def info(base_url: str) -> dict | None:
    """{"size", "max"} in tokens when RioFlow can resize this server, else None."""
    if not _process(base_url):
        return None
    try:
        meta = _model(base_url)["meta"]
        return {"size": meta["n_ctx"], "max": meta["n_ctx_train"]}
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return None                                            # still loading


def with_context(cmd: list[str], size: int) -> list[str]:
    out, i = [], 0
    while i < len(cmd):
        if cmd[i] in FLAGS:
            i += 2
        elif cmd[i].startswith("--ctx-size="):
            i += 1
        else:
            out.append(cmd[i])
            i += 1
    return out + ["-c", str(size)]


def _busy(base_url: str) -> bool:
    try:
        r = requests.get(_root(base_url) + "/slots", timeout=5)
        return r.ok and any(s.get("is_processing") for s in r.json())
    except (requests.RequestException, ValueError):
        return False


def _start(cmd: list[str], cwd: str, env: dict, base_url: str, timeout: float = 600):
    # its own window, like the start files: closing RioFlow leaves the model running, closing the window stops it
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, **_own_window())
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError("the model stopped while loading")
        try:
            if requests.get(_root(base_url) + "/health", timeout=3).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    proc.kill()
    proc.wait(10)
    raise RuntimeError("the model did not finish loading in 10 minutes")


def resize(base_url: str, size: int) -> dict:
    """Restart the server with this context size and return its new info()."""
    if not _lock.acquire(blocking=False):
        raise ValueError("The context size is already being changed.")
    try:
        proc, now = _process(base_url), info(base_url)
        if not proc or not now:
            raise ValueError("This model isn't running in llama.cpp on this PC, so RioFlow can't change its context size.")
        if isinstance(size, bool) or not isinstance(size, int) or not MIN_CONTEXT <= size <= now["max"]:
            raise ValueError(f"Choose a context size from {MIN_CONTEXT:,} to {now['max']:,} tokens.")
        if size == now["size"]:
            return now
        if _busy(base_url):
            raise ValueError("The model is answering right now. Wait for it to finish, then change the size.")
        alias = _model(base_url)["id"]
        cmd, cwd, env = proc.cmdline(), proc.cwd(), proc.environ()
        proc.kill()
        proc.wait(30)
        try:
            _start(with_context(cmd, size), cwd, env, base_url)
        except (RuntimeError, OSError) as exc:
            _start(with_context(cmd, now["size"]), cwd, env, base_url)
            raise RuntimeError(f"{size:,} tokens didn't work: {exc}. This PC may not have enough free memory. "
                               f"The model is back at {now['size']:,} tokens.") from exc
        if re.fullmatch(r"[\w.-]+", alias):
            (config.HOME / f"context-{alias}.txt").write_text(f"{size}\n", encoding="ascii")
        return info(base_url) or {**now, "size": size}
    finally:
        _lock.release()
