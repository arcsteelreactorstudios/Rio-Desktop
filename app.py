"""Rio web chat UI. Start the model server first (start_rio.ps1 does both).

Usage: python app.py   -> http://127.0.0.1:7860
"""
from __future__ import annotations

import json
import os

import gradio as gr

from agent.agent import Agent, ContextFull
from agent.mcp_client import MCPManager

# MCP servers from Claude Desktop's config and rio_mcp.json (set RIO_NO_MCP=1 to skip them)
mcp = None if os.environ.get("RIO_NO_MCP") else MCPManager()
if mcp:
    print("MCP servers:", ", ".join(mcp.servers) or "none", *(f"\n  (skipped {n}: {e})" for n, e in mcp.errors.items()))
agent = Agent(server=os.environ.get("RIO_SERVER", "http://127.0.0.1:8090"), mcp=mcp)


def _pretty(result: str) -> str:
    try:
        text = json.dumps(json.loads(result), indent=2, ensure_ascii=False)
    except json.JSONDecodeError:
        text = result
    return text if len(text) < 2500 else text[:2500] + "\n... (truncated)"


def respond(user_msg: str, chat: list, history: list):
    if not user_msg.strip():
        yield "", chat, history
        return
    history = history + [{"role": "user", "content": user_msg}]
    chat = chat + [gr.ChatMessage(role="user", content=user_msg)]
    yield "", chat, history
    answer, pending = None, []          # pending: tool-call bubbles waiting for their result (calls run in parallel)
    try:
        for ev in agent.run(history):
            if ev["type"] == "token":
                if answer is None:
                    answer = gr.ChatMessage(role="assistant", content="")
                    chat.append(answer)
                answer.content += ev["text"]
            elif ev["type"] == "tool_call":
                args = json.dumps(ev["arguments"], indent=2, ensure_ascii=False)
                lang = "python" if ev["name"] == "run_python" else "json"
                body = ev["arguments"].get("code", args) if ev["name"] == "run_python" else args
                icon = "🤖" if ev["name"] == "delegate_task" else "🛠️"
                chat.append(gr.ChatMessage(role="assistant", content=f"```{lang}\n{body}\n```",
                                           metadata={"title": f"{icon} {ev['name']}", "status": "pending"}))
                pending.append(chat[-1])
                answer = None
            elif ev["type"] == "tool_result":
                bubble = pending.pop(0)
                bubble.content += f"\n**Result**\n```json\n{_pretty(ev['result'])}\n```"
                bubble.metadata["status"] = "done"
            elif ev["type"] == "done" and answer is None and ev["content"]:
                chat.append(gr.ChatMessage(role="assistant", content=ev["content"]))
            yield "", chat, history
    except ContextFull as exc:
        chat.append(gr.ChatMessage(role="assistant", content=f"⚠️ {exc}"))
    except Exception as exc:  # e.g. model server not running
        chat.append(gr.ChatMessage(role="assistant", content=f"⚠️ {type(exc).__name__}: {exc}\n\n"
                                   "Is the model server running? Start everything with start_rio.ps1."))
        yield "", chat, history


with gr.Blocks(title="Rio") as demo:
    gr.Markdown("## Rio\n*by Arcsteel Reactor Studios*\n\nYour local tool-using AI assistant: web search, Python, calculator, weather, files, "
                "memory, parallel sub-agents and your MCP servers. Tool steps appear as collapsible blocks.")
    history = gr.State([])
    chat = gr.Chatbot(height=620, show_label=False)
    box = gr.Textbox(placeholder="Ask Rio anything... (Enter to send)", show_label=False, autofocus=True)
    with gr.Row():
        gr.Examples(["What's the weather in Lahore and what time is it there?",
                     "Write a function that returns the n-th prime, and test it.",
                     "Search the web for the latest news on AI and summarize the top story.",
                     "Remember that my favorite language is Python.",
                     "How many days until New Year's Day?",
                     "Use sub-agents in parallel: count the happy numbers below 1000 and the twin primes below 10000."],
                    inputs=box)
    clear = gr.Button("New chat", size="sm")
    box.submit(respond, [box, chat, history], [box, chat, history])
    clear.click(lambda: ([], []), None, [chat, history])

if __name__ == "__main__":
    demo.queue().launch(server_name="127.0.0.1", server_port=int(os.environ.get("RIO_PORT", 7860)))
