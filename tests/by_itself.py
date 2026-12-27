"""What RioFlow does by itself: waking up, helpers, messages to the user, its own tools, artifacts. And signing in from another
computer. With a made-up model and a made-up key store."""
import json
import os
import sys
import threading
import time
import types
from pathlib import Path

H = Path(sys.argv[1])
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "nohome")
sys.path.insert(0, ".")
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

from fastapi.testclient import TestClient

from desktop import artifacts, chats, config, devices, engine, notices, own_tools, phone, providers, server, tasks, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.05)
    return False


plans, used, hold = {}, [], threading.Event()      # what the model does next, by a word in the chat's first message
hold.set()


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    first = next(m["content"] for m in messages if m["role"] == "user")
    used.append((first[:30], model, [t["function"]["name"] for t in tools_], messages[-1]["content"]))
    yield "x"
    while "SLOW" in first and not hold.wait(.05):
        if cancel.is_set():
            raise providers.Cancelled()
    if "BREAK" in first:
        raise RuntimeError("the model fell over")
    plan = next((p for k, p in plans.items() if k in first and p), None)
    if plan:
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{len(used)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "The moon is 384,400 km away." if "RESEARCH" in first else "done"}


providers.stream_turn = fake
phone.serve = lambda: True                        # the installed RioFlow may be using the real address
providers.context_window = lambda *a: 0
config.update(introduction="done", permission_mode="auto", learn=False)
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
web = config.add_provider("custom", "https://example.invalid/v1", "k", "Online", ["small"])["id"]
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
W = H / "work"
W.mkdir()


def talk(text, *plan, wait=True):
    chat = chats.new_chat(str(W), p, "m", None, "code")
    plans[text] = list(plan)
    engine.start_run(chat["id"], text)
    if wait:
        until(lambda: not engine.is_active(chat["id"]))
    return chat["id"]


def last(cid, role="tool"):
    return next((m for m in reversed(chats.load_chat(cid)["messages"]) if m["role"] == role), {})


kinds = lambda cid: [(m.get("from") or {}).get("kind") for m in chats.load_chat(cid)["messages"] if m["role"] == "user"]

# ---- a command says something it waited for, then ends
code = "import time,sys\nprint('start',flush=True)\ntime.sleep(2)\nprint('READY on port 5',flush=True)\ntime.sleep(4)"
(W / "job.py").write_text(code)
a = talk("watch", ("Bash", {"command": f'"{Path(sys.executable).as_posix()}" job.py', "wake_on": "ready on"}))
ok("the chat is free while the command runs", not engine.is_active(a) and kinds(a) == [None], kinds(a))
ok("a line it waited for wakes it", until(lambda: kinds(a) == [None, "command"]), kinds(a))
ok("it is told which line", "READY on port 5" in last(a, "user")["content"])
ok("and it wakes when the command ends", until(lambda: kinds(a) == [None, "command", "command"]), kinds(a))
until(lambda: not engine.is_active(a))

# ---- an alarm
b = talk("alarm", ("wake_me", {"minutes": 1, "note": "look at the oven"}))
ok("the alarm is listed", any(t["wake"] for t in c.get("/api/state").json()["tasks"]) and tasks.waking(b))
tasks.look(time.time() + 61)
ok("the alarm wakes it, once", until(lambda: kinds(b) == [None, "wake"]) and "oven" in last(b, "user")["content"] and not tasks.waking(b), kinds(b))
until(lambda: not engine.is_active(b))

# ---- not for ever
for i in range(engine.WAKES + 3):
    engine.wake(b, "wake", "x", "t", "again")
    until(lambda: not engine.is_active(b))
