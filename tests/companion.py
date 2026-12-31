"""RioFlow Companion, the real program (build it first: packaging/companion/build.py), against a made-up RioFlow with its own certificate."""
import atexit, ctypes, json, os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

H, O = Path(sys.argv[1]), sys.argv[2]
EXE = Path("packaging/dist/Companion/RioFlow Companion.exe").resolve()
if not EXE.exists():
    print("skipped: RioFlow Companion isn't built")
    sys.exit()
REAL = dict(os.environ)
os.environ.update(RIO_HOME=str(H / "rio"), USERPROFILE=str(H), APPDATA=str(H / "roaming"))
sys.path.insert(0, ".")
import uiautomation as ui
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from desktop import chats, config, devices, laptops, phone, providers, server, tools
from desktop.mcp import HUB

HUB.start_all = lambda: None
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
config.update(introduction="done")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:500], flush=True)


def serve(port=0):
    s = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="error", ssl_certfile=str(phone.CERT), ssl_keyfile=str(phone.CERT_KEY)))
    threading.Thread(target=s.run, daemon=True).start()
    while not s.started:
        time.sleep(.05)
    return s, s.servers[0].sockets[0].getsockname()[1]


shown = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN}).post("/api/devices/code").json()
srv, port = serve()
debug = 20000 + os.getpid() % 20000


opened = []
atexit.register(lambda: [p.kill() for p in opened if p.poll() is None])     # also when a check fails


def top(pid, title, seconds=20):
    """That program's window. Not through a search of the whole desktop: one busy window of another program holds that up for half a minute."""
    u, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def look(h, _):
        owner, text = ctypes.c_ulong(), ctypes.create_unicode_buffer(200)
        u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(ctypes.c_void_p(h)) and u.GetWindowTextW(ctypes.c_void_p(h), text, 200) and text.value == title:
            found.append(h)
        return True

    end = time.time() + seconds
    while time.time() < end:
        u.EnumWindows(look, None)
        if found:
            return ui.ControlFromHandle(found[0])
        time.sleep(.1)


def start():
    p = subprocess.Popen([str(EXE)], env={**REAL, "RIO_COMPANION_HOME": str(H / "companion"), "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={debug}"})
    opened.append(p)
    w = top(p.pid, "RioFlow Companion")
    if w and w.PaneControl(searchDepth=1).Exists(8):          # found too early, the window has nothing in it yet
        return p, w
    raise AssertionError("no window")


def button(w, name):
    return w.ButtonControl(Name=name, searchDepth=6)


def press(b):
    b.GetInvokePattern().Invoke()


ui.SetGlobalSearchTimeout(8)
one, w = start()
field = w.EditControl(searchDepth=6)
say = lambda text: w.TextControl(SubName=text, searchDepth=6)
field.GetValuePattern().SetValue("http://not safe"); press(button(w, "Connect"))
ok("only an https address", say("That isn't an address").Exists(5))
field.GetValuePattern().SetValue("127.0.0.1:9"); press(button(w, "Connect"))
ok("says when the PC doesn't answer", say("doesn't answer").Exists(15))
field.GetValuePattern().SetValue(f"127.0.0.1:{port}"); press(button(w, "Connect"))
ok("shows the same safety code as the PC", w.TextControl(Name="Safety code", searchDepth=6).Exists(10) and shown["check"] == phone.safety_code() and len(shown["check"]) == 24)
w.CaptureToImage(O + "/companion-code.png")
press(button(w, "No"))
ok("No: not connected, nothing saved", say("Not connected").Exists(5) and not (H / "companion/pc.txt").exists())
press(button(w, "Connect")); press(button(w, "Yes, it's the same"))


def page(p):
    """RioFlow's page in the window. Playwright connects once the page is there: while it loads, connecting can hang."""
    end = time.time() + 90
    while time.time() < end:
        try:
            if any(str(port) in t["url"] for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug}/json", timeout=5))):
                return next(g for g in p.chromium.connect_over_cdp(f"http://127.0.0.1:{debug}").contexts[0].pages if str(port) in g.url)
        except Exception:
            pass
        time.sleep(.4)


