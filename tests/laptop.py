"""RioFlow works on a laptop: the real helper program of RioFlow Companion (or the built one, when HELPER names it) over the real
https address, with made-up files and a made-up model. This PC plays both computers; only folders of this test are touched."""
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

H = Path(sys.argv[1]).resolve()
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "pc")
sys.path.insert(0, ".")
FAR = H / "far"
for d in (H / "pc", FAR / "work"):
    d.mkdir(parents=True)

import uvicorn
from fastapi.testclient import TestClient
from PIL import Image

from desktop import automations, chats, config, devices, engine, hands, laptops, people, phone, prompts, providers, server, tasks, tools
from desktop.remote import REMOTE
from desktop.skywave import SKY

bad = 0
sys.excepthook = lambda *e: (traceback.print_exception(*e), sys.stderr.flush(), os._exit(1))


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:600], flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.05)
    return False


plan, prompt_seen = [], []


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    yield "x"
    prompt_seen.append((system, [t["function"]["name"] for t in tools_], messages[-1]["content"]))
    if plan and tools_:                                         # not the call that names a chat
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{len(prompt_seen)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "done"}


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
hands._documents = lambda: H / "pc" / "Documents"
config.update(introduction="done", permission_mode="auto", learn=False)
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
idle = lambda cid: until(lambda: not engine.is_active(cid))

phone._fingerprint()
s = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error", ssl_certfile=str(phone.CERT), ssl_keyfile=str(phone.CERT_KEY)))
threading.Thread(target=s.run, daemon=True).start()
until(lambda: s.started)
port = s.servers[0].sockets[0].getsockname()[1]
key = devices.add("Laptop")
lid = devices.find(key)["id"]
lines = []


