"""One streamed model turn, for any provider.

Conversations are kept in OpenAI's chat format (user / assistant with tool_calls / tool). Two kinds of
provider read it:
  * "openai": any OpenAI-compatible /chat/completions API: RioFlow's own llama-server, Ollama, LM Studio,
    OpenAI, Gemini, OpenRouter, Groq, Mistral, DeepSeek, xAI...
  * "anthropic": Claude through the official Anthropic SDK (Messages API). Claude's own content blocks
    (thinking blocks included) are kept on the message as `_raw` and sent back unchanged.

`stream_turn` is a generator: it yields text pieces as they arrive and returns the assistant message.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
import uuid

import requests

from desktop import catalogue, config, local_server
from desktop.runtime import RUNTIME

SAFE_ID = re.compile(r"[^a-zA-Z0-9_-]")


class Cancelled(Exception):
    pass


def _new_id() -> str:
    return "call_" + uuid.uuid4().hex[:20]


def endpoint(provider: dict) -> tuple[str, str]:
    """(base_url, api_key) for a provider; RioFlow's base is wherever its server is running."""
    if provider["id"] in config.IN_RIO:
        if not RUNTIME.ready():
            st = RUNTIME.status
            raise RuntimeError(f"{'Rio 9B' if RUNTIME.model == 'rio' else RUNTIME.model} is still getting ready ({st['state']}: {st['message']}). "
                               "You can pick another model meanwhile.")
        return RUNTIME.url, ""
    return provider["base_url"], config.api_key(provider["id"])


def list_models(provider: dict) -> list[str]:
    base, key = endpoint(provider)
    if provider["kind"] == "anthropic":
        import anthropic
        return [m.id for m in anthropic.Anthropic(api_key=key).models.list(limit=100)]
    r = requests.get(base + "/models", timeout=20, headers={"Authorization": f"Bearer {key}"} if key else {})
    r.raise_for_status()
    return sorted(m["id"] for m in r.json().get("data", []))


# where servers say how much a model can hold; what is loaded now comes before what the model could do
WINDOW_KEYS = ("loaded_context_length", "n_ctx", "context_length", "context_window", "max_context_length",
               "max_model_len", "max_input_tokens")
_windows: dict[tuple, tuple[float, int]] = {}


def _window_in(entry: dict) -> int:
    for d in (entry.get("meta") or {}, entry):
        for k in WINDOW_KEYS:
            if isinstance(d.get(k), int) and d[k] > 0:
                return d[k]
    return 0


def _find_window(provider: dict, model: str) -> int:
    base, key = endpoint(provider)
    if provider["kind"] == "anthropic":
        import anthropic
        info = anthropic.Anthropic(api_key=key, timeout=8, max_retries=0).models.retrieve(model)
        return _window_in(info.model_dump())
    root = base.rstrip("/").removesuffix("/v1")
    urls = [base + "/models"]
    if base.startswith("http://"):                            # on this PC or network: Ollama and LM Studio say it in their own APIs
        urls += [root + "/api/ps", root + "/api/v0/models"]
    for url in urls:
        try:
            r = requests.get(url, timeout=5, headers={"Authorization": f"Bearer {key}"} if key else {})
            data = r.json() if r.ok else {}
            for m in data.get("data") or data.get("models") or []:
                if model in (m.get("id"), m.get("name"), m.get("model")) and _window_in(m):
                    return _window_in(m)
        except (requests.RequestException, ValueError, AttributeError):
            continue
    return 0


def context_window(provider: dict, model: str) -> int:
    """How many tokens this model can hold, or 0 when its server doesn't say."""
    if provider["id"] == config.DOWNLOADS_ID:
        return catalogue.context(model)["size"]
    s = config.load()
    if provider["id"] == config.RIO_PROVIDER_ID and not s["rio_server_url"]:
        return s["rio_context"] or config.RIO_CONTEXT
    slot = (provider["id"], provider["base_url"] if "base_url" in provider else s["rio_server_url"], model)
    at, size = _windows.get(slot, (0.0, 0))
    if time.time() - at > (600 if size else 60):
        try:
            size = _find_window(provider, model)
        except Exception:                                      # offline or no key: the meter shows tokens only
            size = 0
        _windows[slot] = (time.time(), size)
    return size


