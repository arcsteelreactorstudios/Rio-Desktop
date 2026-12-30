"""The Plans screen, on the PC and on the phone: a new plan, its graph, changing a task, starting, a question, the report. The model is made up."""
import json
import os
import sys
import threading
import time
import types
from pathlib import Path

H, PART, O = sys.argv[1:4]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
Path(H, "nohome").mkdir(exist_ok=True)
Path(H, "work").mkdir()
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import uvicorn

from desktop import config, learn, phone, plans, providers, server

bad, go, asked = 0, threading.Event(), []
T = lambda i, title, needs=(): {"id": i, "title": title, "work": f"Do the work of {title} <b>x</b>", "done_when": "It works", "needs": list(needs), "files": [i]}
TASKS = [T("t1", "Set up the project"), T("t2", "Make the page", ["t1"]), T("t3", "Make the server", ["t1"]), T("t4", "Check everything", ["t2", "t3"])]


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    yield "x"
    if "You turn a plan document" in system:
        return {"role": "assistant", "content": json.dumps({"goal": "A little shop on this PC", "tasks": TASKS})}
    if "Decide what happens now" in system:
        return {"role": "assistant", "content": json.dumps({"action": "ask", "question": "Which colour should the page have?"})}
    if system.startswith("You are the coordinator"):
        return {"role": "assistant", "content": "**The shop works.**"}
    first = next(m for m in messages if "<plan_task" in str(m.get("content")))["content"]
    if any(m.get("tool_calls") for m in messages):
        return {"role": "assistant", "content": "Done."}
    while not go.wait(.05):
        if cancel.is_set():
            raise providers.Cancelled()
    stuck = "Make the page" in first.split("Your task: ")[1][:20] and "The user says" not in first
    asked.append(first)
    args = {"done": not stuck, "summary": "I don't know the colour" if stuck else "Made it", "checks": [] if stuck else [{"what": "opens", "passed": True}]}
    return {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "task_result", "arguments": json.dumps(args)}}]}


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:700], flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        g.wait_for_timeout(80)
    return False


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.can_ask = lambda chat: False
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
pid = config.add_provider("custom", "https://models.example.com/v1", "", "Maker", ["strong", "cheap"])["id"]
config.update(introduction="done", mode="code", user_name="Zed", learn=False, permission_mode="auto", default_cwd=str(Path(H, "work")), default_model={"provider": pid, "model": "strong"},
              helper_model={"provider": pid, "model": "cheap"})
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True, env=REAL)
    small = PART == "phone"
    g = b.new_context(viewport={"width": 390, "height": 800} if small else {"width": 1280, "height": 850}, has_touch=small, is_mobile=small).new_page()
    errors = []
    g.on("pageerror", lambda e: errors.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_function("S.state")
    shot = lambda n: g.screenshot(path=f"{O}/plans_{PART}_{n}.png")
    fits = lambda: g.evaluate("(() => { const c = document.querySelector('.modal .m-content'); return c.scrollWidth <= c.clientWidth + 1; })()") and (not small or g.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    g.evaluate("document.querySelector('#openPlans').click()")
    g.locator("button:text-is('New plan')").click()
    g.locator("button:text-is('Make the tasks')").click()
    ok("an empty plan isn't sent", not plans.every())
    g.locator("input[type=file][accept*='.md']").set_input_files({"name": "plan.md", "mimeType": "text/markdown", "buffer": "# My shop\nA page and a server.".encode()})
    ok("a file fills the plan", until(lambda: g.locator(".modal textarea").input_value().startswith("# My shop")))
    ok("both models are chosen", g.evaluate("[...document.querySelectorAll('.modal .m-content select')].map(s => s.value.split('\\n')[1])") == ["strong", "cheap"])
    ok("the form fits", fits()); shot("new")
    g.locator("button:text-is('Make the tasks')").click()
    ok("the tasks and their graph", until(lambda: g.locator(".p-task").count() == 4) and g.locator(".p-graph circle").count() == 4 and g.locator(".p-graph path").count() == 4)
    ok("text from the model stays text", g.locator(".p-task b:text-is('x')").count() == 0)
    g.locator(".p-graph g[role=button]").nth(1).click()
    ok("a dot opens its task", g.locator("details[data-task=t2]").evaluate("d => d.open"))
    ok("it fits", fits()); shot("review")
    g.locator("details[data-task=t2] button:text-is('Change')").click()
    g.locator(".modal textarea").first.fill("Make the page, with big buttons")
    g.locator("button:text-is('Save')").click()
    ok("a task is changed", until(lambda: g.locator(".p-task").count() == 4) and plans.every()[0]["tasks"][1]["work"] == "Make the page, with big buttons")
    g.locator(".modal button:text-is('Start')").click()
    ok("it works on the first task", until(lambda: g.locator(".p-task.is-running").count() == 1) and g.locator("button:text-is('Pause')").count() == 1)
    until(lambda: g.evaluate("S.state.chats.some(c => c.helper_of)")); g.locator("details[data-task=t1] summary").click()
    ok("the worker's chat can be opened", until(lambda: g.locator("details[data-task=t1] button:text-is(\"Open the worker's chat\")").count() == 1))
    g.locator("details[data-task=t1] button:text-is(\"Open the worker's chat\")").click()
    ok("and shows what it was given", until(lambda: "Task of a plan: Set up the project" in g.locator("#transcript").inner_text()))
    print("page width", g.evaluate("[document.documentElement.scrollWidth, innerWidth]"))
    go.set()
    ok("a cleared worker leads back to its plan", until(lambda: g.locator(".modal .p-task").count() == 4))
    ok("the sidebar says it needs you", until(lambda: "needs you" in (g.locator("#planCount").text_content() or "")))
    ok("the line above says the same", until(lambda: "Needs you" in g.locator(".modal [role=status]").first.inner_text()))
    ok("the question is there", until(lambda: g.locator(".p-ask:has-text('Which colour')").count() == 1)); shot("question")
    box = g.locator(".modal textarea[aria-label='Your answer']"); box.fill("Gr"); g.evaluate("refreshState()"); g.wait_for_timeout(1500); box.press_sequentially("een")
    ok("an answer isn't lost while the page is drawn again", box.input_value() == "Green", box.input_value())
    g.locator("button:text-is('Continue')").click()
    ok("the report", until(lambda: g.locator(".modal .md strong:text-is('The shop works.')").count() == 1) and g.locator(".p-task.is-done").count() == 4, plans.every()[0]["state"])
    ok("the answer reached the worker", any("The user says: Green" in a for a in asked)); ok("it still fits", fits()); shot("done")
    g.locator("button:text-is('Delete')").click(); g.locator("dialog.ask button:text-is('Delete')").click()
    ok("deleted", until(lambda: not plans.every()) and until(lambda: g.locator("text=No plans yet").count() == 1))
    ok("no errors on the page", not errors, errors)
    b.close()
print(f"{bad} failed" if bad else "all good")
sys.exit(bool(bad))
