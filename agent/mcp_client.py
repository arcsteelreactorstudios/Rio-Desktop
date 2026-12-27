"""Minimal MCP (Model Context Protocol) client for Rio: stdio servers, tools only.

Servers come from Claude Desktop's config (%APPDATA%/Claude/claude_desktop_config.json, the
"mcpServers" block) and from rio_mcp.json in the project root (same format). Each server is started
as a subprocess speaking newline-delimited JSON-RPC 2.0; its tools are exposed to the model as
`<server>__<tool>` with the server's own JSON schema.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = [Path(os.environ.get("APPDATA", "")) / "Claude" / "claude_desktop_config.json", ROOT / "rio_mcp.json"]
PROTOCOL = "2025-06-18"


def result_text(res: dict) -> str:
    """What a tool answered, as text for the model."""
    parts = [c.get("text", "") if c.get("type") == "text" else f"[{c.get('type')} content]"
             for c in res.get("content", [])]
    out = "\n".join(parts) or json.dumps(res.get("structuredContent", {}))
    return json.dumps({"error": out}) if res.get("isError") else out


class MCPServer:
    def __init__(self, name: str, spec: dict, timeout: float = 30):
        self.name, self.timeout = name, timeout
        cmd = shutil.which(spec["command"]) or spec["command"]    # resolves npx.cmd / uvx.exe on Windows
        env = dict(os.environ, **spec.get("env", {}))
        self.proc = subprocess.Popen([cmd, *spec.get("args", [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, text=True, encoding="utf-8", bufsize=1,
                                     cwd=spec.get("cwd") or None,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.pending: dict[int, queue.Queue] = {}
        self.next_id, self.lock = 0, threading.Lock()
        self.stderr_tail: deque = deque(maxlen=30)          # shown when the server fails to start
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=lambda: [self.stderr_tail.append(l.rstrip()) for l in self.proc.stderr],
                         daemon=True).start()
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "rio", "version": "1.0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = self.request("tools/list", {}).get("tools", [])

    def _send(self, msg: dict):
        with self.lock:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()

    def _reader(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue                                      # servers sometimes log to stdout
            if "id" in msg and msg["id"] in self.pending and ("result" in msg or "error" in msg):
                self.pending.pop(msg["id"]).put(msg)

    def request(self, method: str, params: dict) -> dict:
        with self.lock:
            self.next_id += 1
            rid = self.next_id
        q = self.pending[rid] = queue.Queue()
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        t0 = __import__("time").time()
        while True:
            try:
                msg = q.get(timeout=0.5)
                break
            except queue.Empty:
                if self.proc.poll() is not None or __import__("time").time() - t0 > self.timeout:
                    self.pending.pop(rid, None)
                    why = (f"exited with code {self.proc.returncode}" if self.proc.poll() is not None
                           else f"did not answer {method} in {self.timeout:.0f}s")
                    tail = "\n".join(list(self.stderr_tail)[-12:])
                    raise RuntimeError(f"MCP server '{self.name}' {why}" + (f". Its output:\n{tail}" if tail else ""))
        if "error" in msg:
            raise RuntimeError(msg["error"].get("message", str(msg["error"])))
        return msg["result"]

    def call(self, tool: str, arguments: dict) -> str:
        return result_text(self.request("tools/call", {"name": tool, "arguments": arguments or {}}))

    def close(self):
        self.proc.kill()


class MCPManager:
    """Starts every configured server (in parallel, failures skipped) and routes tool calls."""

    def __init__(self, configs: list[Path] = CONFIGS):
        specs = {}
        for path in configs:
            if path.exists():
                specs.update(json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}))
        self.servers: dict[str, MCPServer] = {}
        self.errors: dict[str, str] = {}

        def start(item):
            name, spec = item
            try:
                self.servers[name] = MCPServer(name, spec)
            except Exception as exc:
                self.errors[name] = f"{type(exc).__name__}: {exc}"
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(start, [(n, s) for n, s in specs.items() if "command" in s]))
        self.routes = {f"{name}__{t['name']}": (srv, t["name"]) for name, srv in self.servers.items() for t in srv.tools}

    def schemas(self) -> list[dict]:
        return [{"type": "function", "function": {
            "name": f"{name}__{t['name']}", "description": (t.get("description") or "")[:1024],
            "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}}
            for name, srv in self.servers.items() for t in srv.tools]

    def handles(self, tool: str) -> bool:
        return tool in self.routes

    def call(self, tool: str, arguments: dict) -> str:
        srv, name = self.routes[tool]
        try:
            return srv.call(name, arguments)
        except Exception as exc:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})

    def close(self):
        for srv in self.servers.values():
            srv.close()