def _runs_here(provider: dict) -> bool:
    return provider["id"] == config.DOWNLOADS_ID or provider["id"] == config.RIO_PROVIDER_ID and not config.load()["rio_server_url"]


def _server_url(provider: dict) -> str:
    return provider["base_url"] if "base_url" in provider else config.load()["rio_server_url"]


def context_limits(provider: dict, model: str = "") -> dict:
    """{"size", "max"} of a model whose context size RioFlow can change; max is 0 when it can't."""
    if provider["id"] == config.DOWNLOADS_ID:
        return catalogue.context(model)
    if _runs_here(provider):
        return {"size": config.load()["rio_context"] or config.RIO_CONTEXT, "max": config.RIO_CONTEXT}
    return local_server.info(_server_url(provider)) or {"size": 0, "max": 0}


def set_context(provider: dict, size: int, model: str = "") -> dict:
    """Restart a llama-server on this PC with another context size (RioFlow's own engine uses the rio_context setting)."""
    if provider["id"] == config.DOWNLOADS_ID:
        if RUNTIME.model == model:
            RUNTIME.unload()                                  # the next message loads it with the new size
        catalogue.set_context(model, size)
        return catalogue.context(model)
    if _runs_here(provider):
        raise ValueError("RioFlow's own context size is changed with the rio_context setting")
    try:
        return local_server.resize(_server_url(provider), size)
    finally:
        _windows.clear()                                      # the meter asks the server again


RIO_MAX_TOKENS = {"low": 3000, "medium": 6000, "high": 8000, "extra": 12000, "max": 16000}
ANTHROPIC_EFFORT = {"low": "low", "medium": "medium", "high": "high", "extra": "xhigh", "max": "max"}
OPENAI_EFFORT = {"low": "low", "medium": "medium", "high": "high", "extra": "high", "max": "high"}
# llama.cpp models whose chat template takes a thinking level (Swift Qwen4: off, low, high or xhigh)
TEMPLATE_EFFORT = {"low": "off", "medium": "low", "high": "high", "extra": "xhigh", "max": "xhigh"}
_props: dict[str, tuple[float, dict]] = {}
REASONING_MODEL = re.compile(r"^(o\d|gpt-5)", re.IGNORECASE)


def _takes_effort(base: str) -> bool:
    """Whether the llama-server at this address runs a model with TEMPLATE_EFFORT's levels."""
    t = _llama_props(base).get("chat_template") or ""
    return "reasoning_effort" in t and all(f"'{v}'" in t for v in set(TEMPLATE_EFFORT.values()))


def _llama_props(base: str) -> dict:
    """What a llama-server says about its model; {} for any other server."""
    if not base.startswith("http://"):
        return {}
    at, props = _props.get(base, (0.0, {}))
    if time.time() - at > 60:
        try:
            props = requests.get(base.rstrip("/").removesuffix("/v1") + "/props", timeout=5).json()
            props = props if isinstance(props, dict) else {}
        except (requests.RequestException, ValueError):
            props = {}
        _props[base] = (time.time(), props)
    return props


UNSEEN = "\n\n[The user attached a picture here, but you can't see it. Tell them so if it matters.]"


def sees(provider: dict) -> bool:
    """Whether a picture can be sent: False only when the model is known not to take them."""
    if _runs_here(provider):                                   # RioFlow's own model is loaded without a vision part
        return False
    if provider["kind"] == "anthropic":
        return True
    return (_llama_props(_server_url(provider)).get("modalities") or {}).get("vision", True)


