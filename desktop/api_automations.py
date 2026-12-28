"""The API of the jobs the user taught RioFlow, and of the video that teaches one."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Request

from desktop import automations, whisper

routes = APIRouter()
PICTURE, SOUND = 3_000_000, 4_000_000          # bytes: the most one request may bring


async def _body(request: Request, most: int) -> bytes:
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > most:
            raise ValueError("That piece of the video is too big")
    return bytes(data)


@routes.post("/api/automations")
def add(body: dict = Body(...)):
    return automations.add(body)


@routes.get("/api/automations/{aid}")
def one(aid: str):
    return automations.full(aid)


@routes.put("/api/automations/{aid}")
def change(aid: str, body: dict = Body(...)):
    return automations.change(aid, body)


@routes.delete("/api/automations/{aid}")
def delete(aid: str):
    automations.delete(aid)
    return {"ok": True}


@routes.post("/api/automations/{aid}/run")
def run(aid: str, body: dict = Body(default={})):
    return {"chat": automations.run(aid, str(body.get("note") or ""))}


@routes.post("/api/automations/{aid}/fresh")
def fresh(aid: str):
    return automations.fresh(aid)


# ===================================================================== its video: first video, then pictures and sound, then watch
@routes.post("/api/automations/{aid}/video")
def video(aid: str):
    return automations.begin(aid)


@routes.post("/api/automations/{aid}/picture")
async def picture(aid: str, at: float, request: Request):
    data = await _body(request, PICTURE)
    await asyncio.to_thread(automations.add_picture, aid, at, data)
    return {"ok": True}


@routes.post("/api/automations/{aid}/sound")
async def sound(aid: str, start: int, request: Request):
    data = await _body(request, SOUND)
    await asyncio.to_thread(automations.add_sound, aid, start, data)
    return {"ok": True}


@routes.post("/api/automations/{aid}/watch")
def watch(aid: str):
    automations.watch(aid)
    return {"ok": True}


@routes.post("/api/automations/{aid}/stop")
def stop(aid: str, body: dict = Body(default={})):
    automations.stop(aid, body.get("lost") is True)
    return {"ok": True}


@routes.get("/api/whisper")
def whisper_status():
    return whisper.status()


@routes.post("/api/whisper/download")
def whisper_download(body: dict = Body(...)):
    whisper.download(str(body.get("size", "")))
    return whisper.status()
