"""What the assistant knows about RioFlow itself: a short overview that is always in its instructions, and the tool
about_rioflow with the details and what is switched on now. Names of buttons here are the ones on the screen: change both together."""
from __future__ import annotations

from desktop import chats, config

# Always in the prompt, so it never holds anything that changes: a local model reads a whole chat again when this text does.
OVERVIEW = """

About RioFlow, the app you run in: it runs on the user's own Windows PC and works with any AI model, on this PC or online. The user sees a sidebar with New chat, Agents, Automations, Knowledge, Models, More (Plans, Scheduled, Library, Study, Surveillance), their chats and Settings, and a side panel (opened with the button at the top right) with Details, Browser and Sky Wave. It can also be used from an Android phone and other computers, talk out loud, do deep research, rewind a chat, connect other programs and email, and share its models with other programs through an API. When the user asks what RioFlow or you can do in it, how something works or where a setting is, call about_rioflow first and answer from it. Never guess a button or setting, and say so when RioFlow doesn't have something."""
MEMBER_OVERVIEW = """

About RioFlow, the app you run in: it runs on the PC of the person who set it up, the admin. When the user asks what they can do here or where something is, call about_rioflow first and answer from it. Never guess a button or setting."""

TOPICS = {
    "organise": ("folders, pins, archive, branches, temporary chats, export, import, backup, usage numbers", """
- The three dots beside a chat in the list: rename, pin to the top, put in a folder, archive, make a copy, save as a file (Markdown, web page or JSON), delete. Archived chats are at the end of the list.
- The branch button beside one of your messages copies the chat up to that point, so you can try something else without losing this one. The dots under a reply answer it again, also with another model, in a copy.
- A temporary chat (+ menu beside the message box) uses no memory, is not learned from, and is gone when RioFlow starts the next time.
- Settings > Your data: bring in chats from ChatGPT or Claude (their export file), make a backup, bring one back (it only adds what is missing), and how much RioFlow was used."""),
    "library": ("saved prompts, own assistants, notes", """
- Library, under More in the sidebar, keeps prompts, assistants and notes. Type / in the message box to use a prompt; words in {{double brackets}} are asked for.
- An assistant is a name with instructions and, if you like, its own model. Start a chat with it from the Library.
- Notes are yours to write. The assistant can read them in every chat, and writes one when you ask."""),
    "compare": ("one question to several models side by side", """
- + menu beside the message box > Compare models: 2 to 4 answers next to each other. Only one model of this PC can take part, because two don't fit on the graphics card; the others are online, or the same one at another effort. Pick an answer to go on with it as a chat."""),
    "study": ("flashcards, quizzes, mind maps, study guides, spoken conversations", """
- Study, under More in the sidebar, makes them from Knowledge or from a text you paste. Flashcards come back after 1, 3, 7, 16 and 35 days as long as you know them. The conversation is spoken by two voices of voice mode."""),
    "surveillance": ("cameras that watch the home and alert the user", """
- Surveillance, under More in the sidebar: add cameras of this PC, or network cameras with an http picture address, and pictures of the people who live there. Switch it on, and say when you go out, there or in any chat ("I'm out for two hours").
- Only when something moves is the model asked what it is; it needs one that can see pictures. Strangers, and people it can't recognise while you are out, are reported at once on the PC, the phone and connected messengers, with a picture there. You can also write what else you want to hear about, such as a parcel.
- "Talk about your home" opens a chat that knows what the cameras saw: ask for a recap, or show it something.
- Pictures stay on this PC and are deleted after a few days; with an online model they are sent to it. The PC has to stay awake. It can mistake people: it is a help, not an alarm system. In many countries cameras may not film the street or neighbours, and visitors have to know."""),
    "messengers": ("RioFlow in Telegram, WhatsApp, Discord and Slack", """
- Settings > Messengers connects a bot of your own; the steps are shown there. Then write to it like in the app, send pictures, get alerts and approve what RioFlow asks. Only your account is listened to.
- /help there lists the commands: new chat, open another, model, effort, stop, Deep research, going out, camera picture, recap. In Discord, Slack and WhatsApp they start with ! instead.
- Telegram is the easiest. WhatsApp needs a Meta developer account and an address that can be reached from the internet, and Meta restricts AI assistants there.
- The side panel, agents, plans, drawings, voice and settings are only in the app."""),
    "git": ("what changed in a project, committing, working on a copy", """
- For a working folder that uses git, Changes in the Details tab of the side panel shows every changed file and its differences, commits the ones you tick, and lets the assistant review them. Work on a copy makes a second folder on its own branch (a git worktree), so two chats don't get in each other's way."""),
    "chats": ("what a chat can do, project folders, models, effort, context, queue, rename, rewind", """
- Every chat can talk, search the web, read and change files, run commands and build things. (There used to be a separate Chat mode.)
- When it is asked to make something and has no folder yet, the assistant makes one with a fitting name in Documents and works there. Another folder: Details tab of the side panel.
- When RioFlow may work on a laptop too, a new chat asks which computer to use.
- Under the message box: the paperclip adds pictures and files (or paste or drop them), Research turns on deep research for the message, the ring shows how full the chat's context is, then model and effort (low, medium, high, extra, max), the microphone starts voice mode.
- When a chat gets too long, RioFlow sums up its older part by itself and goes on. The ring's menu can do that at once.
- A message sent while RioFlow works is delivered in the middle of the work. Several chats can work at the same time.
- Chats get a name by themselves after the first reply. The pen at the top, or beside a chat in the list, renames one. Ctrl+N: new chat. Ctrl+K: search all chats.
- Rewind: the arrow beside one of your messages goes back to that point, for the conversation, the files, or both. It covers RioFlow's file tools, not what commands changed.
- Right-click a misspelt word in a text field for corrections."""),
    "updates": ("new versions of RioFlow", """
- Settings > General > Updates: RioFlow looks for a new version on its GitHub page every few hours, downloads it and installs it when nothing is running and nobody uses it, which takes about a minute. "Update now" does it at once; the switch there turns it off.
- RioFlow Companion on a laptop has its own version, shown at the bottom of its window; a click on it looks for a new one. When there is one, an Update button appears there, and closing the window installs it too. Companions older than 1.5.0 show "Update RioFlow Companion" at the bottom left instead. The phone app is updated from the PC: Settings > Advanced > Connect phone."""),
    "laptop": ("working on a laptop or other computer instead of the main PC", """
- RioFlow and its models run on the main PC, but the files, commands and apps of a chat, automation or scheduled job can be those of a Windows laptop.
- On the laptop: open RioFlow Companion, sign in as the owner, and switch on "Let RioFlow work on this computer" at the bottom of its window. It is off again each time Companion starts, and works only while Companion is open.
- Then a new chat asks where to work; Details > the first row changes it later, and automations and scheduled jobs have "Works on".
- While RioFlow uses the laptop a bar at the top of its screen says so. Stop there, or Ctrl+Alt+X, ends it at once with every command it started.
- If the laptop can't be reached, RioFlow says so and never does the work on the main PC instead. Rewind, Changes, project notes, plans and files shown under a reply don't cover the laptop's files."""),
    "agents": ("helpers that work side by side, and the Agents screen", """
- The assistant can start helpers (sub-agents). Each has an empty chat of its own, does one job and reports back; then its chat is cleared away.
- Agents in the sidebar shows every chat and helper: what needs you, what is working, what stopped early. You can open, stop or answer them there.
- Settings > Models & keys sets the model for helpers, and a model to ask for advice."""),
    "plans": ("big jobs worked off task by task, that survive a crash", """
- Plans, under More in the sidebar, takes a plan document for a big job. A coordinator turns it into tasks that depend on each other, and a new worker with an empty memory does each one. Workers write what they did, found and checked to the plan's file and read each other's results there, so a long job doesn't lose the thread.
- New plan: paste the plan or choose a file, the working folder, and two models: the coordinator (plans, decides about problems, reports) and the workers (can be a cheaper one). Two different models that both run on this PC don't fit on the graphics card together; one of them has to be online, or use the same for both.
- You look at the tasks and can change them before you press Start. Pause, Continue and Delete are on the plan's page.
- With a model on this PC one task runs at a time; with an online model up to three that don't touch the same files.
- Everything is saved after each step. After a crash or restart the plan goes on by itself, and a task that was cut off starts again. When RioFlow ends three times in the same task, it waits for you instead.
- When a task fails, the coordinator tries it differently, splits it, skips it or asks you. After three tries it always asks.
- From a chat: the start_plan tool. From a command line, in the folder of the project: "%LOCALAPPDATA%\\Programs\\Rio\\Rio.exe" run --plan plan.md  (also --folder, --coordinator, --worker, --review, --wait).
- The workers follow the permissions in Settings: with Ask first, they wait for your approvals."""),
    "scheduled": ("doing something later or regularly", """
- Scheduled, under More in the sidebar, lists jobs that start by themselves: once, at set times, when a program opens, or when new files are in a folder. Ask in a chat ("every morning at 8…") or add one there. You approve each one. RioFlow has to be running; its window may be closed.
- The assistant can also wake itself up in a chat to look at something later, and gets a message when a background command ends."""),
    "automations": ("jobs you teach once, with words or a video", """
- Automations in the sidebar > Teach a new one: explain the job, or show it in a screen recording of up to 2 hours. A video needs a model that can see pictures and a one-time download of Whisper, which writes down what is said.
- When a run is stuck it asks, and remembers the answer for the next run. Start it with Run, from a chat, or through Scheduled."""),
    "knowledge": ("files and websites the model can look things up in", """
- Knowledge in the sidebar > New knowledge: files (PDF, Word, Excel, PowerPoint, text, pictures with text) or a website. The model reads every page, writes down what it says and how things belong together (the graph). It goes on in the background and can be stopped and continued.
- Every chat of the admin can then look things up there. A small optional search model finds things by meaning."""),
    "models": ("getting models, keys, names, prompts, the default", """
- Models in the sidebar gets models from Hugging Face that run on this PC. Settings > Models & keys adds other providers: Ollama, LM Studio or another OpenAI-compatible server, or an online service with a key. Keys are kept in Windows Credential Manager; type them there, never in a chat.
- Name and prompt gives a model another name and its own system prompt. Make default sets what new chats start with. A provider's menu can set up a Launch button that starts its server.
- Settings > Advanced chooses whether models run on the graphics card or the processor."""),
    "api": ("other programs using the models of this PC", """
- Settings > API > Share models on this network. Programs that work with OpenAI's API can then use the chosen models, with the names and system prompts you gave them. The page shows the address and the key; both go into the other program.
- It can't reach chats, memories, files or tools. RioFlow has to be running."""),
    "phone": ("the Android app, other computers, Tailscale, remote control", """
- Android phone: Settings > Advanced > RioFlow on your phone. Plug it in once with USB debugging on and press Connect phone. Another computer: Connect a computer in the same place, with RioFlow Companion for Windows or a web browser.
- They show the same chats and can do nearly everything the PC can. Away from home, both sides need Tailscale, switched on and signed in.
- Remote control, in the same settings, lets the phone and your other computers see and use this PC's screen."""),
    "accounts": ("other people with their own account", """
- Settings > People gives others an account of their own on this RioFlow. They see only their own chats and memory. They can chat, search the web and make drawings, but can't reach files, commands, email or this PC. The first user is the admin and needs no password on the PC."""),
    "voice": ("talking out loud", """
- The microphone beside the message box starts voice mode: speak, and the reply is read aloud while it is written. Mute and End are in the bar. The voices run on this PC; choose one in Settings > General."""),
    "research": ("web search and deep research", """
- The assistant can search the web and read pages in every chat. Research beside the message box makes it thorough: many searches, pages compared, sources linked. With a screenshot of a website it looks for that site."""),
    "browser": ("the browser pane", """
- The Browser tab of the side panel is a real browser that you and the assistant share. Sign in there yourself when a site needs it; the assistant doesn't type passwords. Checks for humans (CAPTCHA) are also yours to do."""),
    "sky_wave": ("using the PC's screen and apps", """
- With Sky Wave the assistant sees app windows, clicks, types and opens programs on this PC. It asks every time before it switches on. Ctrl+Alt+X stops it anywhere. It can use windows on every screen, and the Sky Wave pane shows the screen with the window it works in. Connected programs that do the same, such as Windows-MCP, are left out for it. On a laptop a small bar with Stop shows in a lower corner; it can be dragged."""),
    "tools": ("connected programs, skills, own tools, email, smart home, pictures", """
- Settings > Tools: connect programs (MCP servers), or paste a GitHub link in a chat and ask to add it. RioFlow can also use the tools set up in other AI apps on this PC. Skills are saved ways of doing a job; own tools are small programs the assistant made for itself. Smart home devices and making pictures are set up there too.
- Settings > Accounts: email and online services. RioFlow always shows an email before it is sent."""),
    "kalibridge": ("the optional Kali Linux computer", """
- KaliBridge is an optional Kali Linux computer in Docker, for systems you own or may test. Set it up in Settings > Tools. The assistant can turn it on when it is off."""),
    "memory": ("what is remembered, and who the assistant is", """
- Memory is shared by all of the user's chats. Memory in the Details tab of the side panel shows, adds and deletes what is remembered. RioFlow also notices things worth remembering by itself, which can be switched off there. The assistant's name and manner and custom instructions are in Settings > Identity and General.
- A file RIO.md, AGENTS.md or CLAUDE.md in the working folder is read as notes about the project."""),
    "permissions": ("what needs approval, and protection", """
- Settings > General > Permissions: Ask first (you approve commands, file changes and new programs) or Auto-approve. Sky Wave, sending email, planned tasks and starting a plan always ask. Identity has finer choices, Advanced shows what is always allowed.
- Prompt injection protection in General warns about hidden instructions in web pages and files. It is off unless it is switched on."""),
    "running": ("in the background, starting with Windows, messages, updates, who made RioFlow", """
- RioFlow is made by Arcsteel Reactor Studios. It was called Rio before version 1.0.35.
- Closing the window leaves RioFlow working beside the clock; Quit RioFlow in that icon's menu ends it. Settings > General can start it with Windows and load the model.
- RioFlow sends a message to the PC and phone when it needs you or has finished. "Tell me when the PC needs me" in General also watches the PC itself.
- New versions come as an installer from the project's releases page on GitHub. Installing one closes RioFlow and keeps chats and settings. Everything is kept in the user's folder under .rio; Settings > Advanced shows the version."""),
}
MEMBER = """
- You can chat, search the web, read pages, look at pictures, and make drawings, charts and small pages. The paperclip adds pictures and text files, Research makes the search thorough, the microphone starts voice mode, and the arrow beside one of your messages goes back to that point.
- Your chats and your memory are only yours. Settings > Your account shows the memory, the voice, your password and signing out.
- Files and commands on the PC, email, connected programs, plans, scheduled tasks, automations and knowledge belong to the admin and aren't in this account. Online models are only there when the admin allows them."""


