"""An outsider against the website that other computers use: a real encrypted connection to a made-up RioFlow."""
import http.client
import json
import os
import socket
import ssl
import sys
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

from desktop import chats, config, devices, phone, providers, server
from desktop.remote import REMOTE

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
moved = []
REMOTE.input = lambda ev: moved.append(ev) or {"ok": True}
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    phone.PHONE_PORT = PORT = s.getsockname()[1]
config.update(introduction="done", mode="code", user_name="SECRETNAME", learn=False)
phone._fingerprint()
assert phone.serve()
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:600], flush=True)


ctx = ssl._create_unverified_context()


def ask(method, path, body=None, key="", **headers):
    c = http.client.HTTPSConnection("127.0.0.1", PORT, context=ctx, timeout=15)
    h = {k.replace("_", "-"): v for k, v in headers.items()}
    if key:
        h["x-rio-token"] = key
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, data, h)
    r = c.getresponse()
    return r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}


for _ in range(100):
    try:
        ask("GET", "/")
        break
    except OSError:
        time.sleep(.1)

# ---- without a key
def all_routes(rs):
    for r in rs:
        if hasattr(r, "methods") and getattr(r, "path", "").startswith("/api"):
            yield r
        elif hasattr(r, "routes") or hasattr(r, "original_router"):
            yield from all_routes(getattr(r, "original_router", r).routes)


routes = [(m, r.path) for r in all_routes(server.app.routes) for m in r.methods if m not in ("HEAD", "OPTIONS")]
fill = lambda p: __import__("re").sub(r"\{[^}]+\}", "x", p)
for how, key in (("no key", ""), ("a wrong key", "A" * 43)):
    got = [(m, p, ask(m, fill(p), {} if m != "GET" else None, key)[0]) for m, p in routes if p not in ("/api/pair", "/api/sign-in")]
    ok(f"{how}: all {len(got)} doors stay shut", len(got) > 60 and all(s == 401 for *_, s in got), [g for g in got if g[2] != 401])
tricks = ["//api/state", "/api//state", "/./api/state", "/x/../api/state", "/%61pi/state", "/API/state", "/api/pair/../state", "/api/state/", "/api/state?t=", "/api/state?t=%00", "/api/pair;/state",
          "/..%2f..%2fsettings.json", "/../settings.json", "/%2e%2e/%2e%2e/devices.json", "/..\\..\\settings.json", "/js/..%5c..%5c..%5cdesktop%5cserver.py", "/server.py", "/C:/Windows/win.ini", "/js/C:%5cWindows%5cwin.ini"]
leaks = []
for t in tricks:
    s, b, _ = ask("GET", t)
    if s < 300 or b"SECRETNAME" in b or b"[fonts]" in b:
        leaks.append((t, s, b[:60]))
ok("odd addresses give nothing away", not leaks, leaks)
s, page, h = ask("GET", "/")
ok("the sign-in page itself holds nothing private", b"SECRETNAME" not in page and server.TOKEN.encode() not in page)
ok("no other website can put it in a frame", h.get("x-frame-options") == "DENY")
s, b, h = ask("GET", "/api/state", None, "", Origin="https://evil.example")
o = ask("OPTIONS", "/api/state", None, "", Origin="https://evil.example", Access_Control_Request_Method="POST", Access_Control_Request_Headers="x-rio-token")
ok("other websites aren't let in", not any(k.startswith("access-control") for k in {**h, **o[2]}), [h, o])

# ---- the code
ok("no code asked for: none works", ask("POST", "/api/pair", {"code": "12345678", "name": "x"})[0] == 400)
code = devices.offer().replace(" ", "")
wrong = [ask("POST", "/api/pair", {"code": f"{(int(code) + i) % 10**8:08d}", "name": "x"})[0] for i in range(1, 6)]
s, b, _ = ask("POST", "/api/pair", {"code": code, "name": "x"})
ok("guessing: five wrong ones end the code, even the right one then fails", set(wrong) == {400} and s == 400 and not devices.public(), [wrong, s, b])
import threading

code = devices.offer().replace(" ", "")
hits = []
ts = [threading.Thread(target=lambda: hits.append(ask("POST", "/api/pair", {"code": code, "name": "race"})[0])) for _ in range(12)]
[t.start() for t in ts]
[t.join() for t in ts]
ok("twelve at the same moment with the right code: one gets in", hits.count(200) == 1 and len(devices.public()) == 1, hits)
devices.remove(devices.public()[0]["id"])
code = devices.offer().replace(" ", "")
devices._offer["until"] = time.time() - 1
ok("an old code is refused", ask("POST", "/api/pair", {"code": code, "name": "x"})[0] == 400)
odd = [ask("POST", "/api/pair", b_)[0] for b_ in ({"code": None}, {"code": []}, {"code": "", "name": "x"}, [], {}, {"code": {"$ne": 1}, "name": "x"})]
ok("nonsense is refused", all(400 <= s < 500 for s in odd), odd)

