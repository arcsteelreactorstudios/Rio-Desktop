"""Build Claude Code training scenarios: sandbox projects + scripted tool-call plans.

Each scenario gets its own folder under data/cc/work/<id>/ and one or more conversations
(main agent, sub-agents) whose tool calls are correct by construction:
  bugfix     MBPP reference code with one injected bug (verified: tests fail before, pass after).
             Read code + Read tests + run tests IN PARALLEL -> Edit -> rerun tests -> answer.
  implement  stub + tests -> Read both in parallel -> Write the solution -> run tests -> answer.
  explore    a generated multi-file project; questions answered with parallel Grep/Glob/Read.
  delegate   the main agent launches 2 sub-agents in parallel (Agent tool), each investigates a
             part of the project with its own tools; the main agent combines their reports.
  shell      repo statistics via Bash (answers computed at build time).
  chat       questions that need no tools.
Final answers are written by the base model at run time and checked against facts listed here.

Usage: python data/build_cc.py  -> data/cc/scenarios.json, data/cc/work/*
"""
from __future__ import annotations

import ast
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "data" / "cc" / "work"
R = random.Random(7)


def winpath(p: Path) -> str:
    return str(p.resolve())


def call(name, **inp):
    return {"name": name, "input": inp}


def step(*calls, text=None):
    s = {"calls": list(calls)}
    if text:
        s["text"] = text
    return s


def final(*must, max_tokens=700):
    return {"final": {"must_contain": list(must), "max_tokens": max_tokens}}


def bash(cmd, desc):
    return call("Bash", command=cmd, description=desc)


# ---------------------------------------------------------------- coding scenarios (MBPP)
MUTATIONS = [("<=", "<"), (">=", ">"), ("<", "<="), (">", ">="), ("==", "!="), (" + 1", ""), (" - 1", ""),
             (" and ", " or "), (" or ", " and "), ("max(", "min("), ("min(", "max("), ("True", "False"),
             ("range(1,", "range(0,"), ("[1:]", "[2:]"), ("[-1]", "[0]"), (" * ", " + "), ("reverse=True", "reverse=False")]


def run_tests(code: str, tests: str, mod: str) -> bool:
    with tempfile.TemporaryDirectory() as d:
        Path(d, f"{mod}.py").write_text(code, encoding="utf-8")
        Path(d, f"test_{mod}.py").write_text(tests, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-E", "-s", f"test_{mod}.py"], cwd=d, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            return False
        return r.returncode == 0


def mbpp_rows():
    df = pd.concat([pd.read_parquet(ROOT / f"data/raw/mbpp/full/{s}-00000-of-00001.parquet")
                    for s in ("train", "validation", "test", "prompt")])
    rows = []
    for _, r in df.iterrows():
        code = r.code.replace("\r\n", "\n").replace("\t", "    ").strip() + "\n"
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
        if not funcs or len(code) > 1200:
            continue
        name = re.search(r"assert\s+(\w+)\(", r.test_list[0])
        if not name or name.group(1) not in funcs:
            continue
        rows.append({"text": r.text, "code": code, "func": name.group(1), "tests": list(r.test_list),
                     "setup": r.test_setup_code or ""})
    R.shuffle(rows)
    return rows


def test_file(mod, row):
    n = len(row["tests"])
    return (f"from {mod} import *\n{row['setup']}\n" + "\n".join(row["tests"]) +
            f'\nprint("All {n} tests passed.")\n')


def bugfix(i, row):
    mod = row["func"]
    tests = test_file(mod, row)
    lines = row["code"].split("\n")
    cands = [(li, a, b) for li, line in enumerate(lines) for a, b in MUTATIONS
             if a in line and not line.lstrip().startswith(("def ", "#", "import", "from"))]
    R.shuffle(cands)
    for li, a, b in cands[:12]:
        bad_line = lines[li].replace(a, b, 1)
        if lines.count(lines[li]) != 1 or bad_line.strip() == "":
            continue
        bad = "\n".join(lines[:li] + [bad_line] + lines[li + 1:])
        if run_tests(bad, tests, mod) or not run_tests(row["code"], tests, mod):
            continue
        d = WORK / f"bugfix_{i:03d}"
        d.mkdir(parents=True)
        (d / f"{mod}.py").write_text(bad, encoding="utf-8")
        (d / f"test_{mod}.py").write_text(tests, encoding="utf-8")
        src, tst = winpath(d / f"{mod}.py"), winpath(d / f"test_{mod}.py")
        prompt = R.choice([
            f"The tests in test_{mod}.py are failing. Find the bug in {mod}.py and fix it.",
            f"`{mod}` gives wrong results. Can you debug and fix it? The tests are in test_{mod}.py.",
            f"Fix the failing test for {mod} please.",
            f"Something is broken in {mod}.py - make test_{mod}.py pass.",
        ])
        steps = [
            step(call("Read", file_path=src), call("Read", file_path=tst), bash(f"python test_{mod}.py", "Run the tests"),
                 text=R.choice([None, None, "Let me look at the code, the tests, and the current failure."])),
            step(call("Edit", file_path=src, old_string=bad_line, new_string=lines[li])),
            step(bash(f"python test_{mod}.py", "Re-run the tests")),
            final(mod, "pass"),
        ]
        return {"id": d.name, "dir": winpath(d), "convs": [{"role": "main", "key": prompt, "steps": steps}]}
    return None


def implement(i, row):
    mod = row["func"]
    tests = test_file(mod, row)
    if not run_tests(row["code"], tests, mod):
        return None
    tree = ast.parse(row["code"])
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == mod)
    sig = row["code"].split("\n")[fn.lineno - 1].rstrip()
    stub = f'{sig}\n    """{row["text"]}"""\n    raise NotImplementedError\n'
    d = WORK / f"implement_{i:03d}"
    d.mkdir(parents=True)
    (d / f"{mod}.py").write_text(stub, encoding="utf-8")
    (d / f"test_{mod}.py").write_text(tests, encoding="utf-8")
    src, tst = winpath(d / f"{mod}.py"), winpath(d / f"test_{mod}.py")
    prompt = R.choice([f"Implement `{mod}` in {mod}.py so the tests pass.",
                       f"Please write the {mod} function (stub is in {mod}.py, tests in test_{mod}.py).",
                       f"Can you fill in {mod}.py? Make sure test_{mod}.py passes."])
    steps = [
        step(call("Read", file_path=src), call("Read", file_path=tst)),
        step(call("Write", file_path=src, content=row["code"])),
        step(bash(f"python test_{mod}.py", "Run the tests")),
        final(mod, "pass"),
    ]
    return {"id": d.name, "dir": winpath(d), "convs": [{"role": "main", "key": prompt, "steps": steps}]}


