"""A custom MCP client: several steps in one persistent terminal session.

  pip install -r examples/requirements.txt
  $env:KALIBRIDGE_TOKEN = "..."; python examples/python_client.py
"""

import asyncio
import os

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

URL = os.environ.get("KALIBRIDGE_URL", "http://127.0.0.1:8765/mcp")
TOKEN = os.environ["KALIBRIDGE_TOKEN"]


async def main() -> None:
    transport = StreamableHttpTransport(URL, headers={"Authorization": f"Bearer {TOKEN}"})
    async with Client(transport) as kali:
        async def call(tool: str, **arguments):
            return (await kali.call_tool(tool, arguments)).structured_content

        session = (await call("terminal_create_session", name="example"))["session_id"]
        await call("terminal_execute", session_id=session, command="mkdir -p /tmp/example && cd /tmp/example")
        await call("file_write", path="/tmp/example/primes.py",
                   content="from sympy import primerange\nprint(sum(primerange(1000)))\n")
        result = await call("terminal_execute", session_id=session, command="pwd && python primes.py")
        print(result["stdout"], "exit code:", result["exit_code"])
        await call("terminal_terminate", session_id=session)


asyncio.run(main())
