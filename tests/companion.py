"""RioFlow Companion, the real program (build it first: packaging/companion/build.py), against a made-up RioFlow with its own certificate."""
import atexit, json, os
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

from desktop import config, devices, phone, providers, server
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


def start():
    p = subprocess.Popen([str(EXE)], env={**REAL, "RIO_COMPANION_HOME": str(H / "companion"), "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={debug}"})
    opened.append(p)
    end = time.time() + 20
    while time.time() < end:                                   # found too early, the window has nothing in it yet
        w = ui.WindowControl(searchDepth=1, ProcessId=p.pid, Name="RioFlow Companion")
        if w.Exists(1) and w.PaneControl(searchDepth=1).Exists(1):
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
    time.sleep(1); w.CaptureToImage(O + "/companion.png")
    one.terminate(); one.wait(); time.sleep(2)
    two, w = start(); g = page(p)
    g.wait_for_function("typeof S !== 'undefined' && S.state", timeout=60000)
    ok("stays signed in, and doesn't ask again", len(devices.public()) == 1 and not button(w, "Yes, it's the same").Exists(1))
    two.terminate(); two.wait(); time.sleep(1)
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
