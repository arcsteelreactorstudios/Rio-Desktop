"""Score a model (served by llama-server) on eval/cases.py.

Usage: python eval/run_eval.py --server http://127.0.0.1:8090 --label finetuned
Writes eval/results_<label>.json and prints a per-case and overall score.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.agent import Agent, parse_output  # noqa: E402
from eval.cases import CASES  # noqa: E402


def score(case: dict, msg: dict) -> tuple[bool, str]:
    calls = msg.get("tool_calls", [])
    if msg.get("invalid_tool_calls"):
        return False, "invalid tool-call JSON"
    names = {c["function"]["name"] for c in calls}
    expect = case["expect"]
    allowed = [None] if expect is None else expect
    if not calls:
        if None not in allowed:
            return False, "answered without the expected tool"
        hits = case.get("answer_contains")
        if hits and not any(h.lower() in msg["content"].lower() for h in hits):
            return False, f"answer missing any of {hits}"
        return True, "answered directly"
    if not any(s is not None and names == s for s in allowed):
        return False, f"called {sorted(names)}, expected {expect}"
    if len(calls) < case.get("min_calls", 1):
        return False, f"only {len(calls)} call(s), expected >= {case['min_calls']}"
    for c in calls:
        for arg, subs in case.get("args", {}).get(c["function"]["name"], {}).items():
            val = json.dumps(c["function"]["arguments"].get(arg, "")).lower()
            missing = [s for s in subs if s.lower() not in val]
            if missing:
                return False, f"{c['function']['name']}.{arg} missing {missing}"
    return True, f"called {sorted(names)}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--label", required=True)
    args = ap.parse_args()
    agent = Agent(server=args.server, temperature=0.0)
    results, passed = [], 0
    for case in CASES:
        raw = agent.complete(case["msgs"], max_new=700)
        msg = parse_output(raw, agent.tool_schemas)
        ok, why = score(case, msg)
        passed += ok
        results.append({"id": case["id"], "pass": ok, "why": why, "output": raw})
        print(f"{'PASS' if ok else 'FAIL'}  {case['id']:<18} {why}", flush=True)
    print(f"\n{args.label}: {passed}/{len(CASES)} = {passed / len(CASES):.1%}")
    out = ROOT / "eval" / f"results_{args.label}.json"
    out.write_text(json.dumps({"label": args.label, "passed": passed, "total": len(CASES), "results": results},
                              indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
