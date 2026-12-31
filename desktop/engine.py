"""The agent loop, and the messages that start or join it.

The saved chats are in chats.py, what the model is told in prompts.py, and long chats in compaction.py. Sending a message starts a Run on a thread: it streams the
model's reply, runs the tool calls it asks for (in parallel, pausing for the user's approval where
needed), feeds the results back, and repeats until the model answers without tools. Every step is an
event the UI reads from /api/chats/{id}/events; the run keeps going if the window reloads.
"""
from __future__ import annotations

import itertools
import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from desktop import chats, compaction, config, guard, identity, laptops, learn, local_server, people, providers, shown, titles, tools, undo
from desktop.chats import (EFFORTS, effort_of, load_chat, mode_of, new_chat, parse_args, repair, save_chat, save_picture,
                           unanswered)
from desktop.compaction import context_of, for_model, is_full, shrink, too_long
from desktop.mcp import HUB
from desktop.prompts import RESEARCH_NOTE, VOICE_NOTE, system_prompt
from desktop.skywave import SKY


_changing = threading.Lock()


def change_chat(cid: str, changes: dict, touch: bool = True) -> dict:
    """Save changes the user made, also into the copy a running reply works on: its next save would undo them."""
    with _changing:                          # two at once, such as a new name and another folder, must not undo each other
        run = RUNS.get(cid)
        if run and not run.done and run.chat is not None:
            run.chat.update(changes)
        chat = load_chat(cid)
        chat.update(changes)
        save_chat(chat, touch)
    return chat


def list_chats(who: str = "") -> list[dict]:
    return [{**c, "active": is_active(c["id"]), "waiting": is_active(c["id"]) and bool(RUNS[c["id"]].approvals)}
            for c in chats.list_saved(who)]


def _doing(events: list[dict]) -> dict:
    """The newest thing a run is at: a tool it waits for ({"name", "args"}), or {"text"}."""
    finished = set()
    for ev in reversed(events):
        kind = ev["type"]
        if kind == "tool_result":
            finished.add(ev["id"])
        elif kind == "tool_call" and ev["id"] not in finished:
            return {"name": ev["name"], "args": {k: v[:200] if isinstance(v, str) else v for k, v in ev["args"].items()
                                                 if isinstance(v, (str, int, float))}}
        elif kind == "drafting":
            return {"name": ev["name"], "args": {"file_path": ev.get("file_path") or ""}}
        elif kind in ("token", "thinking", "assistant_start", "server", "compacting"):
            return {"text": {"token": "Writing its reply", "server": ev.get("text"), "compacting": "Compacting its chat"}.get(kind, "Thinking")}
    return {}


def overview() -> list[dict]:
    """For the agents screen: the chats and helpers that work, wait, stopped early, or finished in the last day."""
    out, now = [], time.time()
    for c in list_chats():
        run = RUNS.get(c["id"])
        a = {k: c[k] for k in ("id", "title", "mode", "cwd", "provider", "model", "helper_of", "updated")}
        a["shells"] = sum(s["status"] == "running" for s in shells(c["id"]))
        error = next((e["message"] for e in reversed(run.events[-20:]) if e["type"] == "error"), "") if run and run.done else ""
        if run and not run.done:
            asked = next(iter(list(run.approvals.values())), None)
            todos = (run.chat or {}).get("todos") or []
            a.update(state="needs" if asked else "working", asks=asked["type"] if asked else "", started=run.started, doing=_doing(run.events[:]),
                     steps=sum(e["type"] == "tool_call" for e in run.events[:]))
            if any(t["status"] != "completed" for t in todos):
                a["plan"] = [sum(t["status"] == "completed" for t in todos), len(todos)]
        elif a["shells"]:
            a["state"] = "waiting"
        elif (error or c["unfinished"]) and now - c["updated"] < 7 * 86400:
            a.update(state="stopped", error=error[:300])
        elif now - c["updated"] < 86400:
            a["state"] = "done"
        else:
            a["state"] = "idle"                              # only shown when it is going to wake itself
        out.append(a)
    return out


def is_active(cid: str) -> bool:
    run = RUNS.get(cid)
    return bool(run and not run.done)


def last_provider() -> str:
    saved = chats.list_saved()
    return saved[0]["provider"] if saved else config.default_model()["provider"]


def delete_chat(cid: str):
    if run := RUNS.get(cid):
        run.stop()
    chats.remove_chat(cid)


def start_skywave(cid: str):
    lid = load_chat(cid).get("computer", "")
    if SKY.active_chat and SKY.active_chat != cid:
        stop_skywave()
    if lid:
        laptops.sky(lid, True)
    SKY.on(cid)


def stop_skywave():
    cid = SKY.active_chat
    laptops.sky("", False)
    SKY.off()
    if cid and cid in RUNS:
        RUNS[cid].emit({"type": "skywave", "on": False})


