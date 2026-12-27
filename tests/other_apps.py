"""MCP servers from Codex, OpenClaw and other apps: every format, with made-up files."""
import json
import os
import sys
import time
from pathlib import Path

H = Path(sys.argv[1])
os.environ.update(RIO_HOME=str(H / "rio"), USERPROFILE=str(H), HOME=str(H), APPDATA=str(H / "AppData/Roaming"), MADE_UP="from-env")
os.environ.pop("NOT_THERE", None)
sys.path.insert(0, ".")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


def put(path, text):
    f = H / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")


R = "AppData/Roaming/"
put(".claude.json", {"mcpServers": {"shared": {"command": "claude-one", "args": []}},
                     "projects": {H.as_posix(): {"mcpServers": {"at-home": {"url": "https://nine.example/mcp"}}}, "C:/other": {"mcpServers": {"not-this": {"command": "x"}}}}})
put(".codex/config.toml", '''model = "x"
[mcp_servers.node_repl]
command = "inner"
[mcp_servers.shared]
command = "codex-one"
[mcp_servers.same-thing]
command = "Claude-One"
[mcp_servers.files]
command = "C:\\\\tools\\\\files.exe"
args = ["--a", "b c"]
cwd = "C:\\\\tools"
[mcp_servers.files.env]
K = "v"
[mcp_servers.gone]
command = "x"
enabled = false
[mcp_servers.web]
url = "https://one.example/mcp"
bearer_token_env_var = "MADE_UP"
http_headers = { A = "b" }
env_http_headers = { C = "MADE_UP", D = "NOT_THERE" }
''')
put(".openclaw/openclaw.json", '''// my notes
{ mcp: { servers: { 'claw tool': { command: "uvx", args: ["https://x.example//y", "/*no*/",], env: { T: "${CLAW}", S: { source: "exec" } } }, /* old
 one */ clawweb: { url: "https://two.example/mcp", transport: "streamable-http", headers: { Authorization: "Bearer ${NOT_THERE}" } } } }, }''')
put(".openclaw/.env", "export CLAW='claw key'\n")
put(".hermes/config.yaml", "mcp_servers:\n  her:\n    command: npx\n    args: [-y, thing]\n    env: {Z: '${env:MADE_UP}'}\n  herweb:\n    url: https://three.example/mcp\n    enabled: false\n")
put(".config/opencode/opencode.json", {"mcp": {"oc": {"type": "local", "command": ["bun", "x", "it"], "environment": {"Q": "{env:MADE_UP}"}}, "ocweb": {"type": "remote", "url": "https://four.example/mcp"}}})
put(R + "Code/User/mcp.json", {"servers": {"vs": {"type": "stdio", "command": "vs", "env": {"KEY": "${input:key}", "HOMEDIR": "${userHome}"}}}, "inputs": []})
put(R + "Block/goose/config/config.yaml", "extensions:\n  developer: {type: builtin, enabled: true, name: developer}\n  goo:\n    type: stdio\n    cmd: goo\n    args: [1]\n    envs: {G: h}\n    enabled: true\n  gooweb: {type: streamable_http, uri: 'https://five.example/mcp', enabled: true}\n")
put(".gemini/settings.json", {"mcpServers": {"gem": {"httpUrl": "https://six.example/mcp", "headers": {"X": "$MADE_UP"}}}})
put(".codeium/windsurf/mcp_config.json", {"mcpServers": {"surf": {"serverUrl": "https://seven.example/mcp"}, "surfoff": {"command": "x", "disabled": True}}})
put(".continue/config.yaml", "mcpServers:\n  - name: cont\n    command: cont\n")
put(".cursor/mcp.json", "{ this is broken")
put(".copilot/mcp-config.json", "[]")

from desktop import config, other_apps
from desktop.mcp import MCPHub

got = other_apps.servers()
clean = lambda n: {k: v for k, v in got.get(n, {}).items() if not k.startswith("_")}
ok("the right ones, each once", set(got) == {"shared", "at-home", "files", "web", "claw-tool", "clawweb", "her", "oc", "ocweb", "vs", "goo", "gooweb", "gem", "surf", "cont"}, sorted(got))
ok("Claude's comes first", got["shared"]["command"] == "claude-one" and got["shared"]["_from"] == "Claude")
ok("Codex: a program", clean("files") == {"command": "C:\\tools\\files.exe", "args": ["--a", "b c"], "env": {"K": "v"}, "cwd": "C:\\tools"}, got["files"])
ok("Codex: on the web", clean("web") == {"url": "https://one.example/mcp", "headers": {"A": "b", "C": "from-env", "Authorization": "Bearer from-env"}}, got["web"])
ok("OpenClaw: comments, names without quotes, its .env", clean("claw-tool") == {"command": "uvx", "args": ["https://x.example//y", "/*no*/"], "env": {"T": "claw key"}}, got.get("claw-tool"))
ok("OpenClaw: a key that isn't there is left out", clean("clawweb") == {"url": "https://two.example/mcp", "headers": {}}, got.get("clawweb"))
ok("Hermes", clean("her") == {"command": "npx", "args": ["-y", "thing"], "env": {"Z": "from-env"}}, got["her"])
ok("OpenCode", clean("oc") == {"command": "bun", "args": ["x", "it"], "env": {"Q": "from-env"}}, got["oc"])
ok("VS Code", clean("vs")["env"] == {"HOMEDIR": str(H)}, got["vs"])
ok("Goose", clean("goo") == {"command": "goo", "args": ["1"], "env": {"G": "h"}} and got["gooweb"]["url"].startswith("https://five"), got["goo"])
ok("Gemini", clean("gem")["headers"] == {"X": "from-env"}, got["gem"])
ok("which apps", other_apps.names() == ["Claude", "Codex", "OpenClaw", "Hermes", "VS Code", "Gemini CLI", "Windsurf", "OpenCode", "Goose", "Continue"], other_apps.names())

# comes and goes by itself
ran = []
hub = MCPHub()
hub._start = lambda name, spec: ran.append(name)
hub._stop = lambda name: ran.append("-" + name)
ok("nothing while the switch is off", hub.specs() == {})
config.update(use_claude_desktop_mcp=True, tools_off=["vs"])
ok("one can be switched off alone", "vs" not in hub.specs() and "her" in hub.specs())
import threading
threading.Thread(target=hub._follow, args=(set(hub.specs()), .1), daemon=True).start()
put(".hermes/config.yaml", "mcp_servers:\n  brand_new: {command: npx, args: [new]}\n")
time.sleep(1)
ok("a new one starts, a removed one stops, the rest is left alone", sorted(ran) == ["-her", "brand_new"], ran)
ok("RioFlow changed none of the files", "brand_new" in (H / ".hermes/config.yaml").read_text() and (H / ".cursor/mcp.json").read_text() == "{ this is broken")
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