def helper(key=key, pin=None):
    """The program on the laptop, as the Companion window starts it. HOMEDRIVE and so on stay; its user folder is a made-up one."""
    exe = os.environ.get("HELPER")
    p = subprocess.Popen([exe] if exe else [sys.executable, "packaging/companion/helper.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         env={**os.environ, "USERPROFILE": str(FAR)}, creationflags=0x08000000)
    p.stdin.write(json.dumps({"host": "127.0.0.1", "port": port, "pin": pin or phone._fingerprint(), "key": key, "window": os.getpid()}).encode() + b"\n")
    p.stdin.flush()
    p.said = []
    threading.Thread(target=lambda: [p.said.append(json.loads(x)) for x in p.stdout], daemon=True).start()
    return p


# --- before the user allowed it
try:
    laptops.call(lid, "folder", {"path": str(FAR)})
    ok("nothing without the switch on the laptop", False)
except RuntimeError as e:
    ok("nothing without the switch on the laptop", "Laptop" in str(e) and "nothing was done on this PC instead" in str(e), e)
r = c.post("/api/chats", json={"computer": lid, "provider": pid, "model": "m"})
ok("a chat can't be put on a laptop that isn't there", r.status_code == 409, r.text)
ok("nor on a made-up computer", c.post("/api/chats", json={"computer": "nope"}).status_code == 400)

wrong = helper(pin="0" * 64)
ok("another certificate: the key isn't sent", until(lambda: {"state": "certificate"} in wrong.said) and not laptops._all, wrong.said)
wrong.stdin.close(); wrong.wait(10)
who = people.add("Mia", "made-up-pass-1")["id"]
member = helper(key=devices.add("Mia's", who))
ok("someone else's account is refused", until(lambda: any(x.get("state") == "refused" for x in member.said)) and not laptops._all, member.said)
member.stdin.close(); member.wait(10)

# --- allowed
p = helper()
ok("it signs in", until(lambda: {"state": "on"} in p.said) and laptops.public() == [{"id": lid, "name": "Laptop", "home": str(FAR), "on": True}], (p.said, laptops.public()))
cid = c.post("/api/chats", json={"computer": lid, "provider": pid, "model": "m"}).json()["id"]
chat = chats.load_chat(cid)
ok("a chat there starts in the laptop's own folder", chat["computer"] == lid and chat["cwd"] == str(FAR), chat)
ok("a folder that isn't there is refused", c.patch(f"/api/chats/{cid}", json={"cwd": str(H / "none")}).status_code == 409)
c.patch(f"/api/chats/{cid}", json={"cwd": str(FAR / "work")})
events, halt = [], threading.Event()
ctx = tools.ToolContext(cid, str(FAR / "work"), events.append, computer=lid, stopped=halt.is_set)
run = lambda name, **a: (lambda r: (json.loads(r[0]) if r[0][:1] in "{[" else r[0], r[1]))(tools.run(ctx, name, a))
here = tools.t_write, tools.t_bash
seen_here = []
tools.TOOLS["Write"] = (tools.TOOLS["Write"][0], lambda *a, **k: seen_here.append(a), True)      # the PC's own must never run
run("Write", file_path="a.txt", content="one\ntwo\n")
ok("writes on the laptop, never with the PC's tool", (FAR / "work/a.txt").read_text() == "one\ntwo\n" and not seen_here)
ok("reads, edits, finds", "1\tone" in run("Read", file_path="a.txt")[0] and not run("Edit", file_path="a.txt", old_string="two", new_string="2")[1]
   and (FAR / "work/a.txt").read_text() == "one\n2\n" and "a.txt" in str(run("Glob", pattern="*.txt")[0]) and "a.txt" in str(run("Grep", pattern="one", path=".")[0]))
r = run("Bash", command="pwd && echo hé")
ok("runs commands in its folder", "far" in r[0]["output"] and "hé" in r[0]["output"] and r[0]["exit_code"] == 0, r)
if not os.environ.get("HELPER"):
    ok("runs Python", run("run_python", code="print(6*7)")[0]["stdout"].strip() == "42")
ok("an error there is an error here", run("Read", file_path="none.txt")[1])
Image.new("RGB", (40, 30), "red").save(FAR / "work/p.png")
seen = []
tools.TOOLS["Read"] = (tools.TOOLS["Read"][0], tools.TOOLS["Read"][1], False)
r = run("Read", file_path="p.png")
ok("a picture there is looked at here", "p.png" in str(r[0]) and "rio-far-" not in str(r[0].get("file")), r)
ok("it says what it does", any(x.get("tool") == "Write" for x in p.said) and any("idle" in x for x in p.said))

# --- commands in the background, and Stop
woke = []
real_wake, engine.wake = engine.wake, lambda *a: woke.append(a)
r = run("Bash", command="sleep 1; echo ready", run_in_background=True)
ok("a background command tells the chat when it ends", until(lambda: woke) and woke[0][0] == cid and "ready" in woke[0][4], (r, woke))
other = chats.new_chat(provider=pid, model="m")["id"]
ok("a laptop can't speak to other chats", laptops._all[lid].session and TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": key}).post(
    "/api/laptop/woke", json={"session": laptops._all[lid].session, "chat": other, "sid": "s", "command": "c", "text": "t"}).status_code == 404 and len(woke) == 1)
engine.wake = real_wake
mark = FAR / "work/late.txt"
threading.Timer(1.5, halt.set).start()
t = time.time()
r = run("Bash", command=f"sleep 6; echo x > '{mark.as_posix()}'")
ok("Stop in the chat ends the command there", r[1] and time.time() - t < 5 and "Stopped" in str(r[0]), r)
halt.clear()
time.sleep(5.5)
ok("and it never finishes", not mark.exists())

# --- the model's side
sp = prompts.system_prompt(chats.load_chat(cid))
names = [t["function"]["name"] for t in tools.schemas_for(cid)]
ok("the model knows where it works", "laptop “Laptop”" in sp and str(FAR / "work") in sp and "start_plan" not in names and "Bash" in names and "start_project" not in names)
card = tools.describe("Write", {"file_path": "a.txt", "content": "new"}, str(FAR / "work"), lid)
ok("the approval card is about the laptop", card["summary"].startswith("Write"), card)
config.update(permission_mode="ask")
plan[:] = [("Bash", {"command": "echo hi"})]
engine.start_run(cid, "go")
until(lambda: engine.RUNS[cid].approvals)
ev = next(e for e in engine.RUNS[cid].events if e["type"] == "approval")
ok("asks first, and names the computer", ev["computer"] == "Laptop", ev)
engine.RUNS[cid].resolve(next(iter(engine.RUNS[cid].approvals)), "deny"); idle(cid)
config.update(permission_mode="auto")

# --- a folder of its own for each project, on both computers
for name, home, chat_id in (("PC", H / "pc", chats.new_chat(provider=pid, model="m")["id"]), ("laptop", FAR, c.post("/api/chats", json={"computer": lid, "provider": pid, "model": "m"}).json()["id"])):
    config.update(default_cwd=str(H / "pc"))
    chats.save_chat({**chats.load_chat(chat_id), "cwd": str(home)})
    if name == "PC":
        tools.TOOLS["Write"] = (tools.TOOLS["Write"][0], here[0], True)
        project = str(H / "pc" / "Documents" / "Snake Game")
    else:                                                    # where Windows says Documents is: not touched by this test
        real = laptops.call
        project = str(FAR / "Documents" / "Snake Game")
        laptops.call = lambda lid_, tool, args, *a, **k: (Path(project).mkdir(parents=True), project)[1] if tool == "project" else real(lid_, tool, args, *a, **k)
    before = len(prompt_seen)
    plan[:] = [("Write", {"file_path": "snake.py", "content": "print(1)"}), ("start_project", {"name": "Snake: Game?"}), ("Write", {"file_path": "snake.py", "content": "print(1)"}), ("Bash", {"command": "ls"})]
    engine.start_run(chat_id, "make snake"); idle(chat_id)
    x = chats.load_chat(chat_id)
    ok(f"{name}: the model is told to make a folder, and can", "no folder of its own" in prompt_seen[before][0] and "start_project" in prompt_seen[before][1])
    ok(f"{name}: a file straight into the home folder is refused", "start_project" in prompt_seen[before + 1][2] and not (home / "snake.py").exists(), prompt_seen[before + 1][2])
    ok(f"{name}: then it works in Documents", x["cwd"] == project and (Path(project) / "snake.py").exists() and "snake.py" in prompt_seen[-1][2] and "no folder of its own" not in prompt_seen[-1][0], x["cwd"])
laptops.call = real
ok("a second project with the name gets another folder", hands.project_folder("Snake Game").endswith("Snake Game 2"))
for silly in ("", "..", "con", "///"):
    try:
        hands.project_folder(silly); ok(f"not a name: {silly!r}", False)
    except ValueError:
        pass
ok("a name can't leave Documents", Path(hands.project_folder("..\\..\\evil")).parent == H / "pc" / "Documents")

# --- automations and tasks
a = c.post("/api/automations", json={"title": "Goats", "told": "Count goats", "computer": lid, "cwd": str(FAR / "work"), "provider": pid, "model": "m"}).json()
acid = c.post(f"/api/automations/{a['id']}/run", json={}).json()["chat"]; idle(acid)
x = chats.load_chat(acid)
ok("an automation runs on the laptop", (x["computer"], x["cwd"]) == (lid, str(FAR / "work")), x["cwd"])
c.put(f"/api/automations/{a['id']}", json={"computer": "", "cwd": ""}); c.post(f"/api/automations/{a['id']}/run", json={}); idle(acid)
x = chats.load_chat(acid)
ok("and on the PC when that is chosen", x["computer"] == "" and x["cwd"] == str(H / "pc"), x["cwd"])
c.patch(f"/api/chats/{acid}", json={"computer": lid, "cwd": ""})
ok("moving its chat moves the automation", automations.get(a["id"])["computer"] == lid, automations.get(a["id"]))
new = c.post("/api/automations", json={"title": "Unplaced", "told": "x", "provider": pid, "model": "m"}).json()
r = c.post(f"/api/automations/{new['id']}/run", json={})
ok("with a laptop there, it never picks a computer by itself", new["computer"] is None and r.status_code == 409 and "chosen" in r.text and not automations.get(new["id"])["chat"], r.text)
c.put(f"/api/automations/{new['id']}", json={"computer": ""})
r = c.post(f"/api/automations/{new['id']}/run", json={}); idle(r.json()["chat"])
ok("once chosen, it runs there", r.status_code == 200 and chats.load_chat(r.json()["chat"]).get("computer", "") == "", r.text)
c.put(f"/api/automations/{a['id']}", json={"computer": lid})
task = c.post("/api/tasks", json={"title": "T", "prompt": "x", "repeat": "daily", "time": "08:00", "computer": lid, "provider": pid, "model": "m"}).json()
tcid = tasks.run(task["id"]); idle(tcid)
ok("a scheduled job too", chats.load_chat(tcid)["computer"] == lid)
hid = engine.start_helper(cid, "look", "look around"); 
ok("a helper works where its chat does", chats.load_chat(hid)["computer"] == lid if (config.CHATS / f"{hid}.json").exists() else True)

# --- Sky Wave: only its switch and pictures, no window is touched
r = run("desktop_snapshot")
ok("Sky Wave needs its own yes", r[1] or "off" in str(r[0]), r)
r = c.post(f"/api/chats/{cid}/skywave", json={"on": True})
ok("Sky Wave starts on the laptop, which shows it", r.json() == {"on": True} and until(lambda: {"sky": True} in p.said) and laptops.sky_on() == lid, r.text)
shot = laptops.frame(lid)
ok("its screen is shown", shot[:2] == b"\xff\xd8" and len(shot) > 1000)
ok("a wrong window title there says so", "no open window matches" in str(run("desktop_focus_window", title="zzqqxx no such window 918273")[0]) )
c.post("/api/skywave/stop")
ok("and stops there", until(lambda: p.said[-1] == {"sky": False} or {"sky": False} in p.said) and not SKY.active_chat)
try:
    laptops.frame(lid); ok("no picture after that", False)
except RuntimeError:
    ok("no picture after that", True)
c.post(f"/api/chats/{cid}/skywave", json={"on": True})

# --- the user there presses Stop
mark = FAR / "work/after.txt"
box = []
threading.Thread(target=lambda: box.append(run("Bash", command=f"sleep 5; echo x > '{mark.as_posix()}'")), daemon=True).start()
run("Bash", command=f"sleep 5; echo x > '{mark.as_posix()}'", run_in_background=True)
time.sleep(1)
t = time.time(); p.stdin.close(); p.wait(10)
ok("Stop on the laptop: the helper is gone at once", time.time() - t < 3)
ok("the chat hears that the user stopped it", until(lambda: box, 5) and "The user stopped RioFlow on Laptop" in str(box[0][0]), box)
ok("Sky Wave is off too", until(lambda: not SKY.active_chat))
time.sleep(5)
ok("every command it started ended", not mark.exists())
r = run("Write", file_path="b.txt", content="x")
ok("from then on nothing, and nothing on the PC instead", r[1] and not (FAR / "work/b.txt").exists() and "nothing was done on this PC" in str(r[0]), r)
ok("an automation says so before it starts", c.post(f"/api/automations/{a['id']}/run", json={}).status_code == 409 and not engine.is_active(acid))
ok("a chat can go back to the PC", c.patch(f"/api/chats/{cid}", json={"computer": "", "cwd": ""}).json()["cwd"] == str(H / "pc"))

# --- RioFlow lost the laptop, and it comes back
p = helper(); until(lambda: laptops.public()[0]["on"])
laptops._all[lid].over = "RioFlow was started again."
ok("it signs in again by itself", until(lambda: laptops.public()[0]["on"], 30), p.said)
c.delete(f"/api/devices/{lid}")
ok("a removed laptop is out", until(lambda: any(x.get("state") == "refused" for x in p.said), 30) and not laptops.public(), p.said)
p.stdin.close(); p.wait(10)

# --- who controls this PC
config.update(remote_control=True)
k2 = devices.add("Study laptop")
R = lambda agent, k=k2: (TestClient(server.app, base_url="https://192.168.1.5", headers={"x-rio-token": k, "user-agent": agent}).post("/api/remote/start"), c.get("/api/state").json()["remote"], REMOTE.stop())[1]
ok("a computer in control is called a computer", R("Mozilla/5.0 (Windows NT 10.0)") == "Your computer “Study laptop”")
ok("a phone is called a phone", R("Mozilla/5.0 (Linux; Android 15) Mobile") == "Your phone")

# --- two changes at the same moment
ids = [f"k{i}" for i in range(24)]
threads = [threading.Thread(target=engine.change_chat, args=(other, {k: 1})) for k in ids]
[t.start() for t in threads]; [t.join() for t in threads]
ok("changes at the same moment don't undo each other", all(k in chats.load_chat(other) for k in ids))

# --- the end of Chat mode
old, kept = chats.new_chat(provider=pid, model="m", mode="chat")["id"], chats.new_chat(provider=pid, model="m", mode="chat")["id"]
hers = chats.new_chat(provider=pid, model="m", mode="chat", owner=who)["id"]
chats.one_kind({kept})
ok("old chats can do everything; talk-only jobs and other people's chats stay so", [chats.mode_of(chats.load_chat(x)) for x in (old, kept, hers)] == ["code", "chat", "chat"])
ok("only once", config.load()["one_kind"] is True and c.post("/api/chats", json={"mode": "chat", "provider": pid, "model": "m"}).json()["mode"] == "code")
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
