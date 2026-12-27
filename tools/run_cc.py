"""Run every scenario through real Claude Code, pointed at the harness (tools/cc_harness.py).

Claude Code starts with a clean environment: every CLAUDE*/ANTHROPIC*/MCP* variable inherited from the
caller is dropped and a private, empty config dir is used (no account data, e-mail, custom agents or
memory reach the requests); then only what a Rio user sets is added. Scenarios already present in the output file are skipped, so runs can be resumed.

Usage: python tools/run_cc.py [--workers 3] [--only explore]   (harness must be running on :8093)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = "Bash,Read,Edit,Write,Glob,Grep,WebFetch,Agent"   # what start_rio_code.ps1 enables


def clean_env(port: int) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC", "MCP_"))}
    env.update({
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
        "ANTHROPIC_API_KEY": "rio-local",
        "ANTHROPIC_MODEL": "rio",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "rio",
        "CLAUDE_CODE_SUBAGENT_MODEL": "rio",
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "32768",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "8192",      # else 32000 of the 32k window is reserved -> instant compaction
        "CLAUDE_CONFIG_DIR": str(ROOT / "data" / "cc" / "claude_home"),   # clean config: no account, agents, memory
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    })
    return env


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default=str(ROOT / "data" / "cc" / "scenarios.json"))
    ap.add_argument("--raw", default=str(ROOT / "data" / "cc" / "raw.jsonl"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--port", type=int, default=8093)
    ap.add_argument("--only", default=None)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    scen = json.load(open(args.scenarios, encoding="utf-8"))
    done = set()
    if Path(args.raw).exists():
        done = {sid.split(":")[0] for sid in (json.loads(l)["scenario"] for l in open(args.raw, encoding="utf-8"))
                if sid.endswith(":main")}           # a scenario counts as done once its main answer is in
    todo = [s for s in scen if s["id"] not in done and (not args.only or s["id"].startswith(args.only))]
    if args.limit:
        todo = todo[:args.limit]
    env = clean_env(args.port)
    t0, n = time.time(), [0]
    print(f"{len(todo)} scenarios to run ({len(done)} already done)", flush=True)

    pristine = ROOT / "data" / "cc" / "work_pristine"

    def run(sc):
        main = next(c for c in sc["convs"] if c["role"] == "main")
        src = pristine / Path(sc["dir"]).name
        if src.exists():                      # a rerun must start from the untouched project
            shutil.rmtree(sc["dir"], ignore_errors=True)
            shutil.copytree(src, sc["dir"])
        try:
            r = subprocess.run(["claude", "-p", main["key"], "--tools", TOOLS, "--permission-mode", "bypassPermissions",
                                "--strict-mcp-config", "--setting-sources", ""],
                               cwd=sc["dir"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=900, shell=False)
            tail = (r.stdout or r.stderr).strip().splitlines()[-1:] or [""]
        except subprocess.TimeoutExpired:
            tail = ["TIMEOUT"]
        n[0] += 1
        print(f"[{n[0]}/{len(todo)} {(time.time() - t0) / 60:.1f}m] {sc['id']}: {tail[0][:100]}", flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(run, todo))


if __name__ == "__main__":
    main()
