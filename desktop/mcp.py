"""MCP servers for RioFlow, added and removed while the app runs.

Servers live in RIO_HOME/mcp.json ({"mcpServers": {name: {command, args, env, cwd} or {url, headers}}}, the usual
format), next to the ones the user already set up in Claude, Codex and other AI apps (desktop/other_apps.py). RioFlow can add servers itself with
the mcp_add_server tool (after the user approves), for example after installing one from a GitHub link. Accounts the
user connects (ACCOUNTS) are servers on the web with a sign-in (desktop/mcp_http.py).

A tool is `<server>__<tool>`. The tools of a program the user added to RioFlow itself are always in the model's list. All
others are looked up when needed (mcp_server_tools, mcp_use_tool): a hundred tools in every message would slow a
local model down badly.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from agent.mcp_client import MCPServer
from desktop import config, mcp_http, other_apps

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
# Programs that do what RioFlow does itself. They work on the PC RioFlow runs on, whichever computer a chat is for.
CONTROLS_APPS = re.compile(r"windows-mcp|computer-use|computer-control-mcp")
CONTROLS_FILES = re.compile(r"desktop-commander")
FULL = 12000                                   # characters of tool descriptions shown at once

# Services that let any app ask the user to sign in. Google doesn't, so Gmail is in desktop/mail.py or goes through Composio.
ACCOUNTS = {
    "composio": {"label": "Composio", "url": "https://connect.composio.dev/mcp",
                 "about": "One sign-in for Gmail, Google Calendar, Drive, Outlook, Slack, GitHub and many more apps"},
    "hyperframes": {"label": "HyperFrames", "url": "https://mcp.heygen.com/mcp/hyperframes", "about": "Video projects and effects by HeyGen"},
    "notion": {"label": "Notion", "url": "https://mcp.notion.com/mcp", "about": "Pages and databases"},
    "canva": {"label": "Canva", "url": "https://mcp.canva.com/mcp", "about": "Designs, presentations and videos"},
    "buffer": {"label": "Buffer", "url": "https://mcp.buffer.com/mcp", "about": "Social media posts and planning"},
    "vidiq": {"label": "vidIQ", "url": "https://mcp.vidiq.com/mcp", "about": "YouTube channel research and tools"},
    "todoist": {"label": "Todoist", "url": "https://ai.todoist.net/mcp", "about": "Tasks and projects"},
    "linear": {"label": "Linear", "url": "https://mcp.linear.app/mcp", "about": "Issues and projects"},
    "huggingface": {"label": "Hugging Face", "url": "https://huggingface.co/mcp?login", "about": "Models, datasets and Spaces"},
}


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}) if path.exists() else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _alive(srv) -> bool:
    return bool(srv) and (not hasattr(srv, "proc") or srv.proc.poll() is None)


class MCPHub:
    def __init__(self):
        self.servers: dict = {}                # name -> MCPServer or mcp_http.HTTPServer
        self.errors: dict[str, str] = {}
        self.starting: set[str] = set()
        self.signing: dict[str, threading.Event] = {}      # name -> set it to cancel
        self.locked: set[str] = set()          # waiting for the user to sign in
        self.lock = threading.Lock()
        self.following = False

    # ------------------------------------------------------------ config
    def _all(self) -> dict:
        specs = other_apps.servers() if config.load()["use_claude_desktop_mcp"] else {}
        specs.update(_read(config.MCP_FILE))
        return {k: v for k, v in specs.items() if "command" in v or "url" in v}

    def specs(self) -> dict:
        off = config.load()["tools_off"]
        return {k: v for k, v in self._all().items() if k not in off}

    def _write_own(self, servers: dict):
        config.MCP_FILE.write_text(json.dumps({"mcpServers": servers}, indent=1), encoding="utf-8")

    # ------------------------------------------------------------ lifecycle
    def start_all(self):
        """Start what should run and isn't running yet, and close what was switched off."""
        want = self.specs()
        for name in [n for n in self.servers if n not in want]:
            self._stop(name)
        for name, spec in want.items():
            if not _alive(self.servers.get(name)):
                threading.Thread(target=self._start, args=(name, spec), daemon=True).start()
        if not self.following:
            self.following = True
            threading.Thread(target=self._follow, args=(set(want),), daemon=True, name="mcp-follow").start()

    def _follow(self, had: set, every: float = 60):
        """What the user adds or removes in another app while RioFlow is open comes and goes by itself."""
        while True:
            time.sleep(every)
            want = self.specs()
            for name in had - set(want):
                self._stop(name)
            for name in set(want) - had:
                if not _alive(self.servers.get(name)):
                    self._start(name, want[name])
            had = set(want)

    def _stop(self, name: str) -> bool:
        with self.lock:
            srv = self.servers.pop(name, None)
        if srv:
            srv.close()
        self.errors.pop(name, None)
        self.locked.discard(name)
        return bool(srv)

    def _start(self, name: str, spec: dict) -> str | None:
        with self.lock:
            if name in self.starting:
                return None
            self.starting.add(name)
        try:
            make = mcp_http.HTTPServer if "url" in spec else MCPServer
            srv = make(name, {k: v for k, v in spec.items() if not k.startswith("_")}, timeout=60)
            with self.lock:
                old = self.servers.pop(name, None)
                self.servers[name] = srv
                self.errors.pop(name, None)
                self.locked.discard(name)
            if old:
                old.close()
            return None
        except mcp_http.NeedsSignIn as exc:
            self.locked.add(name)
            return str(exc)
        except Exception as exc:
            if "url" in spec and mcp_http.is_local(spec["url"]) and "refused" in str(exc):
                exc = RuntimeError("The program this belongs to isn't open. Open it, then press Try again.")
            if isinstance(exc, FileNotFoundError):
                exc = RuntimeError(f"{spec.get('command')} isn't on this PC, or its folder is gone.")
            self.errors[name] = str(exc)
            return str(exc)
        finally:
            self.starting.discard(name)

    def add(self, name: str, command: str = "", args=None, env=None, cwd: str = "", url: str = "") -> dict:
        if not NAME_RE.match(name or ""):
            raise ValueError("name must be 1-40 letters, digits, '-' or '_'")
        if bool(command) == bool(url):
            raise ValueError("give either a command to start or the url of a server on the web")
        spec = {"url": mcp_http.check_url(url)} if url else {"command": command, "args": [str(a) for a in (args or [])]}
        if env and command:
            spec["env"] = {str(k): str(v) for k, v in env.items()}
        if cwd and command:
            spec["cwd"] = cwd
        own = _read(config.MCP_FILE)
        own[name] = spec
        self._write_own(own)
        self.turn(name, True)
        err = self._start(name, spec)
        if name in self.locked:
            return {"name": name, "started": False, "sign_in": True,
                    "note": "Saved. The user must sign in first: they press Sign in at this server in Settings > Tools."}
        if err:
            return {"name": name, "started": False, "error": err,
                    "hint": "Saved, but it did not start. Fix the command (or install what it needs) and call "
                            "mcp_add_server again with the same name to replace it."}
        return {"name": name, "started": True, "tools": [f"{name}__{t['name']}" for t in self.servers[name].tools],
                "note": "These tools are available from your next step on."}

    def remove(self, name: str) -> dict:
        own = _read(config.MCP_FILE)
        existed = own.pop(name, None) is not None
        self._write_own(own)
        mcp_http.sign_out(name)
        ran = self._stop(name)
        if not existed and name in self._all():          # it comes from another app: RioFlow only stops using it
            self.turn(name, False)
        return {"removed": existed or ran, "name": name}

    def turn(self, name: str, on: bool):
        off = config.load()["tools_off"]
        if (name in off) == on:
            config.update(tools_off=[n for n in off if n != name] + ([] if on else [name]))

    def switch(self, name: str, on: bool):
        if name not in self._all():
            raise KeyError(name)
        self.turn(name, on)
        self.start_all()

    def restart(self, name: str) -> dict:
        spec = self.specs().get(name)
        if not spec:
            raise KeyError(name)
        err = self._start(name, spec)
        return {"name": name, "started": not err, "error": err}

    def status(self) -> list[dict]:
        out, on = [], self.specs()
        for name, spec in self._all().items():
            srv = self.servers.get(name)
            out.append({"name": name, "command": spec.get("url", "").split("?")[0] or " ".join([spec["command"], *spec.get("args", [])]),
                        "source": spec.get("_from", "RioFlow"), "account": spec.get("account", ""),
                        "state": "off" if name not in on else "signing in" if name in self.signing
                        else "starting" if name in self.starting else "running" if srv
                        else "sign in" if name in self.locked else "error" if name in self.errors else "starting",
                        "error": self.errors.get(name, ""),
                        "tools": [t["name"] for t in srv.tools] if srv else []})
        return out

    # ------------------------------------------------------------ accounts: servers the user signs in to
    def connect(self, name: str):
        """Add an account from the list, or take one that is already there, and open its sign-in page."""
        if name in ACCOUNTS and name not in _read(config.MCP_FILE):
            a = ACCOUNTS[name]
            self._write_own({**_read(config.MCP_FILE), name: {"url": a["url"], "account": a["label"]}})
        self.turn(name, True)
        spec = self.specs().get(name)
        if not spec or "url" not in spec:
            raise KeyError(name)
        with self.lock:
            if name in self.signing:
                raise RuntimeError("The sign-in page is already open in your browser.")
            cancel = self.signing[name] = threading.Event()

        def job():
            try:
                mcp_http.sign_in(name, spec["url"], cancel)
                self.errors.pop(name, None)
                self.locked.discard(name)
                self._start(name, spec)
            except Exception as exc:
                self.errors[name] = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else f"Sign-in failed ({type(exc).__name__})."
            finally:
                self.signing.pop(name, None)
        threading.Thread(target=job, daemon=True, name="sign-in").start()

    def cancel(self, name: str):
        if name in self.signing:
            self.signing[name].set()

    # ------------------------------------------------------------ tools
    def _listed(self, name: str) -> bool:
        """Whether this server's tools are always in the model's list."""
        spec = self.specs().get(name) or {}
        return "command" in spec and "_from" not in spec

    def replaced(self, name: str, away: bool) -> str:
        """Why the model must not use this server, or "". From the settings, like others(). away: the chat works on a laptop."""
        from desktop.skywave import SKY
        spec = self.specs().get(name) or {}
        said = " ".join([name, spec.get("command", ""), *map(str, spec.get("args", []))]).lower().replace("_", "-").replace(" ", "-")
        if CONTROLS_APPS.search(said) and (away or not SKY.unavailable):
            return (f"{name} isn't used in RioFlow: " + ("it would work on the PC RioFlow runs on, not on the laptop of this chat. " if away else "")
                    + "To see and use apps, call request_sky_wave, then the desktop_* tools.")
        if away and CONTROLS_FILES.search(said):
            return f"{name} works on the PC RioFlow runs on, not on the laptop of this chat. Use Read, Write, Bash and PowerShell: they work on the laptop."
        return ""

    def schemas(self, away: bool = False) -> list[dict]:
        with self.lock:
            servers = sorted(self.servers.items())       # always the same order: local models read the whole chat again otherwise
        return [{"type": "function", "function": {
            "name": f"{name}__{t['name']}"[:64], "description": (t.get("description") or "")[:1024],
            "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}}
            for name, srv in servers if self._listed(name) and not self.replaced(name, away) for t in srv.tools]

    def others(self, accounts_only: bool = False, away: bool = False) -> dict[str, str]:
        """{server: what it is for} of the ones whose tools are looked up. From the settings, not from what runs right
        now: local models read the whole chat again when this text changes."""
        return {n: (ACCOUNTS.get(n, {}).get("about") or s.get("_about") or "") for n, s in sorted(self.specs().items())
                if not ("command" in s and "_from" not in s) and (not accounts_only or s.get("account")) and not self.replaced(n, away)}

    def look_up(self, server: str, names: list[str] | None = None) -> dict:
        """The tools of one server: all of them in full when they fit, otherwise a short list to choose from."""
        spec = self.specs().get(server)
        if not spec:
            return {"error": f"no server named {server}. There are: {', '.join(self.others())}"}
        if not _alive(self.servers.get(server)) and (err := self._start(server, spec)):
            return {"error": err}
        srv = self.servers.get(server)
        if not srv:
            return {"error": f"{server} is still starting. Try again in a few seconds."}
        full = [{"tool": f"{server}__{t['name']}", "description": t.get("description") or "",
                 "arguments": t.get("inputSchema") or {}} for t in srv.tools]
        if names:
            want = {n.removeprefix(server + "__") for n in names}
            return {"tools": [t for t in full if t["tool"].removeprefix(server + "__") in want]}
        if len(json.dumps(full)) <= FULL:
            return {"tools": full}
        return {"tools": [{"tool": t["tool"], "description": " ".join(t["description"].split())[:110]} for t in full],
                "note": "Short list. Call mcp_server_tools again with `tools` set to the ones you want, to see their arguments."}

    def route(self, tool: str):
        for name, srv in list(self.servers.items()):
            if tool.startswith(name + "__"):
                sub = tool[len(name) + 2:]
                if any(t["name"] == sub for t in srv.tools):
                    return srv, sub
        return None

    def asks(self, tool: str) -> bool:
        """Whether this tool waits for the user even in Auto-approve, until they choose "Always allow": it changes
        something in one of their accounts, or takes over the mouse and keyboard."""
        found = self.route(tool)
        if not found:
            return False
        srv, sub = found
        spec = self.specs().get(srv.name) or {}
        away = bool(spec.get("account")) or ("url" in spec and not mcp_http.is_local(spec["url"]))
        looks = next((t for t in srv.tools if t["name"] == sub), {}).get("annotations") or {}
        return (away or srv.name.lower() == "windows-mcp") and looks.get("readOnlyHint") is not True

    def call(self, tool: str, arguments: dict) -> str:
        found = self.route(tool)
        if not found:
            return json.dumps({"error": f"no MCP tool named {tool}"})
        srv, sub = found
        try:
            return srv.call(sub, arguments)
        except mcp_http.NeedsSignIn as exc:
            self._stop(srv.name)
            self.locked.add(srv.name)
            return json.dumps({"error": str(exc)})
        except Exception as exc:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})

    def close(self):
        for srv in list(self.servers.values()):
            srv.close()


HUB = MCPHub()
