"""Surveillance behind the page. The camera is the one Edge makes up for tests, and a network camera made here; the model is made up too."""
import base64
import io
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

H = sys.argv[1]
REAL = os.environ.get("USERPROFILE")
os.environ["RIO_HOME"] = H
sys.path.insert(0, ".")
import keyring
kept = {}
keyring.get_password = lambda s, n: kept.get(n)
keyring.set_password = lambda s, n, v: kept.__setitem__(n, v)
keyring.delete_password = lambda s, n: kept.pop(n)

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from desktop import chats, config, learn, notices, prompts, providers, server, surveillance as sv, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


def until(f, s=30):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.1)
    return False


reply, seen, sees = {"who": "stranger", "names": [], "what": "A man in a red coat opens the drawer.", "alert": False, "why": ""}, [], [True]


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    seen.append(messages[-1])
    if reply == "down":
        raise RuntimeError("the model is off")
    text = "Here: " + json.dumps(reply)
    yield text
    return {"role": "assistant", "content": text}


providers.stream_turn, providers.context_window, providers.sees = fake, lambda *a: 0, lambda p: sees[0]
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.later = lambda *a: None
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Maker", ["seer"])["id"]
config.update(default_model={"provider": pid, "model": "seer"}, permission_mode="auto", learn=False)
web = TestClient(server.app, base_url="http://127.0.0.1", headers={"X-Rio-Token": server.TOKEN})


def call(method, path, body=None, want=200):
    r = web.request(method, "/api" + path, **({"json": body} if body is not None else {}))
    if r.status_code != want:
        ok(f"{method} {path} gives {want}", False, f"{r.status_code} {r.text[:300]}")
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


def jpeg(size=(640, 360), color=(90, 90, 90), box=None):
    img = Image.new("RGB", size, color)
    if box:
        ImageDraw.Draw(img).rectangle(box, fill=(250, 250, 250))
    b = io.BytesIO(); img.save(b, "JPEG"); return b.getvalue()


data_url = lambda b: "data:image/jpeg;base64," + base64.b64encode(b).decode()

# ------------------------------------------------------------------ rules without a camera
now = time.time()
d = {**sv.DEFAULT, "away": {"since": now - 60, "until": now + 7200, "note": ""}}
ok("away, late, home", (sv.away(d, now), sv.away(d, now + 8000), sv.away(d, now + 7200 + 13 * 3600), sv.away({**d, "away": None}, now)) == ("away", "late", "", ""))
g = lambda who, alert=False: {"who": who, "names": [], "what": "x", "alert": alert, "why": "w"}
tell = lambda who, at, data=d, **k: sv.should_tell(g(who, **k), data, at)[0]
home = {**d, "away": None}
ok("a stranger while out, also after the planned time", tell("stranger", now) and tell("stranger", now + 8000))
ok("someone unclear only while surely out", tell("unsure", now) and not tell("unsure", now + 8000))
ok("nobody and known people are no alert", not tell("nobody", now) and not tell("known", now))
ok("at home only when the user wants that", not tell("stranger", now, home) and tell("stranger", now, {**home, "always": True}))
ok("what the user asked for counts always", tell("nobody", now, home, alert=True))
call("POST", "/watch/switch", {"on": True}, 400)

# ------------------------------------------------------------------ a network camera
class Cam(BaseHTTPRequestHandler):
    picture = jpeg()
    def log_message(self, *x): pass
    def do_GET(self):
        if self.path == "/locked" and self.headers.get("Authorization") != "Basic " + base64.b64encode(b"me:pw").decode():
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
        if self.path == "/page":
            self.send_response(200); self.send_header("Content-Length", "5"); self.end_headers(); self.wfile.write(b"hello"); return
        self.send_response(200)
        if self.path == "/mjpeg":
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=x"); self.end_headers()
            try:
                while True:
                    self.wfile.write(b"--x\r\nContent-Type: image/jpeg\r\n\r\n" + Cam.picture + b"\r\n"); time.sleep(.05)
            except OSError: return
        self.send_header("Content-Type", "image/jpeg"); self.send_header("Content-Length", str(len(Cam.picture))); self.end_headers(); self.wfile.write(Cam.picture)


