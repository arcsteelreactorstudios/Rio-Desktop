"""The API of the knowledge stacks."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, Request

from desktop import embedding, knowledge

routes = APIRouter()


@routes.post("/api/knowledge")
def add(body: dict = Body(...)):
    return knowledge.add(body)


@routes.get("/api/knowledge/model")
def model():
    return embedding.status()


@routes.post("/api/knowledge/model")
def get_model():
    knowledge.get_search_model()
    return embedding.status()


@routes.get("/api/knowledge/page/{pid}")
def page(pid: int):
    return knowledge.page(pid)


@routes.get("/api/knowledge/thing/{tid}")
def thing(tid: int):
    return knowledge.thing(tid)


@routes.post("/api/knowledge/source/{oid}/{action}")
def act(oid: str, action: str):
    if action == "stop":
        knowledge.stop(oid)
    elif action in ("go_on", "more"):
        knowledge.go_on(oid, action == "more")
    else:
        raise ValueError("no such action")
    return {"ok": True}


@routes.delete("/api/knowledge/source/{oid}")
def delete_source(oid: str):
    knowledge.delete_source(oid)
    return {"ok": True}


@routes.get("/api/knowledge/{sid}")
def one(sid: str):
    return knowledge.full(sid)


@routes.put("/api/knowledge/{sid}")
def change(sid: str, body: dict = Body(...)):
    return knowledge.change(sid, body)


@routes.delete("/api/knowledge/{sid}")
def delete(sid: str):
    knowledge.delete(sid)
    return {"ok": True}


@routes.post("/api/knowledge/{sid}/link")
def link(sid: str, body: dict = Body(...)):
    return {"id": knowledge.add_link(sid, body.get("url"), body.get("scope") or "site", body.get("most") or knowledge.MOST_PAGES)}


@routes.post("/api/knowledge/{sid}/file")
async def file(sid: str, name: str, request: Request):
    oid, path = await asyncio.to_thread(knowledge.file_arrives, sid, name)
    size, here = 0, False
    try:
        with open(path, "wb") as f:
            async for part in request.stream():
                size += len(part)
                if size > knowledge.MOST_FILE:
                    raise ValueError("This file is bigger than 200 MB")
                f.write(part)
        if not size:
            raise ValueError("This file is empty")
        here = True
    finally:
        if not here:                           # also when the other device lost the connection
            await asyncio.to_thread(knowledge.delete_source, oid)
    await asyncio.to_thread(knowledge.file_here, oid)
    return {"id": oid}


@routes.get("/api/knowledge/{sid}/graph")
def graph(sid: str):
    return knowledge.graph(sid)


@routes.post("/api/knowledge/{sid}/search")
def search(sid: str, body: dict = Body(...)):
    knowledge.full(sid)
    return knowledge.search(body.get("question"), sid)
