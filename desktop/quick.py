"""Ctrl+Alt+Space from anywhere in Windows: RioFlow opens with an empty message box. Off until it is switched on."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from desktop import config

ID, WM_HOTKEY, WM_QUIT = 0x5258, 0x0312, 0x0012
on_press = None                                # set when there is a window (desktop/main.py)
_thread: threading.Thread | None = None
_lock = threading.Lock()


def _listen(ready: threading.Event, took: list):
    user32, msg = ctypes.windll.user32, wintypes.MSG()
    took.append(bool(user32.RegisterHotKey(None, ID, 0x0002 | 0x0001 | 0x4000, 0x20)))      # CTRL|ALT|NOREPEAT, space
    ready.set()
    if not took[0]:
        return
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY and on_press:
            try:
                on_press()
            except Exception:                  # the window is just closing
                pass
    user32.UnregisterHotKey(None, ID)


def switch(on: bool):
    """RuntimeError when another program has these keys."""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            if on:
                return
            ctypes.windll.user32.PostThreadMessageW(_thread.ident, WM_QUIT, 0, 0)
            _thread.join(3)
        if on:
            ready, took = threading.Event(), []
            _thread = threading.Thread(target=_listen, args=(ready, took), daemon=True, name="quick-ask")
            _thread.start()
            ready.wait(5)
            if not took or not took[0]:
                raise RuntimeError("Another program already uses Ctrl+Alt+Space.")


def begin():
    if config.load()["quick_ask"]:
        try:
            switch(True)
        except RuntimeError:                   # it stays on: maybe the other program is closed next time
            pass