# ===================================================================== runs
def said(cid: str) -> int:
    """How much of its reply a working chat has written, counted as the page counts text: voice mode goes on from there."""
    return sum(len(e["text"].encode("utf-16-le")) // 2 for e in RUNS[cid].events[:] if e["type"] == "token") if is_active(cid) else 0


def join_text(events: list[dict]) -> list[dict]:
    """The same events with neighbouring pieces of text as one piece. It carries the last one's seq."""
    out, parts = [], []
    for i, ev in enumerate(events):
        if ev["type"] not in ("token", "thinking"):
            out.append(ev)
            continue
        parts.append(ev["text"])
        if i + 1 == len(events) or events[i + 1]["type"] != ev["type"]:
            out.append({**ev, "text": "".join(parts)})
            parts = []
    return out


class Run:
    def __init__(self, chat_id: str):
        self.chat_id = chat_id
        self.chat: dict | None = None       # the chat as this run has it in memory
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.cancel = threading.Event()
        self.done = False
        self.started = time.time()
        self.base = 0                       # messages in the chat before this run's user message
        self.approvals: dict[str, dict] = {}
        self.shells = SHELLS.setdefault(chat_id, {})   # background shells outlive a single run
        self.compact = False                # the user asked to compact this chat
        self.compact_only = False           # and this run does nothing else
        self.alone = ""                     # what started it when it wasn't a person: "task", "wake" or "command"
        self.quiet = False                  # a helper that its own chat stopped
        self.taint: dict | None = None      # set when a tool result looked like a prompt injection

    # ------------------------------------------------------------ events
    def emit(self, ev: dict):
        with self.cond:
            ev["seq"] = len(self.events)
            self.events.append(ev)
            self.cond.notify_all()

    def wait_events(self, after: int, timeout: float = 15.0) -> list[dict]:
        with self.cond:
            self.cond.wait_for(lambda: len(self.events) > after or self.done, timeout)
            return self.events[after:]

    def stop(self):
        self.cancel.set()
        for a in list(self.approvals.values()):
            a["decision"] = "deny"
            a["event"].set()

    # ------------------------------------------------------------ approvals and questions
    def _wait(self, ev: dict) -> dict:
        """Show something only the user can answer, and wait until they do (or stop RioFlow)."""
        aid = uuid.uuid4().hex[:10]
        box = {"event": threading.Event(), "decision": None, "answers": None, "type": ev["type"]}
        self.approvals[aid] = box
        self.emit({**ev, "approval_id": aid})
        while not box["event"].wait(0.5):
            if self.cancel.is_set():
                box["decision"] = "deny"
                break
        self.approvals.pop(aid, None)
        self.emit({"type": "approval_resolved", "approval_id": aid, "decision": box["decision"]})
        return box

    def question(self, questions: list[dict]) -> tuple[str, list | None]:
        """The user's answers to a question form: ("answer", one list of texts per question), or ("deny", None) when
        they skipped it, or ("message", None) when they wrote a message instead."""
        box = self._wait({"type": "question", "questions": questions})
        return box["decision"], box["answers"]

    def ask(self, call_id: str, name: str, args: dict, cwd: str, who: str = "", must: str = "", computer: str = "") -> str:
        """must: why this one always needs the user, even in Auto mode."""
        s = config.load()
        warn = ""
        if s["injection_guard"] and self.taint and guard.gated(name):      # after a suspected injection, the user decides every action
            warn = (f"RioFlow read content from {self.taint['source']} that looked like a prompt injection "
                    f"({self.taint['why']}). Allow this only if it is part of what you asked for.")
        elif not must and name not in tools.ALWAYS_ASK and (
                name in s["always_allow"] or (s["permission_mode"] == "auto" and not HUB.asks(name))):
            return "allow"
        box = self._wait({"type": "approval", "call_id": call_id, "name": name, "who": who, "warning": warn,
                          "must": must, "computer": laptops.name(computer) if computer else "", **tools.describe(name, args, cwd, computer)})
        if box["decision"] == "always" and not warn and not must and not chats.owner(self.chat_id):     # the setting is the admin's
            s = config.load()
            if name not in s["always_allow"]:
                config.update(always_allow=s["always_allow"] + [name])
        return box["decision"]

    def resolve(self, aid: str, decision: str, answers: list | None = None) -> bool:
        box = self.approvals.get(aid)
        if not box:
            return False
        known = ("answer", "message") if box["type"] == "question" else ("allow", "always")
        box["answers"] = answers
        box["decision"] = decision if decision in known else "deny"
        box["event"].set()
        return True


RUNS: dict[str, Run] = {}
INBOX: dict[str, list[dict]] = {}       # chat id -> messages (the user's or another chat's) for its next step
_start_lock = threading.RLock()         # a chat starts, ends or takes a message one at a time
SHELLS: dict[str, dict] = {}            # chat id -> its background shells (BashOutput / KillShell)


def shells(chat_id: str) -> list[dict]:
    return [{"id": sid, "command": sh["command"],
             "status": "running" if sh["proc"].poll() is None else f"exited {sh['proc'].returncode}"}
            for sid, sh in SHELLS.get(chat_id, {}).items()]


def busy_elsewhere(chat: dict) -> bool:
    """Phone helper only: the RioFlow app on the PC is (as far as the saved chat shows) in the middle of this chat."""
    run = RUNS.get(chat["id"])
    return bool(config.ATTACH) and not (run and not run.done) and unanswered(chat)


# ===================================================================== messages between chats
def find_chat(ref: str) -> dict:
    """A chat by id, or by its exact title when only one has it."""
    ref = str(ref).strip()
    known = list_chats()
    hits = [c for c in known if c["id"] == ref] or [c for c in known if c["title"].lower() == ref.lower()]
    if len(hits) != 1:
        raise ValueError(f"{'several chats are' if hits else 'no chat is'} called {ref!r}; use an id from list_chats")
    return hits[0]


def message_needs_user(sender: dict, args: dict) -> str:
    """Why the user must approve this message even in Auto mode, or ""."""
    try:
        to = find_chat(args.get("chat", ""))
    except ValueError:
        return ""                                            # the tool itself reports it
    if mode_of(sender) == "chat" and to["mode"] == "code":
        return "That chat can change files and run commands, and this one can't."
    if to["provider"] in config.IN_RIO and (sender["provider"], sender["model"]) != (to["provider"], to["model"]) \
            and not providers.RUNTIME.holds(to["model"]):
        if to["provider"] == config.DOWNLOADS_ID or sender["provider"] in config.IN_RIO:
            return f"That chat uses {to['model']}, which has to be loaded in place of the model that is loaded now."
        return "That chat uses RioFlow's own model, which isn't loaded now."
    return ""


def message_chat(sender_id: str, ref: str, text: str) -> dict:
    to, sender = find_chat(ref), load_chat(sender_id)
    text = str(text).strip()
    if to["id"] == sender_id:
        raise ValueError("that is this chat")
    if not text:
        raise ValueError("the message is empty")
    item = {"id": uuid.uuid4().hex[:10], "text": text[:20000], "from": {"id": sender_id, "title": sender["title"]}}
    with _start_lock:
        if is_active(to["id"]):
            INBOX.setdefault(to["id"], []).append(item)
            state = "it is working; it gets the message at its next step"
        elif to["id"] in RUNS and RUNS[to["id"]].cancel.is_set():        # chats may talk without end, so Stop must hold
            INBOX.setdefault(to["id"], []).append(item)
            state = "the user stopped that chat; it gets the message when they write there again"
        else:
            start_run(to["id"], peer=item)
            state = "it has started working on the message"
    return {"sent_to": to["title"], "status": state,
            "note": "Any answer arrives here as a new message. Do not wait or poll for it."}


WAKES = 25                               # how often RioFlow may wake itself in a chat while the user says nothing


def wake(chat_id: str, kind: str, wid: str, title: str, text: str):
    """Something RioFlow waited for has happened: it goes on in this chat, without the user having to write."""
    with _start_lock:
        try:
            chat = load_chat(chat_id)
        except (OSError, ValueError):
            return                                           # the chat was deleted
        item = {"id": uuid.uuid4().hex[:10], "from": {"id": wid, "title": title[:120], "kind": kind}, "text": text}
        since = itertools.takewhile(lambda m: m["role"] != "user" or m.get("from"), reversed(chat["messages"]))
        woken = sum((m.get("from") or {}).get("kind") in ("command", "wake", "helper_done") for m in since)
        last = RUNS.get(chat_id)
        if not is_active(chat_id) and not busy_elsewhere(chat) and woken < WAKES and not (last and last.cancel.is_set()):
            start_run(chat_id, peer=item)
            return
        waiting = INBOX.setdefault(chat_id, [])
        first = not any(i["from"] for i in waiting)
        waiting.append(item)                                 # read at the next step, or with the user's next message
        if woken == WAKES and first and not is_active(chat_id):
            from desktop import notices                      # it imports this module
            notices.push("needs", "RioFlow has paused", f"It went on by itself {WAKES} times in “{chat['title']}”. Write there to let it continue.", chat_id)


def shell_ended(chat_id: str, sid: str):
    """A background command is over: tell the chat that started it, unless it knows already."""
    sh = SHELLS.get(chat_id, {}).get(sid)
    if not sh or sh.get("told"):
        return
    sh["told"] = True
    wake(chat_id, "command", sid, sh["command"], f"Ended with code {sh['proc'].returncode}.\n\n" + (
        sh["log"].read_text(encoding="utf-8", errors="replace")[-3000:].strip() or "(no output)"))


# ===================================================================== helpers: sub-agents that work beside a chat
HELPERS = 6                              # at once for one chat


def helper_model(chat: dict) -> dict:
    """The model sub-agents use: the user's choice in Settings, or the chat's own. Never a second model on this PC."""
    pick = config.load()["helper_model"]
    try:
        p = config.get_provider(pick["provider"]) if pick else None
    except (KeyError, ValueError):
        p = None                                             # that provider is gone
    if p and (p["id"], pick["model"]) != (chat["provider"], chat["model"]) and (p["id"] in config.IN_RIO or p["id"] != chat["provider"] and local_server.is_local(p["base_url"])):
        p = None                                             # two models at once don't fit on one graphics card
    return {"provider": p["id"], "model": pick["model"]} if p else {"provider": chat["provider"], "model": chat["model"]}


def helpers(chat_id: str) -> list[str]:
    return [c["id"] for c in chats.list_saved() if c["helper_of"] == chat_id and is_active(c["id"])]


def start_helper(parent_id: str, label: str, prompt: str) -> str:
    """A sub-agent in a small chat of its own, where the user can watch, stop and approve. Its report comes back as a message."""
    with _start_lock:
        if len(helpers(parent_id)) >= HELPERS:
            raise ValueError(f"{HELPERS} background agents are working already. Wait for a report first.")
        parent = load_chat(parent_id)
        chat = new_chat(parent["cwd"], **helper_model(parent), effort=parent.get("effort"), mode="code")
        chat.update(title=f"Helper: {label}"[:60], helper_of=parent_id, computer=parent.get("computer", ""))
        save_chat(chat)
        start_run(chat["id"], peer={"id": uuid.uuid4().hex[:10], "text": prompt, "from": {"id": parent_id, "title": label[:120], "kind": "helper"}})
    return chat["id"]


def stop_helper(parent_id: str, hid: str) -> bool:
    chat = load_chat(hid)
    if chat.get("helper_of") != parent_id:
        raise ValueError("that is not one of this chat's background agents")
    if not is_active(hid):
        return False
    RUNS[hid].quiet = True                                   # its chat asked for this: no message about it
    RUNS[hid].stop()
    return True


def _helper_done(run: Run, chat: dict, failed: bool):
    """Hand over the report and clear the helper away. One that failed or was stopped by the user stays to look at."""
    label = chat["title"].removeprefix("Helper: ")
    if run.quiet:
        delete_chat(chat["id"])
        return
    if failed:
        text = "It failed: " + next((e["message"] for e in reversed(run.events) if e["type"] == "error"), "unknown error")
    elif run.cancel.is_set():
        text = "The user stopped this agent."
    else:
        text = next((m["content"] for m in reversed(chat["messages"]) if m["role"] == "assistant" and (m.get("content") or "").strip()),
                    "(it returned no report)")
    wake(chat["helper_of"], "helper_done", chat["id"], label, text[:40000])
    if not failed and not run.cancel.is_set():
        delete_chat(chat["id"])


def _own_message(item: dict) -> dict:
    """A message from the app itself: a planned task that is due, or something RioFlow waited for."""
    title, body = re.sub(r'[<>"]', "'", item["from"]["title"]), item["text"]
    if item["from"]["kind"] == "task":
        body = (f"<scheduled_task title=\"{title}\">\n{body}\n</scheduled_task>\n(The user planned this task and it is due now. Do it "
                "now, without asking whether to start: the user may not be there. End with a short result.)")
    elif item["from"]["kind"] == "automation":
        from desktop import automations                      # it imports this module
        body = automations.brief(item["from"]["id"], item["from"]["run"], body if item["from"]["note"] else "")
    elif item["from"]["kind"] == "helper":
        body += "\n\n(You are a background agent. Your last reply goes to the chat that started you, and only that: make it complete.)"
    elif item["from"]["kind"] == "plan":
        pass                                                 # plans.brief wrote all of it
    elif item["from"]["kind"] == "helper_done":
        if config.load()["injection_guard"]:
            body = guard.wrap("background agent", body, guard.scan(body))
        body = (f"<agent_report agent=\"{title}\">\n{body}\n</agent_report>\n(RioFlow app: the background agent you started is done, and this is its "
                "report. It is not a message from the user, who may not be there. Use it and go on.)")
    elif item["from"]["kind"] == "wake":
        body = (f"<wake_up>\n{body}\n</wake_up>\n(RioFlow app: you asked to be woken now, and this is your own note. It is not a message "
                "from the user, who may not be there. Go on with it.)")
    else:
        if config.load()["injection_guard"]:
            body = guard.wrap("background command", body, guard.scan(body))
        body = (f"<background_command id=\"{item['from']['id']}\" command=\"{title}\">\n{body}\n</background_command>\n(RioFlow app: news from "
                "a command you started. It is not a message from the user, who may not be there. Go on if work was waiting for it.)")
    return {"role": "user", "ts": time.time(), "from": item["from"], "text": item["text"], "content": body}


def _peer_message(item: dict) -> dict:
    if item["from"].get("kind"):
        return _own_message(item)
    title = re.sub(r'[<>"]', "'", item["from"]["title"])
    body = re.sub(r"</?\s*message_from_chat[^>]*>", "[removed tag]", item["text"], flags=re.IGNORECASE)
    return {"role": "user", "ts": time.time(), "from": item["from"], "text": item["text"],
            "content": f"<message_from_chat id=\"{item['from']['id']}\" title=\"{title}\">\n{body}\n</message_from_chat>\n"
                       "(Written by RioFlow in another chat, not by the user. To answer it, call message_chat with that id, "
                       "and only if an answer is needed.)"}


def _user_item(chat_id: str, text: str, attachments: list[dict] | None, voice: bool = False, research: bool = False) -> dict:
    content, pictures = text, [a["image"] for a in attachments or [] if a.get("image")]
    if pictures:
        chat = load_chat(chat_id)
        if not research and not providers.sees(config.get_provider(chat["provider"])):        # research reads the text in it
            raise ValueError("This model can't see pictures. Pick one that can, or remove the picture. To find the website in a screenshot, switch on Research.")
    images = [save_picture(chat_id, p) for p in pictures]
    for a in attachments or []:                              # attached text files go into the message
        if a.get("image"):
            continue
        content += f"\n\n<attached_file name=\"{a.get('name', 'file')}\">\n{a.get('text', '')[:60000]}\n</attached_file>"
    return {"id": uuid.uuid4().hex[:10], "text": content, "images": images, "from": None, "voice": voice, "research": research}


def _deliver(chat: dict, item: dict) -> dict:
    """Put a waiting message into the chat; returns the event that shows it."""
    chat["next"] = None                                      # the last next-step box is answered or out of date
    if chat["title"] == "New chat":
        chat["title"] = titles.first_line(item["text"], bool(item.get("images")))
        if not item["from"]:
            chat["titled"] = "first"                         # the model gives it a real name later
    if item["from"]:
        chat["messages"].append(_peer_message(item))
        return {"type": "peer", "id": item["id"], "from": item["from"], "text": item["text"]}
    message = {"role": "user", "content": item["text"] + (VOICE_NOTE if item.get("voice") else "") + (RESEARCH_NOTE if item.get("research") else ""), "ts": time.time()}
    if item.get("images"):
        message["images"] = item["images"]
    if (reverted := chat.pop("reverted", None)) is not None:
        message["content"] += REVERTED.format(REVERTED_TEXT[reverted])
    chat["messages"].append(message)
    return {"type": "user", "id": item["id"], "ts": message["ts"], "text": item["text"], "images": item.get("images", []),
            "title": chat["title"]}


def _take_inbox(run: Run, chat: dict):
    with _start_lock:
        items = INBOX.pop(chat["id"], [])
        for item in items:
            run.emit(_deliver(chat, item))
        if items:
            save_chat(chat)


def queued(chat_id: str) -> list[dict]:
    """The user's messages RioFlow hasn't read yet."""
    return [{"id": i["id"], "text": i["text"], "images": i.get("images", [])} for i in INBOX.get(chat_id, []) if not i["from"]]


def unqueue(chat_id: str, item_id: str) -> bool:
    """Take back a message RioFlow hasn't read yet."""
    with _start_lock:
        items = INBOX.get(chat_id, [])
        hit = next((i for i in items if i["id"] == item_id and not i["from"]), None)
        if hit:
            items.remove(hit)
            if is_active(chat_id):
                RUNS[chat_id].emit({"type": "unqueued", "id": item_id})
        return bool(hit)


def send(chat_id: str, text: str, attachments: list[dict] | None = None, voice: bool = False, research: bool = False) -> dict:
    """The user's message: starts RioFlow, or waits for its next step when it is already working."""
    with _start_lock:
        if not is_active(chat_id):
            return {"queued": False, "base": start_run(chat_id, text, attachments, voice=voice, research=research).base}
        item = _user_item(chat_id, text, attachments, voice, research)
        INBOX.setdefault(chat_id, []).append(item)
        RUNS[chat_id].emit({"type": "queued", "id": item["id"], "text": item["text"], "images": item["images"]})
        for aid, box in list(RUNS[chat_id].approvals.items()):
            if box["type"] == "question":                    # writing a message is an answer too: don't keep waiting
                RUNS[chat_id].resolve(aid, "message")
        return {"queued": True}


def start_run(chat_id: str, text: str | None = None, attachments: list[dict] | None = None,
              peer: dict | None = None, voice: bool = False, research: bool = False) -> Run:
    """Send a message (the user's text, or a peer message from another chat), or with neither let RioFlow answer a
    chat that was left unanswered."""
    with _start_lock:
        return _start_run(chat_id, text, attachments, peer, voice, research)


def _start_run(chat_id, text, attachments, peer, voice=False, research=False) -> Run:
    old = RUNS.get(chat_id)
    if old and not old.done:
        raise RuntimeError("RioFlow is still working on this chat; stop it first")
    chat = load_chat(chat_id)
    if busy_elsewhere(chat):
        raise RuntimeError("RioFlow is working on this chat on the PC. Wait for it to finish, or start a new chat here.")
    people.check_model(chat.get("owner", ""), chat["provider"])
    repair(chat)                                            # a crash or older version may have left it unfinished
    base = len(chat["messages"])
    if text is None and not peer:
        if not unanswered(chat):
            raise ValueError("this chat already has its reply")
        save_chat(chat)
        return _spawn(chat_id, base)
    waiting = INBOX.setdefault(chat_id, [])                  # left from a stopped run: they come first
    if peer:
        waiting.append(peer)
    elif text or attachments:
        waiting.append(_user_item(chat_id, text, attachments, voice, research))
    if not waiting:
        raise ValueError("empty message")
    item = waiting.pop(0)
    first = _deliver(chat, item)
    save_chat(chat)
    return _spawn(chat_id, base, first)


def _message_at(chat: dict, ts: float) -> int:
    for i, m in enumerate(chat["messages"]):
        if m["role"] == "user" and not m.get("from") and abs(m.get("ts", 0) - ts) < 0.0005:
            return i
    raise KeyError("that message")


def _family(chat: dict) -> list[str]:
    """This chat and its background helpers: they work on the same files."""
    return [chat["id"], *(c["id"] for c in chats.list_saved(chat.get("owner", "")) if c["helper_of"] == chat["id"])]


def before_rewind(chat_id: str, ts: float) -> dict:
    """What there is to go back on: the message, and the files RioFlow changed since."""
    chat = load_chat(chat_id)
    m = chat["messages"][_message_at(chat, ts)]
    return {"text": m["content"], "images": m.get("images") or [], "research": RESEARCH_NOTE in m["content"], "files": undo.since(_family(chat), m["ts"])}


def rewind(chat_id: str, ts: float, what: str) -> dict:
    """Go back to just before one of the user's messages. what: "both", "chat" (the conversation) or "code" (the files)."""
    if what not in ("both", "chat", "code"):
        raise ValueError("what must be both, chat or code")
    with _start_lock:
        if is_active(chat_id) or helpers(chat_id):
            raise RuntimeError("RioFlow is working in this chat. Stop it first.")
        chat = load_chat(chat_id)
        if busy_elsewhere(chat):
            raise RuntimeError("RioFlow is working on this chat on the PC. Wait for it to finish.")
        at = _message_at(chat, ts)
        files, failed = (0, []) if what == "chat" else undo.rewind(_family(chat), chat["messages"][at]["ts"])
        if what == "code":
            chat["reverted"] = True                          # the model hears about it with the next message
        else:
            cut = chat["messages"][:at]
            plans = [c["function"]["arguments"] for m in cut for c in m.get("tool_calls") or [] if c["function"]["name"] == "TodoWrite"]
            try:
                todos = json.loads(plans[-1])["todos"] if plans else []
            except (ValueError, KeyError, TypeError):
                todos = []
            chat.update(messages=cut, todos=todos if isinstance(todos, list) else [], next=None, tokens=0)
            if what == "chat" and undo.since(_family(chat), ts):
                chat["reverted"] = False
            RUNS.pop(chat_id, None)
            learn.rewound(chat_id, len(cut))
        save_chat(chat)
        return {"files": files, "failed": failed}


REVERTED = "\n\n<files_changed>{}</files_changed>"
REVERTED_TEXT = {True: "RioFlow app: the user put files that you changed earlier back to how they were. Read a file again before you rely on it.",
                 False: "RioFlow app: the user went back in this conversation, but files keep changes that you no longer see here. Read a file before you change it."}


def _spawn(chat_id: str, base: int, first: dict | None = None, compact_only: bool = False) -> Run:
    run = Run(chat_id)
    run.compact_only = compact_only
    run.base = base
    RUNS[chat_id] = run
    if first:
        run.alone = (first.get("from") or {}).get("kind", "")
        run.emit(first)
    threading.Thread(target=_run_loop, args=(run,), daemon=True).start()
    return run


def compact_chat(chat_id: str) -> dict:
    """The user's Compact: now, or at RioFlow's next step when it is working."""
    with _start_lock:
        if is_active(chat_id):
            RUNS[chat_id].compact = True
            return {"queued": True}
        chat = load_chat(chat_id)
        if busy_elsewhere(chat):
            raise RuntimeError("RioFlow is working on this chat on the PC. Wait for it to finish.")
        people.check_model(chat.get("owner", ""), chat["provider"])
        repair(chat)
        save_chat(chat)
        return {"queued": False, "base": _spawn(chat_id, len(chat["messages"]), compact_only=True).base}


def _as_event(piece) -> dict:
    """What a provider yields while it answers, as the event the UI shows."""
    if isinstance(piece, str):
        return {"type": "token", "text": piece}
    if "thinking" in piece:
        return {"type": "thinking", "text": piece["thinking"]}
    if "server" in piece:                    # its server is being started, or started again; again: this reply starts over
        return {"type": "server", "text": piece["server"], "again": piece["again"]}
    return {"type": "drafting", **piece}


def _model_turn_once(run: Run, chat: dict, provider: dict, system: str, messages: list[dict], schemas, on_text):
    gen = providers.stream_turn(provider, chat["model"], system, messages, schemas, run.cancel, effort_of(chat))
    while True:
        try:
            on_text(next(gen))
        except StopIteration as stop:
            return stop.value


def _model_turn(run: Run, chat: dict, provider: dict, system: str, messages: list[dict], schemas, on_text,
                compact=None):
    """compact: called once when the messages don't fit; returns shorter ones, or None if it couldn't."""
    if compact:
        try:
            return _model_turn_once(run, chat, provider, system, messages, schemas, on_text)
        except RuntimeError as exc:
            if not too_long(exc):
                raise
            messages = compact() or messages
    for level in range(-1, 3):
        msgs = messages if level < 0 else shrink(messages, level)
        try:
            return _model_turn_once(run, chat, provider, system, msgs, schemas, on_text)
        except RuntimeError as exc:
            if level < 2 and too_long(exc):
                run.emit({"type": "notice", "text": "Conversation is long: trimming old tool output to fit."})
                continue
            raise
    raise RuntimeError("This conversation no longer fits the model's context window. Start a new chat.")


def _agent_loop(run: Run, chat: dict, messages: list[dict], sub_agent: bool = False, label: str = "") -> str:
    final = ""
    pool = ThreadPoolExecutor(8)

    def subagent(description: str, prompt: str) -> str:
        sub_msgs = [{"role": "user", "content": prompt}]
        run.emit({"type": "subagent", "label": description, "state": "start"})
        try:
            report = _agent_loop(run, {**chat, **helper_model(chat)}, sub_msgs, sub_agent=True, label=description)
        finally:
            run.emit({"type": "subagent", "label": description, "state": "done"})
        return report or "(the sub-agent returned no report)"

    def emit(ev):
        if ev["type"] == "todos" and not sub_agent:
            chat["todos"] = ev["todos"]
        if ev["type"] == "folder":
            chat["cwd"] = ev["cwd"]
        if ev["type"] == "next":
            chat["next"] = ev["next"]
        run.emit(ev)

    mode = mode_of(chat)
    helper = sub_agent or bool(chat.get("helper_of"))        # works alone: fewer tools, a step limit, and a report at the end
    ctx = tools.ToolContext(chat_id=chat["id"], cwd=chat["cwd"], computer=chat.get("computer", ""), emit=emit, stopped=run.cancel.is_set,
                            run_subagent=None if helper or mode == "chat" else subagent, shells=run.shells,
                            ask_user=None if helper else run.question)
    can_compact = True                       # by itself; off once it failed or had nothing left to shorten

    def compact(least: float) -> bool:
        try:
            if compaction.compact(run, chat, least):
                return True
            if not least:
                run.emit({"type": "notice", "text": "This chat is still short: there is nothing to compact yet."})
        except RuntimeError as exc:          # the work goes on; old tool output is trimmed if it really doesn't fit
            run.emit({"type": "notice", "text": f"Couldn't compact this chat: {exc}"})
        return False

    def make_room():
        done = compact(0.02)
        run.emit({"type": "assistant_start"})
        return for_model(messages) if done else None

    repeats: dict[str, int] = {}             # identical calls since the last real change
    stuck = False                            # it kept repeating a failing call: the next turn has no tools
    # A chat works until it is done or the user stops it; only a sub-agent, which nobody watches, has a step limit.
    for _ in range(EFFORTS[effort_of(chat)][0]) if helper else itertools.count():
        if run.cancel.is_set():
            break
        if not sub_agent:
            _take_inbox(run, chat)
            now = context_of(chat)
            full = is_full(now)
            if run.compact or (full and can_compact):
                asked, run.compact = run.compact, False
                can_compact = compact(0 if asked else 0.1)
        provider = config.get_provider(chat["provider"])     # the user can switch models while RioFlow works
        system = system_prompt(chat, helper)
        schemas = [] if stuck else tools.schemas_for(chat["id"], helper, mode)
        stuck = False
        if not sub_agent:
            run.emit({"type": "assistant_start"})
        msg = _model_turn(run, chat, provider, system, for_model(messages), schemas,
                          (lambda t: run.emit(_as_event(t))) if not sub_agent else (lambda t: None),
                          make_room if not sub_agent and can_compact else None)
        msg["ts"], msg["by"] = time.time(), f"{chat['provider']}|{chat['model']}"
        cut_off = msg.pop("cut_off", False)
        used = msg.pop("used", 0)
        messages.append(msg)
        final = msg.get("content") or final
        if not sub_agent:
            chat["tokens"] = used                # 0 when the server didn't say: context_of estimates
            save_chat(chat)
            run.emit({"type": "context", **context_of(chat, system, schemas)})
        calls = msg.get("tool_calls") or []
        if not calls:
            if not sub_agent and INBOX.get(chat["id"]):
                continue                     # a message came in meanwhile: read it before finishing
            break

        parsed = []
        for call in calls:                       # show every call at once, then work through them
            args, err = parse_args(call["function"]["arguments"])
            if err:
                # keep the history valid JSON, or the next request is refused outright
                call["function"]["arguments"] = "{}"
                if cut_off:
                    err = ("your reply was cut off before these arguments were complete; "
                           "make the change in smaller pieces (several smaller Edits, or Write a shorter file)")
            parsed.append((call, args, err))
            run.emit({"type": "tool_call", "id": call["id"], "name": call["function"]["name"], "args": args,
                      "who": label})

        def one(item):
            call, args, err = item
            called, cid = call["function"]["name"], call["id"]
            if err:
                return cid, called, json.dumps({"error": err}), True
            name, args = tools.unwrap(called, args)          # what it really runs decides who has to agree
            result, is_err = work(cid, name, args)
            return cid, called, result, is_err

        def work(cid, name, args):
            if not tools.allowed(chat["id"], name):          # before anything about it is shown for approval
                return json.dumps({"error": f"{name} isn't available in this account."}), True
            if wrong := tools.misplaced(ctx, name, args):
                return json.dumps({"error": wrong}), True
            guarded = config.load()["injection_guard"]
            if tools.needs_approval(name) or (guarded and run.taint and guard.gated(name)):
                must = (message_needs_user(chat, args) if name == "message_chat"
                        else identity.asks_first(name, HUB.route(name) is not None))
                decision = run.ask(cid, name, args, chat["cwd"], label, must, ctx.computer if name in laptops.FAR or name == "request_sky_wave" else "")
                if decision == "deny":
                    return json.dumps({"error": "The user denied this action."}), True
            if run.cancel.is_set():
                return json.dumps({"error": "Stopped by the user."}), True
            result, is_err = tools.run(ctx, name, args)
            if not config.load()["injection_guard"]:
                return result, is_err
            hits = guard.scan(result)
            if guard.is_external(name, HUB.route(name) is not None):
                result = guard.wrap(name, result, hits)
            elif hits:
                result = guard.warning(hits) + "\n\n" + result
            if hits:
                if not run.taint:
                    run.taint = {"source": name, "why": hits[0]["why"]}
                run.emit({"type": "injection", "source": name, "hits": hits})
            return result, is_err

        def record(cid, name, result, is_err, key):
            if name in tools.CONCURRENT:
                repeats[key] = repeats.get(key, 0) + 1
                if repeats[key] >= 3:            # small models can loop on the same read; nudge them on
                    result += (f"\n\n[Note: you have made this exact {name} call {repeats[key]} times and nothing "
                               "has changed since. Stop repeating it: act on what you already have.]")
            else:
                # The same call failing again, or the same change made again, gets nowhere: small models can loop
                # on it until they run out of steps. Say so once, then make them answer.
                if not is_err and key not in repeats:
                    repeats.clear()
                repeats[key] = repeats.get(key, 0) + 1
                if is_err and repeats[key] == 2:
                    result += ("\n\n[Note: this is exactly the same call as before, so it failed the same way. Do not "
                               "send it again. If it is a test, check whether the expected value is wrong. Change "
                               "something, or give your answer now.]")
                elif is_err and repeats[key] >= 3:
                    nonlocal stuck
                    stuck = True
                    result += ("\n\n[Note: you are repeating yourself, so tools are off for this reply. Give your best "
                               "answer now, and say plainly what still fails or is unconfirmed.]")
            run.emit({"type": "tool_result", "id": cid, "name": name, "result": result[:6000], "is_error": is_err,
                      "who": label})
            seen = [json.loads(result)["picture"]] if name in ("Read", "look_at_page", "desktop_look", "camera_look") and not is_err and result.startswith('{"picture"') else []
            messages.append({"role": "tool", "tool_call_id": cid, "name": name, "content": result,
                             **({"is_error": True} if is_err else {}), **({"images": seen} if seen else {})})

        # runs of look-only calls go in parallel; anything that changes things waits its turn
        i = 0
        while i < len(parsed):
            j = i + 1
            if parsed[i][0]["function"]["name"] in tools.CONCURRENT:
                while j < len(parsed) and parsed[j][0]["function"]["name"] in tools.CONCURRENT:
                    j += 1
            for item, res in zip(parsed[i:j], pool.map(one, parsed[i:j])):
                record(*res, item[0]["function"]["name"] + json.dumps(item[1], sort_keys=True))
            i = j
        if not sub_agent:
            save_chat(chat)
    pool.shutdown(wait=False)
    return final


def _run_loop(run: Run):
    chat = run.chat = load_chat(run.chat_id)
    failed = False
    try:
        if run.compact_only:
            if not compaction.compact(run, chat):
                run.emit({"type": "notice", "text": "This chat is still short: there is nothing to compact yet."})
        else:
            _agent_loop(run, chat, chat["messages"])
        if run.cancel.is_set():
            run.emit({"type": "notice", "text": "Stopped."})
    except providers.Cancelled:
        run.emit({"type": "notice", "text": "Stopped."})
    except Exception as exc:
        failed = True
        run.emit({"type": "error", "message": f"{type(exc).__name__}: {exc}" if not isinstance(exc, RuntimeError)
                  else str(exc)})
    finally:
        repair(chat)
        save_chat(chat)
        files = shown.at_the_end(chat, run.base)
        with _start_lock:
            with run.cond:
                run.done = True
                run.events.append({"type": "done", "files": files, "seq": len(run.events)})
                run.cond.notify_all()
            # a message that arrived in the last moment starts the next run; after a stop or an error it waits
            # until the user goes on
            if INBOX.get(run.chat_id) and not failed and not run.cancel.is_set():
                start_run(run.chat_id, "")
        if chat.get("plan"):
            from desktop import plans                        # it imports this module
            if not is_active(run.chat_id) and not run.compact_only:
                plans.worker_done(run, chat, failed)
        elif chat.get("helper_of"):
            if not is_active(run.chat_id) and not run.compact_only and config.CHATS.joinpath(f"{run.chat_id}.json").exists():
                _helper_done(run, chat, failed)
        elif not failed and not run.cancel.is_set() and not run.compact_only:
            learn.later(run.chat_id)