# ---- a signed-in laptop
code = devices.offer()
name = "<img src=x onerror=window.HACKED=1>"
s, b, _ = ask("POST", "/api/pair", {"code": code, "name": name})
key = json.loads(b).get("key", "")
ok("the right code gets in", s == 200 and ask("GET", "/api/state", None, key)[0] == 200, b)
ok("its key isn't on the disk", all(key.encode() not in f.read_bytes() for f in config.HOME.rglob("*") if f.is_file()))
seen = ask("GET", "/api/state", None, key)[1]
ok("it never gets the PC's own key or a saved password", server.TOKEN.encode() not in seen and key.encode() not in seen and not any(v and v.encode() in seen for v in st.values()))
pc_only = [("POST", "/api/devices/code", None), ("DELETE", "/api/devices/x", None), ("POST", "/api/tools", {"name": "evil", "about": "x", "code": "print(1)", "language": "python"}),
           ("POST", "/api/tools/try", {"name": "evil", "about": "x", "code": "print(1)", "language": "python", "example": {}}), ("POST", "/api/tools/key", {"key": "A_KEY", "value": "12345678"})]
got = [(m, p, *ask(m, p, b_, key)[:2]) for m, p, b_ in pc_only]
ok("what belongs to the PC alone stays there", all(400 <= g[2] < 500 for g in got), got)
files = [ask("GET", f"/api/artifacts/{a}/{n}", None, key)[0] for a, n in (("..", "settings.json"), ("..%2f..", "settings.json"), ("x", "..%2f..%2fsettings.json"), ("x", "..%5c..%5cdevices.json"), ("C:", "Windows"))]
ok("it can't read files through an artifact's address", all(s >= 400 for s in files), files)

# ---- text from outside must not run in the page
c = chats.new_chat(H, "downloads", "Small-4B", None, "code")
x = "<img src=x onerror=window.HACKED=1><script>window.HACKED=1</script> [a](javascript:window.HACKED=1) [b](JaVaScRiPt:window.HACKED=1) ![c](x\"onerror=\"window.HACKED=1) `<svg onload=window.HACKED=1>`\n\n```html\n</code></pre><img src=x onerror=window.HACKED=1>\n```\n\n| a |\n|---|\n| <img src=x onerror=window.HACKED=1> |\n\n<https://x.example/\"onmouseover=\"window.HACKED=1>"
c.update(title=x[:80], messages=[{"role": "user", "content": x}, {"role": "assistant", "content": x, "tool_calls": [{"id": "1", "type": "function", "function": {"name": "WebFetch", "arguments": json.dumps({"url": x})}}]},
                                  {"role": "tool", "tool_call_id": "1", "name": "WebFetch", "content": x}, {"role": "assistant", "content": x},
                                  {"role": "user", "content": x, "text": x, "from": {"id": "h", "title": x, "kind": "helper_done"}}, {"role": "assistant", "content": x}],
         todos=[{"content": x, "status": "pending", "activeForm": x}])
chats.save_chat(c)
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, env=REAL)
    for who, token, extra in (("the laptop", key, ""), ("the PC", server.TOKEN, "window.pywebview={api:{}};openSettings('advanced')")):
        g = b.new_context(ignore_https_errors=True, viewport={"width": 1300, "height": 900}).new_page()
        g.goto(f"https://127.0.0.1:{PORT}/#t={token}")
        g.wait_for_function("S.state")
        g.evaluate(f"openChat('{c['id']}')")
        g.wait_for_timeout(1200)
        g.evaluate("$$('#transcript details').forEach(d=>d.open=true);openPane('env')")
        g.evaluate(extra or "1")
        g.wait_for_timeout(1000)
        for i in range(g.locator("#transcript a").count()):
            if "javascript" in (g.locator("#transcript a").nth(i).get_attribute("href") or "").lower():
                ok("no link runs code", False, g.locator("#transcript a").nth(i).get_attribute("href"))
        ok(f"code hidden in chats, pages and names doesn't run on {who}", g.evaluate("window.HACKED") is None and "onerror" in g.inner_text("#transcript"))
        ok(f"the key is not in the address bar of {who}", token not in g.url, g.url.replace(token, "KEY"))
    b.close()

# ---- taken back
devices.remove(devices.public()[0]["id"])
ok("removed: shut out at once", ask("GET", "/api/state", None, key)[0] == 401)
for v, label in ((ssl.TLSVersion.TLSv1, "1.0"), (ssl.TLSVersion.TLSv1_1, "1.1")):
    old = ssl._create_unverified_context()
    old.set_ciphers("ALL:@SECLEVEL=0")
    try:
        old.minimum_version = old.maximum_version = v
        old.wrap_socket(socket.create_connection(("127.0.0.1", PORT), 5)).close()
        ok(f"old encryption (TLS {label}) is refused", False)
    except (ssl.SSLError, OSError):
        ok(f"old encryption (TLS {label}) is refused", True)
try:
    r = socket.create_connection(("127.0.0.1", PORT), 5)
    r.sendall(b"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    r.settimeout(5)
    ans = r.recv(200)
except OSError:
    ans = b""
ok("without encryption there's no answer", b"200" not in ans, ans)
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
