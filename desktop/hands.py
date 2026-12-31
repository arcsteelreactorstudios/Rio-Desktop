"""The tools that work with files and commands. RioFlow uses them on the PC it runs on, and RioFlow Companion's helper program
(packaging/companion/helper.py) uses the same ones on a laptop, so this module needs nothing of the rest of the app.

Every tool gets a context: where it works (cwd, shells) and what to do around it (Context below, or ToolContext in tools.py).
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

GIT_BASH = next((p for p in [r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"]
                 if os.path.exists(p)), shutil.which("bash"))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_OUT = 12000
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build"}
DOCUMENTS = {".pdf", ".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".pptm"}       # desktop/documents.py reads them: not plain text
PICTURE_FILES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


class Context:
    """What happens around the tools, when nothing else is wanted."""
    cwd = ""

    def __init__(self):
        self.shells: dict[str, dict] = {}               # background commands

    def keep(self, path: Path, write):
        """Change a file with write()."""
        write()

    def started(self, proc):
        """A program was started."""

    def woke(self, sid: str, command: str, text: str):
        """A background command wrote something the model waits for."""

    def shell_ended(self, sid: str):
        """A background command is over."""


def _path(ctx, p: str) -> Path:
    path = Path(os.path.expandvars(os.path.expanduser(p)))
    return path if path.is_absolute() else Path(ctx.cwd) / path


def _clip(text: str, limit: int = MAX_OUT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + f"\n\n...[{len(text) - limit} characters cut]...\n\n" + text[-half:]


def _documents() -> Path:
    """The user's Documents folder, wherever Windows keeps it (OneDrive can have moved it)."""
    found = ctypes.c_wchar_p()
    known = uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le
    if ctypes.windll.shell32.SHGetKnownFolderPath(known, 0, None, ctypes.byref(found)) == 0:
        path = Path(found.value)
        ctypes.windll.ole32.CoTaskMemFree(found)
        return path
    return Path.home() / "Documents"


def project_folder(name: str) -> str:
    """Make a new folder for a project; one that is there already is never taken."""
    clean = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", str(name)).split())[:60].strip(". ")
    if not clean or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", clean):
        raise ValueError("give the project a short name")
    for n in range(1, 100):
        path = _documents() / (clean if n == 1 else f"{clean} {n}")
        try:
            path.mkdir(parents=True)
            return str(path)
        except FileExistsError:
            continue
    raise ValueError("there are too many folders with this name: choose another one")


# ===================================================================== files
def read_text(ctx, path: Path, offset=None, limit=None, lines: list[str] | None = None) -> str | dict:
    """Numbered lines of a text file, or of the lines somebody else took out of a document."""
    if lines is None:
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            return {"error": f"{path.name} is a binary file ({len(data)} bytes); it cannot be read as text"}
        lines = data.decode("utf-8", errors="replace").splitlines()
    start = max(int(offset or 1), 1)
    end = start - 1 + int(limit or 2000)
    body = "\n".join(f"{i:>6}\t{line[:2000]}" for i, line in enumerate(lines[start - 1:end], start))
    more = f"\n...({len(lines) - end} more lines; read on with offset={end + 1})" if len(lines) > end else ""
    return _clip(body, 60000) + more if lines else "(empty file)"


def t_write(ctx, file_path, content):
    path = _path(ctx, file_path)
    if path.suffix.lower() in DOCUMENTS:
        return {"error": f"Write makes plain text files, so {path.name} would not open. Make it with run_python and a library such "
                         "as python-docx, openpyxl or python-pptx."}
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists()
    ctx.keep(path, lambda: path.write_text(content, encoding="utf-8", newline=""))
    return {"file_path": str(path), "action": "overwrote" if existed else "created",
            "lines": content.count("\n") + 1}


