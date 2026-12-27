"""HumanEval pass@1 (greedy) with the model working as the full agent (it may test code with run_python).

HumanEval is never used for training. Usage:
  python eval/humaneval.py --server http://127.0.0.1:8090 --label rio
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.agent import Agent  # noqa: E402
from eval.codecheck import final_code, passes  # noqa: E402


def solve(agent: Agent, row) -> dict:
    msgs = [{"role": "user", "content": "Complete this Python function and give the full implementation.\n\n"
                                        f"```python\n{row.prompt}```"}]
    final = ""
    try:
        for ev in agent.run(msgs):
            if ev["type"] == "done":
                final = ev["content"]
    except Exception as exc:
        final = f"ERROR {exc}"
    code = final_code(final) or ""
    imports = "\n".join(line for line in row.prompt.splitlines() if line.startswith(("import ", "from ")))
    ok = bool(code) and passes(imports + "\n" + code, row.test + f"\ncheck({row.entry_point})")
    return {"task": row.task_id, "pass": ok, "used_tools": sum(1 for m in msgs if m["role"] == "tool"),
            "final": final}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--label", required=True)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    df = pd.read_parquet(ROOT / "data/raw/humaneval/openai_humaneval/test-00000-of-00001.parquet")
    agent = Agent(server=args.server, temperature=0.0)
    with ThreadPoolExecutor(args.workers) as pool:
        res = list(pool.map(lambda r: solve(agent, r), [r for _, r in df.iterrows()]))
    n_pass = sum(r["pass"] for r in res)
    tested = sum(r["used_tools"] > 0 for r in res)
    print(f"{args.label}: HumanEval pass@1 {n_pass}/{len(res)} = {n_pass / len(res):.1%}  "
          f"(tested its code with run_python on {tested}/{len(res)})")
    (ROOT / "eval" / f"humaneval_{args.label}.json").write_text(json.dumps(
        {"label": args.label, "passed": n_pass, "total": len(res), "tested": tested, "results": res},
        indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
