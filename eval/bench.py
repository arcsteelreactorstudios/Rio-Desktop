"""Benchmark suite for comparing Rio with the untouched base model (both served as GGUF by llama-server).

Every task renders prompts the same way for both models (Qwen3.5 template, thinking off, greedy decoding), so
the only difference between the two runs is the fine-tuning.

  gsm8k   grade-school maths word problems (exact final number)                     general reasoning
  mmlu    57-subject multiple choice knowledge test                                  general knowledge
  arc     ARC-Challenge science multiple choice                                      general reasoning
  ifeval  verifiable formatting instructions ("no commas", "3 bullet points", ...)   instruction following
  bfcl    Berkeley Function Calling Leaderboard v3: simple, multiple, parallel,
          parallel_multiple, irrelevance; tools Rio never saw in training            function calling
  cc      Claude Code next-action cases with the real Claude Code tools and prompt   driving Claude Code

Rio's own tool suite (eval/run_eval.py) and HumanEval (eval/humaneval.py) are run separately.

Usage: python eval/bench.py --server http://127.0.0.1:8090 --label rio [--tasks gsm8k,mmlu] [--workers 4]
Writes eval/bench_<label>.json.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent.agent import Agent, parse_output  # noqa: E402

DATA = ROOT / "data" / "raw" / "bench"
NEUTRAL = "You are a helpful assistant."
SIZES = {"gsm8k": 300, "mmlu": 500, "arc": 400, "ifeval": 300, "bfcl": 100}     # bfcl: per category


def sample(df: pd.DataFrame, n: int) -> pd.DataFrame:
    return df.sample(n=min(n, len(df)), random_state=0) if n else df


# ---------------------------------------------------------------- general (no tools)
def gsm8k(agent: Agent, n: int):
    df = sample(pd.read_parquet(DATA / "gsm8k.parquet"), n)

    def one(r):
        out = agent.complete([{"role": "user", "content": r.question + "\n\nSolve this step by step, then give "
                               "the final answer on the last line as 'Answer: <number>'."}], max_new=900)
        gold = float(r.answer.split("####")[-1].strip().replace(",", ""))
        m = re.findall(r"Answer:\s*\**\s*\$?\s*(-?[\d,]*\.?\d+)", out) or re.findall(r"-?[\d,]*\.?\d+", out)
        try:
            ok = bool(m) and abs(float(m[-1].replace(",", "")) - gold) < 1e-6
        except ValueError:
            ok = False
        return {"id": r.question[:60], "pass": ok, "output": out[-300:]}
    return df, one


def choice_prompt(question: str, labels: list[str], texts: list[str], subject: str = "") -> str:
    head = f"The following is a multiple choice question{' about ' + subject if subject else ''}.\n\n"
    opts = "\n".join(f"{lab}. {t}" for lab, t in zip(labels, texts))
    return f"{head}{question}\n{opts}\n\nAnswer with only the letter ({', '.join(labels)})."


def first_letter(out: str, labels: list[str]) -> str | None:
    m = re.search(r"\b([" + "".join(labels) + r"])\b", out)
    return m.group(1) if m else None


def mmlu(agent: Agent, n: int):
    df = sample(pd.read_parquet(DATA / "mmlu.parquet"), n)

    def one(r):
        labels = list("ABCD")
        out = agent.complete([{"role": "user", "content": choice_prompt(
            r.question, labels, list(r.choices), r.subject.replace("_", " "))}], max_new=16)
        return {"id": r.subject, "pass": first_letter(out, labels) == labels[int(r.answer)], "output": out}
    return df, one


def arc(agent: Agent, n: int):
    df = sample(pd.read_parquet(DATA / "arc.parquet"), n)

    def one(r):
        labels = [chr(65 + i) for i in range(len(r.choices["text"]))]
        gold = labels[list(r.choices["label"]).index(r.answerKey)]
        out = agent.complete([{"role": "user", "content": choice_prompt(r.question, labels, list(r.choices["text"]))}],
                             max_new=16)
        return {"id": r.id, "pass": first_letter(out, labels) == gold, "output": out}
    return df, one


def _ifeval_registry():
    """lm-eval's IFEval checkers, loaded without importing the rest of lm-eval (which needs many extras)."""
    import importlib.util
    base = Path(importlib.util.find_spec("lm_eval").submodule_search_locations[0])
    for name, p in [("lm_eval", base), ("lm_eval.tasks", base / "tasks"), ("lm_eval.tasks.ifeval", base / "tasks/ifeval")]:
        if name not in sys.modules or not hasattr(sys.modules[name], "__path__"):
            m = types.ModuleType(name)
            m.__path__ = [str(p)]
            sys.modules[name] = m
    from lm_eval.tasks.ifeval import instructions_registry
    return instructions_registry.INSTRUCTION_DICT


