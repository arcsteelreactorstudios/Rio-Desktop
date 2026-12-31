"""RioFlow settings: where things live, the model providers, and API keys.

Everything the app keeps is under RIO_HOME (default ~/.rio): settings.json, chats/, models/, bin/,
mcp.json and the browser profile. API keys are never written there: they go to the operating
system's credential store (Windows Credential Manager) through `keyring`.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import keyring

PROJECT = Path(__file__).resolve().parent.parent
VERSION = "1.0.44"                 # also in packaging/rio.iss
FROZEN = getattr(sys, "frozen", False)
# files shipped with the app (web UI, chat template): next to the code, or in PyInstaller's bundle folder
BUNDLE = Path(getattr(sys, "_MEIPASS", PROJECT))
HOME = Path(os.environ.get("RIO_HOME", Path.home() / ".rio"))
CHATS = HOME / "chats"
IMAGES = HOME / "images"         # pictures attached to chats, one folder per chat
MODELS = HOME / "models"
BIN = HOME / "bin"
SETTINGS_FILE = HOME / "settings.json"
IDENTITY = HOME / "identity"      # who the assistant is (desktop/identity.py) and what it remembers
MCP_FILE = HOME / "mcp.json"
BROWSER_PROFILE = HOME / "browser-profile"
KEYRING_SERVICE = "Rio Desktop"
ATTACH = ""                      # set by desktop/phone.py: use the engine of the RioFlow app already open on this PC
for d in (HOME, CHATS, MODELS, BIN):
    d.mkdir(parents=True, exist_ok=True)

# Rio 9B, which older versions came with. Whoever has it keeps it; it is no longer downloaded.
RIO_FILE = MODELS / "rio-9b-q4_k_m.gguf"
LLAMA_BUILD = "b13544"
LLAMA_RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/"
LLAMA_BUILDS = {                 # engine -> archives unpacked into one folder
    "vulkan": [f"llama-{LLAMA_BUILD}-bin-win-vulkan-x64.zip"],   # any GPU (NVIDIA, AMD, Intel) and the CPU
    "cuda13": [f"llama-{LLAMA_BUILD}-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"],
    "cuda12": [f"llama-{LLAMA_BUILD}-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"],
}
LLAMA_LOCAL_COPIES = [BUNDLE / "llama", PROJECT / "tools" / f"llama-{LLAMA_BUILD}"]   # Vulkan; the installer ships it
RIO_CONTEXT = 262144             # RioFlow's full 256K context window, on every PC
RIO_TEMPLATE = BUNDLE / "data" / "rio_template_qwen35.jinja"

# Provider presets. "openai" kind = any OpenAI-compatible /chat/completions API (also Ollama, LM Studio).
PRESETS = {
    "openai":     {"label": "OpenAI", "kind": "openai", "base_url": "https://api.openai.com/v1", "key": True},
    "anthropic":  {"label": "Anthropic (Claude)", "kind": "anthropic", "base_url": "https://api.anthropic.com", "key": True},
    "gemini":     {"label": "Google Gemini", "kind": "openai",
                   "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": True},
    "openrouter": {"label": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1", "key": True},
    "groq":       {"label": "Groq", "kind": "openai", "base_url": "https://api.groq.com/openai/v1", "key": True},
    "mistral":    {"label": "Mistral", "kind": "openai", "base_url": "https://api.mistral.ai/v1", "key": True},
    "deepseek":   {"label": "DeepSeek", "kind": "openai", "base_url": "https://api.deepseek.com/v1", "key": True},
    "xai":        {"label": "xAI (Grok)", "kind": "openai", "base_url": "https://api.x.ai/v1", "key": True},
    "ollama":     {"label": "Ollama (local)", "kind": "openai", "base_url": "http://127.0.0.1:11434/v1", "key": False},
    "lmstudio":   {"label": "LM Studio (local)", "kind": "openai", "base_url": "http://127.0.0.1:1234/v1", "key": False},
    "custom":     {"label": "Custom (OpenAI-compatible)", "kind": "openai", "base_url": "", "key": False},
}
RIO_PROVIDER_ID = "rio"
DOWNLOADS_ID = "downloads"       # the models from the catalogue (desktop/catalogue.py)
IN_RIO = (RIO_PROVIDER_ID, DOWNLOADS_ID)     # both run in RioFlow's own engine, which holds one model at a time
DOWNLOADS_FILE = HOME / "catalogue.json"
DOWNLOADED_CONTEXT = 32768       # what a downloaded model starts with: a chat with tools fits, and so does an 8 GB card

DEFAULTS = {
    "providers": [],             # [{"id", "preset", "label", "kind", "base_url", "models": [..], "launch"}]; keys in keyring
    "permission_mode": "ask",    # "ask": approve commands, edits and installs; "auto": run everything
    "always_allow": [],          # tool names the user chose "Always allow" for
    "default_cwd": str(Path.home()),
    "use_claude_desktop_mcp": False,    # use the tools set up in Claude, Codex and other AI apps on this PC (desktop/other_apps.py)
    "tools_off": [],             # MCP servers the user switched off
    "mail": [],                  # connected email accounts: [{"address", "service"}]; app passwords in keyring (desktop/mail.py)
    "rio_server_url": "",        # optional: use an already running llama-server instead of starting one
    "rio_context": 0,            # 0 = RioFlow's full 256K window (RIO_CONTEXT)
    "user_name": "",
    "introduction": "",          # the first meeting: the question it is at, "finish", or "done" (desktop/meeting.py)
    "always_ask": [],            # asked about even in Auto-approve: "commands", "connected" (MCP tools)
    "connected_tools": True,     # whether the assistant may use MCP tools at all
    "effort": "medium",          # default effort for new chats: low, medium, high, extra or max
    "one_kind": False,           # chats from when there was a Chat mode were made ordinary ones (chats.one_kind)
    "rio_device": "auto",        # where RioFlow runs: auto (fastest this PC has), gpu or cpu
    "rio_model_path": "",        # a Rio 9B GGUF the user already has, used instead of downloading one
    "injection_guard": False,    # prompt-injection protection (desktop/guard.py), switched in Settings > General
    "kalibridge_dir": "",        # a KaliBridge set up outside RioFlow, which RioFlow uses (desktop/kalibridge.py)
    "kalibridge_offer": False,   # KaliBridge was ticked in the installer: open its setup once
    "auto_update": True,         # new versions are installed when nobody uses RioFlow (desktop/updates.py)
    "start_with_windows": False, # Windows starts RioFlow, in the background (desktop/startup.py)
    "start_model": False,        # and then the default model is loaded
    "start_kalibridge": False,   # and KaliBridge is turned on
    "remote_control": True,      # the connected phone may show and drive this PC's screen (desktop/remote.py)
    "models": {},                # what the user set for a model: {"provider|model": {"name", "prompt"}}
    "helper_model": {},          # {"provider", "model"} for sub-agents; empty = the chat's own
    "expert_model": {},          # {"provider", "model"} a chat may ask a question (tool ask_model); empty = off
    "share_models": False,       # let other programs on the network use the models of this PC (desktop/share.py)
    "shared_models": [],         # which: ["provider|model"]
    "watch_pc": False,           # tell the user when the PC itself needs them (desktop/pc.py)
    "default_model": {},         # {"provider", "model"} that new chats start with; empty = see default_model()
    "learn": True,               # remember things about the user without being told to (desktop/learn.py)
    "messengers": {},            # connected chat services: {"telegram": {"bot", "owner", "address", "name", "chat"}}; keys in keyring (desktop/messengers.py)
    "quick_ask": False,          # Ctrl+Alt+Space opens RioFlow from anywhere (desktop/quick.py)
    "voice": "F1",               # who reads replies aloud in voice mode (desktop/voice.py)
    "instructions": "",          # custom instructions added to every chat's system prompt
}

_lock = threading.RLock()


def patiently(action):
    """Windows refuses to replace a file while it is being read, and to read it while it is being replaced
    (sidebar, phone, a virus scan): wait a moment and try again."""
    for _ in range(40):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


WELCOME_FILE = HOME / "welcome.json"     # written by the installer: {"user_name": "...", "kalibridge": true}


def load() -> dict:
    data = json.loads(patiently(lambda: SETTINGS_FILE.read_text(encoding="utf-8"))) if SETTINGS_FILE.exists() else {}
    return {**DEFAULTS, **data}


def take_welcome():
    """Apply the name the installer asked for, once, then delete the handoff file."""
    if not WELCOME_FILE.exists():
        return
    try:
        welcome = json.loads(WELCOME_FILE.read_text(encoding="utf-8-sig"))
        if welcome.get("kalibridge") is True:
            update(kalibridge_offer=True)
        name = str(welcome.get("user_name", "")).strip()[:40]
        if name:
            update(user_name=name)
    except (ValueError, OSError, AttributeError):
        pass                                    # a broken file just means the in-app welcome asks instead
    WELCOME_FILE.unlink(missing_ok=True)


def save(settings: dict) -> dict:
    with _lock:
        clean = {k: settings[k] for k in DEFAULTS if k in settings}
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, indent=1), encoding="utf-8")
        patiently(lambda: tmp.replace(SETTINGS_FILE))
    return clean


def update(**changes) -> dict:
    with _lock:                              # two changes at once must not undo each other
        s = load()
        s.update(changes)
        return save(s)


# ------------------------------------------------------------------ providers and keys
_RIO = {"id": RIO_PROVIDER_ID, "label": "Rio 9B", "kind": "openai", "local": True, "models": ["rio"]}


def has_rio() -> bool:
    """Whether this PC has Rio 9B, from an older version, a file of the user's or a server they run."""
    s = load()
    return bool(ATTACH or s["rio_server_url"] or RIO_FILE.exists() or s["rio_model_path"] and Path(s["rio_model_path"]).is_file())


