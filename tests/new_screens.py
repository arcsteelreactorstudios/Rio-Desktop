"""Artifacts, RioFlow's own tools and helpers on the screen, and RioFlow in the browser of another computer. Made-up data."""
import json
import os
import sys
import threading
import time
import types

H, O = sys.argv[1:3]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import uvicorn
from PIL import Image

from desktop import api_panes, artifacts, chats, config, engine, notices, own_tools, phone, providers, server
from desktop.remote import REMOTE

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
config.update(introduction="done", mode="code", user_name="Zed", learn=False)
config.add_provider("custom", "https://example.invalid/v1", "k", "Online", ["small-fast"])
moved = []
REMOTE.input = lambda ev: moved.append(ev) or {"ok": True}          # never this PC's real mouse
REMOTE.start = lambda *a, **k: None
shot = __import__("io").BytesIO()
Image.new("RGB", (1280, 720), "#234").save(shot, "JPEG")
REMOTE.frame = lambda have="", width=0, quality=0: (None if have == "f1" else shot.getvalue(), "f1", "0.5,0.5")      # nor its real screen

ch = chats.new_chat(H, "downloads", "Small-4B", None, "code")
cid = ch["id"]
pages = [("html", "Sales", "<h1>Sales</h1><button onclick=\"this.textContent='pressed'\">go</button><div style='height:200px;background:linear-gradient(90deg,#4cc9f0,#f72585)'></div>"),
         ("svg", "Circle", "<svg xmlns='http://www.w3.org/2000/svg' width='200' height='120'><circle cx='60' cy='60' r='50' fill='teal'/></svg>"),
         ("code", "Hello in Rust", "fn main() { println!(\"</script><b>hi\"); }"),
         ("markdown", "Notes", "# Title\n\n- one\n- **two**"),
         ("html", "Broken", "<p>x</p><script>nope()</script>"),
         ("html", "Nosy", """<p id=o></p><script>const r=[];try{r.push('store:'+localStorage.length)}catch{r.push('store no')}try{r.push('page:'+parent.document.title)}catch{r.push('page no')}
r.push(typeof RioPhone);fetch('/api/state').then(()=>r.push('net yes'),()=>r.push('net no')).then(()=>{o.textContent=r.join(', ')})</script>""")]
calls, answers = [], []
for i, (kind, title, text) in enumerate(pages):
    art = artifacts.show(cid, title, kind, text, "rust" if kind == "code" else "")
    calls.append({"id": f"a{i}", "type": "function", "function": {"name": "show_artifact", "arguments": json.dumps({"title": title})}})
    answers.append({"role": "tool", "tool_call_id": f"a{i}", "name": "show_artifact", "content": json.dumps(art)})
ch["title"] = "Pictures"
ch["messages"] = [{"role": "user", "content": "Show me"}, {"role": "assistant", "content": "Look:", "tool_calls": calls}, *answers,
                  {"role": "user", "content": "x", "text": "# Moon\n\nIt is **384,400 km** away.", "from": {"id": "h1", "title": "Moon guy", "kind": "helper_done"}},
                  {"role": "assistant", "content": "The moon is far."}]
