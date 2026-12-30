"""Big jobs worked off as a plan (desktop/plans.py): the tasks, workers and their results, what happens when something goes wrong
or RioFlow ends in the middle, the command line, and what the assistant knows about RioFlow. The model is made up."""
import json
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

H = sys.argv[1]
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
Path(H, "nohome").mkdir(exist_ok=True)
WORK = Path(H, "work")
WORK.mkdir()
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

from fastapi.testclient import TestClient

from desktop import about, chats, command_line, config, engine, learn, notices, people, plans, prompts, providers, server, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


def until(f, s=12):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.03)
    return False


T = lambda i, needs=(), files=(), **more: {"id": i, "title": f"Task {i}", "work": f"do {i}", "done_when": f"{i} works", "needs": list(needs), "files": list(files), **more}
planner, judge, reports = [], [], []          # what the coordinator answers next
does = {}                                     # task title -> what its workers do, one entry for each try
seen, together, most = [], set(), [0]
hold = {}                                     # task title -> an event its worker waits for


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    names = [t["function"]["name"] for t in tools_]
    yield "x"
    if system.startswith("You are the coordinator"):
        kind = "plan" if "You turn a plan document" in system else "judge" if "Decide what happens now" in system else "report"
        seen.append((kind, model, messages, names))
        answer = {"plan": planner, "judge": judge, "report": reports}[kind]
        answer = answer.pop(0) if answer else "All good."
        if isinstance(answer, Exception):
            raise answer
        return {"role": "assistant", "content": answer if isinstance(answer, str) else "Here:\n```json\n" + json.dumps(answer) + "\n```"}
    first = next(m for m in messages if "<plan_task" in str(m.get("content")))["content"]
    title = first.split("Your task: ")[1].splitlines()[0]
    calls = [c["function"]["name"] for m in messages for c in m.get("tool_calls") or []]
    if not calls and not any(m["role"] == "assistant" for m in messages):
        seen.append(("work", model, first, names))
        together.add(title)
        most[0] = max(most[0], len(together))
        if title in hold:
            while not hold[title].wait(.02):
                if cancel.is_set():
                    together.discard(title)
                    raise providers.Cancelled()
    script = does.setdefault(title, [])
    step = script.pop(0) if script else ("task_result", {"done": True, "summary": f"made {title}", "checks": [{"what": "tests", "passed": True}]}) if "task_result" not in calls else "Done."
    if isinstance(step, Exception):
        together.discard(title)
        raise step
    if isinstance(step, str):
        together.discard(title)
        return {"role": "assistant", "content": step}
    return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{len(calls)}{title}", "type": "function", "function": {"name": step[0], "arguments": json.dumps(step[1])}}]}


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.can_ask = lambda chat: False
plans.LOST = (.05, .05)
config.update(introduction="done", permission_mode="auto", learn=False, default_cwd=str(WORK))
far = config.add_provider("custom", "https://models.example.com/v1", "", "Far", ["strong", "cheap"])["id"]
near = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Near", ["swift", "small"])["id"]
STRONG, CHEAP, SWIFT, SMALL = {"provider": far, "model": "strong"}, {"provider": far, "model": "cheap"}, {"provider": near, "model": "swift"}, {"provider": near, "model": "small"}
config.set_model(near, "swift", name="Nova", default=True)
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
state = lambda pid, *want: until(lambda: plans.get(pid)["state"] in want) or print("     is", plans.get(pid)["state"], plans.get(pid)["problem"])
task = lambda pid, tid: next(t for t in plans.get(pid)["tasks"] if t["id"] == tid)
new = lambda tasks, start=True, boss=STRONG, hand=CHEAP, **more: (planner.append({"goal": "the goal", "tasks": tasks}), plans.add("# A plan\nmake it", str(WORK), coordinator=boss, worker=hand, start_now=start, **more)["id"])[1]
left = lambda: [x["id"] for x in chats.list_saved() if x["helper_of"].startswith("plan-")]


# ------------------------------------------------------------------ tasks and what they depend on
def wrong(tasks):
    try:
        plans.checked(tasks)
        return ""
    except ValueError as exc:
        return str(exc)


