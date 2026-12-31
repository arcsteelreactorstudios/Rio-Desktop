"""The screens of 1.0.40 on the PC and on the phone: organising chats, library, comparing, study, changes, surveillance, messengers, your data."""
import base64
import io
import json
import os
import subprocess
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
from PIL import Image

from desktop import chats, config, knowledge, learn, library, messengers, phone, providers, server, surveillance as sv, tasks, voice

bad = 0
CARDS = json.dumps({"cards": [{"front": "Chambers <b>x</b>?", "back": "Four"}, {"front": "Pumps?", "back": "Blood"}]})
QUIZ = json.dumps({"questions": [{"question": "How many?", "answers": ["2", "4"], "right": 1, "why": "It has four."}]})
MAP = json.dumps({"name": "Heart", "branches": [{"name": "Chambers", "branches": [{"name": "Left"}]}]})


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    said = str(messages[-1]["content"])
    text = CARDS if "flashcards" in said else QUIZ if "Make a quiz" in said else MAP if "mind map" in said else f"**{model}** at {effort}: fine"
    yield text
    return {"role": "assistant", "content": text}


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:700], flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        try:
            if f():
                return True
        except Exception:
            pass
        g.wait_for_timeout(80)
    return False


def jpeg(color):
    b = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(b, "JPEG")
    return b.getvalue()


providers.stream_turn, providers.context_window, providers.sees = fake, lambda *a: 0, lambda p: True
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.can_ask = lambda chat: False
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
sv.found = lambda: ["Webcam A"]                    # no real camera is opened
sv.look = lambda cid: jpeg((20, 90, 60))
real_add = sv.add_camera
def add_camera(spec):
    if spec.get("device") != "Webcam A":
        raise ValueError("Pick a camera")
    d = sv.load(); d["cameras"].append({"id": "c1", "name": spec["name"] or "Camera", "device": "Webcam A"}); sv._save(cameras=d["cameras"]); return d["cameras"][-1]