def _pictures(m: dict) -> list[tuple[str, str]]:
    """(media type, base64) of each picture on a message that is still on disk."""
    out = []
    for name in m.get("images") or []:
        if isinstance(name, tuple):                            # sent with a request to desktop/share.py: not on disk
            out.append(name)
            continue
        try:
            data = (config.IMAGES / name).read_bytes()
        except OSError:
            continue
        kind = name.rsplit(".", 1)[-1]
        out.append(("image/" + ("jpeg" if kind == "jpg" else kind), base64.b64encode(data).decode()))
    return out


def stream_turn(provider: dict, model: str, system: str, messages: list[dict], tools: list[dict],
                cancel: threading.Event, effort: str = "medium"):
    if provider["kind"] == "anthropic":
        return (yield from _anthropic_turn(provider, model, system, messages, tools, cancel, effort))
    if provider["id"] not in config.IN_RIO:
        if local_server.keeps_up(provider):
            return (yield from _launched_turn(provider, model, system, messages, tools, cancel, effort))
        try:
            return (yield from _openai_turn(provider, model, system, messages, tools, cancel, effort))
        except requests.RequestException as exc:
            raise RuntimeError(_lost(provider, exc)) from exc
    with RUNTIME.turn(cancel) as mine:
        if not mine:
            raise Cancelled()
        want = "rio" if provider["id"] == config.RIO_PROVIDER_ID else model
        if not RUNTIME.holds(want):
            _props.clear()                                    # the next model can get the same address
            if want != "rio":
                yield {"server": f"Loading {want}. A big model can take a few minutes…", "again": False}
        need = _room_needed(system, messages, tools) + RIO_MAX_TOKENS[effort] if want == "rio" else 0
        while True:
            if RUNTIME.too_small(need):
                yield {"server": "This chat got longer. RioFlow is making more room for it…", "again": False}
            RUNTIME.ensure(cancel, want, need)
            if degrees := RUNTIME.heat():
                yield {"server": f"The graphics card is hot ({degrees} °C). Going on when it has cooled down…", "again": False}
                RUNTIME.cool(cancel)
            if cancel.is_set():
                raise Cancelled()
            try:
                return (yield from _openai_turn(provider, model, system, messages, tools, cancel, effort))
            except TooLong:                                   # more tokens than guessed
                need = RUNTIME.room * 2
                if want != "rio" or not RUNTIME.too_small(need):
                    raise
            except requests.RequestException as exc:
                raise RuntimeError(f"{'Rio 9B' if want == 'rio' else want} stopped in the middle of this reply. Press Try again.") from exc


def _room_needed(system: str, messages: list[dict], tools: list[dict]) -> int:
    """About how many tokens a request is, rather too many than too few."""
    return int(len(json.dumps([_openai_messages(system, messages), tools], ensure_ascii=False)) / 3.2) + 2000 * sum(len(m.get("images") or []) for m in messages)


class TooLong(RuntimeError):
    """The request doesn't fit the model's context."""


class BrokenReply(RuntimeError):
    """The server is up but gave an error instead of the rest of a reply, such as a tool call it couldn't read.
    What a model writes differs each time, so asking again usually works."""


LONG_READ = 4096                                              # tokens; reading fewer takes only seconds
BROKEN_TRIES = 4                                              # in a row, for one reply


def _note(provider: dict, what: str):
    """Keep what went wrong in RIO_HOME/errors.log. Never the server's own words: they can quote the chat."""
    file = config.HOME / "errors.log"
    try:
        lines = file.read_text(encoding="utf-8").splitlines()[-300:] if file.exists() else []
        file.write_text("\n".join([*lines, f"{time.strftime('%Y-%m-%d %H:%M:%S')} {provider['label']}: {what}"]) + "\n",
                        encoding="utf-8")
    except OSError:
        pass


_sent: dict[tuple, dict] = {}                                 # the last request of the latest chats, as fingerprints
_requests: dict[str, int] = {}                                # how many each server got


