"""The agent loop: model <-> tools.

The model runs in a llama.cpp server (fast GGUF inference). Prompts are rendered
with the model's own Hugging Face chat template, exactly as in training, and the
model's <tool_call> blocks are parsed, executed, and fed back until it answers.
Several tool calls in one turn run in parallel; delegate_task runs a sub-agent (a fresh
Agent with the same tools minus delegate_task); MCP tools are routed to their servers.
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator

import requests
from transformers import AutoTokenizer

from agent import tools
from agent.prompt import SYSTEM_PROMPT

ROOT = Path(__file__).resolve().parent.parent
TOKENIZER_DIR = ROOT / "models" / "qwen35-tok"                    # Qwen3.5-9B tokenizer (Rio's base)
CHAT_TEMPLATE = Path(os.environ.get("RIO_CHAT_TEMPLATE",              # another model's, to benchmark it in its own format
                                   ROOT / "data" / "rio_template_qwen35.jinja"))     # the template Rio was trained with
CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)
FUNC_RE = re.compile(r"<function=([^>\s]+)>(.*?)(?:</function>|$)", re.S)
PARAM_RE = re.compile(r"<parameter=([^>\s]+)>\n?(.*?)\n?(?:</parameter>|(?=<parameter=)|$)", re.S)
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)
MAX_STEPS = 8
CTX_ERROR = "exceeds the available context size"     # llama-server's 400 when a prompt does not fit the slot


class ContextFull(RuntimeError):
    """The conversation no longer fits the model server's context window, even shortened."""


def shrink(messages: list[dict], level: int) -> list[dict]:
    """A shorter copy of the conversation for an over-long prompt: cut long tool results (level 0: 3000 chars,
    then 800), and at level 2 also keep only the latest request and what followed it."""
    cap = 3000 if level == 0 else 800
    out = [dict(m, content=m["content"][:cap] + "\n...[cut to fit the context window]")
           if m.get("role") == "tool" and isinstance(m.get("content"), str) and len(m["content"]) > cap else m
           for m in messages]
    if level >= 2:
        last_user = max((i for i, m in enumerate(out) if m.get("role") == "user"), default=0)
        out = out[last_user:]
    return out


def _value(v: str):
    """The template writes strings as-is and other values as JSON (numbers, lists, objects)."""
    if v in ("True", "False", "None"):                       # Python spellings of JSON literals
        return {"True": True, "False": False, "None": None}[v]
    try:
        return json.loads(v) if v[:1] in "{[-0123456789" or v in ("true", "false", "null") else v
    except json.JSONDecodeError:
        return v


def _parse_call(blob: str, types: dict) -> dict:
    """One <tool_call> body: Rio's XML (<function=name><parameter=k>v</parameter>) or the older JSON form."""
    m = FUNC_RE.search(blob)
    if m:
        name, ptypes = m.group(1), types.get(m.group(1), {})
        args = {k: v if ptypes.get(k) == "string" else _value(v) for k, v in PARAM_RE.findall(m.group(2))}
        return {"type": "function", "function": {"name": name, "arguments": args}}
    obj = json.loads(blob)
    args = obj.get("arguments", {})
    if isinstance(args, str):
        args = json.loads(args)
    return {"type": "function", "function": {"name": obj["name"], "arguments": args}}


def parse_output(text: str, schemas: list | None = None) -> dict:
    """Split raw model output into an assistant message with optional tool_calls. With the tool schemas,
    parameters declared as strings stay strings even when they look like JSON."""
    types = {f["name"]: {k: p.get("type") for k, p in f.get("parameters", {}).get("properties", {}).items()}
             for f in (s.get("function", s) for s in schemas or [])}
    calls, bad = [], []
    for blob in CALL_RE.findall(text):
        try:
            calls.append(_parse_call(blob, types))
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            bad.append(blob)
    content = THINK_RE.sub("", CALL_RE.sub("", text)).strip()
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = calls
    if bad:
        msg["invalid_tool_calls"] = bad
    return msg


