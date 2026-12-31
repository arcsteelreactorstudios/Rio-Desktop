"""The new screens at PC and phone size, with a made-up RioFlow home and made-up accounts."""
import json
import os
import sys
import threading
import time

H, KIND, O = sys.argv[1], sys.argv[2], sys.argv[3]
ph = KIND == "phone"
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["APPDATA"] = H + "/none"
os.environ["USERPROFILE"] = H + "/nohome"
sys.path.insert(0, ".")

import types

st = {}
keyring = types.ModuleType("keyring")                     # a made-up key store, never the real one
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__(n, v)
keyring.get_password = lambda s, n: st.get(n)
keyring.delete_password = lambda s, n: st.pop(n)
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

from desktop import chats, config, engine, learn, mail, mcp_http, phone, providers, server, skills, tasks, tools
from desktop.mcp import HUB
import uvicorn

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone._key = "P" * 43
config.update(introduction="done", mode="code", user_name="Zed", use_claude_desktop_mcp=False)

echo = H + "/echo.py"
with open(echo, "w") as f:
    f.write("import sys,json\n"
            "for l in sys.stdin:\n"
            " m=json.loads(l)\n"
            " if 'id' in m: print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':{'tools':[{'name':'hi'},{'name':'there'}]}}),flush=True)\n")
HUB.add("echo", sys.executable, [echo])
HUB.add("broken", "no-such-program", [])


def fake_sign(name, url, cancel, open_page=None):
    if name == "notion":
        raise RuntimeError("The service said no: not today")
    cancel.wait(20)
    raise RuntimeError("Sign-in cancelled.")


def fake_connect(service, address, password):
    if password != "good":
        raise ValueError("Gmail didn't accept this. Use an app password, not your normal password, and check the address.")
    config.update(mail=[{"address": address, "service": service}])


mcp_http.sign_in = fake_sign
mail.connect = fake_connect

W = H + "/work"
os.makedirs(W, exist_ok=True)
ch = chats.new_chat(W, "downloads", "Small-4B", None, "code")
cid = ch["id"]
with open(W + "/a.txt", "w") as f:
    f.write("old")
tools.run(tools.ToolContext(cid, W, lambda e: None), "Write", {"file_path": "a.txt", "content": "new"})


def call(i, name, args):
    return {"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


ch["title"] = "Goat website"
ch["messages"] = [
    {"role": "user", "content": "Look at my mail and fix a.txt for the violin concert"},
    {"role": "assistant", "content": "Done.", "tool_calls": [
        call("1", "Write", {"file_path": "a.txt", "content": "new"}),
        call("2", "mcp_use_tool", {"tool": "echo__hi", "arguments": {"q": "goats"}}),
        call("3", "email_search", {"query": "concert"}),
        call("4", "Skill", {"name": "knit"}), call("5", "schedule_task", {"title": "Goats"}), call("6", "save_skill", {"name": "report"})]},
    *[{"role": "tool", "tool_call_id": i, "name": "x", "content": "ok"} for i in "123456"],
    {"role": "user", "content": "x", "text": "Ended with code 0.\n\n12 goats counted", "from": {"id": "s1", "title": "python count.py", "kind": "command"}},
    {"role": "assistant", "content": "All counted."},
    {"role": "user", "content": "x", "text": "Count the goats", "from": {"id": "t1", "title": "Goat count", "kind": "task"}},
    {"role": "assistant", "content": "Still twelve."}]
chats.save_chat(ch)
skills.save("weekly-report", "For the weekly report about the goats", "1. Count")
engine.start_run = lambda cid, **k: None                  # "Run now" starts nothing here

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + KIND + ": " + name, "" if cond else extra, flush=True)


