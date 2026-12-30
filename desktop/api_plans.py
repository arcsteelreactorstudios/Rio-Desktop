"""The API of the plans (desktop/plans.py)."""
from __future__ import annotations

from fastapi import APIRouter, Body

from desktop import plans

routes = APIRouter()


@routes.post("/api/plans")
def add(body: dict = Body(...)):
    return plans.add(body.get("text"), str(body.get("cwd") or ""), str(body.get("name") or ""), body.get("coordinator"), body.get("worker"), body.get("start_now") is True)


@routes.get("/api/plans/{pid}")
def one(pid: str):
    return plans.get(pid)


@routes.post("/api/plans/{pid}/start")
def start(pid: str, body: dict = Body(default={})):
    return plans.start(pid, str(body.get("answer") or ""))


@routes.post("/api/plans/{pid}/pause")
def pause(pid: str):
    return plans.pause(pid)


@routes.put("/api/plans/{pid}/tasks/{tid}")
def change(pid: str, tid: str, body: dict = Body(...)):
    return plans.change_task(pid, tid, body)


@routes.delete("/api/plans/{pid}")
def delete(pid: str):
    plans.delete(pid)
    return {"ok": True}