ok("rows of tasks", plans.order(plans.checked([T("d", ["b", "c"]), T("b", ["a"]), T("c", ["a"]), T("a")])) == [["a"], ["b", "c"], ["d"]])
ok("a circle is found", "circle" in wrong([T("a", ["b"]), T("b", ["a"])]))
ok("an unknown need is found", "doesn't exist" in wrong([T("a", ["z"])]) and "own" in wrong([T("a"), T("a")]) and wrong([]) and wrong([{"id": "a"}]) and wrong("x"))
ok("files that collide", plans._collide(T("a", files=["src/app"]), T("b", files=["SRC\\app\\x.py"])) and plans._collide(T("a", files=["*"]), T("b", files=["x"]))
   and not plans._collide(T("a", files=["src/app"]), T("b", files=["src/apple"])) and not plans._collide(T("a", files=[]), T("b", files=["*"])))
keep = plans.clean('api_key = "abcdef12345" and https://joe:hunter2@x.org Authorization: Bearer abc.def password: swordfish ghp_abcdefghijklmnop1234 {"token": "zzz999"}; 1200 tokens: 1200 used')
ok("no secrets in results", not any(x in keep for x in ("abcdef12345", "hunter2", "abc.def", "swordfish", "ghp_abc", "zzz999")) and "tokens: 1200" in keep, keep)

# ------------------------------------------------------------------ from a document to a result
does["Task a"] = [("Write", {"file_path": "a.txt", "content": "hi"}), ("Bash", {"command": "echo made password=swordfish"}),
                  ("task_result", {"done": True, "summary": "a.txt is there. The api_key=abcdef12345", "findings": ["the port is 8000"], "checks": [{"what": "file exists", "passed": True}]}), "ok"]
planner.append("no json here")
pid = plans.add("# My big plan\nmake a and b", str(WORK), coordinator=STRONG, worker=CHEAP)["id"]
planner.append({"goal": "the goal", "tasks": [T("a", files=["a.txt"]), T("b", ["a"], ["b.txt"]), T("c", ["b"], [])]})
state(pid, "review")
ok("a wrong answer is asked for again", [s[0] for s in seen] == ["plan", "plan"] and "can't be used" in seen[1][2][-1]["content"], seen)
ok("it waits to be looked at", not any(s[0] == "work" for s in seen) and plans.get(pid)["name"] == "My big plan" and any(n["title"] == "A plan is ready" for n in notices.since(0)))
ok("a task can be changed first", c.put(f"/api/plans/{pid}/tasks/b", json={"work": "do b well"}).status_code == 200 and task(pid, "b")["work"] == "do b well")
ok("start", c.post(f"/api/plans/{pid}/start", json={}).status_code == 200)
state(pid, "done")
work = [s for s in seen if s[0] == "work"]
ok("each task had a new worker, in order", [w[2].split("Your task: ")[1][:6] for w in work] == ["Task a", "Task b", "Task c"])
ok("the coordinator is the strong model, workers the cheap one", {s[1] for s in seen if s[0] != "work"} == {"strong"} and {w[1] for w in work} == {"cheap"})
ok("a worker gets the results it needs", "the port is 8000" in work[1][2] and "a.txt is there" in work[1][2] and "do b well" in work[1][2])
ok("others only by name", "[a] Task a" in work[2][2] and "the port is 8000" not in work[2][2])
a = task(pid, "a")["result"]
ok("files and commands come from what it really did", a["files"] == ["a.txt"] and a["commands"][0]["ok"] and (WORK / "a.txt").exists(), a)
ok("no secrets in the store", not any(x in Path(H, "plans", pid + ".json").read_text(encoding="utf-8") for x in ("swordfish", "abcdef12345")))
ok("workers can hand in and read, not plan or ask", {"task_result", "plan_results", "Write"} <= set(work[0][3]) and not {"start_plan", "AskUserQuestion", "Agent"} & set(work[0][3]), work[0][3])
ok("finished workers are cleared away", until(lambda: not left()), left())
ok("the report is there", plans.get(pid)["report"] == "All good.")

