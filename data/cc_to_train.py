"""Turn harness transcripts (data/cc/raw.jsonl) into training rows (data/cc_train.jsonl).

For every conversation the longest transcript is kept: it holds the scripted tool calls (correct by
construction) and the verified final answer. The Anthropic request is converted to OpenAI messages
exactly like llama.cpp's server does (server_chat_convert_anthropic_to_oai, which also parses tool-call
arguments into objects); train.py renders them with the base model's own chat template, the same template
llama-server applies to the GGUF, so training matches what Rio sees when Claude Code talks to it, whichever
base model Rio is built on.

Usage: python data/cc_to_train.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
OK_EMAILS = {"noreply@anthropic.com"}


def billing(s: str) -> str:
    """llama.cpp normalize_anthropic_billing_header: the 5 chars after 'cch=' become 'fffff'."""
    i = s.find("cch=")
    return s if i < 0 or not s.startswith("x-anthropic-billing-header") else s[:i + 4] + "fffff" + s[i + 9:]


def to_oai(body: dict) -> tuple[list, list]:
    msgs = []
    sp = body.get("system")
    if sp:
        text = billing(sp) if isinstance(sp, str) else "".join(billing(b["text"]) for b in sp if b.get("type") == "text")
        msgs.append({"role": "system", "content": text})
    for m in body["messages"]:
        c = m.get("content")
        if not isinstance(c, list):
            msgs.append(m)
            continue
        parts, calls, results = [], [], []
        for b in c:
            t = b.get("type")
            if t == "text":
                parts.append({"type": "text", "text": b["text"]})
            elif t == "tool_use":
                calls.append({"id": b["id"], "type": "function",
                              "function": {"name": b["name"], "arguments": b.get("input", {})}})
            elif t == "tool_result":
                rc = b.get("content")
                if isinstance(rc, list):
                    rc = "".join(x.get("text", "") for x in rc if x.get("type") == "text")
                results.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": rc or ""})
        if parts or calls:
            new = {"role": m["role"], "content": parts[0]["text"] if len(parts) == 1 else (parts or "")}
            if calls:
                new["tool_calls"] = calls
            msgs.append(new)
        msgs += results
    tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                               "parameters": t.get("input_schema", {})}}
             for t in body.get("tools", [])]
    return msgs, tools


def main():
    best = {}
    for line in open(ROOT / "data" / "cc" / "raw.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if d["scenario"] not in best or len(d["request"]["messages"]) > len(best[d["scenario"]]["request"]["messages"]):
            best[d["scenario"]] = d
    out, skipped = [], 0
    for sid, d in sorted(best.items()):
        msgs, tools = to_oai(d["request"])
        answer = "".join(b.get("text", "") for b in d["response"] if b.get("type") == "text").strip()
        msgs.append({"role": "assistant", "content": answer})
        if set(EMAIL.findall(json.dumps(msgs, ensure_ascii=False))) - OK_EMAILS:   # personal data never reaches training
            skipped += 1
            continue
        out.append({"source": "claude_code", "scenario": sid, "messages": msgs, "tools": tools})
    with open(ROOT / "data" / "cc_train.jsonl", "w", encoding="utf-8") as f:
        for row in out:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(out)} rows -> data/cc_train.jsonl ({skipped} skipped for e-mail addresses)")


if __name__ == "__main__":
    main()
