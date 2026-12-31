"""RioFlow turns KaliBridge on by itself when a job needs it and it is off. Docker and KaliBridge are made up: nothing real is started."""
import json
import os
import sys
import threading
import time
from pathlib import Path

H = Path(sys.argv[1])
os.environ.update(RIO_HOME=str(H / "rio"), USERPROFILE=str(H), HOME=str(H), APPDATA=str(H / "roaming"), LOCALAPPDATA=str(H / "local"))
sys.path.insert(0, ".")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:600], flush=True)


ON, RAN = H / "server-on", H / "ran.txt"
FAKE = H / "fake.py"
FAKE.write_text(f'''
import json, os, sys, threading, time
from pathlib import Path
ON, RAN = Path({str(ON)!r}), Path({str(RAN)!r})
if not ON.exists(): sys.exit("container is not running")
def watch():
    while ON.exists(): time.sleep(.05)
    os._exit(137)
threading.Thread(target=watch, daemon=True).start()
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    r = {{}}
    if m["method"] == "tools/list": r = {{"tools": [{{"name": "run", "inputSchema": {{"type": "object"}}}}]}}
    if m["method"] == "tools/call":
        what = m["params"]["arguments"].get("what", "")
        with RAN.open("a") as f: f.write(what + "\\n")
        if what == "crash": ON.unlink(); time.sleep(5)
        r = {{"content": [{{"type": "text", "text": "did " + what}}], "isError": what == "wrong"}}
    print(json.dumps({{"jsonrpc": "2.0", "id": m["id"], "result": r}}), flush=True)
''')
folder = H / "kb"
folder.mkdir()
for f in ("start.ps1", "stop.ps1", "docker-compose.yml"):
    (folder / f).write_text("")

from desktop import chats, config, kalibridge, tools
from desktop.kalibridge import KALI
from desktop.mcp import HUB

config.update(use_claude_desktop_mcp=False)
kalibridge.find_docker = lambda: "docker.exe"
starts, slow, broken, kali = [], 0, "", True


def script(where, name):
    global kali
    starts.append(name)
    end = time.time() + slow
    while time.time() < end:
        time.sleep(.05)
    if broken:
        raise RuntimeError(broken)
    if name == "start.ps1":
        ON.write_text(""); kali = True
    else:
        ON.unlink()


def docker(*args):
    up = ON.exists() and (kali or "-kali" not in args[1])
    return ("true" if "Running" in args[-1] else "healthy") if up else ""


KALI._docker, KALI._script, KALI._start_docker = docker, script, lambda: None
cid = chats.new_chat(str(H), "downloads", "Small-4B")["id"]
events = threading.Event()
ctx = tools.ToolContext(cid, str(H), print, stopped=events.is_set)
names = lambda mode="code", c=cid: [t["function"]["name"] for t in tools.schemas_for(c, mode=mode)]
run = lambda **a: tools.run(ctx, "kali__run", a)
did = lambda: RAN.read_text().split() if RAN.exists() else []

ok("not set up: the model isn't told about it", "turn_on_kalibridge" not in names())
config.update(kalibridge_dir=str(folder))
config.MCP_FILE.write_text(json.dumps({"mcpServers": {"kali": {"command": sys.executable, "args": [str(FAKE), "exec", "kalibridge-server", "app.main"]}}}))
HUB._start("kali", HUB.specs()["kali"])
ok("off since RioFlow opened: no Kali tools, but a way to turn it on", "kali__run" not in names() and "turn_on_kalibridge" in names())
ok("not in Chat mode", "turn_on_kalibridge" not in names("chat"))
ok("turning it on needs no approval", not tools.needs_approval("turn_on_kalibridge"))
out, err = tools.run(ctx, "turn_on_kalibridge", {})
ok("the model turns it on, and has its tools", not err and starts == ["start.ps1"] and "kali__run" in names() and run(what="one") == ("did one", False), out)
ok("on already: nothing is started", not tools.run(ctx, "turn_on_kalibridge", {})[1] and len(starts) == 1)

ON.unlink(); time.sleep(.6)
ok("it went off between two calls: turned on, and the call runs once", run(what="two") == ("did two", False) and len(starts) == 2 and did() == ["one", "two"], (starts, did()))
out, err = run(what="crash")
ok("it stops during a call: on again, not run twice, and the model is told", err and "on again now" in out and len(starts) == 3 and did().count("crash") == 1, out)
ok("and the next call works", run(what="three") == ("did three", False) and len(starts) == 3)
out, err = run(what="wrong")
ok("a command that only fails restarts nothing", err and "did wrong" in out and len(starts) == 3, out)
kali = False
out, err = run(what="wrong")
ok("only the Kali part is off: found and turned on", err and "on again now" in out and len(starts) == 4 and kali, out)

ON.unlink(); time.sleep(.6)
slow = 1
got = []
ts = [threading.Thread(target=lambda i=i: got.append(run(what=f"both{i}"))) for i in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
ok("two chats at once: one start, both go on", sorted(got) == [("did both0", False), ("did both1", False)] and len(starts) == 5, (got, starts))

ON.unlink(); time.sleep(.6)
slow = 2
threading.Timer(.5, events.set).start()
t0 = time.time(); out, err = run(what="never")
ok("Stop works while it starts", err and "Stopped" in out and time.time() - t0 < 1.5 and "never" not in did(), out)
events.clear()
while KALI.busy:
    time.sleep(.1)
slow, broken = 0, "Docker Desktop did not start"
ON.unlink(); time.sleep(.6)
n = len(starts)
first, second = run(what="no"), run(what="no")
ok("it can't start: said why, and not tried again and again", first[1] and broken in first[0] and broken in second[0] and len(starts) == n + 1, (first, starts))
broken = ""; KALI.failed = 0
ok("later it is tried again", run(what="four") == ("did four", False))

config.update(tools_off=["kali"])
ok("switched off by the user in Settings: it stays off", "turn_on_kalibridge" not in names() and tools.run(ctx, "turn_on_kalibridge", {})[1] and len(starts) == n + 2)
config.update(tools_off=[])
from desktop import people
who = people.add("Ana", "apple-pie-1")["id"]
hers = chats.new_chat(str(H), "downloads", "Small-4B", owner=who)["id"]
ok("not for other people's accounts", "turn_on_kalibridge" not in names(c=hers) and tools.run(tools.ToolContext(hers, str(H), print), "turn_on_kalibridge", {})[1])
HUB.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
