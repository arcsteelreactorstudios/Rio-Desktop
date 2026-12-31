"""Sky Wave: RioFlow operates Windows apps on the user's PC.

The user switches it on for a chat (the Sky Wave chip), or RioFlow asks for it with request_sky_wave, which
the user must approve; RioFlow can name an app to launch and control. While it is on, RioFlow reads windows
through Windows UI Automation (a numbered list of buttons, fields, menu items...), clicks, types,
presses keys, scrolls and launches apps, and the app's Sky Wave pane shows the screen live.
RioFlow's own window is never a target.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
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

from desktop.screen import Screen, screen_of, screens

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
        self.hwnd = 0                               # its handle, also for the thread that shows the screen
        self.refs: dict[int, auto.Control] = {}
        self.numbers: dict[tuple, int] = {}         # a control keeps its number for as long as it exists
        self.shown: tuple[int, list[str]] = 0, []   # the window and its list that the model saw last
        self.again = False                          # it was just told that nothing changed
        self.looked: tuple | None = None            # where the last picture was taken, and what was on it
        self.make_way = lambda x, y: None           # called before a click there (RioFlow Companion's bar)
        self.lock = threading.RLock()

    # ------------------------------------------------------------ state
    def on(self, chat_id: str):
        if self.unavailable:
            raise RuntimeError(self.unavailable)
        self.active_chat = chat_id

    def off(self):
        self.active_chat, self.target, self.hwnd = None, None, 0
        self.refs, self.numbers, self.shown, self.again, self.looked = {}, {}, (0, []), False, None

    def is_on(self, chat_id: str) -> bool:
        return self.active_chat == chat_id

    def frame(self) -> bytes:
        """The screen with the window RioFlow works in."""
        with Screen(1600, screen_of(self.hwnd)) as screen:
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
        win = self._choose(window)
        self.hwnd = win.NativeWindowHandle or 0
        return win

    def _choose(self, window: str | None):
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
        if win.NativeWindowHandle and ctypes.windll.user32.GetForegroundWindow() == win.NativeWindowHandle:
            return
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
    def _number(self, ctl) -> int:
        rid = tuple(ctl.GetRuntimeId() or ()) or (id(ctl),)
        return self.numbers.setdefault(rid, len(self.numbers) + 1)

    def _read(self, win, most: int = 150, seconds: float = 6) -> tuple[list[str], bool]:
        """The window's controls as lines, and whether that is all of them."""
        refs, lines, whole, t0 = {}, [], True, time.time()
        for ctl, _depth in auto.WalkControl(win, includeTop=False, maxDepth=30):
            if time.time() - t0 > seconds or len(refs) >= most:
                whole = False
                break
            try:
                kind = ctl.ControlTypeName
                if kind not in INTERACTIVE and not (kind == "TextControl" and ctl.Name):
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
                n = self._number(ctl)
                refs[n] = ctl
                label = kind.replace("Control", "").lower()
                extra = f' = "{value}"' if value else ""
                extra += "" if ctl.IsEnabled else " (disabled)"
                lines.append(f"[{n}] {label} \"{name}\"{extra}")
            except Exception:
                continue
        self.refs = refs
        return lines, whole

    def _where(self, win) -> dict:
        r, out = win.BoundingRectangle, {"window": win.Name}
        out["size"] = f"{r.width()}x{r.height()} at ({r.left},{r.top})"
        if len(every := screens()) > 1:
            here = screen_of(win.NativeWindowHandle or 0)
            out["screen"] = f"{every.index(here) + 1 if here in every else 1} of {len(every)}, counted from the left"
        return out

    def _list(self, win, seconds: float = 6, most: int = 150) -> dict:
        lines, whole = self._read(win, most, seconds)
        self.shown = win.NativeWindowHandle or 0, lines
        more = [] if whole else ["...(more elements not listed; scroll or target a smaller window)"]
        out = {**self._where(win), "elements": lines + more}
        if len(self.refs) < 4:
            out["note"] = "This app shows few of its controls here. desktop_look gives you a picture of the window to click on."
        return out

    def snapshot(self, window: str | None = None, max_elements: int = 150) -> dict:
        with self.lock:
            win = self._target(window)           # reading needs no focus: the user's screen stays as it is
            before = self.shown
            out = self._list(win, most=max_elements)
            if before == self.shown and before[1] and not self.again:
                self.again = True                # asked once more, it gets the whole list: the old one may be gone from its memory
                return {**self._where(win), "unchanged": "Exactly the same as when you last looked, and the numbers still count. Don't look again: do the next step."}
            self.again = False
            return {**out, "other_windows": [w for w in self.list_windows() if w.split(" (")[0] != win.Name][:15]}

    def look(self, window: str | None = None) -> dict:
        """A picture of the window, for apps that don't tell Windows what is in them."""
        with self.lock:
            win = self._target(window)
            self._activate(win)
            r = win.BoundingRectangle
            every = screens()
            left, top = max(r.left, min(s[0] for s in every)), max(r.top, min(s[1] for s in every))
            right, bottom = min(r.right, max(s[0] + s[2] for s in every)), min(r.bottom, max(s[1] + s[3] for s in every))
            if right - left < 20 or bottom - top < 20:
                raise RuntimeError("that window isn't on any screen")
            area = left, top, right - left, bottom - top
            with Screen(1280, area) as screen:
                screen.shoot()
                mark = hashlib.sha256(ctypes.string_at(screen.parts[1][3], screen.w * screen.h * 4)).digest()
                data = screen.jpeg(80)
            same = self.looked == (area, mark) and not self.again
            self.looked, self.again = (area, mark), same
            if same:
                return {**self._where(win), "unchanged": "The window looks exactly as in your last picture. Don't look again: do the next step."}
            return {"file": "window.jpg", "data": base64.b64encode(data).decode(), **self._where(win),
                    "note": "You can see the window now. To click something on it, call desktop_click with px and py: how far it is from the left and the top "
                            "of this picture, each from 0 to 1000."}

    def _after(self, win, before: set[int], result: dict) -> dict:
        """What an action changed goes with its result, so that the model needn't look again."""
        self.again = False
        for new in [w for w in self._windows() if w.NativeWindowHandle not in before][:1]:
            try:
                own = new.ProcessId == win.ProcessId
            except Exception:                    # the window that was used is gone
                own = True
            if own:                              # a dialog, or the next window of the app
                self.target = new
                result["opened"] = "a new window, which is the target now"
            else:
                result["opened"] = f"a window of another program: {new.Name}. desktop_focus_window makes it the target."
        now = self._target()
        old, had = self.shown
        out = self._list(now, 3)
        lines = self.shown[1]
        if old != self.shown[0] or not had:
            return {**result, **out}
        fresh = [x for x in lines if x not in set(had)]
        if not fresh and len(lines) == len(had):
            return {**result, "window": now.Name, "changed": "nothing in the list of controls"}
        if len(fresh) > len(lines) * 0.6:
            return {**result, **out}
        return {**result, "window": now.Name, "changed": fresh, "no_longer_there": [x for x in had if x not in set(lines)][:30],
                "note": "Everything else is as before, with the same numbers."}

    def _open(self) -> set[int]:
        return {w.NativeWindowHandle for w in self._windows()}

    def _ctl(self, ref):
        ctl = self.refs.get(int(ref))
        if ctl is None:
            raise ValueError(f"[{ref}] is not in the last snapshot; call desktop_snapshot again")
        return ctl

    def click(self, ref=None, x=None, y=None, button: str = "left", double: bool = False, px=None, py=None) -> dict:
        with self.lock:
            win, before = self._target(), self._open()
            self._activate(win)
            if ref is not None:
                ctl = self._ctl(ref)
                if button == "left" and not double:
                    try:                                  # click without moving the mouse when the app allows it
                        ctl.GetInvokePattern().Invoke()
                    except Exception:
                        pass
                    else:
                        time.sleep(0.6)
                        return self._after(win, before, {"clicked": f"[{ref}]"})
                r = ctl.BoundingRectangle
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            elif px is not None and py is not None:
                if not self.looked:
                    raise ValueError("px and py are places on the picture of desktop_look: call that first")
                (left, top, width, height), _ = self.looked
                x, y = (at + min(max(float(p), 0), 999) * size / 1000 for at, p, size in ((left, px, width), (top, py, height)))
            if x is None or y is None:
                raise ValueError("give ref (from desktop_snapshot), px and py (on the picture of desktop_look) or x and y screen pixels")
            x, y = int(x), int(y)
            self.make_way(x, y)
            if button == "right":
                auto.RightClick(x, y)
            elif double:
                auto.Click(x, y)
                auto.Click(x, y, waitTime=0.3)
            else:
                auto.Click(x, y, waitTime=0.6)
            return self._after(win, before, {"clicked": f"({x}, {y})", "button": button, "double": bool(double)})

    def type_text(self, text: str, ref=None, clear: bool = False, enter: bool = False) -> dict:
        with self.lock:
            win, before = self._target(), self._open()
            self._activate(win)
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
                    self.make_way((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                    auto.Click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            _type_unicode(text)
            if enter:
                auto.SendKeys("{Enter}")
            time.sleep(0.3)
            return self._after(win, before, {"typed": len(text), "enter": bool(enter)})

    def press_keys(self, keys: str) -> dict:
        """'ctrl+s', 'alt+f4', 'enter', 'ctrl+shift+n', 'win+r'."""
        with self.lock:
            win, before = self._target(), self._open()
            self._activate(win)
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
            return self._after(win, before, {"pressed": keys})

    def scroll(self, direction: str = "down", amount: int = 3, ref=None) -> dict:
        with self.lock:
            win, before = self._target(), self._open()
            self._activate(win)
            r = (self._ctl(ref) if ref is not None else win).BoundingRectangle
            auto.MoveTo((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            n = max(1, min(int(amount or 3), 25))
            (auto.WheelUp if direction == "up" else auto.WheelDown)(wheelTimes=n)
            time.sleep(0.3)
            return self._after(win, before, {"scrolled": direction, "times": n})

    def focus_window(self, title: str) -> dict:
        with self.lock:
            win = self._target(title)
            self._activate(win)
            return {"focused": win.Name, **self._list(win)}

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
        before = self._open()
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
                self._activate(self._target())
                return {"launched": app, **self._list(self.target)}
        try:                                                   # already running: it may have reused a window
            self._activate(self._target(app))
            return {"launched": app, **self._list(self.target)}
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