chats.save_chat(ch)
helper = chats.new_chat(H, "downloads", "Small-4B", None, "code")
helper.update(title="Helper: Sun guy", helper_of=cid)
chats.save_chat(helper)
own_tools.save(own_tools.checked("ask-chatgpt", "Opens ChatGPT with a question", "import json,sys\nprint(json.load(sys.stdin)['question'].upper())", "python", {"question": "what to ask"}, ["SOME_API_KEY"]))

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, env=REAL)

    def page(key="", **k):
        g = b.new_context(**{"viewport": {"width": 1440, "height": 900}, **k}).new_page()
        g.set_default_timeout(8000)
        g.errs = []
        g.on("pageerror", lambda e: "nope is not defined" in str(e) or g.errs.append(str(e)))      # that one is the made-up mistake
        if not key:                                       # as over https, where other computers come from
            g.route("**/main.js", lambda r: r.fulfill(body=r.fetch().text().replace('location.protocol === "https:"', "true"), content_type="text/javascript"))
        g.goto(f"http://127.0.0.1:{port}/" + (f"#t={key}" if key else ""))
        return g

    def until(g, f, s=8):
        end = time.time() + s
        while time.time() < end:
            try:
                if f():
                    return True
            except Exception:
                pass
            g.wait_for_timeout(100)
        return False

    g = page(server.TOKEN)
    g.wait_for_function("S.state")
    g.evaluate(f"openChat('{cid}')")
    g.wait_for_selector(".art")
    art = lambda t: g.locator(".art", has=g.locator(".nm", has_text=t)).first

    def see(t):
        art(t).scroll_into_view_if_needed()
        g.wait_for_timeout(500)
        return art(t)

    f = see("Sales").frame_locator("iframe")
    f.locator("button").click()
    ok("a page works in the chat", f.locator("button").inner_text() == "pressed")
    ok("and is as high as it needs", until(g, lambda: 250 < art("Sales").locator("iframe").bounding_box()["height"] < 420), art("Sales").locator("iframe").bounding_box())
    g.screenshot(path=O + "/artifact.png")
    ok("a drawing", see("Circle").frame_locator("iframe").locator("circle").count() == 1)
    ok("code stays text", "</script><b>hi" in see("Hello in Rust").inner_text())
    ok("notes", see("Notes").locator("h1, h2, h3").first.inner_text() == "Title")
    ok("a mistake in a page is shown", until(g, lambda: "nope" in see("Broken").inner_text()), art("Broken").inner_text())
    art("Broken").locator("button", has_text="Ask RioFlow").click()
    ok("and can be sent to RioFlow", "Please fix it" in g.input_value("#input"))
    g.fill("#input", "")
    nosy = see("Nosy").frame_locator("iframe").locator("#o")
    ok("a page can't get at RioFlow", until(g, lambda: nosy.inner_text() == "store no, page no, undefined, net no"), nosy.inner_text())
    art("Sales").locator("button", has_text="Code").click()
    ok("its code", "linear-gradient" in art("Sales").inner_text())
    art("Sales").locator("button", has_text="Enlarge").click()
    ok("enlarged", until(g, lambda: g.locator("#modalCard iframe").bounding_box()["height"] > 600), g.locator("#modalCard").bounding_box())
    g.screenshot(path=O + "/artifact_big.png")
    g.evaluate("closeModal()")
    ok("a normal window is normal again", not g.evaluate("(()=>{openSettings('general');const x=$('#modalCard').classList.contains('art-modal');closeModal();return x})()"))
    g.locator("summary", has_text="Show the report").click()
    ok("a helper's report", "384,400 km" in g.inner_text("#transcript"))
    g.evaluate("openPane('env')")
    ok("helpers in Details", until(g, lambda: "Helper: Sun guy" in g.inner_text("#pane")))
    g.wait_for_timeout(300)
    g.screenshot(path=O + "/helper.png")

    # its own tools
    g.evaluate("openSettings('mcp')")
    row = g.locator(".card", has=g.locator(".nm", has_text="ask-chatgpt"))
    ok("its tools in the settings", "needs a key" in row.inner_text())
    row.scroll_into_view_if_needed()
    g.screenshot(path=O + "/tools.png")
    row.locator("button", has_text="Edit").click()
    g.wait_for_selector("#modalCard textarea")
    g.locator("#modalCard input[type=password]").fill("abc12345")
    g.locator("#modalCard button", has_text="Save key").click()
    ok("a key is kept", until(g, lambda: ("RioFlow tool keys", "SOME_API_KEY") in st))
    g.locator("#modalCard textarea").last.fill('{"question": "goats?"}')
    g.locator("#modalCard button", has_text="Try it").click()
    ok("tried from the settings", until(g, lambda: g.inner_text(".tool-out") == "GOATS?"), g.inner_text(".tool-out"))
    g.screenshot(path=O + "/tool_form.png")
    ok("the form fits", g.evaluate("(()=>{const m=$('.m-content');return m.scrollWidth<=m.clientWidth+1})()"))
    g.locator("#modalCard input").first.fill("chatgpt")
    g.locator("#modalCard .m-foot button", has_text="Save").click()
    ok("renamed and saved", until(g, lambda: list(own_tools.every()) == ["chatgpt"]), list(own_tools.every()))
    g.evaluate("openSettings('models')")
    ok("a model for helpers can be chosen", "small-fast" in g.inner_text("#modalCard"))
    g.locator("#modalCard select", has=g.locator("option", has_text="The same as the chat")).select_option(index=1)
    ok("and is kept", until(g, lambda: config.load()["helper_model"].get("model") == "small-fast"))
    g.evaluate("closeModal()")

    # another computer
    L = page(viewport={"width": 1100, "height": 760})
    L.wait_for_selector(".sign-in")
    L.locator(".sign-in button", has_text="use a code").click()
    ok("asks for a code", "Connect a computer" in L.inner_text("body"), L.inner_text("body")[:200])
    L.wait_for_timeout(5000)                                                  # whatever runs every few seconds goes on
    ok("quietly", not L.errs and L.locator(".sign-in").count() == 1, L.errs)
    L.screenshot(path=O + "/sign_in.png")
    L.fill("input[autocomplete=one-time-code]", "0000 0000")
    L.click(".sign-in button[type=submit]")
    ok("a wrong code is explained", until(L, lambda: L.inner_text(".sign-bad") != ""))
    g.evaluate("window.pywebview = { api: {} }; openSettings('advanced')")          # only RioFlow's own window offers this
    g.locator("#modalCard button", has_text="Connect a computer").click()
    g.wait_for_selector(".pair-code")
    g.screenshot(path=O + "/pair.png")
    L.fill("input[autocomplete=one-time-code]", g.inner_text(".pair-code"))
    L.click(".sign-in button[type=submit]")
    ok("signed in", until(L, lambda: L.evaluate("S.state && S.state.on_phone")))
    L.wait_for_timeout(800)
    L.screenshot(path=O + "/laptop.png")
    ok("the PC says so", until(g, lambda: "Windows laptop" in g.inner_text("#modalCard")))
    g.screenshot(path=O + "/devices.png")
    L.reload()
    ok("stays signed in", until(L, lambda: L.evaluate("S.state && S.state.on_phone")))
    L.evaluate(f"openChat('{cid}')")
    ok("sees the same chat", until(L, lambda: "The moon is far." in L.inner_text("#transcript")))
    L.evaluate("startRemote()")
    L.wait_for_timeout(600)
    box = L.locator("#remoteView, .r-view").first.bounding_box() if L.locator("#remoteView, .r-view").count() else L.evaluate("(()=>{const r=rView.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height}})()")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    L.mouse.move(x, y)
    L.mouse.down()
    L.mouse.move(x + 60, y + 10, steps=3)
    L.mouse.up()
    L.mouse.click(x, y, button="right")
    L.mouse.wheel(0, 120)
    L.keyboard.type("a")
    L.wait_for_timeout(900)
    L.screenshot(path=O + "/remote.png")
    kinds = [(m["type"], m.get("button", "")) for m in moved]
    ok("mouse buttons, dragging and the wheel reach the PC", kinds.count(("down", "left")) == 1 == kinds.count(("up", "left")) and ("down", "right") in kinds and ("up", "right") in kinds and ("wheel", "") in kinds
       and any(m["type"] == "move" for m in moved), moved)
    ok("and the keyboard", any(m["type"] in ("text", "key") for m in moved), moved)
    L.evaluate("stopRemote()")
    g.locator("#modalCard button", has_text="Remove").click()
    g.locator("dialog.ask button.danger, dialog.ask button", has_text="Remove").last.click()
    ok("removed: signed out by itself", until(L, lambda: not L.evaluate("localStorage.getItem('rio_key')"), 15))
    ok("no page errors", not g.errs and not L.errs, [g.errs, L.errs])
    b.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
