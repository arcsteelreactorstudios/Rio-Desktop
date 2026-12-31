"""Start RioFlow: the local API, RioFlow's model server, MCP servers, and the app window.

    pythonw -m desktop.main            # the app window (WebView2)
    python  -m desktop.main --browser  # open the UI in the default browser instead
    python  -m desktop.main --serve    # print the URL only (for testing)
    Rio.exe run --plan plan.md         # work off a plan document, see command_line.py
    Rio.exe --startup                  # how Windows starts it: in the background, see startup.py
"""
from __future__ import annotations

import ctypes
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn

from desktop import (automations, catalogue, chats, command_line, config, devices, engine, knowledge, messengers, notices, pc, people, phone, plans, quick, server, share, startup, study, updates,
                     surveillance, tasks, tray)
from desktop.kalibridge import KALI
from desktop.mcp import HUB
from desktop.runtime import RUNTIME
from desktop.skywave import watch_stop_hotkey


class WindowApi:
    """Functions the page can call through window.pywebview.api."""
    def __init__(self):
        self._window = None          # private: pywebview walks every public attribute of its js_api object

    def pick_folder(self, start: str = ""):
        import webview
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start or str(Path.home()))
        return picked[0] if picked else None

    def pick_file(self, kind: str = "GGUF model (*.gguf)"):
        import webview
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=(kind,))
        return picked[0] if picked else None


NOT_IN_MENU = {"back", "forward", "reload", "saveAs", "print", "share", "webCapture", "webSelect", "inspectElement", "openLinkInNewWindow", "createQrCode",
               "saveLinkAs", "moreTools", "readAloud", "translate", "castMedia", "viewSource", "sendTabToSelf", "collections"}


def _set_up_page(url: str):
    """The right-click menu of a text field: corrections for a typo, cut, copy and paste. Elsewhere only what copies something.
    And the microphone: voice mode asks for it only after a click on its button; Windows' own privacy switch still counts."""
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState
    from webview.platforms.edgechromium import EdgeChrome

    def asked(_, args):
        if args.PermissionKind == CoreWebView2PermissionKind.Microphone and str(args.Uri).startswith(url):
            args.State = CoreWebView2PermissionState.Allow

    def menu(_, args):
        try:
            target, items = args.ContextMenuTarget, args.MenuItems
            if not (target.IsEditable or target.HasSelection or target.HasLinkUri or target.HasSourceUri):
                args.Handled = True                      # nothing to do here: no menu
                return
            for i in range(items.Count - 1, -1, -1):
                if items[i].Name in NOT_IN_MENU:
                    items.RemoveAt(i)
        except Exception as exc:                         # better the whole menu than none
            print(f"menu: {type(exc).__name__}: {exc}", flush=True)

    browser = EdgeChrome.load_url

    def load_url(self, address):                         # before the first page: the menu setting counts from the next page on
        page = self.webview.CoreWebView2
        page.PermissionRequested += asked
        page.ContextMenuRequested += menu
        page.Settings.AreDefaultContextMenusEnabled = True
        EdgeChrome.load_url = browser
        browser(self, address)

    EdgeChrome.load_url = load_url


def _single_instance() -> bool:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW(None, False, "Local\\RioDesktopSingleInstance")
    return ctypes.get_last_error() != 183            # ERROR_ALREADY_EXISTS


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    handed_in = command_line.read(sys.argv[1:])        # a plan for RioFlow, or None
    if not _single_instance():
        if handed_in:
            sys.exit(handed_in.follow())
        if not tray.signal(tray.SHOW):
            ctypes.windll.user32.MessageBoxW(None, "RioFlow is already open.", "RioFlow", 0x40)
        return
    if getattr(sys, "frozen", False):
        # The packaged app points Windows at its own DLLs, and every program it starts would inherit that: model servers
        # would hold RioFlow's files open (so an update closes them) and the user's tools could load the wrong DLLs.
        os.add_dll_directory(sys._MEIPASS)
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    config.take_welcome()             # the name the installer asked for
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning",
                                        access_log=False, log_config=None, proxy_headers=False))
    threading.Thread(target=srv.run, daemon=True, name="api").start()
    while not srv.started:
        time.sleep(0.05)

    if engine.last_provider() == config.default_model()["provider"] == config.RIO_PROVIDER_ID:
        RUNTIME.start()                # downloads/starts RioFlow in the background; the UI shows progress
    # else another model was used last or is the default: RioFlow stays out of memory until it gets a message (Runtime.ensure)
    catalogue.after_restart()
    HUB.start_all()
    chats.one_kind({x.get("chat") for x in [*automations.load(), *tasks.load(), *config.load()["messengers"].values()]})
    automations.after_restart()
    knowledge.after_restart()
    study.after_restart()
    chats.clear_temporary()
    surveillance.begin()
    messengers.begin()
    tasks.start()
    plans.begin()
    pc.start()
    if phone.key() or devices.public() or people.public():        # a phone, another computer or another person
        phone.serve()
    if config.load()["share_models"]:
        try:
            share.start()
        except RuntimeError as exc:
            notices.push("needs", "Other programs can't use your models", str(exc))
    watch_stop_hotkey(server.stop_control)
    icon = None
    url = f"http://127.0.0.1:{port}/#t={server.TOKEN}"
    try:
        if "--browser" in sys.argv or "--serve" in sys.argv:
            if "--browser" in sys.argv:
                webbrowser.open(url)
            print(url if "--serve" in sys.argv else "", flush=True)
            print(f"RioFlow is running at http://127.0.0.1:{port} (Ctrl+C to quit)")
            while True:
                time.sleep(3600)
        else:
            import webview
            api = WindowApi()
            api._window = webview.create_window("RioFlow", url, width=1440, height=920, min_size=(900, 600),
                                               background_color="#1b1c1e", js_api=api, text_select=True,
                                               hidden=startup.FLAG in sys.argv or "--hidden" in sys.argv)
            api._window.events.initialized += lambda: _set_up_page(url.split("#")[0])
            icon = tray.Tray(api._window)          # closing the window hides it; RioFlow goes on working
            quick.on_press = icon.ask
            quick.begin()
            updates.begin(icon)
            if startup.FLAG in sys.argv:
                startup.run(icon.notify)
            webview.start(storage_path=str(config.HOME / "webview"), private_mode=False)
    except KeyboardInterrupt:
        pass
    finally:
        if icon:
            icon.close()
        server.stop_control()
        KALI.cancel()
        HUB.close()
        RUNTIME.stop()
        srv.should_exit = True


if __name__ == "__main__":
    main()
