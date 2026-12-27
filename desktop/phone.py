"""RioFlow on an Android phone: over the home Wi-Fi, or from any network through Tailscale.

The phone gets the same interface as the app window, over HTTPS on PHONE_PORT. The certificate is made on this PC and
the phone app accepts only that one; every /api request needs the phone's own key. USB is needed once, to install the
app and hand over the addresses, the key and the certificate's fingerprint. Nothing listens until a phone is connected.

Away from home the phone uses this PC's Tailscale address: a private, encrypted network between the user's own
devices, so nothing here is open to the internet. The app checks the certificate on every address it tries.

    pythonw -m desktop.phone            # serve the phone next to a RioFlow app that is already open, using its engine
    python  -m desktop.phone --connect  # the same, and set up the plugged-in phone first
"""
from __future__ import annotations

import datetime
import hashlib
import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import keyring

from desktop import config, devices

PHONE_PORT = 47615
PACKAGE = "com.arcsteel.rio"
CERT, CERT_KEY = config.HOME / "phone-cert.pem", config.HOME / "phone-cert.key"
_KEY_NAME = f"phone:{config.HOME}"
_key: str | None = None
_thread: threading.Thread | None = None
_addresses: tuple[float, dict] = (0.0, {})


# ------------------------------------------------------------------ the phone's key and the certificate
def key(create: bool = False) -> str:
    """The phone's key, or "" when no phone is connected."""
    global _key
    if _key is None:
        _key = keyring.get_password(config.KEYRING_SERVICE, _KEY_NAME) or ""
    if create and not _key:
        new = secrets.token_urlsafe(32)
        keyring.set_password(config.KEYRING_SERVICE, _KEY_NAME, new)
        _key = new
    return _key


def _fingerprint() -> str:
    """SHA-256 of the certificate, which is made on first use."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    if not (CERT.exists() and CERT_KEY.exists()):
        k = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "RioFlow")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650)).sign(k, hashes.SHA256()))
        CERT_KEY.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        CERT.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    der = x509.load_pem_x509_certificate(CERT.read_bytes()).public_bytes(serialization.Encoding.DER)
    return hashlib.sha256(der).hexdigest()


def safety_code() -> str:
    """The start of the fingerprint, to compare by eye in RioFlow Companion on another computer."""
    f = _fingerprint()
    return " ".join(f[i:i + 4] for i in range(0, 20, 4))


# ------------------------------------------------------------------ serving
def serve() -> bool:
    """Listen for the phone. False if another RioFlow on this PC already does."""
    global _thread
    if _thread and _thread.is_alive():
        return True
    import uvicorn

    from desktop.server import app
    _fingerprint()
    sock = socket.socket()
    try:
        sock.bind(("0.0.0.0", PHONE_PORT))
    except OSError:
        sock.close()
        print(f"port {PHONE_PORT} is taken: another RioFlow is already serving the phone", flush=True)
        return False
    srv = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, log_config=None, proxy_headers=False,
                                        ssl_certfile=str(CERT), ssl_keyfile=str(CERT_KEY)))
    _thread = threading.Thread(target=srv.run, args=([sock],), daemon=True, name="phone")
    _thread.start()
    return True


# ------------------------------------------------------------------ setting up a phone over USB
def _adb(*args: str, timeout: int = 20) -> str:
    sdk = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    adb = shutil.which("adb") or (str(sdk) if sdk.exists() else None)
    if not adb:
        raise RuntimeError("RioFlow needs Android's adb tool (platform-tools) on this PC to set up the phone.")
    try:
        r = subprocess.run([adb, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise RuntimeError("The phone didn't answer. Unplug it, plug it in again and retry.") from None
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300] or "adb failed")
    return r.stdout


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))              # sends nothing: only asks Windows which address it would use
            return s.getsockname()[0]
    except OSError:                                  # no network at all
        return ""


def addresses() -> dict:
    """Where the phone can reach this PC: {"home": ip or "", "away": the Tailscale ip or ""}."""
    global _addresses
    if time.time() - _addresses[0] < 15:             # asked for with every refresh, and slow to look up
        return _addresses[1]
    import psutil
    stats = psutil.net_if_stats()
    away = next((a.address for name, addrs in psutil.net_if_addrs().items() if "tailscale" in name.lower()
                 and name in stats and stats[name].isup for a in addrs if a.family == socket.AF_INET
                 and ipaddress.ip_address(a.address) in ipaddress.ip_network("100.64.0.0/10")), "")
    home = _lan_ip()
    _addresses = (time.time(), {"home": "" if home == away else home, "away": away})
    return _addresses[1]


def connect(person: str = "") -> dict:
    """Install the app on the plugged-in phone and open it, signed in to this PC as this person ("" is the admin)."""
    apk = next((p for p in (config.BUNDLE / "phone" / "Rio.apk", config.PROJECT / "packaging" / "Output" / "Rio.apk")
                if p.exists()), None)
    if not apk:
        raise RuntimeError("This copy of RioFlow doesn't include the phone app.")
    found = re.findall(r"^(?!emulator-)(\S+)\s+(device|unauthorized)\b", _adb("devices"), re.M)
    ready = [serial for serial, state in found if state == "device"]
    if not ready:
        raise RuntimeError("Unlock the phone and tap Allow on its USB debugging message, then try again." if found else
                           "No phone found. Plug it in with a USB cable and turn on USB debugging.")
    if not serve():
        raise RuntimeError("Another RioFlow on this PC is already serving the phone.")
    _adb("-s", ready[0], "install", "-r", str(apk), timeout=120)
    own = devices.add("Phone app", person) if person else key(create=True)
    _adb("-s", ready[0], "shell", "am", "start", "-n", f"{PACKAGE}/.MainActivity", "--es", "key", own,
         "--es", "host", ",".join(a for a in addresses().values() if a), "--es", "pin", _fingerprint())
    return {"ok": True}


def disconnect() -> dict:
    """Forget the phone's key: the phone is refused from now on."""
    global _key
    if key():
        keyring.delete_password(config.KEYRING_SERVICE, _KEY_NAME)
    _key = ""
    return {"ok": True}


# ------------------------------------------------------------------ next to a RioFlow app that is already open
def main():
    from desktop.mcp import HUB
    from desktop.runtime import RUNTIME
    from desktop.skywave import SKY
    config.ATTACH = os.environ.get("RIO_ATTACH", "http://127.0.0.1:8095")
    config.BROWSER_PROFILE = config.HOME / "browser-profile-phone"     # the open app holds the usual one
    SKY.unavailable = "Sky Wave can't be used from the phone yet: its stop shortcut only reaches the RioFlow app on the PC."
    if not serve():
        sys.exit(1)
    RUNTIME.start()
    HUB.start_all()
    if "--connect" in sys.argv:
        connect()
    print("RioFlow is serving the phone", flush=True)
    try:
        threading.Event().wait()
    finally:
        HUB.close()


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = sys.stderr = open(config.HOME / "rio-phone.log", "w", encoding="utf-8", errors="replace", buffering=1)
    main()
