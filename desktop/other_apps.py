"""MCP servers the user already set up in other AI apps on this PC, so RioFlow can use them too.

Claude has its own reader (desktop/claude_import.py), because its tools also come as extensions and plugins. All the
others keep a list in one settings file, each in its own way: APPS says where, and _spec() turns an entry into RioFlow's
form ({command, args, env, cwd} or {url, headers}). RioFlow only reads these files. The same switch as for Claude turns it
on: the "use_claude_desktop_mcp" setting (Settings > Tools).
"""
from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path

import yaml

from desktop import claude_import

HOME = Path.home()
ROAMING = Path(os.environ.get("APPDATA", "")) if os.environ.get("APPDATA") else HOME / "AppData" / "Roaming"
VSCODE = ROAMING / "Code" / "User"
EXT = VSCODE / "globalStorage"

# (app, its settings file, where in it the servers are)
APPS = [
    ("Codex", HOME / ".codex/config.toml", "mcp_servers"),
    ("OpenClaw", HOME / ".openclaw/openclaw.json", "mcp.servers"),
    ("OpenClaw", HOME / ".openclaw/workspace/config/mcporter.json", "mcpServers"),
    ("OpenClaw", HOME / ".mcporter/mcporter.json", "mcpServers"),
    ("Hermes", HOME / ".hermes/config.yaml", "mcp_servers"),
    ("Cursor", HOME / ".cursor/mcp.json", "mcpServers"),
    ("VS Code", VSCODE / "mcp.json", "servers"),
    ("GitHub Copilot", HOME / ".copilot/mcp-config.json", "mcpServers"),
    ("Gemini CLI", HOME / ".gemini/settings.json", "mcpServers"),
    ("Antigravity", HOME / ".gemini/antigravity/mcp_config.json", "mcpServers"),
    ("Windsurf", HOME / ".codeium/windsurf/mcp_config.json", "mcpServers"),
    ("Cline", HOME / ".cline/data/settings/cline_mcp_settings.json", "mcpServers"),
    ("Cline", EXT / "saoudrizwan.claude-dev/settings/cline_mcp_settings.json", "mcpServers"),
    ("Roo Code", EXT / "rooveterinaryinc.roo-cline/settings/mcp_settings.json", "mcpServers"),
    ("Kilo Code", EXT / "kilocode.kilo-code/settings/mcp_settings.json", "mcpServers"),
    ("OpenCode", HOME / ".config/opencode/opencode.json", "mcp"),
    ("OpenCode", HOME / ".config/opencode/opencode.jsonc", "mcp"),
    ("Goose", ROAMING / "Block/goose/config/config.yaml", "extensions"),
    ("LM Studio", HOME / ".lmstudio/mcp.json", "mcpServers"),
    ("Continue", HOME / ".continue/config.yaml", "mcpServers"),
    ("Zed", ROAMING / "Zed/settings.json", "context_servers"),
    ("Qwen Code", HOME / ".qwen/settings.json", "mcpServers"),
    ("Kiro", HOME / ".kiro/settings/mcp.json", "mcpServers"),
    ("Factory", HOME / ".factory/mcp.json", "mcpServers"),
]
# Parts of an app itself, which only work inside it.
BUILT_IN = {("Codex", "node_repl")}


def _parse(suffix: str):
    def read(text: str) -> dict:
        if suffix == ".toml":
            return tomllib.loads(text)
        if suffix == ".yaml":
            return yaml.safe_load(text)
        try:
            return json.loads(text)
        except ValueError:                     # with comments, or names without quotes: YAML reads that, once they are gone
            plain = re.sub(r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|/\*.*?\*/|//[^\n]*|\t',
                           lambda m: m[1] or " ", text, flags=re.DOTALL)
            return yaml.safe_load(plain)

    def safe(text: str) -> dict:
        try:
            data = read(text)
        except yaml.YAMLError as exc:
            raise ValueError("unreadable") from exc
        return data if isinstance(data, dict) else {}
    return safe