ok("it stops after so many times by itself", kinds(b).count("wake") == engine.WAKES, kinds(b).count("wake"))
ok("and says so once", [n["title"] for n in notices.since(1)].count("RioFlow has paused") == 1, notices.since(1))
engine.start_run(b, "go on")
until(lambda: not engine.is_active(b))
engine.wake(b, "wake", "x", "t", "again")
ok("a message from the user lets it go on", until(lambda: kinds(b)[-1] == "wake"))
until(lambda: not engine.is_active(b))
s = talk("SLOW stop", wait=False)
hold.clear()
s = talk("SLOW stop", wait=False)
until(lambda: engine.is_active(s))
engine.RUNS[s].stop()
until(lambda: not engine.is_active(s))
engine.wake(s, "wake", "x", "t", "again")
time.sleep(.5)
ok("Stop means stop: it doesn't wake up after that", not engine.is_active(s) and kinds(s) == [None], kinds(s))
hold.set()

# ---- messages
n0 = notices.latest()
talk("tell", ("notify_user", {"message": "The bread is ready"}))
got = c.get(f"/api/notices?after={n0}").json()
ok("a message to the user", [(n["kind"], n["text"]) for n in got["items"]] == [("message", "The bread is ready")], got)
ok("where to start", c.get("/api/notices").json() == {"last": got["last"], "items": []})
box = {}
t = threading.Thread(target=lambda: box.update(c.get(f"/api/notices?after={got['last']}&wait=20").json()))
t.start()
time.sleep(1)
at = time.time()
notices.push("needs", "Now", "x")
t.join(10)
ok("an open request is answered at once", box.get("items", [{}])[0].get("title") == "Now" and time.time() - at < 2, box)
watch, notices.idle = notices.Watcher(), lambda: 0
watch.look(False)
n1 = notices.latest()
hold.clear()
s = talk("SLOW job", wait=False)
watch.look(False)
hold.set()
until(lambda: not engine.is_active(s))
watch.look(False)
ok("nothing while the user is looking", not notices.since(n1), notices.since(n1))
hold.clear()
s = talk("SLOW job 2", wait=False)
watch.look(True)
hold.set()
until(lambda: not engine.is_active(s))
watch.look(True)
ok("finished, when the window is closed", [n["kind"] for n in notices.since(n1)] == ["done"], notices.since(n1))

# ---- helpers
before = {x["id"] for x in chats.list_saved()}
hold.clear()
h = talk("boss", ("Agent", {"description": "Moon guy", "prompt": "RESEARCH SLOW the moon", "run_in_background": True}))
ok("the chat goes on while the helper works", len(engine.helpers(h)) == 1 and kinds(h) == [None], kinds(h))
hid = engine.helpers(h)[0]
ok("it is shown under its chat", next(x for x in c.get("/api/state").json()["chats"] if x["id"] == hid)["helper_of"] == h)
mine = next(u for u in used if "RESEARCH" in u[0])
ok("a helper can't start helpers or ask questions", not {"Agent", "AskUserQuestion", "save_tool"} & set(mine[2]) and "WebFetch" in mine[2], mine[2])
hold.set()
ok("its report comes back by itself", until(lambda: kinds(h) == [None, "helper_done"]) and "384,400" in last(h, "user")["content"], kinds(h))
ok("and the helper is gone", until(lambda: {x["id"] for x in chats.list_saved()} == before | {h}), "left over")
until(lambda: not engine.is_active(h))
x = talk("boss two", ("Agent", {"description": "Clumsy", "prompt": "BREAK it", "run_in_background": True}))
ok("a helper that fails says so and stays", until(lambda: kinds(x) == [None, "helper_done"]) and "fell over" in last(x, "user")["content"] and any(k["helper_of"] == x for k in chats.list_saved()))
until(lambda: not engine.is_active(x))
hold.clear()
y = talk("boss three", *[("Agent", {"description": f"n{i}", "prompt": f"SLOW {i}", "run_in_background": True}) for i in range(engine.HELPERS + 1)])
ok("not more than six at once", len(engine.helpers(y)) == engine.HELPERS and "already" in last(y)["content"], last(y))
for i, k in enumerate(engine.helpers(y)):
    ok("stop one" if not i else f"stop {i + 1}", engine.stop_helper(y, k))
