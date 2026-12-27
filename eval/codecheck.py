"""Run model-written code against hidden unit tests in an isolated subprocess."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile

CODE_RE = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.S)


def final_code(answer: str) -> str | None:
    """The last fenced code block of the model's final answer."""
    blocks = CODE_RE.findall(answer or "")
    return blocks[-1] if blocks else None


def passes(code: str, tests: str, timeout: int = 15) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run([sys.executable, "-I", "-c", code + "\n\n" + tests], cwd=tmp,
                                  capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
    return proc.returncode == 0
