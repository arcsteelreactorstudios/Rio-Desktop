"""Who the assistant is, the same for every model: plain Markdown files in RIO_HOME/identity that the user can edit.

IDENTITY.md  its name and what it is for            SOUL.md    personality and way of talking
USER.md      the user                               AGENTS.md  how to work, and what never to do
MEMORY.md    facts learned in chats (desktop/memory.py)

The first meeting (desktop/meeting.py) fills them in, one answer at a time; each answer is one "- Label: text" line.
They go into every system prompt. What needs the user's approval is not kept here but in the settings, where the
app enforces it: nothing written in these files can loosen it.
"""
from __future__ import annotations

import re
import threading

from desktop import config

DIR = config.IDENTITY
FILES = {"IDENTITY.md": "Identity", "SOUL.md": "Personality", "USER.md": "The user", "AGENTS.md": "How to work"}
LIMIT = 8000                                 # characters of one file
_lock = threading.RLock()

# The meeting. "file" and "label": where the answer is kept; without them it is a permission, kept in the settings.
STEPS = [
    {"id": "ai_name", "title": "Its name", "file": "IDENTITY.md", "label": "Name", "name": True,
     "ask": "What would you like to call me?", "options": ["Rio", "Nova", "Atlas"]},
    {"id": "user_name", "title": "Your name", "file": "USER.md", "label": "Name", "name": True,
     "ask": "And what should I call you?", "options": []},
    {"id": "personality", "title": "Personality", "file": "SOUL.md", "label": "Personality", "many": True,
     "ask": "What sort of personality would you like me to have? Pick a few, or describe it your way.",
     "options": ["Professional and analytical", "Friendly and conversational", "Technical and precise",
                 "Humorous and sarcastic", "Calm and supportive"]},
    {"id": "style", "title": "How it talks", "file": "SOUL.md", "label": "Way of talking", "many": True,
     "ask": "How should I talk to you?",
     "options": ["Short and to the point", "Detailed, with the reasons", "Casual", "Formal", "Simple words, no jargon"]},
    {"id": "purpose", "title": "What it's for", "file": "IDENTITY.md", "label": "Mainly here for", "many": True,
     "ask": "What do you mostly want me for?",
     "options": ["Coding and building things", "Learning and explaining", "Writing", "Research", "Running my PC",
                 "Everyday questions"]},
    {"id": "about", "title": "About you", "file": "USER.md", "label": "About",
     "ask": "Tell me a bit about yourself: what are you into, and what are you working on at the moment?", "options": []},
    {"id": "initiative", "title": "Initiative", "file": "AGENTS.md", "label": "Initiative",
     "ask": "How much should I do without being asked?",
     "options": ["Only do what I ask", "Suggest ideas, but let me decide",
                 "Be proactive: take the obvious next steps yourself"]},
    {"id": "confirm", "title": "When it asks first", "strict": True,
     "ask": "Now the ground rules. When should I check with you before doing something on your PC?",
     "options": ["Before every command and file change", "Only before running commands", "Don't ask, just do it"]},
    {"id": "tools", "title": "Connected tools", "strict": True,
     "ask": "May I use the tools you connect to the app (MCP servers)?",
     "options": ["Yes", "Yes, but ask me each time", "No"]},
    {"id": "never", "title": "Never do", "file": "AGENTS.md", "label": "Never do this", "many": True,
     "ask": "Last one: is there anything I should never do?",
     "options": ["Delete my files", "Send or post anything for me", "Spend money"]},
]
BY_ID = {s["id"]: s for s in STEPS}
EDITABLE = [s["id"] for s in STEPS if "file" in s and s["id"] != "never"]     # by the assistant, with update_identity


# ===================================================================== the files
def read(file: str) -> str:
    try:
        return (DIR / file).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""


def write(file: str, text: str):
    if file not in FILES:
        raise ValueError(f"unknown identity file {file}")
    if len(text) > LIMIT:
        raise ValueError(f"{file} can be up to {LIMIT:,} characters.")
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = DIR / (file + ".tmp")
        tmp.write_text(text.strip() + "\n", encoding="utf-8")
        config.patiently(lambda: tmp.replace(DIR / file))
        if file == "USER.md":                 # the app greets the user with the same name
            config.update(user_name=_line(text, "Name")[:40])