# ------------------------------------------------------------------ side by side
together.clear(); most[0] = 0
hold.update({f"Task {x}": threading.Event() for x in "pqrs"})
pid = new([T("p", files=["p"]), T("q", files=["q"]), T("r", files=["q/x"]), T("s", files=["s"])])
ok("three at once online, never on the same files", until(lambda: len(together) == 3) and "Task r" not in together, together)
[e.set() for e in hold.values()]; state(pid, "done"); hold.clear()
together.clear(); most[0] = 0
pid = new([T("p", files=["p"]), T("q", files=["q"])], boss=SWIFT, hand=SWIFT); state(pid, "done")
ok("one at a time on this PC", most[0] == 1, most)
ok("two models on this PC are refused", c.post("/api/plans", json={"text": "x", "cwd": str(WORK), "coordinator": SWIFT, "worker": SMALL}).status_code == 400)
ok("a missing folder and an empty plan are refused", c.post("/api/plans", json={"text": "x", "cwd": str(WORK / "no")}).status_code == 400 and c.post("/api/plans", json={"text": " "}).status_code == 400)

# ------------------------------------------------------------------ when something goes wrong
fail = lambda why: ("task_result", {"done": False, "summary": why})
does["Task a"] = [fail("no compiler"), "bye"]
judge.append({"action": "retry", "instructions": "use the other compiler"})
seen.clear(); pid = new([T("a")]); state(pid, "done")
w = [s for s in seen if s[0] == "work"]
ok("tried again in a new worker with advice", len(w) == 2 and "use the other compiler" in w[1][2] and "no compiler" in w[1][2], w)
does["Task a"] = [("task_result", {"done": True, "summary": "made", "checks": [{"what": "tests", "passed": False}]}), "bye"]
judge.append({"action": "change", "tasks": [T("a1"), T("a2", ["a1"])]})
seen.clear(); pid = new([T("a"), T("b", ["a"])]); state(pid, "done")
ok("a failed check counts as failed; the task is split and the rest waits for the parts", [t["id"] for t in plans.get(pid)["tasks"]] == ["a1", "a2", "b"] and task(pid, "b")["needs"] == ["a1", "a2"], plans.get(pid)["tasks"])
does["Task a"] = [fail("needs a decision"), "bye"]
judge.append({"action": "ask", "question": "Red or blue?"})
seen.clear(); pid = new([T("a")]); state(pid, "paused")
ok("it can ask the user", plans.get(pid)["question"] == "Red or blue?" and any("Red or blue?" in n["text"] for n in notices.since(0)))
c.post(f"/api/plans/{pid}/start", json={"answer": "Blue"}); state(pid, "done")
ok("the answer reaches the next worker", "The user says: Blue" in [s for s in seen if s[0] == "work"][-1][2])
does["Task a"] = [x for _ in range(3) for x in (fail("still broken"), "bye")]
judge += [{"action": "retry", "instructions": f"idea {i}"} for i in range(5)]
seen.clear(); pid = new([T("a")]); state(pid, "paused")
ok("after three tries it stops and asks", len([s for s in seen if s[0] == "work"]) == 3 and "3 tries" in plans.get(pid)["problem"], plans.get(pid)["problem"])
judge.clear(); plans.delete(pid)
does["Task a"] = ["I think I am done."]
seen.clear(); pid = new([T("a")]); state(pid, "done")
ok("a worker that forgets its result is reminded once", len([s for s in seen if s[0] == "work"]) == 1 and task(pid, "a")["tries"] == 1)
does["Task a"] = [RuntimeError("server died")]
seen.clear(); pid = new([T("a")]); state(pid, "done")
ok("a dead server isn't the task's fault: a new worker takes over", len([s for s in seen if s[0] == "work"]) == 2 and task(pid, "a")["tries"] == 1 and not judge)
does["Task a"] = [RuntimeError("server died")] * 3
pid = new([T("a")]); state(pid, "paused")
ok("again and again: it waits for the user", "again and again" in plans.get(pid)["problem"], plans.get(pid))
does.clear(); plans.start(pid); state(pid, "done")
planner += [RuntimeError("down")]
pid = new([T("a")]); state(pid, "done")
ok("the coordinator's server may die too", plans.get(pid)["tasks"][0]["state"] == "done")
does["Task a"] = [fail("odd"), "bye"]; judge.append({"action": "skip", "why": "not needed"})
pid = new([T("a"), T("b", ["a"])]); state(pid, "done")
ok("a skipped task lets the others go on", task(pid, "a")["state"] == "skipped" and task(pid, "b")["state"] == "done")

