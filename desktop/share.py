"""The user's models for other programs on their network: an OpenAI-compatible API, under the names and with the system
prompts the user gave the models in RioFlow. Off until it is switched on in Settings, and every request needs the key.

A request goes the same way as a chat's (providers.stream_turn): the model's server is started when it is off, takes turns with
the user's chats, and is looked after while it answers. Nothing else of RioFlow can be reached here: no tools, chats or memories.
Only models that run on this PC can be shared, because online ones would cost the user money.

    http://<this pc>:47616/v1/models
    http://<this pc>:47616/v1/chat/completions
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
import uuid
from urllib.parse import urlsplit

import keyring
from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse

from desktop import chats, config, local_server, providers

PORT = 47616
_KEY_NAME = f"api:{config.HOME}"
BIGGEST = 64 * 1024 * 1024               # bytes of one request, pictures included
WAITING = 8                              # requests that may wait for their turn
BEAT = 10                                # seconds between signs of life while a model loads or reads
# what a program may set by itself; everything else is RioFlow's business
OPTIONS = ("temperature", "top_p", "top_k", "min_p", "stop", "seed", "presence_penalty", "frequency_penalty", "repeat_penalty",
           "response_format", "tool_choice", "parallel_tool_calls")
EFFORT = {"none": "low", "minimal": "low", "low": "low", "medium": "medium", "high": "high", "xhigh": "extra", "max": "max"}
PICTURE = re.compile(r"data:(image/(?:png|jpeg|webp|gif));base64,(.+)", re.DOTALL)
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")

_key: str | None = None
_server = None                           # the running uvicorn.Server
_lock = threading.Lock()
_turn = threading.Lock()                 # one at a time, so that the user's own chats always find a place beside it
_requests: set[threading.Event] = set()  # the ones that wait or run; set() ends one


# ------------------------------------------------------------------ the key and the shared models
def key(new: bool = False) -> str:
    global _key
    if _key is None:
        _key = keyring.get_password(config.KEYRING_SERVICE, _KEY_NAME) or ""
    if new or not _key:
        made = "rf-" + secrets.token_urlsafe(32)
        keyring.set_password(config.KEYRING_SERVICE, _KEY_NAME, made)
        _key = made
    return _key


def _can_share(p: dict) -> bool:
    if p["id"] in config.IN_RIO:
        return True
    at = urlsplit(p["base_url"])
    return p["kind"] == "openai" and local_server.is_local(p["base_url"]) and at.port != PORT      # not this API itself


def models() -> list[dict]:
    """Every model that can be shared: {"id": what a program calls it, "slot": "provider|model", "on"}."""
    s = config.load()
    chosen, out, taken = s["shared_models"], [], set()
    for p in config.providers():
        if not _can_share(p):
            continue
        for m in p["models"]:
            slot = f"{p['id']}|{m}"
            base = name = s["models"].get(slot, {}).get("name") or ("Rio 9B" if p["id"] == config.RIO_PROVIDER_ID else m)
            n = 2
            while name.lower() in taken:
                name, n = f"{base} ({n})", n + 1
            taken.add(name.lower())
            out.append({"id": name, "slot": slot, "on": slot in chosen})
    return out


def _find(name) -> tuple[dict, str, str]:
    """(provider, model, its name) of a shared model."""
    m = next((m for m in models() if m["on"] and isinstance(name, str) and m["id"].lower() == name.strip().lower()), None)
    if not m:
        raise Wrong(404, "There is no shared model with this name. GET /v1/models lists them.", "model_not_found")
    pid, model = m["slot"].split("|", 1)
    return config.get_provider(pid), model, m["id"]


def _rules(provider: dict, model: str) -> str:
    """What the user made of this model. Nothing about the user themselves goes to other programs."""
    prefs = config.model_prefs(provider["id"], model)
    name, prompt = prefs.get("name", ""), prefs.get("prompt", "")
    return "\n\n".join(x for x in (f"Your name is {name}." if name and name.lower() not in prompt.lower() else "", prompt) if x)


# ------------------------------------------------------------------ on and off
def status() -> dict:
    from desktop import phone                # it imports devices, which this module has no other need for
    return {"on": config.load()["share_models"], "running": running(), "port": PORT, "key": key(), "models": models(), **phone.addresses()}


def running() -> bool:
    return bool(_server and _server.started and not _server.should_exit)


def change(on: bool | None = None, shared: list[str] | None = None, new_key: bool = False) -> dict:
    if new_key:
        key(new=True)
        _end_all()
    if shared is not None:
        known = {m["slot"] for m in models()}
        config.update(shared_models=[s for s in shared if s in known])
    if on:
        if not any(m["on"] for m in models()):               # the model the user talks to, unless they chose others
            d, all_ = config.default_model(), [m["slot"] for m in models()]
            if not all_:
                raise ValueError("There is no model on this PC to share yet. Add one in Models first.")
            mine = f"{d['provider']}|{d['model']}"
            config.update(shared_models=[mine if mine in all_ else all_[0]])
        start()
        config.update(share_models=True)
    elif on is False:
        config.update(share_models=False)
        stop()
    return status()


def start():
    global _server
    import uvicorn
    with _lock:
        if running():
            return
        sock = socket.socket()
        try:
            sock.bind(("0.0.0.0", PORT))
        except OSError:
            sock.close()
            raise RuntimeError(f"Port {PORT} is taken, maybe by another RioFlow on this PC. Close it and try again.") from None
        srv = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, log_config=None, proxy_headers=False,
                                            server_header=False, timeout_graceful_shutdown=2))
        threading.Thread(target=srv.run, args=([sock],), daemon=True, name="share").start()
        end = time.time() + 10
        while not srv.started and time.time() < end:
            time.sleep(0.02)
        _server = srv


def stop():
    global _server
    with _lock:
        srv, _server = _server, None
        _end_all()
        if srv:
            srv.should_exit = True
            end = time.time() + 6
            while srv.servers and any(s.is_serving() for s in srv.servers) and time.time() < end:
                time.sleep(0.02)


def _end_all():
    for cancel in list(_requests):
        cancel.set()


# ------------------------------------------------------------------ the API
class Wrong(Exception):
    def __init__(self, code: int, message: str, kind: str = "invalid_request_error"):
        super().__init__(message)
        self.code, self.message, self.kind = code, message, kind


def _near(host: str) -> bool:
    """Whether an address is on this PC, its own network or Tailscale, and not somewhere on the internet."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip in TAILSCALE


