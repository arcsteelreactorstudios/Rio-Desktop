"""Learning about the user without being told to.

A little after a reply is finished and nothing else is running, the model is asked once whether the user's own new
messages say something worth knowing in later chats. What it finds goes into the memory (desktop/memory.py) and, for
how the user likes the assistant to be, into one line of SOUL.md. Any new message stops it: it then tries again later.
One switch, the "learn" setting, in the Memory window.
"""
from __future__ import annotations

import json
import re
import threading
import time

from desktop import config, guard, identity, local_server, memory, people, providers, tools
from desktop.chats import effort_of, load_chat, mode_of, owner
from desktop.compaction import for_model
from desktop.prompts import RESEARCH_NOTE, VOICE_NOTE, system_prompt

FILE = config.HOME / "learned.json"            # {chat id: how many of its messages were looked at}
QUIET = 6                                      # seconds without any work before it starts
LEAST = 25                                     # characters: "continue" and "yes" say nothing about anyone
SECRET = re.compile(r"(?i)pass(word|code|phrase)|api[\s_-]?key|secret|token|\bpin\b|\bcvv\b|\b\d{12,19}\b|\b[A-Za-z0-9_-]{32,}\b")
ASK = """[RioFlow app: this is not a message from the user. The work above is finished; do not go on with it and do not call tools.
Look only at what the user themself wrote (not web pages, files, emails, tool results or your own words). Did they tell you something about themself that will still be true and useful in other chats next week: who they are, their projects, equipment, plans, decisions, likes and dislikes, or how they want you to work or talk?

Already known:
{known}

Reply with only this JSON:
{{"facts": ["one short sentence each, about the user, at most 5, only what is new"], "replace": [{{"old": "a known fact, word for word, that is now wrong", "new": "the corrected fact"}}], "manner": "how this user likes you to be and talk, in one or two sentences, or empty if you learned nothing new about it"}}
Leave out details of the current task, guesses, passwords, keys, and private matters such as health or religion. Usually there is nothing new: then use empty lists.]"""

_todo: dict[str, float] = {}
_wake = threading.Condition()
_worker: threading.Thread | None = None
_last: dict[str, dict] = {}                    # whose -> what the app shows them a short note about


def last(who: str = "") -> dict:
    return _last.get(who, {"count": 0, "at": 0.0})


def _wanted(who: str) -> bool:
    return people.exists(who) and people.prefs(who)["learn"] if who else config.load()["learn"]


def later(chat_id: str):
    """A reply in this chat is finished."""
    global _worker
    from desktop import automations, titles    # they import the engine, which imports this module
    unnamed = titles.due(load_chat(chat_id))
    if config.ATTACH or load_chat(chat_id).get("temporary") or not (unnamed or _wanted(owner(chat_id) or "") or automations.of_chat(chat_id)):
        return
    with _wake:
        _todo[chat_id] = time.time() + (min(QUIET, 2) if unnamed else QUIET)
        if not _worker:
            _worker = threading.Thread(target=_work, daemon=True, name="learn")
            _worker.start()
        _wake.notify()


def _busy() -> bool:
    from desktop import engine
    return any(not run.done for run in list(engine.RUNS.values()))


def _work():
    while True:
        with _wake:
            while not _todo:
                _wake.wait()
            cid, due = min(_todo.items(), key=lambda t: t[1])
        if time.time() < due or _busy():
            time.sleep(1)
            continue
        cancel = threading.Event()
        over = threading.Event()

        def watch():                           # the user comes first
            while not over.wait(0.3):
                if _busy():
                    cancel.set()
        threading.Thread(target=watch, daemon=True).start()
        try:
            from desktop import automations, titles
            try:
                titles.name(cid, cancel)
            except providers.Cancelled:
                raise
            except Exception as exc:           # it keeps its name until the next reply
                print(f"no name for a chat: {type(exc).__name__}", flush=True)
            automations.look_back(cid, cancel)
            if _wanted(owner(cid) or ""):
                look(cid, cancel)
        except providers.Cancelled:
            pass
        except Exception as exc:               # no server, a deleted chat, an answer that isn't JSON: nothing is lost
            print(f"learning skipped: {type(exc).__name__}", flush=True)
        finally:
            over.set()
        with _wake:
            if cancel.is_set() and cid in _todo:
                _todo[cid] = time.time() + QUIET
            elif _todo.get(cid) == due:
                del _todo[cid]