def t_edit(ctx, file_path, old_string, new_string, replace_all=False):
    path = _path(ctx, file_path)
    text = path.read_bytes().decode("utf-8")
    if "\r\n" in text and "\r\n" not in old_string:           # Read shows plain lines: keep the file's own line endings
        old_string, new_string = old_string.replace("\n", "\r\n"), new_string.replace("\r\n", "\n").replace("\n", "\r\n")
    n = text.count(old_string)
    if not old_string:
        return {"error": "old_string is empty; use Write to create a file"}
    if n == 0:
        return {"error": "old_string was not found in the file. Read the file again and copy the text exactly, "
                         "including indentation"}
    if n > 1 and not replace_all:
        return {"error": f"old_string occurs {n} times; add surrounding lines to make it unique, or set replace_all"}
    changed = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
    ctx.keep(path, lambda: path.write_text(changed, encoding="utf-8", newline=""))
    return {"file_path": str(path), "replacements": n if replace_all else 1}


def t_glob(ctx, pattern, path=None):
    root = _path(ctx, path or ".")
    hits = []
    for p in root.glob(pattern):
        if not SKIP_DIRS.intersection(p.relative_to(root).parts[:-1]) and p.is_file():
            hits.append(p)
        if len(hits) >= 2000:
            break
    hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return "\n".join(str(p) for p in hits[:200]) + (f"\n...({len(hits) - 200} more)" if len(hits) > 200 else "") \
        if hits else "No files found"


def t_grep(ctx, pattern, path=None, glob=None, output_mode="files_with_matches", type=None, head_limit=None,
           multiline=False, **flags):
    root = _path(ctx, path or ".")
    rg = shutil.which("rg")
    if rg:
        args = [rg, "--no-heading", "--color", "never"]
        args += {"files_with_matches": ["-l"], "count": ["-c"]}.get(output_mode, ["-n"])
        if flags.get("-i"):
            args.append("-i")
        for k in ("-A", "-B", "-C"):
            if flags.get(k) and output_mode == "content":
                args += [k, str(int(flags[k]))]
        if glob:
            args += ["--glob", glob]
        if type:
            args += ["--type", type]
        if multiline:
            args += ["-U", "--multiline-dotall"]
        args += ["-e", pattern, str(root)]
        out = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=60, creationflags=NO_WINDOW).stdout
    else:                                                     # plain Python fallback
        rx = re.compile(pattern, (re.I if flags.get("-i") else 0) | (re.S | re.M if multiline else 0))
        files = [root] if root.is_file() else [p for p in root.rglob(glob or "*")
                                                if p.is_file() and not SKIP_DIRS.intersection(p.parts)]
        rows = []
        for f in files[:20000]:
            try:
                text = f.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if output_mode == "files_with_matches":
                if rx.search(text):
                    rows.append(str(f))
            elif output_mode == "count":
                c = len(rx.findall(text))
                if c:
                    rows.append(f"{f}:{c}")
            else:
                rows += [f"{f}:{i}:{line}" for i, line in enumerate(text.splitlines(), 1) if rx.search(line)]
        out = "\n".join(rows)
    lines = out.splitlines()
    if head_limit:
        lines = lines[:int(head_limit)]
    return _clip("\n".join(lines)) if lines else "No matches found"


# ===================================================================== shells
WAKE_GAP = 30                                  # seconds between two messages about the output of one command


PS_UTF8 = "[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false; "      # else é and the like come out wrong


def _shell_args(command: str, kind: str):
    if kind == "powershell":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PS_UTF8 + command]
    if GIT_BASH:
        return [GIT_BASH, "-c", command]
    return ["cmd.exe", "/c", command]


def _finish(ctx, args: list[str], timeout: float, env: dict) -> tuple[int, str, str, bool]:
    """Run a program to its end: (exit code, output, errors, whether it took too long and was ended)."""
    p = subprocess.Popen(args, cwd=ctx.cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, creationflags=NO_WINDOW,
                         text=True, encoding="utf-8", errors="replace")
    ctx.started(p)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err, False
    except subprocess.TimeoutExpired:
        end_tree(p.pid)                                  # with what it started: a child keeps the output open
        out, err = p.communicate()
        return p.returncode, out, err, True


def end_tree(pid: int):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=NO_WINDOW)