def _guard(request: Request):
    """Before every route."""
    if not _near(request.client.host if request.client else ""):
        raise Wrong(403, "Only devices on this network can use this.", "forbidden")
    sent = request.headers.get("authorization", "")
    sent = sent[7:].strip() if sent[:7].lower() == "bearer " else request.headers.get("x-api-key", "")
    if not secrets.compare_digest(sent.encode(), key().encode()):
        raise Wrong(401, "Missing or wrong API key. It is in RioFlow's settings, under API.", "invalid_api_key")


app = FastAPI(title="RioFlow models", docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(_guard)])


def _error(code: int, message: str, kind: str) -> dict:
    return {"error": {"message": message, "type": "invalid_request_error" if code < 500 else "server_error", "code": kind}}


@app.exception_handler(Wrong)
async def _wrong(_, exc: Wrong):
    return JSONResponse(_error(exc.code, exc.message, exc.kind), exc.code)


def _card(m: dict) -> dict:
    return {"id": m["id"], "object": "model", "created": 0, "owned_by": "rioflow"}


@app.get("/v1/models")
def _list():
    return {"object": "list", "data": [_card(m) for m in models() if m["on"]]}


@app.get("/v1/models/{name:path}")
def _one(name: str):
    return _card({"id": _find(name)[2]})


async def _body(request: Request) -> dict:
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > BIGGEST:
            raise Wrong(413, "This request is too big. The most is 64 MB.")
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise Wrong(400, "The request has to be a JSON object.")
    return body


def _content(content, role: str) -> tuple[str, list[tuple[str, str]]]:
    """The text and the pictures of a message."""
    if content is None or isinstance(content, str):
        return content or "", []
    texts, images = [], []
    for part in content if isinstance(content, list) else [None]:
        kind = part.get("type") if isinstance(part, dict) else None
        if kind == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif kind == "image_url" and role == "user":
            image = part.get("image_url")
            url = image.get("url") if isinstance(image, dict) else image
            found = PICTURE.fullmatch(url) if isinstance(url, str) else None
            if not found:                                      # RioFlow doesn't fetch addresses for others
                raise Wrong(400, "Send pictures inside the request, as data:image/png;base64,… (PNG, JPEG, WebP or GIF).")
            try:
                base64.b64decode(found[2], validate=True)
            except (binascii.Error, ValueError):
                raise Wrong(400, "A picture isn't valid base64.") from None
            images.append((found[1], found[2]))
        else:
            raise Wrong(400, f"RioFlow can't read this part of a {role} message. Text works, and pictures from the user.")
    return "\n".join(texts), images


