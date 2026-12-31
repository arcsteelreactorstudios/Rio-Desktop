"""The API for other programs: a made-up llama-server behind RioFlow's real path to a model, asked over the real port."""
import base64
import json
import os
import socket
import sys
import threading
import time
import traceback
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

H = Path(sys.argv[1])
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "nohome")
sys.path.insert(0, ".")
(H / "nohome").mkdir(exist_ok=True)
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

import requests
from fastapi.testclient import TestClient

from desktop import config, people, phone, server, share

bad = 0
sys.excepthook = lambda *e: (traceback.print_exception(*e), sys.stderr.flush(), os._exit(1))


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


def until(f, s=10):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.03)
    return False


# ------------------------------------------------------------------ the made-up model server
got, gone, how, running, most = [], [], {"mode": "talk"}, [0], [0]


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        self.send(200, {"data": [{"id": "qwen-x"}]} if self.path.endswith("/models") else {}) if "models" in self.path else self.send(404, {})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self.path.endswith("/chat/completions"):
            return self.send(404, {})
        got.append(body)
        if how["mode"] == "long":
            return self.send(400, {"error": {"message": "the request exceeds the available context size"}})
        running[0] += 1; most[0] = max(most[0], running[0])
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        say = lambda x: (self.wfile.write(b"data: " + json.dumps(x).encode() + b"\n\n"), self.wfile.flush())
        delta = lambda d, f=None: say({"choices": [{"index": 0, "delta": d, "finish_reason": f}]})
        try:
            if how["mode"] == "endless":
                while True:
                    delta({"content": "on "}); time.sleep(.03)
            if how["mode"] == "slow":
                time.sleep(.3)
            if how["mode"] == "tool":
                delta({"tool_calls": [{"index": 0, "id": "c9", "function": {"name": "weather", "arguments": '{"city":'}}]}); delta({"tool_calls": [{"index": 0, "function": {"arguments": '"Oslo"}'}}]}); delta({}, "tool_calls")
            else:
                delta({"reasoning_content": "hmm"}); delta({"content": "Hello "}); delta({"content": "wörld"}); delta({}, "length" if how["mode"] == "cut" else "stop")
            say({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            gone.append(1)
        finally:
            running[0] -= 1


web = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=web.serve_forever, daemon=True).start()
with socket.socket() as s:                                      # not the port of the user's own RioFlow
    s.bind(("127.0.0.1", 0))
    share.PORT = s.getsockname()[1]
phone.addresses = lambda: {"home": "192.168.1.5", "away": ""}
here = config.add_provider("custom", f"http://127.0.0.1:{web.server_port}/v1", "", "Swift", ["qwen-x", "other"])["id"]
online = config.add_provider("openai", "", "sk-made-up", "", ["gpt-x"])["id"]
itself = config.add_provider("custom", f"http://127.0.0.1:{share.PORT}/v1", "", "Me", ["loop"])["id"]
config.set_model(here, "qwen-x", name="Nova", prompt="Answer like a pirate.", default=True)
config.update(user_name="Zed Secret", instructions="secret instructions", introduction="done")
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
url = f"http://127.0.0.1:{share.PORT}/v1"

# ------------------------------------------------------------------ off, and on
r = c.get("/api/share").json()
ok("off at first, and nothing listens", not r["on"] and not r["running"] and not config.load()["share_models"])
ok("only models of this PC, and never itself", [m["id"] for m in r["models"] if m["id"] != "Small-4B"] == ["Nova", "other"], r["models"])
r = c.post("/api/share", json={"on": True}).json()
ok("on, with the model the user talks to", r["on"] and r["running"] and [m["id"] for m in r["models"] if m["on"]] == ["Nova"], r)
key = r["key"]
auth = {"Authorization": f"Bearer {key}"}
ok("the key is not in the settings file or the app's state", key not in config.SETTINGS_FILE.read_text(encoding="utf-8") and key not in c.get("/api/state").text)
ok("no key, no answer", requests.get(url + "/models").status_code == 401 and requests.get(url + "/models", headers={"Authorization": "Bearer rf-wrong"}).status_code == 401
   and requests.post(url + "/chat/completions", json={"model": "Nova"}).status_code == 401 and not got)
ok("nothing else of RioFlow is there", all(requests.get(f"http://127.0.0.1:{share.PORT}{p}", headers={**auth, "x-rio-token": server.TOKEN}).status_code == 404 for p in ("/", "/api/state", "/api/chats", "/docs", "/openapi.json")))
ok("other people's accounts can't change it", not people.may("GET", "/api/share") and not people.may("POST", "/api/share"))
ok("only near addresses", all(share._near(a) for a in ("127.0.0.1", "192.168.1.9", "10.0.0.2", "100.101.1.1")) and not any(share._near(a) for a in ("8.8.8.8", "2600::1", "", "x")))
r = requests.get(url + "/models", headers=auth).json()
ok("it lists the model under the user's name", [m["id"] for m in r["data"]] == ["Nova"] and "qwen" not in json.dumps(r) and requests.get(url + "/models/Nova", headers=auth).json()["id"] == "Nova", r)

# ------------------------------------------------------------------ asking
def ask(headers=auth, **body):
    return requests.post(url + "/chat/completions", headers=headers, json={"model": "Nova", "messages": [{"role": "user", "content": "Hi"}], **body}, stream=bool(body.get("stream")), timeout=20)


r = ask(messages=[{"role": "system", "content": "Be short."}, {"role": "user", "content": "Hi"}, {"role": "developer", "content": "Use metres."}], temperature=.2, max_completion_tokens=50, stop=["END"], evil="x")
a = r.json()
ok("an answer in OpenAI's form", a["object"] == "chat.completion" and a["model"] == "Nova" and a["choices"][0]["message"]["content"] == "Hello wörld" and a["choices"][0]["finish_reason"] == "stop"
   and a["choices"][0]["message"]["reasoning_content"] == "hmm" and a["usage"] == {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14}, a)
sent = got[-1]
ok("the model gets its name, the user's prompt and the program's", sent["model"] == "qwen-x" and sent["messages"][0] == {"role": "system", "content": "Your name is Nova.\n\nAnswer like a pirate.\n\nBe short.\n\nUse metres."} and len(sent["messages"]) == 2, sent)
ok("and the program's settings, only the known ones", (sent["temperature"], sent["max_tokens"], sent["stop"]) == (.2, 50, ["END"]) and "evil" not in sent, sent)
ok("nothing about the user", "ecret" not in json.dumps(got))
r = ask(stream=True, stream_options={"include_usage": True})
lines = [x[6:] for x in r.text.encode("latin-1", "ignore").decode("utf-8", "ignore").splitlines() if x.startswith("data: ")] if r.encoding != "utf-8" else [x[6:] for x in r.text.splitlines() if x.startswith("data: ")]
chunks = [json.loads(x) for x in lines[:-1]]
ok("piece by piece", r.headers["content-type"].startswith("text/event-stream") and lines[-1] == "[DONE]" and "".join(x["choices"][0]["delta"].get("content") or "" for x in chunks if x["choices"]).startswith("Hello w")
   and chunks[0]["choices"][0]["delta"]["role"] == "assistant" and chunks[-2]["choices"][0]["finish_reason"] == "stop" and chunks[-1]["usage"]["total_tokens"] == 14, lines)
how["mode"] = "tool"
TOOL = [{"type": "function", "function": {"name": "weather", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}}}}]
a = ask(tools=TOOL, tool_choice="auto").json()["choices"][0]
ok("tools of the program", got[-1]["tools"] == TOOL and a["finish_reason"] == "tool_calls" and a["message"]["tool_calls"][0]["function"] == {"name": "weather", "arguments": '{"city":"Oslo"}'}, a)
s = [json.loads(x[6:]) for x in ask(tools=TOOL, stream=True).text.splitlines() if x.startswith("data: {")]
ok("also piece by piece", any((x["choices"][0]["delta"].get("tool_calls") or [{}])[0].get("id") == "c9" for x in s) and s[-1]["choices"][0]["finish_reason"] == "tool_calls", s)
how["mode"] = "cut"
PIC = "data:image/png;base64," + base64.b64encode(b"picture").decode()
a = ask(messages=[{"role": "user", "content": "x"}, {"role": "assistant", "content": None, "tool_calls": a["message"]["tool_calls"]}, {"role": "tool", "tool_call_id": "c9", "content": "4 degrees"},
                  {"role": "user", "content": [{"type": "text", "text": "And this?"}, {"type": "image_url", "image_url": {"url": PIC}}]}]).json()
