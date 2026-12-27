# PyInstaller spec for Rio Desktop: a one-folder build in dist/Rio.
#   .venv\Scripts\pyinstaller packaging\rio.spec --noconfirm --distpath packaging\dist --workpath packaging\build
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, SPECPATH)
import licences  # noqa: E402
LLAMA = ROOT / "tools" / "llama-b13544"          # the Vulkan build: any GPU, and the CPU

datas = [
    (str(ROOT / "desktop" / "web"), "desktop/web"),
    (str(ROOT / "kalibridge"), "kalibridge"),                          # the optional Kali add-on, unchanged
    (str(ROOT / "data" / "rio_template_qwen35.jinja"), "data"),
    (str(ROOT / "packaging" / "Output" / "Rio.apk"), "phone"),      # built by packaging/android/build.py
    # llama-server and the DLLs it loads (not the other llama.cpp tools); CUDA builds download on first run
    *[(str(p), "llama") for p in LLAMA.iterdir()
      if p.name == "llama-server.exe" or (p.suffix == ".dll" and (not p.stem.endswith("-impl") or p.stem == "llama-server-impl"))],
    # the Visual C++ runtime llama.cpp needs, for PCs that don't have it installed
    *[(rf"C:\Windows\System32\{d}", "llama") for d in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")],
]

hidden = (collect_submodules("uvicorn") + collect_submodules("desktop")
          + ["agent.tools", "agent.mcp_client", "tzdata", "psutil", "keyring.backends.Windows", "webview.platforms.edgechromium", "uiautomation", "comtypes.stream", "sherpa_onnx", "onnxruntime"])

a = Analysis(
    [str(ROOT / "packaging" / "rio_main.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("sherpa_onnx") + collect_dynamic_libs("onnxruntime"),      # voice mode
    datas=datas,
    hiddenimports=hidden,
    excludes=["torch", "transformers", "datasets", "tensorflow", "matplotlib", "pandas", "scipy",
              "IPython", "jupyter", "notebook", "tkinter", "unsloth", "peft", "trl", "accelerate"],
    noarchive=False,
)
texts = ROOT / "packaging" / "build" / "LICENSES.txt"
texts.write_text(licences.text([x[0] for x in [*a.pure, *a.binaries, *a.datas]]), encoding="utf-8")
a.datas += [("LICENSES.txt", str(texts), "DATA")]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Rio",
    icon=str(ROOT / "packaging" / "rio.ico"),
    console=False,
    upx=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Rio", upx=False)