net = ThreadingHTTPServer(("127.0.0.1", 0), Cam); threading.Thread(target=net.serve_forever, daemon=True).start()
at = f"127.0.0.1:{net.server_port}"
for wrong in ({"url": f"http://{at}/locked"}, {"url": f"http://{at}/page"}, {"url": "rtsp://x/1"}, {"url": "file:///c:/x"}):
    call("POST", "/watch/cameras", wrong, 400)
door = call("POST", "/watch/cameras", {"name": "Door", "url": f"http://me:pw@{at}/locked"})
ok("its password is not in the file", "pw" not in sv.FILE.read_text().replace("http", "") and kept[f"camera:{door['id']}#0"] == "me:pw", sv.FILE.read_text())
ok("a picture on demand while surveillance is off", call("GET", f"/watch/cameras/{door['id']}/now")[:2] == b"\xff\xd8")
m = call("POST", "/watch/cameras", {"name": "Stream", "url": f"http://{at}/mjpeg"}); call("DELETE", f"/watch/cameras/{m['id']}")

# ------------------------------------------------------------------ people
sam = call("POST", "/watch/people", {"name": "Sam", "picture": data_url(jpeg((2000, 1000))), "about": "the user"})
call("POST", "/watch/people", {"name": "Bad", "picture": "data:image/jpeg;base64,AAAA"}, 400)
ok("the picture is made smaller", Image.open(io.BytesIO(call("GET", f"/watch/people/{sam['id']}/picture"))).size == (640, 320))

# ------------------------------------------------------------------ watching
sees[0] = False
call("POST", "/watch/switch", {"on": True}, 400)
sees[0] = True
sv.PACE, sv.SHOTS, sv.LINGER, sv.REPEAT = .1, (0, .2, .4), 1, 0
start = notices.latest()
call("POST", "/watch/switch", {"on": True})
call("POST", "/watch/away", {"minutes": 120, "note": "gym"})
until(lambda: sv._scenes.get(door["id"], {}).get("back") is not None); time.sleep(.5)
ok("a still room asks nobody", not seen)
Cam.picture = jpeg(color=(120, 120, 120)); time.sleep(.8)
ok("nor does the light", not seen)
Cam.picture = jpeg(color=(120, 120, 120), box=(100, 50, 300, 340))
ok("movement does", until(lambda: seen), sv._scenes)
ok("the model gets the known person and three pictures", len(seen[0]["images"]) == 4 and "picture 1: Sam (the user)" in seen[0]["content"], seen[0]["content"])
ok("and what the user said", "went out at" in seen[0]["content"] and "“gym”" in seen[0]["content"], seen[0]["content"])
until(lambda: notices.since(start))
n = notices.since(start)
ok("a stranger is reported with a picture", n and n[0]["title"] == "Surveillance: Door" and "red coat" in n[0]["text"] and Path(n[0]["picture"]).read_bytes()[:2] == b"\xff\xd8", n)
reply = {"who": "known", "names": ["sam", "Bob"], "what": "Sam comes in.", "alert": False}
time.sleep(1.2); count = len(notices.since(start)); had = len(seen); Cam.picture = jpeg(color=(120, 120, 120))
until(lambda: len(seen) > had and sv.events()[0]["names"])
e = sv.events()[0]
ok("Sam is no alert, and a name the user didn't give isn't believed", e["names"] == ["Sam"] and not e["alert"] and len(notices.since(start)) == count, e)
reply = {"who": "known", "names": ["Bob"], "what": "Bob.", "alert": False}
g1 = sv.judge(door, time.time(), [jpeg()] * 3, sv.load())
ok("known without a known name is unsure", g1["who"] == "unsure", g1)
reply = "down"
time.sleep(1.2); had = len(seen); Cam.picture = jpeg(color=(120, 120, 120), box=(300, 50, 600, 340))
until(lambda: len(seen) > had and "couldn't look" in sv.events()[0]["what"])
ok("without the model, movement alone is reported", sv.events()[0]["alert"] and "couldn't look" in notices.since(start)[-1]["text"], sv.events()[:2])