def _now() -> dict:
    """What is switched on: no names, addresses or keys."""
    from desktop import automations, knowledge, messengers, phone, plans, share, surveillance, tasks
    from desktop.kalibridge import KALI
    from desktop.mcp import HUB
    s = config.load()
    on = lambda x: "on" if x else "off"
    return {"version": config.VERSION, "permissions": "Auto-approve" if s["permission_mode"] == "auto" else "Ask first",
            "prompt injection protection": on(s["injection_guard"]), "API for other programs": on(s["share_models"] and share.running()),
            "phone connected": bool(phone.key()), "starts with Windows": on(s["start_with_windows"]), "learns about the user": on(s["learn"]),
            "KaliBridge": "set up" if KALI.status().get("setup") else "not set up", "connected programs": len(HUB.status()), "models to choose from": sum(len(p.get("models") or []) for p in config.providers()),
            "model for helpers": "its own" if s["helper_model"] else "the chat's", "plans": len(plans.every()), "automations": len(automations.load()),
            "surveillance": on(surveillance.public()["on"]), "messengers": [k for k, v in messengers.public().items() if v["paired"]],
            "scheduled": sum(bool(t.get("on")) for t in tasks.load()), "knowledge": len(knowledge.stacks())}


def tell(chat_id: str, topic: str = "") -> dict:
    if chats.owner(chat_id):
        return {"about": MEMBER.strip()}
    want = str(topic or "").strip().lower().replace(" ", "_").replace("-", "_")
    if want in TOPICS:
        return {"topic": want, "about": TOPICS[want][1].strip(), "now": _now()}
    words = [w for w in want.split("_") if len(w) > 2]
    hits = [k for k, (short, text) in TOPICS.items() if any(w in f"{k} {short} {text}".lower() for w in words)]
    if words and len(hits) <= 3 and hits:
        return {"about": "\n\n".join(f"{k}:\n{TOPICS[k][1].strip()}" for k in hits), "now": _now()}
    return {"topics": {k: short for k, (short, _) in TOPICS.items()}, "now": _now(), "note": "Call about_rioflow again with one of these topics."}
