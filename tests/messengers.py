"""Telegram, Discord, Slack and WhatsApp, each against a made-up service on this PC."""
import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

H = sys.argv[1]
os.environ["RIO_HOME"] = H
sys.path.insert(0, ".")
import keyring
kept = {}
keyring.get_password = lambda s, n: kept.get(n)
keyring.set_password = lambda s, n, v: kept.__setitem__(n, v)
keyring.delete_password = lambda s, n: kept.pop(n)

import httpx
from aiohttp import web
from PIL import Image

from desktop import chats, config, engine, learn, messengers as ms, notices, providers, surveillance

bad, plan = 0, []


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:900], flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.05)
    return False


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    if plan:
        name, args = plan.pop(0)
        yield "Let me see."
        return {"role": "assistant", "content": "Let me see.", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
    last = messages[-1]
    said = f"echo: {last['content'][:60]}" + (" +picture" if last.get("images") else "") + (" x" * 3000 if "long" in last["content"] else "")
    yield said
    return {"role": "assistant", "content": said}


providers.stream_turn, providers.context_window, providers.sees = fake, lambda *a: 0, lambda p: True
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.later = lambda *a: None
pid = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Maker", ["seer", "thinker"])["id"]
config.update(default_model={"provider": pid, "model": "seer"}, permission_mode="ask", learn=False, default_cwd=H)
b = io.BytesIO(); Image.new("RGB", (50, 50), (9, 9, 9)).save(b, "PNG"); PNG = b.getvalue()

# ------------------------------------------------------------------ the made-up services
out, tg_in, sockets, identified = [], [], {}, []          # out: (service, address, text, buttons, picture)
app = web.Application()
R = web.RouteTableDef()


@R.post("/bot{token}/{method}")
async def telegram(req):
    if req.match_info["token"] != "T1":
        return web.json_response({"ok": False}, status=401)
    m = req.match_info["method"]
    d = await req.post() if "multipart" in req.content_type else await req.json()
    if m == "getUpdates":
        for _ in range(20):
            new = [u for u in tg_in if u["update_id"] >= d["offset"]]
            if new:
                return web.json_response({"ok": True, "result": new})
            await asyncio.sleep(.05)
        return web.json_response({"ok": True, "result": []})
    if m in ("sendMessage", "sendPhoto"):
        out.append(("telegram", str(d["chat_id"]), d.get("text") or d.get("caption"), [x[0]["callback_data"] for x in (d.get("reply_markup") or {}).get("inline_keyboard", [])] if m == "sendMessage" else [], m == "sendPhoto"))
    return web.json_response({"ok": True, "result": {"username": "my_bot", "file_path": "p/1.png"}})


@R.get("/file/bot{token}/p/1.png")
async def tg_file(req): return web.Response(body=PNG)


@R.get("/d/users/@me")
async def dc_me(req): return web.json_response({"username": "dbot"} if req.headers["Authorization"] == "Bot D1" else {}, status=200 if req.headers["Authorization"] == "Bot D1" else 401)
@R.get("/d/gateway/bot")
async def dc_gate(req): return web.json_response({"url": f"ws://127.0.0.1:{port}/dws"})
@R.get("/dws/")
async def dc_ws(req):
    ws = web.WebSocketResponse(); await ws.prepare(req)
    await ws.send_json({"op": 10, "d": {"heartbeat_interval": 40000}})
    async for m in ws:
        d = json.loads(m.data)
        if d["op"] == 2:
            identified.append(d["d"]); sockets["discord"] = ws
            await ws.send_json({"op": 0, "s": 1, "t": "READY", "d": {}})
    return ws
@R.post("/d/channels/{c}/messages")
async def dc_send(req):
    d = json.loads((await req.post())["payload_json"]) if "multipart" in req.content_type else await req.json()
    out.append(("discord", req.match_info["c"], d["content"], [b["custom_id"] for r in d.get("components", []) for b in r["components"]], "multipart" in req.content_type)); return web.json_response({})
@R.post("/d/channels/{c}/typing")
async def dc_typing(req): return web.Response(status=204)
@R.post("/d/interactions/{i}/{t}/callback")
async def dc_cb(req): return web.Response(status=204)


@R.post("/s/{method}")
async def slack(req):
    m = req.match_info["method"]; d = dict(await req.post()) if "urlencoded" in req.content_type else await req.json()
    if m == "chat.postMessage":
        out.append(("slack", d["channel"], d["text"], [e["value"] for b in d.get("blocks", []) if b["type"] == "actions" for e in b["elements"]], False))
    if m == "files.completeUploadExternal":
        out.append(("slack", d["channel_id"], "", [], True))
    return web.json_response({"ok": True, "url": f"ws://127.0.0.1:{port}/sws", "user": "sbot", "upload_url": f"http://127.0.0.1:{port}/up", "file_id": "F1"})
@R.post("/up")
async def up(req): return web.Response()
@R.get("/sws")
async def sl_ws(req):
    ws = web.WebSocketResponse(); await ws.prepare(req); sockets["slack"] = ws
    await ws.send_json({"type": "hello"})
    async for _ in ws: pass
    return ws


@R.get("/w/{p}")
async def wa_get(req): return web.json_response({"display_phone_number": "+1 555"})
@R.post("/w/{p}/messages")
async def wa_send(req):
    d = await req.json(); i = d.get("interactive")
    out.append(("whatsapp", d["to"], (d.get("text") or (i or {}).get("body") or {}).get("body", ""), [x["reply"]["id"] for x in i["action"]["buttons"]] if i else [], d["type"] == "image")); return web.json_response({})
@R.post("/w/{p}/media")
async def wa_media(req): return web.json_response({"id": "M"})


app.add_routes(R)
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
loop = asyncio.new_event_loop()


def serve():
    asyncio.set_event_loop(loop)
    runner = web.AppRunner(app); loop.run_until_complete(runner.setup()); loop.run_until_complete(web.SockSite(runner, s).start()); loop.run_forever()


threading.Thread(target=serve, daemon=True).start()
ms.Telegram.api, ms.Discord.api, ms.Slack.api, ms.WhatsApp.api = (f"http://127.0.0.1:{port}" + x for x in ("", "/d", "/s", "/w"))
f = socket.socket(); f.bind(("127.0.0.1", 0)); ms.PORT = f.getsockname()[1]; f.close()
push = lambda service, d: asyncio.run_coroutine_threadsafe(sockets[service].send_json(d), loop).result(5)
n = [0]


def tg(text="", who=7, kind="private", **more):
    n[0] += 1
    tg_in.append({"update_id": n[0], "message": {"from": {"id": who, "first_name": "Zed"}, "chat": {"id": who if kind == "private" else -5, "type": kind}, "text": text, **more}})


def tap(data, who=7):
    n[0] += 1
    tg_in.append({"update_id": n[0], "callback_query": {"id": "q", "from": {"id": who}, "data": data}})


def heard(service, word, after=0, s=15):
    until(lambda: any(o[0] == service and word in str(o[2]) for o in out[after:]), s)
    return next((o for o in out[after:] if o[0] == service and word in str(o[2])), None)


# ------------------------------------------------------------------ Telegram, everything
try:
    ms.connect("telegram", {"token": "wrong"}); ok("a wrong token is refused", False)
except ValueError as exc:
    ok("a wrong token is refused", "BotFather" in str(exc) and "wrong" not in str(exc), exc)
p = ms.connect("telegram", {"token": " T1\n"})
code = p["code"]
ok("connected, waiting for the code", p["bot"] == "@my_bot" and len(code) == 8 and not p["paired"], p)
ok("the key is only in the credential manager", "T1" in kept["messenger:telegram#0"] and "T1" not in config.SETTINGS_FILE.read_text() if hasattr(config, "SETTINGS_FILE") else True)
tg("hello"); tg("/chats"); tg(code, kind="group"); time.sleep(1)
ok("strangers and groups get no answer at all", not out and not ms.public()["telegram"]["paired"], out)
tg(code.lower())
ok("the code connects this account", heard("telegram", "only listen to you") and ms.public()["telegram"]["name"] == "Zed")
k = len(out); tg("let me in", who=8); tg(code, who=8); time.sleep(.7)
ok("nobody else after that", len(out) == k and config.load()["messengers"]["telegram"]["owner"] == "7", out[k:])
tg("What is up?")
ok("an answer comes", heard("telegram", "echo: What is up?"), out)
cid = config.load()["messengers"]["telegram"]["chat"]
ok("it is a normal chat", chats.load_chat(cid)["messages"][0]["content"] == "What is up?")
k = len(out); tg("something long"); until(lambda: len([o for o in out[k:]]) >= 2)
ok("a long answer comes in parts", all(len(o[2]) <= 4000 for o in out[k:]) and len(out[k:]) == 2, [len(o[2]) for o in out[k:]])
tg("", photo=[{"file_id": "a"}], caption="look"); ok("a picture arrives", heard("telegram", "+picture"), out[-2:])
k = len(out); tg("/new code"); heard("telegram", "Code chat", k)
code_chat = config.load()["messengers"]["telegram"]["chat"]
ok("/new code", chats.load_chat(code_chat)["mode"] == "code" and code_chat != cid)
plan.append(("Write", {"file_path": f"{H}/made.txt", "content": "hi"})); k = len(out); tg("make a file")
q = heard("telegram", "May I do this?", k)
ok("it asks before writing", q and len(q[3]) == 2 and not Path(H, "made.txt").exists(), out[k:])
tap(q[3][0], who=8); time.sleep(.5); ok("someone else's tap does nothing", not Path(H, "made.txt").exists())
tap(q[3][0]); ok("Yes lets it", until(lambda: Path(H, "made.txt").exists()) and heard("telegram", "echo", k))
plan.append(("Write", {"file_path": f"{H}/no.txt", "content": "hi"})); k = len(out); tg("another"); heard("telegram", "May I do this?", k); tg("/no")
ok("/no doesn't", heard("telegram", "echo", k) and not Path(H, "no.txt").exists())
k = len(out); tap(q[3][0]); ok("an old button says so", heard("telegram", "answered already", k))
plan.append(("AskUserQuestion", {"questions": [{"question": "Which colour?", "header": "c", "options": [{"label": "Red"}, {"label": "Blue"}]}]})); k = len(out); tg("ask me")
q = heard("telegram", "Which colour?", k); tap(q[3][1])
ok("a question is answered with a button", heard("telegram", "Blue", k + 1), out[k:])
k = len(out); tg("/chats"); r = heard("telegram", "1.", k); tg("/open 2"); ok("another chat opens", heard("telegram", "“", k + 1) and config.load()["messengers"]["telegram"]["chat"] != code_chat, out[k:])
k = len(out); tg("/open 99"); ok("a wrong number is explained", heard("telegram", "first, then the number", k), out[k:])
tg("/model"); nr = next(l for l in heard("telegram", ". thinker", k)[2].splitlines() if l.endswith(". thinker")).split(".")[0]; tg(f"/model {nr}"); heard("telegram", "next message on", k)
ok("the model is picked", chats.load_chat(config.load()["messengers"]["telegram"]["chat"])["model"] == "thinker", out[-4:])
k = len(out); tg("/away 120 back late"); heard("telegram", "good time", k)
ok("going out", surveillance.load()["away"]["note"] == "back late" and surveillance.away() == "away")
tg("/status"); ok("status", heard("telegram", "Surveillance is off. You are out.", k), out[k:])
pic = Path(H, "alert.jpg"); Image.new("RGB", (30, 30)).save(pic)
k = len(out); notices.push("needs", "Surveillance: Door", "A man is there", "", picture=str(pic))
until(lambda: any("A man is there" in str(o[2]) for o in out[k:]))
ok("an alert comes with its picture", any(o[4] and "A man is there" in o[2] for o in out[k:]), out[k:])

# ------------------------------------------------------------------ the others
p = ms.connect("discord", {"token": "D1"}); until(lambda: "discord" in sockets)
ok("Discord only gets direct messages", identified and identified[0]["intents"] == 4096)
dm = lambda text, who="70", **m: push("discord", {"op": 0, "s": 2, "t": "MESSAGE_CREATE", "d": {"author": {"id": who, "username": "zed"}, "channel_id": "c" + who, "content": text, **m}})
dm(p["code"], guild_id="1"); time.sleep(.4); ok("not in a server", not ms.public()["discord"]["paired"])
dm(p["code"]); ok("Discord: connected", heard("discord", "!new")); dm("hey"); ok("Discord: an answer", heard("discord", "echo: hey"))
plan.append(("Write", {"file_path": f"{H}/d.txt", "content": "hi"})); dm("!new code"); heard("discord", "Code chat"); dm("write"); q = heard("discord", "May I do this?")
push("discord", {"op": 0, "s": 3, "t": "INTERACTION_CREATE", "d": {"id": "i", "token": "t", "type": 3, "user": {"id": "70"}, "data": {"custom_id": q[3][0]}}})
ok("Discord: a button", until(lambda: Path(H, "d.txt").exists()))

p = ms.connect("slack", {"token": "xoxb-1", "app": "xapp-1"}); until(lambda: "slack" in sockets and ms.public()["slack"]["ready"])
im = lambda text, **m: push("slack", {"type": "events_api", "envelope_id": "e", "payload": {"event": {"type": "message", "channel_type": "im", "user": "U1", "channel": "D1", "text": text, **m}}})
im(p["code"]); ok("Slack: connected", heard("slack", "only listen to you")); im("a <b>"); ok("Slack: an answer, with its signs escaped", heard("slack", "echo: a &lt;b&gt;"), out[-1])
im("me", bot_id="B1"); time.sleep(.3); ok("Slack: it doesn't talk to itself", not heard("slack", "echo: me", 0, .5))

p = ms.connect("whatsapp", {"token": "W1", "phone": "55", "secret": "shh"})
until(lambda: ms.public()["whatsapp"]["ready"]); base = f"http://127.0.0.1:{ms.PORT}/whatsapp"
ok("WhatsApp's check of the address", httpx.get(base, params={"hub.mode": "subscribe", "hub.verify_token": p["verify"], "hub.challenge": "42"}).text == "42" and httpx.get(base, params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"}).status_code == 403)
def wa(text, mid, key="shh", kind=None):
    body = json.dumps({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "55"}, "contacts": [{"wa_id": "44", "profile": {"name": "Zed"}}], "messages": [{"from": "44", "id": mid, **(kind or {"type": "text", "text": {"body": text}})}]}}]}]}).encode()
    return httpx.post(base, content=body, headers={"X-Hub-Signature-256": "sha256=" + hmac.new(key.encode(), body, hashlib.sha256).hexdigest()}).status_code
