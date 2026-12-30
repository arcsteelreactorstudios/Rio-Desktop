"""Settings > API, on the PC and on the phone: sharing the models with other programs. Models and addresses are made up."""
import os
import socket
import sys
import threading
import time
import types

H, PART, O = sys.argv[1:4]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
os.makedirs(H + "/nohome", exist_ok=True)
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import requests
import uvicorn

from desktop import config, phone, providers, server, share

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": "100.99.1.2"}
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    share.PORT = s.getsockname()[1]
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Swift", ["qwen-x", "tiny"])["id"]
config.set_model(pid, "qwen-x", name="Nova <b>", default=True)
config.update(introduction="done", mode="chat", user_name="Zed", learn=False)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port, bad = srv.servers[0].sockets[0].getsockname()[1], 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{PART}: {name}", "" if cond else str(extra)[:900], flush=True)


def until(f, s=15):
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
    g.on("pageerror", lambda e: errors.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_function("S.state")
    card = lambda: g.inner_text("#modalCard")
    g.evaluate("openSettings('share')")
    ok("off at first, without a key on the screen", until(lambda: "Share models on this network" in card()) and "API key" not in card() and not share.running(), card())
    g.click("#modalCard [role=switch]")
    ok("switched on", until(lambda: share.running() and "API key" in card()) and g.get_attribute("#modalCard [role=switch]", "aria-checked") == "true", card())
    ok("the addresses and the model's name", all(x in card() for x in (f"http://192.168.1.5:{share.PORT}/v1", f"http://100.99.1.2:{share.PORT}/v1", "Nova <b>")), card())
    key = share.key()
    ok("the key is hidden", key not in g.content())
    g.click("#modalCard button:text-is('Show')")
    ok("until it is shown", key in card() and requests.get(f"http://127.0.0.1:{share.PORT}/v1/models", headers={"Authorization": f"Bearer {key}"}).json()["data"][0]["id"] == "Nova <b>")
    ok("nothing is wider than the window", g.evaluate("(() => { const c = document.querySelector('#modalCard .m-content'); return c.scrollWidth <= c.clientWidth + 1 && document.querySelector('#modalCard').getBoundingClientRect().right <= innerWidth; })()"))
    g.click("#modalCard button:text-is('Hide')")
    g.screenshot(path=f"{O}/share-{PART}.png")
    g.check("#modalCard label:has-text('tiny') input")
    ok("a second model", until(lambda: config.load()["shared_models"] == [f"{pid}|qwen-x", f"{pid}|tiny"]), config.load()["shared_models"])
    g.click("#modalCard button:text-is('New key')")
    g.click("dialog.ask .btn.danger")
    ok("a new key, after asking", until(lambda: share.key() != key))
    g.wait_for_timeout(300)
    g.click("#modalCard [role=switch]")
    ok("off again", until(lambda: not share.running() and "API key" not in card()), card())
    ok("no errors on the page", not errors, errors)
    b.close()
print(f"{bad} failed" if bad else "all good", flush=True)
os._exit(bool(bad))
