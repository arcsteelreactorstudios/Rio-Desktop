"""The first meeting: the assistant introduces itself, and the user says who it should be and how it should work.

The questions and where their answers go are in desktop/identity.py. When the default model is ready to answer it
puts them in its own words; otherwise the app's words are used, so the meeting also works while RioFlow is still
downloading. "introduction" in the settings keeps the place: a question's id, "finish" (the closing words) or "done".
"""
from __future__ import annotations

import re
import threading

from desktop import config, engine, identity, local_server, providers
from desktop.runtime import RUNTIME


def state(reply: str = "") -> dict:
    """Where the meeting is, and every question with its answer."""
    s = config.load()
    return {"at": s["introduction"] or identity.STEPS[0]["id"], "started": bool(s["introduction"]), "reply": reply or (farewell() if s["introduction"] == "finish" else ""),
            "model": identity.model_label(*config.default_model().values()), "folder": str(identity.DIR),
            "steps": [{**{k: v for k, v in step.items() if k not in ("file", "label")}, "answer": identity.get(step["id"])}
                      for step in identity.STEPS],
            "files": {f: identity.read(f) for f in identity.FILES}}


def _name_in(text: str) -> str:
    """The name in "you can call me Sam" or "I'll call you Nova!"."""
    text = " ".join(text.split())
    m = re.search(r"(?:\bcall (?:me|you|yourself)|\b(?:my|your) name(?:'s| is| will be| should be)|^(?:i'm|i am|it's)"
                  r"|^(?:you're|you are))\s+(.+)", text, re.IGNORECASE)
    return (m.group(1) if m else text).strip(" .!,\"'“”")


def answer(step: str, value) -> dict:
    """Save an answer of the meeting and say what comes next. None: the user skipped the question."""
    if step not in identity.BY_ID:
        raise ValueError(f"unknown question {step}")
    s, said = identity.BY_ID[step], None
    if value is not None:
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError("answer must be a list of texts")
        said = "; ".join(" ".join(v.split()) for v in value if v.strip())
        if s.get("name"):
            said = _name_in(said)
        if not said:
            raise ValueError("Type an answer, or skip this one.")
        if len(said) > (40 if s.get("name") else 1000):
            raise ValueError("That's a bit long. Can you make it shorter?")
        if s.get("strict"):
            if said not in s["options"]:
                raise ValueError("Pick one of the choices, so there's no doubt about what I may do.")
            identity.permit(step, said)
        else:
            identity.put(step, said)
    ids = [x["id"] for x in identity.STEPS] + ["finish"]
    at = config.load()["introduction"] or ids[0]
    if at == step:                            # changing an earlier answer doesn't lose the place
        at = ids[ids.index(step) + 1]
        config.update(introduction=at)
    return state(_reply(step, said, at))


def go(at: str) -> dict:
    """Move the meeting: "" starts it again (the answers stay until they are changed), "done" ends or skips it."""
    if at not in ("", "done"):
        raise ValueError("introduction must be empty or done")
    _quiet.clear()
    config.update(introduction=at)
    return state()


# ------------------------------------------------------------------ what it says
def _ack(step: str, said: str | None) -> str:
    if said is None:
        return "No problem, we can come back to that."
    if step in ("ai_name", "user_name"):
        return f"{said}. I like it." if step == "ai_name" else f"Good to meet you, {said}."
    first = {"personality": "I can do that.", "style": "Got it, that's how I'll talk.", "purpose": "Sounds good.",
             "about": "Thanks, that helps. I'll pick up more as we go.", "initiative": "Understood."}
    if step == "never":
        return "Noted."
    if step == "confirm":
        return {0: "Good, I'll always check first.", 1: "Right: commands wait for your OK, the rest I'll just do.",
                2: "Right, I'll get on with it. Controlling your apps still always needs your OK."
                }[identity.BY_ID[step]["options"].index(said)]
    if step == "tools":
        return {"Yes": "Great.", "No": "Then I'll leave them alone."}.get(said, "I'll ask each time.")
    return first[step]


