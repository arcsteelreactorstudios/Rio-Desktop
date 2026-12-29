"""The Automations screen, on the PC and on the phone: teaching one with a real little video, watching it learn, running it
and asking. The model and Whisper are made up; the video is recorded and taken apart by the browser itself."""
import base64
import json
import os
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
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import uvicorn

from desktop import automations, config, engine, learn, phone, providers, server, whisper

looks, bad = [], 0
plan = []


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    last = messages[-1]
    yield "x"
    if "Give this chat a name" in last["content"]:
        return {"role": "assistant", "content": "A made-up name"}
    if system.startswith("You watch a video"):
        looks.append(last)
        time.sleep(.3)
        return {"role": "assistant", "content": "saw them" if last.get("images") else "1. Open the red page.\n2. Press the green button."}
    if last["content"].startswith("[RioFlow app: this is not"):
        return {"role": "assistant", "content": json.dumps({"fixes": [{"problem": "The button is grey", "fix": "Wait five seconds, then press it"}], "steps": ""})}
    if plan:
        name, args = plan.pop(0)
        return {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    return {"role": "assistant", "content": "The report is done."}


providers.stream_turn, providers.context_window, providers.sees = fake, lambda *a: 0, lambda p: True
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.QUIET, learn.can_ask = .2, lambda chat: True
phone.serve = lambda: True
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
config.update(introduction="done", mode="code", user_name="Zed", learn=False, permission_mode="auto")
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Maker", ["seer"])["id"]
config.update(default_model={"provider": pid, "model": "seer"})
heard = []


class Ears:
    def create_stream(self): return type("S", (), {"accept_waveform": lambda s, rate, x: heard.append((len(x) / rate, float(abs(x).max()))), "result": type("R", (), {"text": "Press the green button"})()})()
    def decode_stream(self, s): pass


here, getting = [], []
real_status = whisper.status
whisper.WHISPER.make = Ears
whisper.ready = lambda: bool(here)
whisper.download = lambda size: getting.append(size) or here.append(1)
whisper.status = lambda: {**real_status(), "ready": bool(here)}

srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{PART}: {name}", "" if cond else extra, flush=True)


def until(f, s=20):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        g.wait_for_timeout(100)
    return False


# four colours, one second each, with a tone: as a screen recorder would save it, without its length
RECORD = """async () => {
  const c = document.createElement("canvas"); c.width = 640; c.height = 360; const p = c.getContext("2d");
  const a = new AudioContext(), o = a.createOscillator(), out = a.createMediaStreamDestination(); o.connect(out); o.start();
  const s = c.captureStream(15); s.addTrack(out.stream.getAudioTracks()[0]);
  const r = new MediaRecorder(s, { mimeType: "video/webm;codecs=vp8,opus" }), parts = []; r.ondataavailable = e => parts.push(e.data);
  const t0 = performance.now(), colours = ["#d22", "#2d2", "#22d", "#dd2"];
  const draw = setInterval(() => { p.fillStyle = colours[Math.min(3, Math.floor((performance.now() - t0) / 1000))]; p.fillRect(0, 0, 640, 360); }, 40);
  r.start(); await new Promise(ok => setTimeout(ok, 4000)); const done = new Promise(ok => r.onstop = ok); r.stop(); await done; clearInterval(draw);
  const b = new Uint8Array(await new Blob(parts).arrayBuffer()); let t = ""; for (const x of b) t += String.fromCharCode(x); return btoa(t);
}"""

os.environ.update(REAL)
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True, env=REAL, args=["--autoplay-policy=no-user-gesture-required"])
    small = PART == "phone"
    g = b.new_page(viewport={"width": 390, "height": 800} if small else {"width": 1280, "height": 860}, has_touch=small)
    errors = []
    g.on("pageerror", lambda e: errors.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t={server.TOKEN}")
    g.wait_for_selector("#input")
    film = Path(H, "lesson.webm")
    for _ in range(8):                                       # a busy PC leaves gaps in the sound while it records
        film.write_bytes(base64.b64decode(g.evaluate(RECORD)))
        lasts = g.evaluate("""async data => (await new OfflineAudioContext(1, 1, 16000).decodeAudioData(Uint8Array.from(atob(data), c => c.charCodeAt(0)).buffer)).duration""", base64.b64encode(film.read_bytes()).decode())
        if lasts > 3.75:
            break
    ok("the made-up recording is complete", lasts > 3.75, lasts)
    if small and not g.locator("#openAutomations").is_visible():
        g.click("#sideToggle") if g.locator("#sideToggle").count() else g.evaluate("document.body.classList.add('side-open')")
    big = g.evaluate("""async data => {                       // a file too big to open at once is played for its sound
      const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0)), file = new File([bytes], "a.webm"), whole = new Int16Array(await videoSound(file));
      VIDEO.big = 1000; const none = await videoSound(file); VIDEO.big = 1e9;
      const v = document.createElement("video"); v.src = URL.createObjectURL(file); await new Promise(ok => v.onloadeddata = ok); await videoAt(v, 1e9); const length = v.duration;
      const t0 = performance.now(), said = [], got = new Int16Array(await videoPlayed(v, length, t => said.push(t)));
      const pitch = (a, from) => { let n = 0; for (let i = from + 1; i < from + 16000; i++) if (a[i - 1] < 0 && a[i] >= 0) n++; return n; };
      await videoAt(v, 1.5);
      // no more pictures than fit, and none of the video left out
      const old = VIDEO.most, minute = VIDEO.minute; VIDEO.most = 4; VIDEO.minute = 0; const few = (await videoMoments(v, length, () => {})).keep; VIDEO.most = old; VIDEO.minute = minute;
      return { none, took: (performance.now() - t0) / 1000, length, had: whole.length / 16000, got: got.length / 16000, a: pitch(whole, 16000), b: pitch(got, 16000), c: pitch(got, 38000), loud: Math.max(...got.slice(16000, 32000)) / Math.max(...whole.slice(16000, 32000)), said: said.length, at: v.currentTime, few };
    }""", base64.b64encode(film.read_bytes()).decode())
    ok("the sound of a huge file is the same, three times as fast", big["none"] is None and abs(big["a"] - 440) < 6 and abs(big["b"] - big["a"]) < 8 and abs(big["c"] - big["a"]) < 12 and .8 < big["loud"] < 1.2 and big["said"], big)
    ok("few pictures still cover the whole video", len(big["few"]) == 4 and big["few"][0] < 1 and big["few"][-1] > 2.5, big["few"])
    g.evaluate("document.querySelector('#openAutomations').click()")
    ok("it says how to begin", "Nothing taught yet" in g.inner_text("#modalCard"))
    g.click("text=Teach a new one")
    g.click("text=Teach it")
    ok("a name is needed", "Give it a name" in g.inner_text("#toast"))
    g.fill("#modalCard input[type=text]", "Weekly report")
    g.fill("#modalCard textarea", "Make the weekly report")
    g.screenshot(path=f"{O}/teach-{PART}.png")
    g.set_input_files("#modalCard input[type=file]", str(film))
    g.click("text=Teach it")
    g.wait_for_selector("dialog.ask", timeout=40000)
    ok("asks before it downloads Whisper, with its size", "6.2 GB" in g.inner_text("dialog.ask") and "1.8 GB" in g.inner_text("dialog.ask") and not getting, g.inner_text("dialog.ask"))
    g.screenshot(path=f"{O}/whisper-{PART}.png")
    g.click("dialog.ask .btn.primary")
    ok("it learns the steps, and the page shows them", until(lambda: "green button" in " ".join(t.input_value() for t in g.locator("#modalCard textarea").all())), g.inner_text("#modalCard"))
    auto = automations.load()[0]
    at = [p["at"] for p in auto["study"]["pictures"]]
    ok("one picture for each change", 4 <= len(at) <= 7 and at[0] == 0 and at[-1] >= 3, at)
    import io

    from PIL import Image
    colours = [Image.open(config.IMAGES / auto["id"] / p["file"]).convert("RGB").getpixel((100, 100)) for p in auto["study"]["pictures"]]
    main = [max(range(3), key=lambda i: x[i]) if min(sorted(x)[1:]) < 150 else 9 for x in colours]
    ok("the pictures show what was on the screen, in order", [m for i, m in enumerate(main) if i == 0 or m != main[i - 1]] == [0, 1, 2, 9], colours)
    ok("Whisper got the sound", getting == ["full"] and abs(sum(x[0] for x in heard) - lasts) < .1 and heard[0][1] > .1, heard)
    ok("the model got all of them", sum(len(m.get("images") or []) for m in looks) == len(at) and "Press the green button" in looks[0]["content"])
    g.click("text=From the video")
    g.wait_for_timeout(300)
    ok("they can be looked at", g.evaluate("[...document.querySelectorAll('#modalCard details img')].every(i => i.complete && i.naturalWidth)"))
    g.screenshot(path=f"{O}/page-{PART}.png")

    plan.append(("AskUserQuestion", {"questions": [{"question": "The button is grey. What now?", "header": "Stuck", "options": [{"label": "Wait five seconds"}, {"label": "Stop"}]}]}))
    g.click("#modalCard >> text=Run now")
    g.locator("text=The button is grey. What now? >> visible=true").first.wait_for()
    ok("the run opens and asks when it is stuck", "Automation “Weekly report”" in g.inner_text("#transcript") and "Run 1" in g.inner_text("#transcript"))
    g.screenshot(path=f"{O}/stuck-{PART}.png")
    cid = automations.load()[0]["chat"]
    form = next(iter(engine.RUNS[cid].approvals))
    g.evaluate("([c, f]) => api(`/chats/${c}/approvals/${f}`, { method: 'POST', body: { decision: 'allow', answers: { 'The button is grey. What now?': 'Wait five seconds' } } })", [cid, form])
    ok("it learned from the answer", until(lambda: automations.load()[0]["fixes"]))
    g.evaluate("refreshState()")
    g.evaluate("document.querySelector('#openAutomations').click()")
    ok("the list says so", until(lambda: "Learned 1 thing" in g.inner_text("#modalCard")), g.inner_text("#modalCard"))
    g.screenshot(path=f"{O}/list-{PART}.png")
    g.click("#modalCard button:text-is('Open')")
    g.wait_for_selector("text=Wait five seconds, then press it")
    g.click("text=Add a time or a program")
    g.select_option("#modalCard select", "app")
    g.fill("#modalCard input[placeholder='steam.exe']", "steam")
    g.screenshot(path=f"{O}/plan-{PART}.png")
    g.click("#modalCard >> text=Add task")
    g.wait_for_selector("#modalCard >> text=Each time steam.exe is opened")
    g.evaluate("document.querySelector('#openAutomations').click()")
    g.click("#modalCard button:text-is('Open')")
    g.wait_for_selector("#modalCard >> text=Each time steam.exe is opened")
    ok("it isn't wider than the window", g.evaluate("document.querySelector('#modalCard').scrollWidth <= innerWidth && [...document.querySelectorAll('#modalCard .m-foot button')].every(b => b.getBoundingClientRect().right <= innerWidth)"))
    g.click("[aria-label='Forget this']")
    ok("a fix can be forgotten", until(lambda: not automations.load()[0]["fixes"]))
    g.click("#modalCard .m-foot >> text=Start fresh")
    g.click("dialog.ask .btn.danger")
    ok("start fresh", until(lambda: automations.load()[0]["chat"] == ""))
    g.click("#modalCard .m-foot >> text=Delete")
    g.click("dialog.ask .btn.danger")
    ok("deleted", until(lambda: not automations.load()))
    ok("no errors on the page", not errors, errors)
    b.close()
print(f"{bad} failed" if bad else "all good", flush=True)
os._exit(bool(bad))
