"""The Knowledge screen, on the PC and on the phone, and a chat that gets its name while it is open. The model and the website are made up."""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

H, PART, O = sys.argv[1:4]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
Path(H, "nohome").mkdir(exist_ok=True)

import uvicorn

from desktop import config, embedding, engine, knowledge, learn, phone, providers, server, site_reader

bad, plan = 0, []
FACTS = [("Mercury", "Venus"), ("Venus", "Earth"), ("Earth", "Moon"), ("Earth", "Mars"), ("Mars", "Phobos"), ("Mars", "Jupiter"), ("Jupiter", "Io"), ("Jupiter", "Europa"), ("Jupiter", "Ganymede"), ("Jupiter", "Saturn"), ("Saturn", "Titan"), ("Saturn", "Uranus"), ("Uranus", "Neptune"), ("Neptune", "Triton")]


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    last = messages[-1]["content"]
    yield "Titan. "
    if "Give this chat a name" in last:
        return {"role": "assistant", "content": "Planets and moons"}
    if system.startswith("You build a knowledge base"):
        time.sleep(.25)
        names = sorted({x for f in FACTS for x in f if x in last})
        return {"role": "assistant", "content": "USEFUL: yes\nNOTES:\n# What it says\n" + last.split("<text>")[1].split("</text>")[0] + "\nTHINGS:\n" + "\n".join(f"- {n} | body | {n} moves around in space." for n in names)
                + "\nLINKS:\n" + "\n".join(f"- {a} | is next to | {b}" for a, b in FACTS if a in names and b in names)}
    if plan:
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "Titan goes around Saturn."}


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.QUIET, learn.can_ask = .2, lambda chat: True
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
got_model = []
embedding.download = lambda: got_model.append(1)
config.update(introduction="done", mode="chat", user_name="Zed", learn=False, permission_mode="auto")
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Maker", ["seer"])["id"]
config.update(default_model={"provider": pid, "model": "seer"})
site_reader.PAUSE = 0


