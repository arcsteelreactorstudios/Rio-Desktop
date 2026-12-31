"""The API of what the user sets up: RioFlow's own model, the phone, settings, model providers, memory, MCP servers."""
from __future__ import annotations

import asyncio
import threading
import time
import webbrowser
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel

from desktop import catalogue, chats, config, devices, engine, identity, local_server, mail, meeting, memory, notices, own_tools, people, phone, pictures, providers, quick, share, skills, smart_home, startup, tasks, updates, voice
from desktop.kalibridge import KALI
from desktop.mcp import HUB
from desktop.remote import REMOTE
from desktop.runtime import RUNTIME

routes = APIRouter()


# =========================================================================== RioFlow's own model and the phone
@routes.get("/api/runtime")
def runtime_status():
    return RUNTIME.status


class ModelFile(BaseModel):
    path: str


@routes.post("/api/runtime/model")
def runtime_model(body: ModelFile):
    """Use a RioFlow GGUF the user already has instead of downloading it."""
    p = Path(body.path)
    if p.suffix.lower() != ".gguf" or not p.is_file():
        raise HTTPException(400, "pick a .gguf model file")
    config.update(rio_model_path=str(p))
    RUNTIME.restart()
    return RUNTIME.status


@routes.post("/api/runtime/retry")
def runtime_retry(request: Request):
    if request.state.who:                                      # someone else may be using it: only when it has failed
        if RUNTIME.status["state"] == "error":
            RUNTIME.restart()
        return {"state": RUNTIME.status["state"]}
    RUNTIME.restart()
    return RUNTIME.status


@routes.post("/api/phone/connect")
def phone_connect(body: dict = Body(default={})):
    """person: whose phone it is; without one it becomes the admin's."""
    who = str(body.get("person") or "")
    if who:
        people.get(who)
    return phone.connect(who)


@routes.post("/api/phone/disconnect")
def phone_disconnect():
    return phone.disconnect()


# =========================================================================== other computers, in their browser
@routes.post("/api/pair")
def device_pair(body: dict = Body(...)):
    """This and signing in are the only requests that need no key. It brings the code shown on the PC."""
    return {"key": devices.pair(str(body.get("code", "")), str(body.get("name", "")))}


@routes.post("/api/sign-in")
def person_sign_in(body: dict = Body(...)):
    who = people.sign_in(body.get("person", ""), body.get("password"))
    return {"key": devices.add(str(body.get("name", "")), who)}


# =========================================================================== the people who use this RioFlow
@routes.post("/api/people")
def person_add(body: dict = Body(...)):
    person = people.add(body.get("name", ""), body.get("password"), body.get("online"))
    if not phone.serve():
        raise RuntimeError("The account is made, but another RioFlow on this PC is already serving other devices.")
    return person


@routes.get("/api/people/address")
def person_address():
    """Where the others open RioFlow."""
    return {"port": phone.PHONE_PORT, **phone.addresses()}


@routes.patch("/api/people/{who}")
def person_change(who: str, body: dict = Body(...)):
    people.change(who, body.get("password"), body.get("online"))
    if body.get("password") is not None:
        devices.sign_out(who)                                # the old password may be known to someone
    return {"ok": True}


@routes.delete("/api/people/{who}")
def person_remove(who: str):
    """The account with its devices, chats and memory."""
    people.get(who)
    devices.sign_out(who)
    for c in chats.list_saved(who):
        engine.delete_chat(c["id"])
    people.remove(who)
    return {"ok": True}


@routes.post("/api/me/password")
def my_password(request: Request, body: dict = Body(...)):
    if not request.state.who:
        raise ValueError("The admin has no password: this PC is theirs.")
    people.own_password(request.state.who, body.get("old"), body.get("new"))
    devices.sign_out(request.state.who, keep=request.state.device)
    return {"ok": True}


@routes.post("/api/me/out")
def sign_out(request: Request):
    if not request.state.device:
        raise ValueError("This device isn't signed in with a name or a code.")
    devices.remove(request.state.device)
    return {"ok": True}


