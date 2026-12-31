"""Files that a reply names are shown under it, on the PC and on a phone. Made-up files; nothing is opened on this PC."""
import json
import os
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

H, WHERE, O = sys.argv[1:4]
REAL = dict(os.environ)
os.environ["RIO_HOME"] = H
os.environ["USERPROFILE"] = os.environ["APPDATA"] = H + "/nohome"
sys.path.insert(0, ".")
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: None
keyring.get_password = lambda s, n: None
keyring.delete_password = lambda s, n: None
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import uvicorn
from PIL import Image

from desktop import api_chats, chats, config, engine, phone, providers, server, shown
from desktop.kalibridge import KALI

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
config.update(introduction="done", mode="code", user_name="Zed", learn=False)
opened = []                                                                 # never this PC's real programs or Explorer
api_chats.os = types.SimpleNamespace(startfile=lambda p: opened.append(("open", Path(p).name)))
api_chats.subprocess = types.SimpleNamespace(Popen=lambda a, **k: opened.append(("folder", Path(a[-1]).name)))

W = Path(H).resolve() / "work"
(W / "my videos").mkdir(parents=True)
kali = Path(H).resolve() / "kali"
(kali / "workspace").mkdir(parents=True)
KALI._known = lambda: ("kalibridge", kali)
(kali / "workspace" / "scan.txt").write_text("port 80 open")
Image.new("RGB", (640, 360), "#2a9d8f").save(W / "pic.png")
Image.new("RGB", (600, 800), "white").save(W / "paper.pdf", save_all=True, append_images=[Image.new("RGB", (600, 800), "#eee")] * 9)
ff = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i"]
subprocess.run([*ff, "testsrc=d=3:s=320x180", "-pix_fmt", "yuv420p", str(W / "my videos" / "clip v1.2 final.mp4")], check=True)
subprocess.run([*ff, "sine=d=2", str(W / "tone.mp3")], check=True)
(W / "app.py").write_text("print('hello from the code')")
(W / "page.html").write_text("<h1>Hi page</h1><script>try{parent.TOKEN;document.title='bad'}catch{document.body.append('sealed')}</script>")
(W / "notes.md").write_text("# My notes")
(W / "blob.zip").write_bytes(b"PK\0\0")
with zipfile.ZipFile(W / "letter.docx", "w") as z:
    z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Dear reader</w:t></w:r></w:p></w:body></w:document>')
(W / "secret.txt").write_text("not named")

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


REPLY = f"""Done. The video is at {W}\\my videos\\clip v1.2 final.mp4. The picture is `pic.png` and the sound [here]({W / 'tone.mp3'}).

- `{W / 'paper.pdf'}`, **letter.docx**, `{(W / 'app.py').as_posix()}`, `page.html`, `notes.md`, `blob.zip`
- in Kali: /workspace/scan.txt

Not there: `gone.png`, `\\\\evil.example\\share\\x.png`, `//evil.example/share/y.png`, https://example.com/z.png, `pic.png` again."""
ch = chats.new_chat(str(W), "downloads", "Small-4B", None, "code")
cid = ch["id"]
ch["title"] = "Files"
ch["messages"] = [{"role": "user", "content": "Make them"}, {"role": "assistant", "content": REPLY}]
chats.save_chat(ch)

asked = []
real_type = shown._on_this_pc
shown._on_this_pc = lambda p: asked.append(str(p)) or real_type(p)
is_file = Path.is_file
touched = []
Path.is_file = lambda self, *a, **k: touched.append(str(self)) or is_file(self, *a, **k)
files = shown.in_reply(ch, ch["messages"][1:])
Path.is_file = is_file
want = ["clip v1.2 final.mp4", "pic.png", "tone.mp3", "paper.pdf", "letter.docx", "app.py", "page.html", "notes.md", "blob.zip", "scan.txt"]
ok("every named file, once, in order", [f["name"] for f in files] == want, [f["name"] for f in files])
ok("a network address is never looked at", not any("evil" in t for t in touched), [t for t in touched if "evil" in t])
kinds = {f["name"]: f["kind"] for f in files}
ok("kinds", [kinds[n] for n in want] == ["video", "image", "audio", "pdf", "document", "file", "html", "markdown", "file", "file"], kinds)
ok("nothing for a person without file access", (lambda real: (setattr(chats, "owner", lambda c: "p1"), shown.in_reply(ch, ch["messages"][1:]), setattr(chats, "owner", real))[1])(chats.owner) == [])
shown_already = [{"role": "assistant", "content": "", "tool_calls": [{"id": "1", "function": {"name": "show_artifact", "arguments": json.dumps({"title": "x", "file_path": "pic.png"})}}]},
                 {"role": "assistant", "content": "See `pic.png`"}]
ok("not twice after show_artifact", shown.in_reply(ch, shown_already) == [])
ok("a mistake never stops a reply from ending", shown.at_the_end({"messages": [{"role": "assistant", "content": "`a.png`"}]}, 0) == [])

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]
ids = {f["name"]: f["id"] for f in files}


def get(path, token=server.TOKEN, **headers):
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/chats/{cid}/files/{path}", headers={"X-Rio-Token": token, **headers}), timeout=30) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), {}


