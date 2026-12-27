"""A small agent runtime that lets a local Ollama model operate Kali.

Ollama serves models; it does not speak MCP. Something has to sit in between, offer the MCP
tools to the model, carry out the calls it asks for and hand back the results. That is all
this script does.

  pip install -r examples/requirements.txt
  $env:KALIBRIDGE_TOKEN = "..."
  python examples/ollama_agent.py --model qwen3 "Which Kali release is this?"

Pick a model that supports tools (https://ollama.com/search?c=tools).
"""

import argparse
import asyncio
import json
import os

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

URL = os.environ.get("KALIBRIDGE_URL", "http://127.0.0.1:8765/mcp")
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
# Small models choose better from a short list. Use --all-tools to offer everything.
CORE_TOOLS = {"terminal_execute", "terminal_create_session", "terminal_status", "terminal_send_input",
              "terminal_terminate", "python_execute", "file_read", "file_write", "file_edit", "file_list"}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("--model", required=True)
    parser.add_argument("--all-tools", action="store_true")
    parser.add_argument("--steps", type=int, default=30, help="most rounds of tool calls")
    options = parser.parse_args()

    transport = StreamableHttpTransport(URL, headers={"Authorization": f"Bearer {os.environ['KALIBRIDGE_TOKEN']}"})
    async with Client(transport) as kali, httpx.AsyncClient(base_url=OLLAMA, timeout=None) as ollama:
        tools = [
            {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
            for t in await kali.list_tools() if options.all_tools or t.name in CORE_TOOLS
        ]
        messages = [
            {"role": "system", "content": "You operate a Kali Linux machine through tools. Do the task yourself, "
                                          "check the results, then answer. Only act on systems the user may test."},
            {"role": "user", "content": options.task},
        ]
        for _ in range(options.steps):
            response = await ollama.post("/api/chat", json={
                "model": options.model, "messages": messages, "tools": tools, "stream": False,
                "options": {"num_ctx": 16384}})   # the default context is too small for tools and output
            response.raise_for_status()
            message = response.json()["message"]
            messages.append(message)
            if not message.get("tool_calls"):
                print(message["content"])
                return
            for request in message["tool_calls"]:
                name, arguments = request["function"]["name"], request["function"]["arguments"]
                print(f"> {name} {json.dumps(arguments)[:200]}")
                try:
                    result = await kali.call_tool(name, arguments, raise_on_error=False)
                    text = "\n".join(c.text for c in result.content if hasattr(c, "text"))
                except Exception as error:     # e.g. a tool name the model made up
                    text = f"Error: {error}"
                messages.append({"role": "tool", "tool_name": name, "content": text[:12000]})
        print("Stopped: the step limit was reached.")


asyncio.run(main())
