"""RioFlow Companion's helper: does on this computer what the RioFlow on the user's PC asks for. The Companion window starts it when
the user switches that on, gives it the address, certificate and key on standard input, and shows what it reports on standard output.
It ends, with every command it started, when that input closes: the user pressed Stop, or the window is gone.
"""
import base64
import ctypes
import hashlib
import http.client
import json
import os
import queue
import ssl
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))       # run from source: desktop/ is two folders up
from desktop import hands  # noqa: E402

VERSION = "1.5.2"
BIGGEST = 40_000_000                            # bytes of a picture or document that is read
FILES = {"Write": hands.t_write, "Edit": hands.t_edit, "Glob": hands.t_glob, "Grep": hands.t_grep, "Bash": hands.t_bash, "PowerShell": hands.t_powershell,
         "BashOutput": hands.t_bash_output, "KillShell": hands.t_kill_shell, "run_python": hands.t_run_python}
APPS = {"desktop_snapshot": "snapshot", "desktop_look": "look", "desktop_click": "click", "desktop_type": "type_text", "desktop_press_keys": "press_keys", "desktop_scroll": "scroll",
        "desktop_focus_window": "focus_window", "launch_app": "launch"}
_out = threading.Lock()


def say(**what):
    """A line for the Companion window."""
    with _out:
        sys.stdout.write(json.dumps(what) + "\n")
        sys.stdout.flush()


# ===================================================================== commands end with this program
class _Limits(ctypes.Structure):               # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only the flags matter here
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sets", ctypes.c_size_t * 2), ("count", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_job = _k32.CreateJobObjectW(None, None)
_limits = _Limits(flags=0x2000)                # KILL_ON_JOB_CLOSE
if not _job or not _k32.SetInformationJobObject(_job, 9, ctypes.byref(_limits), ctypes.sizeof(_limits)):
    raise ctypes.WinError(ctypes.get_last_error())


# ===================================================================== talking to the PC
class Line(http.client.HTTPSConnection):
    """Only to the PC with the certificate the user agreed to: checked before anything is sent."""

    def __init__(self, host, port, pin, timeout):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE          # its own certificate: the pin below decides
        super().__init__(host, port, timeout=timeout, context=ctx)
        self.pin = pin

    def connect(self):
        super().connect()
        if hashlib.sha256(self.sock.getpeercert(True)).hexdigest() != self.pin:
            self.close()
            raise ssl.SSLError("another certificate")


class Refused(Exception):
    def __init__(self, status):
        super().__init__(str(status))
        self.status = status


class PC:
    def __init__(self, given: dict):
        self.host, self.port, self.pin, self.key = given["host"], int(given["port"]), given["pin"], given["key"]
        self.session = ""

    def post(self, path: str, body: dict, timeout: float = 30) -> dict:
        line = Line(self.host, self.port, self.pin, timeout)
        try:
            line.request("POST", "/api/laptop/" + path, json.dumps({"session": self.session, **body}, default=str).encode(),
                         {"Content-Type": "application/json", "X-Rio-Token": self.key})
            r = line.getresponse()
            data = r.read()
        finally:
            line.close()
        if r.status != 200:
            raise Refused(r.status)
        return json.loads(data)

    def surely(self, path: str, body: dict):
        """Again until it arrives, for a minute."""
        session, until = self.session, time.time() + 60
        while time.time() < until and session == self.session:
            try:
                return self.post(path, body)
            except Refused:
                return None
            except (OSError, http.client.HTTPException, ValueError):
                time.sleep(1.5)


# ===================================================================== doing it
class Work(hands.Context):
    """One chat's place on this computer. A job works with a copy that has its own folder and programs."""

    def __init__(self, pc: PC, chat: str):
        super().__init__()
        self.pc, self.chat, self.procs = pc, chat, []

    def at(self, cwd: str) -> "Work":
        job = Work(self.pc, self.chat)
        job.shells, job.cwd = self.shells, cwd
        return job

    def started(self, proc):
        _k32.AssignProcessToJobObject(_job, int(proc._handle))
        self.procs.append(proc)

    def woke(self, sid, command, text):
        self.pc.surely("woke", {"chat": self.chat, "sid": sid, "command": command, "text": text})

    def shell_ended(self, sid):
        sh = self.shells.get(sid)
        if sh and not sh.get("told"):
            sh["told"] = True
            text = sh["log"].read_text(encoding="utf-8", errors="replace")[-3000:].strip() or "(no output)"
            self.woke(sid, sh["command"], f"Ended with code {sh['proc'].returncode}.\n\n{text}")


def folder(path: str) -> str:
    p = Path(os.path.expandvars(os.path.expanduser(str(path).strip())))
    if not p.is_absolute() or not p.is_dir():
        raise ValueError(f"this folder doesn't exist on the laptop: {path}")
    return str(p)


