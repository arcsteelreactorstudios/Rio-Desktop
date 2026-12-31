"""The API of the chats: list, open, send, follow, approve."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, StreamingResponse

from desktop import artifacts, automations, chats, config, engine, laptops, library, people, prompts, shown, transfer, undo
from desktop.skywave import SKY

routes = APIRouter()
TOOL_TEXT = 6001                                               # the screen shows 6000 characters of a tool's result


@routes.get("/api/chats")
def all_chats(request: Request):
    who = request.state.who
    return [{**c, "cwd": ""} if who else c for c in engine.list_chats(who)]


@routes.get("/api/agents")
def agents():
    return {"now": time.time(), "agents": engine.overview()}


@routes.get("/api/chats/find")
def find_text(request: Request, q: str = ""):
    return chats.find(q, who=request.state.who)


@routes.post("/api/chats")
def create_chat(request: Request, body: dict = Body(default={})):
    who, more = request.state.who, {"temporary": body.get("temporary") is True}
    if body.get("assistant"):
        more["assistant"] = library.for_chat(str(body["assistant"]), who)
        if pick := more["assistant"].pop("pick"):
            body = {**pick, **body}
    if who:                                                  # talk only, in a folder that is never used
        pick = body if body.get("provider") else people.default_model(who)
        people.check_model(who, pick["provider"])
        chat = chats.new_chat(str(people.folder(who)), pick["provider"], pick.get("model"), body.get("effort") or people.prefs(who)["effort"], "chat", who, **more)
        return {**chat, "cwd": ""}
    place = laptops.move({}, str(body.get("computer") or ""), body.get("cwd") or "")
    return chats.new_chat(place["cwd"], body.get("provider"), body.get("model"), body.get("effort"), "code", computer=place["computer"], **more)


@routes.post("/api/chats/{cid}/branch")
def branch(request: Request, cid: str, body: dict = Body(default={})):
    """A copy up to one message. again: that message is answered anew there, by the model in the body if it names one."""
    ts, again = body.get("ts"), body.get("again") is True
    if ts is not None and not isinstance(ts, (int, float)):
        raise ValueError("ts must be the time of a message")
    if body.get("provider"):
        config.get_provider(body["provider"])
        people.check_model(request.state.who, body["provider"])
    chat = chats.branch(cid, ts, again)
    if body.get("provider"):
        chat = engine.change_chat(chat["id"], {"provider": body["provider"], "model": str(body.get("model") or "")})
    if again:
        engine.start_run(chat["id"])
    return {"id": chat["id"]}


@routes.get("/api/chats/{cid}/export")
def export(cid: str, kind: str = "md"):
    return transfer.export(cid, kind)


@routes.post("/api/chats/{cid}/export")
def export_file(cid: str, body: dict = Body(...)):
    return {"name": transfer.export_file(cid, str(body.get("kind") or "md")).name}


@routes.get("/api/chats/{cid}")
def get_chat(request: Request, cid: str, last: int = 0):
    """last: send about this many of the newest messages (0: all), from the start of one of the user's."""
    chat = chats.load_chat(cid)
    run = engine.RUNS.get(cid)
    chat["elsewhere"] = engine.busy_elsewhere(chat)
    chat["unanswered"] = chats.unanswered(chat) and not chat["elsewhere"]
    chat["skywave"] = SKY.is_on(cid)
    chat["queued"] = engine.queued(cid)
    chat.pop("known", None)
    chat["outputs"], chat["undo"] = chats.outputs(chat), {} if chat.get("computer") else undo.steps(cid)
    chat["shells"] = engine.shells(cid)
    messages = chat["messages"]
    base = run.base if run else 0
    end = base if engine.is_active(cid) else len(messages)     # a running reply's part comes through its events
    cut = max(0, end - last) if last > 0 else 0
    while cut and messages[cut]["role"] != "user":
        cut -= 1
    if not request.state.who:
        for reply, turn in list(shown.turns(messages[cut:end])):
            reply["files"] = shown.in_reply(chat, turn)      # of this answer only: never saved
    chat["messages"] = [{**m, "content": m["content"][:TOOL_TEXT]} if m["role"] == "tool" else m for m in messages[cut:]]
    chat["run"] = {"active": engine.is_active(cid), "base": max(0, base - cut),
                   "said": engine.said(cid)}
    chat["earlier"] = cut
    if request.state.who:
        chat["cwd"] = ""                                     # where RioFlow keeps its files is the admin's business
    return chat


@routes.get("/api/chats/{cid}/version")
def chat_version(cid: str):
    """Changes whenever the chat is saved, so a second screen (phone and PC) can follow along."""
    run = engine.RUNS.get(cid)
    return {"saved": chats.saved_at(cid), "active": bool(run and not run.done)}


