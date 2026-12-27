"""Merge distilled Rio conversations + verified coding trajectories + converted Hermes data into train/val sets.

Hermes rows carry their own (unseen) tools and a generic system prompt; they teach the
model to use tools it was never specifically trained on, so new tools can be added later.

Usage: python data/prepare.py  -> data/train.jsonl, data/val.jsonl
"""
from __future__ import annotations

import ast
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.prompt import SYSTEM_PROMPT  # noqa: E402
from agent.tools import AGENT_TOOL_SCHEMAS as TOOL_SCHEMAS, TOOL_SCHEMAS as LEAF_SCHEMAS  # noqa: E402

R = random.Random(7)
HERMES = ROOT / "data" / "raw" / "hermes"
GENERIC_SYSTEM = ("You are Rio, a helpful assistant. Use the provided tools when they help with the user's "
                  "request, and answer directly from their results.")
CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)
RESP_RE = re.compile(r"<tool_response>\s*(.*?)\s*</tool_response>", re.S)


def _parse(blob: str):
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        return ast.literal_eval(blob)


def convert_hermes(row: dict) -> dict | None:
    conv = row["conversations"]
    conv = _parse(conv) if isinstance(conv, str) else conv
    tools = _parse(row["tools"]) if isinstance(row.get("tools"), str) else row.get("tools")
    if not tools:
        return None
    msgs = [{"role": "system", "content": GENERIC_SYSTEM}]
    for turn in conv:
        who, text = turn["from"], turn["value"]
        if who == "system":
            continue
        if who == "human":
            msgs.append({"role": "user", "content": text})
        elif who == "gpt":
            calls = CALL_RE.findall(text)
            content = CALL_RE.sub("", text).strip()
            tool_calls = []
            for c in calls:
                obj = _parse(c)
                if not isinstance(obj, dict) or "name" not in obj:
                    return None
                tool_calls.append({"type": "function", "function": {"name": obj["name"],
                                                                     "arguments": obj.get("arguments", {})}})
            m = {"role": "assistant", "content": content}
            if tool_calls:
                m["tool_calls"] = tool_calls
            msgs.append(m)
        elif who == "tool":
            for r in RESP_RE.findall(text) or [text]:
                msgs.append({"role": "tool", "content": r.strip()})
        else:
            return None
    if msgs[-1]["role"] != "assistant" or not any(m.get("tool_calls") for m in msgs):
        return None
    return {"source": "hermes", "messages": msgs, "tools": tools}


def main():
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(ROOT / "models" / "Qwen3-4B-Instruct-2507")

    ember = []
    for fname in ("distilled.jsonl", "code_rft.jsonl", "delegate.jsonl", "subagent.jsonl", "identity.jsonl",
                  "self_rft.jsonl"):
        if not (ROOT / "data" / fname).exists():
            continue
        for line in open(ROOT / "data" / fname, encoding="utf-8"):
            r = json.loads(line)
            first = r["messages"][0]["content"]
            if r["source"] == "s_no_tool" and "Python function" in first:
                continue   # policy is now to test Python code with run_python; avoid mixed signals
            msgs = [dict(m, content=m["content"].replace("Ember", "Rio")) if m["role"] == "assistant" else m
                    for m in r["messages"]]   # answers were distilled before the rename
            system = r.get("system", SYSTEM_PROMPT)     # identity rows also train under other prompts / none
            ember.append({"source": r["source"], "tools": LEAF_SCHEMAS if r["source"] == "s_subagent" else TOOL_SCHEMAS,
                          "messages": ([{"role": "system", "content": system}] if system else []) + msgs})

    hermes = []
    for fname, n in [("func-calling.json", 450), ("glaive-function-calling-5k.json", 250)]:
        rows = json.load(open(HERMES / fname, encoding="utf-8"))
        R.shuffle(rows)
        got = 0
        for row in rows:
            try:
                conv = convert_hermes(row)
            except (ValueError, SyntaxError, KeyError):
                conv = None
            if conv is None:
                continue
            text = tok.apply_chat_template(conv["messages"], tools=conv["tools"], tokenize=False)
            if len(tok(text)["input_ids"]) > 2560:
                continue
            hermes.append(conv)
            got += 1
            if got >= n:
                break

    # stratified validation split from Ember data; Hermes only goes to train
    by_src: dict[str, list] = {}
    for r in ember:
        by_src.setdefault(r["source"], []).append(r)
    train, val = list(hermes), []
    for rows in by_src.values():
        k = max(2, len(rows) // 20)
        val += rows[:k]
        train += rows[k:]
    # Claude Code transcripts (data/cc_to_train.py): pre-rendered by llama-server, train only
    cc = ROOT / "data" / "cc_train.jsonl"
    if cc.exists():
        train += [json.loads(line) for line in open(cc, encoding="utf-8")]
    R.shuffle(train)
    for name, rows in [("train", train), ("val", val)]:
        with open(ROOT / "data" / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("train", len(train), dict(Counter(r["source"] for r in train)))
    print("val", len(val))


if __name__ == "__main__":
    main()
