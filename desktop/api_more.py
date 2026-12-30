"""The API of the library, comparing, study sets, code changes, usage, moving chats, surveillance and the messengers."""
from __future__ import annotations

import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

from desktop import changes, compare, library, messengers, study, surveillance, transfer, usage

routes = APIRouter()
BIGGEST = 4_000_000_000                        # bytes of a file that chats or a backup come in
OK = {"ok": True}


# ===================================================================== prompts, assistants and notes: everyone has their own
@routes.get("/api/library/{kind}")
def library_all(request: Request, kind: str):
    return library.every(kind, request.state.who)


@routes.post("/api/library/{kind}")
def library_add(request: Request, kind: str, body: dict = Body(...)):
    return library.put(kind, body, request.state.who)


@routes.get("/api/library/{kind}/{iid}")
def library_one(request: Request, kind: str, iid: str):
    return library.get(kind, iid, request.state.who)


@routes.put("/api/library/{kind}/{iid}")
def library_change(request: Request, kind: str, iid: str, body: dict = Body(...)):
    return library.put(kind, body, request.state.who, iid)


@routes.delete("/api/library/{kind}/{iid}")
def library_delete(request: Request, kind: str, iid: str):
    library.delete(kind, iid, request.state.who)
    return OK


# ===================================================================== comparing
@routes.post("/api/compare")
def compare_start(body: dict = Body(...)):
    return compare.start(body.get("text"), body.get("models"))


@routes.get("/api/compare/{cid}")
def compare_get(cid: str):
    return compare.get(cid)


@routes.post("/api/compare/{cid}/stop")
def compare_stop(cid: str):
    return compare.stop(cid)


@routes.post("/api/compare/{cid}/pick")
def compare_pick(cid: str, body: dict = Body(...)):
    return compare.pick(cid, int(body.get("which", -1)))


# ===================================================================== study sets
@routes.post("/api/study")
def study_add(body: dict = Body(...)):
    return study.add(body)


@routes.get("/api/study/{sid}")
def study_get(sid: str):
    return study.full(sid)


@routes.delete("/api/study/{sid}")
def study_delete(sid: str):
    study.delete(sid)
    return OK


@routes.post("/api/study/{sid}/again")
def study_again(sid: str):
    return study.again(sid)


@routes.post("/api/study/{sid}/stop")
def study_stop(sid: str):
    study.stop(sid)
    return OK


@routes.post("/api/study/{sid}/card")
def study_card(sid: str, body: dict = Body(...)):
    return study.answered(sid, int(body.get("card", -1)), body.get("known") is True)


@routes.post("/api/study/{sid}/score")
def study_score(sid: str, body: dict = Body(...)):
    return study.scored(sid, int(body.get("right", -1)), int(body.get("of", 0)))


@routes.get("/api/study/{sid}/sound")
def study_sound(sid: str):
    return FileResponse(study.sound(sid), media_type="audio/wav")


# ===================================================================== what changed in a git project
@routes.post("/api/changes")
def changes_look(body: dict = Body(...)):
    return changes.look(str(body.get("cwd") or ""))


@routes.post("/api/changes/diff")
def changes_diff(body: dict = Body(...)):
    return changes.diff(str(body.get("cwd") or ""), str(body.get("path") or ""))


@routes.post("/api/changes/commit")
def changes_commit(body: dict = Body(...)):
    return changes.commit(str(body.get("cwd") or ""), body.get("message"), body.get("paths"))


@routes.post("/api/changes/separate")
def changes_separate(body: dict = Body(...)):
    return changes.separate(str(body.get("cwd") or ""), body.get("name"))


# ===================================================================== usage, chats from elsewhere, backup
@routes.get("/api/usage")
def usage_look(days: int = 30):
    return usage.look(min(max(days, 1), 365))


async def _arrive(request: Request, use) -> dict:
    """The file in the request's body, given to use() and thrown away."""
    with tempfile.TemporaryDirectory() as folder:
        file, size = Path(folder) / "arrived", 0
        with file.open("wb") as f:
            async for piece in request.stream():
                size += len(piece)
                if size > BIGGEST:
                    raise ValueError("This file is too big.")
                await run_in_threadpool(f.write, piece)
        return await run_in_threadpool(use, file)


@routes.post("/api/import")
async def import_chats(request: Request):
    return await _arrive(request, transfer.bring_in)


@routes.post("/api/backup")
def backup():
    return {"name": transfer.backup().name}


@routes.post("/api/restore")
async def restore(request: Request):
    return await _arrive(request, transfer.restore)


# ===================================================================== surveillance
@routes.get("/api/watch")
def watch():
    return surveillance.full()


@routes.get("/api/watch/found")
def watch_found():
    return surveillance.found()


@routes.post("/api/watch/switch")
def watch_switch(body: dict = Body(...)):
    surveillance.switch(body.get("on") is True)
    return OK


@routes.post("/api/watch/away")
def watch_away(body: dict = Body(...)):
    surveillance.set_away(body.get("minutes"), body.get("note") or "")
    return OK


@routes.put("/api/watch")
def watch_configure(body: dict = Body(...)):
    surveillance.configure(body)
    return OK


@routes.post("/api/watch/cameras")
def watch_add(body: dict = Body(...)):
    return surveillance.add_camera(body)


@routes.delete("/api/watch/cameras/{cid}")
def watch_remove(cid: str):
    surveillance.remove_camera(cid)
    return OK


@routes.get("/api/watch/cameras/{cid}/now")
def watch_now(cid: str):
    return Response(surveillance.look(cid), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@routes.post("/api/watch/people")
def watch_person(body: dict = Body(...)):
    return surveillance.add_person(body.get("name"), body.get("picture"), body.get("about") or "")


@routes.delete("/api/watch/people/{pid}")
def watch_forget(pid: str):
    surveillance.remove_person(pid)
    return OK


@routes.get("/api/watch/people/{pid}/picture")
def watch_face(pid: str):
    return FileResponse(surveillance.person_picture(pid), media_type="image/jpeg")


@routes.get("/api/watch/events/{eid}/picture")
def watch_picture(eid: str):
    return FileResponse(surveillance.picture(eid), media_type="image/jpeg")


@routes.delete("/api/watch/events")
def watch_clear():
    surveillance.clear()
    return OK


@routes.post("/api/watch/chat")
def watch_chat():
    return {"id": surveillance.chat()}


@routes.get("/api/watch/recap")
def watch_recap(hours: float = 24):
    return {"events": surveillance.events(time.time() - hours * 3600)}


# ===================================================================== messengers
@routes.get("/api/messengers")
def messengers_all():
    return {"services": messengers.services(), "connected": messengers.public()}


@routes.post("/api/messengers/{service}")
def messenger_connect(service: str, body: dict = Body(...)):
    return messengers.connect(service, body)


@routes.post("/api/messengers/{service}/pair")
def messenger_pair(service: str):
    return messengers.pair(service)


@routes.delete("/api/messengers/{service}")
def messenger_disconnect(service: str):
    messengers.disconnect(service)
    return OK
