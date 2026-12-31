"""Rewind to a message (chat, files or both) and Deep research, with a made-up model, made-up web pages and a drawn screenshot."""
import base64
import io
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

H, O = Path(sys.argv[1]), sys.argv[2]
REAL = dict(os.environ)
os.environ.update(RIO_HOME=str(H / "rio"), USERPROFILE=str(H), APPDATA=str(H / "roaming"))
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

import agent.tools as base
from desktop import chats, config, engine, hands, learn, people, providers, research, server, tools, undo
from desktop.mcp import HUB

HUB.start_all = lambda: None
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
W = H / "work"; W.mkdir()
config.save_downloads([{"id": "Small-4B", "state": "ready", "context": 262144, "most": 262144}])
config.update(introduction="done", learn=False, permission_mode="auto", mode="code", default_cwd=str(W), use_claude_desktop_mcp=False)
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:600], flush=True)


def until(cond, limit=20):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(.05)
    return False


sent, plan = [], []


def fake(provider, model, system, messages, tools_, cancel, effort):
    sent.append(json.loads(json.dumps(messages)))
    step = plan.pop(0) if plan else "fine"
    if isinstance(step, str):
        yield step
        return {"role": "assistant", "content": step}
    return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}{len(sent)}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(step)]}
    yield


providers.stream_turn = fake
providers.context_window = lambda *a: 0
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
cid = c.post("/api/chats", json={"cwd": str(W)}).json()["id"]


def talk(text, *steps, chat=cid, **more):
    plan[:] = steps
    r = c.post(f"/api/chats/{chat}/send", json={"text": text, **more})
    assert r.status_code == 200, r.text
    assert until(lambda: not engine.is_active(chat))
    return [m for m in chats.load_chat(chat)["messages"] if m["role"] == "user" and not m.get("from")][-1]["ts"]


A, B = W / "a.txt", W / "b.txt"
put = lambda f, t: ("Write", {"file_path": str(f), "content": t})
A.write_text("mine")
t1 = talk("first", [("TodoWrite", {"todos": [{"content": "one", "status": "pending"}]}), put(A, "v1")], "ok1")
t2 = talk("second", [("TodoWrite", {"todos": [{"content": "two", "status": "pending"}]}), put(A, "v2"), put(B, "new")], [put(A, "v3")], "ok2")
t3 = talk("third", [("Edit", {"file_path": str(A), "old_string": "v3", "new_string": "v4"})], "ok3")
go = lambda ts, what, chat=cid: c.post(f"/api/chats/{chat}/rewind", json={"ts": ts, "what": what})
said = lambda: [m["content"].split("\n")[0] for m in chats.load_chat(cid)["messages"] if m["role"] == "user"]
look = c.get(f"/api/chats/{cid}/rewind", params={"ts": t2}).json()
ok("shows what would change", look["text"] == "second" and {(Path(f["path"]).name, f["deletes"], f["changed"]) for f in look["files"]} == {("a.txt", False, False), ("b.txt", True, False)}, look)
B.write_text("the user's own words")
ok("warns about your own changes", [f["changed"] for f in c.get(f"/api/chats/{cid}/rewind", params={"ts": t2}).json()["files"] if f["deletes"]] == [True])
r = go(t2, "code").json()
ok("code only: files as they were before that message", r == {"files": 2, "failed": []} and A.read_text() == "v1" and not B.exists() and said() == ["first", "second", "third"], r)
ok("what was there is kept as a copy", any(f.read_text() == "the user's own words" for f in (undo.DIR / cid).glob("undone-*b.txt")))
t4 = talk("fourth", [put(A, "v5")], "ok4")
ok("the model hears that files went back, once", "<files_changed>" in sent[-1][-1 - 2]["content"] and "reverted" not in chats.load_chat(cid), sent[-1][-3:])
r = go(t4, "chat").json()
ok("conversation only: files stay", said() == ["first", "second", "third"] and A.read_text() == "v5")
learn.FILE.write_text(json.dumps({cid: 99, "other": 5}))
r = go(t2, "both").json()
ch = chats.load_chat(cid)
ok("both: chat and files", said() == ["first"] and A.read_text() == "v1" and ch["todos"][0]["content"] == "one" and ch["messages"][-1]["content"] == "ok1", (r, A.read_text()))
ok("learning goes on from there", json.loads(learn.FILE.read_text()) == {cid: len(ch["messages"]), "other": 5})
talk("again", "sure")
ok("the chat goes on, without what was taken back", [m["content"].split("\n")[0] for m in sent[-1] if m["role"] == "user"] == ["first", "again"])
r = go(t1, "both")
ok("back to the very start", said() == [] and A.read_text() == "mine" and undo.steps(cid) == {} and c.get(f"/api/chats/{cid}").status_code == 200)
ok("a message that isn't there", go(t2, "both").status_code == 404 and go(1, "nonsense").status_code == 400 and c.post(f"/api/chats/{cid}/rewind", json={"what": "both"}).status_code == 400)
keep = undo.MOST; undo.MOST = 3
t5 = talk("many", [put(A, f"n{i}") for i in range(6)], "done")
f = c.get(f"/api/chats/{cid}/rewind", params={"ts": t5}).json()["files"][0]
ok("too many changes to keep them all: it says so", f["partly"] is True, f)
undo.MOST = keep
hold = threading.Event()