ok("stopped helpers go quietly", until(lambda: not any(k["helper_of"] == y for k in chats.list_saved())) and kinds(y) == [None], kinds(y))
try:
    engine.stop_helper(y, h)
    ok("not somebody else's chat", False)
except ValueError:
    ok("not somebody else's chat", True)
hold.set()
r = c.post("/api/settings", json={"helper_model": {"provider": web, "model": "small"}})
r = r if r.status_code != 405 else c.patch("/api/settings", json={"helper_model": {"provider": web, "model": "small"}})
ok("a model for helpers", r.status_code == 200, r.text)
used.clear()
z = talk("boss four", ("Agent", {"description": "bg", "prompt": "RESEARCH one", "run_in_background": True}), ("Agent", {"description": "fg", "prompt": "RESEARCH two"}))
until(lambda: "helper_done" in kinds(z) and not engine.is_active(z))
ok("helpers use it, the chat doesn't", {m for f, m, *_ in used if "RESEARCH" in f} == {"small"} and {m for f, m, *_ in used if "boss" in f} == {"m"}, [(u[0], u[1]) for u in used])
send = c.patch if c.post("/api/settings", json={}).status_code == 405 else c.post
ok("not a second model on this PC", send("/api/settings", json={"helper_model": {"provider": p, "model": "m"}}).status_code == 400)
send("/api/settings", json={"helper_model": {}})

# ---- its own tools
good = {"name": "Double It", "description": "Doubles a number", "code": "import json,sys\na=json.load(sys.stdin)\nprint(int(a['n'])*2, 'ü')", "arguments": {"n": "the number"}, "test_arguments": {"n": 4}}
k = talk("maker", ("save_tool", {**good, "code": "raise SystemExit('oops')"}))
ok("a tool that fails isn't kept", "Not saved" in last(k)["content"] and "oops" in last(k)["content"] and not own_tools.every(), last(k))
k = talk("maker two", ("save_tool", good), ("own_tool", {"tool": "double-it", "arguments": {"n": 21}}))
ok("made, tested, kept and used", json.loads(last(k)["content"]) == {"exit_code": 0, "output": "42 ü"}, last(k))
new = next(t for t in tools.schemas_for(k, False, "chat") if t["function"]["name"] == "own_tool")
ok("every chat knows it", "double-it: Doubles a number Arguments: n (the number)" in new["function"]["description"], new)
k = talk("maker three", ("save_tool", {**good, "code": "raise SystemExit(3)"}), ("own_tool", {"tool": "double-it", "arguments": {"n": 1}}))
ok("a broken new version doesn't replace it", "2 ü" in last(k)["content"], last(k))
k = talk("maker four", ("own_tool", {"tool": "double-it", "arguments": {"m": 1}}))
ok("a wrong argument is explained", "It takes: n" in last(k)["content"], last(k))
ps = {"name": "greet", "about": "Greets", "language": "powershell", "code": "$a = [Console]::In.ReadToEnd() | ConvertFrom-Json\n\"héllo $($a.who) $($env:MY_KEY.Length) $env:MY_KEY\"", "arguments": {"who": ""}, "keys": ["MY_KEY"]}
r = c.post("/api/tools", json=ps)
ok("one added by hand", r.json() == {"name": "greet"}, r.text)
ok("waits for its key", next(t for t in c.get("/api/state").json()["own_tools"] if t["name"] == "greet")["missing"] == ["MY_KEY"] and "Settings" in own_tools.use("greet", {}, str(W))["error"])
c.post("/api/tools/key", json={"key": "MY_KEY", "value": "s3cret99"})
got = own_tools.use("greet", {"who": "Zoë"}, str(W))
ok("the key reaches the tool, not the chat", got["exit_code"] == 0 and "Zoë 8 [key]" in got["output"] and "s3cret99" not in (H / "tools/greet/tool.json").read_text(), got)
ok("nobody else's key", c.post("/api/tools/key", json={"key": "OTHER_KEY", "value": "x"}).status_code >= 400)
ok("a name that is taken", c.post("/api/tools", json={**ps, "name": "double it"}).status_code == 400)
ok("renamed", c.post("/api/tools", json={**ps, "name": "hello", "was": "greet"}).json() == {"name": "hello"} and sorted(own_tools.every()) == ["double-it", "hello"] and own_tools.has_key("MY_KEY"))
ok("tried without keeping", c.post("/api/tools/try", json={**ps, "keys": [], "name": "tmp", "try_with": {"who": "A"}}).json()["exit_code"] == 0 and "tmp" not in own_tools.every())
c.delete("/api/tools/hello")
ok("deleted with its key", "hello" not in own_tools.every() and not own_tools.has_key("MY_KEY"))
ok("no way out of the folder", c.delete("/api/tools/..").status_code >= 400 and c.get("/api/tools/%2e%2e%5cchats").status_code >= 400 and own_tools.checked("../../x", "a", "b")["name"] == "x")
config.update(permission_mode="ask")
q = talk("asker", ("own_tool", {"tool": "double-it", "arguments": {"n": 2}}), wait=False)
ok("a tool of its own is asked about like a command", until(lambda: engine.RUNS[q].approvals))
engine.RUNS[q].resolve(next(iter(engine.RUNS[q].approvals)), "deny")
until(lambda: not engine.is_active(q))
config.update(permission_mode="auto")