def _env_file(folder: Path) -> dict:
    """The names and values in an app's own .env, which its settings refer to."""
    return claude_import._once(folder / ".env", lambda text: {
        m[1]: m[2].strip().strip("\"'") for m in re.finditer(r"^\s*(?:export\s+)?([A-Za-z_]\w*)\s*=(.*)$", text, re.M)})


def _texts(value) -> dict:
    """{name: text}. Anything else, such as a pointer to an app's own safe, can't be used outside it."""
    return {str(k): str(v) for k, v in value.items() if isinstance(v, (str, int, float))} if isinstance(value, dict) else {}


def _spec(raw: dict, known: dict) -> dict | None:
    if raw.get("disabled") or raw.get("enabled") is False:
        return None
    command = raw.get("command") or raw.get("cmd")
    args = raw.get("args") or []
    if isinstance(command, list):                                                # OpenCode: all in one list
        command, args = (command[0] if command else ""), command[1:]
    env = _texts(raw.get("env") or raw.get("environment") or raw.get("envs"))
    headers = _texts(raw.get("headers") or raw.get("http_headers"))
    for header, name in _texts(raw.get("env_http_headers")).items():             # Codex: names of variables
        headers[header] = f"${{{name}}}"
    if raw.get("bearer_token_env_var"):
        headers["Authorization"] = f"Bearer ${{{raw['bearer_token_env_var']}}}"
    url = next((raw[k] for k in ("url", "httpUrl", "serverUrl", "uri") if raw.get(k)), "")
    if isinstance(command, str) and command:
        spec = {"command": command, "args": [str(a) for a in args], "env": env}
        if raw.get("cwd"):
            spec["cwd"] = str(raw["cwd"])
    elif isinstance(url, str) and url:
        spec = {"url": url, "headers": headers}
    else:
        return None
    # ${env:NAME}, {env:NAME} and a bare $NAME are ${NAME} for claude_import._fill
    same = re.sub(r'\$?\{env:(\w+)\}', r'${\1}', json.dumps(spec))
    same = re.sub(r'"\$([A-Za-z_]\w*)"', r'"${\1}"', same)
    spec = claude_import._fill(json.loads(same), {"userHome": str(HOME), "pathSeparator": os.sep, "/": os.sep, **known})
    return spec if spec.get("command") or spec.get("url") else None


def _in(app: str, path: Path, where: str) -> dict:
    found = claude_import._once(path, _parse(path.suffix))
    for part in where.split("."):
        found = found.get(part) if isinstance(found, dict) else None
    if isinstance(found, list):                                                  # Continue: a list, each with its name
        found = {str(s["name"]): s for s in found if isinstance(s, dict) and s.get("name")}
    out = {}
    for name, raw in (found or {}).items() if isinstance(found, dict) else ():
        clean = re.sub(r"[^A-Za-z0-9_-]+", "-", str(name))[:40].strip("-")
        if clean and isinstance(raw, dict) and (app, clean) not in BUILT_IN:
            spec = _spec(raw, _env_file(path.parent))
            if spec:
                out[clean] = {**spec, "_from": app}
    return out


def _same(spec: dict) -> tuple:
    return (spec["url"].rstrip("/"),) if spec.get("url") else (spec["command"].lower(), *map(str, spec.get("args", [])))


def servers() -> dict:
    """Every server once: many people set up the same one in several apps. Claude's come first."""
    specs = claude_import.servers()
    seen = {_same(s) for s in specs.values()}
    for app, path, where in APPS:
        for name, spec in _in(app, path, where).items():
            if name not in specs and _same(spec) not in seen:
                specs[name] = spec
                seen.add(_same(spec))
    return specs


def names() -> list[str]:
    """The apps on this PC that have servers set up."""
    found = ["Claude"] if claude_import.servers() else []
    return found + [app for app in dict.fromkeys(a for a, _, _ in APPS)
                    if any(_in(a, p, w) for a, p, w in APPS if a == app)]
