"""Skills: written instructions for a kind of job, which the model reads when it does one.

RioFlow's own are in RIO_HOME/skills/<name>/SKILL.md, saved by the model (save_skill) or by hand. Those set up in Claude on
this PC come along too (desktop/claude_import.py).
"""
from __future__ import annotations

import re
import shutil

from desktop import claude_import, config

DIR = config.HOME / "skills"


def own() -> dict[str, dict]:
    found = {}
    for file in sorted(DIR.glob("*/SKILL.md")) if DIR.is_dir() else ():
        head = claude_import._once(file, claude_import._head)
        if head.get("description"):
            found[file.parent.name] = {"about": head["description"], "file": file}
    return found


def every() -> dict[str, dict]:
    """{name: {"about", "file"}}; RioFlow's own come first when two have the same name."""
    return {**claude_import.skills(), **own()}


def save(name: str, about: str, text: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:50]
    about, text = " ".join(str(about).split())[:300], str(text).strip()
    if not name or not about or not text:
        raise ValueError("a skill needs a name, a description and instructions")
    if len(text) > 40000:
        raise ValueError("the instructions are too long (over 40,000 characters)")
    folder = DIR / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {about}\n---\n\n{text}\n", encoding="utf-8")
    return name


def delete(name: str):
    if name not in own():
        raise KeyError(name)
    shutil.rmtree(DIR / name)