@routes.post("/api/devices/code")
def device_code(request: Request):
    if request.state.phone:
        raise ValueError("Make the code in RioFlow on the PC itself.")
    if not phone.serve():
        raise RuntimeError("Another RioFlow on this PC is already serving other devices.")
    return {"code": devices.offer(), "minutes": devices.VALID // 60, "port": phone.PHONE_PORT, "check": phone.safety_code(), **phone.addresses()}


@routes.delete("/api/devices/{did}")
def device_remove(did: str):
    devices.remove(did)
    return {"ok": True}


# =========================================================================== the models for other programs
@routes.get("/api/share")
def share_status():
    return share.status()


@routes.post("/api/share")
def share_change(body: dict = Body(...)):
    shared = body.get("models")
    if shared is not None and not (isinstance(shared, list) and all(isinstance(s, str) for s in shared)):
        raise ValueError("models has to be a list")
    return share.change(body.get("on") if isinstance(body.get("on"), bool) else None, shared, body.get("new_key") is True)


# =========================================================================== voice mode
@routes.get("/api/voice")
def voice_status():
    return voice.status()


@routes.post("/api/voice/download")
def voice_download():
    voice.download()
    return voice.status()


@routes.post("/api/voice/warm")
def voice_warm():
    voice.warm_up()
    return {"ok": True}


@routes.post("/api/voice/say")
def voice_say(body: dict = Body(...)):
    return Response(voice.speak(str(body.get("text", "")), str(body.get("voice", ""))), media_type="audio/wav")


@routes.post("/api/voice/hear")
async def voice_hear(request: Request):
    sound = bytearray()
    async for part in request.stream():
        sound += part
        if len(sound) > voice.LONGEST:
            raise ValueError("That is too long for one message")
    return {"text": await asyncio.to_thread(voice.hear, bytes(sound))}


# =========================================================================== pictures and the smart home
@routes.post("/api/pictures/key")
def pictures_key(body: dict = Body(...)):
    pictures.set_key(str(body.get("key", "")))
    return {"ok": True}


@routes.get("/api/smart")
def smart_devices():
    return smart_home.public()


@routes.post("/api/smart/scan")
def smart_scan(body: dict = Body(default={})):
    return smart_home.look_at(str(body["address"])) if body.get("address") else smart_home.scan()


@routes.post("/api/smart/{did}")
def smart_connect(did: str, body: dict = Body(default={})):
    return smart_home.connect(did, str(body.get("token", "")))


@routes.delete("/api/smart/{did}")
def smart_forget(did: str):
    return smart_home.forget(did)


# =========================================================================== settings
@routes.get("/api/settings")
def get_settings():
    return config.load()


@routes.patch("/api/settings")
def patch_settings(request: Request, changes: dict = Body(...)):
    if who := request.state.who:
        if changes.get("effort", "medium") not in chats.EFFORTS or changes.get("voice", "F1") not in voice.NAMES or not isinstance(changes.get("learn", True), bool):
            raise ValueError("That isn't one of the choices")
        people.set_prefs(who, changes)
        return people.prefs(who)
    allowed = {"permission_mode", "always_allow", "default_cwd", "use_claude_desktop_mcp", "rio_server_url",
               "rio_context", "user_name", "instructions", "effort", "rio_device",
               "injection_guard", "kalibridge_offer", "remote_control", "start_with_windows", "start_model",
               "start_kalibridge", "auto_update", "learn", "helper_model", "expert_model", "watch_pc", "voice", "quick_ask"}
    bad = set(changes) - allowed
    if bad:
        raise ValueError(f"unknown settings: {sorted(bad)}")
    if changes.get("permission_mode") not in (None, "ask", "auto"):
        raise ValueError("permission_mode must be ask or auto")
    if changes.get("voice", "F1") not in voice.NAMES:
        raise ValueError("There is no such voice")
    if changes.get("rio_device") not in (None, "auto", "gpu", "cpu"):
        raise ValueError("rio_device must be auto, gpu or cpu")
    for k in ("injection_guard", "remote_control", "start_with_windows", "start_model", "start_kalibridge", "auto_update", "learn", "watch_pc", "quick_ask",
              "use_claude_desktop_mcp"):
        if not isinstance(changes.get(k, False), bool):
            raise ValueError(f"{k} must be true or false")
    for which in ("helper_model", "expert_model"):
        if not (pick := changes.get(which)):
            continue
        if not isinstance(pick, dict) or set(pick) != {"provider", "model"} or not all(isinstance(v, str) and v for v in pick.values()):
            raise ValueError(f"{which} must name a provider and a model")
        p = config.get_provider(pick["provider"])
        if p["id"] in config.IN_RIO or local_server.is_local(p["base_url"]):
            raise ValueError("Only the chat's own model or an online one can be used here. Two models on this PC at once don't fit.")
    if "quick_ask" in changes:
        quick.switch(changes["quick_ask"])
    if "remote_control" in changes:
        if request.state.phone:
            raise ValueError("Remote control can only be switched on or off on the PC.")
        if not changes["remote_control"]:
            REMOTE.stop()
    if "start_with_windows" in changes:
        startup.with_windows(changes["start_with_windows"])
    before = config.load()
    if "permission_mode" in changes:                           # the plain switch: no exceptions left behind
        changes["always_ask"] = [a for a in before["always_ask"] if a != "commands"]
    if "user_name" in changes:
        identity.put("user_name", str(changes.pop("user_name"))[:40])
    after = config.update(**changes)
    if before["use_claude_desktop_mcp"] != after["use_claude_desktop_mcp"]:
        HUB.start_all()
    if any(before[k] != after[k] for k in ("rio_server_url", "rio_context", "rio_device")) \
            and RUNTIME.status["state"] != "idle":            # not loaded: the next start uses the new settings
        runtime_retry()
    return after


# =========================================================================== updates
@routes.get("/api/updates")
def update_status():
    return updates.public()


@routes.post("/api/updates/check")
def update_check():
    threading.Thread(target=updates.check, daemon=True, name="update-check").start()
    return {"ok": True}


@routes.post("/api/updates/install")
def update_install():
    updates.install()
    return updates.public()


# =========================================================================== providers (BYOK)
@routes.get("/api/providers")
def list_providers():
    return [config.public_provider(p) for p in config.providers()]


@routes.post("/api/providers")
def add_provider(body: dict = Body(...)):
    p = config.add_provider(body.get("preset", ""), body.get("base_url", ""), body.get("api_key", ""),
                            body.get("label", ""), body.get("models"))
    if not p["models"]:
        try:
            config.edit_provider(p["id"], models=providers.list_models(p)[:200])
        except Exception as exc:                                          # keep it; the user can type models
            return {**config.public_provider(config.get_provider(p["id"])), "warning": f"could not list models: {exc}"}
    return config.public_provider(config.get_provider(p["id"]))


@routes.patch("/api/providers/{pid}")
def edit_provider(pid: str, request: Request, body: dict = Body(...)):
    if pid in config.IN_RIO:
        raise ValueError("This one is built in")
    if "launch" in body:
        if request.state.phone:                                # it runs on the PC: the phone may only press the button
            raise ValueError("What the Launch button runs can only be changed on the PC.")
        if not isinstance(body["launch"], str) or len(body["launch"]) > 4000:
            raise ValueError("Type a file or a command.")
        body["launch"] = body["launch"].strip()
    return config.public_provider(config.edit_provider(pid, **body))


@routes.delete("/api/providers/{pid}")
def delete_provider(pid: str):
    if pid in config.IN_RIO:
        raise ValueError("This one is built in and always available")
    config.remove_provider(pid)
    return {"ok": True}


@routes.patch("/api/models")
def edit_model(body: dict = Body(...)):
    """A model's own name and system prompt, and whether new chats start with it."""
    provider, model, name, prompt = (body.get(k) for k in ("provider", "model", "name", "prompt"))
    if not isinstance(provider, str) or not isinstance(model, str) or not model:
        raise ValueError("Choose a model first.")
    if not isinstance(name, (str, type(None))) or len(name or "") > 60:
        raise ValueError("The name can be up to 60 characters.")
    if not isinstance(prompt, (str, type(None))) or len(prompt or "") > 40000:
        raise ValueError("The system prompt can be up to 40,000 characters.")
    config.set_model(provider, model, name, prompt, body.get("default") is True)
    return {"ok": True}


@routes.post("/api/providers/{pid}/refresh")
def refresh_models(pid: str):
    p = config.get_provider(pid)
    models = providers.list_models(p)[:200]
    if pid != config.RIO_PROVIDER_ID:
        config.edit_provider(pid, models=models)
    return {"models": models}


@routes.post("/api/providers/{pid}/launch")
def launch_server(pid: str):
    p = config.get_provider(pid)
    if p.get("launch") and local_server.is_local(p["base_url"]):
        RUNTIME.unload()                                       # two models at once can crash the graphics card
    local_server.launch(p)
    return local_server.status(p)


@routes.get("/api/providers/{pid}/context")
def get_context(pid: str, model: str = ""):
    return providers.context_limits(config.get_provider(pid), model)


@routes.post("/api/providers/{pid}/context")
def set_context(pid: str, body: dict = Body(...)):
    if any(not run.done for run in engine.RUNS.values()):
        raise ValueError("RioFlow is working on a reply. Wait for it to finish or stop it, then change the size.")
    return providers.set_context(config.get_provider(pid), body.get("size"), str(body.get("model") or ""))


# =========================================================================== the model catalogue
@routes.get("/api/catalogue")
def find_models(q: str = "", everyone: bool = False):
    return {"models": catalogue.search(q, everyone)}


@routes.get("/api/catalogue/suggested")
def suggested_models():
    return {"models": catalogue.suggested(), "pc": catalogue.pc()}


@routes.get("/api/catalogue/mine")
def my_models():
    return catalogue.mine()


@routes.post("/api/catalogue")
def get_model(body: dict = Body(...)):
    return catalogue.get(str(body.get("repo") or ""), str(body.get("file") or ""))


@routes.post("/api/catalogue/{mid}/pause")
def pause_model(mid: str):
    catalogue.pause(mid)
    return {"ok": True}


@routes.post("/api/catalogue/{mid}/resume")
def resume_model(mid: str):
    catalogue.resume(mid)
    return {"ok": True}


@routes.delete("/api/catalogue/{mid}")
def remove_model(mid: str):
    if RUNTIME.model == mid:
        RUNTIME.unload()                                       # its file is open while it is loaded
    catalogue.remove(mid)
    return {"ok": True}


# =========================================================================== who the assistant is, and the first meeting
@routes.get("/api/identity")
def get_identity():
    return meeting.state()


@routes.post("/api/identity/answer")
def answer_identity(body: dict = Body(...)):
    return meeting.answer(body.get("step", ""), body.get("answer"))


@routes.post("/api/identity/introduction")
def move_introduction(body: dict = Body(...)):
    return meeting.go(body.get("at"))


@routes.patch("/api/identity")
def edit_identity(files: dict[str, str] = Body(...)):
    for name, text in files.items():
        identity.write(name, text)
    return meeting.state()


# =========================================================================== memory
@routes.get("/api/memory")
def get_memory(request: Request):
    return memory.load(request.state.who)


@routes.post("/api/memory")
def add_memory(request: Request, body: dict = Body(...)):
    return memory.add(body.get("text", ""), request.state.who)


@routes.delete("/api/memory/{fid}")
def delete_memory(request: Request, fid: str):
    if not memory.remove(fid, request.state.who):
        raise KeyError(fid)
    return {"ok": True}


# =========================================================================== MCP servers
@routes.get("/api/mcp")
def mcp_list():
    return HUB.status()


@routes.post("/api/mcp")
def mcp_add(body: dict = Body(...)):
    return HUB.add(body.get("name", ""), body.get("command", ""), body.get("args") or [], body.get("env") or {},
                   body.get("cwd") or "", body.get("url") or "")


@routes.delete("/api/mcp/{name}")
def mcp_remove(name: str):
    return HUB.remove(name)


@routes.post("/api/kalibridge/{action}")
def kalibridge(action: str, body: dict = Body(default={})):
    if action == "start":
        KALI.start(body.get("size", ""))
    elif action in ("stop", "cancel"):
        getattr(KALI, action)()
    elif action == "dashboard":
        KALI.open_dashboard()
    else:
        raise KeyError(action)
    return KALI.status()


@routes.post("/api/mcp/{name}/switch")
def mcp_switch(name: str, body: dict = Body(...)):
    HUB.switch(name, body.get("on") is True)
    return {"ok": True}


@routes.post("/api/mcp/{name}/signin")
def mcp_sign_in(name: str, request: Request):
    if request.state.phone:                                    # the page opens in the PC's browser
        raise ValueError("Sign in on the PC: the service's page opens in its browser.")
    HUB.connect(name)
    return {"ok": True}


@routes.post("/api/mcp/{name}/cancel")
def mcp_cancel(name: str):
    HUB.cancel(name)
    return {"ok": True}


# ---------------------------------------------------------------- the tools RioFlow made (programs: only the PC writes or tries them)
def _tool_from(request: Request, body: dict) -> dict:
    if request.state.phone:
        raise ValueError("Tools can only be added or changed on the PC.")
    return own_tools.checked(*(body.get(k) for k in ("name", "about", "code", "language", "arguments", "keys")))


@routes.post("/api/tools")
def tool_save(request: Request, body: dict = Body(...)):
    tool, was = _tool_from(request, body), body.get("was", "")
    if tool["name"] != was and tool["name"] in own_tools.every():
        raise ValueError(f"There is already a tool named {tool['name']}.")
    own_tools.save(tool)
    if was and was != tool["name"]:
        own_tools.delete(was)
    return {"name": tool["name"]}


@routes.post("/api/tools/try")
def tool_try(request: Request, body: dict = Body(...)):
    given = body.get("try_with")
    return own_tools.attempt(_tool_from(request, body), given if isinstance(given, dict) else {}, config.load()["default_cwd"])


@routes.post("/api/tools/key")
def tool_key(request: Request, body: dict = Body(...)):
    if request.state.phone:
        raise ValueError("Keys can only be entered on the PC.")
    own_tools.set_key(str(body["key"]), str(body["value"]))
    return {"ok": True}


@routes.get("/api/tools/{name}")
def tool_get(name: str):
    return own_tools.get(name)


@routes.delete("/api/tools/{name}")
def tool_delete(name: str):
    own_tools.delete(name)
    return {"ok": True}


@routes.delete("/api/skills/{name}")
def skill_delete(name: str):
    skills.delete(name)
    return {"ok": True}


@routes.get("/api/notices")
async def notices_wait(request: Request, after: int = 0, wait: int = 0):
    """What came after this one. The phone keeps the request open, so a message reaches it at once. after=0: only where to start."""
    if after <= 0:
        return {"last": notices.latest(), "items": []}
    until = time.monotonic() + min(max(wait, 0), 55)
    while not (items := notices.since(after, request.state.who)) and time.monotonic() < until:
        await asyncio.sleep(0.5)
    return {"last": items[-1]["id"] if items else after, "items": items}


# ===================================================================== planned tasks
@routes.post("/api/tasks")
def task_add(body: dict = Body(...)):
    return tasks.put(body)


@routes.put("/api/tasks/{tid}")
def task_change(tid: str, body: dict = Body(...)):
    return tasks.put(body, tid)


@routes.post("/api/tasks/{tid}/run")
def task_run(tid: str):
    return {"chat": tasks.run(tid)}


@routes.post("/api/tasks/{tid}/switch")
def task_switch(tid: str, body: dict = Body(...)):
    return tasks.switch(tid, body.get("on") is True)


@routes.delete("/api/tasks/{tid}")
def task_delete(tid: str):
    tasks.delete(tid)
    return {"ok": True}


@routes.post("/api/mail")
def mail_connect(body: dict = Body(...)):
    return mail.connect(str(body.get("service", "")), str(body.get("address", "")), str(body.get("password", "")))


@routes.post("/api/mail/page")
def mail_page(request: Request, body: dict = Body(...)):
    """Open the page where this service makes app passwords, in the user's own browser."""
    if request.state.phone:
        raise ValueError("Open this on the PC.")
    webbrowser.open(mail.SERVICES[body.get("service", "")]["page"])
    return {"ok": True}


@routes.delete("/api/mail/{address}")
def mail_disconnect(address: str):
    mail.disconnect(address)
    return {"ok": True}


@routes.post("/api/mcp/{name}/restart")
def mcp_restart(name: str):
    return HUB.restart(name)