def _remember(provider: dict, body: dict) -> tuple[dict, dict | None]:
    """This request and the one before it in the same chat. Fingerprints only, never the text."""
    def mark(x) -> str:
        return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()
    first, *rest = body["messages"]
    now = {"tools": {t["function"]["name"]: mark(t) for t in body.get("tools") or []}, "rules": mark(first),
           "settings": mark(body.get("chat_template_kwargs")), "messages": [mark(m) for m in rest], "read": 0}
    key = (provider["id"], body["model"], *now["messages"][:1])
    _requests[provider["id"]] = now["number"] = _requests.get(provider["id"], 0) + 1
    before = _sent.pop(key, None)
    _sent[key] = now
    for old in list(_sent)[:-20]:
        _sent.pop(old, None)
    return now, before


def _why_again(now: dict, before: dict) -> str:
    """What made the server read a chat from the start again: the first thing that differs, in the order it reads them."""
    if now["tools"] != before["tools"]:
        names = {n for n in now["tools"].keys() | before["tools"].keys() if now["tools"].get(n) != before["tools"].get(n)}
        return f"the tools changed ({', '.join(sorted({n.split('__')[0] for n in names})[:8])})"
    if list(now["tools"]) != list(before["tools"]):
        return "the tools came in another order"
    if now["settings"] != before["settings"]:
        return "the effort changed"
    if now["rules"] != before["rules"]:
        return "the instructions changed"
    old = before["messages"]
    at = next((i for i, m in enumerate(old) if now["messages"][i:i + 1] != [m]), None)
    if at is not None:
        return f"message {at + 1} of {len(old)} changed"
    return f"nothing changed, the server had let go of it; {now['number'] - before['number'] - 1} other requests in between"


def _lost(provider: dict, exc: Exception) -> str:
    if isinstance(exc, requests.Timeout):
        return f"{provider['label']} didn't answer in time. Press Try again."
    return f"The connection to {provider['label']} was lost. Check that it is running, then press Try again."


def _launched_turn(provider, model, system, messages, tools, cancel, effort):
    """A turn on a server RioFlow can launch: it is started when it is off, and started again when it dies while answering."""
    name = provider["label"]
    again, dropped = False, 0
    while True:
        if again or local_server.is_off(provider):
            yield {"server": f"{name} stopped. Starting it again…" if again else f"Starting {name}…", "again": again}
        if not local_server.bring_up(provider, cancel, RUNTIME.unload):
            raise Cancelled()
        try:
            with local_server.watched(provider, any(m.get("images") for m in messages)) as (pid, waits):
                if waits:
                    yield {"server": f"{name} is busy with another chat. This one is next…", "again": False}
                return (yield from _openai_turn(provider, model, system, messages, tools, cancel, effort))
        except requests.RequestException as exc:
            if cancel.is_set():
                raise Cancelled() from exc
            if isinstance(exc, requests.ReadTimeout):         # still there, only stuck
                _note(provider, "no answer in time")
                raise RuntimeError(_lost(provider, exc)) from exc
            cancel.wait(1)                                    # a dying server can hold its port for a moment
            if not local_server.is_off(provider) and dropped < BROKEN_TRIES:
                dropped += 1                                  # only the connection broke: no reason to restart anything
                _note(provider, f"connection dropped ({type(exc).__name__}), server still up")
                yield {"server": f"The connection to {name} dropped. Asking again…", "again": True}
                continue
            _note(provider, f"server stopped ({type(exc).__name__})")
            if not local_server.stopped(provider, pid):
                raise RuntimeError(f"{name} keeps stopping in the middle of replies, so RioFlow stopped restarting it. "
                                   "Restart the PC before you try again: more graphics faults in a row can crash it.") from exc
            again = True
            cancel.wait(5)                                    # after a crash the graphics driver needs a moment


