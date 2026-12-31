"""Accounts: the owner of the PC is the admin, everyone else sees only their own chats and can't reach the PC. Made-up people, chats and model."""
import json
import os
import re
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
from pathlib import Path

# what an older RioFlow left behind: a chat without an owner, and a device without a person
Path(H, "chats").mkdir(parents=True)
Path(H, "chats", "aaaaaaaaaaaa.json").write_text(json.dumps({"id": "aaaaaaaaaaaa", "title": "ADMINTITLE", "created": 1, "updated": time.time(), "provider": "downloads", "model": "Small-4B", "cwd": H,
    "messages": [{"role": "user", "content": "ADMINSECRET plans"}, {"role": "assistant", "content": "ok"}], "todos": [], "effort": "low", "mode": "chat"}))
import hashlib
Path(H, "devices.json").write_text(json.dumps([{"id": "old1", "name": "Old laptop", "added": 1, "key": hashlib.sha256(b"oldkey").hexdigest()}]))

from fastapi.testclient import TestClient

import agent.tools as base
from desktop import chats, config, devices, engine, identity, learn, memory, notices, people, phone, prompts, providers, server, tools

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
phone._key = "P" * 43
phone.addresses = lambda: {"home": "192.0.2.7", "away": ""}
config.update(introduction="done", learn=False, permission_mode="auto", mode="code", instructions="ADMININSTRUCTIONS", default_cwd=H,
              providers=[{"id": "cloud", "preset": "x", "label": "Cloud", "kind": "openai", "base_url": "https://cloud.example/v1", "models": ["big"], "launch": ""}])
identity.put("user_name", "ADMINNAME"); identity.put("ai_name", "RioFlow"); identity.put("personality", "ADMINSOUL")
memory.add("ADMINFACT about boats")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:700], flush=True)


def until(cond, limit=20):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(.05)
    return False


client = lambda key: TestClient(server.app, base_url="https://127.0.0.1", headers={"x-rio-token": key})
admin, nobody = client(server.TOKEN), client("")
sign = lambda name, pw, dev="Test phone": nobody.post("/api/sign-in", json={"person": name, "password": pw, "name": dev})

# ---- what was there is the admin's
s = admin.get("/api/state").json()
ok("the old chats are the admin's", [c["title"] for c in s["chats"]] == ["ADMINTITLE"] and s["me"]["admin"] and s["settings"]["user_name"] == "ADMINNAME")
ok("the phone and the old laptop too", all(client(k).get("/api/state").json()["me"]["admin"] for k in ("P" * 43, "oldkey")))

# ---- making accounts, signing in
ok("a short password is refused", admin.post("/api/people", json={"name": "Ana", "password": "1234567"}).status_code == 400 and not people.public())
ana = admin.post("/api/people", json={"name": "Ana", "password": "apple-pie-1"}).json()["id"]
ben = admin.post("/api/people", json={"name": "Ben", "password": "banana-bread-2", "online": True}).json()["id"]
ok("no two with one name", admin.post("/api/people", json={"name": " ana ", "password": "apple-pie-1"}).status_code == 400)
A, B = (client(sign(n, p).json()["key"]) for n, p in (("ana", "apple-pie-1"), ("Ben", "banana-bread-2")))
raw = Path(H, "people.json").read_text() + Path(H, "devices.json").read_text()
ok("no password or key on the disk", "apple" not in raw and A.headers["x-rio-token"] not in raw)
wrong = [sign("Ben", "nope-nope-nope") for _ in range(5)]
ok("guessing locks the name for a while", {r.status_code for r in wrong} == {400} and "Too many" in sign("Ben", "banana-bread-2").json()["error"])
ok("the others can still sign in", sign("Ana", "apple-pie-1").status_code == 200)
ok("a wrong name and a wrong password sound the same", sign("Zoe", "whatever-1").json() == wrong[0].json())
ok("nonsense is refused", all(nobody.post("/api/sign-in", json=b).status_code == 400 for b in ({}, {"person": None, "password": None}, {"person": ["Ana"], "password": ["apple-pie-1"]}, {"person": "", "password": ""}, {"person": "Ana", "password": "x" * 10 ** 6})))
people._wrong.clear()

