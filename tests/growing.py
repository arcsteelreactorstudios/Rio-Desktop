"""RioFlow's own engine: context that grows with the chat, and what keeps it from getting in the PC's way. Made-up engine, card and heat."""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if sys.argv[1] == "-m":                        # started with llama-server's own arguments: the made-up engine
    val = lambda n: sys.argv[sys.argv.index(n) + 1]
    room = int(val("-c"))
    if room == 65536 and "--spec-type" in sys.argv and os.path.exists(os.path.join(os.environ["RIO_HOME"], "no-draft")):
        sys.exit("no draft head")

    class Engine(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def send(self, body, code=200, kind="application/json"):
            self.send_response(code); self.send_header("Content-Type", kind); self.end_headers(); self.wfile.write(body.encode())
        def do_GET(self): self.send(json.dumps({"status": "ok", "data": [], "modalities": {}}))
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            tokens = len(body) // 3 + 60000 * body.count("DENSE")          # "DENSE" is far more tokens than its length says
            if tokens > room:
                return self.send(json.dumps({"error": {"message": f"request ({tokens} tokens) exceeds the available context size ({room} tokens), try increasing it"}}), 400)
            time.sleep(1 if "SLOW" in body else 0)
            self.send("".join(f"data: {json.dumps(d)}\n\n" for d in ({"choices": [{"delta": {"content": f"room {room}"}}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]})) + "data: [DONE]\n\n", kind="text/event-stream")
    ThreadingHTTPServer(("127.0.0.1", int(val("--port"))), Engine).serve_forever()

os.environ["RIO_HOME"] = H = sys.argv[1]
sys.path.insert(0, ".")
import subprocess
from pathlib import Path

from desktop import config, local_server, providers, runtime, safety
from desktop.runtime import RUNTIME

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


Path(H, "rio.gguf").write_bytes(b"x")
card = [None, 0]
with __import__("socket").socket() as free:                    # a port of its own: other tests start their engines at the same time
    free.bind(("127.0.0.1", 0))
    sys.modules["desktop.runtime"]._free_port = lambda *a, port=free.getsockname()[1]: port
RUNTIME._ensure_llama = lambda: Path(sys.executable)
RUNTIME._rio_file = lambda: Path(H, "rio.gguf")
RUNTIME._pick_device = lambda exe: tuple(card)
RUNTIME._free_ram_mib = lambda: 60000
started, real = [], subprocess.Popen


def popen(args, **kw):
    if "--alias" in args:
        started.append((time.monotonic(), args, kw))
        args = [args[0], __file__, *args[1:]]
    return real(args, **kw)


runtime.subprocess.Popen = popen
local_server.on_this_pc = lambda: other[0]
other = [""]
runtime.SETTLE = 1.5
ports = iter(range(8200, 8300))                # its own ones: the catalogue test runs a made-up engine at the same time
runtime._free_port = lambda: next(p for p in ports if __import__("socket").socket().connect_ex(("127.0.0.1", p)))
heat = [50]
safety.temperature = lambda: heat[0]


def say(text, cancel=None):
    notes = []
    turn = providers.stream_turn(config.get_provider("rio"), "rio", "Be kind.", [{"role": "user", "content": text}], [], cancel or threading.Event(), "low")
    try:
        while True:
            e = next(turn)
            notes += [e["server"]] if "server" in e else []
    except StopIteration as end:
        return end.value["content"] if isinstance(end.value, dict) else str(end.value), notes


room = lambda: int(started[-1][1][started[-1][1].index("-c") + 1])
has = lambda said, n: f"room {n}" in str(said)

said, notes = say("hello")
ok("starts small", has(said, 32768) and room() == 32768, (said, room()))
ok("the PC keeps the upper hand", started[0][2]["creationflags"] & subprocess.BELOW_NORMAL_PRIORITY_CLASS)
n = len(started)
say("again")
ok("and stays loaded", len(started) == n)
said, notes = say("word " * 26000)
ok("a longer chat gets more room", has(said, 65536) and any("more room" in x for x in notes), (said, notes))
n = len(started)
said, _ = say("short")
ok("never smaller again while loaded", len(started) == n and has(said, 65536), said)
said, notes = say("DENSE DENSE")
ok("more tokens than guessed: it grows and answers all the same", has(said, 131072) and len(started) == n + 1, (said, notes))
said, _ = say("word " * 110000)
ok("up to the full 256K", has(said, 262144), said)
try:
    say("DENSE " * 6)
    ok("too long for that is an error, not a loop", False)
except RuntimeError as exc:
    ok("too long for that is an error, not a loop", "context size" in str(exc) and room() == 262144, exc)
ok("the chat's own limit stays the full one", providers.context_window(config.get_provider("rio"), "rio") == 262144)
config.update(rio_context=50000)
RUNTIME.stop(); RUNTIME._set("idle")
said, _ = say("word " * 26000)
ok("a limit the user chose is kept", has(said, 50000), said)
config.update(rio_context=0)
Path(H, "no-draft").write_text("")
RUNTIME.stop(); RUNTIME._set("idle")
said, _ = say("word " * 26000)
ok("a start that fails is tried without the draft head", has(said, 65536) and "--spec-type" not in started[-1][1], said)

# ---- with a (made-up) graphics card
card[:] = ["CUDA0", 8000]
RUNTIME.stop(); RUNTIME._set("idle")
say("hello")
ok("layers are fitted to the card", "--fit" in started[-1][1] and RUNTIME.on_gpu)
at = time.monotonic()
say("word " * 26000)
ok("the card gets a rest between two loads", started[-1][0] - at >= 1.4, started[-1][0] - at)
heat[0] = 90
threading.Timer(1, lambda: heat.__setitem__(0, 70)).start()
at = time.monotonic()
_, notes = say("hello")
ok("a hot card is waited for, and it is said", any("90 °C" in x for x in notes) and time.monotonic() - at >= 1, notes)
heat[0] = 90
stop = threading.Event()
threading.Timer(.5, stop.set).start()
at = time.monotonic()
try:
    say("hello", stop)
    ok("Stop works while it waits", False)
except providers.Cancelled:
    ok("Stop works while it waits", time.monotonic() - at < 3)
heat[0] = 50
RUNTIME.make_way()
ok("a game right after a reply: not yet", RUNTIME.ready())
runtime.QUIET = 0
t = threading.Thread(target=say, args=("SLOW",))
t.start(); time.sleep(.4); RUNTIME.make_way()
ok("never in the middle of a reply", RUNTIME.ready()); t.join()
time.sleep(.05); RUNTIME.make_way()
ok("then the card is free for the game", RUNTIME.proc is None and RUNTIME.status["state"] == "idle")
said, _ = say("hello")
ok("and the next message loads RioFlow again, small", has(said, 32768), said)
RUNTIME.proc.kill()
end = time.time() + 20
card[:] = [None, 0]                             # the real one picks the processor once gpu_failed is set
while not (RUNTIME.gpu_failed and RUNTIME.ready()) and time.time() < end:
    time.sleep(.05)
ok("a crash on the card: back on the processor", RUNTIME.ready() and not RUNTIME.on_gpu and "none" in started[-1][1])
RUNTIME.stop(); RUNTIME.gpu_failed = False; RUNTIME._set("idle"); n = len(started); other[0] = "Swift"
try:
    say("hello")
    ok("never beside another model server", False)
except RuntimeError as exc:
    ok("never beside another model server", "Swift is running" in str(exc) and len(started) == n, exc)
RUNTIME.start(); time.sleep(.3)
ok("not when RioFlow starts either", len(started) == n)
other[0] = ""; RUNTIME._free_ram_mib = lambda: 700
try:
    say("hello")
except RuntimeError:
    pass
ok("nor with no memory left", len(started) == n and "almost no memory" in RUNTIME.status["message"], RUNTIME.status)
ok("the full-screen check answers", safety.full_screen() in (True, False))
print("FAILED" if bad else "ALL PASS", bad, flush=True)
os._exit(bool(bad))