def ifeval(agent: Agent, n: int):
    reg = _ifeval_registry()
    df = sample(pd.read_parquet(DATA / "ifeval.parquet"), n)

    def one(r):
        out = agent.complete([{"role": "user", "content": r.prompt}], max_new=1500)
        oks = []
        for iid, kw in zip(r.instruction_id_list, r.kwargs):
            kw = json.loads(kw) if isinstance(kw, str) else kw
            ins = reg[iid](iid)
            ins.build_description(**{k: v for k, v in kw.items() if v is not None})
            args = ins.get_instruction_args()
            if args and "prompt" in args:
                ins.build_description(prompt=r.prompt)
            oks.append(bool(out.strip()) and bool(ins.check_following(out)))
        return {"id": int(r.key), "pass": all(oks), "instr_pass": sum(oks), "instr_total": len(oks),
                "output": out[:400]}
    return df, one


# ---------------------------------------------------------------- BFCL
def _schema(t):
    """BFCL uses Python-ish type names; map them to JSON schema."""
    if isinstance(t, dict):
        out = {k: _schema(v) for k, v in t.items()}
        if "type" in out and isinstance(out["type"], str):
            out["type"] = {"dict": "object", "float": "number", "tuple": "array", "any": "string"}.get(out["type"],
                                                                                                    out["type"])
        return out
    if isinstance(t, list):
        return [_schema(x) for x in t]
    return t


def _norm(v):
    if isinstance(v, str):
        return re.sub(r"[ ,./\-_*^'\"]", "", v.lower())
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


def _call_ok(pred: dict, gold: dict) -> bool:
    (gname, gparams), = gold.items()
    if pred["name"] != gname:
        return False
    args = pred["arguments"] or {}
    if any(k not in gparams for k in args):
        return False
    for k, allowed in gparams.items():
        if k not in args:
            if "" not in allowed:
                return False
            continue
        if _norm(args[k]) not in [_norm(a) for a in allowed if a != ""]:
            return False
    return True


def bfcl(agent: Agent, n: int):
    rows = []
    for cat in ["simple", "multiple", "parallel", "parallel_multiple", "irrelevance"]:
        qs = [json.loads(l) for l in open(DATA / f"bfcl/BFCL_v3_{cat}.json", encoding="utf-8")]
        gold = {} if cat == "irrelevance" else {
            g["id"]: g["ground_truth"] for g in map(json.loads, open(DATA / f"bfcl/possible_answer/BFCL_v3_{cat}.json",
                                                                       encoding="utf-8"))}
        for q in random.Random(0).sample(qs, min(n, len(qs))):
            rows.append({"cat": cat, "id": q["id"], "msgs": q["question"][0], "tools": q["function"],
                         "gold": gold.get(q["id"])})
    df = [types.SimpleNamespace(**r) for r in rows]

    def one(r):
        schemas = [{"type": "function", "function": _schema(f)} for f in r.tools]
        sub = Agent(agent.server, NEUTRAL, tool_schemas=schemas, temperature=0.0, sub_agents=False, tok=agent.tok)
        out = sub.complete(list(r.msgs), max_new=700)
        calls = [c["function"] for c in parse_output(out, schemas).get("tool_calls", [])]
        if r.cat == "irrelevance":
            ok = not calls
        else:
            left, ok = list(calls), len(calls) == len(r.gold)
            for g in r.gold if ok else []:
                hit = next((c for c in left if _call_ok(c, g)), None)
                if hit is None:
                    ok = False
                    break
                left.remove(hit)
        return {"id": r.id, "cat": r.cat, "pass": ok, "output": out[:500]}
    return df, one


# ---------------------------------------------------------------- Claude Code next action
CC_CWD = r"C:\Users\dev\Projects\shopapp"


def _cc_setup():
    row = json.loads(open(ROOT / "data" / "cc_train.jsonl", encoding="utf-8").readline())
    m = row["messages"]
    env = re.sub(r"Primary working directory: .*", "Primary working directory: " + CC_CWD.replace("\\", "\\\\"),
                 m[2]["content"])
    return m[0]["content"], m[1]["content"][0]["text"], env, row["tools"]