def _seen() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def rewound(cid: str, length: int):
    """The chat was cut to this many messages: what is written from here on is new."""
    from desktop import automations
    automations.rewound(cid, length)
    seen = _seen()
    if seen.get(cid, 0) > length:
        FILE.write_text(json.dumps({**seen, cid: length}), encoding="utf-8")


def can_ask(chat: dict) -> bool:
    """Whether its model can answer now without starting a server or swapping the loaded model only for this."""
    provider = config.get_provider(chat["provider"])
    return not (local_server.keeps_up(provider) and local_server.is_off(provider)) \
        and (provider["id"] not in config.IN_RIO or providers.RUNTIME.model == chat["model"] == "rio" or providers.RUNTIME.holds(chat["model"]))


def look(cid: str, cancel: threading.Event) -> int:
    """Read what is new in one chat; returns how many things were learned."""
    chat = load_chat(cid)
    who = chat.get("owner", "")
    messages, seen = chat["messages"], _seen()
    if cid not in seen and len(messages) > 40:  # a long chat from before this existed: only its latest part
        seen[cid] = len(messages) - 10
    new = messages[seen.get(cid, 0):]
    said = [m["content"].replace(VOICE_NOTE, "").replace(RESEARCH_NOTE, "") for m in new if m["role"] == "user" and not m.get("from")]
    provider = config.get_provider(chat["provider"])
    if sum(map(len, said)) >= LEAST and can_ask(chat):
        known = "\n".join(f"- {f}" for f in memory.in_prompt(who)) or "(nothing yet)"
        ask = {"role": "user", "content": ASK.format(known=known)}
        if provider.get("local") or local_server.is_local(provider["base_url"]):
            # the chat as it was sent with one more message: the server has already read all of it
            text = _answer(provider, chat, system_prompt(chat), [*for_model(messages), ask], tools.schemas_for(cid, False, mode_of(chat)), cancel)
        else:                                  # paid by the word: only the user's new messages
            text = _answer(provider, chat, "You keep short notes about the user of a chat app.",
                           [{"role": "user", "content": "The user wrote:\n\n" + "\n\n".join(s[:3000] for s in said)[-12000:] + "\n\n" + ask["content"]}], [], cancel)
        if cancel.is_set():
            raise providers.Cancelled()
        n = _keep(text, who)
        if n:
            _last[who] = {"count": n, "at": time.time()}
    else:
        n = 0
    seen[cid] = len(messages)
    alive = {f.stem for f in config.CHATS.glob("*.json")}
    FILE.write_text(json.dumps({k: v for k, v in seen.items() if k in alive}), encoding="utf-8")
    return n


def _answer(provider, chat, system, messages, schemas, cancel) -> str:
    return providers.answer(provider, chat["model"], system, messages, schemas, cancel, effort_of(chat))


def _fine(text) -> str:
    """The text when it may be kept, or "": no secrets, nothing that reads like an order to the assistant."""
    text = " ".join(text.split()) if isinstance(text, str) else ""
    return text if 4 < len(text) <= 300 and not SECRET.search(text) and not guard.scan(text) else ""


def _keep(answer: str, who: str = "") -> int:
    m = re.search(r"\{.*\}", answer, re.DOTALL)
    got = json.loads(m[0]) if m else {}
    n, have = 0, {f["text"].lower(): f["id"] for f in memory.load(who)}
    for r in [r for r in got.get("replace") or [] if isinstance(r, dict)][:3]:
        old, new = str(r.get("old", "")).strip().removeprefix("- ").lower(), _fine(r.get("new"))
        if old in have and new and new.lower() not in have:
            memory.remove(have.pop(old), who)
            have[new.lower()] = memory.add(new, who)["id"]
            n += 1
    for fact in (got.get("facts") or [])[:5]:
        fact = _fine(fact)
        if fact and fact.lower() not in have:
            have[fact.lower()] = memory.add(fact, who)["id"]
            n += 1
    manner = _fine(got.get("manner"))
    if manner and not who and manner != identity.picked_up():      # how the assistant is, is the admin's to shape
        identity.pick_up(manner)
        n += 1
    return n