with sync_playwright() as p:
    os.environ.update({k: REAL[k] for k in ("USERPROFILE", "APPDATA")})
    g = page(p)
    ok("RioFlow's page opens without a warning", bool(g) and g.locator(".sign-in").wait_for(timeout=60000) is None)
    g.locator("button", has_text="use a code").click()
    g.fill("input[autocomplete=one-time-code]", shown["code"]); g.locator(".sign-in .primary").click()
    g.wait_for_function("window.S === undefined ? typeof S !== 'undefined' && S.state : S.state", timeout=60000)
    ok("signs in with the code", len(devices.public()) == 1)
    ok("the page knows Companion's version, and asks for nothing", g.evaluate("window.RioCompanion") == config.COMPANION and not g.locator("#oldCompanion").is_visible())
    ok("its own version is at the bottom", w.HyperlinkControl(SubName="Companion " + config.COMPANION, searchDepth=8).Exists(5) or w.TextControl(SubName="Companion " + config.COMPANION, searchDepth=8).Exists(3))
    g.evaluate("window.RioCompanion = undefined; drawn = ''; refreshState()"); g.locator("#oldCompanion").wait_for(timeout=9000)
    g.click("#oldCompanion"); ok("an older one is offered the new one", config.COMPANION in g.inner_text("dialog.ask")); g.screenshot(path=O + "/companion-old.png")
    g.locator("dialog.ask .btn", has_text="Cancel").click(); g.evaluate(f"window.RioCompanion = '{config.COMPANION}'; drawn = ''; refreshState()")
    time.sleep(1); w.CaptureToImage(O + "/companion.png")
    one.terminate(); one.wait(); time.sleep(2)
    two, w = start(); g = page(p)
    g.wait_for_function("typeof S !== 'undefined' && S.state", timeout=60000)
    ok("stays signed in, and doesn't ask again", len(devices.public()) == 1 and not button(w, "Yes, it's the same").Exists(1))

    # ------------------------------------------------ RioFlow may work on this computer: the switch, the bar on the screen, Stop
    lid, work = devices.public()[0]["id"], H.resolve() / "work"
    work.mkdir()
    allow = w.CheckBoxControl(Name="Let RioFlow work on this computer", searchDepth=8)
    ok("off when the window opens", allow.Exists(5) and allow.GetTogglePattern().ToggleState == 0 and not laptops.public())

    def switch(answer):
        threading.Thread(target=lambda: ctypes.windll.user32.PostMessageW(allow.NativeWindowHandle, 0xF5, 0, 0)).start()      # a click on it
        box = top(two.pid, "Let RioFlow work on this computer?", 8)
        assert box, "no question"
        box.ButtonControl(AutomationId=answer).GetInvokePattern().Invoke()

    until = lambda f, s=25: next((True for _ in range(int(s * 10)) if f() or time.sleep(.1)), False)
    switch("7")                                              # No
    time.sleep(1.5); ok("No: it stays off", not laptops.public() and allow.GetTogglePattern().ToggleState == 0)
    switch("6")                                              # Yes
    ok("Yes: this computer is there", until(lambda: laptops.public() and laptops.public()[0]["on"]), laptops.public())
    cid = chats.new_chat(str(work), "x", "m", computer=lid)["id"]
    ctx = tools.ToolContext(cid, str(work), lambda ev: None, computer=lid)
    r = tools.run(ctx, "Write", {"file_path": "a.txt", "content": "hello"})
    ok("the built program writes a file", (work / "a.txt").exists() and (work / "a.txt").read_text() == "hello", r)
    r = tools.run(ctx, "Bash", {"command": "echo from-here"})
    ok("and runs a command", "from-here" in str(r[0]), r)
    out = []
    job = threading.Thread(target=lambda: out.append(tools.run(ctx, "Bash", {"command": f"sleep 6; echo x > '{(work / 'late.txt').as_posix()}'"}))); job.start()
    badge = top(two.pid, "RioFlow is using this computer", 6)
    ok("the screen says it is being used", badge)
    if badge:
        badge.CaptureToImage(O + "/companion-badge.png")
    w.CaptureToImage(O + "/companion-on.png")
    press(badge.ButtonControl(SubName="Stop", searchDepth=4) if badge else button(w, "Stop"))
    job.join(12)
    ok("Stop ends it at once", out and "stopped" in str(out[0][0]).lower() and until(lambda: not laptops.public()[0]["on"], 5) and allow.GetTogglePattern().ToggleState == 0, out)
    time.sleep(6); ok("and the command never finishes", not (work / "late.txt").exists())
    switch("6"); until(lambda: laptops.public()[0]["on"])
    two.terminate(); two.wait()
    ok("closing the window ends it too", until(lambda: not laptops.public()[0]["on"], 50))
    time.sleep(2)
# somebody else answers at the same address
srv.should_exit = True; time.sleep(1.5)
phone.CERT.unlink(); phone.CERT_KEY.unlink(); phone._fingerprint()
srv, _ = serve(port)
three, w = start()
ok("another certificate: asks, and doesn't open the page", w.TextControl(SubName="This is another PC", searchDepth=6).Exists(15) and button(w, "No").Exists(3))
three.terminate(); three.wait()
[p.kill() for p in opened if p.poll() is None]
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
