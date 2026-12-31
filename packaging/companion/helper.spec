# PyInstaller spec for RioFlow Companion's helper, run by build.py: a small one-folder program next to the window.
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import licences  # noqa: E402

a = Analysis(
    [str(Path(SPECPATH) / "helper.py")],
    pathex=[str(ROOT)],
    hiddenimports=["desktop.hands", "desktop.screen", "desktop.skywave", "uiautomation", "comtypes.stream"],
    excludes=["numpy", "tkinter", "torch", "setuptools", "pip", "PIL.AvifImagePlugin", "PIL.WebPImagePlugin", "PIL.ImageTk", "PIL.ImageCms", "PIL.ImageFont", "unittest", "pydoc"],
)
texts = ROOT / "packaging" / "build" / "helper-LICENSES.txt"
texts.write_text(licences.text([x[0] for x in [*a.pure, *a.binaries, *a.datas]]), encoding="utf-8")
a.datas += [("LICENSES.txt", str(texts), "DATA")]
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name="RioFlow Helper", icon=str(ROOT / "packaging" / "rio.ico"),
          console=True, upx=False)                # the window starts it without a console; it needs its input and output
COLLECT(exe, a.binaries, a.datas, name="helper", upx=False)
