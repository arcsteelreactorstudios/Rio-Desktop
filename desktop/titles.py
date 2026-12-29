"""Names of chats, made from what is talked about. Until the first reply is finished a chat is called like the user's first
line; then its model gives it a real name, and once more a few messages later, when it is clearer what it is about. A name the
user or the app itself gave is never changed. The learning thread (desktop/learn.py) does the asking, when nothing else runs."""
from __future__ import annotations

import re
import threading

from desktop import config, local_server, providers, tools
from desktop.chats import effort_of, load_chat, mode_of
from desktop.compaction import for_model
from desktop.prompts import system_prompt

AGAIN = 5                                      # messages of the user after which the name is looked at a second time
ASK = """[RioFlow app: this is not a message from the user. Do not go on with the work and do not call tools.
Give this chat a name for the list of chats: what it is about, in 2 to 6 words, in the user's language, specific enough to find it again. Not a sentence, not the user's words copied, no quotation marks, no full stop, no passwords or keys.{now}
Reply with only the name.]"""


def first_line(text: str, pictures: bool = False) -> str:
    return (text.strip().splitlines() or ["Picture" if pictures else "New chat"])[0][:60] or "New chat"


def _said(chat: dict) -> list[str]:
    return [m["content"] for m in chat["messages"] if m["role"] == "user" and not m.get("from")]


def due(chat: dict) -> bool:
    how, said = chat.get("titled"), _said(chat)
    if not said or chat.get("helper_of"):
        return False
    if how is None:                            # from before names were made: only when it is still the first line
        return chat["title"] == first_line(said[0])
    return how == "first" or how == "once" and len(said) >= AGAIN


def name(cid: str, cancel: threading.Event) -> str:
    """The new name, or "" when it stays."""
    from desktop import engine, learn          # they import this module
    chat = load_chat(cid)
    if not due(chat) or not learn.can_ask(chat):
        return ""
    provider = config.get_provider(chat["provider"])
    renamed = chat.get("titled") == "once"
    ask = ASK.format(now=f" It is called “{chat['title']}” now: repeat that if it still fits." if renamed else "")
    if provider.get("local") or local_server.is_local(provider["base_url"]):
        # the chat as it was sent with one more message: the server has already read all of it
        answer = providers.answer(provider, chat["model"], system_prompt(chat), [*for_model(chat["messages"]), {"role": "user", "content": ask}],
                                  tools.schemas_for(cid, False, mode_of(chat)), cancel, effort_of(chat))
    else:                                      # paid by the word: only the beginning of what was written
        talk = "\n\n".join(f"{m['role']}: {str(m['content'])[:700]}" for m in chat["messages"] if m["role"] in ("user", "assistant") and m.get("content"))[:6000]
        answer = providers.answer(provider, chat["model"], "You name chats.", [{"role": "user", "content": f"<chat>\n{talk}\n</chat>\n\n{ask}"}], [], cancel, "low")
    if cancel.is_set():
        raise providers.Cancelled()
    title = clean(answer)
    now = load_chat(cid)
    if not due(now) or now["title"] != chat["title"]:
        return ""                              # the user was faster
    engine.change_chat(cid, {"title": title or chat["title"], "titled": "twice" if renamed or len(_said(now)) >= AGAIN else "once"})
    return title


def clean(answer: str) -> str:
    """A usable name, or ""."""
    line = next((x for x in re.sub(r"(?s)<think>.*?</think>", "", answer).splitlines() if x.strip()), "")
    line = re.sub(r"^[\s#*_>`-]*((chat )?(name|title)\s*:)?", "", line, flags=re.I)
    line = " ".join(re.sub(r"[*_`<>\"“”„«»]", "", line).split()).rstrip(" .:;,").strip("'‘’ ")
    return line if 2 <= len(line) <= 70 and len(line.split()) <= 10 else ""
