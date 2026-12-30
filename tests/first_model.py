"""A new user without any model: choose one, answer the questions while it downloads, and talk to it. Made-up Hugging Face and engine."""
import hashlib
import json
import os
import re
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

os.environ["RIO_HOME"] = H = sys.argv[1]
part, O = sys.argv[2], sys.argv[3]
sys.path.insert(0, ".")
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from desktop import catalogue, chats, config, local_server, server
from desktop.runtime import RUNTIME

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{part}: {name}", "" if cond else str(extra)[:600], flush=True)


s = lambda t: struct.pack("<Q", len(t)) + t.encode()
DATA = b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + s("general.architecture") + struct.pack("<I", 8) + s("llama") + bytes(i % 251 for i in range(1000)) * 4000
SIZES = {"unsloth/Qwen3.5-9B-GGUF": len(DATA), "unsloth/Qwen3.6-35B-A3B-GGUF": 90 * 10**9, "unsloth/Qwen3.5-4B-GGUF": len(DATA), "google/Other-GGUF": len(DATA)}
go = threading.Event()                          # the download stops halfway until the test lets it go on


class Hub(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def out(self, data):
        b = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlsplit(self.path); p = unquote(u.path)
        info = lambda r: {"id": r, "sha": "c0ffee", "downloads": 9, "gguf": {"architecture": "llama", "context_length": 65536}}
        if p == "/api/models":
            return self.out([info(r) for r in SIZES if parse_qs(u.query).get("search", [""])[0].lower() in r.lower()])
        if m := re.fullmatch(r"/api/models/([^/]+/([^/]+)-GGUF)/tree/c0ffee", p):
            return self.out([{"path": f"{m[2]}-Q4_K_M.gguf", "size": SIZES[m[1]], "lfs": {"oid": hashlib.sha256(DATA).hexdigest()}}])
        if m := re.fullmatch(r"/api/models/([^/]+/[^/]+)", p):
            return self.out(info(m[1])) if m[1] in SIZES else self.send_error(404)
        self.send_response(200); self.send_header("Content-Length", str(len(DATA))); self.end_headers()
        self.wfile.write(DATA[:len(DATA) // 2]); self.wfile.flush(); go.wait(100); self.wfile.write(DATA[len(DATA) // 2:])


hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
threading.Thread(target=hub.serve_forever, daemon=True).start()
catalogue.HUB = f"http://127.0.0.1:{hub.server_port}"
catalogue.pc = lambda: {"memory": 32 * 10**9, "graphics": 8 * 10**9, "free": 300 * 10**9}
with __import__("socket").socket() as free:                    # a port of its own: other tests start their engines at the same time
    free.bind(("127.0.0.1", 0))
    sys.modules["desktop.runtime"]._free_port = lambda *a, port=free.getsockname()[1]: port
RUNTIME._ensure_llama = lambda: sys.executable
RUNTIME._pick_device = lambda exe: (None, 0)
local_server.on_this_pc = lambda: ""
RUNTIME.downloaded_args = lambda exe, model, port: [sys.executable, str(Path("tests/catalogue.py")), "engine", str(port), RUNTIME.model, "-c", "1"]
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
state = lambda: c.get("/api/state").json()

ok("no model at first, and none is built in", state()["default_model"]["model"] == "" and state()["providers"] == [])

try:
    RUNTIME.ensure(threading.Event(), ""); ok("says there is no model", False)
except RuntimeError as exc:
    ok("says there is no model", "Choose one" in str(exc), exc)
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Many", ["a", "b"])["id"]
ok("of a long list the user picks", state()["default_model"]["model"] == "")
config.edit_provider(p, models=["only"]); ok("one model of a provider is used", state()["default_model"] == {"provider": p, "model": "only"})
config.remove_provider(p)
old = chats.new_chat(H, "rio", "rio")
ok("an old chat with Rio 9B opens", c.get(f"/api/chats/{old['id']}").status_code == 200)
chats.remove_chat(old["id"])

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]
with sync_playwright() as pw:
    br = pw.chromium.launch(channel="msedge", headless=True)
    size = {"width": 1300, "height": 850} if part == "pc" else {"width": 390, "height": 800}
    g = br.new_context(viewport=size, has_touch=part == "phone", is_mobile=part == "phone").new_page()
    g.set_default_timeout(12000); errors = []; g.on("pageerror", lambda e: errors.append(str(e)))
    url = f"http://127.0.0.1:{port}/#t={server.TOKEN}"
    fits = lambda: g.evaluate("document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.meet > *')].every(e => e.scrollWidth <= e.clientWidth + 1)")
    g.goto(url); g.wait_for_selector(".choose .card")
    ok("asks for a model first, with only those that fit", g.locator(".choose .card .nm").all_inner_texts() == ["Qwen3.5-9B-GGUF", "Qwen3.5-4B-GGUF"], g.locator(".choose .card .nm").all_inner_texts())
    g.screenshot(path=f"{O}/choose-{part}.png"); ok("the choice fits the screen", fits())
    # with an own provider: Settings opens, and without one it comes back
    g.locator(".choose-other button").click(); g.wait_for_selector("#modal:not(.hidden) .add-provider"); g.locator("#modal .m-head .icon-btn").click()
    g.wait_for_selector(".choose .card"); ok("comes back when nothing was added", True)
    g.fill(".choose input[type=search]", "other"); g.wait_for_selector(".choose .card:has-text('Other-GGUF')"); ok("all of Hugging Face can be searched", True)
    # later
    g.get_by_role("button", name="Not now").click(); g.wait_for_selector(".meet-reply"); ok("the questions also work without a model", "don't have a model" in g.locator(".meet-talk").inner_text())
    g.reload(); g.wait_for_selector(".choose .card")
    g.locator(".card:has-text('Qwen3.5-9B') .btn.primary").click()
    g.wait_for_selector(".meet-reply"); g.wait_for_selector(".meet-get:not(.hidden)")
    ok("the questions start while it downloads", "still downloading" in g.locator(".meet-talk").inner_text() and "Qwen3.5-9B-Q4_K_M" in g.locator(".meet-get").inner_text(), g.locator(".meet").inner_text())
    ok("it becomes the model for new chats", config.load()["default_model"] == {"provider": "downloads", "model": "Qwen3.5-9B-Q4_K_M"})
    g.fill(".meet-send .ask-in", "Nova"); g.get_by_role("button", name="Continue", exact=True).click(); g.wait_for_selector("text=what should I call you")
    g.wait_for_timeout(2500); g.screenshot(path=f"{O}/questions-{part}.png"); ok("the questions fit the screen", fits())
    # closed in the middle: the same place, and the choice isn't asked again
    g.reload(); g.wait_for_selector(".meet-get:not(.hidden)"); ok("after a restart it goes on where it was", g.locator(".choose").count() == 0 and "Nova" in g.locator(".meet-talk").inner_text())
    g.get_by_role("button", name="Skip for now").click(); g.locator("dialog.ask .primary").click(); g.wait_for_selector(".meet", state="detached")
    g.wait_for_selector("#runtimeNote:has-text('Qwen3.5-9B-Q4_K_M')")
    g.fill("#input", "hello"); g.locator("#sendBtn").click(); g.wait_for_selector("text=isn't ready yet")
    ok("a message waits for the model", g.input_value("#input") == "hello" and not chats.list_saved())
    g.screenshot(path=f"{O}/home-{part}.png")
    early = c.post("/api/chats", json={}).json()
    try:
        RUNTIME.ensure(threading.Event(), early["model"]); ok("the engine says how far it is", False)
    except RuntimeError as exc:
        ok("the engine says how far it is", re.search(r"\d+% is downloaded", str(exc)), exc)
    c.delete(f"/api/chats/{early['id']}")
    go.set()
    g.wait_for_selector("#runtimeNote:has-text('loads when you send a message')", timeout=20000); ok("then it is ready", True)
    g.locator("#sendBtn").click(); g.wait_for_selector("text=I am Qwen3.5-9B-Q4_K_M", timeout=30000); ok("and answers", True)
    # no model left
    c.delete("/api/catalogue/Qwen3.5-9B-Q4_K_M"); g.reload(); g.wait_for_selector("#runtimeNote:has-text('There is no model yet')")
    g.locator("#runtimeNote button").click(); g.wait_for_selector(".choose .card"); ok("without a model there is a button for it", True)
    ok("no errors in the page", not errors, errors)
    br.close()
RUNTIME.stop()
print("PASS" if not bad else f"{bad} FAIL"); sys.stdout.flush(); os._exit(bool(bad))