# ---- a made-up model that records what it is sent
sent, plan = [], []


def fake(provider, model, system, messages, tools_, cancel, effort):
    sent.append({"system": system, "tools": [t["function"]["name"] for t in tools_], "messages": json.dumps(messages)})
    step = plan.pop(0) if plan else "fine"
    if isinstance(step, str):
        yield step
        return {"role": "assistant", "content": step}
    return {"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}{len(sent)}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(step)]}
    yield


providers.stream_turn = fake
providers.context_window = lambda *a: 0
providers.RUNTIME.holds = lambda model: True              # as after a real reply


def talk(who, cid, text, *steps):
    plan[:] = steps
    had = len(chats.load_chat(cid)["messages"])
    r = who.post(f"/api/chats/{cid}/send", json={"text": text})
    assert r.status_code == 200, r.text
    assert until(lambda: not engine.is_active(cid))
    return [m["content"] for m in chats.load_chat(cid)["messages"][had:] if m["role"] == "tool"]


r = A.post("/api/chats", json={"cwd": "C:/Windows", "mode": "code"}).json()
a = r["id"]
b = B.post("/api/chats", json={}).json()["id"]
ok("a chat of their own: talk only, not in a folder they choose", chats.load_chat(a)["mode"] == "chat" and chats.load_chat(a)["cwd"] != "C:/Windows" and r["cwd"] == "" and chats.owner(a) == ana)
talk(A, a, "ANASECRET birthday")
talk(B, b, "BENSECRET garden")
memory.add("ANAFACT likes tea", ana)

# ---- the lists
lists = {who: "".join(c.get(p).text for p in ("/api/state", "/api/chats", "/api/chats/find?q=secret", "/api/memory")) for who, c in (("admin", admin), ("ana", A), ("ben", B))}
ok("everyone sees their own", "ADMINSECRET" in lists["admin"] and "ANASECRET" in lists["ana"] and "ANAFACT" in lists["ana"] and "BENSECRET" in lists["ben"])
ok("and nothing of the others", not re.search("ANASECRET|BENSECRET|ANAFACT", lists["admin"]) and not re.search("ADMIN|BENSECRET", lists["ana"]) and not re.search("ADMIN|ANA", lists["ben"]), lists["ana"])
ok("the agents screen too", [x["id"] for x in admin.get("/api/agents").json()["agents"]] == ["aaaaaaaaaaaa"])
ok("the state gives away no path, address or key", not re.search(r"cloud\.example|192\.0\.2|people|" + re.escape(json.dumps(H)[1:-1]), A.get("/api/state").text.replace('"people":[]', "")), A.get("/api/state").text)

# ---- every door, for a member and for the chats of someone else
def all_routes(rs):
    for r in rs:
        if hasattr(r, "methods") and getattr(r, "path", "").startswith("/api"):
            yield r
        elif hasattr(r, "routes") or hasattr(r, "original_router"):
            yield from all_routes(getattr(r, "original_router", r).routes)


routes = sorted({(m, r.path) for r in all_routes(server.app.routes) for m in r.methods if m not in ("HEAD", "OPTIONS")})
OPEN = {"/api/pair", "/api/sign-in"}
of_chat = [(m, p) for m, p in routes if "{cid}" in p]
ok("Ben's chat has its automatic name", until(lambda: chats.load_chat(b).get("titled") != "first"))          # RioFlow writes it a moment after the reply
before = Path(H, "chats", "aaaaaaaaaaaa.json").read_bytes(), Path(H, "chats", f"{b}.json").read_bytes()
fill = lambda p, cid: re.sub(r"\{[^}]+\}", "x", p.replace("{cid}", cid))
got = [(m, p, w, A.request(m, fill(p, w), json={} if m != "GET" else None).status_code) for m, p in of_chat for w in ("aaaaaaaaaaaa", b, "AAAAAAAAAAAA", b.upper(), "ffffffffffff")]
ok(f"Ana gets into none of the others' chats ({len(got)} tries)", len(of_chat) >= 20 and all(s in (403, 404) for *_, s in got), [g for g in got if g[3] not in (403, 404)])
got = [(m, p, admin.request(m, fill(p, b), json={} if m != "GET" else None).status_code) for m, p in of_chat]
ok("the admin's RioFlow doesn't open theirs either", all(s == 404 for *_, s in got), got)
ok("and nothing was changed", before == (Path(H, "chats", "aaaaaaaaaaaa.json").read_bytes(), Path(H, "chats", f"{b}.json").read_bytes()))
shut = [(m, p, A.request(m, fill(p, a), json={} if m != "GET" else None).status_code) for m, p in routes if p not in OPEN and not people.may(m, fill(p, a))]
ok(f"{len(shut)} of {len(routes)} doors are the admin's alone", len(shut) > 60 and all(s == 403 for *_, s in shut), [x for x in shut if x[2] != 403])
must = {"/api/settings", "/api/people", "/api/people/x", "/api/providers", "/api/mcp", "/api/mail", "/api/remote/start", "/api/browser/info", "/api/notes", "/api/tasks", "/api/phone/connect", "/api/identity", "/api/agents", f"/api/chats/{a}/skywave", f"/api/chats/{a}/open", f"/api/chats/{a}/undo"}
ok("among them all that touch the PC", all(any(fill(p, a) == x for _, p, _ in shut) or x == "/api/settings" for x in must) and A.get("/api/settings").status_code == 403, must - {fill(p, a) for _, p, _ in shut})
odd = [A.get(p).status_code for p in ("/api/chats/find/../aaaaaaaaaaaa", "/api//chats/aaaaaaaaaaaa", "/api/chats/aaaaaaaaaaaa/", "/api/chats/%61aaaaaaaaaaa", "/api/chats/find%2f..%2faaaaaaaaaaaa", "/api/chats/aaaaaaaaaaaa%00")]
ok("odd addresses don't help", all(x >= 400 for x in odd), odd)
ok("only their own preferences", A.patch("/api/settings", json={"permission_mode": "auto"}).status_code == 400 and A.patch("/api/settings", json={"effort": "low", "learn": False}).status_code == 200
   and A.get("/api/state").json()["settings"]["effort"] == "low" and config.load()["effort"] != "low" and B.get("/api/state").json()["settings"]["effort"] == "medium")
ok("a chat can't be moved to a folder", A.patch(f"/api/chats/{a}", json={"cwd": H, "title": "Mine", "owner": "", "mode": "code"}).status_code == 200 and (lambda c: c["owner"] == ana and c["mode"] == "chat" and c["title"] == "Mine" and Path(c["cwd"]) == people.folder(ana))(chats.load_chat(a)))

# ---- online models cost the admin money
ok("online models only for whom the admin chose", A.post("/api/chats", json={"provider": "cloud", "model": "big"}).status_code == 400 and A.patch(f"/api/chats/{a}", json={"provider": "cloud", "model": "big"}).status_code == 400
   and [p["id"] for p in A.get("/api/state").json()["providers"]] == ["downloads"] and B.patch(f"/api/chats/{b}", json={"provider": "cloud", "model": "big"}).status_code == 200)
admin.patch(f"/api/people/{ben}", json={"online": False})
ok("and taken back at once", B.post(f"/api/chats/{b}/send", json={"text": "hi"}).status_code == 400)
B.patch(f"/api/chats/{b}", json={"provider": "downloads", "model": "Small-4B"})

# ---- what the model is told and may do
last = [x for x in sent if "ANASECRET" in x["messages"]][-1]
ok("nothing of the admin's goes to the model", "ADMIN" not in last["system"] and "Ana" in last["system"] and H not in last["system"], last["system"])
ok("tools that can't reach the PC", set(last["tools"]) == set(tools.MEMBER_TOOLS), last["tools"])
victim = Path(H, "private.txt"); victim.write_text("FILESECRET")
SHELLED = Path(H, "ran.txt")
steps = [[("Bash", {"command": f"echo x > {SHELLED.as_posix()}"}), ("Read", {"file_path": str(victim)}), ("Write", {"file_path": str(victim), "content": "gone"}), ("show_artifact", {"title": "t", "file_path": str(victim)}),
          ("read_chat", {"chat": "aaaaaaaaaaaa"}), ("message_chat", {"chat": "aaaaaaaaaaaa", "message": "hi"}), ("email_search", {"query": "x"}), ("mcp_add_server", {"name": "x", "command": "x"}),
          ("request_sky_wave", {"reason": "x"}), ("start_project", {"name": "x"}), ("own_tool", {"name": "x"}), ("mcp_use_tool", {"tool": "x__y"}), ("schedule_task", {}), ("update_identity", {"field": "ai_name", "value": "Bob"}), ("list_tasks", {})]]
out = talk(A, a, "do it all", *steps)
run = engine.RUNS[a]
ok("asked for anyway: all refused, and nothing shown on the way", len(out) == 15 and all('"error"' in x for x in out) and "FILESECRET" not in json.dumps(run.events, default=str) and not any(e["type"] == "approval" for e in run.events)
   and victim.read_text() == "FILESECRET" and not SHELLED.exists() and identity.get("ai_name") == "RioFlow", out)
out = talk(A, a, "my things", [("save_memory", {"fact": "Ana has a red bike"}), ("recall_memory", {"query": "secret boats bike"}), ("forget_memory", {"text": "ADMINFACT"})])
ok("their memory is theirs", "red bike" in out[1] and "ADMIN" not in out[1] and "BEN" not in out[1] and "red bike" not in json.dumps(memory.load()) and any("ADMINFACT" in f["text"] for f in memory.load()), out)
out = tools.run(tools.ToolContext("aaaaaaaaaaaa", H, print), "recall_memory", {"query": "secret bike"})[0]
ok("also from the admin's side", "ANA" not in out and "red bike" not in out and "BEN" not in out, out)


class Inside(BaseHTTPRequestHandler):
    hits = []
    def log_message(self, *x): pass
    def do_GET(self):
        self.hits.append(self.path); self.send_response(200); self.end_headers(); self.wfile.write(b"INSIDE")


inside = ThreadingHTTPServer(("127.0.0.1", 0), Inside)
threading.Thread(target=inside.serve_forever, daemon=True).start()
at = inside.server_port
out = talk(A, a, "look", [("WebFetch", {"url": u}) for u in (f"http://127.0.0.1:{at}/", f"http://localhost:{at}/", f"http://[::ffff:127.0.0.1]:{at}/", f"http://2130706433:{at}/", f"http://0.0.0.0:{at}/")])
ok("web pages: nothing on this PC", all('"error"' in x for x in out) and not Inside.hits, (out, Inside.hits))
ok("the admin still can", "INSIDE" in tools.run(tools.ToolContext("aaaaaaaaaaaa", H, print), "WebFetch", {"url": f"http://127.0.0.1:{at}/"})[0])
real_ip = base.ipaddress.ip_address
base.ipaddress.ip_address = lambda x: real_ip("93.184.216.34")              # a public address, as far as the check can tell
ok("public pages open", "INSIDE" in base.fetch_url(f"http://127.0.0.1:{at}/", public_only=True)["text"])
base.ipaddress.ip_address = real_ip
ok("addresses of the home network and Tailscale count as inside", not any(real_ip(x).is_global for x in ("192.168.1.5", "10.0.0.1", "100.101.102.103", "169.254.169.254", "fd7a::1", "0.0.0.0")))
art = json.loads(talk(A, a, "draw", [("show_artifact", {"title": "Dot", "kind": "svg", "content": "<svg>ANADRAWING</svg>"})])[0])["artifact"]
ok("their drawing opens for them alone", "ANADRAWING" in A.get(f"/api/artifacts/{art}").text and B.get(f"/api/artifacts/{art}").status_code == 404 and admin.get(f"/api/artifacts/{art}").status_code == 404)

# ---- messages and learning
n0 = notices.latest()
engine.RUNS.clear(); w = notices.Watcher(); w.look(True)
notices.push("done", "RioFlow has finished", "Mine", a); notices.push("needs", "For the admin", "x", "aaaaaaaaaaaa"); notices.push("done", "Model ready", "x")
ok("messages go to whose they are", [n["text"] for n in A.get(f"/api/notices?after={n0}").json()["items"]] == ["Mine"] and B.get(f"/api/notices?after={n0}").json()["items"] == []
   and [n["title"] for n in admin.get(f"/api/notices?after={n0}").json()["items"]] == ["For the admin", "Model ready"] and len(notices.since(n0)) == 2)
learn._keep(json.dumps({"facts": ["The user plays chess on Sundays"], "manner": "likes long poems"}), ana)
ok("what is learned stays with them", any("chess" in f["text"] for f in memory.load(ana)) and not any("chess" in f["text"] for f in memory.load()) and "poems" not in identity.read("SOUL.md"))
ok("learning can be off for one person", not learn._wanted(ana) and learn._wanted(ben))

# ---- leaving
other = client(sign("Ana", "apple-pie-1", "Second").json()["key"])
ok("changing the password needs the old one", A.post("/api/me/password", json={"old": "wrong-wrong", "new": "cherry-tart-3"}).status_code == 400)
ok("and signs the other devices out", A.post("/api/me/password", json={"old": "apple-pie-1", "new": "cherry-tart-3"}).status_code == 200 and other.get("/api/state").status_code == 401 and A.get("/api/state").status_code == 200
   and sign("Ana", "apple-pie-1").status_code == 400 and sign("Ana", "cherry-tart-3").status_code == 200)
ok("signing out", B.post("/api/me/out").status_code == 200 and B.get("/api/state").status_code == 401 and client("oldkey").get("/api/state").status_code == 200)
got = []
phone._adb = lambda *x, **k: got.append(x) or ("List\nabc123 device\n" if x == ("devices",) else "")
phone.config.PROJECT = Path(H); phone.config.BUNDLE = Path(H); Path(H, "phone").mkdir(); Path(H, "phone", "Rio.apk").write_bytes(b"x")
r = admin.post("/api/phone/connect", json={"person": ana})
key = got[-1][got[-1].index("key") + 1]
ok("a phone set up for Ana is Ana's", r.status_code == 200 and re.fullmatch(r"[A-Za-z0-9_-]{43}", key) and client(key).get("/api/state").json()["me"] == {"admin": False, "name": "Ana"}, r.text)
admin.post("/api/phone/connect", json={})
ok("and the admin's stays the admin's", got[-1][got[-1].index("key") + 1] == "P" * 43)
plan[:] = []
stop = threading.Event()
def slow(provider, model, system, messages, tools_, cancel, effort):
    yield "still "
    stop.wait(10)
    return {"role": "assistant", "content": "still here"}
providers.stream_turn = slow
A.post(f"/api/chats/{a}/send", json={"text": "wait"}); until(lambda: engine.is_active(a))
ok("removing a person", admin.delete(f"/api/people/{ana}").status_code == 200)
stop.set(); until(lambda: not engine.is_active(a)); time.sleep(.2)
ok("takes their chats, memory and devices along, also a chat that was still working", not Path(H, "chats", f"{a}.json").exists() and not (people.FOLDER / ana).exists() and A.get("/api/state").status_code == 401 and client(key).get("/api/state").status_code == 401
   and sign("Ana", "cherry-tart-3").status_code == 400)
ok("the admin has everything they had", "ADMINSECRET" in admin.get("/api/chats/aaaaaaaaaaaa").text and memory.load()[0]["text"].startswith("ADMINFACT"))
people._wrong.clear()
providers.stream_turn = fake

# ---- in the browser
import uvicorn
from playwright.sync_api import sync_playwright

phone._fingerprint()
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="error", ssl_certfile=str(phone.CERT), ssl_keyfile=str(phone.CERT_KEY)))
threading.Thread(target=srv.run, daemon=True).start()
until(lambda: srv.started)
url = f"https://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}/"
with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge", headless=True, env=REAL)

    def page(**kw):
        g = br.new_context(ignore_https_errors=True, **kw).new_page()
        g.set_default_timeout(9000); g.errs = []
        g.on("pageerror", lambda e: g.errs.append(str(e)))
        return g
    wait = lambda g, cond, limit=12: any(cond() or g.wait_for_timeout(100) for _ in range(limit * 10))
    g = page(viewport={"width": 1300, "height": 900})
    g.goto(url + "#t=" + server.TOKEN)
    g.wait_for_function("S.state")
    g.evaluate("window.pywebview={api:{}};openSettings('people')")
    box = g.locator("#modalCard")
    box.locator("input[maxlength='40']").fill("Mia"); box.locator("input[type=password]").fill("melon-soda-9")
    box.locator("button", has_text=re.compile("^Add$")).click()
    ok("PC: a person is added", wait(g, lambda: "Mia" in g.inner_text("#modalCard") and "192.0.2.7" in g.inner_text("#modalCard")), g.inner_text("#modalCard"))
    ok("PC: the admin is shown as the admin", "ADMINNAME" in box.inner_text() and "Admin" in box.inner_text())
    g.wait_for_timeout(300); g.screenshot(path=O + "/people.png")
    ok("PC: it fits", g.evaluate("(()=>{const m=$('.m-content');return m.scrollWidth<=m.clientWidth+1})()"))
    for part, size in (("laptop", {"viewport": {"width": 1200, "height": 800}}), ("phone", {"viewport": {"width": 390, "height": 800}, "has_touch": True, "is_mobile": True})):
        m = page(**size)
        m.goto(url); m.wait_for_selector(".sign-in")
        m.locator("input[autocomplete=username]").fill("Mia"); m.locator("input[type=password]").fill("wrong-wrong")
        m.click(".sign-in button[type=submit]")
        ok(f"{part}: a wrong password is explained", wait(m, lambda: "fit together" in m.inner_text(".sign-bad")))
        m.screenshot(path=O + f"/sign_in-{part}.png")
        m.locator("input[type=password]").fill("melon-soda-9"); m.click(".sign-in button[type=submit]")
        m.wait_for_function("typeof S !== 'undefined' && S.state")
        m.wait_for_timeout(500)
        ok(f"{part}: signed in as Mia", "Mia" in m.inner_text("#greeting") and "ADMIN" not in m.content())
        if part == "phone":
            m.locator("#expandSide").click()
        ok(f"{part}: only what is for them", not any(m.locator(x).is_visible() for x in ("#openAgents", "#openTasks", "#openCatalogue", "#togglePane")) and m.locator("#newChat").is_visible())
        m.locator("#newChat").click()
        if part == "phone" and not m.locator("#app.side-hidden").count():
            m.locator("#homeHint").click()
        m.fill("#input", f"hello from the {part}"); m.click("#sendBtn")
        ok(f"{part}: it answers", wait(m, lambda: "fine" in m.inner_text("#transcript")), m.inner_text("#transcript"))
        m.screenshot(path=O + f"/member-{part}.png")
        m.evaluate("modelMenu($('#composerModel'))")
        ok(f"{part}: the model menu", "Small-4B" in m.inner_text("#menu") and "prompt" not in m.inner_text("#menu") and "Cloud" not in m.inner_text("#menu"), m.inner_text("#menu"))
        m.evaluate("hideMenu();phoneSheet()")
        ok(f"{part}: the options", "Control this PC" not in m.inner_text("#modalCard") and "Memory" in m.inner_text("#modalCard"))
        m.evaluate("memoryModal()"); m.wait_for_timeout(300)
        m.evaluate("openSettings('advanced')"); m.wait_for_timeout(300)
        ok(f"{part}: their settings", "signed in as Mia" in m.inner_text("#modalCard") and "KaliBridge" not in m.inner_text("#modalCard"))
        m.screenshot(path=O + f"/member_settings-{part}.png")
        ok(f"{part}: it fits", m.evaluate("document.documentElement.scrollWidth <= innerWidth && (()=>{const x=$('.m-content');return x.scrollWidth<=x.clientWidth+1})()"))
        m.locator("#modalCard button", has_text="Sign out").click(); m.locator("dialog.ask button", has_text="Sign out").click()
        ok(f"{part}: signs out", wait(m, lambda: m.locator(".sign-in").count() == 1 and not m.evaluate("localStorage.getItem('rio_key')")))
        ok(f"{part}: no page errors", not m.errs, m.errs)
    ok("PC: Mia's chats aren't in the admin's list", "hello from" not in g.content() and wait(g, lambda: g.evaluate("S.state.chats.length") == 1))
    ok("PC: no page errors", not g.errs, g.errs)
    br.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