# ------------------------------------------------------------------ pausing, stopping, deleting
hold["Task a"] = threading.Event()
pid = new([T("a")]); until(lambda: "Task a" in together)
c.post(f"/api/plans/{pid}/pause"); until(lambda: task(pid, "a")["state"] == "waiting")
ok("pause stops the worker, and it doesn't count as a try", plans.get(pid)["state"] == "paused" and task(pid, "a")["tries"] == 0, task(pid, "a"))
c.post(f"/api/plans/{pid}/start", json={}); until(lambda: "Task a" in together)
c.post(f"/api/chats/{task(pid, 'a')['chats'][-1]}/stop"); state(pid, "paused")
ok("stopping the worker itself pauses the plan", "You stopped" in plans.get(pid)["problem"])
c.post(f"/api/plans/{pid}/start", json={}); until(lambda: "Task a" in together)
running = task(pid, "a")["chats"][-1]
c.delete(f"/api/plans/{pid}")
ok("deleting stops everything and clears the chats", until(lambda: not engine.is_active(running) and not left()) and c.get(f"/api/plans/{pid}").status_code == 404 and pid not in [p["id"] for p in plans.every()], left())
ok("a made-up id is refused", c.get("/api/plans/..%2Fsettings").status_code in (400, 404) and c.get("/api/plans/zz").status_code == 404)
hold.clear()

# ------------------------------------------------------------------ RioFlow ends in the middle: another process is killed and this one goes on
kid = f"""
import sys, time
sys.argv = ["x", {H!r}]
source = open("tests/plans.py", encoding="utf-8").read().split("# ------------------------------------------------------------------ tasks and what")[0]
source = source.replace("WORK.mkdir()", "")
exec(source)
does["Task a"] = [("Write", {{"file_path": "half.txt", "content": "half"}})]
real, turns = fake, []
def slow(provider, model, system, messages, *a, **k):
    if any(m.get("tool_calls") for m in messages) and "Your task: Task b" in str(messages): time.sleep(99)
    return (yield from real(provider, model, system, messages, *a, **k))
providers.stream_turn = slow
does["Task b"] = [("Write", {{"file_path": "half.txt", "content": "half"}})]
does["Task a"] = []
config.update(providers=[dict(p, id=i) for p, i in zip(config.load()["providers"], {[far, near]!r})], default_model=dict(provider={near!r}, model="swift"))
planner.append({{"goal": "g", "tasks": [T("a"), T("b", ["a"]), T("c", ["b"])]}})
pid = plans.add("# Crash\\nx", str(WORK), coordinator=dict(provider={far!r}, model="strong"), worker=dict(provider={far!r}, model="cheap"), start_now=True)["id"]
until(lambda: Path(WORK, "half.txt").exists())
print("AT", pid, flush=True)
time.sleep(99)
"""
before = config.load()
p = subprocess.Popen([sys.executable, "-c", kid], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "PYTHONPATH": "."})
out, pid = "", ""
for line in p.stdout:
    out += line
    if line.startswith("AT "):
        pid = line.split()[1]
        break
p.kill(); p.wait()
config.update(providers=before["providers"], default_model=before["default_model"], models=before["models"])
ok("killed in the middle of the second task", pid and [t["state"] for t in plans.get(pid)["tasks"]] == ["done", "running", "waiting"], out)
seen.clear(); plans.after_restart(); state(pid, "done")
w = [s for s in seen if s[0] == "work"]
ok("it goes on: the finished task isn't done again", [x[2].split("Your task: ")[1][:6] for x in w] == ["Task b", "Task c"], w)
ok("the new worker knows what was left half done", "RioFlow was closed in the middle" in w[0][2] and "half.txt" in w[0][2], w[0][2])
plans._write(plans.DIR / ("ab" * 6 + ".json"), {**plans.get(pid), "id": "ab" * 6, "state": "running", "closed": 2})
plans.after_restart()
ok("the third time it waits for the user", plans.get("ab" * 6)["state"] == "paused" and "by itself" in plans.get("ab" * 6)["problem"])

