"""Run all of RioFlow's tests: .venv\\Scripts\\python.exe tests\\run.py [name ...]

Each test gets its own empty RioFlow home in a temporary folder and made-up data. None of them touches your chats, your
settings, your model server or the graphics card. They run next to each other and take about a minute.
"""
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
TOP = Path(tempfile.mkdtemp(prefix="rio-tests-"))
TESTS = {                                      # name: arguments ({h}: its RioFlow home, {o}: a folder for pictures)
    "updates": ["{h}"], "sky": ["{h}"], "aim": ["{h}"], "frozen": ["{h}"], "laptop": ["{h}"], "laptop_screen pc": ["{h}", "pc", "{o}"], "laptop_screen phone": ["{h}", "phone", "{o}"], "accounts": ["{h}", "{o}"], "first_run": ["{h}"], "models": ["{h}"], "compacting": ["{h}"], "questions": ["{h}"],
    "long_jobs": ["{h}"], "lost_line": ["{h}"], "two_chats": ["{h}"], "read_again": ["{h}"], "documents_read": ["{h}"], "planned": ["{h}"],
    "by_itself": ["{h}"], "other_apps": ["{h}"], "attack": ["{h}", "{o}"], "agents pc": ["{h}", "pc", "{o}"], "agents phone": ["{h}", "phone", "{o}"], "voice pc": ["{h}", "pc", "{o}"], "voice phone": ["{h}", "phone", "{o}"], "scrolling pc": ["{h}", "pc", "{o}"], "scrolling phone": ["{h}", "phone", "{o}"], "new_screens": ["{h}", "{o}"],
    "catalogue": ["{h}", "{o}"], "growing": ["{h}"], "people": ["{h}", "{o}"], "kali_on": ["{h}"], "rewind": ["{h}", "{o}"], "first_model pc": ["{h}", "pc", "{o}"], "first_model phone": ["{h}", "phone", "{o}"], "companion": ["{h}", "{o}"],
    "browser_pane pc": ["{h}", "pc", "{o}"], "browser_pane phone": ["{h}", "phone", "{o}"],
    "automations": ["{h}"], "scene": ["{h}", "{o}"], "pc_and_home": ["{h}"], "automation_screen pc": ["{h}", "pc", "{o}"], "automation_screen phone": ["{h}", "phone", "{o}"],
    "plans": ["{h}"], "plans_screen pc": ["{h}", "pc", "{o}"], "plans_screen phone": ["{h}", "phone", "{o}"],
    "more": ["{h}"], "surveillance": ["{h}"], "messengers": ["{h}"], "more_screens pc": ["{h}", "pc", "{o}"], "more_screens phone": ["{h}", "phone", "{o}"],
    "shown_files pc": ["{h}", "pc", "{o}"], "shown_files phone": ["{h}", "phone", "{o}"], "share": ["{h}"], "share_screen pc": ["{h}", "pc", "{o}"], "share_screen phone": ["{h}", "phone", "{o}"],
    "knowledge": ["{h}"], "knowledge_screen pc": ["{h}", "pc", "{o}"], "knowledge_screen phone": ["{h}", "phone", "{o}"],
    "screens pc": ["{h}", "pc", "{o}"], "screens phone": ["{h}", "phone", "{o}"],
}


def run(name: str) -> tuple[str, bool, float, str]:
    home, out = TOP / name.replace(" ", "-"), TOP / (name.replace(" ", "-") + "-out")
    home.mkdir()
    out.mkdir()
    if name.split()[0] not in ("first_model", "catalogue"):       # someone who has a model; no test loads it
        (home / "catalogue.json").write_text(json.dumps([{"id": "Small-4B", "repo": "made/up", "sha": "1", "file": "Small-4B.gguf", "quant": "Q4", "size": 1,
                                                          "parts": [{"name": "Small-4B.gguf", "size": 1, "sha256": ""}], "context": 262144, "most": 262144, "state": "ready"}]))
    args = [a.format(h=home.as_posix(), o=out.as_posix()) for a in TESTS[name]]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(HERE.parent)}
    env.pop("RIO_HOME", None)
    at = time.time()
    try:
        r = subprocess.run([sys.executable, "-u", str(HERE / (name.split()[0] + ".py")), *args], cwd=HERE.parent, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        text, good = r.stdout + r.stderr, r.returncode == 0 and "FAIL" not in r.stdout
    except subprocess.TimeoutExpired as exc:
        text, good = f"took too long\n{exc.stdout}", False
    return name, good, time.time() - at, text


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    wanted = [n for n in TESTS if not sys.argv[1:] or n.split()[0] in sys.argv[1:]]
    failed = 0
    with cf.ThreadPoolExecutor(4) as pool:
        for name, good, took, text in pool.map(run, wanted):
            failed += not good
            print(f"{'ok  ' if good else 'FAIL'} {name} ({took:.0f} s)", flush=True)
            if not good:
                lines = text.splitlines()
                print("     " + "\n     ".join([x for x in lines[:-25] if "FAIL" in x] + lines[-25:]), flush=True)
    print(f"{failed} of {len(wanted)} failed. Pictures and data: {TOP}" if failed else f"All {len(wanted)} passed. Pictures: {TOP}")
    sys.exit(bool(failed))
