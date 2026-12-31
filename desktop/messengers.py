"""RioFlow in Telegram, Discord, Slack and WhatsApp: write to it there, get its answers and alerts, approve what it asks.

The user makes a bot of their own at the service (the steps are in SERVICES) and gives RioFlow its key. Then they write the code
that RioFlow shows to the bot: from then on only that one account is listened to; everybody else gets nothing. All of them but
WhatsApp are reached from this PC, so nothing has to be opened to the internet. WhatsApp only sends messages to a public
address: desktop/messengers.py then listens on a port of its own that knows nothing but WhatsApp's signed messages.

What is written goes to a normal chat of RioFlow. Commands start with / or, where the service keeps that for itself, with !
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import secrets
import threading
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from PIL import Image

from desktop import chats, config, engine, notices, surveillance

PORT = 47617                                   # only for WhatsApp's messages
CODE_LIVES = 15 * 60
TRIES = 8                                      # wrong codes before a new one is needed
GRAPH = "https://graph.facebook.com/v23.0"
SERVICES = {
    "telegram": {"label": "Telegram", "keys": {"token": "Bot token"}, "page": "https://t.me/BotFather", "most": 4000, "steps": [
        "Open Telegram and write to @BotFather (the one with the blue tick).", "Send /newbot, then a name and a user name that ends in bot.", "BotFather answers with a token. Paste it here."]},
    "discord": {"label": "Discord", "keys": {"token": "Bot token"}, "page": "https://discord.com/developers/applications", "most": 1900, "steps": [
        "On Discord's developer page press New Application and give it a name.", "Under Bot press Reset Token, and paste the token here.",
        "Under OAuth2 > URL Generator tick bot, open the address it makes, and add the bot to a server of your own. Discord only lets you write to bots that share a server with you.", "Then open the bot's profile there and send it a direct message."]},
    "slack": {"label": "Slack", "keys": {"token": "Bot token (xoxb-…)", "app": "App token (xapp-…)"}, "page": "https://api.slack.com/apps", "most": 3500, "steps": [
        "On Slack's app page press Create New App, From scratch, and choose your workspace.", "Under Socket Mode switch it on and make a token with connections:write. That is the app token.",
        "Under OAuth & Permissions add the bot scopes chat:write, im:history, files:read and files:write. Under Event Subscriptions switch events on and add the bot event message.im. Under Interactivity switch it on.",
        "Under App Home tick “Allow users to send messages from the messages tab”.", "Press Install to Workspace. The bot token is under OAuth & Permissions."]},
    "whatsapp": {"label": "WhatsApp", "keys": {"token": "Access token", "phone": "Phone number ID", "secret": "App secret"}, "page": "https://developers.facebook.com/apps", "most": 3900, "public": True, "steps": [
        "WhatsApp has no personal bots, so this needs a free Meta developer account and a phone number that isn't used in WhatsApp (Meta lends you a test number).",
        "On Meta's page make an app of the type Business and add WhatsApp. Under API Setup you find the phone number ID; add your own number as a recipient there. The app secret is under App settings > Basic.",
        "The access token on that page ends after a day. For a lasting one make a system user in the Business settings and give it whatsapp_business_messaging.",
        "WhatsApp has to reach this PC from the internet. With Tailscale, run in a terminal:  tailscale funnel --bg --set-path /whatsapp http://127.0.0.1:47617/whatsapp  (this makes only that one address public).",
        "Under WhatsApp > Configuration enter https://your-pc.your-tailnet.ts.net/whatsapp and the verify token that RioFlow shows, and subscribe to messages."],
        "note": "Meta's rules for WhatsApp restrict general AI assistants, and they have changed several times in 2026, also by country. Meta can block the number. WhatsApp also only lets a bot write first within 24 hours after your last message, so alerts can fail. For alerts Telegram is the better choice."},
}
HELP = """Write to me like in the app. These also work ({p} at the start):
{p}new  start a new chat ({p}new code for one that can work with files on the PC)
{p}chats  your last chats, {p}open 2 goes to one
{p}model  the models, {p}model 2 picks one
{p}effort low, medium, high, extra or max
{p}status  what is going on, {p}stop stops it
{p}research  followed by a question: Deep research
{p}away 120  you are out for 120 minutes, {p}back you are home
{p}watch on, {p}watch off  Surveillance
{p}look  a picture from the camera, {p}recap what happened today
{p}yes, {p}no  answer what I ask for"""
COMMANDS = {"new": "New chat", "chats": "Your last chats", "model": "Choose a model", "effort": "How hard to think", "status": "What is going on", "stop": "Stop it", "research": "Deep research",
            "away": "You are out, for so many minutes", "back": "You are home", "watch": "Surveillance on or off", "look": "A picture from the camera", "recap": "What the cameras saw", "help": "What I can do"}

_links: dict[str, "Link"] = {}
_lock = threading.RLock()
_relay: threading.Thread | None = None


class Refused(Exception):
    """The service doesn't take the key."""


