"""Remote control: the user sees and drives this PC's screen from the phone app.

Only the user does this, never the model (RioFlow's own way is Sky Wave). It needs the phone's key, the "Remote control"
setting, and to be started on the phone; Ctrl+Alt+X on the PC, or a minute without the phone watching, stops it.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from desktop import config, skywave
from desktop.screen import Screen

_u32 = ctypes.WinDLL("user32")
BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
KEYS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20,
        "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD,
        "playpause": 0xB3, **{f"f{i}": 0x6F + i for i in range(1, 13)}}
EXTENDED = {0x5B, 0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0xAF, 0xAE, 0xAD, 0xB3}
IDLE = 60


class Remote:
    def __init__(self):
        self.on, self.by = False, ""              # by: whose screen it is shown on
        self.seen = 0.0
        self.held: set[str] = set()                # mouse buttons that are down
        self.lock = threading.Lock()               # one input at a time
        self.looking = threading.Lock()            # and one picture
        self.screen, self.size, self.count, self.born = None, None, 0, int(time.time())
        self.fresh = threading.Condition()         # told about each new picture
        self.shot, self.want, self.shooting, self.blocked = None, (1280, 55), False, False

    def start(self, by: str = "Your phone"):
        if not config.load()["remote_control"]:
            raise RuntimeError("Remote control is switched off in RioFlow's settings on the PC.")
        self.on, self.seen, self.by = True, time.time(), by
        threading.Thread(target=self._timeout, daemon=True, name="remote-timeout").start()

    def stop(self):
        self.on = False
        for b in list(self.held):
            self._button(b, False)

    def _timeout(self):
        while self.on:
            if time.time() - self.seen > IDLE:
                self.stop()
            time.sleep(2)

    def _check(self):
        if not self.on:
            raise RuntimeError("Remote control was stopped.")

    # ------------------------------------------------------------ the picture
    def frame(self, have: str = "", width: int = 1280, quality: int = 55) -> tuple[bytes | None, str, str]:
        """The newest picture as (jpeg, its id, the pointer's place); no jpeg if nothing changed since `have` for a second."""
        self._check()
        with self.fresh:
            self.want = max(320, min(int(width), 2560)), max(20, min(int(quality), 90))
            self.seen = time.time()
            if not self.shooting:
                self.shooting, self.shot, self.blocked = True, None, False
                threading.Thread(target=self._shoot, daemon=True).start()
            self.fresh.wait_for(lambda: self.shot and self.shot[1] != have or not self.shooting, 1)
            shot, blocked = self.shot, self.blocked
        self._check()
        if blocked:
            raise RuntimeError("The PC's screen can't be read right now. It is locked, or Windows is showing a "
                               "security prompt, which only works at the PC.")
        pt = wintypes.POINT()
        _u32.GetCursorPos(ctypes.byref(pt))
        where = f"{pt.x / _u32.GetSystemMetrics(0):.4f},{pt.y / _u32.GetSystemMetrics(1):.4f}"
        return (shot[0], shot[1], where) if shot and shot[1] != have else (None, have, where)

    def _shoot(self):
        """Keep the newest picture ready while a phone is asking, so that asking never waits for the camera."""
        blocked = False
        try:
            with self.looking:
                while self.on and time.time() - self.seen < 3:
                    width, quality = self.want
                    if self.screen is None or self.size != (width, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)):
                        self.close()
                        self.screen = Screen(width).__enter__()
                        self.size = width, self.screen.sw, self.screen.sh
                    t = time.time()
                    if self.screen.shoot():
                        self.count += 1
                        shot = self.screen.jpeg(quality), f"{self.born}-{self.count}"
                        with self.fresh:
                            self.shot = shot
                            self.fresh.notify_all()
                    time.sleep(max(0.005, 0.04 - (time.time() - t)))
        except OSError:
            blocked = True
        finally:
            with self.looking:
                self.close()
            with self.fresh:
                self.shooting, self.blocked = False, blocked
                self.fresh.notify_all()

    def close(self):
        if self.screen:
            self.screen.__exit__()
            self.screen = None

    # ------------------------------------------------------------ the mouse and keyboard
    def _button(self, name: str, down: bool):
        _u32.mouse_event(BUTTONS[name][0 if down else 1], 0, 0, 0, 0)
        (self.held.add if down else self.held.discard)(name)

    @staticmethod
    def _key(vk: int, down: bool):
        _u32.keybd_event(vk, _u32.MapVirtualKeyW(vk, 0), (1 if vk in EXTENDED else 0) | (0 if down else 2), 0)

    def input(self, ev: dict) -> bool:
        """False when something else moved the pointer away before the click: a game, or someone at the PC."""
        self._check()
        ours = True
        kind = ev.get("type")
        with self.lock:
            if "x" in ev and "y" in ev:            # 0..1 across the main screen
                w, h = _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)
                x, y = (min(max(float(ev[k]), 0.0), 1.0) for k in ("x", "y"))
                x, y = min(round(x * w), w - 1), min(round(y * h), h - 1)
                _u32.SetCursorPos(x, y)
                if kind != "move":
                    time.sleep(0.02)               # let the app under it notice the pointer before the click
                    pt = wintypes.POINT()
                    _u32.GetCursorPos(ctypes.byref(pt))
                    ours = abs(pt.x - x) + abs(pt.y - y) < 12
            if kind in ("click", "down", "up"):
                button = ev.get("button", "left")
                if button not in BUTTONS:
                    raise ValueError("button must be left, right or middle")
                if kind == "click":
                    for _ in range(2 if ev.get("double") else 1):
                        self._button(button, True)
                        time.sleep(0.03)
                        self._button(button, False)
                        time.sleep(0.03)
                else:
                    self._button(button, kind == "down")
            elif kind == "wheel":
                dy = max(-2400, min(int(ev.get("dy", 0)), 2400))
                _u32.mouse_event(0x0800, 0, 0, ctypes.c_ulong(dy & 0xFFFFFFFF), 0)
            elif kind == "text":
                skywave._type_unicode(str(ev.get("text", ""))[:5000])
            elif kind == "key":
                self._combo(str(ev.get("keys", "")))
            elif kind != "move":
                raise ValueError("unknown input")
        return ours

    def _combo(self, keys: str):
        """'ctrl+c', 'alt+tab', 'win', 'enter'."""
        vks = []
        for k in keys.lower().split("+"):
            if k in KEYS:
                vks.append(KEYS[k])
            elif len(k) == 1 and k.isascii() and k.isalnum():
                vks.append(ord(k.upper()))
            else:
                raise ValueError(f"unknown key '{k}'")
        for vk in vks:
            self._key(vk, True)
        time.sleep(0.03)
        for vk in reversed(vks):
            self._key(vk, False)


REMOTE = Remote()
