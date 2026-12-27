"""Scheduled tasks, and messages about background commands that ended. With a made-up model."""
import datetime as dt
import json
import os
import sys
import threading
import time
from pathlib import Path

H = Path(sys.argv[1])
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "nohome")
sys.path.insert(0, ".")

from fastapi.testclient import TestClient

from desktop import chats, config, engine, providers, server, tasks, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


def until(f, s=10):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.05)
    return False


seen, plan, hold = [], [], threading.Event()
hold.set()


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    seen.append(messages[-1])
    yield "x"
    while not hold.wait(.05):
        if cancel.is_set():
            raise providers.Cancelled()
    if plan:
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{len(seen)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "done"}


providers.stream_turn = fake
providers.context_window = lambda *a: 0
config.update(introduction="done", permission_mode="auto", learn=False)
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
at = lambda *a: dt.datetime(*a).timestamp()

# when
f = tasks.following
ok("daily, later today", f({"repeat": "daily", "time": "09:00"}, at(2027, 1, 4, 8)) == at(2027, 1, 4, 9))
ok("daily, tomorrow", f({"repeat": "daily", "time": "09:00"}, at(2027, 1, 4, 9)) == at(2027, 1, 5, 9))
ok("weekly", f({"repeat": "weekly", "time": "09:00", "days": ["mon"]}, at(2027, 1, 4, 10)) == at(2027, 1, 11, 9))
ok("09:00 stays 09:00 when the clocks change", f({"repeat": "daily", "time": "09:00"}, at(2027, 3, 27, 12)) == at(2027, 3, 28, 9))
new = lambda **k: c.post("/api/tasks", json={"title": "T", "prompt": "Do it", "provider": p, "model": "m", "mode": "chat", **k})
for name, k in {"a time that is over": {"repeat": "once", "date": "2020-01-01", "time": "09:00"}, "no days": {"repeat": "weekly", "time": "09:00"},
                "a wrong time": {"repeat": "daily", "time": "9 am"}, "every second": {"repeat": "hours", "every_hours": 0.001},
                "no name": {"repeat": "daily", "time": "09:00", "title": " "}, "a missing folder": {"repeat": "daily", "time": "09:00", "cwd": "C:/nope/nope"}}.items():
    ok("refused: " + name, new(**k).status_code == 400, new(**k).text)

# running
t = new(repeat="hours", every_hours=2).json()
get = lambda i=None: next((x for x in c.get("/api/state").json()["tasks"] if x["id"] == (i or t["id"])), None)
tasks.look(time.time())
ok("not before its time", not seen)
tasks.look(t["next"] + 1)
ok("starts by itself", until(lambda: seen and get()["chat"] and not engine.is_active(get()["chat"])))
chat = chats.load_chat(get()["chat"])
ok("in a chat of its own, with its name", chat["title"] == "T" and chat["provider"] == p and [m["role"] for m in chat["messages"]] == ["user", "assistant"], chat["title"])
ok("the model knows it is a planned task", "<scheduled_task" in seen[0]["content"] and "Do it" in seen[0]["content"], seen[0])
ok("next time is set once, however long it was missed", get()["next"] == t["next"] + 1 + 7200 and get()["on"])
hold.clear()
tasks.look(t["next"] + 9000)
until(lambda: len(seen) == 2)
tasks.look(t["next"] + 20000)
ok("still busy: skipped and said so", "still working" in get()["problem"] and len(seen) == 2, get())
ok("same chat again", get()["chat"] == chat["id"])
hold.set()
until(lambda: not engine.is_active(chat["id"]))
soon = dt.datetime.now() + dt.timedelta(minutes=2)
o = new(repeat="once", date=f"{soon:%Y-%m-%d}", time=f"{soon:%H:%M}").json()
tasks.look(o["next"] + 1)
until(lambda: get(o["id"])["chat"] and not engine.is_active(get(o["id"])["chat"]))
ok("once is only once", not get(o["id"])["on"] and get(o["id"])["next"] == 0, get(o["id"]))
n = len(seen)
tasks.look(o["next"] + 100)
ok("and doesn't start again", len(seen) == n)
ok("run now", c.post(f"/api/tasks/{o['id']}/run").status_code == 200 and until(lambda: len(seen) == n + 1))
ok("switch off", c.post(f"/api/tasks/{t['id']}/switch", json={"on": False}).json()["on"] is False)
n = len(seen)
tasks.look(time.time() + 1e7)
ok("off stays off", len(seen) == n)
ok("change", c.put(f"/api/tasks/{t['id']}", json={"title": "New", "prompt": "P", "repeat": "daily", "time": "07:30"}).json()["when"] == "Every day at 07:30")
c.delete(f"/api/tasks/{t['id']}")
ok("deleted, its chat stays", get() is None and chats.load_chat(chat["id"]))
c.delete(f"/api/tasks/{o['id']}")

# the model plans one: it asks even in Auto-approve
W = H / "work"
W.mkdir()
cid = engine.new_chat(str(W), p, "m", None, "code")["id"]
plan.append(("schedule_task", {"title": "Goats", "prompt": "Count the goats", "repeat": "daily", "time": "08:00"}))
run = engine.start_run(cid, "every day please")
ok("planning asks first, also in Auto", until(lambda: run.approvals) and not tasks.load())
run.resolve(next(iter(run.approvals)), "allow")
ok("planned after the yes", until(lambda: run.done) and [x["title"] for x in tasks.load()] == ["Goats"] and tasks.load()[0]["cwd"] == str(W), tasks.load())
chatnames = [x["function"]["name"] for x in tools.schemas_for("x", False, "chat")]
ok("offered in Chat mode too", "schedule_task" in chatnames and "save_skill" not in chatnames)

# background commands
kinds = lambda i: [(m.get("from") or {}).get("kind") for m in chats.load_chat(i)["messages"] if m["role"] == "user"]
start = lambda cmd, i=None: plan.append(("PowerShell", {"command": cmd, "run_in_background": True, "description": "d"}))
start("Start-Sleep 2; Write-Output 'goat count 7'")
n = len(seen)
run = engine.start_run(cid, "count")
until(lambda: run.done)
ok("the reply ends without waiting", "goat count 7" not in str(chats.load_chat(cid)["messages"][-1]))
ok("then the model is told", until(lambda: kinds(cid)[-1] == "command" and not engine.is_active(cid), 15), kinds(cid))
last = [m for m in chats.load_chat(cid)["messages"] if m["role"] == "user"][-1]
ok("with its output", "goat count 7" in last["content"] and "code 0" in last["content"], last["content"])
start("Start-Sleep 60")
run = engine.start_run(cid, "long")
until(lambda: run.done)
sid = next(i for i, s in engine.SHELLS[cid].items() if s["proc"].poll() is None)
n = len(kinds(cid))
plan.append(("KillShell", {"shell_id": sid}))
run = engine.start_run(cid, "stop it")
until(lambda: run.done)
time.sleep(1.5)
ok("a stopped command says nothing", len(kinds(cid)) == n + 1 and "command" not in kinds(cid)[-1:], kinds(cid))
engine.WAKES = 0
start("Start-Sleep 1")
run = engine.start_run(cid, "again")
until(lambda: run.done)
n = len(kinds(cid))
ok("it can't keep itself busy for ever", until(lambda: engine.INBOX.get(cid), 12) and len(kinds(cid)) == n)
print("FAILED" if bad else "ALL PASS", flush=True)
os._exit(bool(bad))
