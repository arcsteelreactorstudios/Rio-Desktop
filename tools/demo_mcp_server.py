"""A tiny stdio MCP server (no dependencies) for testing Rio's MCP client.

Add to rio_mcp.json:  {"mcpServers": {"notes": {"command": "python", "args": ["tools/demo_mcp_server.py"]}}}
"""
import json
import sys
from pathlib import Path

NOTES = Path(__file__).resolve().parent.parent / "workspace" / "mcp_notes.json"
TOOLS = [
    {"name": "add_note", "description": "Save a short note with a title.",
     "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"}},
                     "required": ["title", "text"]}},
    {"name": "list_notes", "description": "List all saved notes.", "inputSchema": {"type": "object", "properties": {}}},
]


def notes() -> dict:
    return json.loads(NOTES.read_text(encoding="utf-8")) if NOTES.exists() else {}


def call(name, args):
    if name == "add_note":
        n = notes()
        n[args["title"]] = args["text"]
        NOTES.parent.mkdir(exist_ok=True)
        NOTES.write_text(json.dumps(n, indent=1), encoding="utf-8")
        return f"Saved note '{args['title']}' ({len(n)} notes total)."
    if name == "list_notes":
        return json.dumps(notes()) if notes() else "No notes yet."
    raise ValueError(f"unknown tool {name}")


for line in sys.stdin:
    msg = json.loads(line)
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        continue                                    # notification
    if method == "initialize":
        result = {"protocolVersion": msg["params"].get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "notes", "version": "1.0"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            result = {"content": [{"type": "text", "text": call(msg["params"]["name"], msg["params"].get("arguments", {}))}]}
        except Exception as exc:
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}), flush=True)
