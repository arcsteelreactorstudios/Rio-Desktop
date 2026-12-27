"""Persistent terminal sessions.

A session is a real interactive shell on a pseudo-terminal inside Kali, held open for as
long as the session lives. Directory, variables, functions, activated virtualenvs and
background jobs therefore persist by themselves; nothing is simulated.

kali/shell.sh makes the shell report, through invisible escape sequences, where each
command's output starts and ends and what it exited with. A command is written to a file
and sourced by the shell, so any text works: heredocs, loops, several lines.
"""

import asyncio
import base64
import logging
import re
import secrets
import shlex
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from .docker_manager import DockerManager, KaliError

log = logging.getLogger("kalibridge.sessions")

BUFFER_BYTES = 4_000_000        # terminal output kept per session
REPLAY_BYTES = 200_000          # what a newly attached dashboard terminal gets to see
ENDED_SESSIONS_KEPT = 20
SHELLS = {
    "bash": ["bash", "--rcfile", "/opt/kalibridge/shell.sh", "-i"],
    "zsh": ["zsh", "-i"],
}
KEYS = {
    "enter": "\r", "tab": "\t", "escape": "\x1b", "backspace": "\x7f", "space": " ",
    "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
    "ctrl-c": "\x03", "ctrl-d": "\x04", "ctrl-z": "\x1a", "ctrl-l": "\x0c", "ctrl-\\": "\x1c",
}
Key = Literal["enter", "tab", "escape", "backspace", "space", "up", "down", "right", "left",
              "ctrl-c", "ctrl-d", "ctrl-z", "ctrl-l", "ctrl-\\"]

_ESCAPES = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"      # OSC: titles and our own marks
    r"|\x1b[P_^X].*?\x1b\\"                   # DCS and friends
    r"|\x1b\[[0-?]*[ -/]*[@-~]"               # CSI: colours, cursor movement
    r"|\x1b[ -/]*[0-~]",                      # the short ones
    re.DOTALL,
)


def plain_text(raw: bytes) -> str:
    """Terminal output as a person would read it: no escapes, progress bars at their end."""
    text = _ESCAPES.sub("", raw.decode("utf-8", "replace")).replace("\r\n", "\n")
    lines = []
    for line in text.split("\n"):
        if "\r" in line:
            line = line.rstrip("\r").rsplit("\r", 1)[-1]
        while "\b" in line:
            shorter = re.sub(r"[^\b]\x08", "", line)
            line = shorter if shorter != line else line.replace("\b", "")
        lines.append(line)
    return "".join(c for c in "\n".join(lines) if c >= " " or c in "\n\t")


