"""RioFlow in the background: closing the window only hides it, and an icon by the clock brings it back or quits.

RioFlow's work runs in this process, not in the window, so chats, the phone and Sky Wave carry on. Two named Windows
events let other programs reach this one: opening RioFlow again shows the window, and the installer asks it to quit.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from desktop import engine, notices, safety, surveillance
from desktop.remote import REMOTE
from desktop.runtime import RUNTIME

SHOW, QUIT = "Local\\RioDesktopShow", "Local\\RioDesktopQuit"
_k32, _u32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
_k32.CreateEventW.restype = _k32.OpenEventW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.SetEvent.argtypes = _k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]


def signal(name: str) -> bool:
    """Reach the RioFlow that is already running. False when there is none (or it is too old to listen)."""
    handle = _k32.OpenEventW(0x0002, False, name)                  # EVENT_MODIFY_STATE
    if not handle:
        return False
    _u32.AllowSetForegroundWindow(0xFFFFFFFF)                      # let it bring its window to the front
    _k32.SetEvent(handle)
    _k32.CloseHandle(handle)
    return True


def busy() -> list:
    return [r for r in list(engine.RUNS.values()) if not r.done]


class Tray:
    def __init__(self, window):
        self.window, self.icon, self.hidden, self.quitting, self.told = window, None, window.hidden, False, False
        self.about = ""                                            # the chat the last message was about
        window.events.closing += self._closing
        window.events.shown += self._start

    # ------------------------------------------------------------ the window
    def _closing(self):
        if self.quitting or self.icon is None or _u32.GetSystemMetrics(0x2000):       # SM_SHUTTINGDOWN
            return True
        self.hidden = True
        self.window.hide()
        if not self.told:
            self.told = True
            self.notify("RioFlow is still running", "Your chats keep going. Click this icon to open RioFlow, or right-click it to quit.")
        return False

    def ask(self):
        """The quick shortcut: the window in front, with an empty message box."""
        _u32.AllowSetForegroundWindow(0xFFFFFFFF)
        self.show()
        self.window.evaluate_js("window.rioAsk?.()")

    def show(self):
        self.hidden = False
        self.window.show()
        if int(self.window.native.WindowState) == 1:                # minimized; a maximized one stays so
            self.window.restore()

    def _open(self):
        self.show()
        if self.about:
            self.window.evaluate_js(f"openChat('{self.about}')")

    def quit(self):
        self.quitting = True
        self.window.destroy()

    def unsent(self) -> bool:
        """Something is typed in the window that isn't sent, or a dialog is open."""
        return bool(self.window.evaluate_js("!!(document.getElementById('input')?.value.trim() || document.querySelector('dialog[open], .modal:not(.hidden)'))"))

    def _ask_quit(self):
        if busy() and _u32.MessageBoxW(None, "RioFlow is still working on a chat. Quit and stop it?", "Quit RioFlow", 0x40134) != 6:
            return                                                 # yes/no, "no" preselected, on top
        self.quit()

    # ------------------------------------------------------------ the icon
    def _start(self):
        for name, action in ((SHOW, self.show), (QUIT, self.quit)):
            threading.Thread(target=self._listen, args=(_k32.CreateEventW(None, False, False, name), action),
                             daemon=True, name=name).start()
        from System import Action
        self.window.native.Invoke(Action(self._make_icon))         # it needs the window's message loop
        threading.Thread(target=self._watch, daemon=True, name="tray-watch").start()

    @staticmethod
    def _listen(event, action):
        while _k32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
            action()

    def _make_icon(self):
        import System.Windows.Forms as forms

        def later(action):                                         # never block the window's own thread
            return lambda *_: threading.Thread(target=action, daemon=True).start()
        menu = forms.ContextMenuStrip()
        menu.Items.Add("Open RioFlow").Click += later(self.show)
        menu.Items.Add("Quit RioFlow").Click += later(self._ask_quit)
        icon = forms.NotifyIcon()
        icon.Icon, icon.Text, icon.ContextMenuStrip = self.window.native.Icon, "RioFlow", menu
        icon.MouseClick += lambda _, e: later(self.show)() if e.Button == forms.MouseButtons.Left else None
        icon.BalloonTipClicked += later(self._open)
        icon.Visible = True
        self.icon = icon

    def notify(self, title: str, text: str, chat: str = ""):
        from System import Action
        self.about = chat
        if self.icon:
            self.window.native.BeginInvoke(Action(lambda: self.icon.ShowBalloonTip(6000, title, text, getattr(
                __import__("System.Windows.Forms").Windows.Forms.ToolTipIcon, "None"))))

    def close(self):
        if self.icon:
            self.icon.Visible = False
            self.icon.Dispose()

    # ------------------------------------------------------------ messages
    def _watch(self):
        """Show what the user should hear about, and keep the PC from falling asleep while RioFlow works."""
        watcher, seen, remote = notices.Watcher(), notices.latest(), False
        tick = threading.Event()
        while not tick.wait(1.5):
            _k32.SetThreadExecutionState(0x80000001 if busy() or REMOTE.on or surveillance.load()["on"] else 0x80000000)
            watcher.look(self.hidden)
            if RUNTIME.on_gpu and safety.full_screen():
                RUNTIME.make_way()
            for n in notices.since(seen):
                seen = n["id"]
                if n["pc"]:
                    self.notify(n["title"], n["text"], n["chat"])
            if REMOTE.on and not remote:
                self.notify(f"{REMOTE.by} is controlling this PC", "Press Ctrl+Alt+X to stop it.")
            remote = REMOTE.on
