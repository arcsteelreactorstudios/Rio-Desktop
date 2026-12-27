"""Build the phone app: packaging/Output/Rio.apk. Needs the Android SDK (build-tools, a platform) and a JDK.

    .venv/Scripts/python packaging/android/build.py

The signing key is created once in rio.keystore. Keep it: phones only accept updates signed with the same key.
"""
import os
import secrets
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE / "build"
APK = HERE.parent / "Output" / "Rio.apk"
SDK = Path(os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk")
TOOLS = max((SDK / "build-tools").iterdir(), key=lambda p: [int(x) for x in p.name.split("-")[0].split(".")])
JAR = max((SDK / "platforms").iterdir()) / "android.jar"
KEYSTORE, PASSFILE = HERE / "rio.keystore", HERE / "rio.keystore.pass"


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{Path(str(cmd[0])).name} failed:\n{r.stdout}{r.stderr}")


if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "classes").mkdir(parents=True)
icon = HERE / "res" / "mipmap-xxxhdpi" / "ic_launcher.png"
Image.open(HERE.parent / "rio.png").convert("RGBA").resize((192, 192), Image.LANCZOS).save(icon)
if not KEYSTORE.exists():
    PASSFILE.write_text(secrets.token_urlsafe(24))
    run("keytool", "-genkeypair", "-keystore", KEYSTORE, "-storepass:file", PASSFILE, "-alias", "rio", "-keyalg", "RSA",
        "-keysize", "3072", "-validity", "10000", "-dname", "CN=Arcsteel Reactor Studios")
run(TOOLS / "aapt2.exe", "compile", "--dir", HERE / "res", "-o", OUT / "res.zip")
run(TOOLS / "aapt2.exe", "link", "-I", JAR, "--manifest", HERE / "AndroidManifest.xml", "--java", OUT / "gen", "-o", OUT / "raw.apk", OUT / "res.zip")
run("javac", "--release", "17", "-Xlint:-options", "-cp", JAR, "-d", OUT / "classes", *HERE.glob("src/**/*.java"), *OUT.glob("gen/**/*.java"))
run(TOOLS / "d8.bat", "--release", "--min-api", "30", "--lib", JAR, "--output", OUT, *(OUT / "classes").rglob("*.class"))
with zipfile.ZipFile(OUT / "raw.apk", "a", zipfile.ZIP_DEFLATED) as z:
    z.write(OUT / "classes.dex", "classes.dex")
run(TOOLS / "zipalign.exe", "-f", "4", OUT / "raw.apk", OUT / "aligned.apk")
run(TOOLS / "apksigner.bat", "sign", "--ks", KEYSTORE, "--ks-pass", f"file:{PASSFILE}", "--out", APK, OUT / "aligned.apk")
run(TOOLS / "apksigner.bat", "verify", APK)
print(f"{APK} ({APK.stat().st_size / 1024:.0f} KB)")