def clip(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    half = limit // 2
    return f"{text[:half]}\n\n[... {len(text) - limit} characters omitted ...]\n\n{text[-half:]}", True


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ExecutionResult(BaseModel):
    """What a command, script or piece of code did."""

    status: Literal["completed", "running", "timed_out", "session_ended"] = Field(
        description="'running' means it is still going in its session; follow it with terminal_status."
    )
    exit_code: int | None = None
    stdout: str = Field("", description="In a session this is the terminal output, which includes stderr.")
    stderr: str = ""
    duration_seconds: float
    cwd: str | None = None
    session_id: str | None = None
    command_id: int | None = None
    next_offset: int | None = Field(None, description="Pass to terminal_status to read only newer output.")
    truncated: bool = False
    full_output_files: list[str] = Field([], description="Files in Kali holding output that was too long.")
    note: str | None = None


class SessionInfo(BaseModel):
    session_id: str
    name: str
    shell: str
    status: Literal["idle", "busy", "ended"]
    cwd: str
    shell_pid: int | None
    created_at: str
    last_activity: str
    commands_run: int
    running_command: str | None


@dataclass
class Command:
    id: int
    text: str
    started_at: str = field(default_factory=now)
    started: float = field(default_factory=time.monotonic)
    start: int | None = None      # offsets into the session's output
    end: int | None = None
    exit_code: int | None = None
    duration: float | None = None

    @property
    def finished(self) -> bool:
        return self.duration is not None


class Session:
    def __init__(self, docker: DockerManager, name: str, shell: str) -> None:
        self.id = secrets.token_hex(4)
        self.name = name or f"session-{self.id}"
        self.shell = shell
        self.cwd = ""
        self.pid: int | None = None
        self.created_at = self.last_activity = now()
        self.ended = False
        self.commands: list[Command] = []
        self.current: Command | None = None
        self._docker = docker
        self._nonce = secrets.token_hex(8)
        self._mark = re.compile(rb"\x1b\]7770;" + self._nonce.encode() + rb";([^\x07]*)\x07")
        self._buffer = bytearray()
        self._base = 0            # offset of the first byte still in the buffer
        self._scanned = 0         # offset up to which marks have been handled
        self._news = asyncio.Event()
        self._viewers: set[asyncio.Queue[bytes | None]] = set()
        self._exec: Any = None
        self._stream: Any = None
        self._reader: asyncio.Task | None = None

    # --- life ---

    async def open(self, cwd: str, env: dict[str, str]) -> None:
        self.cwd = cwd
        self._exec, self._stream = await self._docker.open_terminal(
            SHELLS[self.shell], cwd,
            {**env, "TERM": "xterm-256color", "KALIBRIDGE_SESSION_ID": self.id, "KALIBRIDGE_NONCE": self._nonce,
             **({"ZDOTDIR": "/opt/kalibridge/zsh"} if self.shell == "zsh" else {})},
        )
        self._reader = asyncio.create_task(self._read())
        await self.resize(200, 50)
        if not await self.until(lambda: self.pid is not None or self.ended, 20) or self.ended:
            output = plain_text(bytes(self._buffer)).strip()
            await self.close()
            raise KaliError(f"The {self.shell} session did not start. {output}")

    async def _read(self) -> None:
        try:
            while message := await self._stream.read_out():
                self._feed(message.data)
        except Exception as error:
            log.warning("session %s lost its terminal: %s", self.id, error)
        finally:
            self._end()

    def _end(self) -> None:
        if self.ended:
            return
        self.ended = True
        if self.current:
            self.current.duration = time.monotonic() - self.current.started
            self.current.end = self.end_offset
            self.current = None
        for viewer in self._viewers:
            self._push(viewer, None)
        self._announce()

    async def close(self) -> None:
        """End the session and everything still running on its terminal."""
        if self.pid and not self.ended:
            try:
                await self._docker.agent("session_kill", shell_pid=self.pid, session_id=self.id)
            except KaliError as error:
                log.warning("could not clean up session %s: %s", self.id, error)
        if self._reader:
            self._reader.cancel()
        if self._stream:
            await self._stream.close()
        self._end()

    # --- output ---

    @property
    def end_offset(self) -> int:
        return self._base + len(self._buffer)

    def slice(self, start: int, end: int | None = None) -> bytes:
        end = self.end_offset if end is None else end
        return bytes(self._buffer[max(0, start - self._base):max(0, end - self._base)])

    def _feed(self, data: bytes) -> None:
        self._buffer += data
        self.last_activity = now()
        for match in self._mark.finditer(self._buffer, max(0, self._scanned - self._base)):
            self._scanned = self._base + match.end()
            self._on_mark(match[1].decode().split(";"), self._base + match.start(), self._scanned)
        # Rescan only the last stretch next time, enough for a mark split between two reads.
        self._scanned = max(self._scanned, self.end_offset - 8192)
        excess = len(self._buffer) - BUFFER_BYTES
        if excess > BUFFER_BYTES // 4:   # trim in big steps, not on every read
            del self._buffer[:excess]
            self._base += excess
        for viewer in list(self._viewers):
            self._push(viewer, data)
        self._announce()

    def _on_mark(self, parts: list[str], start: int, end: int) -> None:
        match parts:
            case ["S", pid]:
                self.pid = int(pid)
            case ["C", number] if self.current and self.current.id == int(number):
                self.current.start = end
            case ["D", number, code, cwd]:
                self.cwd = base64.b64decode(cwd).decode("utf-8", "replace")
                if number and self.current and self.current.id == int(number):
                    self.current.end = start
                    self.current.exit_code = int(code)
                    self.current.duration = time.monotonic() - self.current.started
                    self.current = None

    def _announce(self) -> None:
        self._news.set()
        self._news = asyncio.Event()

    async def until(self, condition, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not condition():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(self._news.wait(), remaining)
            except TimeoutError:
                pass
        return True

    # --- live viewers (the dashboard) ---

    def attach(self) -> tuple[bytes, asyncio.Queue[bytes | None]]:
        viewer: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=2000)
        if self.ended:
            viewer.put_nowait(None)
        else:
            self._viewers.add(viewer)
        return self.slice(max(self._base, self.end_offset - REPLAY_BYTES)), viewer

    def detach(self, viewer: asyncio.Queue) -> None:
        self._viewers.discard(viewer)

    def _push(self, viewer: asyncio.Queue, data: bytes | None) -> None:
        try:
            viewer.put_nowait(data)
        except asyncio.QueueFull:
            # Too slow to keep up: disconnect it. It can reattach and gets a replay.
            self._viewers.discard(viewer)
            while not viewer.empty():
                viewer.get_nowait()
            viewer.put_nowait(None)

    async def resize(self, columns: int, rows: int) -> None:
        try:
            await self._exec.resize(w=columns, h=rows)
        except Exception as error:  # the shell may just have exited
            log.debug("resize of session %s failed: %s", self.id, error)

    async def type(self, text: str) -> None:
        self._require_alive()
        await self._stream.write_in(text.encode())

    # --- commands ---

    def _require_alive(self) -> None:
        if self.ended:
            raise KaliError(f"Session {self.id} has ended. Create a new one with terminal_create_session.")

    async def execute(self, command: str, timeout: float, limit: int, separate_stderr: bool) -> ExecutionResult:
        self._require_alive()
        if self.current:
            raise KaliError(
                f"Session {self.id} is still running: {self.current.text[:200]!r}. Follow it with terminal_status, "
                "answer it with terminal_send_input, stop it with terminal_terminate(scope='command'), "
                "or use another session."
            )
        run = Command(len(self.commands) + 1, command)
        self.current = run            # claimed before the first await, so calls cannot overlap
        self.commands.append(run)
        try:
            stored = await self._docker.agent(
                "session_command", session_id=self.id, shell_pid=self.pid, command_id=run.id, command=command)
        except BaseException:
            self.current = None
            self.commands.remove(run)
            raise
        redirect = f" 2>{stored['path'].removesuffix('.sh')}.err" if separate_stderr else ""
        # Ctrl-E Ctrl-U first clears anything a person left half-typed at the prompt. The
        # leading space keeps the line out of the shell's own history.
        await self.type(f"\x05\x15 __kb_begin {run.id}; . {stored['path']}{redirect}\r")
        await self.until(lambda: run.finished or self.ended, timeout)
        result = self.result(run, limit)
        if separate_stderr and run.finished and not self.ended:
            captured = await self._docker.agent(
                "session_stderr", session_id=self.id, command_id=run.id, max_output=limit)
            result.stderr = captured["stderr"]
        return result

    def result(self, run: Command, limit: int, since: int | None = None) -> ExecutionResult:
        start = run.start if since is None else since
        end = self.end_offset if run.end is None else run.end
        stdout, truncated = clip(plain_text(self.slice(start, end)) if start is not None else "", limit)
        note = None
        if start is not None and start < self._base:
            truncated, note = True, "The oldest output is gone; redirect long output to a file to keep all of it."
        if not run.finished:
            status = "running"
            note = "Still running. Follow with terminal_status, or answer a prompt with terminal_send_input."
        else:
            status = "session_ended" if run.exit_code is None else "completed"
        return ExecutionResult(
            status=status, exit_code=run.exit_code, stdout=stdout, truncated=truncated, note=note,
            duration_seconds=round(run.duration or time.monotonic() - run.started, 3),
            cwd=self.cwd, session_id=self.id, command_id=run.id, next_offset=end,
        )

    async def send(self, text: str, wait: float, limit: int) -> dict[str, Any]:
        """Type into the session and collect what comes back: until the running command
        finishes, or the terminal has gone quiet, or `wait` seconds have passed."""
        before, run = self.end_offset, self.current
        await self.type(text)
        deadline = time.monotonic() + wait
        while (remaining := deadline - time.monotonic()) > 0 and not self.ended:
            if run and run.finished:
                break
            seen = self.end_offset
            quiet = 0.6 if seen > before else remaining
            if not await self.until(lambda: self.end_offset > seen or self.ended, min(quiet, remaining)):
                break
        end = run.end if run and run.end is not None else self.end_offset
        output, truncated = clip(plain_text(self.slice(before, end)), limit)
        return {
            "output": output, "truncated": truncated, "next_offset": self.end_offset,
            "command_finished": run.finished if run else None,
            "exit_code": run.exit_code if run else None,
            "session": self.info().model_dump(),
        }

    def info(self) -> SessionInfo:
        return SessionInfo(
            session_id=self.id, name=self.name, shell=self.shell, cwd=self.cwd, shell_pid=self.pid,
            status="ended" if self.ended else "busy" if self.current else "idle",
            created_at=self.created_at, last_activity=self.last_activity, commands_run=len(self.commands),
            running_command=self.current.text[:500] if self.current else None,
        )


class SessionManager:
    def __init__(self, docker: DockerManager) -> None:
        self._docker = docker
        self._sessions: OrderedDict[str, Session] = OrderedDict()

    async def start(self) -> None:
        try:
            reaped = await self._docker.agent("session_reap", wait=15)
            if reaped["reaped"]:
                log.info("closed %d shells left by a previous run", reaped["reaped"])
        except KaliError as error:
            log.warning("Kali is not available yet: %s", error)

    async def close(self) -> None:
        await asyncio.gather(*(s.close() for s in self._sessions.values() if not s.ended), return_exceptions=True)

    async def create(self, name: str = "", shell: str = "bash", cwd: str = "/workspace",
                     env: dict[str, str] | None = None) -> Session:
        session = Session(self._docker, name, shell)
        await session.open(cwd, env or {})
        self._sessions[session.id] = session
        ended = [s for s in self._sessions.values() if s.ended]
        for old in ended[:-ENDED_SESSIONS_KEPT]:
            del self._sessions[old.id]
        log.info("session %s created", session.id)
        return session

    def get(self, session_id: str) -> Session:
        if session := self._sessions.get(session_id):
            return session
        alive = [s.id for s in self._sessions.values() if not s.ended]
        raise KaliError(f"No session '{session_id}'. Open sessions: {', '.join(alive) or 'none'}.")

    def list(self, include_ended: bool = True) -> list[SessionInfo]:
        return [s.info() for s in self._sessions.values() if include_ended or not s.ended]


def in_session(command: str, cwd: str | None, env: dict[str, str] | None) -> str:
    """Prefix a session command with the directory change and exports it asked for."""
    lines = [f"export {name}={shlex.quote(value)}" for name, value in (env or {}).items()]
    if cwd:
        lines.append(f"cd -- {shlex.quote(cwd)} || return")
    return "\n".join([*lines, command])
