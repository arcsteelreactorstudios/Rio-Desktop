"""Training data for sub-agents (delegate_task) with verified answers.

Each example: the user asks for 2-3 independent pieces of real work (write + test code to find an exact
number). The main agent launches one delegate_task per piece IN ONE TURN; every sub-agent really runs
(base model + real tools on the generation server) and its report must contain the ground truth.
Some examples then need the results in a follow-up call (write_file), teaching that dependent calls
wait for results. The final answer must contain every ground-truth value.
Verified sub-agent conversations are kept as examples too (source "subagent").

Usage: RIO_GEN_SERVER=... RIO_SERVER_KEY=... python data/build_delegate.py --n 120
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.agent import Agent  # noqa: E402

R = random.Random(11)


def _digits(n):
    return [int(c) for c in str(n)]


def _is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


def _collatz_len(n, memo={1: 1}):
    path = []
    while n not in memo:
        path.append(n)
        n = n // 2 if n % 2 == 0 else 3 * n + 1
    k = memo[n]
    for m in reversed(path):
        k += 1
        memo[m] = k
    return memo[path[0]] if path else k


def _happy(n):
    seen = set()
    while n != 1 and n not in seen:
        seen.add(n)
        n = sum(d * d for d in _digits(n))
    return n == 1


# (description template, ground-truth function, parameter sampler)
TASKS = [
    ("how many Harshad numbers (divisible by the sum of their digits) there are from 1 to {N}",
     lambda N: sum(1 for k in range(1, N + 1) if k % sum(_digits(k)) == 0), lambda: {"N": R.choice([500, 1000, 5000, 10000, 20000])}),
    ("how many happy numbers there are from 1 to {N}",
     lambda N: sum(1 for k in range(1, N + 1) if _happy(k)), lambda: {"N": R.choice([100, 500, 1000, 5000])}),
    ("how many palindromic primes there are below {N}",
     lambda N: sum(1 for k in range(2, N) if str(k) == str(k)[::-1] and _is_prime(k)), lambda: {"N": R.choice([1000, 10000, 100000])}),
    ("which starting number below {N} produces the longest Collatz sequence",
     lambda N: max(range(1, N), key=_collatz_len), lambda: {"N": R.choice([1000, 10000, 50000, 100000])}),
    ("the sum of all Armstrong (narcissistic) numbers below {N}",
     lambda N: sum(k for k in range(1, N) if k == sum(d ** len(str(k)) for d in _digits(k))), lambda: {"N": R.choice([1000, 10000, 100000])}),
    ("how many {d}-digit numbers have digits that sum to {s}",
     lambda d, s: sum(1 for k in range(10 ** (d - 1), 10 ** d) if sum(_digits(k)) == s),
     lambda: {"d": R.choice([3, 4, 5]), "s": R.randint(5, 20)}),
    ("the number of ways to make {amt} cents from coins of 1, 5, 10 and 25 cents",
     lambda amt: (lambda w: [w.__setitem__(a, w[a] + w[a - c]) for c in (1, 5, 10, 25) for a in range(c, amt + 1)] and w[amt])([1] + [0] * amt),
     lambda: {"amt": R.choice([50, 75, 100, 137, 200, 250])}),
    ("how many twin prime pairs (p, p+2) there are with p + 2 below {N}",
     lambda N: sum(1 for p in range(2, N - 2) if _is_prime(p) and _is_prime(p + 2)), lambda: {"N": R.choice([1000, 10000, 50000])}),
    ("the sum of all numbers below {N} that are multiples of {a} or {b}",
     lambda N, a, b: sum(k for k in range(N) if k % a == 0 or k % b == 0),
     lambda: {"N": R.choice([1000, 5000, 12345]), "a": R.choice([3, 4, 7]), "b": R.choice([5, 11, 13])}),
    ("the number of trailing zeros in {n}!",
     lambda n: sum(n // 5 ** i for i in range(1, 12)), lambda: {"n": R.choice([100, 523, 1000, 2026, 10000])}),
    ("how many integers from 1 to {N} have exactly {k} divisors",
     lambda N, k: sum(1 for m in range(1, N + 1) if sum(1 for d in range(1, int(m ** .5) + 1) if m % d == 0) * 2
                      - (int(m ** .5) ** 2 == m) == k),
     lambda: {"N": R.choice([1000, 5000]), "k": R.choice([4, 6, 8])}),
]

EXPLICIT = ["Use sub-agents in parallel for this.", "Split it across parallel sub-agents.",
            "Delegate these to sub-agents so they run at the same time.", "Run these in parallel with sub-agents."]
OPENERS = ["I need a few things worked out:", "Can you figure these out for me?", "Some quick questions:",
           "Please compute these:", "Help me with these number puzzles:", "I'm comparing some sequences. Find:"]
LOCK = threading.Lock()


def make_task():
    desc, fn, sample = R.choice(TASKS)
    p = sample()
    return {"desc": desc.format(**p), "answer": fn(**p)}


def sub_prompt(t):
    return (f"Find {t['desc']}. Write Python that computes it and PRINTS the result, run it with run_python, "
            f"and report the exact number from the output.")


def run_sub(server, tok, t):
    for attempt in range(3):
        sub = Agent(server, sub_agents=False, tok=tok, temperature=0.3 if attempt == 0 else 0.7)
        msgs = [{"role": "user", "content": sub_prompt(t)}]
        report, used = "", []
        for ev in sub.run(msgs):
            if ev["type"] == "tool_call":
                used.append(ev["name"])
            elif ev["type"] == "done":
                report = ev["content"]
        if str(t["answer"]) in report.replace(",", "") and used:
            return msgs, json.dumps({"report": report, "tools_used": used}, ensure_ascii=False)
    return None, None


def example(server, tok, i, out_main, out_sub):
    tasks, k = [], R.choice([2, 2, 3])
    while len(tasks) < k:
        t = make_task()
        if all(t["desc"] != x["desc"] for x in tasks):
            tasks.append(t)
    save = R.random() < 0.3
    lines = "\n".join(f"{j + 1}. {t['desc'][0].upper() + t['desc'][1:]}" for j, t in enumerate(tasks))
    user = f"{R.choice(OPENERS)}\n{lines}"
    if save:
        user += "\nThen save the results to results.md in my workspace."
    if R.random() < 0.5:
        user += " " + R.choice(EXPLICIT)
    subs = [run_sub(server, tok, t) for t in tasks]
    if any(s[0] is None for s in subs):
        return False
    calls = [{"type": "function", "function": {"name": "delegate_task", "arguments": {"task": sub_prompt(t)}}}
             for t in tasks]
    msgs = [{"role": "user", "content": user},
            {"role": "assistant", "content": R.choice(["", "", f"I'll run {len(tasks)} sub-agents in parallel, one per question."]),
             "tool_calls": calls}]
    msgs += [{"role": "tool", "content": res} for _, res in subs]
    if save:
        body = "# Results\n\n" + "\n".join(f"- {t['desc'][0].upper() + t['desc'][1:]}: **{t['answer']}**" for t in tasks) + "\n"
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {
                     "name": "write_file", "arguments": {"path": "results.md", "content": body}}}]},
                 {"role": "tool", "content": json.dumps({"path": "results.md", "bytes_written": len(body.encode())})}]
    main = Agent(server, tok=tok, temperature=0.3)
    for attempt in range(3):
        main.temperature = 0.3 if attempt == 0 else 0.7
        text = main.complete(msgs, max_new=700)
        if "<tool_call>" not in text and all(str(t["answer"]) in text.replace(",", "") for t in tasks):
            break
    else:
        return False
    msgs.append({"role": "assistant", "content": text.strip()})
    with LOCK:
        with open(out_main, "a", encoding="utf-8") as f:
            f.write(json.dumps({"source": "s_delegate", "messages": msgs}, ensure_ascii=False) + "\n")
        with open(out_sub, "a", encoding="utf-8") as f:
            for sm, _ in subs:
                f.write(json.dumps({"source": "s_subagent", "messages": sm}, ensure_ascii=False) + "\n")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    server = os.environ.get("RIO_GEN_SERVER", "http://127.0.0.1:8091")
    tok = Agent(server).tok
    out_main, out_sub = ROOT / "data" / "delegate.jsonl", ROOT / "data" / "subagent.jsonl"
    done = [0, 0]

    def job(i):
        try:
            ok = example(server, tok, i, out_main, out_sub)
        except Exception as exc:
            print(f"[{i}] error {exc}", flush=True)
            ok = False
        with LOCK:
            done[0] += 1
            done[1] += ok
            if done[0] % 5 == 0:
                print(f"{done[0]}/{args.n} kept {done[1]}", flush=True)
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(job, range(args.n)))
    print(f"done: kept {done[1]}/{args.n}")


if __name__ == "__main__":
    main()
