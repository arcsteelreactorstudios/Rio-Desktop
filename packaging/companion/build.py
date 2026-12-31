"""Build RioFlow Companion (RioFlow on another Windows computer): packaging/dist/Companion. Uses the C# compiler that is part of Windows,
and PyInstaller for the helper that works on that computer when its user allows it (helper.py).

    .venv/Scripts/python packaging/companion/build.py
    ISCC.exe packaging/companion/companion.iss          # its installer: packaging/Output/RioFlowCompanionSetup-1.3.0.exe
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import webview

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "dist" / "Companion"
LIB = Path(webview.__file__).parent / "lib"                # Microsoft's WebView2, which pywebview brings along
NAMES = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]

if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir(parents=True)
for name in NAMES:
    shutil.copy(LIB / name, OUT)
shutil.copy(LIB / "runtimes" / "win-x64" / "native" / "WebView2Loader.dll", OUT)
(OUT / "LICENSES.txt").write_text("RioFlow Companion\n\n" + (HERE.parents[1] / "LICENSE").read_text(encoding="utf-8") + "\n\nMicrosoft Edge WebView2 SDK\n\n"
                                  + (HERE.parent / "licences" / "WebView2.txt").read_text(encoding="utf-8"), encoding="utf-8")
r = subprocess.run([Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe", "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/utf8output", "/codepage:65001", f"/out:{OUT / 'RioFlow Companion.exe'}", f"/win32icon:{HERE.parent / 'rio.ico'}", f"/win32manifest:{HERE / 'app.manifest'}",
                    *(f"/reference:{OUT / n}" for n in NAMES), "/reference:System.Web.Extensions.dll", HERE / "Companion.cs"], capture_output=True, text=True, encoding="utf-8")
print(r.stdout + r.stderr, end="")
if r.returncode:
    sys.exit(r.returncode)
sys.exit(subprocess.run([sys.executable, "-m", "PyInstaller", HERE / "helper.spec", "--noconfirm", "--distpath", OUT, "--workpath", HERE.parent / "build" / "companion"]).returncode)