def farewell() -> str:
    """The closing introduction, from what the user chose."""
    name, user = identity.get("ai_name"), identity.get("user_name")
    low = lambda t: "; ".join(p[:1].lower() + p[1:] for p in t.split("; "))
    out = [f"Well{', ' + user if user else ''}, I think we've got the basics sorted."]
    out.append(f"You can call me {name}." if name else "I still don't have a name, but you can give me one whenever you like.")
    if identity.get("personality"):
        out.append(f"My personality: {low(identity.get('personality'))}.")
    if identity.get("style"):
        out.append(f"How I'll talk: {low(identity.get('style'))}.")
    if identity.get("purpose"):
        out.append(f"I'm mainly here for: {low(identity.get('purpose'))}.")
    out.append({0: "I'll check with you before I run commands or change files.", 1: "I'll check with you before I run commands.",
                2: "I'll get on with things without asking each time."
                }[identity.BY_ID["confirm"]["options"].index(identity.get("confirm"))])
    if identity.get("never"):
        out.append(f"What I'll never do: {low(identity.get('never'))}.")
    return " ".join(out) + "\n\nI suppose this is where we officially get started."


def _reply(step: str, said: str | None, at: str) -> str:
    if at == "done":
        return _ack(step, said)
    plain = farewell() if at == "finish" else f"{_ack(step, said)} {identity.BY_ID[at]['ask']}"
    if at == "finish":
        ask = ("You have just met the user for the first time and set up who you are. Introduce yourself in 3 to 5 short "
               "sentences, in your new personality and way of talking: your name, how you will be, what you will help with "
               f"and what you will check first. Stay true to these facts and add no others: {plain}")
    elif identity.BY_ID[at].get("strict") or identity.BY_ID[step].get("strict"):
        return plain                          # permissions are asked and confirmed in exact words
    else:
        ask = (f"You are meeting the user for the first time. You asked: \"{identity.BY_ID[step]['ask']}\" "
               + (f"They answered: \"{said}\"" if said else "They skipped it.")
               + f"\nReact in one short, natural sentence, then ask this in your own words, as one question: {identity.BY_ID[at]['ask']}")
    text = _in_its_words(ask)
    return text if text and len(text) < 1200 and (at == "finish" or "?" in text) else plain


_quiet = threading.Event()                    # the model was too slow or failed once: the rest uses the app's words


def _ready(p: dict) -> bool:
    """Only a model that can answer now: the meeting never loads one or holds up a chat that is working."""
    if any(not run.done for run in list(engine.RUNS.values())):
        return False
    if p["id"] == config.DOWNLOADS_ID:
        return RUNTIME.holds(config.default_model()["model"])
    return not local_server.is_local(p["base_url"]) or (local_server.status(p) or {}).get("state") == "running"


def _in_its_words(ask: str, wait: float = 12) -> str:
    """The same sentence from the default model itself, or "" when it can't do it quickly."""
    choice = config.default_model()
    provider, out, cancel = config.get_provider(choice["provider"]), [], threading.Event()
    if _quiet.is_set() or not _ready(provider):
        return ""
    system = identity.persona(choice["provider"], choice["model"]) + "\n\n" + identity.prompt_block() + "\n\nReply with plain text only."

    def work():
        turn = providers.stream_turn(provider, choice["model"], system, [{"role": "user", "content": ask}], [], cancel, "low")
        try:
            while True:
                next(turn)
        except StopIteration as stop:
            out.append((stop.value.get("content") or "").strip())
        except Exception:                     # not reachable, no key, no credit: the app's own words do
            pass

    t = threading.Thread(target=work, daemon=True, name="meeting")
    t.start()
    t.join(wait)
    if not out:
        cancel.set()
        _quiet.set()
    return out[0] if out else ""