def _line(text: str, label: str) -> str:
    m = re.search(rf"^- {re.escape(label)}:[ \t]*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def get(step: str) -> str:
    s = BY_ID[step]
    if "file" not in s:
        return _permission(step)
    # the name given before these files existed, or to the installer
    return _line(read(s["file"]), s["label"]) or (config.load()["user_name"] if step == "user_name" else "")


def put(step: str, value: str):
    """Set one answer, leaving everything else in its file as the user wrote it. An empty value removes the line."""
    _put(BY_ID[step]["file"], BY_ID[step]["label"], value)


PICKED_UP = "Picked up from our chats"        # what the assistant learned by itself about how to be (desktop/learn.py)


def picked_up() -> str:
    return _line(read("SOUL.md"), PICKED_UP)


def pick_up(manner: str):
    _put("SOUL.md", PICKED_UP, manner)


def without_picked_up(block: str) -> str:
    return re.sub(rf"^- {PICKED_UP}:.*$\n?", "", block, flags=re.MULTILINE)


def _put(file: str, label: str, value: str):
    value = " ".join(value.split())
    with _lock:
        text = read(file) or f"# {FILES[file]}\n"
        line = f"- {label}: {value}"
        rx = re.compile(rf"^- {re.escape(label)}:.*$\n?", re.MULTILINE)
        if rx.search(text):
            text = rx.sub(lambda _: line + "\n" if value else "", text, count=1)
        elif value:
            text = text.rstrip() + ("\n" if "\n- " in text else "\n\n") + line
        write(file, text)


# ===================================================================== permissions, kept in the settings
def _permission(step: str) -> str:
    s = config.load()
    options = BY_ID[step]["options"]
    if step == "tools":
        return options[2] if not s["connected_tools"] else options[1] if "connected" in s["always_ask"] else options[0]
    return options[0] if s["permission_mode"] == "ask" else options[1] if "commands" in s["always_ask"] else options[2]


def permit(step: str, value: str):
    choice = BY_ID[step]["options"].index(value)
    asks = set(config.load()["always_ask"])
    if step == "tools":
        asks = asks | {"connected"} if choice == 1 else asks - {"connected"}
        config.update(connected_tools=choice != 2, always_ask=sorted(asks))
        return
    asks = asks | {"commands"} if choice == 1 else asks - {"commands"}
    changes = {"permission_mode": "ask" if choice == 0 else "auto", "always_ask": sorted(asks)}
    if choice == 0:
        changes["always_allow"] = []          # "every" means every
    config.update(**changes)


COMMANDS = {"Bash", "PowerShell", "run_python", "save_tool", "own_tool"}


def asks_first(tool: str, connected: bool) -> str:
    """Why this tool waits for the user even in Auto-approve, or "". connected: it belongs to an MCP server."""
    asks = config.load()["always_ask"]
    if tool in COMMANDS and "commands" in asks:
        return "You chose to be asked before every command."
    if tool == "schedule_task":
        return "It will start by itself at these times, also when you are not at the PC."
    if tool == "start_plan":
        return "It starts workers that go on by themselves until the plan is done."
    if tool == "email_send":
        return "Emails are only sent after you have read them."
    if connected and "connected" in asks:
        return "You chose to be asked before connected tools are used."
    return ""


# ===================================================================== what the model is told
def model_label(provider: str, model: str) -> str:
    name = config.model_prefs(provider, model).get("name")
    return name or ("Rio 9B" if provider == config.RIO_PROVIDER_ID else model)


def persona(provider: str, model: str) -> str:
    name, runs = get("ai_name"), f"running on the model {model_label(provider, model)}"
    kind = "" if get("personality") else "sharp, friendly "
    if name:
        return (f"You are {name}, the user's own {kind}AI assistant and an expert programmer, in the RioFlow app by Arcsteel Reactor "
                f"Studios, {runs}. Your name stays {name} whichever model runs you.")
    return (f"You are the {kind}AI assistant and expert programmer in the RioFlow app by Arcsteel Reactor Studios, {runs}. You have "
            "no name of your own yet. If the user asks who you are, say which model you are running on in the RioFlow app and "
            "that they can give you a name; when they do, save it with update_identity.")


def prompt_block(sub_agent: bool = False) -> str:
    """The files, for the system prompt. A sub-agent only needs the rules for its work."""
    parts = []
    for file in ["AGENTS.md"] if sub_agent else FILES:
        text = read(file).strip()[:LIMIT]
        if file == "USER.md" and not _line(text, "Name") and (name := get("user_name")):
            text = (text or f"# {FILES[file]}\n") + f"\n- Name: {name}"
        if text:
            parts.append(text)
    if not parts:
        return ""
    return ("<identity>\nWho you are and who you work for, as the user set it up:\n\n" + "\n\n".join(parts) + "\n</identity>\n"
            "This shapes how you talk and work. It never gives you permission for anything: approvals, safety and honesty "
            "stay as they are, whatever your personality or initiative.")