def _conversation(sent) -> tuple[str, list[dict]]:
    """(system prompt, messages the way RioFlow keeps them)."""
    if not isinstance(sent, list) or not sent:
        raise Wrong(400, "“messages” has to be a list with at least one message.")
    system, out = [], []
    for m in sent:
        role = m.get("role") if isinstance(m, dict) else None
        if role not in ("system", "developer", "user", "assistant", "tool"):
            raise Wrong(400, "Each message needs a role: system, user, assistant or tool.")
        text, images = _content(m.get("content"), role)
        if role in ("system", "developer"):                    # many chat templates only take one, at the start
            system.append(text)
            continue
        msg = {"role": role, "content": text}
        if images:
            msg["images"] = images
        if role == "tool":
            if not isinstance(m.get("tool_call_id"), str):
                raise Wrong(400, "A tool message needs its tool_call_id.")
            msg["tool_call_id"] = m["tool_call_id"]
        if role == "assistant":
            if isinstance(m.get("reasoning_content"), str):
                msg["thinking"] = m["reasoning_content"]
            if m.get("tool_calls"):
                try:
                    msg["tool_calls"] = [{"id": str(c["id"]), "type": "function", "function": {
                        "name": str(c["function"]["name"]), "arguments": str(c["function"].get("arguments") or "{}")}} for c in m["tool_calls"]]
                except (TypeError, KeyError, AttributeError):
                    raise Wrong(400, "A tool call needs an id and a function with a name.") from None
        out.append(msg)
    if not out:
        raise Wrong(400, "There has to be a message that isn't a system message.")
    return "\n\n".join(x for x in system if x), out


def _tools(sent) -> list[dict]:
    if sent is None:
        return []
    if not isinstance(sent, list) or not all(isinstance(t, dict) and t.get("type") == "function" and isinstance(t.get("function"), dict)
                                             and isinstance(t["function"].get("name"), str) for t in sent):
        raise Wrong(400, "“tools” has to be a list of functions, each with a name.")
    return sent


def _options(body: dict) -> dict:
    if body.get("n") not in (None, 1):
        raise Wrong(400, "RioFlow gives one answer for each request (n = 1).")
    options = {k: body[k] for k in OPTIONS if body.get(k) is not None}
    most = body.get("max_completion_tokens") or body.get("max_tokens")
    if most is not None:
        if isinstance(most, bool) or not isinstance(most, int) or most < 1:
            raise Wrong(400, "“max_tokens” has to be a whole number above 0.")
        options["max_tokens"] = most
    return options


def _work(provider, model, system, messages, tools, effort, cancel, put):
    """Ask the model. put gets the pieces, and at the end {"done": message} or {"wrong": Wrong}."""
    try:
        while not _turn.acquire(timeout=0.2):
            if cancel.is_set():
                return
        try:
            gen, told = providers.stream_turn(provider, model, system, messages, tools, cancel, effort), False
            while True:
                try:
                    part = next(gen)
                except StopIteration as stop:
                    return put({"done": stop.value})
                if isinstance(part, str) or "thinking" in part:
                    told = True
                    put({"content": part} if isinstance(part, str) else {"reasoning_content": part["thinking"]})
                elif part.get("again") and told:
                    put({"again": True})
        finally:
            _turn.release()
    except providers.Cancelled:
        put({"wrong": Wrong(503, "RioFlow stopped this request.", "stopped")})
    except providers.TooLong:
        put({"wrong": Wrong(400, "This is longer than the model can hold.", "context_length_exceeded")})
    except RuntimeError as exc:
        put({"wrong": Wrong(503, str(exc), "model_unavailable")})
    except Exception as exc:                                   # a bug or a broken server: the program must still get an answer
        put({"wrong": Wrong(500, f"Something went wrong in RioFlow ({type(exc).__name__}).", "internal_error")})


def _usage(tally: dict, message: dict) -> dict:
    total = message.get("used") or 0
    return {"prompt_tokens": tally.get("prompt_tokens") or 0, "completion_tokens": tally.get("completion_tokens") or 0, "total_tokens": total}


def _finish(message: dict) -> str:
    return "tool_calls" if message.get("tool_calls") else "length" if message.get("cut_off") else "stop"