m = got[-1]["messages"]
ok("the results of tools, and pictures", m[3] == {"role": "tool", "tool_call_id": "c9", "content": "4 degrees"} and m[4]["content"][1]["image_url"]["url"] == PIC and m[2]["tool_calls"][0]["id"] == "c9", m)
ok("an answer that was cut off says so", a["choices"][0]["finish_reason"] == "length", a)
how["mode"] = "talk"

# ------------------------------------------------------------------ what can't be done
n = len(got)
wrong = {k: ask(**v).status_code for k, v in {"another model": {"model": "other"}, "an online model": {"model": "gpt-x"}, "no messages": {"messages": []}, "odd messages": {"messages": ["x"]}, "odd role": {"messages": [{"role": "root", "content": "x"}]},
         "only a system message": {"messages": [{"role": "system", "content": "x"}]}, "a picture address": {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "http://127.0.0.1/x.png"}}]}]},
         "broken picture": {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,@@"}}]}]}, "two answers": {"n": 2}, "odd tools": {"tools": [{"x": 1}]}, "odd length": {"max_tokens": "5"}}.items()}
ok("what is wrong is said, and the model isn't bothered", list(wrong.values()) == [404, 404] + [400] * 9 and len(got) == n, wrong)
ok("not JSON", requests.post(url + "/chat/completions", headers=auth, data=b"{{").status_code == 400 and requests.post(url + "/chat/completions", headers=auth, data=b"[1]").status_code == 400)
share.BIGGEST = 1000
ok("too big", ask(messages=[{"role": "user", "content": "x" * 2000}]).status_code == 413)
share.BIGGEST = 64 * 1024 * 1024
how["mode"] = "long"
r, s = ask(), ask(stream=True)
ok("too long for the model, also with stream", r.status_code == s.status_code == 400 and r.json()["error"]["code"] == s.json()["error"]["code"] == "context_length_exceeded", (r.text, s.text))

# ------------------------------------------------------------------ several at once, hanging up, a new key, off
how["mode"], most[0] = "slow", 0
codes = []
ts = [threading.Thread(target=lambda: codes.append(ask().status_code)) for _ in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]
ok("one at a time", codes == [200] * 4 and most[0] == 1, (codes, most))
how["mode"] = "endless"
r = ask(stream=True)
next(r.iter_content(50)); r.close()
ok("a program that hangs up ends the work", until(lambda: gone and not running[0]) and until(lambda: not share._requests), (gone, running, share._requests))
r = ask(stream=True)
it = r.iter_lines(); next(it)
share.WAITING = 0
ok("not endlessly many", ask().status_code == 429)
share.WAITING = 8
new = c.post("/api/share", json={"new_key": True}).json()["key"]
rest = b"".join(x for x in it)
ok("a new key ends what runs and locks the old one out", b"stopped" in rest and new != key and ask().status_code == 401 and until(lambda: not running[0]), rest[-300:])
auth["Authorization"], how["mode"] = f"Bearer {new}", "talk"
ok("and the new one works", ask().status_code == 200)
config.set_model(here, "qwen-x", name="Nova 2")
ok("a new name counts at once", ask().status_code == 404 and ask(model="nova 2").json()["model"] == "Nova 2")
config.set_model(here, "qwen-x", name="", prompt="")
config.set_model(here, "other", name="qwen-x")
r = c.post("/api/share", json={"models": [f"{here}|qwen-x", f"{here}|other", f"{online}|gpt-x", f"{itself}|loop"]}).json()
ok("two with the same name stay apart, and online ones can't get in", [m["id"] for m in r["models"] if m["on"]] == ["qwen-x", "qwen-x (2)"] and len(config.load()["shared_models"]) == 2, r)
ask(model="qwen-x")
ok("an untouched model gets nothing added", got[-1]["messages"] == [{"role": "user", "content": "Hi"}], got[-1]["messages"])
web.shutdown(); web.server_close()
r = ask(model="qwen-x")
ok("a model that is off is said", r.status_code == 503 and "Swift" in r.json()["error"]["message"], r.text)
r = c.post("/api/share", json={"on": False}).json()


def closed():
    try:
        requests.get(url + "/models", headers=auth, timeout=1)
    except requests.RequestException:
        return True


ok("off again: nobody listens", not r["on"] and not config.load()["share_models"] and until(closed))
with socket.socket() as s:
    s.bind(("0.0.0.0", share.PORT)); s.listen()
    r = c.post("/api/share", json={"on": True})
    ok("a taken port is said, and it stays off", r.status_code == 409 and "taken" in r.json()["error"] and not config.load()["share_models"], r.text)
ok("and on once more", c.post("/api/share", json={"on": True}).json()["running"] and requests.get(url + "/models", headers=auth).status_code == 200)
print(f"{bad} failed" if bad else "all good", flush=True)
os._exit(bool(bad))
