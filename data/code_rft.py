"""Rejection-sampling fine-tuning (RFT) data for coding.

For each programming problem (with hidden unit tests), the base model works as the
full agent: it may write code, test it with run_python (really executed), fix it,
and give a final answer. The final answer's code is then run against the HIDDEN
tests; only passing trajectories are kept. Training on its own verified successes
makes the model more reliable at coding and teaches the write -> test -> fix habit: only trajectories in which
the model tested its own code (run_python with asserts) before answering are kept.

Self-improvement: run it again against Rio itself (--server = Rio, --seed = fresh problems, --out a new file) and
train on the result. Rio's own verified, self-tested solutions, including the ones where it caught and fixed its
own bug, become its next training round.

Problems: MBPP (cc-by-4.0) + OpenCodeInstruct (cc-by-4.0, only problems whose reference
solution passed every test). HumanEval is never used here; it is the held-out benchmark.

Usage: python data/code_rft.py [--n-oci 450] [--n-mbpp 350] [--workers 6]  -> data/code_rft.jsonl
       python data/code_rft.py --seed 4 --source self_rft --out data/self_rft.jsonl --server $RIO_GEN_SERVER  (self-improvement)
(needs the base-model llama-server on :8091, see distill.py)
"""
from __future__ import annotations

import argparse
import os
import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.agent import Agent  # noqa: E402
from eval.codecheck import final_code, passes  # noqa: E402

R = random.Random(11)


def load_problems(n_oci: int, n_mbpp: int, seed: int = 3) -> list[dict]:
    probs = []
    oci = pd.read_parquet(ROOT / "data/raw/oci/data/train-00007-of-00050.parquet")
    oci = oci[(oci.average_test_score == 1.0) & (oci.input.str.len() < 2500)].sample(n_oci, random_state=seed)
    for _, r in oci.iterrows():
        tests = json.loads(r.unit_tests) if isinstance(r.unit_tests, str) else list(r.unit_tests)
        probs.append({"src": "oci", "prompt": r.input.strip(), "tests": "\n".join(t.strip() for t in tests)})
    mbpp = pd.concat([pd.read_parquet(ROOT / f"data/raw/mbpp/full/{s}-00000-of-00001.parquet")
                      for s in ("train", "validation", "test", "prompt")]).sample(n_mbpp, random_state=seed)
    for _, r in mbpp.iterrows():
        tl = list(r.test_list)
        probs.append({"src": "mbpp", "prompt": f"{r.text}\nYour code should pass this test:\n{tl[0]}",
                      "tests": (r.test_setup_code or "") + "\n" + "\n".join(tl)})
    R.shuffle(probs)
    return probs


# Generation-time hint, removed before saving (prompt distillation): the trained model
# learns to test its code without being told to.
HINT = ("\n\n(Work method: write your solution, then call run_python to test it on the examples above plus "
        "a few edge cases of your own, using assert statements. If a test fails, find the bug, fix it and run the "
        "tests again. Then give the final code in one ```python block, with a short explanation that says what "
        "you tested.)")


def attempt(agent: Agent, prob: dict) -> tuple[list[dict] | None, dict]:
    msgs = [{"role": "user", "content": prob["prompt"] + HINT}]
    final = ""
    for ev in agent.run(msgs):
        if ev["type"] == "done":
            final = ev["content"]
    msgs[0]["content"] = prob["prompt"]
    code = final_code(final)
    runs = [tc["function"] for m in msgs for tc in m.get("tool_calls") or [] if tc["function"]["name"] == "run_python"]
    tested = any("assert" in json.dumps(f["arguments"]) for f in runs)        # it checked its own code
    fixed = any(m["role"] == "tool" and ("Error" in m["content"] or "Traceback" in m["content"]) for m in msgs)
    ok = bool(code) and tested and passes(code, prob["tests"])
    return (msgs if ok else None), {"tested": tested, "fixed": fixed, "has_code": bool(code), "ok": ok, "final": final}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-oci", type=int, default=450)
    ap.add_argument("--n-mbpp", type=int, default=350)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--attempts", type=int, default=2)
    ap.add_argument("--out", default=str(ROOT / "data" / "code_rft.jsonl"))
    ap.add_argument("--server", default=os.environ.get("RIO_GEN_SERVER", "http://127.0.0.1:8091"))
    ap.add_argument("--start", type=int, default=0, help="resume: skip problems already attempted (appends)")
    ap.add_argument("--source", help="source tag for kept rows (default code_<dataset>)")
    ap.add_argument("--seed", type=int, default=3, help="problem sample; a new seed gives fresh problems")
    args = ap.parse_args()

    probs = load_problems(args.n_oci, args.n_mbpp, args.seed)
    done_prompts = set()
    for f in {Path(args.out)} if args.start else set():
        done_prompts |= {json.loads(l)["messages"][0]["content"] for l in open(f, encoding="utf-8")} if f.exists() else set()
    rft = ROOT / "data" / "code_rft.jsonl"                 # never re-solve problems already in the training set
    if rft.exists() and Path(args.out).resolve() != rft.resolve():
        done_prompts |= {json.loads(l)["messages"][0]["content"] for l in open(rft, encoding="utf-8")}
    probs = [p for p in probs[args.start:] if p["prompt"] not in done_prompts]
    agent = Agent(server=args.server, temperature=0.7)
    lock, stats, t0 = threading.Lock(), {"done": 0, "kept": 0, "first_try": 0, "tested": 0, "self_fixed": 0}, time.time()
    out = open(args.out, "a" if args.start else "w", encoding="utf-8")

    def work(prob):
        for k in range(args.attempts):
            try:
                traj, info = attempt(agent, prob)
            except Exception as exc:  # server hiccup / overlong context: count as a failed attempt
                traj, info = None, {"tested": False, "ok": False, "err": str(exc)[:80]}
            if traj:
                with lock:
                    stats["kept"] += 1
                    stats["first_try"] += k == 0
                    stats["tested"] += info["tested"]
                    stats["self_fixed"] += info["fixed"]
                    out.write(json.dumps({"source": args.source or f"code_{prob['src']}", "messages": traj}, ensure_ascii=False) + "\n")
                    out.flush()
                break
        with lock:
            stats["done"] += 1
            if stats["done"] % 20 == 0 or stats["done"] == len(probs):
                el = time.time() - t0
                print(f"{stats['done']}/{len(probs)}  kept {stats['kept']}  first-try pass {stats['first_try']}  "
                      f"caught+fixed own bug {stats['self_fixed']}  {el / 60:.0f} min, eta "
                      f"{(len(probs) - stats['done']) * el / stats['done'] / 60:.0f} min", flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, probs))
    out.close()
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
