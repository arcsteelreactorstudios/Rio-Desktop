"""Make packaging/Output/update.signed, which goes with every release on GitHub: installed copies read it to update themselves
(desktop/updates.py, packaging/companion/Companion.cs). Build both installers first.

    .venv/Scripts/python packaging/release.py

Its first line is a signature, its second line what the newest version is. The key that signs is packaging/update.pem. It is never published:
whoever has it can put programs on every PC that runs RioFlow. Without it no installed copy accepts an update, so keep a copy somewhere safe.
"""
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def signed(key, about: dict) -> bytes:
    text = json.dumps(about, sort_keys=True).encode()
    return base64.b64encode(key.sign(text, padding.PKCS1v15(), hashes.SHA256())) + b"\n" + text


def entry(version: str, file: Path) -> dict:
    return {"version": version, "file": file.name, "size": file.stat().st_size, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}


if __name__ == "__main__":
    from desktop import config, updates
    companion = re.search(r"^AppVersion=(.+)$", (HERE / "companion" / "companion.iss").read_text(encoding="utf-8"), re.M)[1].strip()
    assert companion == config.COMPANION
    key = serialization.load_pem_private_key((HERE / "update.pem").read_bytes(), None)
    out = HERE / "Output" / "update.signed"
    out.write_bytes(signed(key, {"tag": f"v{config.VERSION}",
                                 "rioflow": entry(config.VERSION, HERE / "Output" / f"RioFlowSetup-{config.VERSION}.exe"),
                                 "companion": entry(companion, HERE / "Output" / f"RioFlowCompanionSetup-{companion}.exe")}))
    print(out, updates.read(out.read_bytes()))                    # fails when the apps wouldn't accept it