sv.add_camera = add_camera
sv.begin = sv._run = lambda *a: None
said = []
pid = config.add_provider("custom", "https://models.example.com/v1", "", "Maker", ["strong", "cheap"])["id"]
work = Path(H, "work")
git = lambda *a: subprocess.run(["git", *a], cwd=work, check=True, capture_output=True)
git("init", "-q"); git("config", "user.name", "T"); git("config", "user.email", "t@example.com")
(work / "page.html").write_text("one\n"); git("add", "."); git("commit", "-qm", "first"); (work / "page.html").write_text("two\n"); (work / "new.txt").write_text("hello\n")
config.update(introduction="done", mode="chat", user_name="Zed", learn=False, permission_mode="auto", default_cwd=str(work), default_model={"provider": pid, "model": "strong"})
for n in ("Alpha", "Beta", "Gamma"):
    c = chats.new_chat(mode="chat"); c["title"] = n
    c["messages"] = [{"role": "user", "content": "Hello there", "ts": time.time()}, {"role": "assistant", "content": f"Answer of {n}", "ts": time.time(), "by": f"{pid}|strong"}]; chats.save_chat(c)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True, env=REAL, args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    small = PART == "phone"
    g = b.new_context(viewport={"width": 390, "height": 800} if small else {"width": 1280, "height": 850}, has_touch=small, is_mobile=small, permissions=["camera"]).new_page()
    g.set_default_timeout(8000)
    errors = []
    g.on("pageerror", lambda e: errors.append(str(e)))
    # a drawn picture instead of a camera, a second late like a real one
    g.add_init_script("""navigator.mediaDevices.getUserMedia = async () => { await new Promise(r => setTimeout(r, 1000)); const c = document.createElement('canvas'); c.width = 640; c.height = 360;
        const x = c.getContext('2d'); setInterval(() => { x.fillStyle = 'teal'; x.fillRect(0, 0, 640, 360); }, 50); return c.captureStream(20); }""")
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_function("S.state")
    shot = lambda n: g.screenshot(path=f"{O}/more_{PART}_{n}.png")
    fits = lambda: g.evaluate("(() => { const c = document.querySelector('.modal .m-content'); return !c || c.scrollWidth <= c.clientWidth + 1; })()") and g.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    press = lambda t, where=".modal": g.locator(f"{where} button:text-is(\"{t}\")").first.click()
    pick = lambda t: g.locator("#menu .mi", has_text=t).first.click()
    side = lambda: g.evaluate("showSide(true)")
    row = lambda t: g.locator(".chat-item", has=g.locator(".t", has_text=t)).first
    nav = lambda i: g.evaluate(f"document.querySelector('#{i}').click()")
    field = lambda label: g.locator(".modal .field", has=g.locator("label", has_text=label)).first

    # ------------------------------------------------------------ the list
    side()
    def menu(t, item):
        side(); row(t).hover(); row(t).locator(".del").click(); pick(item)
    menu("Alpha", "Pin to the top")
    ok("a pinned chat has its own group", until(lambda: g.locator(".group-name").first.inner_text().startswith("Pinned") and "Alpha" in g.locator(".group").first.inner_text()))
    menu("Beta", "Put in a folder"); pick("New folder"); g.locator("dialog.ask input").fill("Trips"); press("Put it there", "dialog.ask")
    ok("a folder", until(lambda: g.locator("button.group-name", has_text="Trips").count() == 1))
    g.locator("button.group-name", has_text="Trips").click(); ok("it closes", row("Beta").count() == 0); g.locator("button.group-name", has_text="Trips").click()
    menu("Gamma", "Archive")
    ok("the archive is closed at first", until(lambda: g.locator("button.group-name", has_text="Archived").count() == 1) and row("Gamma").count() == 0); shot("list")
    menu("Beta", "Make a copy")
    ok("a copy opens", until(lambda: g.evaluate("S.chat && S.chat.messages.length") == 2) and len(chats.list_saved()) == 4)

    # ------------------------------------------------------------ under a message
    first = g.evaluate("S.chat.id")
    g.locator(".more-msg").last.click(force=True); pick("Answer again with another model"); pick("cheap")
    ok("another model answers in a copy", until(lambda: "cheap at medium" in g.locator("#transcript").inner_text()) and g.evaluate("S.chat.id") != first, g.locator("#transcript").inner_text())
    g.locator(".more-msg").last.click(force=True); pick("Save as a note"); press("Save", "dialog.ask")
    ok("an answer becomes a note", until(lambda: len(library.every("notes")) == 1))

    # ------------------------------------------------------------ the + menu
    g.locator("#moreBtn").click(); pick("Temporary chat")
    ok("a temporary chat says so", until(lambda: "Temporary chat" in g.locator("#draftNote").inner_text()))
    g.locator("#input").fill("hi"); g.locator("#sendBtn").click()
    ok("and is one", until(lambda: g.evaluate("S.chat && S.chat.temporary")) and "Temporary" in g.locator("#draftNote").inner_text()); shot("temporary")
    g.evaluate("goHome()"); ok("the next chat isn't", g.locator("#draftNote").is_hidden() and not g.evaluate("S.draft.temporary"))
    g.locator("#moreBtn").click(); pick("Take a picture"); ok("no picture before the camera is ready", g.locator("dialog.cam .primary").is_disabled() and until(lambda: g.locator("dialog.cam .primary").is_enabled())); press("Take it", "dialog.cam")
    ok("a picture from the camera is attached", until(lambda: g.evaluate("S.attachments.length === 1 && S.attachments[0].image.startsWith('data:image/jpeg')")) and g.locator("dialog.cam").count() == 0)
    g.evaluate("S.attachments = []; renderAttachments()")

    # ------------------------------------------------------------ the library
    nav("openLibrary"); press("New prompt"); field("Name").locator("input").fill("Mail"); field("Text").locator("textarea").fill("Write to {{who}} about {{ what }}. {{who}}!"); press("Save")
    until(lambda: g.locator(".modal .card").count() == 1); ok("the library fits", fits()); shot("library")
    g.locator(".modal .m-nav button", has_text="Assistants").click(); press("New assistant"); field("Name").locator("input").fill("Pirate"); field("Instructions").locator("textarea").fill("Talk like a pirate."); shot("assistant"); press("Save")
    until(lambda: g.locator(".modal .card").count() == 1); press("Start a chat")
    ok("an assistant for the next chat", until(lambda: "Assistant: Pirate" in g.locator("#draftNote").inner_text()))
    g.locator("#input").press_sequentially("/ma"); ok("typing / shows the prompt", until(lambda: g.locator("#slash .mi").count() == 1)); shot("slash")
    g.locator("#input").press("Enter")
    ok("Enter takes it and sends nothing", until(lambda: g.locator(".modal .field").count() == 2) and g.evaluate("!S.chat"))
    field("who").locator("textarea").fill("Kim"); field("what").locator("textarea").fill("$& plums"); press("Put it in the message box")
    ok("the words are filled in", g.locator("#input").input_value() == "Write to Kim about $& plums. Kim!", g.locator("#input").input_value())
    g.locator("#sendBtn").click(); ok("the chat has the assistant", until(lambda: g.evaluate("S.chat && S.chat.assistant.name") == "Pirate"))
    until(lambda: not g.evaluate("S.running"))

    # ------------------------------------------------------------ comparing
    g.locator("#moreBtn").click(); pick("Compare models"); g.locator(".modal textarea").first.fill("Which?"); g.locator(".modal select").nth(2).select_option(f"{pid}\ncheap"); press("Ask them")
    ok("two answers side by side", until(lambda: g.locator(".cmp .card button").count() == 2) and "strong at low" in g.locator(".cmp").inner_text() and "cheap at high" in g.locator(".cmp").inner_text(), g.locator(".cmp").inner_text())
    ok("comparing fits", fits()); shot("compare")
    g.locator(".cmp .card button").nth(1).click(); ok("going on with one", until(lambda: "cheap at high" in g.locator("#transcript").inner_text()))

    # ------------------------------------------------------------ study
    def study(kind):
        nav("openStudy"); press("Make something"); g.locator(".modal select").first.select_option(kind); g.locator(".modal textarea").fill("The heart pumps blood through the body. It has four chambers. " * 3); press("Make it")
    study("cards"); ok("a card", until(lambda: "Chambers <b>x</b>?" in g.locator(".s-card").inner_text(), 20), g.locator(".modal").inner_text())
    ok("its answer is hidden", g.locator(".s-back").is_hidden()); press("Show the answer"); shot("cards"); press("Didn't know it"); press("Show the answer"); press("Knew it"); press("Show the answer"); press("Knew it")
    ok("a card not known comes again", until(lambda: "knew 1 of 2" in g.locator(".s-card").inner_text()), g.locator(".modal").inner_text())
    study("quiz"); until(lambda: g.locator(".s-answer").count() == 2, 20); g.locator(".s-answer").first.click(); ok("a wrong answer is explained", "It has four." in g.locator(".s-why").inner_text() and g.locator(".s-answer.right").inner_text() == "4"); press("See the result")
    ok("the result", until(lambda: "0 of 1" in g.locator(".s-card").inner_text()))
    study("map"); ok("a mind map", until(lambda: g.locator(".mind .leaf").count() == 1, 20)); ok("study fits", fits()); shot("map")
    g.evaluate("closeModal()")

    # ------------------------------------------------------------ surveillance
    nav("openWatch"); press("Add a camera"); press("Find cameras"); until(lambda: g.locator(".modal select option").first.inner_text() == "Webcam A")
    field("Name").locator("input").fill("Hall"); g.locator(".modal .m-content > button:text-is('Add')").click(); until(lambda: g.locator(".modal .card").count() == 1); press("Look")
    ok("a live picture", until(lambda: g.evaluate("document.querySelector('.w-live').naturalWidth") == 320)); ok("cameras fit", fits()); shot("camera")
    g.locator(".modal .m-nav button", has_text="Who lives here").click(); until(lambda: g.locator(".modal .m-content input[type=file]").count() == 1); field("Name").locator("input").fill("Sam")
    g.locator(".modal .m-content input[type=file]").set_input_files({"name": "s.jpg", "mimeType": "image/jpeg", "buffer": jpeg((200, 10, 10))}); until(lambda: g.locator(".modal .field .w-face").is_visible()); g.locator(".modal .m-content > button:text-is('Add')").click()
    ok("a person with a picture", until(lambda: g.evaluate("document.querySelector('.modal .card .w-face').naturalWidth") == 320)); shot("people")
    g.locator(".modal .m-nav button", has_text="Alerts").click(); until(lambda: g.locator(".modal .m-content textarea").count() == 1); g.locator(".modal .m-content textarea").fill("Parcels"); press("Save")
    ok("what to tell is kept", until(lambda: sv.load()["tell_me"] == "Parcels")); until(lambda: g.locator(".modal .m-content textarea").count() == 1); shot("rules")
    g.locator(".modal .m-nav button", has_text="Now").click(); until(lambda: g.locator(".w-main").count() == 1); g.locator(".modal .m-content input").fill("gym"); press("Go")
    ok("going out switches it on", until(lambda: sv.load()["on"] and sv.load()["away"]["note"] == "gym") and until(lambda: "RioFlow is watching" in g.locator(".w-main").inner_text()))
    sv.PICS.mkdir(parents=True, exist_ok=True); (sv.PICS / "aabbccddeeff.jpg").write_bytes(jpeg((90, 90, 90)))
    sv._log({"id": "aabbccddeeff", "at": time.time(), "camera": "Hall", "who": "stranger", "names": [], "what": "A man <i>stands</i> there", "alert": True, "why": "", "picture": True})
    ok("what is seen shows up by itself", until(lambda: g.locator(".w-event.alert").count() == 1) and "<i>stands</i>" in g.locator(".w-event.alert").inner_text() and until(lambda: g.evaluate("document.querySelector('.w-event img').naturalWidth") == 320))
    ok("surveillance fits", fits()); shot("watch"); ok("the sidebar says that it is on", "you are out" in (g.locator("#watchCount").text_content() or ""))
    press("Give me a recap"); ok("the recap is asked in its own Code chat", until(lambda: "recap" in g.locator("#transcript").inner_text()) and g.evaluate("S.chat.watch && S.chat.mode === 'code'"))
    until(lambda: not g.evaluate("S.running")); nav("openWatch"); until(lambda: g.locator("button:text-is(\"I'm back\")").count() == 1); press("I'm back"); ok("back again", until(lambda: sv.load()["away"] is None))

    # ------------------------------------------------------------ changes
    g.evaluate("closeModal(); goHome(); changesModal(target().cwd)")
    ok("the changed files", until(lambda: g.locator(".ch-file").count() == 2)); g.locator(".ch-file summary", has_text="page.html").click()
    ok("and what is different", until(lambda: g.locator(".ch-diff .cl.add").count() == 1 and g.locator(".ch-diff .cl.rem").count() == 1)); ok("changes fit", fits()); shot("changes")
    g.locator(".ch-row", has_text="new.txt").locator("> input").uncheck(); field("Commit message").locator("input").fill("second"); press("Commit")
    ok("only the ticked file is committed", until(lambda: g.locator(".ch-file").count() == 1) and "new.txt" in g.locator(".ch-file").inner_text())

    # ------------------------------------------------------------ settings, tasks
    messengers.connect = lambda s, k: said.append((s, k)) or messengers.public()
    paired = {}
    messengers.public = lambda: paired
    g.evaluate("openSettings('messengers')"); until(lambda: g.locator(".msgr").count() == 4); g.locator("details[data-setup=whatsapp] summary").click(); ok("WhatsApp's steps and warning", "Meta can block" in g.locator("details[data-setup=whatsapp]").inner_text()); ok("messengers fit", fits()); shot("messengers")
    g.locator("details[data-setup=telegram] summary").click(); g.locator("details[data-setup=telegram] input").fill("made-up"); g.locator("details[data-setup=telegram] button").click()
    ok("the key is sent", until(lambda: said == [("telegram", {"token": "made-up"})]), said)
    paired["telegram"] = {"bot": "@my_bot", "name": "", "paired": False, "code": "ABCD2345", "ready": True, "problem": ""}
    ok("the open tab is in view", g.evaluate("(() => { const r = document.querySelector('.m-nav .active').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()"))
    ok("the code to connect", until(lambda: g.locator(".pair b").inner_text() == "ABCD2345")); shot("pair")
    g.evaluate("openSettings('data')"); ok("usage", until(lambda: g.locator(".u-bars div").count() == 30)); ok("your data fits", fits()); shot("data")
    press("Make a backup"); ok("a backup is saved", until(lambda: list(Path(H, "nohome", "Downloads").glob("*.zip"))))
    g.evaluate("closeModal(); taskForm()"); g.locator(".modal select").first.select_option("folder"); ok("a task for a folder", field("Folder to watch").is_visible() and field("Time").is_hidden())
    field("Name").locator("input").fill("Sort"); g.locator(".modal textarea").fill("Sort them"); field("Folder to watch").locator("input").fill(H); press("Add task"); ok("is saved", until(lambda: tasks.load() and tasks.load()[0]["folder"]))
    if small:
        g.evaluate("closeModal(); S.state.on_phone = true; phoneSheet()"); ok("the phone's options", g.locator(".sheet", has_text="Surveillance").count() == 1); shot("options")
    ok("no errors on the page", not errors, errors)
    b.close()
print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.stdout.flush()
os._exit(bool(bad))