def providers() -> list[dict]:
    """What runs in RioFlow's own engine first, then the user's providers."""
    mine = _downloads_provider()
    return ([_RIO] if has_rio() else []) + ([mine] if mine["models"] else []) + load()["providers"]


def downloads() -> list[dict]:
    try:
        return json.loads(patiently(lambda: DOWNLOADS_FILE.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        return []


def save_downloads(items: list[dict]):
    tmp = DOWNLOADS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1), encoding="utf-8")
    patiently(lambda: tmp.replace(DOWNLOADS_FILE))


def _downloads_provider() -> dict:
    return {"id": DOWNLOADS_ID, "label": "Downloaded", "kind": "openai", "local": True,
            "models": [i["id"] for i in downloads() if i["state"] == "ready"]}


def get_provider(pid: str) -> dict:
    if pid == DOWNLOADS_ID:
        return _downloads_provider()         # also when the last one was deleted: its chats still open
    if pid == RIO_PROVIDER_ID:
        return dict(_RIO)                    # the same for chats with Rio 9B
    for p in providers():
        if p["id"] == pid:
            return p
    raise KeyError(f"unknown provider {pid}")


def model_prefs(provider: str, model: str) -> dict:
    """The name and system prompt the user gave this model, if any."""
    return load()["models"].get(f"{provider}|{model}", {})


