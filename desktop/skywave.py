"""Sky Wave: RioFlow operates Windows apps on the user's PC.

The user switches it on for a chat (the Sky Wave chip), or RioFlow asks for it with request_sky_wave, which
the user must approve; RioFlow can name an app to launch and control. While it is on, RioFlow reads windows
through Windows UI Automation (a numbered list of buttons, fields, menu items...), clicks, types,
presses keys, scrolls and launches apps, and the app's Sky Wave pane shows the screen live.
RioFlow's own window is never a target.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from difflib import SequenceMatcher
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)        # real pixel coordinates on scaled displays
except Exception:
    pass

import uiautomation as auto

from desktop.screen import Screen

OWN_PIDS = {os.getpid()}                     # RioFlow itself; on a laptop, also the Companion window
INTERACTIVE = {"ButtonControl", "EditControl", "HyperlinkControl", "MenuItemControl", "ListItemControl",
               "TabItemControl", "CheckBoxControl", "RadioButtonControl", "ComboBoxControl", "TreeItemControl",
               "SplitButtonControl", "DataItemControl", "SliderControl", "SpinnerControl", "DocumentControl",
               "MenuBarControl", "ToolBarControl"}
CONTEXT = {"TextControl", "HeaderItemControl", "TitleBarControl", "GroupControl", "PaneControl"}
KEY_NAMES = {"enter": "Enter", "return": "Enter", "tab": "Tab", "esc": "Esc", "escape": "Esc", "space": "Space",
             "backspace": "Back", "delete": "Delete", "del": "Delete", "up": "Up", "down": "Down", "left": "Left",
             "right": "Right", "home": "Home", "end": "End", "pageup": "PageUp", "pagedown": "PageDown",
             "insert": "Insert", **{f"f{i}": f"F{i}" for i in range(1, 13)}}
MODS = {"ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win", "cmd": "Win", "meta": "Win"}


# ------------------------------------------------------------------ typing any Unicode text (SendInput)
class _KI(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _type_unicode(text: str):
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            auto.SendKeys("{Enter}", waitTime=0.01)
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            code = int.from_bytes(units[i:i + 2], "little")
            for flags in (0x0004, 0x0004 | 0x0002):              # KEYEVENTF_UNICODE, then key up
                inp = _INPUT(type=1)
                inp.ki = _KI(0, code, flags, 0, 0)
                ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        time.sleep(0.004)


class SkyWave:
    unavailable = ""                  # why Sky Wave can't be switched on here (desktop/phone.py)

    def __init__(self):
        self.active_chat: str | None = None        # Sky Wave runs for one chat at a time
        self.target = None                          # the window RioFlow is working in
        self.refs: dict[int, auto.Control] = {}
        self.lock = threading.RLock()

    # ------------------------------------------------------------ state
    def on(self, chat_id: str):
        if self.unavailable:
            raise RuntimeError(self.unavailable)
        self.active_chat = chat_id

    def off(self):
        self.active_chat, self.target, self.refs = None, None, {}

    def is_on(self, chat_id: str) -> bool:
        return self.active_chat == chat_id

    def frame(self) -> bytes:
        with Screen(1600) as screen:
            screen.shoot()
            return screen.jpeg(65)

    # ------------------------------------------------------------ windows
    @staticmethod
    def _windows():
        out = []
        for w in auto.GetRootControl().GetChildren():
            try:
                if w.ProcessId in OWN_PIDS or not w.Name or w.IsOffscreen or w.ClassName in ("Progman", "WorkerW"):
                    continue
                r = w.BoundingRectangle
                if r.width() < 50 or r.height() < 50:
                    continue
                out.append(w)
            except Exception:
                continue
        return out

    def list_windows(self) -> list[str]:
        return [f"{w.Name} ({w.ControlTypeName.replace('Control', '').lower()})" for w in self._windows()]

    def _find_window(self, title: str):
        title = title.lower().strip()
        best, score = None, 0.0
        for w in self._windows():
            name = w.Name.lower()
            s = 1.0 if title in name else SequenceMatcher(None, title, name).ratio()
            if s > score:
                best, score = w, s
        if not best or score < 0.45:
            raise ValueError(f"no open window matches '{title}'. Open windows: {self.list_windows()}")
        return best

    def _target(self, window: str | None = None):
        if window:
            self.target = self._find_window(window)
        if self.target is not None:
            try:
                if self.target.Exists(0, 0):
                    return self.target
            except Exception:
                pass
        wins = self._windows()
        if not wins:
            raise RuntimeError("no app windows are open; use launch_app first")
        self.target = wins[0]                     # topmost window that isn't RioFlow
        return self.target

    def _activate(self, win):
        try:
            if win.GetWindowPattern().WindowVisualState == 2:      # minimized
                win.GetWindowPattern().SetWindowVisualState(0)
        except Exception:
            pass
        try:
            win.SetActive()
            win.SetFocus()
        except Exception:
            pass
        time.sleep(0.25)

    # ------------------------------------------------------------ tools
    def snapshot(self, window: str | None = None, max_elements: int = 150) -> dict:
        with self.lock:
            win = self._target(window)           # reading needs no focus: the user's screen stays as it is
            self.refs, lines, n, t0 = {}, [], 0, time.time()
            wr = win.BoundingRectangle
            for ctl, depth in auto.WalkControl(win, includeTop=False, maxDepth=30):
                if time.time() - t0 > 6 or n >= max_elements:
                    lines.append("...(more elements not listed; scroll or target a smaller window)")
                    break
                try:
                    kind = ctl.ControlTypeName
                    if kind not in INTERACTIVE and not (kind in CONTEXT and ctl.Name and kind == "TextControl"):
                        continue
                    r = ctl.BoundingRectangle
                    if r.width() < 3 or r.height() < 3 or ctl.IsOffscreen:
                        continue
                    name = (ctl.Name or ctl.AutomationId or "").replace("\n", " ").strip()[:80]
                    if kind == "TextControl":
                        if name:
                            lines.append(f"    text: {name}")
                        continue
                    value = ""
                    if kind in ("EditControl", "ComboBoxControl", "DocumentControl"):
                        try:
                            value = ctl.GetValuePattern().Value[:80]
                        except Exception:
                            pass
                    n += 1
                    self.refs[n] = ctl
                    label = kind.replace("Control", "").lower()
                    extra = f' = "{value}"' if value else ""
                    extra += "" if ctl.IsEnabled else " (disabled)"
                    lines.append(f"[{n}] {label} \"{name}\"{extra}")
                except Exception:
                    continue
            return {"window": win.Name, "size": f"{wr.width()}x{wr.height()} at ({wr.left},{wr.top})",
                    "elements": lines, "other_windows": [w for w in self.list_windows() if w.split(" (")[0] != win.Name][:15]}

    def _ctl(self, ref):
        ctl = self.refs.get(int(ref))
        if ctl is None:
            raise ValueError(f"[{ref}] is not in the last snapshot; call desktop_snapshot again")
        return ctl

    def click(self, ref=None, x=None, y=None, button: str = "left", double: bool = False) -> dict:
        with self.lock:
            win = self._target()
            self._activate(win)
            if ref is not None:
                ctl = self._ctl(ref)
                if button == "left" and not double:
                    try:                                  # click without moving the mouse when the app allows it
                        ctl.GetInvokePattern().Invoke()
                        time.sleep(0.6)
                        return {"clicked": f"[{ref}] {ctl.Name}", "how": "invoke"}
                    except Exception:
                        pass
                r = ctl.BoundingRectangle
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            if x is None or y is None:
                raise ValueError("give ref (from desktop_snapshot) or x and y screen pixels")
            x, y = int(x), int(y)
            if button == "right":
                auto.RightClick(x, y)
            elif double:
                auto.Click(x, y)
                auto.Click(x, y, waitTime=0.3)
            else:
                auto.Click(x, y, waitTime=0.6)
            return {"clicked": f"({x}, {y})", "button": button, "double": bool(double)}

    def type_text(self, text: str, ref=None, clear: bool = False, enter: bool = False) -> dict:
        with self.lock:
            self._activate(self._target())
            if ref is not None:
                ctl = self._ctl(ref)
                if clear:
                    try:
                        ctl.GetValuePattern().SetValue("")
                    except Exception:
                        pass
                try:
                    ctl.SetFocus()
                except Exception:
                    r = ctl.BoundingRectangle
                    auto.Click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            _type_unicode(text)
            if enter:
                auto.SendKeys("{Enter}")
            time.sleep(0.3)
            return {"typed": len(text), "enter": bool(enter)}

    def press_keys(self, keys: str) -> dict:
        """'ctrl+s', 'alt+f4', 'enter', 'ctrl+shift+n', 'win+r'."""
        with self.lock:
            self._activate(self._target())
            seq = ""
            for combo in keys.split():
                parts = combo.split("+")
                for m in parts[:-1]:
                    if m.lower() not in MODS:
                        raise ValueError(f"unknown modifier '{m}'")
                    seq += "{" + MODS[m.lower()] + "}"
                k = parts[-1]
                seq += "{" + KEY_NAMES[k.lower()] + "}" if k.lower() in KEY_NAMES else \
                    ("{" + k + "}" if k in "{}" else k.lower() if len(k) == 1 else k)
            auto.SendKeys(seq, waitTime=0.3)
            return {"pressed": keys}

    def scroll(self, direction: str = "down", amount: int = 3, ref=None) -> dict:
        with self.lock:
            win = self._target()
            self._activate(win)
            r = (self._ctl(ref) if ref is not None else win).BoundingRectangle
            auto.MoveTo((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            n = max(1, min(int(amount or 3), 25))
            (auto.WheelUp if direction == "up" else auto.WheelDown)(wheelTimes=n)
            time.sleep(0.3)
            return {"scrolled": direction, "times": n}

    def focus_window(self, title: str) -> dict:
        with self.lock:
            self.target = self._find_window(title)
            self._activate(self.target)
            return {"focused": self.target.Name}

    # ------------------------------------------------------------ launching apps
    @staticmethod
    def _start_menu() -> dict[str, str]:
        roots = [Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
                 Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
        apps = {}
        for root in roots:
            for lnk in root.rglob("*.lnk"):
                apps.setdefault(lnk.stem.lower(), str(lnk))
        try:                                                   # Store apps (Calculator, Photos, ...)
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                                 capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.splitlines():
                if "|" in line:
                    name, appid = line.rsplit("|", 1)
                    apps.setdefault(name.strip().lower(), "shell:AppsFolder\\" + appid.strip())
        except Exception:
            pass
        return apps

    def launch(self, app: str) -> dict:
        before = {w.NativeWindowHandle for w in self._windows()}
        target = app.strip()
        if not (os.path.exists(target) or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I)):
            apps = self._start_menu()
            key = target.lower().removesuffix(".exe")
            match = apps.get(key) or next((v for k, v in apps.items() if key in k), None)
            if not match:
                close = sorted(apps, key=lambda k: SequenceMatcher(None, key, k).ratio(), reverse=True)[:8]
                match = None if not close or SequenceMatcher(None, key, close[0]).ratio() < 0.6 else apps[close[0]]
                if not match:
                    raise ValueError(f"no installed app called '{app}'. Closest: {close}")
            target = match
        if target.startswith("shell:"):
            subprocess.Popen(["explorer.exe", target])
        else:
            os.startfile(target)
        for _ in range(40):                                    # wait for its window
            time.sleep(0.5)
            new = [w for w in self._windows() if w.NativeWindowHandle not in before]
            if new:
                self.target = new[0]
                self._activate(self.target)
                return {"launched": app, "window": self.target.Name,
                        "next": "call desktop_snapshot to see its controls"}
        try:                                                   # already running: it may have reused a window
            self.target = self._find_window(app)
            self._activate(self.target)
            return {"launched": app, "window": self.target.Name}
        except ValueError:
            return {"launched": app, "window": None, "note": "started, but no new window appeared yet; "
                    "call desktop_snapshot in a moment", "open_windows": self.list_windows()[:15]}


SKY = SkyWave()
STOP_HOTKEY = "Ctrl+Alt+X"


def watch_stop_hotkey(on_stop):
    """Ctrl+Alt+X anywhere in Windows turns Sky Wave off, even when RioFlow's window is behind the app it drives."""
    def loop():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 0x5257, 0x0002 | 0x0001 | 0x4000, ord("X")):  # CTRL|ALT|NOREPEAT
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:                                                     # WM_HOTKEY
                try:
                    on_stop()
                except Exception:
                    pass
    threading.Thread(target=loop, daemon=True, name="skywave-hotkey").start()
