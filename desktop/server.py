"""RioFlow's local API, served to the app window on 127.0.0.1.

Every /api request must carry the session token (X-Rio-Token header, or ?t= for <img> streams), so other
programs and web pages on this PC cannot drive RioFlow, run commands or read chats through this port.
"""
from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from desktop import (api_automations, api_chats, api_knowledge, api_laptops, api_more, api_panes, api_plans, api_settings, automations, chats, config, devices, engine, identity, knowledge, laptops, learn, library, local_server, mail,
                     memory, other_apps, own_tools, people, phone, pictures, plans, skills, study, surveillance, tasks)
from desktop.kalibridge import KALI
from desktop.mcp import ACCOUNTS, HUB
from desktop.remote import REMOTE
from desktop.runtime import RUNTIME
from desktop.skywave import SKY, STOP_HOTKEY

TOKEN = secrets.token_urlsafe(24)
WEB = Path(__file__).parent / "web"
app = FastAPI(title="RioFlow", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    host = (request.headers.get("host") or "").split(":")[0]
    if request.url.scheme != "https" and host not in ("127.0.0.1", "localhost"):    # DNS-rebinding guard; https is the phone
        return JSONResponse({"error": "forbidden"}, 403)
    path = request.scope["path"]                            # what the routes are matched with
    if path.startswith("/api/") and path not in ("/api/pair", "/api/sign-in"):      # where a new device signs in
        sent = (request.headers.get("x-rio-token") or request.query_params.get("t") or "").encode()
        device = None
        if not any(k and secrets.compare_digest(sent, k.encode()) for k in (TOKEN, phone.key())):
            device = devices.find(sent.decode(errors="replace"))
            if not device or (device["person"] and not people.exists(device["person"])):
                return JSONResponse({"error": "missing or wrong token"}, 401)
        who = device["person"] if device else ""             # "" is the admin
        request.state.phone = not secrets.compare_digest(sent, TOKEN.encode())
        request.state.who, request.state.device = who, device["id"] if device else ""
        if who and not people.may(request.method, path):
            return JSONResponse({"error": "Only the admin of this RioFlow can do this."}, 403)
        part = path.split("/")                               # everyone sees their own chats only, the admin too
        if len(part) > 3 and part[2] in ("chats", "images", "artifacts") and path != "/api/chats/find":
            owner = await run_in_threadpool(chats.owner, part[3])
            if owner != who and (who or owner):              # an unknown chat: the admin gets the route's own answer
                return JSONResponse({"error": "not found: that chat"}, 404)
    return await call_next(request)


@app.exception_handler(KeyError)
async def not_found(_, exc):
    return JSONResponse({"error": f"not found: {exc}"}, 404)


@app.exception_handler(ValueError)
async def bad_request(_, exc):
    return JSONResponse({"error": str(exc)}, 400)


@app.exception_handler(RuntimeError)
async def conflict(_, exc):
    return JSONResponse({"error": str(exc)}, 409)


def stop_control():
    """Ctrl+Alt+X: nothing but the person at the PC controls it any more."""
    REMOTE.stop()
    engine.stop_skywave()


# =========================================================================== overview
@app.get("/api/state")
def state(request: Request):
    s = config.load()
    if request.state.who:
        return _member_state(request.state.who, s)
    return {"version": config.VERSION, "companion": config.COMPANION, "settings": {**s, "user_name": identity.get("user_name")},
            "name": identity.get("ai_name"), "default_model": config.default_model(),
            "providers": [{**config.public_provider(p), "server": local_server.status(p)} for p in config.providers()],
            "presets": config.PRESETS, "runtime": RUNTIME.status, "mcp": HUB.status(), "tool_apps": other_apps.names(), "kalibridge": KALI.status(),
            "chats": engine.list_chats(),
            "skywave": {"chat": SKY.active_chat, "hotkey": STOP_HOTKEY}, "home": str(Path.home()),
            "mail": [{**a, "label": mail.SERVICES[a["service"]]["label"]} for a in mail.accounts()],
            "accounts": ACCOUNTS, "mail_services": {k: {"label": v["label"], "page": v["page"]} for k, v in mail.SERVICES.items()},
            "learned": learn.last(), "pictures": bool(pictures.key()), "own_tools": own_tools.public(), "skills": [{"name": n, "about": s["about"], "own": skills.DIR in s["file"].parents} for n, s in sorted(skills.every().items())],
            "tasks": [tasks.public(t) for t in tasks.load()], "automations": [automations.public(a) for a in automations.load()], "plans": [plans.public(p) for p in plans.every()], "knowledge": knowledge.stacks(), "memory": len(memory.load()), "phone": bool(phone.key()), "on_phone": request.state.phone,
            "devices": devices.public(), "laptops": laptops.public(), "device": request.state.device, "addresses": phone.addresses() if phone.key() or devices.public() else {}, "remote": REMOTE.by if REMOTE.on else "", "efforts": list(chats.EFFORTS),
            "people": people.public(), "me": {"admin": True}, "library": library.public(), "study": study.every(), "watch": surveillance.public()}


def _member_state(who: str, s: dict) -> dict:
    """The same shape for someone who isn't the admin, with nothing of the admin's in it."""
    mine, own = people.prefs(who), people.get(who)
    return {"version": config.VERSION, "companion": config.COMPANION, "name": identity.get("ai_name"), "default_model": people.default_model(who),
            "settings": {"user_name": own["name"], "introduction": "done", "default_cwd": "", "instructions": "",
                         "permission_mode": "ask", "remote_control": False, "kalibridge_offer": False, "helper_model": {},
                         "models": {k: {"name": v["name"]} for k, v in s["models"].items() if v.get("name")},
                         **mine, "voice": mine["voice"] or s["voice"]},
            "providers": [{**{k: p[k] for k in ("id", "label", "kind", "models")}, "local": bool(p.get("local")), "has_key": True, "server": local_server.status(p)}
                          for p in people.providers(who)],
            "runtime": {k: RUNTIME.status.get(k) for k in ("state", "message", "progress", "model")},
            "chats": [{**c, "cwd": ""} for c in engine.list_chats(who)], "memory": len(memory.load(who)), "learned": learn.last(who),
            "presets": [], "mcp": [], "tool_apps": [], "kalibridge": {}, "skywave": {"chat": None, "hotkey": STOP_HOTKEY}, "home": "", "mail": [], "accounts": {},
            "mail_services": {}, "own_tools": [], "skills": [], "tasks": [], "automations": [], "plans": [], "knowledge": [], "phone": False, "on_phone": True, "devices": [], "laptops": [], "device": "", "addresses": {},
            "remote": "", "efforts": list(chats.EFFORTS), "people": [], "me": {"admin": False, "name": own["name"]},
            "library": library.public(who), "study": [], "watch": {"on": False, "cameras": 0, "away": "", "chat": ""}}


# =========================================================================== the app itself
@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                                          "Content-Security-Policy": "frame-src 'none'"})


for part in (api_automations, api_knowledge, api_chats, api_settings, api_panes, api_plans, api_more, api_laptops):
    app.include_router(part.routes)
app.mount("/", StaticFiles(directory=WEB), name="web")