@routes.get("/api/chats/{cid}/details")
def chat_details(cid: str):
    """The side panel's live parts, without the whole conversation."""
    chat = chats.load_chat(cid)
    run = engine.RUNS.get(cid)
    return {"outputs": chats.outputs(chat), "undo": undo.steps(cid), "shells": engine.shells(cid), "todos": chat.get("todos", []),
            "effort": chats.effort_of(chat), "active": bool(run and not run.done)}


@routes.get("/api/chats/{cid}/context")
def chat_context(cid: str):
    return engine.context_of(chats.load_chat(cid))


@routes.post("/api/chats/{cid}/open")
def open_output(cid: str, body: dict = Body(...)):
    """Open (or show in Explorer) a file RioFlow made in this chat. Only those files: not any path."""
    path = body.get("path", "")
    if path not in chats.outputs(chats.load_chat(cid)):
        raise KeyError(path)
    if body.get("reveal") or not Path(path).exists():
        target = path if Path(path).exists() else str(Path(path).parent)
        subprocess.Popen(["explorer", "/select,", target] if Path(target).is_file() else ["explorer", target])
    else:
        os.startfile(path)                                     # noqa: S606  the user's own file, by their click
    return {"ok": True}


@routes.get("/api/chats/{cid}/files/{key}")
def shown_file(cid: str, key: str):
    """A picture, video or audio file that a reply names. Never a page or drawing: those would run as part of RioFlow."""
    path = shown.file(cid, key)
    kind = shown.MEDIA.get(path.suffix.lower())
    if not kind:
        raise KeyError(key)
    return FileResponse(path, media_type=kind, headers={"X-Content-Type-Options": "nosniff"})


@routes.get("/api/chats/{cid}/files/{key}/look")
def shown_text(cid: str, key: str, start: int = 0):
    return shown.look(shown.file(cid, key), start)


@routes.post("/api/chats/{cid}/files/{key}/open")
def open_shown(cid: str, key: str, body: dict = Body(...)):
    """On this PC: with its program, or in its folder. A program or script is only shown in its folder."""
    path = shown.file(cid, key)
    kind = shown.MEDIA.get(path.suffix.lower(), "").split("/")[0] or shown.DRAWN.get(path.suffix.lower())
    if body.get("reveal") or kind not in shown.OPENS:
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        os.startfile(path)                                     # noqa: S606  the user's own file, by their click
    return {"ok": True}


@routes.post("/api/chats/{cid}/undo")
def undo_change(cid: str, body: dict = Body(...)):
    if engine.is_active(cid):
        raise RuntimeError("RioFlow is working in this chat. Stop it first.")
    return undo.back(cid, str(body.get("path", "")), body.get("anyway") is True)


@routes.get("/api/chats/{cid}/rewind")
def rewind_look(cid: str, ts: float):
    return engine.before_rewind(cid, ts)


@routes.post("/api/chats/{cid}/rewind")
def rewind(cid: str, body: dict = Body(...)):
    if not isinstance(body.get("ts"), (int, float)):
        raise ValueError("ts must be the time of a message")
    return engine.rewind(cid, body["ts"], str(body.get("what", "")))


@routes.get("/api/notes")
def get_notes(cwd: str):
    file, text = prompts.project_notes(cwd)
    return {"file": file or prompts.NOTES[0], "text": text}


@routes.put("/api/notes")
def put_notes(body: dict = Body(...)):
    """The notes about a project, in its own folder."""
    folder, text = Path(str(body.get("cwd", ""))), str(body.get("text", ""))
    if not folder.is_dir():
        raise ValueError(f"folder does not exist: {folder}")
    if len(text) > 12000:
        raise ValueError("Project notes can be up to 12,000 characters.")
    file = prompts.project_notes(str(folder))[0] or prompts.NOTES[0]
    (folder / file).write_text(text.strip() + "\n", encoding="utf-8")
    return {"file": file}


@routes.post("/api/chats/{cid}/shells/{sid}/stop")
def stop_shell(cid: str, sid: str):
    sh = engine.SHELLS.get(cid, {}).pop(sid, None)
    if not sh:
        raise KeyError(sid)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(sh["proc"].pid)], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return {"ok": True}