# ------------------------------------------------------------------ from a chat
other = chats.new_chat(str(WORK), near, "swift", None, "code")["id"]
ok("a chat can start one", {"start_plan", "list_plans", "about_rioflow"} <= {t["function"]["name"] for t in tools.schemas_for(other, False, "code")} and "task_result" not in {t["function"]["name"] for t in tools.schemas_for(other, False, "code")})
from desktop.identity import asks_first
ok("the user is asked even in Auto-approve", bool(asks_first("start_plan", False)))
ctx = types.SimpleNamespace(chat_id=other, cwd=str(WORK))
(WORK / "plan.md").write_text("# From a file\nmake it", encoding="utf-8")
config.update(helper_model=CHEAP)
woken = []
engine.wake = lambda *a: woken.append(a)
planner.append({"goal": "g", "tasks": [T("a")]})
pid = tools.t_start_plan(ctx, file_path="plan.md")["plan"]; state(pid, "done")
ok("its report comes back to the chat", until(lambda: woken) and woken[0][0] == other and woken[0][4] == "All good." and plans.get(pid)["worker"] == CHEAP and plans.get(pid)["coordinator"] == SWIFT, woken)
try:
    tools.t_task_result(ctx, True, "x"); said = ""
except ValueError as exc:
    said = str(exc)
ok("only a worker can hand in a result", "isn't working on a task" in said, said)

# ------------------------------------------------------------------ from the command line
plans.begin()
planner.append({"goal": "g", "tasks": [T("a")]})
r = subprocess.run([sys.executable, "-c", "import sys; from desktop import command_line as c; sys.exit(c.read(sys.argv[1:]).follow())", "run", "--plan", str(WORK / "plan.md"), "--folder", str(WORK), "--coordinator", "Nova", "--worker", "Nova", "--wait"],
                   capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONPATH": ".", "PYTHONIOENCODING": "utf-8"})
ok("run --plan hands it to the open RioFlow and waits", r.returncode == 0 and "From a file" in r.stdout and "Task a: done" in r.stdout and "All good." in r.stdout, r.stdout + r.stderr)
mine = max(plans.every(), key=lambda p: p["created"])
ok("with the model by its own name", mine["coordinator"] == SWIFT and not list(plans.DIR.glob("*.new")))
r = subprocess.run([sys.executable, "-c", "import sys; from desktop import command_line as c; c.read(sys.argv[1:])", "run", "--plan", str(WORK / "none.md")], capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONPATH": "."})
ok("a missing file is said plainly", r.returncode == 2 and "can't be used" in r.stdout + r.stderr, r.stdout + r.stderr)
ok("a normal start isn't touched", command_line.read(["--startup"]) is None and command_line.read([]) is None)

# ------------------------------------------------------------------ what the assistant knows about RioFlow
chat, talk = chats.load_chat(other), chats.new_chat(None, near, "swift", None, "chat")
ok("the overview is in both modes", about.OVERVIEW in prompts.system_prompt(chat) and about.OVERVIEW in prompts.system_prompt(talk) and about.OVERVIEW not in prompts.system_prompt(chat, True))
ok("and doesn't change by itself", prompts.system_prompt(talk) == prompts.system_prompt(talk))
ok("a topic", "run --plan" in about.tell(other, "plans")["about"] and about.tell(other, "Sky Wave")["topic"] == "sky_wave" and "topics" in about.tell(other))
ok("a word finds its topic", "Tailscale" in str(about.tell(other, "tailscale").get("about")) and "topics" in about.tell(other, "zzzz"))
now = json.dumps(about.tell(other)["now"])
ok("what is on now, without names or addresses", "Auto-approve" in now and not any(x in now for x in ("Nova", "example.com", "127.0.0.1")), now)
person = people.add("Ann", "a-long-password")
hers = chats.new_chat(None, near, "swift", None, "chat", owner=person["id"])
ok("someone else hears what they have", "admin" in about.tell(hers["id"], "plans")["about"] and "start_plan" not in {t["function"]["name"] for t in tools.schemas_for(hers["id"], False, "chat")} and not people.may("GET", "/api/plans/x") and not people.may("POST", "/api/plans"))
print(f"{bad} failed" if bad else "all good")
sys.exit(bool(bad))
