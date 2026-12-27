"""Entry point.

  python -m app.main          serve MCP over Streamable HTTP, and the dashboard
  python -m app.main stdio    bridge a STDIO client to that server
  python -m app.main check    connect as an MCP client and prove that it works
"""

import asyncio
import os
import sys

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy

from .config import Config


def client(config: Config) -> Client:
    url = os.environ.get("KALIBRIDGE_URL") or f"http://127.0.0.1:{config.port}/mcp"
    return Client(StreamableHttpTransport(url, headers={"Authorization": f"Bearer {config.token}"}))


def serve(config: Config) -> None:
    import uvicorn

    from .logs import configure_logging
    from .server import create_app

    configure_logging(config)
    uvicorn.run(create_app(config), host="0.0.0.0", port=config.port, log_config=None,
                access_log=False, timeout_graceful_shutdown=5)


def stdio(config: Config) -> None:
    # A bridge rather than a second server, so STDIO and HTTP clients share the same sessions.
    create_proxy(client(config), name="KaliBridge Pro").run("stdio", show_banner=False)


async def check(config: Config) -> None:
    async with client(config) as mcp:
        tools = await mcp.list_tools()
        result = await mcp.call_tool("terminal_execute", {"command": "id -un; . /etc/os-release; echo $PRETTY_NAME"})
    user, system = result.structured_content["stdout"].split("\n")[:2]
    print(f"MCP is answering: {len(tools)} tools, running as {user} on {system}")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "serve"
    config = Config.from_env()
    match command:
        case "serve":
            serve(config)
        case "stdio":
            stdio(config)
        case "check":
            asyncio.run(check(config))
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
