"""What RioFlow Companion's helper program asks, on a laptop that lets RioFlow work on it (desktop/laptops.py)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Request

from desktop import laptops

routes = APIRouter()


def _device(request: Request) -> str:
    """Only a computer that signed in with a key of its own; server.py has already turned away everyone but the admin."""
    if not request.state.device or request.state.who:
        raise ValueError("Connect this computer with RioFlow Companion first.")
    return request.state.device


@routes.post("/api/laptop/hello")
def hello(request: Request, body: dict = Body(...)):
    return laptops.hello(_device(request), body.get("home") or "", body.get("version") or "")


@routes.post("/api/laptop/next")
def fetch(request: Request, body: dict = Body(...)):
    return laptops.fetch(_device(request), str(body.get("session")), body.get("got") or [])


@routes.post("/api/laptop/done")
def done(request: Request, body: dict = Body(...)):
    laptops.done(_device(request), str(body.get("session")), str(body.get("id")), body)
    return {"ok": True}


@routes.post("/api/laptop/woke")
def woke(request: Request, body: dict = Body(...)):
    laptops.woke(_device(request), str(body.get("session")), *(str(body.get(k) or "") for k in ("chat", "sid", "command", "text")))
    return {"ok": True}


@routes.post("/api/laptop/bye")
def bye(request: Request, body: dict = Body(...)):
    laptops.bye(_device(request), str(body.get("session")))
    return {"ok": True}
