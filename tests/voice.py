"""Voice mode with a made-up microphone, voice and model: when it speaks, what it says, interrupting, redraws, the download."""
import hashlib
import io
import os
import sys
import threading
import time
import wave

os.environ["RIO_HOME"] = H = sys.argv[1]
part, O = sys.argv[2:4]
sys.path.insert(0, ".")
import numpy as np
import uvicorn
from playwright.sync_api import sync_playwright

from desktop import chats, config, engine, local_models, phone, providers, server, voice

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
providers.context_window = lambda *a: 0
phone._key = "P" * 43
config.update(introduction="done", learn=False, mode="chat", permission_mode="ask", user_name="Zed")
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + f"{part}: {name}", "" if cond else str(extra)[:900], flush=True)


def wav(sound, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((sound * 32767).astype("<i2").tobytes())
    return out.getvalue()


# ------------------------------------------------------------------ the text it reads, and the download
if part == "pc":
    s = voice._spoken
    ok("symbols and emoji aren't read", s("It’s *done* 🎉 — see `a_b`") == "<en>It's done - see a b.</en>", s("It’s *done* 🎉 — see `a_b`"))
    ok("nothing to say", s("🎉 --") == "" and voice.speak("...") == b"")
    ok("another alphabet gets no English mark", s("Привет").startswith("<na>"))
    for name, wrong in (("too long", lambda: voice.speak("a" * 601)), ("no such voice", lambda: voice.speak("hi", "../x")), ("half a sample", lambda: voice.hear(b"x" * 5001))):
        try:
            wrong()
            ok(f"refused: {name}", False)
        except ValueError:
            ok(f"refused: {name}", True)
    data = {"supertonic-3/a.bin": b"A" * 3000, "parakeet-v2/d/b.bin": b"B" * 5000}
    keep = voice.FILES, local_models.requests.get
    voice.FILES = {k: (len(v), hashlib.sha256(v).hexdigest()) for k, v in data.items()}
    served = dict(data, **{"parakeet-v2/d/b.bin": b"X" * 5000})

    class Reply:
        def __init__(self, url, **_):
            self.body = served[next(k for k in served if url.endswith(k.split("/", 1)[1]))]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, n):
            yield self.body

    local_models.requests.get = Reply

    def fetch():
        voice.download()
        time.sleep(.5)
        return voice.status()

    r = fetch()
    ok("a damaged file is thrown away", not r["ready"] and "damaged" in r["error"] and not (voice.DIR / "parakeet-v2/d/b.bin").exists(), r)
    served.update(data)
    r = fetch()
    ok("trying again finishes it", r["ready"] and not r["error"] and r["done"] is None, r)
    voice.FILES, local_models.requests.get = keep

# ------------------------------------------------------------------ the page
RATE = 16000
t = np.arange(int(RATE * 1.6)) / RATE
speech = sum(np.sin(2 * np.pi * 140 * k * t + k) / k for k in range(1, 18)) * .18 * (.55 + .45 * np.sin(2 * np.pi * 4 * t))
quiet = np.zeros(RATE)
mic = os.path.join(O, "mic.wav")
with open(mic, "wb") as f:                                   # speaks at 3 s and at 13 s, once
    f.write(wav(np.concatenate([quiet, quiet, quiet, speech, np.zeros(int(RATE * 8.4)), speech, np.zeros(RATE * 60)])))

heard, spoken, given = ["tell me LONG please", "and now SHORT"], [], []
voice._files.ready = lambda: True
voice.warm_up = lambda: None
voice.hear = lambda pcm: heard.pop(0) if heard else ""


def speak(text, v=""):
    spoken.append((time.time(), text))
    return wav(np.sin(np.arange(int(24000 * .9)) / 20) * .1, 24000)


voice.speak = speak
LONG = ("Sure, here is the thing, and it is **really** good. 😂 See [the page](https://x.y/z).\n\n```python\nSECRET = 1\n```\n| a | b |\n|---|---|\n"
        + "Then we go on for a while. " * 40)


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    last = [m["content"] for m in messages if m["role"] == "user"][-1]
    given.append(last)
    text = LONG if "LONG" in last else "Short answer."
    for i in range(0, len(text), 4):
        if cancel.is_set():
            raise providers.Cancelled()
        yield text[i:i + 4]
        time.sleep(.04)
    return {"role": "assistant", "content": text}


providers.stream_turn = fake
p = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "T", ["m"])["id"]
config.set_model(p, "m", default=True)
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=0, log_level="warning", log_config=None))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(.05)
port = srv.servers[0].sockets[0].getsockname()[1]

