"""Fill the answer placeholders in data/skeletons.jsonl with answers written by the base model.

This is rejection-sampled self-distillation: the base model writes each final answer
given the (correct) tool calls and results, and an answer is rejected when it
 - tries to call a tool where a final answer is required,
 - is cut off (no end-of-turn),
 - or misses a value it must contain (e.g. the exact calculator/python result).
A conversation with any rejected answer is dropped.

Generation runs on a llama.cpp server hosting the base model (Q8 GGUF), which is
~5x faster than bitsandbytes on this GPU. Prompts are rendered with the HF chat
template, so they are byte-identical to what training uses. Start the server first:
  llama-server -m models/gguf/Qwen3-4B-Instruct-2507-Q8_0.gguf -dev Vulkan1 -ngl 99 -c 19200 -np 6 -fa on --port 8091

Usage: python data/distill.py [--limit N] [--workers 6]  -> data/distilled.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from transformers import AutoTokenizer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.prompt import SYSTEM_PROMPT  # noqa: E402
from agent.tools import TOOL_SCHEMAS  # noqa: E402

BASE = ROOT / "models" / "Qwen3-4B-Instruct-2507"
import os
SERVER = os.environ.get("RIO_GEN_SERVER", "http://127.0.0.1:8091").rstrip("/") + "/completion"


def ok(text: str, finished: bool, must: list[str]) -> bool:
    if not finished or not text.strip() or "<tool_call>" in text or "<tool_response>" in text:
        return False
    flat = text.replace(",", "")
    return all(m in text or m.replace(",", "") in flat for m in must if m)


def generate(prompt: str, max_new: int) -> tuple[str, bool]:
    key = os.environ.get("RIO_SERVER_KEY")
    r = requests.post(SERVER, timeout=600, headers={"Authorization": f"Bearer {key}"} if key else None, json={
        "prompt": prompt, "n_predict": max_new, "temperature": 0.7, "top_p": 0.8, "top_k": 20,
        "stop": ["<|im_end|>"], "cache_prompt": True})
    r.raise_for_status()
    out = r.json()
    return out["content"].strip(), out.get("stop_type") in ("eos", "word")


def distill_row(row: dict, tok, max_new: int) -> tuple[dict | None, int]:
    """Fill every placeholder of one conversation in order; None if any answer is rejected."""
    msgs, gen_chars = list(row["messages"]), 0
    for idx, m in enumerate(msgs):
        if not m.get("distill"):
            continue
        prompt = tok.apply_chat_template([{"role": "system", "content": SYSTEM_PROMPT}] + msgs[:idx],
                                         tools=TOOL_SCHEMAS, tokenize=False, add_generation_prompt=True)
        try:
            text, finished = generate(prompt, max_new)
        except requests.HTTPError:   # e.g. conversation longer than a server slot's context
            return None, gen_chars
        gen_chars += len(text)
        if not ok(text, finished, m.get("must_contain", [])):
            return None, gen_chars
        msgs[idx] = {"role": "assistant", "content": text}
    return {"source": row["source"], "messages": msgs}, gen_chars


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-new", type=int, default=500)
    ap.add_argument("--start", type=int, default=0, help="resume: skip rows already processed (appends)")
    args = ap.parse_args()

    rows = [json.loads(line) for line in open(ROOT / "data" / "skeletons.jsonl", encoding="utf-8")]
    if args.limit:
        rows = rows[:args.limit]
    rows = rows[args.start:]
    tok = AutoTokenizer.from_pretrained(BASE)
    out_path = ROOT / "data" / "distilled.jsonl"
    t0, kept, chars = time.time(), 0, 0
    with ThreadPoolExecutor(args.workers) as pool, out_path.open("a" if args.start else "w", encoding="utf-8") as f:
        for i, (result, n) in enumerate(pool.map(lambda r: distill_row(r, tok, args.max_new), rows), 1):
            chars += n
            if result:
                kept += 1
                f.write(json.dumps(result, ensure_ascii=False) + "\n")
            if i % 25 == 0 or i == len(rows):
                el = time.time() - t0
                print(f"{i}/{len(rows)} kept {kept}  ~{chars / 4 / el:.0f} tok/s  "
                      f"{el / 60:.1f} min, eta {(len(rows) - i) * el / i / 60:.0f} min", flush=True)
    print(f"kept {kept}/{len(rows)} -> {out_path}")


if __name__ == "__main__":
    main()