# ---------------------------------------------------------------- generated projects
NOUNS = ["inventory", "billing", "weather", "recipes", "tickets", "fleet", "library", "garden", "chat", "notes",
         "payroll", "booking", "survey", "metrics", "podcast", "quiz", "orders", "parking", "clinic", "gallery"]
SUFFIX = ["hub", "kit", "desk", "flow", "base", "ly", "io", "box", "pilot", "works"]


def project(d: Path):
    name = R.choice(NOUNS) + R.choice(SUFFIX)
    port, retries, timeout = R.choice([3000, 5000, 8000, 8080, 8443, 9000, 7070]), R.randint(2, 9), R.choice([5, 10, 15, 30, 60])
    db = R.choice(["postgresql", "sqlite", "mysql", "mongodb"])
    login_fn = R.choice(["handle_login", "authenticate_user", "sign_in", "check_credentials"])
    hash_alg = R.choice(["sha256", "bcrypt", "argon2", "pbkdf2"])
    cache_ttl = R.choice([60, 120, 300, 600, 3600])
    files = {
        "README.md": f"# {name}\n\nA small service for managing {name[:-3] if len(name) > 6 else name}.\n\n"
                     f"Run with `python -m {name}.main`.\n",
        f"{name}/__init__.py": "",
        f"{name}/config.py": f'import os\n\nPORT = int(os.environ.get("PORT", {port}))\nDATABASE = "{db}"\n'
                             f"REQUEST_TIMEOUT = {timeout}  # seconds\nMAX_RETRIES = {retries}\nCACHE_TTL = {cache_ttl}\n",
        f"{name}/auth.py": f'import hashlib\n\nfrom .db import get_user\n\nHASH = "{hash_alg}"\n\n\n'
                           f"def hash_password(pw: str, salt: str) -> str:\n    return hashlib.sha256((salt + pw).encode()).hexdigest()\n\n\n"
                           f"def {login_fn}(username: str, password: str) -> bool:\n    user = get_user(username)\n"
                           f"    if user is None:\n        return False\n    return hash_password(password, user['salt']) == user['hash']\n",
        f"{name}/db.py": f"from .config import DATABASE\n\n_USERS = {{}}\n\n\ndef get_user(username):\n    return _USERS.get(username)\n\n\n"
                         f"def connect():\n    print(f'connecting to {{DATABASE}}')\n",
        f"{name}/client.py": "import time\n\nfrom .config import MAX_RETRIES, REQUEST_TIMEOUT\n\n\n"
                             "def fetch(url, session):\n    for attempt in range(MAX_RETRIES):\n        try:\n"
                             "            return session.get(url, timeout=REQUEST_TIMEOUT)\n        except OSError:\n"
                             "            time.sleep(2 ** attempt)\n    raise RuntimeError(f'gave up on {url}')\n",
        f"{name}/cache.py": "import time\n\nfrom .config import CACHE_TTL\n\n_store = {}\n\n\ndef get(key):\n"
                            "    hit = _store.get(key)\n    if hit and time.time() - hit[1] < CACHE_TTL:\n        return hit[0]\n    return None\n\n\n"
                            "def put(key, value):\n    _store[key] = (value, time.time())\n",
        f"{name}/main.py": f"from .config import PORT\nfrom .db import connect\n\n\ndef main():\n    connect()\n"
                           f"    print(f'{name} listening on {{PORT}}')\n\n\nif __name__ == '__main__':\n    main()\n",
        "tests/test_cache.py": f"from {name} import cache\n\n\ndef test_roundtrip():\n    cache.put('a', 1)\n    assert cache.get('a') == 1\n",
    }
    for rel, txt in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    facts = dict(name=name, port=port, retries=retries, timeout=timeout, db=db, login_fn=login_fn,
                 hash_alg=hash_alg, cache_ttl=cache_ttl)
    return facts


