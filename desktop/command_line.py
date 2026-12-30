"""Rio.exe run --plan plan.md: work off a plan document (desktop/plans.py).

    --folder DIR         the working folder (default: the folder the command is run in)
    --coordinator NAME   the model that plans and decides (default: the one new chats start with)
    --worker NAME        the model that does the tasks (default: the one for helpers)
    --review             make the tasks, but wait for Start in the app
    --wait               stay until the plan is over: exit code 0 when it is done, 1 when it needs the user

The plan is handed to the RioFlow that is open. When none is, this one opens and starts on it.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

from desktop import plans


def _console():
    """The app has no console of its own: write to the one it was called from, if there is one."""
    if sys.stdout is None and ctypes.windll.kernel32.AttachConsole(-1):
        sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)


class _Parser(argparse.ArgumentParser):
    def exit(self, status=0, message=None):
        if message:
            _say(message.strip())
        sys.exit(status)

    def print_help(self, file=None):
        _say(self.format_help())

    def print_usage(self, file=None):
        pass


def _say(text: str):
    if sys.stdout:
        print(text, flush=True)
    else:
        ctypes.windll.user32.MessageBoxW(None, text, "RioFlow", 0x40)


class HandedIn:
    def __init__(self, pid: str, wait: bool):
        self.pid, self.wait = pid, wait

    def follow(self) -> int:
        """RioFlow is open and does the work: say so, and with --wait show how it goes."""
        failed, shown, since = plans.DIR / f"{self.pid}.failed", {}, time.time()
        while True:
            if failed.exists():
                _say("The plan couldn't start: " + plans.json.loads(failed.read_text(encoding="utf-8"))["problem"])
                failed.unlink()
                return 1
            try:
                plan = plans.get(self.pid)
            except KeyError:
                if shown:
                    _say("The plan was deleted.")
                    return 1
                if time.time() - since > 30:
                    _say("RioFlow didn't take the plan. It may be an older version: update it, then try again.")
                    (plans.DIR / f"{self.pid}.new").unlink(missing_ok=True)
                    return 1
                time.sleep(0.5)
                continue
            if not shown:
                _say(f"RioFlow has the plan “{plan['name']}”. You find it in the app under Plans.")
                shown[""] = "there"
            if not self.wait:
                return 0
            for t in plan["tasks"]:
                if shown.get(t["id"]) != t["state"] and t["state"] != "waiting":
                    _say(f"[{t['id']}] {t['title']}: {t['state']}")
                shown[t["id"]] = t["state"]
            if plan["state"] in ("done", "paused", "review"):
                _say({"done": plan["report"], "review": "The tasks are ready. Press Start in the app."}.get(plan["state"], f"Paused: {plan['question'] or plan['problem']}"))
                return int(plan["state"] == "paused")
            time.sleep(1)


def read(args: list[str]) -> HandedIn | None:
    if args[:1] != ["run"]:
        return None
    _console()
    p = _Parser(prog="Rio.exe run", description="Work off a plan document with RioFlow.")
    p.add_argument("--plan", required=True, metavar="FILE", help="the plan, a text or Markdown file")
    p.add_argument("--folder", default=os.getcwd(), help="working folder (default: this one)")
    p.add_argument("--coordinator", default="", metavar="MODEL", help="model that plans and decides")
    p.add_argument("--worker", default="", metavar="MODEL", help="model that does the tasks")
    p.add_argument("--review", action="store_true", help="wait for Start in the app")
    p.add_argument("--wait", action="store_true", help="stay until the plan is over")
    a = p.parse_args(args[1:])
    try:
        text = Path(a.plan).read_text(encoding="utf-8-sig")
        if not text.strip():
            raise ValueError("it is empty")
        folder = str(Path(a.folder).resolve(strict=True))
        for name in (a.coordinator, a.worker):
            if name:
                plans.named(name)
    except (OSError, ValueError) as exc:
        p.exit(2, f"The plan can't be used: {exc}")
    return HandedIn(plans.hand_in(text, folder, a.coordinator, a.worker, a.review), a.wait)
