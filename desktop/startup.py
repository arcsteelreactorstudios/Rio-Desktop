"""RioFlow starting with Windows: in the background, with the model and KaliBridge the user chose already on."""
from __future__ import annotations

import sys
import threading
import time
import winreg

from desktop import config, local_server
from desktop.kalibridge import KALI
from desktop.runtime import RUNTIME

FLAG = "--startup"                            # how Windows starts RioFlow
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
KALI_TRIES, KALI_WAIT = 3, 20                 # Docker can need more than one try while Windows is still starting


def with_windows(on: bool):
    """Add RioFlow to the programs Windows starts for this user, or take it off."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            if not config.FROZEN:
                raise ValueError("Only the installed RioFlow can start with Windows.")
            winreg.SetValueEx(key, "Rio", 0, winreg.REG_SZ, f'"{sys.executable}" {FLAG}')
        else:
            try:
                winreg.DeleteValue(key, "Rio")
            except FileNotFoundError:
                pass


def run(notify):
    """After Windows started RioFlow: bring up what the user chose. notify(title, text) says what didn't work."""
    chosen = config.load()
    for wanted, job in ((chosen["start_model"], _model), (chosen["start_kalibridge"], _kalibridge)):
        if wanted:
            threading.Thread(target=job, args=(notify,), daemon=True, name="startup").start()


def _model(notify):
    """Load the model new chats start with, when it runs on this PC."""
    pid = config.default_model()["provider"]
    if pid == config.RIO_PROVIDER_ID:
        RUNTIME.start()
        return
    if pid == config.DOWNLOADS_ID:
        never = threading.Event()
        try:
            with RUNTIME.turn(never):
                RUNTIME.ensure(never, config.default_model()["model"])
        except RuntimeError as exc:
            notify("The default model didn't start", str(exc))
        return
    p = config.get_provider(pid)
    if not local_server.keeps_up(p):
        return
    try:
        local_server.bring_up(p, threading.Event(), RUNTIME.unload)
    except (RuntimeError, ValueError, OSError) as exc:
        notify(f"{p['label']} didn't start", str(exc))


def _kalibridge(notify):
    for left in reversed(range(KALI_TRIES)):
        try:
            KALI.start()
        except RuntimeError:
            return                            # the user is already starting or stopping it
        while KALI.busy:
            time.sleep(1)
        if not KALI.error or KALI.cancelled:
            return
        if left:
            time.sleep(KALI_WAIT)
    notify("KaliBridge didn't start", KALI.error[:200])