def explore(i):
    d = WORK / f"explore_{i:03d}"
    d.mkdir(parents=True)
    f = project(d)
    pkg = d / f["name"]
    kind = R.randrange(5)
    if kind == 0:
        prompt = R.choice(["What port does this service listen on, and where is that set?",
                           "Which port will the server use by default?"])
        steps = [step(call("Grep", pattern="PORT", path=winpath(d), output_mode="content", **{"-n": True})),
                 final(str(f["port"]), "config.py")]
    elif kind == 1:
        prompt = R.choice(["Where is user login handled in this codebase?", "Which function checks a user's password?"])
        steps = [step(call("Grep", pattern="def ", path=winpath(pkg / "auth.py"), output_mode="content", **{"-n": True}),
                      call("Grep", pattern="password", path=winpath(d), output_mode="files_with_matches")),
                 step(call("Read", file_path=winpath(pkg / "auth.py"))),
                 final(f["login_fn"], "auth.py")]
    elif kind == 2:
        prompt = R.choice(["How many times does the HTTP client retry, and what's the timeout?",
                           "Explain the retry behaviour of the client."])
        steps = [step(call("Read", file_path=winpath(pkg / "client.py")), call("Read", file_path=winpath(pkg / "config.py"))),
                 final(str(f["retries"]), str(f["timeout"]))]
    elif kind == 3:
        prompt = R.choice(["Give me a quick overview of this project.", "What is this repo and how is it laid out?",
                           "I'm new here - summarise the codebase for me."])
        steps = [step(call("Glob", pattern="**/*.py", path=winpath(d)), call("Read", file_path=winpath(d / "README.md"))),
                 step(call("Read", file_path=winpath(pkg / "main.py")), call("Read", file_path=winpath(pkg / "config.py"))),
                 final(f["name"], str(f["port"]))]
    else:
        prompt = R.choice(["Which database does this app use and how long are cache entries kept?",
                           "What's the cache TTL and the database backend?"])
        steps = [step(call("Grep", pattern="DATABASE|CACHE_TTL", path=winpath(d), output_mode="content", **{"-n": True})),
                 final(f["db"], str(f["cache_ttl"]))]
    return {"id": d.name, "dir": winpath(d), "convs": [{"role": "main", "key": prompt, "steps": steps}]}


