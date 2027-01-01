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
import queue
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

from desktop import words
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


def _plain(text: str) -> str:
    """A name as it is compared: "&Copy..." and "the Copy button" are both "copy"."""
    text = re.sub(r"[^\w\s/:+#%-]", " ", (text or "").lower().replace("&", ""))
    text = re.sub(r"^\s*the\s+|\s+(button|tab|menu|menu item|icon|field|link|item|option|checkbox|box)\s*$", " ", text)
    return " ".join(text.split())


ALIKE = str.maketrans("il|o", "1110")            # Windows' reader takes OK for 0K


def _fits(name: str, said: str) -> int:
    """How well what a control says fits the name the model gave: 2 the same, 1 it holds it as whole words, 0 no."""
    name, said = _plain(name), _plain(said)
    if not name or not said:
        return 0
    return 2 if name == said else int(f" {name} " in f" {said} ")


class NotAnswering(RuntimeError):
    """A program is frozen or busy. Asking it anything would wait until it is done, however long that takes."""


def _answers(hwnd: int, seconds: float = 1) -> bool:
    got = ctypes.c_size_t()
    return bool(ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(hwnd), 0, 0, 0, 2, int(seconds * 1000), ctypes.byref(got)))   # WM_NULL, give up when it hangs


def _title(hwnd: int) -> str:
    text = ctypes.create_unicode_buffer(200)
    ctypes.windll.user32.InternalGetWindowText(wintypes.HWND(hwnd), text, 200)      # Windows' own copy: it doesn't ask the program
    return text.value


def _top_windows() -> list[int]:
    found, each = [], ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    ctypes.windll.user32.EnumWindows(each(lambda h, _: found.append(h) or True), 0)
    return [h for h in found if ctypes.windll.user32.IsWindowVisible(wintypes.HWND(h))]


