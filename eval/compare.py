"""Rio vs base: one table from eval/results_*.json, eval/humaneval_*.json and eval/bench_*.json.

For every benchmark it reports both scores, the change, and the paired flips (items only Rio solved / only the base
solved) with an exact McNemar p-value, so a real change can be told apart from noise.

Usage: python eval/compare.py [--a base] [--b rio]   -> prints the table and writes eval/COMPARISON.md
"""
from __future__ import annotations

import argparse
import json
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
NAMES = {"tools": "Rio tool suite (59 hand-written cases)", "humaneval": "HumanEval pass@1 (coding, agent)",
         "gsm8k": "GSM8K (maths)", "mmlu": "MMLU (knowledge)", "arc": "ARC-Challenge (reasoning)",
         "ifeval": "IFEval prompt-strict (instructions)", "bfcl": "BFCL v3 (unseen tools)",
         "cc": "Claude Code next action (15 cases)"}


def load(label: str) -> dict:
    """task -> list of (item id, pass) plus extra numbers."""
    out = {}
    p = EVAL / f"results_{label}.json"
    if p.exists():
        out["tools"] = {"items": [(r["id"], r["pass"]) for r in json.loads(p.read_text(encoding="utf-8"))["results"]]}
    p = EVAL / f"humaneval_{label}.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        out["humaneval"] = {"items": [(r["task"], r["pass"]) for r in d["results"]],
                            "extra": {"tested its code": d["tested"] / d["total"]}}
    p = EVAL / f"bench_{label}.json"
    if p.exists():
        for name, t in json.loads(p.read_text(encoding="utf-8"))["tasks"].items():
            extra = {}
            if "instr_score" in t:
                extra["instruction-level"] = t["instr_score"]
            for c, v in (t.get("by_cat") or {}).items():
                extra[c] = v
            ids = [(f"{r.get('cat', '')}{r['id']}", r["pass"]) for r in t["results"]]
            out[name] = {"items": ids, "extra": extra, "errors": t.get("errors", 0)}
    return out


def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value for b vs c discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="base")
    ap.add_argument("--b", default="rio")
    args = ap.parse_args()
    A, B = load(args.a), load(args.b)
    lines = [f"| Benchmark | {args.a} | {args.b} | change | only {args.b} solved | only {args.a} solved | p |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    detail = []
    for task, title in NAMES.items():
        if task not in A or task not in B:
            continue
        a, b = dict(A[task]["items"]), dict(B[task]["items"])
        common = [k for k in a if k in b]
        sa = sum(a[k] for k in common) / len(common)
        sb = sum(b[k] for k in common) / len(common)
        gain = [k for k in common if b[k] and not a[k]]
        loss = [k for k in common if a[k] and not b[k]]
        p = mcnemar(len(gain), len(loss))
        lines.append(f"| {title} (n={len(common)}) | {sa:.1%} | {sb:.1%} | {100 * (sb - sa):+.1f} pts | "
                     f"{len(gain)} | {len(loss)} | {p:.3f} |")
        for key in A[task].get("extra", {}):
            if key in B[task].get("extra", {}):
                ea, eb = A[task]["extra"][key], B[task]["extra"][key]
                lines.append(f"| &nbsp;&nbsp;{key} | {ea:.1%} | {eb:.1%} | {100 * (eb - ea):+.1f} pts | | | |")
        if task in ("tools", "cc"):
            detail.append(f"- {title}: {args.b} gained {', '.join(gain) or 'none'}; lost {', '.join(loss) or 'none'}")
    md = "\n".join(lines) + ("\n\nCase-level changes:\n" + "\n".join(detail) if detail else "")
    print(md)
    (EVAL / "COMPARISON.md").write_text(f"# {args.b} vs {args.a}\n\n" + md + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