shown._known.clear()                                                        # as after a restart
s, body, head = get(ids["clip v1.2 final.mp4"], Range="bytes=10-19")
ok("a video can be skipped through, also after a restart", s == 206 and len(body) == 10, (s, len(body)))
ok("not without the key", get(ids["pic.png"], "wrong")[0] == 401)
secret = shown.hashlib.sha256(str(W / "secret.txt").lower().encode()).hexdigest()[:16]
ok("a file no reply named is refused", get(secret)[0] == 404 and get(secret + "/look")[0] == 404)
ok("a page is never served as part of RioFlow", get(ids["page.html"])[0] == 404)
engine.start_run = lambda *a, **k: None

from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True, env=REAL)
    for name, size in (("pc", {"width": 1280, "height": 900}), ("phone", {"width": 390, "height": 800})):
        if name != WHERE:
            continue
        g = b.new_context(viewport=size).new_page()
        g.set_default_timeout(15000)
        errs = []
        g.on("pageerror", lambda e: errs.append(str(e)))
        g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
        g.wait_for_function("S.state")
        if name == "phone":
            g.evaluate("S.state.on_phone = true; setInterval(() => { S.state.on_phone = true }, 50)")
        g.evaluate(f"openChat('{cid}')")
        g.wait_for_selector(".file")

        def card(t):
            c = g.locator(".art.file", has=g.locator(".nm", has_text=t)).first
            c.scroll_into_view_if_needed()
            return c

        def until(f, s=15):
            end = time.time() + s
            while time.time() < end:
                try:
                    if f():
                        return True
                except Exception:
                    pass
                g.wait_for_timeout(100)
            return False

        ok(f"{name}: a card for each", g.locator(".art.file").count() == 10, g.locator(".art.file").count())
        video = card("clip").locator("video")
        ok(f"{name}: the video plays in the chat", until(lambda: video.evaluate("v => { v.muted = true; v.play(); return v.currentTime > .3 && v.videoWidth === 320 }")))
        ok(f"{name}: the picture is there", until(lambda: card("pic.png").locator("img").evaluate("i => i.naturalWidth") == 640))
        g.wait_for_timeout(300)
        g.screenshot(path=f"{O}/files_{name}.png")
        sound = card("tone.mp3").locator("audio")
        ok(f"{name}: the sound plays", until(lambda: sound.evaluate("v => { v.muted = true; v.play(); return v.currentTime > .3 }")))
        ok(f"{name}: a PDF's pages", until(lambda: card("paper.pdf").locator("img").count() == 8, 60), card("paper.pdf").inner_text())
        card("paper.pdf").locator("button", has_text="Show more pages (2)").click()
        ok(f"{name}: and the rest", until(lambda: card("paper.pdf").locator("img").count() == 10, 60))
        ok(f"{name}: code waits for a press", card("app.py").locator("pre").count() == 0)
        for file, text in (("app.py", "hello from the code"), ("scan.txt", "port 80 open"), ("letter.docx", "Dear reader"), ("notes.md", "My notes"), ("blob.zip", "can't be shown here")):
            c = card(file)
            if c.locator(".art-head button", has_text="Show").count():
                c.locator(".art-head button", has_text="Show").click()
            ok(f"{name}: {file}", until(lambda: text in c.inner_text()), c.inner_text())
        c = card("page.html")
        if c.locator(".art-head button", has_text="Show").count():
            c.locator(".art-head button", has_text="Show").click()
        ok(f"{name}: a page runs sealed off", until(lambda: "sealed" in c.frame_locator("iframe").locator("body").inner_text()))
        card("clip").locator("button", has_text="Enlarge").click()
        ok(f"{name}: enlarged", until(lambda: g.locator("#modalCard video").bounding_box()["width"] > 300))
        ok(f"{name}: only one plays", video.evaluate("v => v.paused"))
        g.evaluate("closeModal()")
        ok(f"{name}: fits", g.evaluate("(() => { const t = $('#transcript'); return t.scrollWidth <= t.clientWidth + 1 })()"))
        if name == "pc":
            card("pic.png").locator("button", has_text="Open").click()
            card("app.py").locator("button[title='Show in its folder']").click()
            ok("pc: opens, or shows the folder", until(lambda: opened == [("open", "pic.png"), ("folder", "app.py")]), opened)
            ok("pc: a program is never started", card("app.py").locator("button", has_text="Open").count() == 0)
        else:
            ok("phone: no buttons that only work at the PC", card("pic.png").locator("button", has_text="Open").count() == 0 and g.locator(".file button[title='Show in its folder']").count() == 0)
        g.evaluate("$$('.files').forEach(f => f.replaceWith()); S.aiBody = null; handle({ type: 'done', files: %s })" % json.dumps(files[:2]))
        ok(f"{name}: also when a reply just ended", until(lambda: g.locator(".files .file").count() == 2))
        ok(f"{name}: no mistakes", not errs, errs)
        g.context.close()
    print("ALL OK" if not bad else f"{bad} FAILED", flush=True)
    os._exit(bool(bad))