def _all() -> dict:
    return config.load()["messengers"]


def _put(service: str, **changes):
    with _lock:
        every = _all()
        config.update(messengers={**every, service: {**every.get(service, {}), **changes}})


def _keys(service: str) -> dict:
    try:
        return json.loads(config.secret(f"messenger:{service}") or "{}")
    except ValueError:
        return {}


# ===================================================================== one connected messenger
class Link:
    """What all services have in common. The rest: go() receives until it is stopped, post() sends."""
    service = ""
    sign = "/"

    def __init__(self, keys: dict):
        self.keys, self.stopping, self.problem, self.ready = keys, threading.Event(), "", False
        self.code, self.code_until, self.tries = "", 0.0, 0
        self.followed: set[str] = set()
        self.http = httpx.Client(timeout=20)
        self.offered: list = []                # what the last /chats or /model listed

    @property
    def mine(self) -> dict:
        return _all().get(self.service, {})

    def new_code(self) -> str:
        self.code, self.code_until, self.tries = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8)), time.time() + CODE_LIVES, 0
        return self.code

    # ------------------------------------------------------------ each service
    def check(self) -> str:
        """Try the keys. Returns the bot's name; Refused when they are wrong."""
        raise NotImplementedError

    def go(self):
        raise NotImplementedError

    def post(self, to: str, text: str, buttons: list[tuple[str, str]] | None = None, picture: bytes | None = None):
        raise NotImplementedError

    def typing(self, to: str):
        pass

    # ------------------------------------------------------------ running
    def start(self):
        threading.Thread(target=self._run, daemon=True, name=f"messenger-{self.service}").start()

    def _run(self):
        wait = 3
        while not self.stopping.is_set():
            began = time.time()
            try:
                self.go()
                self.problem = self.problem or "the connection ended"
            except Refused as exc:
                self.ready, self.problem = False, str(exc)
                return
            except Exception as exc:           # their text can hold the key: only its kind is shown
                self.problem = f"no connection ({type(exc).__name__})"
            self.ready = False
            wait = 3 if time.time() - began > 120 else min(wait * 2, 300)
            self.stopping.wait(wait)

    def stop(self):
        self.stopping.set()

    def say(self, text: str, buttons=None, picture: bytes | None = None, to: str = ""):
        """To the owner. Long texts go in parts."""
        to = to or self.mine.get("address", "")
        if not to:
            return
        most, parts = SERVICES[self.service]["most"], []
        text = text.strip() or "(empty)"
        while len(text) > most:
            cut = max(text.rfind("\n", most // 2, most), text.rfind(" ", most // 2, most))
            cut = cut if cut > 0 else most
            parts.append(text[:cut])
            text = text[cut:].strip()
        parts.append(text)
        try:
            for i, part in enumerate(parts):
                self.post(to, part, buttons if i == len(parts) - 1 else None, picture if not i else None)
        except httpx.HTTPError as exc:
            self.problem = f"a message couldn't be sent ({type(exc).__name__})"

    # ------------------------------------------------------------ what comes in
    def got(self, who: str, address: str, name: str, text: str, picture: bytes | None = None):
        """A private message. who: the account; address: where answers go."""
        text = (text or "").strip()
        if who != self.mine.get("owner"):
            self._stranger(who, address, name, text)
            return
        try:
            self._mine(text, picture)
        except (KeyError, ValueError, RuntimeError, OSError) as exc:
            self.say(str(exc).strip("'\"") if not isinstance(exc, KeyError) else "I can't find that.")

    def _stranger(self, who: str, address: str, name: str, text: str):
        """Only the right code counts. Nobody learns from an answer whether RioFlow is here."""
        if not self.code or time.time() > self.code_until or self.tries >= TRIES or not text:
            return
        if not hmac.compare_digest(text.strip().upper().encode(), self.code.encode()):
            self.tries += 1
            return
        self.code = ""
        _put(self.service, owner=who, address=address, name=name[:60], chat="")
        self.say(f"Connected. From now on I only listen to you here.\n\n{HELP.format(p=self.sign)}")

    def pressed(self, who: str, data: str):
        """A button: "a:<chat>:<approval>:<answer>"."""
        if who != self.mine.get("owner"):
            return
        kind, cid, aid, answer = (data.split(":", 3) + ["", "", ""])[:4]
        run = engine.RUNS.get(cid)
        box = run.approvals.get(aid) if run else None
        if kind != "a" or not box:
            self.say("That is answered already.")
        elif box["type"] == "question":
            asked = next((e for e in reversed(run.events[:]) if e.get("approval_id") == aid and e["type"] == "question"), None)
            options = asked["questions"][0]["options"] if asked else []
            if answer.isdigit() and int(answer) < len(options):
                run.resolve(aid, "answer", [[options[int(answer)]["label"]]])
        else:
            run.resolve(aid, "allow" if answer == "yes" else "deny")

    def _chat(self) -> str:
        cid = self.mine.get("chat")
        try:
            if cid:
                return chats.load_chat(cid)["id"]
        except (OSError, ValueError):
            pass
        return self._new("chat")

    def _new(self, mode: str) -> str:
        cid = chats.new_chat(mode=mode)["id"]
        _put(self.service, chat=cid)
        return cid

    def _mine(self, text: str, picture: bytes | None):
        if text[:1] in "/!" and len(text) > 1 and (word := text[1:].split()[0].lower().split("@")[0]) in {*COMMANDS, "start", "open", "yes", "no"}:
            return self._command(word, text[1:].split(maxsplit=1)[1].strip() if len(text.split()) > 1 else "")
        if not text and not picture:
            return self.say("I can read text and pictures here.")
        self._send(text or "What is this?", picture)

    def _send(self, text: str, picture: bytes | None = None, research: bool = False):
        cid = self._chat()
        files = [{"image": "data:image/jpeg;base64," + base64.b64encode(_small(picture)).decode()}] if picture else None
        sent = engine.send(cid, text, files, research=research)
        self.follow(cid)
        if sent["queued"]:
            self.say("I'm still working and read this in the middle of it.")

    def _command(self, word: str, rest: str):
        s, cid = self.sign, self.mine.get("chat", "")
        if word in ("help", "start"):
            return self.say(HELP.format(p=s))
        if word == "new":
            self._new("code" if rest.lower() == "code" else "chat")
            return self.say("A new chat. I can work with files on the PC here." if rest.lower() == "code" else "A new chat. What is it about?")
        if word == "chats":
            self.offered = [("chat", c["id"]) for c in chats.list_saved("")[:15] if not c["helper_of"]][:10]
            names = {c["id"]: c["title"] for c in chats.list_saved("")}
            return self.say("\n".join(f"{i}. {names[c]}" + (" (here)" if c == cid else "") for i, (_, c) in enumerate(self.offered, 1)) + f"\n\n{s}open and the number goes to one." if self.offered else "There are no chats yet.")
        if word == "open":
            pick = self._picked("chat", rest, f"{s}chats")
            _put(self.service, chat=pick)
            chat = chats.load_chat(pick)
            last = next((m["content"] for m in reversed(chat["messages"]) if m["role"] == "assistant" and m.get("content")), "")
            if engine.is_active(pick):
                self.follow(pick)
            return self.say(f"“{chat['title']}”" + (f"\n\n{last[-1500:]}" if last else ""))
        if word == "model":
            if not rest:
                self.offered = [("model", (p["id"], m)) for p in config.providers() for m in p.get("models") or []][:40]
                name = lambda p, m: config.model_prefs(p, m).get("name") or m
                return self.say("\n".join(f"{i}. {name(*pm)}" for i, (_, pm) in enumerate(self.offered, 1)) + f"\n\n{s}model and the number picks one for this chat.")
            provider, model = self._picked("model", rest, f"{s}model")
            engine.change_chat(self._chat(), {"provider": provider, "model": model})
            return self.say("This chat uses it from the next message on.")
        if word == "effort":
            if rest.lower() not in chats.EFFORTS:
                return self.say("low, medium, high, extra or max?")
            engine.change_chat(self._chat(), {"effort": rest.lower()})
            return self.say("Done.")
        if word == "stop":
            if not engine.is_active(cid):
                return self.say("Nothing is running in this chat.")
            engine.RUNS[cid].stop()
            return None
        if word == "status":
            busy = [c for c in engine.overview() if c["state"] in ("working", "needs")]
            watch = surveillance.public()
            return self.say(("\n".join(f"{'Needs you' if c['state'] == 'needs' else 'Working'}: {c['title']}" for c in busy) or "Nothing is running.")
                            + f"\nSurveillance is {'on' if watch['on'] else 'off'}." + ({"away": " You are out.", "late": " You are out, longer than planned."}.get(watch["away"], "")))
        if word == "research":
            return self._send(rest, research=True) if rest else self.say(f"Write the question behind it: {s}research …")
        if word in ("yes", "no"):
            run = engine.RUNS.get(cid)
            asked = next(((a, b) for a, b in list(run.approvals.items()) if b["type"] == "approval"), None) if run else None
            if not asked:
                return self.say("Nothing is waiting for that.")
            run.resolve(asked[0], "allow" if word == "yes" else "deny")
            return None
        if word == "away":
            number = rest.split()[0] if rest else "0"
            if not number.replace(".", "", 1).isdigit():
                return self.say(f"Say how many minutes: {s}away 120")
            data = surveillance.set_away(float(number), " ".join(rest.split()[1:]))
            return self.say(("Have a good time. " + ("I tell you when I see someone I don't know." if data["on"] else f"Surveillance is off. {s}watch on switches it on.")))
        if word == "back":
            surveillance.set_away(None)
            return self.say("Welcome back.")
        if word == "watch":
            if rest.lower() not in ("on", "off"):
                return self.say(f"{s}watch on or {s}watch off?")
            surveillance.switch(rest.lower() == "on")
            return self.say(f"Surveillance is {rest.lower()}.")
        if word == "look":
            cam = surveillance.find_camera(rest)
            return self.say(cam["name"], picture=surveillance.look(cam["id"]))
        seen = surveillance.recap(24)["seen"]
        return self.say("\n".join(seen[-40:]) if seen else "Nothing in the last 24 hours.")

    def _picked(self, kind: str, rest: str, how: str):
        if not rest.isdigit() or not 0 < int(rest) <= len(self.offered) or self.offered[0][0] != kind:
            raise ValueError(f"Send {how} first, then the number.")
        return self.offered[int(rest) - 1][1]

    # ------------------------------------------------------------ what goes out
    def follow(self, cid: str):
        """Send this chat's answer when it is there, and ask what has to be asked."""
        with _lock:
            if cid in self.followed:
                return
            self.followed.add(cid)
        threading.Thread(target=self._follow, args=(cid,), daemon=True).start()

    def _follow(self, cid: str):
        try:
            run, seen, parts, asked, typed = engine.RUNS.get(cid), 0, [""], set(), 0.0
            while run and not self.stopping.is_set():
                new = run.wait_events(seen, 4)
                seen += len(new)
                for e in new:
                    if e["type"] == "token":
                        parts[-1] += e["text"]
                    elif e["type"] == "assistant_start":
                        parts.append("")
                    elif e["type"] in ("approval", "question") and e["approval_id"] in run.approvals and e["approval_id"] not in asked:
                        asked.add(e["approval_id"])
                        self._ask(cid, e)
                    elif e["type"] == "error":
                        parts.append(f"It stopped with an error: {e['message'][:500]}")
                if not new and run.done:
                    break
                if time.time() - typed > 4 and not run.approvals and self.mine.get("address"):
                    typed = time.time()
                    try:
                        self.typing(self.mine["address"])
                    except httpx.HTTPError:
                        pass
            text = "\n\n".join(p.strip() for p in parts if p.strip())
            if run and not self.stopping.is_set():
                self.say(text or ("Stopped." if run.cancel.is_set() else "Done."))
        finally:
            self.followed.discard(cid)

    def _ask(self, cid: str, e: dict):
        aid = e["approval_id"]
        if e["type"] == "approval":
            detail = str(e.get("detail") or "")
            text = "\n\n".join(x for x in ("May I do this?", str(e.get("warning") or ""), str(e.get("summary") or e["name"]), detail[:1500] + (f"\n… {len(detail) - 1500} more characters: see all of it in RioFlow" if len(detail) > 1500 else "")) if x)
            return self.say(text, [("Yes", f"a:{cid}:{aid}:yes"), ("No", f"a:{cid}:{aid}:no")])
        questions = e["questions"]
        text = "\n\n".join(q["question"] + "".join(f"\n- {o['label']}" + (f": {o['description']}" if o.get("description") else "") for o in q.get("options") or []) for q in questions)
        one = questions[0] if len(questions) == 1 and not questions[0].get("multiSelect") else None
        return self.say(text + ("" if one else "\n\nWrite your answer."), [(o["label"], f"a:{cid}:{aid}:{i}") for i, o in enumerate(one["options"][:10])] if one and one.get("options") else None)


def _small(picture: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(picture)).convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise ValueError("I can't open this picture.") from None
    img.thumbnail((1600, 1600))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


# ===================================================================== Telegram
class Telegram(Link):
    service, api = "telegram", "https://api.telegram.org"

    def _call(self, method: str, timeout: float = 20, files=None, **data):
        r = self.http.post(f"{self.api}/bot{self.keys['token']}/{method}", timeout=timeout, **({"data": data, "files": files} if files else {"json": data}))
        got = r.json()
        if r.status_code in (401, 404):
            raise Refused("Telegram doesn't take this token. Copy it again from BotFather.")
        if r.status_code == 409:
            raise Refused("Another program uses this bot. Make a new bot for RioFlow.")
        if r.status_code == 429:
            self.stopping.wait(min(60, (got.get("parameters") or {}).get("retry_after", 5)))
        if not got.get("ok"):
            raise httpx.HTTPError(f"Telegram: {r.status_code}")
        return got["result"]

    def check(self) -> str:
        return "@" + self._call("getMe")["username"]

    def go(self):
        self._call("setMyCommands", commands=[{"command": k, "description": v} for k, v in COMMANDS.items()])
        after = 0
        while not self.stopping.is_set():
            for u in self._updates(after):
                after = u["update_id"] + 1
                self._update(u)

    def _updates(self, after: int) -> list:
        r = self.http.post(f"{self.api}/bot{self.keys['token']}/getUpdates", timeout=65, json={"offset": after, "timeout": 50, "allowed_updates": ["message", "callback_query"]})
        if r.status_code in (401, 404, 409):
            self._call("getMe")
            raise Refused("Another program uses this bot. Make a new bot for RioFlow.")
        if r.status_code != 200:
            raise httpx.HTTPError(f"Telegram: {r.status_code}")
        self.ready, self.problem = True, ""
        return r.json()["result"]

    def _update(self, u: dict):
        if q := u.get("callback_query"):
            self._call("answerCallbackQuery", callback_query_id=q["id"])
            return self.pressed(str(q["from"]["id"]), q.get("data") or "")
        m = u.get("message") or {}
        if (m.get("chat") or {}).get("type") != "private" or not m.get("from"):         # never in groups
            return None
        who, picture = str(m["from"]["id"]), None
        if m.get("photo") and who == self.mine.get("owner"):
            path = self._call("getFile", file_id=m["photo"][-1]["file_id"])["file_path"]
            picture = self.http.get(f"{self.api}/file/bot{self.keys['token']}/{path}").content
        return self.got(who, str(m["chat"]["id"]), m["from"].get("first_name") or "", m.get("text") or m.get("caption") or "", picture)

    def post(self, to, text, buttons=None, picture=None):
        more = {"reply_markup": {"inline_keyboard": [[{"text": t[:60], "callback_data": d}] for t, d in buttons]}} if buttons else {}
        if picture:
            self._call("sendPhoto", files={"photo": ("picture.jpg", picture, "image/jpeg")}, chat_id=to, caption=text[:1000])
            if len(text) <= 1000 and not buttons:
                return
        self._call("sendMessage", chat_id=to, text=text, **more)

    def typing(self, to):
        self._call("sendChatAction", chat_id=to, action="typing")


# ===================================================================== those that talk through a WebSocket
class Socket(Link):
    def go(self):
        asyncio.run(self._talk())

    async def _talk(self):
        import aiohttp
        async with aiohttp.ClientSession() as session, session.ws_connect(await asyncio.to_thread(self.address), heartbeat=30, max_msg_size=8_000_000) as ws:
            self.beat = None
            try:
                while not self.stopping.is_set():
                    try:
                        m = await ws.receive(timeout=2)
                    except asyncio.TimeoutError:
                        continue
                    if m.type != aiohttp.WSMsgType.TEXT:
                        if ws.close_code in (4004, 4013, 4014):
                            raise Refused("Discord doesn't take this token. Reset it on the Bot page and paste the new one.")
                        return
                    await self.hear(ws, json.loads(m.data))
            finally:
                if self.beat:
                    self.beat.cancel()

    def address(self) -> str:
        raise NotImplementedError

    async def hear(self, ws, ev: dict):
        raise NotImplementedError


class Discord(Socket):
    service, sign, api = "discord", "!", "https://discord.com/api/v10"

    def _call(self, method: str, path: str, **more):
        r = self.http.request(method, self.api + path, headers={"Authorization": f"Bot {self.keys['token']}", "User-Agent": "DiscordBot (local, 1.0)"}, **more)
        if r.status_code == 401:
            raise Refused("Discord doesn't take this token. Reset it on the Bot page and paste the new one.")
        if r.status_code == 429:
            self.stopping.wait(min(60, r.json().get("retry_after", 2)))
            r = self.http.request(method, self.api + path, headers={"Authorization": f"Bot {self.keys['token']}"}, **more)
        r.raise_for_status()
        return r.json() if r.content else {}

    def check(self) -> str:
        return self._call("GET", "/users/@me")["username"]

    def address(self) -> str:
        return self._call("GET", "/gateway/bot")["url"] + "/?v=10&encoding=json"

    async def hear(self, ws, ev):
        self.at = ev.get("s") or getattr(self, "at", None)
        if ev["op"] == 10:
            async def beats(every):
                while True:
                    await ws.send_json({"op": 1, "d": self.at})
                    await asyncio.sleep(every)
            self.beat = asyncio.create_task(beats(ev["d"]["heartbeat_interval"] / 1000))
            await ws.send_json({"op": 2, "d": {"token": self.keys["token"], "intents": 1 << 12, "properties": {"os": "windows", "browser": "rioflow", "device": "rioflow"}}})      # direct messages only
        elif ev["op"] in (7, 9):
            await ws.close()
        elif ev.get("t") == "READY":
            self.ready, self.problem = True, ""
        elif ev.get("t") == "MESSAGE_CREATE" and not ev["d"].get("guild_id") and not ev["d"]["author"].get("bot"):
            await asyncio.to_thread(self._message, ev["d"])
        elif ev.get("t") == "INTERACTION_CREATE" and ev["d"].get("type") == 3 and ev["d"].get("user"):
            await asyncio.to_thread(self._button, ev["d"])

    def _message(self, d: dict):
        who, picture = d["author"]["id"], None
        file = next((a for a in d.get("attachments") or [] if str(a.get("content_type")).startswith("image/") and a.get("size", 0) < 15_000_000), None)
        if file and who == self.mine.get("owner"):
            picture = self.http.get(file["url"]).content
        self.got(who, d["channel_id"], d["author"].get("global_name") or d["author"]["username"], d.get("content") or "", picture)

    def _button(self, d: dict):
        self._call("POST", f"/interactions/{d['id']}/{d['token']}/callback", json={"type": 6})
        self.pressed(d["user"]["id"], d["data"]["custom_id"])

    def post(self, to, text, buttons=None, picture=None):
        body = {"content": text, "allowed_mentions": {"parse": []}}
        if buttons:
            rows = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
            body["components"] = [{"type": 1, "components": [{"type": 2, "style": 2, "label": t[:80], "custom_id": d} for t, d in row]} for row in rows]
        if picture:
            self._call("POST", f"/channels/{to}/messages", data={"payload_json": json.dumps(body)}, files={"files[0]": ("picture.jpg", picture, "image/jpeg")})
        else:
            self._call("POST", f"/channels/{to}/messages", json=body)

    def typing(self, to):
        self._call("POST", f"/channels/{to}/typing")


class Slack(Socket):
    service, sign, api = "slack", "!", "https://slack.com/api"

    def _call(self, method: str, key: str = "token", form: bool = False, **data):
        r = self.http.post(f"{self.api}/{method}", headers={"Authorization": f"Bearer {self.keys[key]}"}, **({"data": data} if form else {"json": data}))
        r.raise_for_status()
        got = r.json()
        if got.get("error") in ("invalid_auth", "not_authed", "token_revoked", "account_inactive", "not_allowed_token_type"):
            raise Refused(f"Slack doesn't take the {'app' if key == 'app' else 'bot'} token.")
        if got.get("error") == "missing_scope":
            raise Refused(f"The Slack app misses a permission: {got.get('needed')}. Add it, and install the app again.")
        if not got.get("ok"):
            raise httpx.HTTPError(f"Slack: {got.get('error')}")
        return got

    def check(self) -> str:
        self._call("apps.connections.open", "app")
        return self._call("auth.test")["user"]

    def address(self) -> str:
        return self._call("apps.connections.open", "app")["url"]

    async def hear(self, ws, ev):
        if ev.get("envelope_id"):
            await ws.send_json({"envelope_id": ev["envelope_id"]})
        body = ev.get("payload") or {}
        if ev["type"] == "hello":
            self.ready, self.problem = True, ""
        elif ev["type"] == "disconnect":
            await ws.close()
        elif ev["type"] == "events_api" and not ev.get("retry_attempt"):
            e = body.get("event") or {}
            if e.get("type") == "message" and e.get("channel_type") == "im" and e.get("user") and not e.get("bot_id") and e.get("subtype") in (None, "file_share"):
                await asyncio.to_thread(self._message, e)
        elif ev["type"] == "interactive" and body.get("actions"):
            await asyncio.to_thread(self.pressed, body["user"]["id"], body["actions"][0].get("value") or "")

    def _message(self, e: dict):
        picture = None
        file = next((f for f in e.get("files") or [] if str(f.get("mimetype")).startswith("image/") and f.get("size", 0) < 15_000_000), None)
        if file and e["user"] == self.mine.get("owner") and str(file.get("url_private", "")).startswith("https://files.slack.com/"):
            picture = self.http.get(file["url_private"], headers={"Authorization": f"Bearer {self.keys['token']}"}).content
        self.got(e["user"], e["channel"], "", e.get("text") or "", picture)

    def post(self, to, text, buttons=None, picture=None):
        if picture:
            up = self._call("files.getUploadURLExternal", form=True, filename="picture.jpg", length=len(picture))
            self.http.post(up["upload_url"], content=picture).raise_for_status()
            self._call("files.completeUploadExternal", files=[{"id": up["file_id"], "title": "Picture"}], channel_id=to)
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        more = {"blocks": [{"type": "section", "text": {"type": "plain_text", "text": text[:2900]}}, {"type": "actions", "elements": [
            {"type": "button", "text": {"type": "plain_text", "text": t[:70]}, "value": d, "action_id": f"b{i}"} for i, (t, d) in enumerate(buttons)]}]} if buttons else {}
        self._call("chat.postMessage", channel=to, text=safe, unfurl_links=False, **more)


# ===================================================================== WhatsApp
class WhatsApp(Link):
    service, sign, api = "whatsapp", "!", GRAPH

    def _call(self, method: str, path: str, **more):
        r = self.http.request(method, f"{self.api}/{path}", headers={"Authorization": f"Bearer {self.keys['token']}"}, **more)
        if r.status_code == 401 or r.status_code == 400 and '"code":190' in r.text.replace(" ", ""):
            raise Refused("WhatsApp doesn't take the access token, or it has ended. The one on the setup page lasts a day.")
        if r.status_code >= 400:
            if "131047" in r.text:
                self.problem = "WhatsApp only lets me write within 24 hours after your last message. Send me something there."
            raise httpx.HTTPError(f"WhatsApp: {r.status_code}")
        return r.json()

    def check(self) -> str:
        return self._call("GET", self.keys["phone"], params={"fields": "display_phone_number"}).get("display_phone_number", "")

    def verify_token(self) -> str:
        return hmac.new(self.keys["secret"].encode(), b"rioflow-verify", hashlib.sha256).hexdigest()[:32]

    def go(self):
        import uvicorn
        app, seen = FastAPI(docs_url=None, redoc_url=None, openapi_url=None), []

        @app.get("/whatsapp")
        def hello(request: Request):
            q = request.query_params
            if q.get("hub.mode") == "subscribe" and hmac.compare_digest(q.get("hub.verify_token", "").encode(), self.verify_token().encode()):
                return PlainTextResponse(q.get("hub.challenge", ""))
            return PlainTextResponse("", 403)

        @app.post("/whatsapp")
        async def message(request: Request):
            body = b""
            async for piece in request.stream():
                body += piece
                if len(body) > 1_000_000:
                    return PlainTextResponse("", 413)
            right = "sha256=" + hmac.new(self.keys["secret"].encode(), body, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(request.headers.get("X-Hub-Signature-256", "").encode(), right.encode()):
                return PlainTextResponse("", 403)
            for entry in json.loads(body).get("entry") or []:
                for change in entry.get("changes") or []:
                    value = change.get("value") or {}
                    if (value.get("metadata") or {}).get("phone_number_id") != self.keys["phone"]:
                        continue
                    for m in value.get("messages") or []:
                        if m["id"] not in seen:                    # it sends a message again when it isn't sure
                            seen.append(m["id"])
                            del seen[:-500]
                            later(m, value)
            return PlainTextResponse("ok")

        def later(m, value):
            threading.Thread(target=self._message, args=(m, value), daemon=True).start()

        srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="critical", log_config=None, access_log=False))
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        try:
            while t.is_alive() and not self.stopping.wait(1):
                self.ready = srv.started
                if srv.started and "port" in self.problem:
                    self.problem = ""
            if not self.stopping.is_set():
                self.problem = f"port {PORT} is taken by another program"
        finally:
            srv.should_exit = True
            t.join(5)

    def _message(self, m: dict, value: dict):
        who, picture = m["from"], None
        if m["type"] == "interactive":
            return self.pressed(who, ((m["interactive"].get("button_reply") or m["interactive"].get("list_reply") or {}).get("id")) or "")
        if m["type"] == "image" and who == self.mine.get("owner"):
            url = self._call("GET", m["image"]["id"])["url"]
            if url.startswith("https://lookaside.fbsbx.com/"):
                picture = self.http.get(url, headers={"Authorization": f"Bearer {self.keys['token']}"}).content
        name = next((c["profile"]["name"] for c in value.get("contacts") or [] if c.get("wa_id") == who and c.get("profile")), "")
        return self.got(who, who, name, (m.get("text") or {}).get("body") or (m.get("image") or {}).get("caption") or "", picture)

    def post(self, to, text, buttons=None, picture=None):
        send = lambda **body: self._call("POST", f"{self.keys['phone']}/messages", json={"messaging_product": "whatsapp", "to": to, **body})
        if picture:
            mid = self._call("POST", f"{self.keys['phone']}/media", data={"messaging_product": "whatsapp"}, files={"file": ("picture.jpg", picture, "image/jpeg")})["id"]
            send(type="image", image={"id": mid})
        if buttons and len(buttons) <= 3 and len(text) <= 1000:
            return send(type="interactive", interactive={"type": "button", "body": {"text": text}, "action": {"buttons": [{"type": "reply", "reply": {"id": d, "title": t[:20]}} for t, d in buttons]}})
        return send(type="text", text={"body": text + ("\n\nAnswer with !yes or !no." if buttons and buttons[0][0] == "Yes" else "\n\nWrite your answer." if buttons else ""), "preview_url": False})


KINDS = {c.service: c for c in (Telegram, Discord, Slack, WhatsApp)}


# ===================================================================== connecting
def connect(service: str, keys: dict) -> dict:
    if service not in SERVICES:
        raise ValueError("There is no such messenger.")
    clean = {k: "".join(str(keys.get(k) or "").split()) for k in SERVICES[service]["keys"]}
    if not all(clean.values()):
        raise ValueError("Fill in every field.")
    link = KINDS[service](clean)
    try:
        bot = link.check()
    except Refused as exc:
        raise ValueError(str(exc)) from None
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise ValueError(f"RioFlow couldn't check this with {SERVICES[service]['label']} ({type(exc).__name__}). Look at the keys, and at your internet.") from None
    disconnect(service)
    config.keep_secret(f"messenger:{service}", json.dumps(clean))
    _put(service, bot=bot, on=True)
    link.new_code()
    _begin(service, link)
    return public()[service]


def disconnect(service: str):
    if service not in SERVICES:
        raise KeyError(service)
    with _lock:
        if link := _links.pop(service, None):
            link.stop()
        config.update(messengers={k: v for k, v in _all().items() if k != service})
    config.keep_secret(f"messenger:{service}", "")


def pair(service: str) -> dict:
    """Show a new code: for the first time, or to give it to another account."""
    if service not in _links:
        raise KeyError(service)
    _links[service].new_code()
    return public()[service]


def _begin(service: str, link: Link):
    global _relay
    with _lock:
        _links[service] = link
        link.start()
        if not _relay:
            _relay = threading.Thread(target=_pass_on, daemon=True, name="messenger-notices")
            _relay.start()


def begin():
    for service in list(_all()):
        if service in KINDS and (keys := _keys(service)):
            _begin(service, KINDS[service](keys))


def _pass_on():
    """What RioFlow tells the phone, it also tells here, except about the chat that is talked in here."""
    seen = notices.latest()
    while True:
        time.sleep(1)
        for n in notices.since(seen):
            seen = n["id"]
            picture = None
            if n.get("picture"):
                try:
                    picture = Path(n["picture"]).read_bytes()
                except OSError:
                    pass
            for link in list(_links.values()):
                if n["chat"] and n["chat"] in link.followed or n["title"] == "RioFlow has finished" and n["chat"] == link.mine.get("chat"):
                    continue
                threading.Thread(target=link.say, args=(f"{n['title']}\n{n['text']}",), kwargs={"picture": picture}, daemon=True).start()


def public() -> dict:
    out = {}
    for service, mine in _all().items():
        link = _links.get(service)
        waiting = link and link.code and time.time() < link.code_until and link.tries < TRIES
        out[service] = {"bot": mine.get("bot", ""), "name": mine.get("name", ""), "paired": bool(mine.get("owner")), "code": link.code if waiting else "",
                        "ready": bool(link and link.ready), "problem": link.problem if link else "its key is missing",
                        **({"verify": link.verify_token()} if service == "whatsapp" and link else {})}
    return out


def services() -> dict:
    return {k: {x: v.get(x) for x in ("label", "keys", "page", "steps", "note")} for k, v in SERVICES.items()}
