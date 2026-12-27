"""Puts the MCP server together: tools, audit log, and the authenticated HTTP application."""

import hmac
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.routing import Mount
from starlette.types import ASGIApp, Receive, Scope, Send

from .audit import AuditLog
from .config import VERSION, Config
from .context import Context
from .dashboard.routes import PUBLIC_PATHS, dashboard_routes, is_signed_in
from .docker_manager import DockerManager
from .session_manager import SessionManager
from .tools import container, filesystem, python, system, terminal

INSTRUCTIONS = """\
You have a dedicated Kali Linux computer and are root on it. It has internet access and stays
as you leave it between calls and between conversations.

- terminal_execute runs any shell command. There is no list of allowed commands; use the
  installed tools, and apt-get to add more.
- For work in several steps, call terminal_create_session once and pass its session_id. The
  directory, variables and running programs then carry over from command to command.
- Something long or never-ending (scans, servers) goes to the background: background=true,
  then terminal_status.
- Interactive programs work: start them in a session, then use terminal_send_input.
- Keep your files in /workspace. The user sees that folder on their own computer.
- Only scan, test or access systems the user owns or is authorised to test.
"""


def create_context(config: Config) -> Context:
    docker = DockerManager(config.container)
    return Context(config, docker, SessionManager(docker), AuditLog(config))


def create_mcp(context: Context) -> FastMCP:
    mcp = FastMCP("KaliBridge Pro", instructions=INSTRUCTIONS, version=VERSION, middleware=[context.audit])
    for module in (terminal, python, filesystem, system, container):
        module.register(mcp, context)
    return mcp


class Authentication:
    """Guards every route. MCP and API clients send the token as a bearer token. The
    dashboard uses a cookie, which is honoured only for its own pages and never for /mcp."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()
        self.token = token

    def _allowed(self, connection: HTTPConnection) -> bool:
        path = connection.url.path
        if path in PUBLIC_PATHS or path.startswith("/static/"):
            return True
        given = connection.headers.get("authorization", "").encode("utf-8", "replace")
        if hmac.compare_digest(given, self.expected):
            return True
        return not path.startswith("/mcp") and is_signed_in(connection, self.token)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or self._allowed(HTTPConnection(scope)):
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
        else:
            response = JSONResponse({"error": "Missing or wrong token."}, 401, {"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)


def create_app(config: Config) -> ASGIApp:
    context = create_context(config)
    # Stateless: no MCP-level session to expire, so clients survive a server restart.
    # Terminal sessions are ours and are addressed by their own IDs.
    mcp_app = create_mcp(context).http_app(path="/mcp", stateless_http=True, max_request_body_size=64_000_000)

    @asynccontextmanager
    async def lifespan(app: Starlette):
        await context.docker.open()
        await context.sessions.start()
        try:
            async with mcp_app.lifespan(app):
                yield
        finally:
            await context.sessions.close()
            await context.docker.close()

    app = Starlette(routes=[*dashboard_routes(context), Mount("/", app=mcp_app)], lifespan=lifespan)
    return Authentication(app, config.token)