class SkyWave:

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
        self.jobs: queue.Queue | None = None        # windows are used from one thread, which may get stuck in a program
        self.stuck = False                          # it is, in a job that was given up
        self.job = 0                                # the job that counts; an older one must not press anything any more
        self.mine = threading.local()

    # ------------------------------------------------------------ one job at a time, never for ever
    LIMIT = 75                                      # seconds

    def _work(self, jobs):
        _com = auto.UIAutomationInitializerInThread()         # every thread that asks about windows needs its own
        while True:
            number, fn, args, kw, box = jobs.get()
            self.mine.job = number
            try:
                box["out"] = fn(*args, **kw)
            except BaseException as exc:
                box["exc"] = exc
            self.stuck = False
            box["done"].set()

    def do(self, fn, *args, stopped=lambda: False, **kw):
        """Do one of the jobs below. RuntimeError when it takes too long, which is when a program hangs."""
        if self.stuck:
            raise NotAnswering("A program on this computer is still frozen, and Sky Wave waits for it. Nothing was done. Tell the user which program you were using: "
                               "they can wait for it or close it.")
        if self.jobs is None:
            self.jobs = queue.Queue()
            threading.Thread(target=self._work, args=(self.jobs,), daemon=True, name="skywave").start()
        self.job += 1
        box, end = {"done": threading.Event()}, time.time() + self.LIMIT + len(str(kw.get("text") or "")) / 50
        self.jobs.put((self.job, fn, args, kw, box))
        while not box["done"].wait(0.1):
            if stopped() or time.time() > end:
                self.job += 1
                self.stuck = not box["done"].is_set()
                raise RuntimeError("Stopped by the user." if stopped() else "That took too long: the program is probably frozen. It is not known whether it was done. "
                                   "Look at the window before you do it again, and tell the user if it stays like this.")
        if "exc" in box:
            raise box["exc"]
        return box["out"]

    def _still_wanted(self):
        """Right before anything is pressed or typed: a job that hung and was given up must not go on when the program wakes up."""
        if getattr(self.mine, "job", self.job) != self.job:
            raise RuntimeError("given up")

    # ------------------------------------------------------------ state
    def on(self, chat_id: str):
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
        for h in _top_windows():
            try:
                if not _title(h) or not _answers(h):                    # a frozen one would hold up everything
                    continue
                w = auto.ControlFromHandle(h)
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
            self._frozen(window)
        elif self.hwnd and ctypes.windll.user32.IsWindow(wintypes.HWND(self.hwnd)) and not _answers(self.hwnd, self.PATIENCE):
            raise NotAnswering(f"{_title(self.hwnd)} is frozen or busy and doesn't answer. Nothing was done. Wait a little and look again; if it stays like this, tell the user.")
        win = self._choose(window)
        self.hwnd = win.NativeWindowHandle or 0
        return win

    PATIENCE = 15                                   # seconds for a program that is loading something

    def _frozen(self, window: str):
        """NotAnswering when the window that is asked for is there, but hangs."""
        wanted = window.lower().strip()
        for h in _top_windows():
            if wanted in _title(h).lower():
                if _answers(h, self.PATIENCE):
                    return
                raise NotAnswering(f"{_title(h)} is frozen or busy and doesn't answer. Nothing was done. Wait a little and try again; if it stays like this, tell the user.")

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
            out["note"] = "This app shows few of its controls here. desktop_look gives you a picture of the window; desktop_click with the name of a thing finds its words on the screen."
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

    @staticmethod
    def _area(win) -> tuple[int, int, int, int]:
        """The part of the window that is on a screen."""
        r, every = win.BoundingRectangle, screens()
        left, top = max(r.left, min(s[0] for s in every)), max(r.top, min(s[1] for s in every))
        right, bottom = min(r.right, max(s[0] + s[2] for s in every)), min(r.bottom, max(s[1] + s[3] for s in every))
        if right - left < 20 or bottom - top < 20:
            raise RuntimeError("that window isn't on any screen")
        return left, top, right - left, bottom - top

    def look(self, window: str | None = None) -> dict:
        """A picture of the window, for apps that don't tell Windows what is in them."""
        with self.lock:
            win = self._target(window)
            self._activate(win)
            area = self._area(win)
            with Screen(1280, area) as screen:
                screen.shoot()
                mark = hashlib.sha256(ctypes.string_at(screen.parts[1][3], screen.w * screen.h * 4)).digest()
                data = screen.jpeg(80)
            same = self.looked == (area, mark) and not self.again
            self.looked, self.again = (area, mark), same
            if same:
                return {**self._where(win), "unchanged": "The window looks exactly as in your last picture. Don't look again: do the next step."}
            return {"file": "window.jpg", "data": base64.b64encode(data).decode(), **self._where(win),
                    "note": "You can see the window now. To click something on it, call desktop_click with name, the words on it, and px and py: how far it is from the left "
                            "and the top of this picture, each from 0 to 1000."}

    def _after(self, win, before: set[int], result: dict) -> dict:
        """What an action changed goes with its result, so that the model needn't look again."""
        try:
            return self._changed(win, before, result)
        except NotAnswering as exc:
            return {**{k: v for k, v in result.items() if v is not None}, "note": "This was done. Now the program is busy: wait a little, then look at the window. Don't do it again before that.", "why": str(exc).split(". ")[0]}

    def _changed(self, win, before: set[int], result: dict) -> dict:
        self.again = False
        result = {k: v for k, v in result.items() if v is not None}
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

    @staticmethod
    def _says(ctl) -> str:
        return f"{ctl.ControlTypeName.replace('Control', '').lower()} \"{(ctl.Name or ctl.AutomationId or '').strip()[:80]}\""

    def _written(self, win) -> list[list[tuple[str, int, int, int, int]]]:
        """The lines of words in the window, with their places on the screen."""
        area = self._area(win)
        with Screen(area[2], area) as screen:
            screen.shoot()
            found = words.read(screen.picture())
        return [[(w, x + area[0], y + area[1], wide, high) for w, x, y, wide, high in line] for line in found]

    @staticmethod
    def _places(lines, name: str) -> list[tuple[int, int, str]]:
        """Where these words stand: the middle of each place, and the line they are in."""
        want, out = _plain(name).translate(ALIKE).split(), []
        for line in lines:
            said = [(p, w) for w in line for p in [_plain(w[0].replace("|", "l")).translate(ALIKE)] if p]
            for i in range(len(said) - len(want) + 1 if want else 0):
                part = said[i:i + len(want)]
                if [p for p, _ in part] == want:
                    left, right = part[0][1][1], part[-1][1][1] + part[-1][1][3]
                    top, bottom = min(w[2] for _, w in part), max(w[2] + w[4] for _, w in part)
                    out.append(((left + right) // 2, (top + bottom) // 2, " ".join(w[0] for w in line)[:80]))
        return out

    @staticmethod
    def _near(lines, x: int, y: int) -> str:
        """The words at this place."""
        close = [(abs(top + high / 2 - y) + max(left - x, x - left - wide, 0), n, i) for n, line in enumerate(lines)
                 for i, (_, left, top, wide, high) in enumerate(line) if left - 12 <= x <= left + wide + 12 and top - 8 <= y <= top + high + 8]
        if not close:
            return ""
        _, n, i = min(close)
        return " ".join(w[0] for w in lines[n][max(0, i - 1):i + 2])

    def _listed(self, name: str) -> list[int]:
        """The numbers of the controls with this name, the best fitting ones only."""
        fit = {}
        for n, ctl in self.refs.items():
            try:
                if ctl.ControlTypeName not in ("DocumentControl", "ToolBarControl", "MenuBarControl") and (f := _fits(name, ctl.Name)):
                    fit[n] = f
            except Exception:
                continue
        return [n for n, f in fit.items() if f == max(fit.values())]

    @staticmethod
    def _covering(win, x: int, y: int) -> str:
        """The title of a window of another program that lies over the target at this place."""
        u32 = ctypes.WinDLL("user32")
        u32.WindowFromPoint.argtypes, u32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
        u32.GetAncestor.argtypes, u32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
        top = u32.GetAncestor(u32.WindowFromPoint(wintypes.POINT(x, y)), 2)          # GA_ROOT
        if not top or top == win.NativeWindowHandle:
            return ""
        pid, title = wintypes.DWORD(), ctypes.create_unicode_buffer(200)
        u32.GetWindowThreadProcessId(wintypes.HWND(top), ctypes.byref(pid))
        if pid.value == win.ProcessId or pid.value in OWN_PIDS:                      # its own menu or list; the Companion's bar makes way
            return ""
        u32.GetWindowTextW(wintypes.HWND(top), title, 200)
        return title.value or "a window without a title"

    def _refuse(self, why: str, name: str, lines=None) -> dict:
        """Nothing is pressed: the model is told what is there and where the thing it named is."""
        here = [f"[{n}] {self._says(self.refs[n])}" for n in self._listed(name)[:8]]
        if not here and lines and self.looked:
            (left, top, width, height), _ = self.looked
            here = [f"px {round((x - left) * 1000 / width)}, py {round((y - top) * 1000 / height)}: in the line \"{line}\"" for x, y, line in self._places(lines, name)[:8]]
        return {"pressed": "nothing", "why": why, f"where it says {name}": here or "nowhere in this window: it may be in a menu or tab that is closed, or further down"}

    def _aim(self, win, name: str, ref, x, y):
        """What to press, checked against the name the model gave: (number or None, x, y, what it says) or a refusal."""
        if ref is not None:
            said = self._ctl(ref).Name
            if name and said and not _fits(name, said) and not _fits(said, name):
                return self._refuse(f"[{ref}] is {self._says(self._ctl(ref))}, not {name}", name)
            return int(ref), None, None, self._says(self._ctl(ref))
        if name and len(found := self._listed(name)) == 1:                    # the window itself knows it: surer than any place
            return found[0], None, None, self._says(self._ctl(found[0]))
        lines = self._written(win)
        if not name:
            return None, x, y, self._near(lines, x, y) or None
        places = self._places(lines, name)
        if x is None:
            if len(places) == 1 and not found:
                return None, places[0][0], places[0][1], name
            self.looked = self.looked if self.looked and self.looked[0] == self._area(win) else (self._area(win), b"")
            many = max(len(places), len(found))
            return self._refuse(f"{many} things say {name}: say which one" if many else f"nothing here says {name}", name, lines)
        if places:                                                            # the one nearest to where the model pointed
            px, py, line = min(places, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
            far = [p for p in places if (p[0] - x) ** 2 + (p[1] - y) ** 2 < 4 * ((px - x) ** 2 + (py - y) ** 2)]
            if len(far) > 1 and abs(px - x) + abs(py - y) > 60:
                return self._refuse(f"{len(places)} places say {name}, and that place is not clearly one of them", name, lines)
            return None, px, py, f"{name} (in the line \"{line}\")"
        if there := self._near(lines, x, y):
            return self._refuse(f"at that place it says \"{there}\", not {name}", name, lines)
        return None, x, y, "a place without words: check that it was the right one"

    def click(self, ref=None, x=None, y=None, button: str = "left", double: bool = False, px=None, py=None, name: str = "") -> dict:
        with self.lock:
            win, before = self._target(), self._open()
            self._activate(win)
            if ref is None and px is not None and py is not None:
                if not self.looked:
                    raise ValueError("px and py are places on the picture of desktop_look: call that first")
                (left, top, width, height), _ = self.looked
                if self._area(win) != (left, top, width, height):
                    raise ValueError("the window moved or changed size since the last picture: call desktop_look again")
                x, y = (int(at + min(max(float(p), 0), 999) * size / 1000) for at, p, size in ((left, px, width), (top, py, height)))
            if ref is None and not name and (x is None or y is None):
                raise ValueError("give name (what it says on the thing to press), with ref (from desktop_snapshot) or px and py (on the picture of desktop_look)")
            aim = self._aim(win, name, ref, x if x is None else int(x), y if y is None else int(y))
            if isinstance(aim, dict):
                return aim
            ref, x, y, said = aim
            if ref is not None:
                ctl = self._ctl(ref)
                if button == "left" and not double:
                    self._still_wanted()
                    try:                                  # click without moving the mouse when the app allows it
                        ctl.GetInvokePattern().Invoke()
                    except Exception:
                        pass
                    else:
                        time.sleep(0.6)
                        return self._after(win, before, {"pressed": f"[{ref}] {said}"})
                r = ctl.BoundingRectangle
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            self.make_way(x, y)
            if over := self._covering(win, x, y):
                return {"pressed": "nothing", "why": f"another window lies over that place: {over}. Move or close it, or ask the user to."}
            self._still_wanted()
            if button == "right":
                auto.RightClick(x, y)
            elif double:
                auto.Click(x, y)
                auto.Click(x, y, waitTime=0.3)
            else:
                auto.Click(x, y, waitTime=0.6)
            return self._after(win, before, {"pressed": f"[{ref}] {said}" if ref is not None else said, "at": f"({x}, {y})", "button": button, "double": bool(double) or None})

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
            self._still_wanted()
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
            self._still_wanted()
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