def delegate(i):
    d = WORK / f"delegate_{i:03d}"
    d.mkdir(parents=True)
    f = project(d)
    pkg = d / f["name"]
    tag = f"[{f['name']}-{i}]"
    p_auth = (f"Investigate how authentication works in the project at {winpath(d)} {tag}. Find the login function, "
              f"how passwords are hashed, and where users are looked up. Report file names and function names.")
    p_net = (f"Investigate the network client and configuration in the project at {winpath(d)} {tag}. Report the "
             f"retry count, request timeout, port and cache TTL, with the files they are defined in.")
    prompt = R.choice(["Do a quick audit of this repo: how does auth work, and how is the network client configured? "
                       "Use sub-agents in parallel.",
                       "Explore this codebase with two parallel agents - one on authentication, one on the client/config - "
                       "and give me a combined summary."])
    # The answer needs both reports, so the agents run in the foreground (results come back inline),
    # launched in ONE message so they run concurrently.
    main_steps = [
        step(call("Agent", description="Investigate authentication", prompt=p_auth, subagent_type="general-purpose",
                  run_in_background=False),
             call("Agent", description="Investigate client and config", prompt=p_net, subagent_type="general-purpose",
                  run_in_background=False),
             text="I'll split this into two parallel investigations."),
        final(f["login_fn"], str(f["retries"]), max_tokens=900),
    ]
    sub_auth = [step(call("Grep", pattern="def |HASH", path=winpath(pkg), output_mode="content", **{"-n": True})),
                step(call("Read", file_path=winpath(pkg / "auth.py")), call("Read", file_path=winpath(pkg / "db.py"))),
                final(f["login_fn"], "auth.py")]
    sub_net = [step(call("Read", file_path=winpath(pkg / "client.py")), call("Read", file_path=winpath(pkg / "config.py")),
                    call("Read", file_path=winpath(pkg / "cache.py"))),
               final(str(f["retries"]), str(f["timeout"]), str(f["port"]))]
    return {"id": d.name, "dir": winpath(d), "convs": [
        {"role": "main", "key": prompt, "steps": main_steps},
        {"role": "sub_auth", "key": p_auth, "steps": sub_auth},
        {"role": "sub_net", "key": p_net, "steps": sub_net}]}


def shell(i):
    d = WORK / f"shell_{i:03d}"
    d.mkdir(parents=True)
    f = project(d)
    py = list(d.rglob("*.py"))
    n_lines = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in py)
    kind = R.randrange(3)
    if kind == 0:
        prompt = R.choice(["How many lines of Python are in this project?", "Count the lines of code here."])
        steps = [step(bash("find . -name '*.py' | xargs wc -l | tail -1", "Count lines in Python files")),
                 final(str(n_lines))]
    elif kind == 1:
        prompt = R.choice(["How many Python files does this repo have?", "List the Python modules in this project."])
        steps = [step(bash("find . -name '*.py' | sort", "List Python files")), final(str(len(py)) if R.random() < 0.5 else "config.py")]
    else:
        prompt = R.choice(["Run the main module and tell me what it prints.", "Try running the app."])
        steps = [step(bash(f"python -m {f['name']}.main", "Run the main module")), final(str(f["port"]))]
    return {"id": d.name, "dir": winpath(d), "convs": [{"role": "main", "key": prompt, "steps": steps}]}


CHAT = ["What's the difference between a Python list and a tuple?", "Explain what a race condition is, briefly.",
        "When should I use a dict vs a set in Python?", "What does `git rebase` do compared to `git merge`?",
        "Explain big-O notation in two short paragraphs.", "What is a closure in JavaScript?",
        "Why are mutable default arguments dangerous in Python?", "What's the difference between TCP and UDP?",
        "How do I choose between threads and asyncio in Python?", "What is dependency injection?",
        "Explain the difference between unit tests and integration tests.", "What does `__init__.py` do?",
        "What's a good commit message style?", "Explain REST vs GraphQL in a few sentences.",
        "What is memoization? Give a tiny example.", "What is the GIL in CPython?"]


def chat(i, q):
    d = WORK / f"chat_{i:03d}"
    d.mkdir(parents=True)
    return {"id": d.name, "dir": winpath(d), "convs": [{"role": "main", "key": q, "steps": [final(max_tokens=600)]}]}


def main():
    counts = dict(bugfix=110, implement=70, explore=90, delegate=40, shell=36)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    rows = mbpp_rows()
    out, ri = [], 0
    while sum(s["id"].startswith("bugfix") for s in out) < counts["bugfix"] and ri < len(rows):
        s = bugfix(sum(x["id"].startswith("bugfix") for x in out), rows[ri])
        ri += 1
        if s:
            out.append(s)
    for k in range(counts["implement"]):
        while ri < len(rows):
            s = implement(k, rows[ri])
            ri += 1
            if s:
                out.append(s)
                break
    out += [explore(k) for k in range(counts["explore"])]
    out += [delegate(k) for k in range(counts["delegate"])]
    out += [shell(k) for k in range(counts["shell"])]
    out += [chat(k, q) for k, q in enumerate(CHAT)]
    keys = [c["key"] for s in out for c in s["convs"]]   # repeated keys are told apart by working dir
    json.dump(out, open(ROOT / "data" / "cc" / "scenarios.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    from collections import Counter
    print(Counter(s["id"].rsplit("_", 1)[0] for s in out), "conversations:", len(keys))


if __name__ == "__main__":
    main()