# ---- artifacts
(W / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
v = talk("draw", ("show_artifact", {"title": "Sales", "kind": "html", "content": "<h1>Hi</h1>"}))
art = json.loads(last(v)["content"])
ok("something to look at", art["kind"] == "html" and c.get(f"/api/artifacts/{art['artifact']}").json()["text"] == "<h1>Hi</h1>", art)
v2 = talk("draw two", ("show_artifact", {"title": "File", "file_path": "pic.svg"}))
ok("from a file", json.loads(last(v2)["content"])["kind"] == "svg", last(v2))
ok("saved to Downloads, twice", [c.post(f"/api/artifacts/{art['artifact']}/save", json={"title": "Sales: 1/2"}).json()["name"] for _ in "ab"] == ["Sales 12.html", "Sales 12 (2).html"])
ok("no other files", c.get(f"/api/artifacts/{v}/..%5c..%5csettings.json").status_code >= 400)
c.delete(f"/api/chats/{v}")
ok("gone with its chat", not (artifacts.DIR / v).exists())

# ---- another computer
no = TestClient(server.app, base_url="http://127.0.0.1")
ok("nothing without a key", no.get("/api/state").status_code == 401 and no.post("/api/devices/code").status_code == 401)
ok("no code offered: no sign-in", no.post("/api/pair", json={"code": "12345678", "name": "x"}).status_code == 400)
code = c.post("/api/devices/code").json()["code"]
wrong = "0000 0000" if code != "0000 0000" else "1111 1111"
for _ in range(devices.TRIES):
    no.post("/api/pair", json={"code": wrong, "name": "x"})
ok("five wrong ones end the code", no.post("/api/pair", json={"code": code, "name": "x"}).status_code == 400)
code = c.post("/api/devices/code").json()["code"]
key = no.post("/api/pair", json={"code": code, "name": "Laptop"}).json()["key"]
ok("a code works once", no.post("/api/pair", json={"code": code, "name": "y"}).status_code == 400)
lap = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": key})
state = lap.get("/api/state").json()
ok("the laptop is in", state["on_phone"] and [d["name"] for d in state["devices"]] == ["Laptop"])
ok("its key isn't on the disk", key not in devices.FILE.read_text())
ok("it can't add computers, tools or keys", all(lap.post(u, json=ps).status_code in (400, 403) for u in ("/api/devices/code", "/api/tools", "/api/tools/try", "/api/tools/key")))
c.delete(f"/api/devices/{state['devices'][0]['id']}")
ok("removed: out at once", lap.get("/api/state").status_code == 401)

print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