def default_model() -> dict:
    """The model new chats start with: the user's choice, also while it is still downloading, else one that is there.
    "model" is "" when there is none yet."""
    s = load()
    d = s["default_model"]
    if d and (any(i["id"] == d["model"] for i in downloads()) if d["provider"] == DOWNLOADS_ID else any(p["id"] == d["provider"] for p in providers())):
        return d
    here = local_default()
    only = next((p for p in s["providers"] if len(p["models"]) == 1), None)      # of a long list the user has to pick one
    return {"provider": only["id"], "model": only["models"][0]} if only and not here["model"] else here


def local_default() -> dict:
    if has_rio():
        return {"provider": RIO_PROVIDER_ID, "model": "rio"}
    return {"provider": DOWNLOADS_ID, "model": next((i["id"] for i in downloads()), "")}


def set_model(provider: str, model: str, name: str | None = None, prompt: str | None = None, default: bool = False):
    get_provider(provider)                   # KeyError when there is no such provider
    with _lock:
        s = load()
        prefs = dict(s["models"].get(f"{provider}|{model}", {}))
        for key, value in (("name", name), ("prompt", prompt)):
            if value is not None:
                prefs[key] = value.strip()
        prefs = {k: v for k, v in prefs.items() if v}
        s["models"] = {k: v for k, v in s["models"].items() if k != f"{provider}|{model}"}
        if prefs:
            s["models"][f"{provider}|{model}"] = prefs
        if default:
            s["default_model"] = {"provider": provider, "model": model}
        save(s)