from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, env=REAL)
    c = b.new_context(viewport={"width": 390, "height": 800} if ph else {"width": 1440, "height": 900}, has_touch=ph, is_mobile=ph)
    g = c.new_page()
    g.set_default_timeout(6000)
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t=" + (phone._key if ph else server.TOKEN))
    g.wait_for_function("S.state && document.querySelector('#app')", timeout=20000)
    g.wait_for_timeout(700)

    def text():
        return g.inner_text("#modalCard")

    def shot(n):
        g.evaluate("document.querySelector('#toast').classList.add('hidden')"); g.screenshot(path=f"{O}/{KIND}_{n}.png")

    def wait(s, t=6000):
        try:
            g.wait_for_function("s=>document.body.innerText.includes(s)", arg=s, timeout=t)
            return True
        except Exception:
            return False

    def fits():
        return g.evaluate("(()=>{const m=$('.m-content');return m.scrollWidth<=m.clientWidth+1})()")

    def card(n):
        return g.locator(".card", has=g.locator(".nm", has_text=n)).first

    g.evaluate("openSettings('accounts')")
    ok("accounts listed", all(w in text() for w in ("Gmail", "Composio", "Notion", "HyperFrames")), text()[:300])
    shot("accounts")
    ok("accounts fit", fits())
    if ph:
        ok("phone can't connect these", card("Notion").locator("button").is_disabled())
    else:
        card("Notion").locator("button").click()
        ok("the reason is shown", wait("not today"))
        card("Composio").locator("button").click()
        ok("waiting is shown", wait("waiting for you in the browser"))
        shot("waiting")
        card("Composio").locator("button", has_text="Cancel").click()
        ok("cancel works", wait("Sign-in cancelled", 9000))
    card("Gmail").locator("button").click()
    shot("mail")
    f = g.locator("#modalCard input")
    f.nth(0).fill("zed@example.com")
    f.nth(1).fill("nope")
    g.locator(".m-foot .primary").click()
    ok("wrong password explained", wait("app password, not your normal"))
    f.nth(1).fill("good")
    g.locator(".m-foot .primary").click()
    ok("connected mail is shown", wait("zed@example.com"))
    g.wait_for_timeout(300)

    g.evaluate("openSettings('mcp')")
    ok("tools show their state", "not working" in text() and "2 tools" in text(), text()[:400])
    ok("tools fit", fits())
    shot("tools")
    card("echo").locator("button", has_text="Turn off").click()
    g.wait_for_timeout(700)
    ok("turn off", card("echo").locator("button", has_text="Turn on").count() == 1)
    card("echo").locator("button", has_text="Turn on").click()
    for _ in range(40):
        if "2 tools" in card("echo").inner_text():
            break
        g.wait_for_timeout(250)
    ok("turn on again", "2 tools" in card("echo").inner_text(), card("echo").inner_text())

    g.evaluate("closeModal();memoryModal()")
    g.wait_for_timeout(300)
    shot("memory")
    g.locator("#modalCard .check input").click()
    g.wait_for_timeout(400)
    ok("learning can be switched off", config.load()["learn"] is False)
    g.evaluate("closeModal()")
    learn._last[""] = {"count": 2, "at": time.time()}
    ok("note about new memories", wait("Remembered 2 new things"))

    g.evaluate(f"openChat('{cid}')")
    g.wait_for_timeout(700)
    s = g.evaluate("$('#transcript').textContent")
    ok("steps read well", "checked your email" in s and "read a skill" in s and "used echo" in s and "echo · hi" in s, s)
    shot("chat")
    g.evaluate("openPane('env')")
    g.wait_for_timeout(700)
    ok("details", wait("Project notes") and wait("a.txt"))
    shot("details")
    g.locator(".d-row", has_text="a.txt").locator("[title^=Undo]").click(force=True)
    g.locator("dialog.ask .primary").click()
    back = wait("back to how it was")
    with open(W + "/a.txt") as f:
        ok("undo from the panel", back and f.read() == "old")
    g.wait_for_timeout(300)
    ok("undo button goes away", g.locator(".d-row", has_text="a.txt").locator("[title^=Undo]").count() == 0)
    g.locator(".d-row", has_text="Project notes").click()
    g.locator("#modalCard textarea").fill("Run the goats")
    shot("notes")
    g.locator(".m-foot .primary").click()
    g.wait_for_timeout(400)
    with open(W + "/RIO.md") as f:
        ok("notes saved", "Run the goats" in f.read())
    ok("messages from tasks and commands", "Command ended: python count.py" in s and "Scheduled task “Goat count”" in s and "scheduled a task" in s and "saved a skill" in s, s)
    g.evaluate("$('#transcript').lastElementChild.scrollIntoView()")
    g.wait_for_timeout(300)
    shot("own_messages")

    g.evaluate("openSettings('mcp')")
    ok("own skills listed", "weekly-report" in text() and "For the weekly report" in text())
    card("weekly-report").scroll_into_view_if_needed()
    shot("skills")
    card("weekly-report").locator("button", has_text="Delete").click()
    g.locator("dialog.ask .danger").click()
    g.wait_for_timeout(700)
    ok("skill deleted", not skills.own() and "None yet" in text())
    g.evaluate("closeModal();closePane();showSide(true)")
    g.wait_for_timeout(300)
    g.click("#openMore"); g.click("#openTasks")
    ok("empty tasks explained", wait("Nothing planned yet"))
    g.locator(".m-foot .primary").click()
    f = g.locator("#modalCard")
    f.locator("input[type=text]").first.fill("Goat news")
    f.locator("textarea").fill("Look up goat news")
    f.locator("select").first.select_option("weekly")
    ok("only what fits the choice", f.locator(".check.day").first.is_visible() and not f.locator("input[type=date]").is_visible())
    f.locator("input[type=time]").fill("08:15")
    shot("task_form")
    ok("form fits", fits())
    g.locator(".m-foot .primary").click()
    ok("missing days are explained", wait("days must be a list"))
    f.locator(".check.day input").nth(0).check()
    f.locator(".check.day input").nth(3).check()
    g.locator(".m-foot .primary").click()
    ok("task added", wait("Every Mon, Thu at 08:15"), text())
    g.wait_for_timeout(300)
    ok("tasks fit", fits())
    shot("tasks")
    ok("count in the sidebar", g.inner_text("#taskCount") == "1")
    card("Goat news").locator("button", has_text="Run now").click()
    ok("its chat can be opened", wait("Open its chat"))
    card("Goat news").locator("button", has_text="Turn off").click()
    g.wait_for_timeout(600)
    ok("switched off", not tasks.load()[0]["on"] and "Turn on" in text())
    card("Goat news").locator("button", has_text="Edit").click()
    ok("edit shows what was set", f.locator("input[type=time]").input_value() == "08:15" and f.locator(".check.day input:checked").count() == 2)
    g.locator(".m-foot .btn").first.click()
    card("Goat news").locator("button", has_text="Delete").click()
    g.locator("dialog.ask .danger").click()
    g.wait_for_timeout(600)
    ok("task deleted", not tasks.load() and "Nothing planned yet" in text())
    g.evaluate("closeModal();closePane();showSide(true)")
    g.fill("#search", "violin")
    try:
        g.wait_for_selector(".chat-item .hit", timeout=4000)
    except Exception:
        pass
    ok("chat is found", g.locator(".chat-item .hit").count() == 1 and "violin concert" in g.inner_text(".chat-item .hit"))
    shot("search")
    ok("no page errors", not errs, errs)
    b.close()
HUB.close()
print("FAILED" if bad else "UI PASS", bad, flush=True)
os._exit(bool(bad))