def read(ctx, file_path, offset=None, limit=None, pages=None):
    path = hands._path(ctx, file_path)
    if path.is_dir():
        return {"error": f"{path} is a directory; use Bash (ls) or Glob to list it"}
    if path.suffix.lower() in hands.DOCUMENTS | hands.PICTURE_FILES:                # RioFlow on the PC reads these
        if path.stat().st_size > BIGGEST:
            return {"error": f"{path.name} is too big to read ({path.stat().st_size} bytes)"}
        return {"file": str(path), "data": base64.b64encode(path.read_bytes()).decode()}
    return hands.read_text(ctx, path, offset, limit)


class Helper:
    def __init__(self, given: dict):
        self.pc = PC(given)
        self.window = int(given.get("window") or 0)                                 # the Companion's process: never a target
        self.chats: dict[str, Work] = {}
        self.running: dict[str, Work] = {}
        self.known: set[str] = set()                                                # jobs that came already
        self.apps: queue.Queue = queue.Queue()                                      # windows are used from one thread only
        self.sky = False
        threading.Thread(target=self._apps, daemon=True).start()

    def _apps(self):
        from desktop import skywave
        skywave.OWN_PIDS.update({os.getpid(), self.window})
        skywave.SKY.make_way = self._make_way
        while True:
            job, answer = self.apps.get()
            try:
                if not self.sky:
                    raise RuntimeError("Sky Wave is off on this computer")
                answer.put({"out": skywave.SKY.do(getattr(skywave.SKY, APPS[job["tool"]]), **job["args"])})
            except Exception as exc:
                answer.put({"error": f"{type(exc).__name__}: {exc}"})

    @staticmethod
    def _make_way(x: int, y: int):
        """The Companion's bar must not catch a click that is meant for the window under it."""
        say(click=[x, y])
        time.sleep(0.15)

    def _do(self, job: dict):
        tool, args = job["tool"], job["args"] or {}
        if tool == "folder":
            return folder(args["path"])
        if tool == "project":
            return hands.project_folder(args["name"])
        if tool == "sky":
            self.sky = bool(args["on"])
            if not self.sky:
                from desktop.skywave import SKY
                SKY.off()
            say(sky=self.sky)
            return True
        if tool == "frame":
            if not self.sky:
                raise RuntimeError("Sky Wave is off on this computer")
            from desktop.skywave import SKY
            return base64.b64encode(SKY.frame()).decode()
        if tool in APPS:
            answer: queue.Queue = queue.Queue()
            self.apps.put((job, answer))
            got = answer.get()
            if "error" in got:
                raise RuntimeError(got["error"])
            return got["out"]
        ctx = self.chats.setdefault(job["chat"], Work(self.pc, job["chat"])).at(folder(job["cwd"]))
        self.running[job["id"]] = ctx
        return (read if tool == "Read" else FILES[tool])(ctx, **args)

    def do(self, job: dict):
        shown = job["tool"] not in ("frame", "sky", "folder", "project")
        if shown:
            say(busy=job["id"], tool=job["tool"])
        try:
            answer = {"out": self._do(job)}
        except TypeError as exc:
            answer = {"error": f"bad arguments for {job['tool']}: {exc}"}
        except Exception as exc:
            answer = {"error": f"{type(exc).__name__}: {exc}"}
        self.running.pop(job["id"], None)
        if shown:
            say(idle=job["id"])
        self.pc.surely("done", {"id": job["id"], **answer})

    def cancel(self, jid: str):
        if ctx := self.running.get(jid):
            for proc in ctx.procs:
                hands.end_tree(proc.pid)

    def loop(self):
        got, problem = [], None
        while True:
            try:
                if not self.pc.session:
                    self.pc.session = self.pc.post("hello", {"home": str(Path.home()), "version": VERSION}, 15)["session"]
                    got, problem = [], None
                    say(state="on")
                r = self.pc.post("next", {"got": got}, 40)
                if problem:
                    problem = None
                    say(state="on")
                got = []
                for jid in r["cancel"]:
                    self.cancel(jid)
                for job in r["jobs"]:
                    got.append(job["id"])
                    if job["id"] not in self.known:
                        self.known.add(job["id"])
                        threading.Thread(target=self.do, args=(job,), daemon=True).start()
                continue
            except Refused as exc:
                if exc.status in (401, 403, 400, 404):
                    say(state="refused", code=exc.status)
                    return
                self.pc.session = ""                                                # RioFlow was started again
                problem = problem or "busy"
            except (OSError, http.client.HTTPException, ValueError) as exc:
                why = "certificate" if "another certificate" in str(exc) else "away"
                if problem != why:
                    say(state=why)
                problem = why
            time.sleep(2)


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    helper = Helper(json.loads(sys.stdin.readline()))
    threading.Thread(target=helper.loop, daemon=True).start()
    while sys.stdin.readline():                                                     # until the window closes it
        pass
    helper.sky = False
    _k32.TerminateJobObject(_job, 1)                                                # every command it started
    try:
        if helper.pc.session:
            helper.pc.post("bye", {}, 2)
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