def add_provider(preset: str, base_url: str = "", api_key: str = "", label: str = "", models=None) -> dict:
    if preset not in PRESETS:
        raise ValueError(f"unknown provider type {preset}")
    p = PRESETS[preset]
    prov = {"id": f"{preset}-{uuid.uuid4().hex[:6]}", "preset": preset, "label": label or p["label"],
            "kind": p["kind"], "base_url": (base_url or p["base_url"]).rstrip("/"), "models": list(models or [])}
    if not prov["base_url"]:
        raise ValueError("this provider needs a base URL")
    if api_key:
        keyring.set_password(KEYRING_SERVICE, prov["id"], api_key)
    s = load()
    s["providers"].append(prov)
    save(s)
    return prov


def edit_provider(pid: str, **changes) -> dict:
    s = load()
    for prov in s["providers"]:
        if prov["id"] == pid:
            if "api_key" in changes and changes["api_key"]:
                keyring.set_password(KEYRING_SERVICE, pid, changes["api_key"])
            for k in ("label", "base_url", "models", "launch"):
                if k in changes and changes[k] is not None:
                    prov[k] = changes[k].rstrip("/") if k == "base_url" else changes[k]
            save(s)
            return prov
    raise KeyError(pid)


def remove_provider(pid: str):
    s = load()
    s["providers"] = [p for p in s["providers"] if p["id"] != pid]
    save(s)
    try:
        keyring.delete_password(KEYRING_SERVICE, pid)
    except keyring.errors.PasswordDeleteError:
        pass


def secret(name: str) -> str:
    """Something kept with keep_secret, or ""."""
    parts, i = [], 0
    while part := keyring.get_password(KEYRING_SERVICE, f"{name}#{i}"):
        parts.append(part)
        i += 1
    return "".join(parts)


def keep_secret(name: str, value: str):
    """Keep a secret in Windows Credential Manager; "" deletes it. An entry there holds about 1,200 characters and
    sign-in tokens can be longer, so it is kept in parts."""
    parts = [value[i:i + 1200] for i in range(0, len(value), 1200)]
    for i, part in enumerate(parts):
        keyring.set_password(KEYRING_SERVICE, f"{name}#{i}", part)
    i = len(parts)
    while keyring.get_password(KEYRING_SERVICE, f"{name}#{i}") is not None:
        keyring.delete_password(KEYRING_SERVICE, f"{name}#{i}")
        i += 1


def api_key(pid: str) -> str:
    return keyring.get_password(KEYRING_SERVICE, pid) or ""


def public_provider(p: dict) -> dict:
    """What the UI may see: never the key, only whether one is stored."""
    return {**p, "has_key": bool(p.get("local") or api_key(p["id"]))}
