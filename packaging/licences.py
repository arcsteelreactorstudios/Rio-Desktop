"""The licence texts of everything that is packed into RioFlow, as one file: LICENSES.txt in the installed folder.

rio.spec calls text() with the names it packs, so the list always fits the build. What isn't a Python package has its text in
packaging/licences.
"""
import importlib.metadata as md
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
START = """RioFlow, by Arcsteel Reactor Studios. RioFlow's own code is under the MIT licence.
Source: https://github.com/arcsteelreactorstudios/rio-desktop

This installer also contains the work of others, under the licences below. Voice mode uses sherpa-onnx, which contains eSpeak NG
(GNU General Public License, version 3 or later). Because of that part, the installed program as a whole is passed on under the terms of
that licence. The source code of both:
  https://github.com/k2-fsa/sherpa-onnx (version {sherpa})
  https://github.com/espeak-ng/espeak-ng and the copy that sherpa-onnx builds with, https://github.com/csukuangfj/espeak-ng
"""


def text(packed: list[str]) -> str:
    """packed: names of the packed modules and files, like "PIL.Image" or "PIL\\_imaging.pyd"."""
    owners = md.packages_distributions()
    names = {n for p in packed for n in owners.get(re.split(r"[.\\/]", p)[0], [])}
    out = [START.format(sherpa=md.version("sherpa-onnx")), ("RioFlow", (HERE.parent / "LICENSE").read_text(encoding="utf-8")),
           (f"Python {sys.version.split()[0]}, with OpenSSL, SQLite, libffi and others", (Path(sys.base_prefix) / "LICENSE.txt").read_text(encoding="utf-8", errors="replace"))]
    out += [(f.stem, f.read_text(encoding="utf-8", errors="replace")) for f in sorted((HERE / "licences").glob("*.txt"))]
    for name in sorted(names, key=str.lower):
        d = md.distribution(name)
        files = [f for f in d.files or [] if re.search(r"licen[sc]e|copying|notice|authors", f.name, re.I) and not f.name.endswith((".py", ".pyc", ".pyi", ".h"))]
        kind = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").split("\n")[0]
        who = d.metadata.get("Author") or d.metadata.get("Author-email") or ""
        page = d.metadata.get("Home-page") or next(iter(d.metadata.get_all("Project-URL") or [""])).split(",")[-1].strip()
        body = "\n\n".join(Path(d.locate_file(f)).read_text(encoding="utf-8", errors="replace") for f in files)
        out.append((f"{name} {d.version}", body or f"Licence: {kind}. By {who}. {page}\n(The package has no licence file of its own.)"))
    line = "=" * 100
    return "".join(p if isinstance(p, str) else f"\n{line}\n{p[0]}\n{line}\n\n{p[1].strip()}\n" for p in out)
