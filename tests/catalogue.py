"""The model catalogue: finding, downloading, pausing, checking, loading one at a time, deleting. Made-up Hugging Face and engine."""
import hashlib
import json
import os
import re
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

if sys.argv[1] == "engine":                    # the made-up llama-server: engine <port> <name>
    class Engine(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def send(self, body, kind="application/json"):
            self.send_response(200); self.send_header("Content-Type", kind); self.end_headers(); self.wfile.write(body.encode())
        def do_GET(self): self.send(json.dumps({"status": "ok", "data": [], "modalities": {}}))
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send("".join(f"data: {json.dumps(d)}\n\n" for d in ({"choices": [{"delta": {"content": f"I am {sys.argv[3]}"}}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]})) + "data: [DONE]\n\n", "text/event-stream")
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), Engine).serve_forever()

os.environ["RIO_HOME"] = H = sys.argv[1]
O = sys.argv[2]
sys.path.insert(0, ".")
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from desktop import catalogue, config, engine, local_server, notices, phone, server
from desktop.runtime import RUNTIME

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


def until(cond, limit=20):
    t = time.time()
    while time.time() - t < limit:
        if cond():
            return True
        time.sleep(.05)
    return False


# ---------------------------------------------------------------- the made-up Hugging Face
def gguf(arch, size, seed=1):
    s = lambda t: struct.pack("<Q", len(t)) + t.encode()
    head = b"GGUF" + struct.pack("<IQQ", 3, 0, 4) + s("general.architecture") + struct.pack("<I", 8) + s(arch) \
        + s("general.tags") + struct.pack("<IIQ", 9, 8, 2) + s("a") + s("bb") + s(f"{arch}.context_length") + struct.pack("<II", 4, 65536) \
        + s("x.y") + struct.pack("<If", 6, 1.5)
    return head + bytes((i * seed) % 251 for i in range(1000)) * (size // 1000)


MB = 1 << 20
FILES = {
    "Qwen/Tiny-GGUF": {"tiny-Q4_K_M.gguf": gguf("llama", 3 * MB), "tiny-Q8_0.gguf": gguf("llama", 6 * MB, 3), "mmproj-F16.gguf": gguf("clip", MB), "dspark/dspark-tiny-Q4_K_M.gguf": gguf("llama", MB)},
    "unsloth/Split-GGUF": {"Q4_K_M/split-Q4_K_M-00001-of-00002.gguf": gguf("llama", 2 * MB), "Q4_K_M/split-Q4_K_M-00002-of-00002.gguf": gguf("llama", 2 * MB, 5), "Q2_K/split-Q2_K-00001-of-00002.gguf": gguf("llama", MB)},
    "google/Odd-GGUF": {"odd-Q4_K_M.gguf": gguf("neverheardof", 2 * MB)},
    "google/Broken-GGUF": {"broken-Q4_K_M.gguf": gguf("llama", 2 * MB, 7)},
    "nvidia/Huge-GGUF": {"huge-Q4_K_M.gguf": gguf("llama", MB)},
    "google/Gated-GGUF": {"g-Q4_K_M.gguf": gguf("llama", MB)},
    "someone/Stranger-GGUF": {"stranger-Q4_K_M.gguf": gguf("llama", MB)},
}
state = {"slow": 0, "ranges": [], "cut": 0, "damage": True}


class Hub(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def out(self, data):
        b = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def info(self, repo):
        return {"id": repo, "sha": "c0ffee", "gated": "auto" if "Gated" in repo else False, "downloads": 1234, "likes": 5, "pipeline_tag": "text-generation",
                "gguf": {"architecture": "llama", "context_length": 65536, "total": 1}}

    def do_GET(self):
        u = urlsplit(self.path); p = unquote(u.path)
        if p == "/api/models":
            q = parse_qs(u.query).get("search", [""])[0].lower()
            return self.out([self.info(r) for r in FILES if q in r.lower()])
        if m := re.fullmatch(r"/api/models/([^/]+/[^/]+)/tree/c0ffee", p):
            return self.out([{"path": f, "size": 90 * 10**9 if "huge" in f else len(d), "lfs": {"oid": hashlib.sha256(d).hexdigest()}} for f, d in FILES[m[1]].items()])
        if m := re.fullmatch(r"/api/models/([^/]+/[^/]+)", p):
            return self.out(self.info(m[1])) if m[1] in FILES else self.send_error(404)
        m = re.fullmatch(r"/([^/]+/[^/]+)/resolve/c0ffee/(.+)", p)
        data, at = FILES[m[1]][m[2]], 0
        if "broken" in m[2] and state["damage"]:
            data = data[:-1] + b"!"
        if r := self.headers.get("Range"):
            at = int(r[6:-1]); state["ranges"].append(at)
        self.send_response(206 if at else 200); self.send_header("Content-Length", str(len(data) - at)); self.end_headers()
        try:
            for i in range(at, len(data), 1 << 18):
                self.wfile.write(data[i:i + (1 << 18)]); time.sleep(state["slow"])
                if state["cut"] and i - at > MB:
                    state["cut"] -= 1
                    return self.connection.close()
        except OSError:
            pass


hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
threading.Thread(target=hub.serve_forever, daemon=True).start()
catalogue.HUB = f"http://127.0.0.1:{hub.server_port}"
catalogue.pc = lambda: {"memory": 64 * 10**9, "graphics": 8 * 10**9, "free": 300 * 10**9}
with __import__("socket").socket() as free:                    # a port of its own: other tests start their engines at the same time
    free.bind(("127.0.0.1", 0))
    sys.modules["desktop.runtime"]._free_port = lambda *a, port=free.getsockname()[1]: port
RUNTIME._ensure_llama = lambda: sys.executable
RUNTIME._pick_device = lambda exe: (None, 0)
real_args = RUNTIME.downloaded_args
RUNTIME.args = lambda exe, model, port, mtp=True: [sys.executable, __file__, "engine", str(port), "rio", "-c", "1"]
RUNTIME.downloaded_args = lambda exe, model, port: [sys.executable, __file__, "engine", str(port), RUNTIME.model, *real_args(exe, model, port)[1:]]
RUNTIME._rio_file = lambda: "rio.gguf"
phone._key = "P" * 43
config.update(introduction="done", learn=False, permission_mode="ask", user_name="Zed", mode="chat")
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
mine = lambda: {m["id"]: m for m in c.get("/api/catalogue/mine").json()["models"]}
get = lambda repo, file: c.post("/api/catalogue", json={"repo": repo, "file": file})
find = lambda q="", more="": {m["id"]: m for m in c.get(f"/api/catalogue?q={q}{more}").json()["models"]}

# ---------------------------------------------------------------- finding
r = find()
ok("only known publishers", "someone/Stranger-GGUF" not in r and "Qwen/Tiny-GGUF" in r, list(r))
ok("unknown ones when asked", find(more="&everyone=true")["someone/Stranger-GGUF"]["known"] is False)
v = r["Qwen/Tiny-GGUF"]["versions"]
ok("helper files are no models", [x["quant"] for x in v] == ["Q4_K_M", "Q8_0"] and r["Qwen/Tiny-GGUF"]["best"] == "tiny-Q4_K_M", v)
ok("parts count as one, incomplete ones not at all", [x["file"] for x in r["unsloth/Split-GGUF"]["versions"]] == ["Q4_K_M/split-Q4_K_M"], r["unsloth/Split-GGUF"])
ok("too big is said", r["nvidia/Huge-GGUF"]["versions"][0]["fit"] == "big")
ok("gated is said", r["google/Gated-GGUF"]["gated"] and not r["google/Gated-GGUF"]["versions"])
f = catalogue.fit
ok("labels", (f(5e9, "x-8B"), f(18e9, "x-31B"), f(20e9, "x-35B-A3B"), f(70e9, "x-A3B"), f(53e9, "x")) == ("good", "slow", "good", "big", "big"))
ok("no download of too big, gated, unknown or made-up ones", [get(*a).status_code for a in (("nvidia/Huge-GGUF", "huge-Q4_K_M"), ("google/Gated-GGUF", "g-Q4_K_M"), ("Qwen/Nope", "x"), ("../..", "x"), ("Qwen/Tiny-GGUF", "../x"))] == [400] * 5)

# ---------------------------------------------------------------- downloading
state["slow"] = .15
get("Qwen/Tiny-GGUF", "tiny-Q4_K_M"); get("unsloth/Split-GGUF", "Q4_K_M/split-Q4_K_M")
ok("one at a time", until(lambda: mine()["tiny-Q4_K_M"]["done"] > MB) and mine()["split-Q4_K_M"]["state"] == "waiting", mine())
ok("not twice", get("Qwen/Tiny-GGUF", "tiny-Q4_K_M").status_code == 400)
ok("not usable before it is complete", "downloads" not in [p["id"] for p in config.providers()])
c.post("/api/catalogue/tiny-Q4_K_M/pause")
ok("pause", until(lambda: mine()["tiny-Q4_K_M"]["state"] == "paused"))
ok("the next one starts", until(lambda: mine()["split-Q4_K_M"]["state"] == "ready"), mine())
have = mine()["tiny-Q4_K_M"]["done"]; state["slow"] = 0; state["cut"] = 1; state["ranges"].clear()
c.post("/api/catalogue/tiny-Q4_K_M/resume")
ok("continues where it stopped, also after a broken connection", until(lambda: mine()["tiny-Q4_K_M"]["state"] == "ready", 40) and state["ranges"][0] == have, (have, state, mine()))
d = catalogue.FOLDER / "tiny-Q4_K_M" / "tiny-Q4_K_M.gguf"
ok("the file is right", d.read_bytes() == FILES["Qwen/Tiny-GGUF"]["tiny-Q4_K_M.gguf"])
ok("both parts are there", len(list((catalogue.FOLDER / "split-Q4_K_M").glob("*.gguf"))) == 2 and catalogue.path("split-Q4_K_M").name.endswith("00001-of-00002.gguf"))
ok("the context comes from the file", (mine()["tiny-Q4_K_M"]["most"], mine()["tiny-Q4_K_M"]["context"]) == (65536, 32768))
ok("told when ready", any(n["title"] == "Model ready" for n in notices.since(0)))
get("google/Broken-GGUF", "broken-Q4_K_M")
ok("a damaged file is thrown away", until(lambda: mine()["broken-Q4_K_M"]["state"] == "error") and "damaged" in mine()["broken-Q4_K_M"]["error"] and not any((catalogue.FOLDER / "broken-Q4_K_M").iterdir()), mine()["broken-Q4_K_M"])
state["damage"] = False; c.post("/api/catalogue/broken-Q4_K_M/resume")
ok("and downloads well the next time", until(lambda: mine()["broken-Q4_K_M"]["state"] == "ready"), mine()["broken-Q4_K_M"])
real, catalogue.knows = catalogue.knows, lambda a: a != "neverheardof"
get("google/Odd-GGUF", "odd-Q4_K_M")
ok("a kind the engine can't run stops at once", until(lambda: mine()["odd-Q4_K_M"]["state"] == "error") and "can't run" in mine()["odd-Q4_K_M"]["error"], mine()["odd-Q4_K_M"])
catalogue.knows = real
items = config.downloads(); items.append({**items[0], "id": "half", "file": "tiny-Q8_0", "state": "downloading", "size": 1, "parts": []}); config.save_downloads(items)
catalogue.after_restart()
ok("goes on after RioFlow was closed", until(lambda: mine()["half"]["state"] == "ready"), mine()["half"])
ok("deleting", c.delete("/api/catalogue/half").status_code == 200 and "half" not in mine() and c.delete("/api/catalogue/nope").status_code == 404)

# ---------------------------------------------------------------- running, one at a time
def chat(model, provider="downloads"):
    cid = c.post("/api/chats", json={"provider": provider, "model": model}).json()["id"]
    return cid, say(cid)


def say(cid):
    c.post(f"/api/chats/{cid}/send", json={"text": "hi"})
    until(lambda: not engine.is_active(cid), 40)
    return engine.load_chat(cid)["messages"][-1].get("content", "")


a, said = chat("tiny-Q4_K_M")
ok("a downloaded model answers", said == "I am tiny-Q4_K_M" and RUNTIME.holds("tiny-Q4_K_M"), (said, RUNTIME.status))
first = RUNTIME.proc
arg = first.args
ok("with its own settings", all(x in arg for x in ("--jinja", "32768")) and "--chat-template-file" not in arg and str(d) in arg, arg)
b, said = chat("split-Q4_K_M")
ok("another takes its place, never beside it", said == "I am split-Q4_K_M" and first.poll() is not None, said)
_, said = chat("rio", "rio")
ok("RioFlow's own model comes back the same way", said == "I am rio" and RUNTIME.model == "rio", said)
ok("the first chat still works", say(a) == "I am tiny-Q4_K_M")
ok("context size", c.post("/api/providers/downloads/context", json={"size": 16384, "model": "tiny-Q4_K_M"}).json() == {"size": 16384, "max": 65536} and say(a) and "16384" in RUNTIME.proc.args
   and c.post("/api/providers/downloads/context", json={"size": 99999999, "model": "tiny-Q4_K_M"}).status_code == 400)
RUNTIME.unload(); local_server.on_this_pc = lambda: "Swift"
c.post(f"/api/chats/{a}/send", json={"text": "hi"}); until(lambda: not engine.is_active(a))
ok("never beside another model server", RUNTIME.proc is None and RUNTIME.status["state"] == "idle", RUNTIME.status)
local_server.on_this_pc = lambda: ""
ok("two downloaded models never take turns for a helper", (config.update(helper_model={"provider": "downloads", "model": "split-Q4_K_M"}), engine.helper_model(engine.load_chat(a)))[1]["model"] == "tiny-Q4_K_M")
config.update(helper_model={})
c.patch("/api/models", json={"provider": "downloads", "model": "split-Q4_K_M", "default": True})
ok("can be the default", config.default_model()["model"] == "split-Q4_K_M")
say(b); c.delete("/api/catalogue/split-Q4_K_M")
ok("deleting a loaded one lets go of it first", RUNTIME.proc is None and not (catalogue.FOLDER / "split-Q4_K_M").exists() and config.default_model()["provider"] == "rio")
ok("its chat still opens and says what is wrong", c.get(f"/api/chats/{b}").status_code == 200 and "no longer on this PC" in (say(b), str(engine.RUNS[b].events))[1], engine.RUNS[b].events)
ok("the built-in ones can't be edited", c.delete("/api/providers/downloads").status_code == 400)

# ---------------------------------------------------------------- the window, on the PC and on a phone
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error"))
threading.Thread(target=srv.run, daemon=True).start()
until(lambda: srv.started)
port = srv.servers[0].sockets[0].getsockname()[1]
with sync_playwright() as pw:
    br = pw.chromium.launch(channel="msedge", headless=True)
    for part, size in (("pc", {"width": 1300, "height": 850}), ("phone", {"width": 390, "height": 800})):
        pg = br.new_context(viewport=size, has_touch=part == "phone", is_mobile=part == "phone").new_page()
        pg.set_default_timeout(9000); errors = []; pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}"); pg.wait_for_selector("#composerModel span")
        if part == "phone" and not pg.locator("#openCatalogue").is_visible():
            pg.locator("#expandSide").click()
        pg.locator("#openCatalogue").click()
        pg.wait_for_selector(".cat .card:has-text('Huge-GGUF')")
        ok(f"{part}: labels and limits", pg.locator(".card:has-text('Huge-GGUF') button").is_disabled() and pg.locator(".card:has-text('Gated-GGUF')").inner_text().count("signed up") == 1)
        pg.locator(".cat input[type=search]").fill("tiny")
        until(lambda: pg.locator(".cat .card:has-text('Huge-GGUF')").count() == 0)
        state["slow"] = .2
        pg.locator(".card:has-text('Tiny-GGUF') select").select_option("tiny-Q8_0"); pg.locator(".card:has-text('Tiny-GGUF') button").click()
        row = pg.locator(".card", has=pg.locator(".nm", has_text="tiny-Q8_0")).first
        row.get_by_role("button", name="Pause", exact=True).click(); row.get_by_role("button", name="Continue", exact=True).wait_for()
        pg.screenshot(path=f"{O}/catalogue-{part}.png")
        ok(f"{part}: nothing sticks out", pg.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.cat .m-content').scrollWidth <= document.querySelector('.cat .m-content').clientWidth"))
        state["slow"] = 0; row.get_by_role("button", name="Continue", exact=True).click(); row.get_by_role("button", name="Use", exact=True).click(timeout=15000)
        ok(f"{part}: use it in this chat", until(lambda: "tiny-Q8_0" in pg.locator("#composerModel").inner_text() or pg.wait_for_timeout(50), 5), (pg.locator("#composerModel").inner_text(), pg.locator("#toast").inner_text(), pg.evaluate("JSON.stringify([S.draft, S.state.providers.map(p=>[p.id,p.models]), $(\"#modal\").className])")))
        pg.locator("#input").fill("hello"); pg.keyboard.press("Enter") if part == "pc" else pg.locator("#sendBtn").click()
        ok(f"{part}: it answers", until(lambda: pg.locator("text=I am tiny-Q8_0").count() or pg.wait_for_timeout(100), 30))
        pg.evaluate("openCatalogue()"); row.get_by_role("button", name="Delete", exact=True).click(); pg.locator("dialog button:has-text('Delete')").click()
        ok(f"{part}: delete", until(lambda: "tiny-Q8_0" not in mine() or pg.wait_for_timeout(50)))
        ok(f"{part}: no errors in the page", not errors, errors)
    br.close()
RUNTIME.stop()
print("PASS" if not bad else f"{bad} FAIL"); sys.stdout.flush(); os._exit(bool(bad))