def slow(*a):
    yield "still "
    hold.wait(10)
    return {"role": "assistant", "content": "still here"}


providers.stream_turn = slow
c.post(f"/api/chats/{cid}/send", json={"text": "wait"}); until(lambda: engine.is_active(cid))
ok("not while RioFlow works", go(t5, "both").status_code == 409 and A.read_text() == "n5")
hold.set(); until(lambda: not engine.is_active(cid)); providers.stream_turn = fake
hc = chats.new_chat(str(W), "downloads", "Small-4B"); hc["helper_of"] = cid; chats.save_chat(hc)
t6 = talk("helpers", "ok")
tools.run(tools.ToolContext(hc["id"], str(W), print), "Write", {"file_path": str(B), "content": "by a helper"})
go(t6, "code")
ok("what its background helpers changed goes back too", not B.exists())

# ---- deep research
SITE = "Harbour Lantern Bakery. Slow bread, baked before sunrise. Our sourdough rests for thirty six hours in stone bowls. Order a loaf by noon and collect it the next morning at the old pier."
PAGES = {"/": f"<title>Harbour Lantern Bakery</title><header>Harbour Lantern Bakery</header><p>{SITE}</p><footer>Bread Visits Stories</footer>",
         "/other": "<title>Bread news</title><p>" + "Many bakeries sell bread and cakes in the city centre today. " * 12 + "</p>",
         "/fact": '<title>Bridge facts</title><meta property="article:published_time" content="2026-03-04T10:00:00Z"><nav>Menu</nav><p>' + "Filler about ships and weather at sea. " * 200 + "The Marlow bridge is exactly 412 metres long and opened in 1931. " + "More filler about boats. " * 200 + "</p>",
         "/js": "<title>App</title><div id=x></div><script>x.textContent='Drawn by a script: the Marlow bridge carries two rail tracks. '.repeat(12)</script>"}