@routes.patch("/api/chats/{cid}")
def patch_chat(request: Request, cid: str, body: dict = Body(...)):
    chat = chats.load_chat(cid)
    if who := request.state.who:
        body = {k: v for k, v in body.items() if k not in ("cwd", "computer")}
        if "provider" in body:
            people.check_model(who, body["provider"])
    if "provider" in body:
        config.get_provider(body["provider"])
    if "computer" in body or body.get("cwd"):
        far = str(body.get("computer", chat.get("computer")) or "")
        if far != chat.get("computer", "") and engine.is_active(cid):
            raise RuntimeError("RioFlow is working on this chat. Stop it first, then choose the other computer.")
        body = {**body, **laptops.move(chat, far, body.get("cwd") or "")}
        if far != chat.get("computer", "") and SKY.is_on(cid):
            engine.stop_skywave()
    if body.get("effort") and body["effort"] not in chats.EFFORTS:
        raise ValueError(f"effort must be one of {list(chats.EFFORTS)}")
    if "title" in body:
        body["title"] = " ".join(str(body["title"]).split())[:80]
    changes = {k: body[k] for k in ("title", "provider", "model", "cwd", "effort") if body.get(k)}
    if "title" in changes:
        changes["titled"] = "user"
    if "computer" in body:
        changes["computer"] = body["computer"]
    if "next" in body:
        changes["next"] = None                               # the user closed the next-step box
    changes.update({k: body[k] for k in ("pinned", "archived") if isinstance(body.get(k), bool)})
    if "folder" in body:
        changes["folder"] = " ".join(str(body["folder"] or "").split())[:40]
    was = chat.get("computer", "")
    chat = engine.change_chat(cid, changes, touch=not set(changes) <= {"pinned", "archived", "folder"})
    if chat.get("computer", "") != was:
        automations.moved(cid, chat.get("computer", ""), chat["cwd"])
    return {**{k: chat.get(k) for k in ("id", "title", "provider", "model", "effort")}, "cwd": "" if request.state.who else chat["cwd"], "computer": chat.get("computer", "")}


@routes.delete("/api/chats/{cid}")
def delete_chat(cid: str):
    if SKY.is_on(cid):
        engine.stop_skywave()
    engine.delete_chat(cid)
    return {"ok": True}


@routes.post("/api/chats/{cid}/send")
def send(cid: str, body: dict = Body(...)):
    text = (body.get("text") or "").strip()
    if not text and not body.get("attachments") and not engine.queued(cid):
        raise ValueError("empty message")
    return {"ok": True, **engine.send(cid, text, body.get("attachments"), body.get("voice") is True, body.get("research") is True)}


@routes.get("/api/artifacts/{cid}/{name}")
def artifact(cid: str, name: str):
    return {"text": artifacts.path(cid, name).read_text(encoding="utf-8")}


@routes.post("/api/artifacts/{cid}/{name}/save")
def artifact_save(cid: str, name: str, body: dict = Body(...)):
    return {"name": artifacts.save(cid, name, str(body.get("title", "")), str(body.get("language", ""))).name}


@routes.get("/api/images/{cid}/{name}")
def picture(cid: str, name: str):
    path = config.IMAGES / cid / name
    if not cid.isalnum() or not re.fullmatch(r"[0-9a-f]{12}\.(jpg|png|webp)", name) or not path.is_file():
        raise KeyError(name)
    return FileResponse(path)


@routes.delete("/api/chats/{cid}/queue/{item}")
def unqueue(cid: str, item: str):
    return {"ok": engine.unqueue(cid, item)}


@routes.post("/api/chats/{cid}/retry")
def retry(cid: str):
    """Pick up a chat whose last reply never came (the engine crashed or the app closed)."""
    return {"ok": True, "base": engine.start_run(cid).base}


@routes.post("/api/chats/{cid}/compact")
def compact(cid: str):
    """Summarise the older messages so the chat can go on."""
    return engine.compact_chat(cid)


@routes.post("/api/chats/{cid}/stop")
def stop(cid: str):
    run = engine.RUNS.get(cid)
    if run:
        run.stop()
    return {"ok": True}


@routes.get("/api/chats/{cid}/events")
def events(cid: str, after: int = 0):
    run = engine.RUNS.get(cid)
    if not run:
        raise KeyError(f"no run for chat {cid}")

    def gen():
        seq = after
        while True:
            evs = run.wait_events(seq, 15)
            if not evs:
                if run.done and seq >= len(run.events):    # it ended before this screen (re)connected
                    return
                yield ": keep-alive\n\n"
                continue
            evs = engine.join_text(evs)                    # a screen that is behind gets it all at once, not typed again
            yield "".join(f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n" for ev in evs)
            seq = evs[-1]["seq"] + 1
            if evs[-1]["type"] == "done":
                return
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@routes.post("/api/chats/{cid}/approvals/{aid}")
def approve(cid: str, aid: str, body: dict = Body(...)):
    run = engine.RUNS.get(cid)
    if not run or not run.resolve(aid, body.get("decision", "deny"), body.get("answers")):
        raise KeyError(f"approval {aid}")
    return {"ok": True}


@routes.post("/api/chats/{cid}/skywave")
def toggle_skywave(cid: str, body: dict = Body(...)):
    chats.load_chat(cid)
    if body.get("on"):
        engine.start_skywave(cid)
    elif SKY.is_on(cid):
        engine.stop_skywave()
    return {"on": SKY.is_on(cid)}
