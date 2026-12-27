"""The tools and skills the user already set up in Claude on this PC, so RioFlow can use them too.

They live in four places: Claude Desktop's config, the extensions installed inside Claude Desktop, Claude Code's
config (~/.claude.json), and Claude Code's skills and plugins. RioFlow only reads them, never changes them. One switch
turns all of it on: the "use_claude_desktop_mcp" setting (Settings > Tools).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from desktop import config

DESKTOP = Path(os.environ.get("APPDATA", "")) / "Claude"
CODE_CONFIG = Path.home() / ".claude.json"
CODE = Path.home() / ".claude"


_seen: dict[Path, tuple] = {}


def _once(path: Path, read) -> dict:
    """read(text of the file), done again only when the file changed: the app asks every few seconds."""
    try:
        info = path.stat()
        stamp = (info.st_mtime_ns, info.st_size)
        if _seen.get(path, (None,))[0] != stamp:
            _seen[path] = (stamp, read(path.read_text(encoding="utf-8-sig", errors="replace")))
        return _seen[path][1]
    except (OSError, ValueError):
        return {}


def _json(path: Path) -> dict:
    data = _once(path, json.loads)
    return data if isinstance(data, dict) else {}


def _fill(value, known: dict):
    """Put the values in for ${name}. A text that still has an unknown name is dropped (None)."""
    if isinstance(value, dict):
        return {k: v for k, v in ((k, _fill(v, known)) for k, v in value.items()) if v is not None}
    if isinstance(value, list):
        out = []
        for v in value:
            whole = re.fullmatch(r"\$\{([^}]+)\}", v) if isinstance(v, str) else None
            if whole and isinstance(known.get(whole[1]), list):       # a list setting becomes several arguments
                out += [str(x) for x in known[whole[1]]]
            elif (v := _fill(v, known)) is not None:
                out.append(v)
        return out
    if not isinstance(value, str):
        return value
    missing = False

    def put(m):
        nonlocal missing
        name, _, default = m[1].partition(":-")
        found = known.get(name, os.environ.get(name, default or None))
        if found is None:
            missing = True
            return ""
        return str(found).lower() if isinstance(found, bool) else str(found)
    text = re.sub(r"\$\{([^}]+)\}", put, value)
    return None if missing else text


def _extensions() -> dict:
    """Extensions installed and switched on in Claude Desktop."""
    specs = {}
    folder = DESKTOP / "Claude Extensions"
    for manifest in folder.glob("*/manifest.json") if folder.is_dir() else ():
        saved = _json(DESKTOP / "Claude Extensions Settings" / f"{manifest.parent.name}.json")
        if not saved.get("isEnabled"):
            continue
        m = _json(manifest)
        run = (m.get("server") or {}).get("mcp_config") or {}
        run = {**run, **((run.get("platform_overrides") or {}).get("win32") or {})}
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", str(m.get("name") or ""))[:40].strip("-")
        if not name or not run.get("command"):
            continue
        known = {"__dirname": str(manifest.parent), "HOME": str(Path.home()), "/": os.sep, "pathSeparator": os.sep}
        for key, option in (m.get("user_config") or {}).items():
            value = (saved.get("userConfig") or {}).get(key, option.get("default"))
            if value is not None and not (option.get("sensitive") and key in (saved.get("userConfig") or {})):
                known[f"user_config.{key}"] = value                   # secrets are locked by Claude: RioFlow can't read them
        spec = _fill({k: run[k] for k in ("command", "args", "env") if k in run}, known)
        if spec.get("command"):
            specs[name] = {**spec, "_about": str(m.get("description") or "")[:160]}
    return specs


def _plugins() -> list[Path]:
    """Folders of the Claude Code plugins that are switched on."""
    on = _json(CODE / "settings.json").get("enabledPlugins") or {}
    folders = []
    for name, installs in (_json(CODE / "plugins" / "installed_plugins.json").get("plugins") or {}).items():
        for i in (installs if isinstance(installs, list) else [installs]) if on.get(name) else ():
            if i.get("installPath") and Path(i["installPath"]).is_dir():
                folders.append(Path(i["installPath"]))
    return folders


def servers() -> dict:
    specs = {}
    for folder in _plugins():
        found = _json(folder / ".mcp.json")
        for name, spec in (found.get("mcpServers") or found).items():
            if isinstance(spec, dict):
                specs[name] = _fill(spec, {"CLAUDE_PLUGIN_ROOT": str(folder)})
    specs.update(_extensions())
    code = _json(CODE_CONFIG)
    home = (code.get("projects") or {}).get(Path.home().as_posix()) or {}       # added while Claude Code was in the home folder
    for found in (home, code, _json(DESKTOP / "claude_desktop_config.json")):
        for name, spec in (found.get("mcpServers") or {}).items():
            specs[name] = _fill(spec, {})
    return {k: {**v, "_from": "Claude"} for k, v in specs.items() if v.get("command") or v.get("url")}


# ===================================================================== skills: written instructions for certain jobs
def _head(text: str) -> dict:
    """name and description from the lines between --- at the top of a SKILL.md."""
    m = re.match(r"---\s*\n(.*?)\n---", text, re.DOTALL)
    out, key = {}, ""
    for line in (m[1] if m else "").splitlines():
        top = re.match(r"([A-Za-z_-]+):\s*(.*)$", line)
        if top:
            key, out[top[1]] = top[1], re.sub(r"^[>|][+-]?$", "", top[2].strip())
        elif key and line.startswith((" ", "\t")):
            out[key] = (out[key] + " " + line.strip()).strip()
    return {k: v.strip("\"'") for k, v in out.items()}


def skills() -> dict[str, dict]:
    """{name: {"about", "file"}} for every skill, or nothing while the switch is off."""
    if not config.load()["use_claude_desktop_mcp"]:
        return {}
    found = {}
    for root in [CODE / "skills", *(p / "skills" for p in _plugins())]:
        for file in sorted(root.glob("*/SKILL.md")) if root.is_dir() else ():
            head = _once(file, _head)
            if head.get("description") and head.get("disable-model-invocation") != "true":
                found[file.parent.name] = {"about": head["description"], "file": file}
    return found
