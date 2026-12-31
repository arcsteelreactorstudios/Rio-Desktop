"""A 3D diagram on the page: drawn by the real three.js in its sealed frame (needs the internet, says so without it)."""
import os
import sys
import threading
import time

H, O = sys.argv[1:3]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
import json

import uvicorn

from desktop import artifacts, chats, config, phone, providers, server

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
config.update(introduction="done", mode="code", user_name="Zed", learn=False)
ch = chats.new_chat(H, "downloads", "Small-4B", None, "code")
art = artifacts.show_3d(ch["id"], "A small network", [
    {"id": "in", "shape": "sphere", "position": [-4, 0, 0], "size": [.6, .6, .6], "repeat": 4, "spacing": [0, 1.2, 0], "color": "blue", "label": "Input", "animate": "pulse"},
    {"id": "mid", "shape": "sphere", "position": [0, 0, 0], "size": [.6, .6, .6], "repeat": 6, "spacing": [0, 1, 0], "color": "teal", "label": "Hidden </script>"},
    {"id": "out", "shape": "box", "position": [4, 0, 0], "color": "orange", "label": "Output", "animate": "spin"}],
    [{"from": "in", "to": "mid", "all_copies": True}, {"from": "mid", "to": "out", "flow": True, "label": "result"}])
wave = artifacts.show_3d(ch["id"], "A wave", None, None, {"z": "sin(x)*cos(y+t)", "range": 5})
calls = [{"id": f"a{i}", "type": "function", "function": {"name": "show_3d", "arguments": json.dumps({"title": a["title"]})}} for i, a in enumerate((art, wave))]
ch["title"], ch["messages"] = "3D", [{"role": "user", "content": "Show me"}, {"role": "assistant", "content": "Look:", "tool_calls": calls},
                                    *({"role": "tool", "tool_call_id": f"a{i}", "name": "show_3d", "content": json.dumps(a)} for i, a in enumerate((art, wave))), {"role": "assistant", "content": "There."}]
chats.save_chat(ch)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port, bad = srv.servers[0].sockets[0].getsockname()[1], 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, env=REAL)
    g = b.new_page(viewport={"width": 1280, "height": 900})
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_function("S.state")
    g.evaluate("id => openChat(id)", ch["id"])
    g.wait_for_selector("iframe")
    end = time.time() + 25
    while time.time() < end and sum(bool(f.query_selector("canvas")) for f in g.frames[1:]) < 2:
        g.wait_for_timeout(200)
    drawn = [f for f in g.frames[1:] if f.query_selector("canvas")]
    ok("both are drawn", len(drawn) == 2, [f.evaluate("document.body.innerText.slice(0, 200)") for f in g.frames[1:]])
    names, first = "", g.query_selector("iframe")               # a browser draws a diagram only while it is in view
    end = time.time() + 20
    while time.time() < end and "Hidden </script>" not in names:
        first.scroll_into_view_if_needed()
        g.wait_for_timeout(200)
        names = first.content_frame().evaluate("[...document.querySelectorAll('.lbl')].map(l => l.textContent).join('|')")
    ok("the names are there, and stay text", "Hidden </script>" in names, names)
    ok("no errors", not errs, errs)
    for i, el in enumerate(g.query_selector_all("iframe")):
        el.scroll_into_view_if_needed(); g.wait_for_timeout(300); el.screenshot(path=f"{O}/scene{i}.png")
    b.close()
os._exit(bool(bad))
