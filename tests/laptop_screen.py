"""The screens around working on a laptop, on the PC, on the phone and inside RioFlow Companion: choosing the computer, where it is shown,
no Chat / Code switch any more, and who controls the PC. With the real helper program and a made-up model."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

H, PART, O = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "pc")
sys.path.insert(0, ".")
FAR = H / "far"
for d in (H / "pc", FAR / "work"):
    d.mkdir(parents=True)

import uvicorn
from playwright.sync_api import sync_playwright

from desktop import automations, chats, config, devices, engine, hands, laptops, people, phone, providers, server, titles
from desktop.remote import REMOTE

plan, bad = [], 0


def until(f, s=20):
    """Playwright's own waiting, so that the page goes on meanwhile."""
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        g.wait_for_timeout(100)
    return False


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    yield "ok"
    if plan and tools_ and titles.ASK[:20] not in str(messages[-1]["content"]):                                         # not the call that names a chat
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{time.time()}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "ok"}


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{PART}: " + name, "" if cond else str(extra)[:1800], flush=True)


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
hands._documents = lambda: H / "pc" / "Documents"
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
config.update(introduction="done", user_name="Zed", learn=False, permission_mode="ask", default_model={"provider": pid, "model": "m"}, default_cwd=str(H / "pc"))
mine = chats.new_chat(provider=pid, model="m")
mine["title"] = "An old talk"
chats.save_chat(mine)
phone._fingerprint()


def serve(**kw):
    s = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error", **kw))
    threading.Thread(target=s.run, daemon=True).start()
    while not s.started:
        time.sleep(.05)
    return s.servers[0].sockets[0].getsockname()[1]


