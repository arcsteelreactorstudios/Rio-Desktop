"""Tools RioFlow made for itself: small programs it wrote, tried out and kept, to use again in any chat.

Each is a folder RIO_HOME/tools/<name> with tool.json (what it does, its arguments) and the program. A program reads its
arguments as JSON from standard input and prints its answer. Keys it needs come as environment variables from Windows'
credential store: the model and tool.json only know their names.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import keyring

from desktop import config

DIR = config.HOME / "tools"
FILES = {"python": "tool.py", "powershell": "tool.ps1", "bash": "tool.sh", "javascript": "tool.js"}
KEYS = "RioFlow tool keys"
LONGEST = 600                                # seconds a tool may run
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def every() -> dict[str, dict]:
    """{name: {"name", "about", "arguments", "language", "keys"}}"""
    found = {}
    for file in sorted(DIR.glob("*/tool.json")) if DIR.is_dir() else ():
        try:
            tool = json.loads(file.read_text(encoding="utf-8"))
            if (file.parent / FILES[tool["language"]]).is_file():
                found[file.parent.name] = {**tool, "name": file.parent.name}
        except (OSError, ValueError, KeyError, TypeError):
            continue                         # half written, or edited by hand into something else
    return found


def get(name: str) -> dict:
    tool = every()[name]
    return {**tool, "code": (DIR / name / FILES[tool["language"]]).read_text(encoding="utf-8-sig"), "folder": str(DIR / name)}


def has_key(key: str) -> bool:
    return bool(keyring.get_password(KEYS, key))


def set_key(key: str, value: str):
    if not any(key in t["keys"] for t in every().values()):
        raise KeyError(key)
    keyring.set_password(KEYS, key, value)


def public() -> list[dict]:
    return [{**t, "missing": [k for k in t["keys"] if not has_key(k)]} for t in every().values()]


def checked(name: str, about: str, code: str, language: str = "python", arguments: dict | None = None, keys: list | None = None) -> dict:
    name = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:50]
    about, code = " ".join(str(about).split())[:300], str(code).strip()
    if not name or not about or not code:
        raise ValueError("a tool needs a name, a description and its code")
    if language not in FILES:
        raise ValueError(f"language must be one of {', '.join(FILES)}")
    if len(code) > 200_000:
        raise ValueError("the code is too long (over 200,000 characters)")
    if not isinstance(arguments or {}, dict):
        raise ValueError("arguments must be an object: each name with what it is for")
    keys = keys or []
    if not isinstance(keys, list) or not all(isinstance(k, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,60}", k) for k in keys):
        raise ValueError("keys must be names like OPENAI_API_KEY")
    if clash := [k for k in keys if k in os.environ and not has_key(k) and not k.endswith(("KEY", "TOKEN", "SECRET", "PASSWORD"))]:
        raise ValueError(f"{clash[0]} is already used by Windows: choose another name")
    return {"name": name, "about": about, "code": code, "language": language, "keys": keys,
            "arguments": {str(k)[:60]: " ".join(str(v).split())[:200] for k, v in (arguments or {}).items()}}


def _write(folder: Path, tool: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / FILES[tool["language"]]
    # Windows PowerShell reads a file without this mark in an old alphabet
    file.write_text(tool["code"] + "\n", encoding="utf-8-sig" if tool["language"] == "powershell" else "utf-8", newline="\n")
    return file


def save(tool: dict) -> str:
    folder = DIR / tool["name"]
    _write(folder, tool)
    for language, other in FILES.items():
        if language != tool["language"]:
            (folder / other).unlink(missing_ok=True)
    text = json.dumps({k: tool[k] for k in ("about", "arguments", "language", "keys")}, ensure_ascii=False, indent=1)
    (folder / "tool.json").write_text(text, encoding="utf-8")
    return tool["name"]


def delete(name: str):
    keys = every()[name]["keys"]
    shutil.rmtree(DIR / name)
    still = {k for t in every().values() for k in t["keys"]}
    for key in keys:
        if key not in still and has_key(key):
            keyring.delete_password(KEYS, key)


def _command(language: str, file: Path) -> list[str]:
    from desktop import tools                # it imports this module
    if language == "powershell":
        path = str(file).replace("'", "''")
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                f"{tools.PS_UTF8}& '{path}'; exit $LASTEXITCODE"]
    program = {"python": tools._python(), "bash": tools.GIT_BASH and [tools.GIT_BASH],
               "javascript": shutil.which("node") and [shutil.which("node")]}[language]
    if not program:
        raise ValueError(f"{ {'python': 'Python', 'bash': 'Git Bash', 'javascript': 'Node.js'}[language] } is not installed on this PC")
    return [*program, str(file)]


def _run(tool: dict, file: Path, arguments: dict, cwd: str) -> dict:
    missing = [k for k in tool["keys"] if not has_key(k)]
    if missing:
        return {"error": f"It needs {', '.join(missing)}. The user can enter that in Settings > Tools; never ask for it in the chat."}
    keys = {k: keyring.get_password(KEYS, k) for k in tool["keys"]}
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", **keys)
    # into files, not pipes: a program that the tool opens and leaves open would keep a pipe busy
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as given:
        given.write(json.dumps(arguments).encode())
        given.seek(0)
        proc = subprocess.Popen(_command(tool["language"], file), cwd=cwd if os.path.isdir(cwd) else file.parent, stdin=given, stdout=out, stderr=subprocess.STDOUT,
                                env=env, creationflags=NO_WINDOW)
        try:
            code = proc.wait(LONGEST)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
            return {"error": f"It was stopped after {LONGEST // 60} minutes."}
        out.seek(0)
        text = out.read(400_000).decode("utf-8", errors="replace").strip()
    for value in keys.values():
        text = text.replace(value, "[key]")
    return {"exit_code": code, "output": text or "(no output)"}


def use(name: str, arguments: dict, cwd: str) -> dict:
    tool = every().get(name)
    if not tool:
        return {"error": f"There is no tool of your own named {name}."}
    if unknown := [a for a in arguments if a not in tool["arguments"]]:
        return {"error": f"{name} has no argument {unknown[0]}. It takes: {', '.join(tool['arguments']) or 'nothing'}."}
    return _run(tool, DIR / name / FILES[tool["language"]], arguments, cwd)


def attempt(tool: dict, arguments: dict, cwd: str) -> dict:
    """Try a tool that isn't saved yet."""
    with tempfile.TemporaryDirectory(prefix="rio-tool-", ignore_cleanup_errors=True) as folder:
        return _run(tool, _write(Path(folder), tool), arguments, cwd)
