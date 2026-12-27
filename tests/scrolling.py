"""Reading further up while RioFlow writes: nothing may pull the page down again. With the wheel and with a finger."""
import os
import sys
import threading
import time

os.environ["RIO_HOME"] = sys.argv[1]
part = sys.argv[2]
sys.path.insert(0, ".")
import uvicorn
from playwright.sync_api import sync_playwright

from desktop import config, phone, providers, server

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
providers.context_window = lambda *a: 0
phone._key = "P" * 43
config.update(introduction="done", learn=False, mode="chat")
stop, pause = threading.Event(), threading.Event()
bad = 0


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    n = 0
    while not stop.is_set() and not cancel.is_set():
        if not pause.is_set():
            n += 1
            yield f"word{n} " + ("\n\n" if n % 12 == 0 else "")
        time.sleep(.02)
    return {"role": "assistant", "content": "The end."}


providers.stream_turn = fake
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
from desktop import chats

ch = chats.new_chat(sys.argv[1], p, "m", None, "chat")
ch["messages"] = [m for i in range(12) for m in ({"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": "A line of text.\n\n" * 6})]
chats.save_chat(ch)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{part}: {name}", "" if cond else extra, flush=True)


with sync_playwright() as pw:
    ph = part == "phone"
    b = pw.chromium.launch(channel="msedge", headless=True)
    c = b.new_context(viewport={"width": 390, "height": 800} if ph else {"width": 1300, "height": 800}, has_touch=ph, is_mobile=ph)
    g = c.new_page()
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t=" + (phone._key if ph else server.TOKEN))
    g.wait_for_function("S.state")
    g.evaluate(f"openChat('{ch['id']}')")
    g.wait_for_timeout(800)
    g.fill("#input", "write a lot")
    g.click("#sendBtn")
    try:
        g.wait_for_function("S.running && $('#transcript').innerText.includes('word60')", timeout=9000)
    except Exception:
        ok("started", False, [g.evaluate("[S.running, $('#transcript').innerText.slice(-200)]"), errs])
        os._exit(1)
    top = lambda: g.evaluate("$('#transcript').scrollTop")
    end = lambda: g.evaluate("toEnd($('#transcript'))")
    wait = lambda ms=700: g.wait_for_timeout(ms)
    ok("follows while you do nothing", end() < 30, end())
    cd = c.new_cdp_session(g)

    def up(px):
        if not ph:
            g.mouse.move(700, 350)
            return g.mouse.wheel(0, -px)
        T = lambda kind, y: cd.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": 200, "y": y}]})
        T("touchStart", 300)
        for d in range(5, px + 25, 5):                       # a slow finger, with words arriving all the time
            T("touchMove", 300 + d)
            g.wait_for_timeout(25)
        T("touchEnd", 0)

    was = top()
    up(40)
    wait(300)
    a = top()
    wait(1200)
    ok("a small scroll up stays where you put it", abs(top() - a) < 3 and a < was + 200 and end() > 40, [was, a, top(), end()])
    up(300)
    wait(300)
    a = top()
    wait(1200)
    ok("a bigger one too", abs(top() - a) < 3 and end() > 300, [a, top(), end()])
    g.evaluate("$('#transcript').append(el('div',{class:'needs'},'x'));scrollEnd()")
    ok("a question doesn't pull you down, the button says so", abs(top() - a) < 3 and g.inner_text("#jump").strip() == "RioFlow needs you", [a, top(), g.inner_text("#jump")])
    g.evaluate("$('#transcript .needs').remove();scrollEnd()")
    ok("the button to go down is there", g.inner_text("#jump").strip() == "Newest" and g.locator("#jump").is_visible())
    g.screenshot(path=sys.argv[3] + f"/scroll_{part}.png")
    g.click("#jump")
    wait()
    ok("it takes you to the end, and RioFlow follows again", end() < 30 and not g.locator("#jump").is_visible(), end())
    up(200)
    wait(300)
    pause.set()
    wait(300)
    if ph:
        g.evaluate("$('#transcript').scrollTo({top:$('#transcript').scrollHeight})")
    else:
        g.mouse.wheel(0, 5000)
    wait(300)
    pause.clear()
    wait(900)
    ok("scrolling back to the end by hand: follows again", end() < 30, end())
    if not ph:
        g.focus("#transcript") if g.evaluate("$('#transcript').tabIndex>=0") else None
        g.evaluate("$('#transcript').scrollTop -= 25")         # the scroll bar, or a key
        wait(900)
        ok("the scroll bar counts as well", end() > 40, end())
    up(200)
    wait(200)
    a = top()
    stop.set()
    g.wait_for_function("!S.running", timeout=8000)
    wait(3500)
    ok("the end of the reply doesn't move you either", end() > 0 or top() <= a + 3, [a, top(), end()])
    ok("no page errors", not errs, errs)
    b.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