port, tls = serve(), serve(ssl_certfile=str(phone.CERT), ssl_keyfile=str(phone.CERT_KEY))
key = devices.add("Zed's laptop")
lid = devices.find(key)["id"]
ph = PART == "phone"

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True, env=REAL)
    errs = []

    def page(token, companion=False):
        g = b.new_context(viewport={"width": 390, "height": 800} if ph else {"width": 1300, "height": 900}, has_touch=ph, is_mobile=ph).new_page()
        g.on("pageerror", lambda e: errs.append(str(e)))
        if companion:
            g.add_init_script("window.chrome = window.chrome || {}; window.chrome.webview = {}")
        g.goto(f"http://127.0.0.1:{port}/#t={token}")
        g.wait_for_function("S.state"); g.wait_for_timeout(500)
        return g

    def fits(g):
        return g.evaluate("document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('dialog[open], .modal, .menu')].every(e => e.getBoundingClientRect().right <= innerWidth + 1)")

    # ------------------------------------------------ inside Companion, while its switch is off
    c = page(key, True)
    ok("no Chat / Code switch", c.locator("#modeToggle").count() == 0 and "Code mode" not in c.inner_text("body"))
    c.fill("#input", "hello from the laptop"); c.click("#sendBtn")
    c.wait_for_selector("dialog .place")
    rows = c.locator("dialog .place").all_inner_texts()
    ok("asks even when the laptop isn't allowed yet, and says how", len(rows) == 2 and "Zed's laptop" in rows[0] and "switch on" in rows[0] and "Main PC" in rows[1], rows)
    c.screenshot(path=f"{O}/{PART}-ask-off.png")
    c.locator("dialog .place").nth(0).click(); c.wait_for_timeout(700)
    ok("choosing it then explains, and keeps the text", "Zed's laptop" in c.inner_text("body") and c.input_value("#input") == "hello from the laptop" and c.evaluate("!S.chat"), c.input_value("#input"))
    c.context.close()

    # ------------------------------------------------ no laptop: nothing is asked
    g = page(server.TOKEN)
    ok("every chat is in the one list", "An old talk" in g.locator("#chatList").text_content())
    g.fill("#input", "one"); g.click("#sendBtn"); g.wait_for_function("S.chat && !S.running")
    ok("with one computer it just starts", g.locator("dialog").count() == 0 and g.evaluate("S.chat.mode") == "code" and g.evaluate("S.chat.computer || ''") == "")

    g.route("**/api/state", lambda r: r.fulfill(status=200, content_type="application/json", body='{"version": "1'))
    g.evaluate("refreshState()"); g.wait_for_timeout(300)
    ok("half an answer changes nothing", g.evaluate("S.state.settings.user_name") == "Zed")
    g.unroute("**/api/state")

    # ------------------------------------------------ with a laptop
    helper = subprocess.Popen([sys.executable, "packaging/companion/helper.py"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env={**REAL, "USERPROFILE": str(FAR)}, creationflags=0x08000000)
    helper.stdin.write(json.dumps({"host": "127.0.0.1", "port": tls, "pin": phone._fingerprint(), "key": key, "window": os.getpid()}).encode() + b"\n"); helper.stdin.flush()
    end = time.time() + 20
    while not (laptops.public() and laptops.public()[0]["on"]) and time.time() < end:
        time.sleep(.1)
    g.evaluate("refreshState()"); g.wait_for_timeout(400)
    g.evaluate("goHome()"); g.fill("#input", "two"); g.click("#sendBtn"); g.wait_for_selector("dialog .place")
    ok("with a laptop it asks", g.locator("dialog .place").count() == 2 and fits(g))
    g.screenshot(path=f"{O}/{PART}-ask.png")
    g.keyboard.press("Escape"); g.wait_for_timeout(300)
    ok("closing the question sends nothing and keeps the text", g.evaluate("!S.chat") and g.input_value("#input") == "two", g.input_value("#input"))
    plan[:] = [("Bash", {"command": "echo hi"})]
    g.click("#sendBtn"); g.locator("dialog .place", has_text="Zed's laptop").click()
    try:
        g.wait_for_selector(".approval", timeout=12000)
    except Exception:
        g.screenshot(path=f"{O}/{PART}-stuck.png")
        ok("asks before the command", False, [g.inner_text("#main") if g.locator("#main").count() else g.inner_text("body")[-500:], g.evaluate("[S.running, S.chat && S.chat.id, S.chat && S.chat.computer]"), plan, {k: (r.done, list(r.approvals), [e["type"] for e in r.events][-12:]) for k, r in engine.RUNS.items()}, laptops.public()])
        os._exit(1)
    ok("the approval says where", "on Zed's laptop?" in g.inner_text(".approval .ap-title"), g.inner_text(".approval .ap-title"))
    g.screenshot(path=f"{O}/{PART}-approval.png")
    g.locator(".approval button", has_text="Allow").last.click(); g.wait_for_function("!S.running")
    cid = g.evaluate("S.chat.id")
    ok("the chat is there", chats.load_chat(cid)["computer"] == lid and chats.load_chat(cid)["cwd"] == str(FAR))
    g.evaluate("openPane('env')")
    g.wait_for_timeout(400)
    row = g.locator("#pane .d-row, #pane button", has_text="Zed's laptop").first
    ok("Details shows it", row.is_visible() and "Project notes" not in g.inner_text("#pane"), g.inner_text("#pane"))
    ok("the panel fits", fits(g))
    g.screenshot(path=f"{O}/{PART}-details.png")
    row.click(); g.wait_for_timeout(300)
    g.locator(".menu button, .menu [role=menuitem]", has_text="Main PC" if ph and g.evaluate("S.state.on_phone") else "This PC").first.click(); g.wait_for_timeout(700)
    ok("and changes it", until(lambda: chats.load_chat(cid)["computer"] == "") and chats.load_chat(cid)["cwd"] == str(H / "pc"), g.locator('[class*=toast]').all_inner_texts())

    # ------------------------------------------------ a project gets its folder
    config.update(permission_mode="auto")
    if ph:
        g.click("#closePane")
    plan[:] = [("start_project", {"name": "Snake Game"}), ("Write", {"file_path": "snake.py", "content": "print(1)"})]
    g.fill("#input", "make snake"); g.click("#sendBtn")
    ok("the page follows into the new folder", until(lambda: g.evaluate("S.chat.cwd").endswith("Snake Game") and (H / "pc/Documents/Snake Game/snake.py").exists() and not g.evaluate("S.running")), g.evaluate("S.chat.cwd"))
    ok("the list groups it by project", until(lambda: "Snake Game" in g.locator("#chatList").text_content()))

    # ------------------------------------------------ automations and scheduled jobs
    a = automations.add({"title": "Goats", "told": "Count goats", "provider": pid, "model": "m"})
    g.evaluate("refreshState()"); g.wait_for_timeout(300)
    if True:
        g.evaluate(f"automationPage('{a['id']}')"); g.wait_for_timeout(500)
        g.locator("select[aria-label='Works on']").select_option(lid); g.locator('button', has_text='Save').first.click(); g.wait_for_timeout(700)
        ok("an automation can be given to the laptop", until(lambda: automations.get(a["id"]).get("computer") == lid), automations.get(a["id"]).get("computer"))
        ok("its page fits", fits(g)); g.screenshot(path=f"{O}/{PART}-automation.png")
    g.evaluate("closeModal(); newAutomation()"); g.wait_for_timeout(300)
    pick = g.locator("#modalCard select[aria-label='Works on']")
    ok("teaching one shows the computers, none chosen", pick.input_value() == "?" and "Zed's laptop" in pick.inner_text(), pick.inner_text())
    g.fill("#modalCard input[type=text]", "Sheep"); g.fill("#modalCard textarea", "Count sheep"); g.click("text=Teach it")
    ok("left open, nothing is guessed", until(lambda: any(x["title"] == "Sheep" for x in automations.load())) and "computer" not in automations.find("Sheep"))
    g.wait_for_timeout(500); g.locator("#modalCard button", has_text="Run now").click()
    g.wait_for_selector("dialog.ask .place"); ok("the first run asks where", not automations.find("Sheep")["chat"] and fits(g)); g.screenshot(path=f"{O}/{PART}-where.png")
    g.locator("dialog.ask .place", has_text="Zed's laptop").click()
    ok("and keeps the answer", until(lambda: automations.find("Sheep")["chat"]) and automations.find("Sheep")["computer"] == lid and chats.load_chat(automations.find("Sheep")["chat"])["computer"] == lid, automations.find("Sheep"))
    g.wait_for_function("S.chat?.title === 'Sheep' && !S.running && $('#modal').classList.contains('hidden')")
    g.evaluate("closeModal(); taskForm()"); g.wait_for_timeout(300)
    if g.evaluate("typeof taskForm") == "function":
        ok("a scheduled job too", g.locator("select[aria-label='Works on']").is_visible()); g.screenshot(path=f"{O}/{PART}-task.png")

    # ------------------------------------------------ who controls the PC
    g.evaluate("closeModal()")
    REMOTE.on, REMOTE.by, REMOTE.seen = True, "Your computer “Zed's laptop”", time.time() + 99
    g.evaluate("refreshState()"); g.wait_for_timeout(400)
    if not g.evaluate("S.state.on_phone"):
        ok("the bar names the computer in control", "Your computer “Zed's laptop” is controlling this PC" in " ".join(g.inner_text("#remotebar").split()), g.inner_text("#remotebar"))
        ok("the message box stays on the screen under the bar", g.evaluate("$('#composer').getBoundingClientRect().bottom <= innerHeight && $('#app').getBoundingClientRect().width === innerWidth"))
        g.screenshot(path=f"{O}/{PART}-control.png")
    REMOTE.on = False

    # ------------------------------------------------ other people keep a page for talking only
    who = people.add("Mia", "made-up-pass-1")["id"]
    m = page(devices.add("Mia's", who))
    m.fill("#input", "hi"); m.click("#sendBtn"); m.wait_for_timeout(900)
    ok("someone else is never asked, and has no tools here", m.locator("dialog").count() == 0 and not m.locator("#togglePane").is_visible(), m.inner_text("body")[:200])
    ok("no page errors", not errs, errs)
    b.close()
helper.stdin.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
