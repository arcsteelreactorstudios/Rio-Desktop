"""Rio in the terminal. Start the model server first (see start_rio.ps1).

Usage: python chat.py      (type 'exit' to quit, 'new' for a fresh chat)
"""
from __future__ import annotations

import json
import os
import sys

from agent.agent import Agent
from agent.mcp_client import MCPManager


def main():
    mcp = None if os.environ.get("RIO_NO_MCP") else MCPManager()
    if mcp and mcp.servers:
        print("MCP servers:", ", ".join(mcp.servers))
    agent = Agent(server=os.environ.get("RIO_SERVER", "http://127.0.0.1:8090"), mcp=mcp)
    history: list[dict] = []
    print("Rio is ready. Type 'exit' to quit, 'new' to start over.\n")
    while True:
        try:
            msg = input("you > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if msg.lower() in ("exit", "quit"):
            break
        if msg.lower() == "new":
            history = []
            print("(new chat)\n")
            continue
        if not msg:
            continue
        history.append({"role": "user", "content": msg})
        print("rio > ", end="", flush=True)
        for ev in agent.run(history):
            if ev["type"] == "token":
                print(ev["text"], end="", flush=True)
            elif ev["type"] == "tool_call":
                print(f"\n  [tool] {ev['name']}({json.dumps(ev['arguments'], ensure_ascii=False)[:200]})", flush=True)
            elif ev["type"] == "tool_result":
                print(f"  [result] {ev['result'][:200]}", flush=True)
                print("rio > ", end="", flush=True)
        print("\n")


if __name__ == "__main__":
    sys.exit(main())