# ------------------------------------------------------------------ what a chat can do
ctx = tools.ToolContext(chats.new_chat(mode="chat")["id"], H, emit=lambda ev: None)
names = lambda mode: {t["function"]["name"] for t in tools.schemas_for(ctx.chat_id, mode=mode)}
ok("chats have the tools", set(tools.HOME_TOOLS) <= names("chat") and set(tools.HOME_TOOLS) <= names("code"))
use = lambda n, **a: json.loads(tools.run(ctx, n, a)[0])
r = use("surveillance_recap", hours=1)
ok("a recap", any("A man in a red coat" in x and "[the user was alerted]" in x for x in r["seen"]) and r["watching"], r)
ok("coming back and going out", "didn't say that they are out" in use("home_watch", back=True)["home"] and "went out" in use("home_watch", away_minutes=120)["home"])
r = use("camera_look", camera="door")
ok("a look through the camera", (config.IMAGES / r["picture"]).exists(), r)
cid = call("POST", "/watch/chat")["id"]
c = chats.load_chat(cid)
ok("a chat of its own with Code mode", c["mode"] == "code" and "surveillance_recap tells" in prompts.system_prompt(c) and call("POST", "/watch/chat")["id"] == cid)
ok("the state shows it", call("GET", "/state")["watch"] == {"on": True, "cameras": 1, "away": "away", "chat": cid})
ok("the page's data has no password", "me:pw" not in json.dumps(call("GET", "/watch")))
e = next(x for x in sv.events() if x["picture"])
ok("a picture of an event", call("GET", f"/watch/events/{e['id']}/picture")[:2] == b"\xff\xd8")
call("GET", "/watch/events/..%2f..%2fx/picture", None, 404)

# ------------------------------------------------------------------ a camera that goes away
use("switch_surveillance", on=False)
ok("off is off, and written down", not sv.load()["on"] and sv.events()[0]["what"] == "Switched off.")
until(lambda: not sv._wanted or max(sv._wanted.values()) < time.time(), 15); had = len(seen); Cam.picture = jpeg(); time.sleep(1)
ok("nothing is judged then", len(seen) == had)
sv.clear(time.time() + 1)
ok("old pictures are deleted", not sv.events() and not list(sv.PICS.glob("*.jpg")))
call("DELETE", f"/watch/cameras/{door['id']}")
ok("the camera's password goes with it", not kept)

# ------------------------------------------------------------------ a camera of the PC (Edge's made-up one)
sv.EDGE[:] = ["--use-fake-device-for-media-stream"]
sv.ON_DEMAND = 2
until(lambda: sv._eyes is None, 20)
found = call("GET", "/watch/found")
ok("Edge lists the made-up cameras only", found and all("fake" in f.lower() for f in found), found)
if found and all("fake" in f.lower() for f in found):
    call("POST", "/watch/cameras", {"device": "nope"}, 400)
    cam = call("POST", "/watch/cameras", {"name": "Room", "device": found[0]})
    pic = Image.open(io.BytesIO(call("GET", f"/watch/cameras/{cam['id']}/now")))
    ok("it gives a picture", pic.width >= 320 and np.asarray(pic).std() > 5, pic.size)
    reply = {"who": "nobody", "names": [], "what": "A green ball moves.", "alert": True, "why": "you asked"}
    had = len(seen); sv.configure({"level": "high", "tell_me": "green balls"})
    call("POST", "/watch/switch", {"on": True})
    ok("its movement is seen and judged", until(lambda: len(seen) > had and any(e["camera"] == "Room" for e in sv.events()), 25), sv._wrong)
    ok("with what to tell", "green balls" in seen[-1]["content"])
    call("POST", "/watch/switch", {"on": False})
    ok("the camera is closed again when nobody looks", until(lambda: sv._eyes is None, 25))
print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.stdout.flush()
os._exit(bool(bad))
