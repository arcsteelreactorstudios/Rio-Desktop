"""KaliBridge in RioFlow: an optional Kali Linux computer, in Docker, that RioFlow uses through MCP.

KaliBridge itself ships unchanged in the bundle's kalibridge/ folder. RioFlow only runs its own scripts (install.ps1,
start.ps1, stop.ps1), which start Docker Desktop, make the access token and check that MCP answers, and then
connects to it as an MCP server. A KaliBridge that is already on this PC is used where it is; otherwise RioFlow sets
up a copy in RIO_HOME/kalibridge, with container names of its own so that the two can never replace each other.

The model's calls to it go through call(): when KaliBridge is off, RioFlow turns it on first.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import webbrowser
import winreg
from collections import deque
from pathlib import Path

import psutil

from desktop import config
from desktop.mcp import HUB

PACKAGE = config.BUNDLE / "kalibridge"
OWN = config.HOME / "kalibridge"
OWN_NAME, USUAL_NAME = "rio-kalibridge", "kalibridge"
MARKER = OWN / ".rio-package"                 # which version of PACKAGE the images were built from
SIZES = {"small": "", "full": "kali-linux-headless"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW
PATIENCE = 600                                # seconds a call waits for KaliBridge to start: Docker can be slow
PAUSE = 60                                    # after a failed start the model gets the same answer for this long


_docker: tuple[float, str] = (0.0, "")


def find_docker() -> str:
    """docker.exe, or "" when Docker is not installed. Asked for with every refresh, and slow to look up."""
    global _docker
    if time.time() - _docker[0] > 30:
        _docker = (time.time(), _look_for_docker())
    return _docker[1]


def _look_for_docker() -> str:
    """It is often not on a desktop app's PATH."""
    found = shutil.which("docker")
    if found:
        return found
    folders = [Path(os.environ.get("ProgramFiles", "")) / "Docker" / "Docker",
               Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop"]
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Docker Desktop") as k:
                folders.insert(0, Path(winreg.QueryValueEx(k, "InstallLocation")[0]))
        except OSError:
            pass
    for f in folders:
        exe = f / "resources" / "bin" / "docker.exe"
        if exe.is_file():
            return str(exe)
    return ""


def _is_kalibridge(folder: Path) -> bool:
    return all((folder / f).is_file() for f in ("start.ps1", "stop.ps1", "docker-compose.yml"))


def _package_version() -> str:
    h = hashlib.sha256()
    for p in sorted(PACKAGE.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(p.relative_to(PACKAGE).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


def _free_port(first: int = 8765) -> int:
    for port in range(first, first + 50):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free port for KaliBridge")


class KaliBridge:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = ""                        # what RioFlow is doing now: "start" or "stop"
        self.step = self.error = ""
        self.log: deque = deque(maxlen=60)
        self.proc: subprocess.Popen | None = None
        self.cancelled = False
        self.failed = 0.0                     # when turning it on for the model last went wrong

    # ------------------------------------------------------------ which KaliBridge
    def _entry(self, name: str) -> str:
        """The MCP server in RioFlow's list that connects to this KaliBridge."""
        for server, spec in HUB.specs().items():
            args = spec.get("args", [])
            if f"{name}-server" in args and "app.main" in args:
                return server
        return ""

    def _known(self) -> tuple[str, Path | None]:
        """(container name, folder) of the KaliBridge RioFlow uses, as far as can be told without Docker."""
        if (OWN / ".env").is_file():
            return OWN_NAME, OWN
        saved = config.load()["kalibridge_dir"]
        if saved and _is_kalibridge(Path(saved)):
            return USUAL_NAME, Path(saved)
        return (USUAL_NAME, None) if self._entry(USUAL_NAME) else ("", None)

    def _connected(self, name: str) -> bool:
        srv = HUB.servers.get(self._entry(name)) if name else None
        return bool(srv and srv.proc.poll() is None)

    def status(self) -> dict:
        name, folder = self._known()
        return {"setup": bool(name), "own": folder == OWN, "folder": str(folder or ""), "docker": bool(find_docker()),
                "connected": self._connected(name), "server": self._entry(name) if name else "",
                "busy": self.busy, "step": self.step, "error": self.error, "log": list(self.log)[-12:]}

    # ------------------------------------------------------------ running its scripts
    def _run(self, args: list[str], what: str):
        if self.cancelled:
            raise RuntimeError("Cancelled.")
        env = dict(os.environ, BUILDKIT_PROGRESS="plain")
        env["PATH"] = str(Path(find_docker()).parent) + os.pathsep + env.get("PATH", "")
        self.proc = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                     text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)

        def read(out=self.proc.stdout):
            for line in out:
                line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line).strip()
                if line and "Access token" not in line:
                    self.log.append(line[:300])
                    if line.startswith("==> "):
                        self.step = line[4:]
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        code = self.proc.wait()               # not the end of the output: Docker Desktop may keep the pipe open
        reader.join(3)
        if self.cancelled:
            raise RuntimeError("Cancelled.")
        if code:
            raise RuntimeError(f"{what} did not finish. " + " ".join(list(self.log)[-3:]))

    def _script(self, folder: Path, script: str):
        self._run(["-File", str(folder / script)], script)

    def _docker(self, *args) -> str:
        r = subprocess.run([find_docker(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, creationflags=NO_WINDOW)
        return r.stdout.strip() if r.returncode == 0 else ""

    def _start_docker(self):
        self.step = "Checking Docker"
        common = str(PACKAGE / "scripts" / "common.ps1").replace("'", "''")
        self._run(["-Command", f". '{common}'; Start-DockerEngine"], "Starting Docker")

    def _existing(self) -> Path | None:
        """The folder of a KaliBridge that was set up outside RioFlow, from its container."""
        raw = self._docker("inspect", f"{USUAL_NAME}-server", "--format", "{{json .Config.Labels}}")
        folder = json.loads(raw).get("com.docker.compose.project.working_dir", "") if raw else ""
        return Path(folder) if folder and _is_kalibridge(Path(folder)) else None

    def _healthy(self, name: str) -> bool:
        return all(self._docker("inspect", f"{name}-{part}", "--format", "{{.State.Health.Status}}") == "healthy"
                   for part in ("kali", "server"))

    # ------------------------------------------------------------ actions
    def _prepare(self, size: str):
        """RioFlow's own copy: KaliBridge's files, and settings that keep it apart from any other."""
        shutil.copytree(PACKAGE, OWN, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        for d in ("workspace", "data", "logs"):
            (OWN / d).mkdir(exist_ok=True)
        env = OWN / ".env"
        if env.exists():
            return
        text = (OWN / ".env.example").read_text(encoding="utf-8")
        for key, value in (("KALI_METAPACKAGE", SIZES[size]), ("KALIBRIDGE_PORT", _free_port())):
            text = re.sub(rf"(?m)^{key}=.*$", f"{key}={value}", text)
        text += f"\n# Set by RioFlow.\nKALIBRIDGE_NAME={OWN_NAME}\nKALI_IMAGE={OWN_NAME}-kali:latest\n"
        env.write_text(text, encoding="utf-8", newline="\n")          # install.ps1 fills in the token

    def _start(self, size: str):
        if not find_docker():
            raise RuntimeError("Docker Desktop is not installed.")
        self._start_docker()
        name, folder = self._known()
        if folder is None:
            folder = self._existing()
            if folder:
                name = USUAL_NAME
                config.update(kalibridge_dir=str(folder))
            elif size:
                self._prepare(size)
                name, folder = OWN_NAME, OWN
            else:
                raise RuntimeError("KaliBridge is not set up on this PC yet.")
        if folder == OWN and (not MARKER.exists() or MARKER.read_text() != _package_version()):
            self._prepare(size or "small")    # first setup, or RioFlow was updated with a newer KaliBridge
            self._script(OWN, "install.ps1")
            MARKER.write_text(_package_version())
        if not self._healthy(name):
            self._script(folder, "start.ps1")
        self.step = "Connecting RioFlow"
        if not self._connected(name):
            server = self._entry(name)
            if server:
                error = HUB.restart(server)["error"]
            else:
                server = "kali" if "kali" not in HUB.specs() else "kalibridge"
                error = HUB.add(server, find_docker(), ["exec", "-i", f"{name}-server", "python", "-m", "app.main", "stdio"]).get("error")
            if error:
                raise RuntimeError(error)

    def _stop(self):
        name, folder = self._located()
        srv = HUB.servers.pop(self._entry(name), None)
        if srv:
            srv.close()
        self._script(folder, "stop.ps1")

    def _located(self) -> tuple[str, Path]:
        name, folder = self._known()
        folder = folder or self._existing()
        if not folder:
            raise RuntimeError("KaliBridge was not found. Is Docker running?")
        return name or USUAL_NAME, folder

    def _begin(self, what: str, action, *args):
        with self.lock:
            if self.busy:
                raise RuntimeError("KaliBridge is busy. Wait until it is done.")
            self.busy, self.step, self.error, self.cancelled = what, "", "", False
            self.log.clear()

        def job():
            try:
                action(*args)
            except Exception as exc:
                self.error = "" if self.cancelled else str(exc)[:1500]
            finally:
                self.proc, self.step, self.busy = None, "", ""
        threading.Thread(target=job, daemon=True, name="kalibridge").start()

    def start(self, size: str = ""):
        if size and size not in SIZES:
            raise ValueError("size must be small or full")
        self._begin("start", self._start, size)

    def stop(self):
        self._begin("stop", self._stop)

    # ------------------------------------------------------------ for the model
    def server(self) -> str:
        """Its name among the MCP servers, or "" when it isn't set up or its tools are switched off."""
        name, _ = self._known()
        return self._entry(name) if name else ""

    def _running(self, name: str) -> bool:
        try:
            return all(self._docker("inspect", f"{name}-{part}", "--format", "{{.State.Running}}") == "true" for part in ("kali", "server"))
        except subprocess.TimeoutExpired:
            return True                       # Docker is only slow: leave it alone

    def turn_on(self, stopped=lambda: False) -> str:
        """Start it if it is off, and wait until its tools work. Returns what went wrong, or ""."""
        if not self.server():
            return "KaliBridge isn't set up, or the user has switched its tools off."
        name, _ = self._known()
        if self._connected(name) and self._running(name):
            return ""
        if not self.busy and self.error and time.time() - self.failed < PAUSE:
            return self.error
        try:
            self.start()
        except RuntimeError:                  # it is already being started, or stopped
            pass
        end = time.time() + PATIENCE
        while self.busy:
            if stopped():
                return "Stopped by the user."
            if time.time() > end:
                return "KaliBridge is still starting. Try again in a few minutes."
            time.sleep(0.3)
        if self._connected(name):
            return ""
        self.failed = time.time()
        return self.error or "KaliBridge was turned off just now."

    def call(self, tool: str, args: dict, stopped=lambda: False) -> str:
        """Run a tool of any MCP server; KaliBridge is turned on first when it is off."""
        server = self.server()
        if not server or not tool.startswith(server + "__"):
            return HUB.call(tool, args)
        name, _ = self._known()
        if not self._connected(name) and (error := self.turn_on(stopped)):
            return json.dumps({"error": f"KaliBridge is off and could not be turned on: {error}"})
        out = HUB.call(tool, args)
        if out.startswith('{"error"') and not (self._connected(name) and self._running(name)):
            # it stopped during the call: running that again by itself could do something twice
            error = self.turn_on(stopped)
            return json.dumps({"error": "KaliBridge stopped during this call. " + (f"It could not be turned on again: {error}" if error else
                               "It is on again now. The command may have run in part: check that, then run it again if needed.")})
        return out

    def cancel(self):
        """Stop the script and the docker commands it runs, but not Docker Desktop, which it may have started."""
        self.cancelled = True
        proc = self.proc
        if not proc:
            return
        try:
            family = [psutil.Process(proc.pid), *psutil.Process(proc.pid).children(recursive=True)]
            for p in family:
                if p.name().lower() in ("powershell.exe", "docker.exe", "docker-compose.exe", "docker-buildx.exe", "cmd.exe"):
                    p.kill()
        except psutil.NoSuchProcess:
            pass

    def open_dashboard(self):
        """In the browser on this PC, signed in. The token goes only to that browser, never to RioFlow's window or phone."""
        _, folder = self._located()
        env = dict(re.findall(r"(?m)^\s*([A-Z_]+)\s*=\s*(.*?)\s*$", (folder / ".env").read_text(encoding="utf-8")))
        webbrowser.open(f"http://127.0.0.1:{env.get('KALIBRIDGE_PORT') or 8765}/#token={env.get('KALIBRIDGE_TOKEN', '')}")


KALI = KaliBridge()