with sync_playwright() as pw:
    ph = part == "phone"
    b = pw.chromium.launch(channel="msedge", headless=True, args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={mic}%noloop"])
    g = b.new_context(viewport={"width": 390, "height": 800} if ph else {"width": 1300, "height": 900}, has_touch=ph, is_mobile=ph, permissions=["microphone"]).new_page()
    errs = []
    g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(f"http://127.0.0.1:{port}/#t=" + (phone._key if ph else server.TOKEN))
    g.wait_for_function("S.state")
    g.wait_for_timeout(500)
    say = lambda x: g.evaluate("t => { const got = []; const s = speakPiece; let i = 0; Object.assign(V, {text: t, first: true, code: false, on: true}); speakPiece = x => { const y = speakable(x); if (/[\\p{L}\\p{N}]/u.test(y)) { got.push(y); V.first = false; } }; readOn(true); speakPiece = s; V.on = false; V.text = ''; V.first = true; return got; }", x)
    if not ph:
        for text, want in (("Hello there. It is 3.5 of Dr. Who.", ["Hello there.", "It is 3.5 of Dr. Who."]), ("lol ok", ["Hahaha! ok"]), ("Haha! Good.", ["Hahaha!", "Good."]),
                           ("# Title\n- one\n- two", ["Title", "one", "two"]), ("Look:\n```js\nx()\n```\nDone.", ["Look:", "Done."]), ("1. First\n2. Second", ["First", "Second"])):
            ok(f"reads {text[:18]!r}", say(text) == want, say(text))
    g.fill("#input", "typed, not sent")
    if ph:                                                  # choosing Chat or Code in the drawer must leave its chats in reach
        g.evaluate("showSide(true)"); g.locator("#modeToggle button[data-mode=code]").tap(); g.wait_for_timeout(500)
        ok("the menu stays open after Chat or Code", g.evaluate("S.mode === 'code' && !document.querySelector('#app').classList.contains('side-hidden')"))
        g.locator("#modeToggle button[data-mode=chat]").tap(); g.wait_for_timeout(500); g.evaluate("showSide(false)")
        g.fill("#input", "typed, not sent")
    g.click("#voiceBtn")
    g.wait_for_function("V.on")
    ok("it listens", g.inner_text("#voiceState") == "Listening", g.inner_text("#voiceState"))
    g.wait_for_function("S.running", timeout=9000)
    t0 = time.time()
    g.wait_for_timeout(1700)
    ok("it speaks while the reply is still being written", len(spoken) > 0 and engine.is_active(g.evaluate("S.chat.id")), spoken)
    ok("and starts within its first words", spoken and spoken[0][1] == "Sure, here is the thing,", spoken[:2])
    print(f"     first piece {spoken[0][0] - t0:.2f} s after the send; the whole reply takes {len(LONG) / 4 * .04:.0f} s", flush=True)
    g.wait_for_timeout(1500)
    g.screenshot(path=f"{O}/voice_{part}.png")
    ok("a saved draft isn't sent", g.evaluate("S.drafts['']?.text || input.value") == "typed, not sent")
    cid = g.evaluate("S.chat.id")
    n = len(spoken)
    g.evaluate("openChat(S.chat.id, true)")                  # another screen changed the chat: the page draws it again
    g.wait_for_timeout(1500)
    later = [x for _, x in spoken[n:]]
    ok("a redraw doesn't say it again", "Sure, here is the thing," not in later, later)
    ok("no code, tables or links read", not any(w in " ".join(x for _, x in spoken) for w in ("SECRET", "python", "http", "|", "**")), spoken)
    ok("a laughing face is a laugh", any("Hahaha!" in x for _, x in spoken), spoken)
    note = chats.load_chat(cid)["messages"][0]["content"]
    ok("the model knows it is spoken", "<voice_mode>" in note and "<voice_mode>" in given[0])
    ok("the page doesn't show that", "read aloud" not in g.inner_text("#transcript"))
    g.wait_for_function("!S.running || document.querySelectorAll('.msg-user').length > 1", timeout=9000)
    at = len(spoken)
    g.wait_for_function("document.querySelectorAll('.msg-user').length > 1 && !S.running", timeout=9000)
    g.wait_for_timeout(700)
    ok("speaking over it stops the long answer", chats.load_chat(cid)["messages"][1]["content"] != LONG, "")
    ok("and it answers the new message", spoken[-1][1] == "Short answer.", spoken[-3:])
    g.evaluate("handle({type: 'approval', approval_id: 'z', call_id: 'none', name: 'Bash'}); handle({type: 'approval', approval_id: 'z', call_id: 'none', name: 'Bash'})")
    g.wait_for_timeout(1200)
    ok("it says once that it needs you", sum("need your okay" in x for _, x in spoken) == 1, spoken[-3:])
    g.click("#voiceMute")
    g.wait_for_timeout(300)
    ok("the microphone can be muted", g.inner_text("#voiceState") == "Microphone off")
    ok("fits the screen", g.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    g.click("#voiceEnd")
    ok("End lets go of the microphone", g.evaluate("!V.on && !V.mic && V.playing.length === 0") and not g.locator("#voiceBar").is_visible())
    n = len(spoken)
    g.fill("#input", "SHORT again")
    g.click("#sendBtn")
    g.wait_for_timeout(1500)
    ok("quiet when it is off", len(spoken) == n and "<voice_mode>" not in given[-1])
    g.evaluate("openSettings('general')")
    g.wait_for_function("document.querySelectorAll('select[aria-label=Voice] option').length === 10")
    g.select_option("select[aria-label=Voice]", "M3")
    g.wait_for_timeout(500)
    ok("the voice can be changed", config.load()["voice"] == "M3")
    g.screenshot(path=f"{O}/voice_{part}_settings.png")
    ok("no page errors", not errs, errs)
    b.close()
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