class Web(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        n = self.path.strip("/") or "0"
        fine = n.isdigit() and int(n) < len(FACTS)
        a, b = FACTS[int(n)] if fine else ("", "")
        body = (f"<title>{a} &lt;b&gt;</title><a href='/{int(n) + 1}'>next</a><main><h1>{a}</h1><p>{a} is next to {b}. " + f"The way from {a} to {b} is long, and nobody has walked it. " * 8 + "</p></main>").encode() if fine else b""
        self.send_response(200 if fine else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


web = ThreadingHTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{PART}: {name}", "" if cond else str(extra)[:900], flush=True)


def until(f, s=20):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        g.wait_for_timeout(100)
    return False


os.environ.update(REAL)
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True, env=REAL)
    small = PART == "phone"
    g = b.new_page(viewport={"width": 390, "height": 800} if small else {"width": 1280, "height": 860}, has_touch=small)
    g.set_default_timeout(8000)
    errors = []
    g.on("pageerror", lambda e: (errors.append(str(e)), print("page:", e, flush=True)))
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_selector("#input")
    g.wait_for_function("S.state")
    card = lambda: g.inner_text("#modalCard")
    g.evaluate("document.querySelector('#openKnowledge').click()")
    ok("it says how to begin", "Nothing here yet" in card())
    g.click("#modalCard button:text-is('New knowledge')")
    g.click("text=Start reading")
    ok("files or a website are needed", "Choose files or enter a website" in g.inner_text("#toast"))
    g.fill("#modalCard input[inputmode=url]", "nonsense")
    g.click("text=Start reading")
    ok("a wrong address leaves nothing behind", until(lambda: "isn't a web address" in g.inner_text("#toast")) and until(lambda: not knowledge.stacks()), g.inner_text("#toast"))
    g.fill("#modalCard input[type=text] >> nth=0", "Space")
    g.fill("#modalCard input[inputmode=url]", f"http://127.0.0.1:{web.server_port}")
    g.set_input_files("#modalCard input[type=file]", [{"name": "titan.txt", "mimeType": "text/plain", "buffer": b"Titan has lakes of methane near its north pole. Saturn is far from the Earth."}, {"name": "b.exe", "mimeType": "x/y", "buffer": b"MZ"}])
    g.screenshot(path=f"{O}/new-{PART}.png")
    g.click("text=Start reading")
    g.wait_for_selector("dialog.ask")
    ok("asks before it downloads the search model, with its size", "133 MB" in g.inner_text("dialog.ask") and not got_model, g.inner_text("dialog.ask"))
    ok("a file it can't read is said", until(lambda: "can't read .exe" in g.inner_text("#toast")), g.inner_text("#toast"))
    g.screenshot(path=f"{O}/reading-{PART}.png")
    g.click("dialog.ask .btn.primary")
    ok("then it does", until(lambda: got_model))
    ok("it shows how far it is", until(lambda: " of 14" in card() or " of 13" in card(), 8), card())
    ok("both are read", until(lambda: card().count("Ready") == 2, 40), card())
    g.click("summary:has-text('What it wrote down')")
    ok("its pages, with their names as text", "15 pages" in card() and "Mercury <b>" in card() and "Left out: 1 page" in card(), card())
    g.fill("#modalCard input[aria-label='Ask it something']", "Where are the lakes of methane?")
    g.press("#modalCard input[aria-label='Ask it something']", "Enter")
    ok("a question finds the place", until(lambda: "north pole" in card()), card())
    g.screenshot(path=f"{O}/stack-{PART}.png")
    g.click("#modalCard .card .k-link >> nth=0")
    ok("a page shows its notes and where it is from", until(lambda: "What it says" in card() and "titan.txt" in card()), card())
    g.click("#modalCard .m-foot >> text=Back")
    g.click("text=Show its graph")
    g.wait_for_selector(".k-graph")
    g.wait_for_timeout(300)
    where = g.evaluate("(() => { const d = graphPage.dots.find(d => d.name === 'Jupiter'), r = document.querySelector('.k-graph').getBoundingClientRect(); return [r.left + d.at[0], r.top + d.at[1], graphPage.dots.every(d => d.at[0] > 0 && d.at[0] < r.width && d.at[1] > 0 && d.at[1] < r.height), graphPage.dots.length]; })()")
    ok("all things are in the picture", where[2] and where[3] == 15, where)
    g.mouse.click(where[0], where[1])
    ok("a press on one tells about it", until(lambda: "Jupiter moves around in space" in card() and "Jupiter — is next to — Saturn" in card()), card())
    g.wait_for_timeout(200)
    g.screenshot(path=f"{O}/graph-{PART}.png")
    g.select_option("#modalCard select", label="Titan")
    ok("or by its name", until(lambda: "Titan moves around" in card()))
    g.mouse.move(where[0], where[1])
    g.mouse.wheel(0, -300)
    ok("nothing is wider than the window", g.evaluate("document.querySelector('#modalCard').scrollWidth <= innerWidth && [...document.querySelectorAll('#modalCard .m-foot button')].every(b => b.getBoundingClientRect().right <= innerWidth)"))
    g.evaluate("closeModal()")

    plan.append(("search_knowledge", {"question": "What goes around Saturn?"}))
    g.fill("#input", "tell me which moon goes around saturn please")
    g.press("#input", "Enter")
    ok("a chat uses it", until(lambda: "ooked in the knowledge" in g.inner_text("#transcript")), g.inner_text("#transcript"))
    ok("and gets its name while it is open", until(lambda: g.inner_text("#chatTitle") == "Planets and moons", 25), g.inner_text("#chatTitle"))
    ok("also in the list", until(lambda: "Planets and moons" in g.evaluate("document.querySelector('#chatList').textContent")))
    g.screenshot(path=f"{O}/chat-{PART}.png")

    g.evaluate("document.querySelector('#openKnowledge').click()")
    ok("the list says what is in it", "15 pages, 15 things" in card(), card())
    g.click("#modalCard button:text-is('Open')")
    g.click("[aria-label='Remove titan.txt']")
    g.click("dialog.ask .btn.danger")
    ok("one source can be removed", until(lambda: len(knowledge.stacks()[0]["sources"]) == 1) and until(lambda: "titan.txt" not in card()), card())
    g.click("#modalCard .m-foot >> text=Delete")
    g.click("dialog.ask .btn.danger")
    ok("deleted", until(lambda: not knowledge.stacks()))
    ok("no errors on the page", not errors, errors)
    b.close()
print(f"{bad} failed" if bad else "all good", flush=True)
os._exit(bool(bad))
