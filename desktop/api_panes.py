"""The API of the live pictures: RioFlow's browser, Sky Wave, and the phone's remote control."""
from __future__ import annotations

import re
import time
import webbrowser

from fastapi import APIRouter, Body, Request
from fastapi.responses import Response, StreamingResponse

from desktop import chats, devices, engine, laptops
from desktop.browser import BROWSER
from desktop.remote import REMOTE
from desktop.skywave import SKY

routes = APIRouter()


# =========================================================================== browser pane
BOUNDARY = "rioframe"


def _mjpeg(frames):
    def gen():
        for jpeg in frames():
            yield (f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n").encode() \
                + jpeg + b"\r\n"
    return StreamingResponse(gen(), media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
                             headers={"Cache-Control": "no-store"})


@routes.get("/api/browser/info")
def browser_info():
    return {**BROWSER.info, "seq": BROWSER.seq}


@routes.get("/api/browser/stream")
def browser_stream():
    def frames():
        seq = -1
        while True:
            new_seq, jpeg = BROWSER.wait_frame(seq, 2.0)
            if jpeg and new_seq != seq:
                seq = new_seq
                yield jpeg
            elif jpeg:
                yield jpeg                       # keep the connection alive with the same frame
    return _mjpeg(frames)


@routes.post("/api/browser/input")
def browser_input(ev: dict = Body(...)):
    if ev.get("type") not in ("move", "down", "up", "menu", "pick", "selected", "wheel", "key", "text", "size", "navigate", "back",
                              "forward", "reload", "stop", "newtab", "tab", "closetab"):
        raise ValueError("unknown input")
    result = BROWSER.user_input(ev)
    return {**BROWSER.info, **result}


@routes.post("/api/browser/outside")
def browser_outside(request: Request, body: dict = Body(...)):
    """Open an address in the user's own browser on this PC, for example when a site doesn't accept RioFlow's."""
    if request.state.phone:
        raise ValueError("This opens on the PC. On the phone, use the phone's own browser.")
    url = str(body.get("url", ""))
    if not url.startswith(("http://", "https://")):
        raise ValueError("There is no page to open yet.")
    webbrowser.open(url)
    return {"ok": True}


# =========================================================================== Sky Wave pane
@routes.get("/api/skywave/stream")
def skywave_stream(chat: str = ""):
    """chat: the one on the page. A laptop's screen only shows while Sky Wave is on for it."""
    def frames():
        there = chat and chats.load_chat(chat).get("computer")
        while True:
            try:
                far = laptops.sky_on()
                if far or not there:
                    yield laptops.frame(far) if far else SKY.frame()
            except RuntimeError:                # the laptop is away: its last picture stays
                pass
            time.sleep(0.6 if SKY.active_chat else 2.0)
    return _mjpeg(frames)


@routes.post("/api/skywave/stop")
def skywave_stop():
    engine.stop_skywave()
    return {"on": False}


# =========================================================================== remote control (the user, from the phone)
@routes.post("/api/remote/start")
def remote_start(request: Request):
    name = next((d["name"] for d in devices.public() if d["id"] == request.state.device), "")
    phone = not name or re.search(r"Android|iPhone|iPad|Mobile", request.headers.get("user-agent", ""))
    REMOTE.start("Your phone" if phone else f"Your computer “{name}”")
    return {"on": True}


@routes.post("/api/remote/stop")
def remote_stop():
    REMOTE.stop()
    return {"on": False}


@routes.get("/api/remote/frame")
def remote_frame(have: str = "", width: int = 1280, quality: int = 55):
    """One picture at a time, asked for when the last one arrived: a slow connection gets fewer, not later ones."""
    jpeg, fid, pointer = REMOTE.frame(have, width, quality)
    headers = {"X-Frame": fid, "X-Pointer": pointer, "Cache-Control": "no-store"}
    return Response(jpeg, media_type="image/jpeg", headers=headers) if jpeg else Response(status_code=204, headers=headers)


@routes.post("/api/remote/input")
def remote_input(ev: dict = Body(...)):
    return {"ok": REMOTE.input(ev)}