class Web(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        page = PAGES.get(self.path)
        self.send_response(200 if page else 404); self.send_header("content-type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write((page or "none").encode())


web = ThreadingHTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{web.server_port}"
asked = []
browse = research._browse


def real_edge(*a, **k):                                     # Edge doesn't start with the made-up home folder
    made_up = {k: os.environ[k] for k in ("USERPROFILE", "APPDATA")}
    os.environ.update({k: REAL[k] for k in made_up})
    try:
        return browse(*a, **k)
    finally:
        os.environ.update(made_up)


research._browse = real_edge


def search(q, n=5):
    asked.append(q)
    names = ["/other", "/"] if re.search("bak|bread|sourdough|lantern", q, re.I) else ["/fact", "/js", "/gone"]
    return {"query": q, "results": [{"title": p, "url": (U.replace("127.0.0.1", "localhost") if p == "/gone" else U) + p, "snippet": ""} for p in names]}


base.web_search = search
d = research.deep_search("How long is the Marlow bridge?", ["marlow bridge length", "marlow bridge metres", "marlow bridge rail"])
fact = next((p for p in d["pages"] if p["url"].endswith("/fact")), {"passages": []})
ok("finds the fitting part of a long page, with its date", "412 metres" in " ".join(fact["passages"]) and fact.get("date") == "2026-03-04", d)
ok("reads a page that only a browser shows", any("two rail tracks" in " ".join(p["passages"]) for p in d["pages"]), [p["url"] for p in d["pages"]])
ok("says what it couldn't read", [u.rsplit("/", 1)[1] for u in d["could_not_read"]] == ["gone"], d["could_not_read"])
ok("fits in one tool answer", len(json.dumps(d)) < hands.MAX_OUT)

im = Image.new("RGB", (1100, 560), "white"); dr = ImageDraw.Draw(im)
font = lambda n: ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", n)
dr.text((40, 30), "Harbour Lantern Bakery", fill="black", font=font(54))
for i, line in enumerate(["Slow bread, baked before sunrise.", "Our sourdough rests for thirty six hours in stone bowls.", "Order a loaf by noon and collect it the next morning", "account someone@example.com 07700 900123"]):
    dr.text((40, 150 + i * 60), line, fill="#222", font=font(26))
buf = io.BytesIO(); im.save(buf, "PNG")
shot = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
rc = c.post("/api/chats", json={"mode": "chat"}).json()["id"]
ok("a model that can't see refuses a picture without Research", c.post(f"/api/chats/{rc}/send", json={"text": "x", "attachments": [{"name": "s", "image": shot}]}).status_code == 400)
asked.clear()
ts = talk("which site is this?", [("find_website", {})], "It is the bakery", chat=rc, research=True, attachments=[{"name": "s.png", "image": shot}])
msgs = chats.load_chat(rc)["messages"]
res = next(m["content"] for m in msgs if m["role"] == "tool")
ok("finds the site from the screenshot", '"found": true' in res and res.index(U + '"' if U + '"' in res else U + "/") < res.index("same_text"), res)
ok("private details aren't searched for", asked and not any("example.com" in q or "07700" in q for q in asked), asked)
ok("the model is told to research, for this message only", "<deep_research>" in msgs[0]["content"] and "<deep_research>" not in (talk("thanks", chat=rc) and chats.load_chat(rc)["messages"][-2]["content"]))
ok("its tools are there in both modes", all({"deep_search", "find_website", "look_at_page"} <= {t["function"]["name"] for t in tools.schemas_for(rc, mode=m)} for m in ("chat", "code")))
who = people.add("Ana", "apple-pie-1")["id"]
hers = tools.ToolContext(chats.new_chat(str(W), "downloads", "Small-4B", mode="chat", owner=who)["id"], str(W), print)
ok("other people's accounts can't reach this PC with it", "INSIDE" not in (x := tools.run(hers, "deep_search", {"question": "marlow bridge", "queries": ["marlow bridge"]})[0]) and "412" not in x
   and tools.run(hers, "look_at_page", {"url": U})[1] and tools.run(hers, "find_website", {"file_path": str(A)})[1], x)
sees = providers.sees; providers.sees = lambda p: True
out, err = tools.run(tools.ToolContext(rc, str(W), print), "look_at_page", {"url": U + "/"})
ok("a model that can see gets the page's picture", not err and out.startswith('{"picture"') and (config.IMAGES / json.loads(out)["picture"]).stat().st_size > 3000, out)
providers.sees = sees

# ---- on the screen
import uvicorn
from playwright.sync_api import sync_playwright

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start()
until(lambda: srv.started)
url = f"http://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}/#t={server.TOKEN}"
with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True, env=REAL)
    for part, size in (("pc", {"viewport": {"width": 1300, "height": 850}}), ("phone", {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True})):
        A.write_text("mine")
        sc = c.post("/api/chats", json={"cwd": str(W)}).json()["id"]
        talk("make it", [put(A, "one")], "made", chat=sc); talk("change it please", [put(A, "two"), put(B, "x")], "changed", chat=sc)
        g = br.new_context(**size).new_page(); g.set_default_timeout(9000); errs = []
        g.on("pageerror", lambda e: errs.append(str(e)))
        wait = lambda cond, limit=12: any(cond() or g.wait_for_timeout(100) for _ in range(limit * 10))
        g.goto(url); g.wait_for_function("S.state"); g.evaluate(f"openChat('{sc}')")
        g.locator(".msg-user", has_text="change it").wait_for()
        if part == "pc":
            g.locator(".msg-user", has_text="change it").hover()
        g.locator(".msg-user", has_text="change it").locator(".rewind-msg").click()
        d = g.locator("dialog.ask"); d.wait_for()
        ok(f"{part}: the three choices", d.locator("option").all_inner_texts() == ["Code and conversation", "Conversation only", "Code only"] and "a.txt" in d.inner_text() and "change it please" in d.inner_text(), d.inner_text())
        g.wait_for_timeout(250); g.screenshot(path=O + f"/rewind-{part}.png")
        ok(f"{part}: it fits", g.evaluate("(()=>{const r=$('dialog.ask').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight})()"))
        d.locator("button", has_text="Cancel").click()
        ok(f"{part}: Cancel changes nothing", A.read_text() == "two" and B.exists())
        g.locator(".msg-user", has_text="change it").locator(".rewind-msg").click(force=True)
        g.locator("dialog.ask button", has_text="Rewind").click()
        ok(f"{part}: goes back, and the message is in the box again", wait(lambda: g.locator(".msg-user").count() == 1 and g.input_value("#input") == "change it please") and A.read_text() == "one" and not B.exists(), g.input_value("#input"))
        g.fill("#input", ""); g.locator("#researchBtn").click()
        ok(f"{part}: the Research button", "find out" in g.get_attribute("#input", "placeholder") and g.get_attribute("#researchBtn", "aria-pressed") == "true")
        g.evaluate("refreshState()"); g.wait_for_timeout(400)
        ok(f"{part}: its hint stays", "find out" in g.get_attribute("#input", "placeholder"))
        ok(f"{part}: the message row fits", g.evaluate("(()=>{const r=$('.composer-row');return r.scrollWidth<=r.clientWidth+1})()"))
        g.screenshot(path=O + f"/research-{part}.png")
        g.fill("#input", "look this up"); g.click("#sendBtn")
        ok(f"{part}: sent as research, shown without the note, then off again", wait(lambda: g.locator(".msg-user", has_text="look this up").count() == 1) and "deep_research" not in g.inner_text("#transcript")
           and until(lambda: "<deep_research>" in [m for m in chats.load_chat(sc)["messages"] if m["role"] == "user"][-1]["content"]) and g.get_attribute("#researchBtn", "aria-pressed") == "false")
        until(lambda: not engine.is_active(sc)); wait(lambda: not g.evaluate("S.running"))
        g.locator(".msg-user", has_text="look this up").locator(".rewind-msg").click(force=True)
        d.wait_for()
        ok(f"{part}: a message just sent can be rewound too, and no files means one choice", d.locator("option").all_inner_texts() == ["Conversation only"], d.inner_text())
        d.locator("button", has_text="Rewind").click()
        ok(f"{part}: Research comes back with it", wait(lambda: g.input_value("#input") == "look this up" and g.get_attribute("#researchBtn", "aria-pressed") == "true"))
        ok(f"{part}: no page errors", not errs, errs)
    br.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