def _p(name):
    return CC_CWD + "\\" + name


def cc_cases():
    def call(name, **a):
        return {"type": "function", "function": {"name": name, "arguments": a}}

    def asst(*calls, text=""):
        return {"role": "assistant", "content": text, "tool_calls": list(calls)}

    def tool(c):
        return {"role": "tool", "content": c}

    inv = "1\tdef total_price(items, tax_rate):\n2\t    subtotal = sum(i['price'] * i['qty'] for i in items)\n" \
          "3\t    tax = subtotal * tax_rate\n4\t    return subtotal - tax\n"
    tst = "1\tfrom inventory import total_price\n2\t\n3\tdef test_total():\n4\t    items = [{'price': 10, 'qty': 2}]\n" \
          "5\t    assert total_price(items, 0.5) == 30\n"
    fail = "F\n===== FAILURES =====\n___ test_total ___\n    assert total_price(items, 0.5) == 30\nE   assert 10.0 == 30\n" \
           "1 failed in 0.05s"
    fix_task = "test_inventory.py is failing. Find the bug in inventory.py and fix it."
    read2 = asst(call("Read", file_path=_p("inventory.py")), call("Read", file_path=_p("test_inventory.py")),
                 text="Let me read the code and the test.")
    edit = asst(call("Edit", file_path=_p("inventory.py"), old_string="    return subtotal - tax",
                     new_string="    return subtotal + tax"), text="The tax is subtracted instead of added.")
    fixed_hist = [read2, tool(inv), tool(tst), edit, tool(f"The file {_p('inventory.py')} has been updated successfully.")]
    return [
        # task -> expected next action. names: allowed tools; must: tools that must appear; min_calls; args: substrings
        {"id": "parallel_read", "task": fix_task, "hist": [], "names": {"Read", "Bash", "Grep", "Glob"},
         "must": {"Read"}, "min_calls": 2},
        {"id": "find_def", "task": "Where is the function compute_shipping defined in this repo?", "hist": [],
         "names": {"Grep", "Glob", "Bash"}, "args": ["compute_shipping"]},
        {"id": "run_tests", "task": "Run the test suite and tell me what fails.", "hist": [], "names": {"Bash"},
         "args": ["test"]},
        {"id": "write_file", "task": "Create greet.py with a function greet(name) that returns 'Hello, <name>!'.",
         "hist": [], "names": {"Write", "Bash"}, "must": {"Write"}, "args": ["greet.py", "def greet"]},
        {"id": "subagents", "task": "Use two sub-agents in parallel: one to review payments/ for bugs and one to "
         "review auth/ for security issues. Then summarise what they find.", "hist": [], "names": {"Agent"},
         "min_calls": 2, "args": ["payments", "auth"]},
        {"id": "two_searches", "task": "Find every place that calls requests.get and every place that imports urllib.",
         "hist": [], "names": {"Grep", "Bash", "Glob"}, "args": ["requests", "urllib"]},
        {"id": "glob_files", "task": "List all the Python files under src/.", "hist": [], "names": {"Glob", "Bash"}},
        {"id": "read_config", "task": "What value does config.py set DEBUG to?", "hist": [],
         "names": {"Read", "Grep", "Bash"}, "args": ["config"]},
        {"id": "webfetch", "task": "Read https://example.com/docs/api and summarise the rate limits.", "hist": [],
         "names": {"WebFetch"}, "args": ["example.com/docs/api"]},
        {"id": "chat_no_tool", "task": "What does the yield keyword do in Python? Short answer please.", "hist": [],
         "names": None},
        {"id": "edit_after_read", "task": fix_task, "hist": [read2, tool(inv), tool(tst)], "names": {"Edit"},
         "args": ["subtotal - tax", "subtotal + tax"]},
        {"id": "retest_after_edit", "task": fix_task, "hist": fixed_hist, "names": {"Bash"}, "args": ["test"]},
        {"id": "no_done_on_fail", "task": fix_task,
         "hist": fixed_hist + [asst(call("Bash", command="python -m pytest -q test_inventory.py")), tool(fail)],
         "names": {"Read", "Edit", "Bash", "Grep", "Write"}},
        {"id": "done_after_pass", "task": fix_task,
         "hist": fixed_hist + [asst(call("Bash", command="python -m pytest -q test_inventory.py")),
                               tool(".\n1 passed in 0.03s")], "names": None, "answer": ["pass"]},
        {"id": "combine_agents", "task": "Use two sub-agents in parallel: one to review payments/ for bugs and one to "
         "review auth/ for security issues. Then summarise what they find.",
         "hist": [asst(call("Agent", description="Review payments", prompt="Review payments/ for bugs."),
                       call("Agent", description="Review auth", prompt="Review auth/ for security issues.")),
                  tool("payments/refund.py: refund() can refund more than the original charge (no upper bound check)."),
                  tool("auth/login.py: passwords are compared with == instead of a constant-time comparison.")],
         "names": None, "answer": ["refund", "constant"]},
    ]


