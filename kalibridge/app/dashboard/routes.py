"""The dashboard's pages, JSON API and live terminal."""

import asyncio
import hashlib
import hmac
import json
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection, Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import BaseRoute, Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from ..config import VERSION
from ..docker_manager import KaliError
from ..session_manager import now

if TYPE_CHECKING:
    from ..context import Context

STATIC = Path(__file__).parent / "static"
COOKIE = "kalibridge"
# The page itself holds no data; everything it shows comes from the guarded /api and /ws.
PUBLIC_PATHS = {"/", "/health", "/login"}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def _cookie_value(token: str) -> str:
    return hmac.new(token.encode(), b"kalibridge-dashboard", hashlib.sha256).hexdigest()


def is_signed_in(connection: HTTPConnection, token: str) -> bool:
    cookie = connection.cookies.get(COOKIE, "")
    if not hmac.compare_digest(cookie.encode(), _cookie_value(token).encode()):
        return False
    # Browsers treat other ports on localhost as the same site, so SameSite alone does not
    # stop another local web page from using the cookie. The Origin header does.
    origin = connection.headers.get("origin")
    if origin is None:
        return connection.scope.get("method") in ("GET", "HEAD")
    return urlsplit(origin).netloc == connection.headers.get("host")


def dashboard_routes(context: "Context") -> list[BaseRoute]:
    docker, sessions, audit = context.docker, context.sessions, context.audit

    def api(path: str, handler, method: str = "GET") -> Route:
        async def endpoint(request: Request) -> Response:
            try:
                return JSONResponse(await handler(request))
            except KaliError as error:
                return JSONResponse({"error": str(error)}, 503)
        return Route(path, endpoint, methods=[method])

    async def index(request: Request) -> Response:
        return FileResponse(STATIC / "index.html", headers=SECURITY_HEADERS)

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok", "version": VERSION})

    async def login(request: Request) -> Response:
        try:
            token = str((await request.json())["token"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "Send {\"token\": ...}."}, 400)
        if not hmac.compare_digest(token.encode(), context.config.token.encode()):
            await asyncio.sleep(1)
            return JSONResponse({"error": "That is not the token from .env."}, 401)
        response = JSONResponse({"ok": True})
        response.set_cookie(COOKIE, _cookie_value(token), max_age=30 * 86400, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
        return response

    async def status(request: Request) -> dict:
        try:
            container = await docker.status()
        except KaliError as error:
            container = {"running": False, "state": "unavailable", "error": str(error)}
        return {
            "server": {"status": "running", "version": VERSION, "time": now()},
            "container": container,
            "sessions": [s.model_dump() for s in sessions.list()],
            "calls": list(audit.recent)[:-101:-1],
        }

    async def resources(request: Request) -> dict:
        usage, disk, processes = await asyncio.gather(
            docker.stats(), docker.agent("disk", path=None),
            docker.agent("processes", pid=None, filter=None, sort="cpu", limit=100))
        return {**usage, "filesystems": disk["filesystems"], "processes": processes["processes"]}

    async def logs(request: Request) -> dict:
        return {"lines": await docker.logs(300)}

    async def container_action(request: Request) -> dict:
        handler = {"start": docker.start, "stop": docker.stop, "restart": docker.restart}.get(request.path_params["action"])
        if handler is None:
            raise KaliError("The action must be start, stop or restart.")
        return await handler()

    async def create_session(request: Request) -> dict:
        return (await sessions.create("dashboard")).info().model_dump()

    async def session_history(request: Request) -> dict:
        session = sessions.get(request.path_params["id"])
        return {"commands": [
            {"command": c.text, "started_at": c.started_at, "exit_code": c.exit_code, "duration": c.duration}
            for c in session.commands[:-101:-1]]}

    async def close_session(request: Request) -> dict:
        session = sessions.get(request.path_params["id"])
        await session.close()
        return session.info().model_dump()

    async def terminal(socket: WebSocket) -> None:
        """Binary frames carry terminal bytes both ways; a text frame carries a resize."""
        await socket.accept()
        try:
            session = sessions.get(socket.path_params["id"])
        except KaliError as error:
            await socket.close(4404, str(error)[:120])
            return
        replay, viewer = session.attach()

        async def show() -> None:
            await socket.send_bytes(replay)
            while (data := await viewer.get()) is not None:
                await socket.send_bytes(data)
            await socket.close(4000, "Session ended")

        async def listen() -> None:
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("bytes"):
                    await session.type(message["bytes"].decode("utf-8", "replace"))
                elif message.get("text"):
                    size = json.loads(message["text"])
                    await session.resize(max(20, min(int(size["columns"]), 500)), max(5, min(int(size["rows"]), 200)))

        tasks = [asyncio.create_task(show()), asyncio.create_task(listen())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, KaliError, RuntimeError):
            pass
        finally:
            session.detach(viewer)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    return [
        Route("/", index),
        Route("/health", health),
        Route("/login", login, methods=["POST"]),
        api("/api/status", status),
        api("/api/resources", resources),
        api("/api/logs", logs),
        api("/api/container/{action:str}", container_action, "POST"),
        api("/api/sessions", create_session, "POST"),
        api("/api/sessions/{id}/history", session_history),
        api("/api/sessions/{id}", close_session, "DELETE"),
        WebSocketRoute("/ws/terminal/{id}", terminal),
        Mount("/static", StaticFiles(directory=STATIC)),
    ]