def _run_shell(ctx, command, timeout, kind, background=False, wake_on=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    look_for = re.compile(wake_on, re.IGNORECASE) if wake_on else None
    background = background or bool(wake_on)
    if background:
        sid = "shell_" + uuid.uuid4().hex[:6]
        log = Path(tempfile.gettempdir()) / f"rio_{sid}.log"
        fh = open(log, "w", encoding="utf-8", errors="replace")
        proc = subprocess.Popen(_shell_args(command, kind), cwd=ctx.cwd, stdout=fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW)
        ctx.started(proc)
        ctx.shells[sid] = {"proc": proc, "log": log, "read": 0, "command": command}

        def follow():
            seen, quiet = 0, 0.0                         # characters read; no second message before this time
            while look_for and proc.poll() is None:
                time.sleep(1)
                if time.time() < quiet or sid not in ctx.shells:
                    continue
                text = log.read_text(encoding="utf-8", errors="replace")
                whole = text.rfind("\n") + 1             # a line that is still being written waits for its end
                hits = [line for line in text[seen:whole].splitlines() if look_for.search(line)]
                seen = max(seen, whole)
                if hits:
                    quiet = time.time() + WAKE_GAP
                    ctx.woke(sid, command, "Still running. New output you wanted to know about:\n\n" + "\n".join(hits[-20:])[-3000:])
            proc.wait()
            fh.close()
            time.sleep(0.5)                              # a KillShell or BashOutput that is just running comes first
            ctx.shell_ended(sid)
        threading.Thread(target=follow, daemon=True, name=sid).start()
        return {"bash_id": sid, "status": "running in background",
                "next": f"You are told when it ends{' or prints a line that fits wake_on' if look_for else ''}: don't wait for it. BashOutput(bash_id) shows its output so far, "
                        "KillShell(shell_id) stops it."}
    t = min(max(float(timeout or 120000) / 1000, 1), 600)
    code, out, err, late = _finish(ctx, _shell_args(command, kind), t, env)
    if late:
        return {"error": f"timed out after {t:.0f}s (use run_in_background for long commands)", "output": _clip(out)}
    out += ("\n" if out else "") + err if err else ""
    return {"exit_code": code, "output": _clip(out.strip()) or "(no output)"}


def t_bash(ctx, command, timeout=None, description=None, run_in_background=False, wake_on=None):
    return _run_shell(ctx, command, timeout, "bash", bool(run_in_background), wake_on)


def t_powershell(ctx, command, timeout=None, description=None, run_in_background=False, wake_on=None):
    return _run_shell(ctx, command, timeout, "powershell", bool(run_in_background), wake_on)


def t_bash_output(ctx, bash_id):
    sh = ctx.shells.get(bash_id)
    if not sh:
        return {"error": f"no background shell {bash_id}; running: {list(ctx.shells)}"}
    text = sh["log"].read_text(encoding="utf-8", errors="replace")
    new, sh["read"] = text[sh["read"]:], len(text)
    code = sh["proc"].poll()
    if code is not None:
        sh["told"] = True                                    # no message about it any more
    return {"status": "running" if code is None else f"exited with code {code}", "new_output": _clip(new) or "(none)"}


def t_kill_shell(ctx, shell_id):
    sh = ctx.shells.pop(shell_id, None)
    if not sh:
        return {"error": f"no background shell {shell_id}"}
    end_tree(sh["proc"].pid)
    return {"killed": shell_id}


def _python() -> list[str] | None:
    """The user's Python (the installed app is not one); the app's own when run from source."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    for name, extra in (("py", ["-3"]), ("python", []), ("python3", [])):
        exe = shutil.which(name)
        if exe and "WindowsApps" not in exe:             # skip the Microsoft Store stub
            return [exe, *extra]
    return None


def t_run_python(ctx, code):
    py = _python()
    if not py:
        return {"error": "Python is not installed on this PC. Ask the user before installing it "
                         "(winget install -e --id Python.Python.3.13)."}
    # not -I: the program has to be able to import the modules in the working folder it tests
    code, out, err, late = _finish(ctx, [*py, "-c", code], 120, dict(os.environ, PYTHONIOENCODING="utf-8"))
    if late:
        return {"error": "timed out after 120s", "stdout": _clip(out, 8000), "stderr": _clip(err, 4000)}
    return {"stdout": _clip(out, 8000), "stderr": _clip(err, 4000), "exit_code": code}
