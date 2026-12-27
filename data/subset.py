"""Pick a training slice that fits a free Colab session for the 9B base (~5.5 ms per token on a T4).

Generic Hermes tool-calling rows are dropped (Qwen3.5-9B already calls tools well); identity/personality and
self-tested coding rows are all kept; Claude Code and Rio-tool rows are sampled evenly per source.

    python data/subset.py [--cc 70] [--frac 0.45]   data/train.jsonl -> data/train_9b.jsonl
    round 2 (self-improvement + a little replay of everything else):
    python data/subset.py --cc 9 --frac 0.06 --keep-all self_rft --out data/train_r2.jsonl
"""
import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DROP = {"hermes"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", type=int, default=70, help="Claude Code transcripts to keep")
    ap.add_argument("--frac", type=float, default=0.45, help="share of each other source to keep")
    ap.add_argument("--keep-all", default="s_identity,code_mbpp,code_oci,self_rft",
                    help="sources kept whole (comma-separated)")
    ap.add_argument("--out", default=str(ROOT / "data" / "train_9b.jsonl"))
    a = ap.parse_args()
    keep_all = set(a.keep_all.split(","))
    R = random.Random(5)
    by = defaultdict(list)
    for line in open(ROOT / "data" / "train.jsonl", encoding="utf-8"):
        r = json.loads(line)
        by[r["source"]].append(r)
    out = []
    for src, rows in by.items():
        R.shuffle(rows)
        if src in DROP:
            continue
        if src == "claude_code":     # even mix of bugfix / implement / explore scenarios
            kinds = defaultdict(list)
            for r in rows:
                kinds[r["scenario"].split("_")[0]].append(r)
            per = a.cc // len(kinds)
            out += [r for k in kinds.values() for r in k[:per]]
        else:
            out += rows if src in keep_all else rows[:max(4, round(len(rows) * a.frac))]
    R.shuffle(out)
    with open(a.out, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(len(out), "rows ->", a.out, dict(Counter(r["source"] for r in out)))


if __name__ == "__main__":
    main()