class Agent:
    def __init__(self, server: str = "http://127.0.0.1:8090", system_prompt: str = SYSTEM_PROMPT,
                 tool_schemas: list | None = None, temperature: float = 0.3, mcp=None, sub_agents: bool = True,
                 tok=None):
        self.server = server.rstrip("/")
        if tok is None:
            tok = AutoTokenizer.from_pretrained(TOKENIZER_DIR)
            tok.chat_template = CHAT_TEMPLATE.read_text(encoding="utf-8")
        self.tok = tok
        self.system_prompt = system_prompt
        self.mcp, self.sub_agents = mcp, sub_agents     # mcp: agent.mcp_client.MCPManager or None
        base = tools.AGENT_TOOL_SCHEMAS if sub_agents else tools.TOOL_SCHEMAS
        self.tool_schemas = (tool_schemas if tool_schemas is not None else base) + (mcp.schemas() if mcp else [])
        self.temperature = temperature

    def render(self, messages: list[dict]) -> str:
        msgs = [{"role": "system", "content": self.system_prompt}] + [
            {k: v for k, v in m.items() if k in ("role", "content", "tool_calls")} for m in messages]
        return self.tok.apply_chat_template(msgs, tools=self.tool_schemas, tokenize=False, add_generation_prompt=True,
                                            enable_thinking=False)

    def _request(self, prompt: str, stream: bool, max_new: int = 1500):
        key = os.environ.get("RIO_SERVER_KEY")      # set when the server is remote (Colab) and key-protected
        return requests.post(f"{self.server}/completion", stream=stream, timeout=600,
                             headers={"Authorization": f"Bearer {key}"} if key else None, json={
            "prompt": prompt, "n_predict": max_new, "temperature": self.temperature, "top_p": 0.8, "top_k": 20,
            "stop": ["<|im_end|>"], "cache_prompt": True, "stream": stream})

    def _post(self, messages: list[dict], stream: bool, max_new: int = 1500):
        """Send the conversation; if it is too long for the server's context, retry with shorter copies."""
        for level in range(-1, 3):
            r = self._request(self.render(messages if level < 0 else shrink(messages, level)), stream, max_new)
            if r.status_code == 400 and CTX_ERROR in r.text:
                continue
            r.raise_for_status()
            return r
        raise ContextFull("This conversation is too long for the model's context window. Start a new chat, "
                          "or give the server more context per slot (llama-server -c / -np).")

    def complete(self, messages: list[dict], max_new: int = 1500) -> str:
        return self._post(messages, stream=False, max_new=max_new).json()["content"]

    def stream(self, messages: list[dict]) -> Iterator[str]:
        r = self._post(messages, stream=True)
        for line in r.iter_lines():
            if line.startswith(b"data: "):
                chunk = json.loads(line[6:])
                if chunk.get("content"):
                    yield chunk["content"]
                if chunk.get("stop"):
                    break

    def execute(self, name: str, args: dict) -> str:
        if name == "delegate_task" and self.sub_agents:
            return self.delegate(**(args or {}))
        if self.mcp and self.mcp.handles(name):
            return self.mcp.call(name, args)
        return tools.execute(name, args)

    def delegate(self, task: str = "", context: str = "", **_) -> str:
        """Run a sub-agent to completion on one task and return its report (as a JSON string)."""
        if not task:
            return json.dumps({"error": "delegate_task needs a 'task'"})
        sub = Agent(self.server, self.system_prompt, temperature=self.temperature, mcp=self.mcp,
                    sub_agents=False, tok=self.tok)
        prompt = task + (f"\n\nContext:\n{context}" if context else "")
        report, used = "", []
        for ev in sub.run([{"role": "user", "content": prompt}]):
            if ev["type"] == "tool_call":
                used.append(ev["name"])
            elif ev["type"] == "done":
                report = ev["content"]
        return json.dumps({"report": report, "tools_used": used}, ensure_ascii=False)

    def run(self, messages: list[dict]) -> Iterator[dict]:
        """Run the agent until it answers. Mutates `messages` and yields UI events:
        {"type": "token", "text"} while the model writes, {"type": "tool_call", "name", "arguments"},
        {"type": "tool_result", "name", "result"}, and finally {"type": "done", "content"}."""
        for _ in range(MAX_STEPS):
            text, shown = "", 0
            for piece in self.stream(messages):
                text += piece
                visible = text.split("<tool_call>")[0]   # don't stream raw tool-call JSON to the user
                if len(visible) > shown:
                    yield {"type": "token", "text": visible[shown:]}
                    shown = len(visible)
            msg = parse_output(text, self.tool_schemas)
            messages.append({k: v for k, v in msg.items() if k != "invalid_tool_calls"})
            if msg.get("invalid_tool_calls") and not msg.get("tool_calls"):
                messages.append({"role": "tool", "content": json.dumps(
                    {"error": "Your tool call was not valid JSON. Use {\"name\": ..., \"arguments\": {...}}."})})
                continue
            if not msg.get("tool_calls"):
                yield {"type": "done", "content": msg["content"]}
                return
            calls = [(c["function"]["name"], c["function"]["arguments"]) for c in msg["tool_calls"]]
            for name, args in calls:
                yield {"type": "tool_call", "name": name, "arguments": args}
            with ThreadPoolExecutor(max(1, len(calls))) as pool:     # independent calls run in parallel
                results = list(pool.map(lambda c: self.execute(*c), calls))
            for (name, _), result in zip(calls, results):
                messages.append({"role": "tool", "content": result})
                yield {"type": "tool_result", "name": name, "result": result}
        final = "I hit my limit of tool steps for one request. Here's where I got to; ask me to continue."
        messages.append({"role": "assistant", "content": final})
        yield {"type": "done", "content": final}
