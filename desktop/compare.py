"""One question to several models at once, side by side. The answer the user likes best becomes a chat.

Online models answer at the same time. Of the models on this PC only one can take part: two don't fit on the graphics card.
Nothing is saved until an answer is picked, and no tools are used.
"""
from __future__ import annotations

import threading
import time
import uuid

from desktop import chats, config, local_server, providers, titles

MOST = 4
KEEP = 20                                      # comparisons that are remembered while RioFlow runs
_all: dict[str, dict] = {}
_lock = threading.RLock()


def here(provider: dict) -> bool:
    return provider["id"] == config.DOWNLOADS_ID or local_server.is_local(provider["base_url"])


def start(text: str, models: list) -> dict:
    text = str(text or "").strip()
    if not text:
        raise ValueError("Write a question first.")
    picks = [(str(m.get("provider") or ""), str(m.get("model") or ""), m.get("effort") if m.get("effort") in chats.EFFORTS else "medium")
             for m in models or [] if isinstance(m, dict)]
    if not 2 <= len(picks) <= MOST or not all(m for _, m, _ in picks):
        raise ValueError(f"Pick 2 to {MOST} models.")
    if len(set(picks)) < len(picks):
        raise ValueError("Two of them are the same. Pick another model or another effort.")
    found = {p: config.get_provider(p) for p, _, _ in picks}
    if len({(p, m) for p, m, _ in picks if here(found[p])}) > 1:
        raise ValueError("Only one model on this PC can take part: two don't fit on the graphics card. Compare it with online models, or with itself at another effort.")
    cid = uuid.uuid4().hex[:12]
    job = {"id": cid, "text": text, "cancel": threading.Event(), "made": time.time(),
           "answers": [{"provider": p, "model": m, "effort": e, "text": "", "state": "waiting", "problem": "", "took": 0} for p, m, e in picks]}
    with _lock:
        for old in sorted(_all.values(), key=lambda j: j["made"])[:max(0, len(_all) - KEEP + 1)]:
            old["cancel"].set()
            del _all[old["id"]]
        _all[cid] = job
    local = [a for a in job["answers"] if here(found[a["provider"]])]
    for a in job["answers"]:
        if a not in local:
            threading.Thread(target=_ask, args=(job, a), daemon=True).start()
    if local:                                  # one after the other: it is the same model
        threading.Thread(target=lambda: [_ask(job, a) for a in local], daemon=True).start()
    return get(cid)


def _ask(job: dict, a: dict):
    if job["cancel"].is_set():
        a.update(state="stopped")
        return
    began = time.time()
    a["state"] = "writing"
    try:
        gen = providers.stream_turn(config.get_provider(a["provider"]), a["model"], config.model_prefs(a["provider"], a["model"]).get("prompt") or "You are a helpful assistant. Answer in Markdown.",
                                    [{"role": "user", "content": job["text"]}], [], job["cancel"], a["effort"])
        while True:
            try:
                piece = next(gen)
            except StopIteration as stop:
                a["text"] = (stop.value.get("content") or "").strip() or a["text"]
                break
            if isinstance(piece, str):
                a["text"] += piece
            elif piece.get("again"):
                a["text"] = ""
        a["state"] = "stopped" if job["cancel"].is_set() else "ready"
    except providers.Cancelled:
        a["state"] = "stopped"
    except Exception as exc:                   # one that fails doesn't stop the others
        a.update(state="failed", problem=str(exc)[:300] or type(exc).__name__)
    a["took"] = round(time.time() - began, 1)


def get(cid: str) -> dict:
    job = _all.get(cid)
    if not job:
        raise KeyError("that comparison")
    return {"id": cid, "text": job["text"], "answers": [dict(a) for a in job["answers"]], "busy": any(a["state"] in ("waiting", "writing") for a in job["answers"])}


def stop(cid: str) -> dict:
    get(cid)
    _all[cid]["cancel"].set()
    return get(cid)


def pick(cid: str, which: int) -> dict:
    """Go on with this answer: a new chat that starts with the question and it."""
    job = _all.get(cid)
    if not job or not 0 <= which < len(job["answers"]):
        raise KeyError("that answer")
    a = job["answers"][which]
    if not a["text"].strip() or a["state"] in ("waiting", "writing"):
        raise ValueError("This answer isn't finished.")
    chat = chats.new_chat(None, a["provider"], a["model"], a["effort"], "code")
    now = time.time()
    chat.update(title=titles.first_line(job["text"]), titled="first", messages=[{"role": "user", "content": job["text"], "ts": now - 1},
                {"role": "assistant", "content": a["text"], "ts": now, "by": f"{a['provider']}|{a['model']}"}])
    chats.save_chat(chat)
    return {"id": chat["id"]}