# ---------------------------------------------------------------------------------- OpenAI-compatible
def _openai_messages(system: str, messages: list[dict], thinking: bool = False, pictures: bool = False) -> list[dict]:
    out = [{"role": "system", "content": system}] if system else []
    read: list[dict] = []                                      # pictures from tool results: they follow the last result
    for m in messages:
        if read and m["role"] != "tool":
            out.append(_read_pictures(read))
            read = []
        if m["role"] == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or ""}
            if thinking and m.get("thinking"):
                msg["reasoning_content"] = m["thinking"]
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["function"]["name"], "arguments": c["function"]["arguments"]}} for c in m["tool_calls"]]
            out.append(msg)
        elif m["role"] == "tool":
            seen = _image_parts(m) if pictures else []
            read += seen
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"],
                        "content": m["content"] + (UNSEEN if m.get("images") and not seen else "")})
        elif pictures and (seen := _image_parts(m)):
            out.append({"role": m["role"], "content": [*([{"type": "text", "text": m["content"]}] if m["content"] else []), *seen]})
        else:
            out.append({"role": m["role"], "content": m["content"] + (UNSEEN if m.get("images") else "")})
    return out + ([_read_pictures(read)] if read else [])


def _image_parts(m: dict) -> list[dict]:
    return [{"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}} for kind, data in _pictures(m)]


def _read_pictures(parts: list[dict]) -> dict:
    """OpenAI's format has no pictures in tool results, so they come right after them."""
    return {"role": "user", "content": [{"type": "text", "text": "[RioFlow app: the picture files you just read, in order.]"}, *parts]}


FILE_ARG = re.compile(r'"file_path"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _openai_turn(provider, model, system, messages, tools, cancel, effort="medium"):
    base, key = endpoint(provider)
    pictures, thinking = any(m.get("images") for m in messages) and sees(provider), False
    body = {"model": model, "stream": True,
            "stream_options": {"include_usage": True}}
    if tools:
        body["tools"] = tools
    if provider["id"] == config.RIO_PROVIDER_ID:          # Rio 9B: trained without thinking, sampled like training
        body.update(temperature=0.3, top_p=0.8, top_k=20, max_tokens=RIO_MAX_TOKENS[effort],
                    chat_template_kwargs={"enable_thinking": False})
    elif REASONING_MODEL.match(model.split("/")[-1]):
        body["reasoning_effort"] = OPENAI_EFFORT[effort]
    elif _takes_effort(base):
        level = TEMPLATE_EFFORT[effort]                   # the two must agree, or the template refuses
        body["chat_template_kwargs"] = {"reasoning_effort": level, "enable_thinking": level != "off"}
        # its template keeps earlier thinking: sending it back lets the server reuse what it has already read
        thinking = True
    body["messages"] = _openai_messages(system, messages, thinking, pictures)
    body.update(provider.get("asked", {}).get("options", {}))      # another program's own settings (desktop/share.py)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if local_server.is_llama(base):
        body["return_progress"] = True                    # a long chat takes minutes to read: show how far it is
    with local_server.room(base, body) as may_start:
        told = False
        while not may_start():
            if cancel.is_set():
                raise Cancelled()
            if not told:
                told = True
                yield {"server": f"{provider['label']} is working on other long chats. This one starts when there is room…",
                       "again": False}
        for left in reversed(range(BROKEN_TRIES)):
            try:
                return (yield from _openai_stream(provider, base, headers, body, system, messages, thinking, pictures,
                                                  cancel))
            except BrokenReply:
                if not left:
                    raise
                yield {"server": f"{provider['label']} sent a broken reply. Asking again…", "again": True}
                if cancel.wait(1):
                    raise Cancelled()


def _refused(provider: dict, code: int, message: str) -> RuntimeError:
    """5xx is the server's own trouble, worth another try. A request it won't take (4xx, too long) is not."""
    _note(provider, f"error {code}")
    too_long = any(w in message.lower() for w in ("context size", "context length", "context_length", "too many tokens"))
    return (TooLong if too_long else BrokenReply if code >= 500 else RuntimeError)(message)


def _openai_stream(provider, base, headers, body, system, messages, thinking, pictures, cancel):
    r = requests.post(base + "/chat/completions", json=body, headers=headers, stream=True, timeout=(15, 600))
    if r.status_code == 400 and "reasoning_effort" in body and "reasoning" in r.text.lower():
        body.pop("reasoning_effort")                      # this model or server doesn't take it
        r = requests.post(base + "/chat/completions", json=body, headers=headers, stream=True, timeout=(15, 600))
    if r.status_code in (400, 422) and "stream_options" in r.text:
        body.pop("stream_options")                        # an older server that can't report token use
        r = requests.post(base + "/chat/completions", json=body, headers=headers, stream=True, timeout=(15, 600))
    if r.status_code >= 400 and pictures and any(w in r.text.lower() for w in ("image", "vision", "multimodal")):
        body["messages"] = _openai_messages(system, messages, thinking)      # a model without vision: it says so itself
        r = requests.post(base + "/chat/completions", json=body, headers=headers, stream=True, timeout=(15, 600))
    if r.status_code >= 400:
        raise _refused(provider, r.status_code, f"{provider['label']} returned {r.status_code}: {r.text[:600]}")
    content, thinking, calls, finish, used, shown = "", "", {}, None, 0, -1
    now, before = _remember(provider, body) if body.get("return_progress") else ({}, None)
    doing = ""
    try:
        for line in r.iter_lines():
            if cancel.is_set():
                raise Cancelled()
            if not line.startswith(b"data: ") or line == b"data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if chunk.get("error"):
                error = chunk["error"]
                code = error.get("code") if isinstance(error, dict) else None
                raise _refused(provider, code if isinstance(code, int) else 500, str(error)[:600])
            reading = chunk.get("prompt_progress") or {}
            new = (reading.get("total") or 0) - (reading.get("cache") or 0)     # what it hasn't read before
            if reading and now:
                now["read"] = reading.get("total") or 0
            if new > LONG_READ:
                if not doing:
                    known, kept = before["read"] if before else 0, reading.get("cache") or 0
                    again = known > LONG_READ and kept < known / 2
                    doing = "reading the whole chat again" if again else "reading what's new" if known and kept else "reading the chat"
                    if again:
                        _note(provider, f"read the whole chat again ({new} tokens, {kept} kept): {_why_again(now, before)}")
                percent = max(0, 100 * (reading["processed"] - (reading.get("cache") or 0)) // new)
                if percent != shown:
                    shown = percent
                    yield {"server": f"{provider['label']} is {doing}… {percent}%", "again": False}
            u = chunk.get("usage") or {}                   # usually in a last chunk of its own
            if u and "asked" in provider:
                provider["asked"]["tally"].update(u)
            used = (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0) or used
            if not chunk.get("choices"):
                continue
            finish = chunk["choices"][0].get("finish_reason") or finish
            delta = chunk["choices"][0].get("delta") or {}
            thought = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(thought, str) and thought:
                thinking += thought
                yield {"thinking": thought}
            if delta.get("content"):
                content += delta["content"]
                yield delta["content"]
            for tc in delta.get("tool_calls") or []:
                c = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "arguments": "", "seen": ""})
                c["id"] = c["id"] or tc.get("id") or ""
                fn = tc.get("function") or {}
                c["name"] += fn.get("name") or ""
                c["arguments"] += fn.get("arguments") or ""
                # say what is being drafted while its (possibly long) arguments stream in
                path = FILE_ARG.search(c["arguments"])
                seen = c["name"] + "|" + (path.group(1) if path else "")
                if c["name"] and (c["arguments"] or path) and seen != c["seen"]:
                    c["seen"] = seen
                    yield {"name": c["name"], "file_path": path.group(1) if path else ""}
    finally:
        r.close()
    msg = {"role": "assistant", "content": content, "used": used}
    if thinking:
        msg["thinking"] = thinking
    if finish == "length":
        msg["cut_off"] = True                          # the output limit or the context ended the reply
    if calls:
        msg["tool_calls"] = [{"id": c["id"] or _new_id(), "type": "function",
                              "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                             for _, c in sorted(calls.items())]
    return msg


# ---------------------------------------------------------------------------------- Anthropic
def _anthropic_messages(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if m["role"] == "assistant":
            if m.get("_raw"):                                   # Claude's own blocks, unchanged
                out.append({"role": "assistant", "content": m["_raw"]})
                continue
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            for c in m.get("tool_calls") or []:
                try:
                    args = json.loads(c["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                blocks.append({"type": "tool_use", "id": SAFE_ID.sub("_", c["id"]), "name": c["function"]["name"],
                               "input": args if isinstance(args, dict) else {}})
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(no reply)"}]})
        elif m["role"] == "tool":                               # all results of one turn in one user message
            block = {"type": "tool_result", "tool_use_id": SAFE_ID.sub("_", m["tool_call_id"]),
                     "content": m["content"] or "(empty)"}
            if seen := _pictures(m):
                block["content"] = [{"type": "text", "text": block["content"]}, *(
                    {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}} for kind, data in seen)]
            if m.get("is_error"):
                block["is_error"] = True
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                    and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif seen := _pictures(m):
            out.append({"role": "user", "content": [
                *({"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}} for kind, data in seen),
                *([{"type": "text", "text": m["content"]}] if m["content"] else [])]})
        else:
            out.append({"role": "user", "content": m["content"] + (UNSEEN if m.get("images") else "")})
    return out


def _anthropic_turn(provider, model, system, messages, tools, cancel, effort="medium"):
    import anthropic
    client = anthropic.Anthropic(api_key=config.api_key(provider["id"]))
    atools = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
               "input_schema": t["function"].get("parameters") or {"type": "object", "properties": {}},
               "eager_input_streaming": True} for t in tools]
    params = {"model": model, "max_tokens": 64000, "system": system,
              "messages": _anthropic_messages(messages), "tools": atools,
              "thinking": {"type": "adaptive"}, "output_config": {"effort": ANTHROPIC_EFFORT[effort]}}
    for attempt in range(3):
        try:
            with client.messages.stream(**params) as stream:
                for event in stream:
                    if cancel.is_set():
                        raise Cancelled()
                    if event.type == "text":
                        yield event.text
                    elif event.type == "content_block_start" and event.content_block.type == "tool_use":
                        yield {"name": event.content_block.name, "file_path": ""}
                final = stream.get_final_message()
            break
        except ValueError:                                     # tool input JSON the SDK could not parse at all
            if attempt == 2:
                raise
        except anthropic.BadRequestError as exc:               # older models take neither effort nor adaptive thinking
            if attempt == 2 or "thinking" not in params or not any(w in str(exc) for w in ("effort", "thinking")):
                raise
            params.pop("thinking"); params.pop("output_config")
    if final.stop_reason == "max_tokens" and any(b.type == "tool_use" for b in final.content):
        raise RuntimeError("Claude's tool input was cut off by the output limit; ask it to continue in smaller steps")
    text = "".join(b.text for b in final.content if b.type == "text")
    if final.stop_reason == "refusal":
        text += "\n\n(Claude declined this request.)"
    calls = []
    for b in final.content:
        if b.type == "tool_use":
            args = b.input if isinstance(b.input, dict) else {}
            calls.append({"id": b.id, "type": "function",
                          "function": {"name": b.name, "arguments": json.dumps(args, ensure_ascii=False)}})
    u = final.usage
    msg = {"role": "assistant", "content": text,
           "used": u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
           + u.output_tokens,
           "_raw": [b.model_dump(exclude_none=True, mode="json") for b in final.content]}
    if calls and final.stop_reason != "refusal":
        msg["tool_calls"] = calls
    return msg


def answer(provider: dict, model: str, system: str, messages: list[dict], schemas: list, cancel: threading.Event, effort: str = "medium") -> str:
    """The whole text of one reply, for the app's own questions to a model."""
    gen = stream_turn(provider, model, system, messages, schemas, cancel, effort)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return (stop.value.get("content") or "").strip()