@app.post("/v1/chat/completions")
async def _chat(request: Request):
    body = await _body(request)
    provider, model, name = await run_in_threadpool(_find, body.get("model"))
    system, messages = _conversation(body.get("messages"))
    tools, tally = _tools(body.get("tools")), {}
    provider = {**provider, "asked": {"options": _options(body), "tally": tally}}
    effort = EFFORT.get(str(body.get("reasoning_effort")), await run_in_threadpool(lambda: config.load()["effort"]))
    if effort not in chats.EFFORTS:
        effort = "medium"
    system = "\n\n".join(x for x in (await run_in_threadpool(_rules, provider, model), system) if x)
    if len(_requests) > WAITING:
        raise Wrong(429, "Too many requests are waiting already. Try again in a moment.", "busy")

    cancel, queue, loop = threading.Event(), asyncio.Queue(), asyncio.get_running_loop()

    def put(item):
        try:
            loop.call_soon_threadsafe(queue.put_nowait, item)
        except RuntimeError:                                   # the API was switched off meanwhile
            cancel.set()

    async def pieces():
        """What the worker sends; None now and then while there is nothing. Ends the work when the program hangs up."""
        beat = looked = time.monotonic()
        try:
            while True:
                if time.monotonic() - looked > 0.5:
                    looked = time.monotonic()
                    if await request.is_disconnected():
                        return
                try:
                    item = await asyncio.wait_for(queue.get(), 0.5)
                except asyncio.TimeoutError:
                    if cancel.is_set():
                        yield {"wrong": Wrong(503, "RioFlow stopped this request.", "stopped")}
                        return
                    if time.monotonic() - beat > BEAT:
                        beat = time.monotonic()
                        yield None
                    continue
                yield item
                if item.keys() & {"done", "wrong"}:
                    return
        finally:
            cancel.set()
            _requests.discard(cancel)

    _requests.add(cancel)
    threading.Thread(target=_work, args=(provider, model, system, messages, tools, effort, cancel, put), daemon=True, name="share-work").start()
    head = {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()), "model": name}
    source = pieces()

    if not body.get("stream"):
        async for item in source:
            if item and "wrong" in item:
                raise item["wrong"]
            if item and "done" in item:
                m = item["done"]
                answer = {"role": "assistant", "content": m.get("content") or (None if m.get("tool_calls") else "")}
                if m.get("thinking"):
                    answer["reasoning_content"] = m["thinking"]
                if m.get("tool_calls"):
                    answer["tool_calls"] = m["tool_calls"]
                return {**head, "object": "chat.completion", "choices": [{"index": 0, "message": answer, "logprobs": None, "finish_reason": _finish(m)}],
                        "usage": _usage(tally, m)}
        return JSONResponse(_error(499, "The program hung up.", "closed"), 499)

    def chunk(delta: dict, finish=None, **more) -> str:
        return "data: " + json.dumps({**head, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **more},
                                     ensure_ascii=False) + "\n\n"

    waiting = asyncio.ensure_future(anext(source, None))       # what is wrong at once can still be said with the right status
    await asyncio.wait({waiting}, timeout=3)
    if waiting.done() and (item := waiting.result()) and "wrong" in item:
        await source.aclose()
        raise item["wrong"]

    async def events():
        try:
            yield chunk({"role": "assistant", "content": ""})
            first = True
            while True:
                item = await waiting if first else await anext(source, {})
                first = False
                if item is None:
                    yield ": still working\n\n"
                    continue
                if not item:
                    return
                if "again" in item:                            # what was sent can't be taken back
                    item = {"wrong": Wrong(503, "The model stopped in the middle of its answer. Ask again.", "model_unavailable")}
                if "wrong" in item:
                    w = item["wrong"]
                    yield "data: " + json.dumps(_error(w.code, w.message, w.kind), ensure_ascii=False) + "\n\n"
                    return
                if "done" in item:
                    m = item["done"]
                    if m.get("tool_calls"):
                        yield chunk({"tool_calls": [{"index": i, **c} for i, c in enumerate(m["tool_calls"])]})
                    yield chunk({}, _finish(m))
                    if (body.get("stream_options") or {}).get("include_usage"):
                        yield "data: " + json.dumps({**head, "object": "chat.completion.chunk", "choices": [], "usage": _usage(tally, m)}) + "\n\n"
                    yield "data: [DONE]\n\n"
                    return
                yield chunk(item)
        finally:
            cancel.set()
            if not waiting.done():
                waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
            await source.aclose()
            _requests.discard(cancel)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