ok("a message with a wrong signature is refused", wa(p["code"], "0", "bad") == 403 and not ms.public()["whatsapp"]["paired"])
wa(p["code"], "1"); ok("WhatsApp: connected", heard("whatsapp", "only listen to you"))
wa("yo", "2"); wa("yo", "2"); heard("whatsapp", "echo: yo"); time.sleep(.6)
ok("WhatsApp: one answer, though the message came twice", sum("echo: yo" in o[2] for o in out if o[0] == "whatsapp") == 1)
ok("nothing else is at that address", all(httpx.get(f"http://127.0.0.1:{ms.PORT}{x}").status_code == 404 for x in ("/", "/api/state", "/docs")))

# ------------------------------------------------------------------ guessing the code, and leaving
code = ms.pair("telegram")["code"]
for i in range(9): tg(f"WRONG{i:03}", who=9)
until(lambda: ms._links["telegram"].tries >= 8); time.sleep(.5); tg(code, who=9); time.sleep(.7)
ok("after eight wrong codes the right one is dead", config.load()["messengers"]["telegram"]["owner"] == "7")
for x in list(ms.SERVICES): ms.disconnect(x)
ok("disconnected, and the keys are gone", not kept and not config.load()["messengers"], kept.keys())
k = len(out); tg("still there?"); time.sleep(.8); ok("and it is silent", len(out) == k, out[k:])
print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.stdout.flush()
os._exit(bool(bad))
