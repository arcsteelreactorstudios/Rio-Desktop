"""The agents screen: chats in every state, helpers and planned tasks; stopping, answering, going back. Made-up model."""
import json
import os
import sys
import threading
import time

os.environ["RIO_HOME"] = H = sys.argv[1]
part, O = sys.argv[2:4]
sys.path.insert(0, ".")
import uvicorn
from playwright.sync_api import sync_playwright

from desktop import chats, config, engine, phone, providers, server, tasks

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
providers.context_window = lambda *a: 0
phone._key = "P" * 43
config.update(introduction="done", learn=False, mode="code", permission_mode="ask", user_name="Zed")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{part}: {name}", "" if cond else str(extra)[:900], flush=True)


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{time.time_ns()}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    asked = next(m["content"] for m in messages if m["role"] == "user")
    after = messages[-1]["role"] == "tool"
    if "WRITE" in asked:
        if not after:
            return call("TodoWrite", todos=[{"content": f"s{i}", "status": "completed" if i < 2 else "pending"} for i in range(5)])
        while not cancel.is_set():
            yield "word "
            time.sleep(.05)
        raise providers.Cancelled()
    if "APPROVE" in asked and not after:
        return call("Bash", command="echo hi", description="Say hi")
    if "ASK" in asked and not after:
        return call("AskUserQuestion", questions=[{"question": "Red or blue?", "header": "Colour", "options": [
            {"label": "Red", "description": "r"}, {"label": "Blue", "description": "b"}]}])
    if "FAIL" in asked:
        raise RuntimeError("The model server is gone")
    yield "Ready."
    return {"role": "assistant", "content": "Ready."}


providers.stream_turn = fake
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]


def chat(title, text="", mode="code", **more):
    c = chats.new_chat(H, p, "m", None, mode)
    c.update(title=title, **more)
    if not text:
        c["messages"] = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]
    chats.save_chat(c)
    if text:
        engine.start_run(c["id"], text)
    return c


writer = chat("Build a shop", "WRITE")
approve = chat("Tidy <img src=x onerror=window.HACKED=1> files", "APPROVE")
question = chat("Pick a colour", "ASK")
failed = chat("Broken one", "FAIL")
done = chat("All done", "hello", mode="chat")
helper = chat("Helper: Read the docs", "WRITE", helper_of=writer["id"])
sleeper = chat("Checks later")
tasks.wake_me(chats.load_chat(sleeper["id"]), 30, "look again")
old = chat("Very old")
left = chat("Left halfway")
c = chats.load_chat(left["id"])
c["messages"] = [{"role": "user", "content": "x"}]
chats.save_chat(c)
f = config.CHATS / f"{old['id']}.json"
c = json.loads(f.read_text(encoding="utf-8"))
c["updated"] = time.time() - 9 * 86400
f.write_text(json.dumps(c), encoding="utf-8")
tasks.put({"title": "Morning news", "prompt": "news", "repeat": "daily", "time": "08:00", "mode": "chat", "provider": p, "model": "m"})
time.sleep(2)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]
states = {a["title"][:12]: a["state"] for a in engine.overview()}
ok("each chat in the right state", states == {
    "Build a shop": "working", "Tidy <img sr": "needs", "Pick a colou": "needs", "Broken one": "stopped", "All done": "done",
    "Helper: Read": "working", "Checks later": "done", "Very old": "idle", "Left halfway": "stopped"}, states)

with sync_playwright() as pw:
    ph = part == "phone"
    b = pw.chromium.launch(channel="msedge", headless=True)
    g = b.new_context(viewport={"width": 390, "height": 800} if ph else {"width": 1300, "height": 900}, has_touch=ph, is_mobile=ph).new_page()
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t=" + (phone._key if ph else server.TOKEN))
    g.wait_for_function("S.state")
    g.wait_for_timeout(600)

    def side():
        if ph and "side-hidden" in g.get_attribute("#app", "class"):
            g.click("#expandSide")

    side()
    ok("the list says how many need you", g.inner_text("#agentCount") == "2 need you", g.inner_text("#agentCount"))
    g.evaluate(f"openChat('{done['id']}')")
    g.wait_for_timeout(600)
    g.fill("#input", "half a thought")
    side()
    g.click("#openAgents")
    g.wait_for_selector(".agent.is-working")
    g.wait_for_timeout(300)
    text = g.inner_text("#agents")
    order = [g.locator("#agents h2").nth(i).inner_text().split("\n")[0] for i in range(g.locator("#agents h2").count())]
    ok("in order of what matters", order == ["Needs you", "Working", "Waiting for something", "Stopped early", "Finished in the last day", "Scheduled"], order)
    for want in ("2 need you · 2 working · 1 waiting", "Say hi", "It has a question for you", "Writing its reply", "2 of 5", "for “Build a shop”",
                 "The model server is gone", "It didn't get to finish its reply", "Goes on by itself", "Morning news"):
        ok(f"shows “{want}”", want in text, text)
    ok("a chat from last week isn't in the way", "Very old" not in text)
    ok("titles can't run code", g.evaluate("window.HACKED") is None and "<img src=x" in text)
    ok("fits the screen", g.evaluate("$('#agents').scrollWidth <= $('#agents').clientWidth && document.documentElement.scrollWidth <= innerWidth"))
    ok("the cards that need you look like the others", g.evaluate("(q => q('is-needs') === q('is-working'))(c => $(`.agent.${c}`).clientWidth + getComputedStyle($(`.agent.${c}`)).display)"))
    ok("nothing of the chat is left on top", not g.locator("#composer").is_visible() and not g.locator("#chatTitle").is_visible())
    t1 = g.locator(".agent.is-working .since").first.inner_text()
    g.wait_for_timeout(2300)
    ok("the time goes on", g.locator(".agent.is-working .since").first.inner_text() != t1, t1)
    g.screenshot(path=f"{O}/agents_{part}.png")

    g.locator(".agent.is-working", has_text="Read the docs").get_by_role("button", name="Stop").click()
    g.wait_for_function("!$$('#agents .agent.is-working').some(a => a.innerText.includes('Read the docs'))", timeout=6000)
    ok("Stop stops only that one", not engine.is_active(helper["id"]) and engine.is_active(writer["id"]))
    run = engine.RUNS[question["id"]]
    run.resolve(next(iter(run.approvals)), "answer", [["Red"]])
    g.wait_for_function("$$('#agents .agent.is-needs').length === 1", timeout=6000)
    ok("an answer given elsewhere moves it by itself", "Pick a colour" not in g.locator(".agent.is-needs").first.inner_text())
    ok("the screen stayed open", g.locator("#agents").is_visible())
    if ph:
        g.evaluate("rioBack()")
    else:
        g.click("#agents [data-key=back]")
    g.wait_for_function(f"S.chat?.id === '{done['id']}'")
    ok("Back returns to the chat, with what you were typing", not g.locator("#agents").is_visible() and g.input_value("#input") == "half a thought", g.input_value("#input"))
    side()
    g.click("#openAgents")
    g.locator(".agent.is-needs").get_by_role("button", name="Answer").click()
    g.wait_for_selector("#transcript .approval")
    ok("Answer opens the chat at its question", g.evaluate("S.chat.id") == approve["id"] and not g.locator("#agents").is_visible())
    side()
    g.click("#openAgents")
    side()
    g.click("#newChat")
    ok("New chat leaves the screen", g.locator("#home").is_visible() and not g.locator("#agents").is_visible())
    ok("no page errors", not errs, errs)
    b.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