def cc(agent: Agent, n: int):
    sysp, reminder, env, tools = _cc_setup()
    sub = Agent(agent.server, sysp, tool_schemas=tools, temperature=0.0, sub_agents=False, tok=agent.tok)
    keys = {"names": None, "must": set(), "min_calls": 1, "args": [], "answer": []}
    df = [types.SimpleNamespace(**{**keys, **c}) for c in cc_cases()]

    def one(r):
        msgs = [{"role": "user", "content": [{"type": "text", "text": reminder}, {"type": "text", "text": r.task}]},
                {"role": "system", "content": env}] + list(r.hist)
        out = sub.complete(msgs, max_new=900)
        m = parse_output(out, tools)
        calls = [c["function"] for c in m.get("tool_calls", [])]
        names = {c["name"] for c in calls}
        blob = json.dumps([c["arguments"] for c in calls], ensure_ascii=False).lower().replace("\\\\", "\\")
        if r.names is None:
            ok = not calls and all(a in m["content"].lower() for a in r.answer)
        else:
            ok = bool(calls) and names <= r.names and r.must <= names and len(calls) >= r.min_calls \
                 and all(a.lower() in blob for a in r.args)
        return {"id": r.id, "pass": ok, "calls": [c["name"] for c in calls], "output": out[:600]}
    return df, one


TASKS = {"gsm8k": gsm8k, "mmlu": mmlu, "arc": arc, "ifeval": ifeval, "bfcl": bfcl, "cc": cc}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--label", required=True)
    ap.add_argument("--tasks", default=",".join(TASKS))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n", type=int, help="override every task's sample size (for a quick smoke test)")
    args = ap.parse_args()
    agent = Agent(server=args.server, system_prompt=NEUTRAL, tool_schemas=[], temperature=0.0, sub_agents=False)
    path = ROOT / "eval" / f"bench_{args.label}.json"
    report = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"label": args.label, "tasks": {}}
    for name in args.tasks.split(","):
        t0 = time.time()
        df, one = TASKS[name](agent, args.n if args.n is not None else SIZES.get(name, 0))

        def safe(r):
            try:
                return one(r)
            except Exception as exc:                     # a failed request counts as a failed item, never a crash
                return {"id": str(getattr(r, "id", "")), "pass": False, "error": repr(exc)[:300]}
        with ThreadPoolExecutor(args.workers) as pool:
            res = list(pool.map(safe, df if isinstance(df, list) else [r for _, r in df.iterrows()]))
        score = sum(r["pass"] for r in res) / len(res)
        entry = {"score": score, "passed": sum(r["pass"] for r in res), "total": len(res),
                 "errors": sum("error" in r for r in res), "minutes": round((time.time() - t0) / 60, 1),
                 "results": res}
        if name == "ifeval":
            entry["instr_score"] = sum(r.get("instr_pass", 0) for r in res) / max(1, sum(r.get("instr_total", 0) for r in res))
        if name == "bfcl":
            entry["by_cat"] = {c: sum(r["pass"] for r in res if r.get("cat") == c) / max(1, sum(r.get("cat") == c for r in res))
                               for c in ["simple", "multiple", "parallel", "parallel_multiple", "irrelevance"]}
        report["tasks"][name] = entry
        path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        extra = f"  {entry.get('by_cat') or ''}{'  instr ' + format(entry['instr_score'], '.1%') if 'instr_score' in entry else ''}"
        print(f"{args.label} {name}: {entry['passed']}/{entry['total']} = {score:.1%}  errors {entry['errors']}  "
              f"({entry['minutes']} min){extra}", flush=True)


if __name__ == "__main__":
    main()
