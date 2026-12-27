"""RioFlow's own browser: a real Microsoft Edge (headless, via Playwright) shown live in the app's browser pane.

Both RioFlow and the user drive it. RioFlow uses the browser_* tools (navigate, read the page as a numbered list
of elements, click and type by number); the user works on the live picture in the pane like in any
browser: mouse, keyboard, tabs, Back and Forward, a right-click menu. Sign-ins persist in RIO_HOME/browser-profile. Playwright's sync API is not thread-safe, so one
thread owns the browser and everything else sends it work through a queue.
"""
from __future__ import annotations

import base64
import queue
import re
import threading
import time
from urllib.parse import quote_plus

from desktop import config

VIEW = {"width": 1280, "height": 800}                          # until the pane says how big it is
USER_WAIT = 12                                                 # seconds the user's click waits while RioFlow uses the browser
# What is under the mouse, for the right-click menu and for dropdowns (their list isn't part of the page's picture).
TYPING_JS = r"""() => {
  let e = document.activeElement;
  while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
  if (!e || e.readOnly || e.disabled) return false;
  return e.isContentEditable || e.tagName === "TEXTAREA" || (e.tagName === "INPUT"
    && !["button", "submit", "reset", "checkbox", "radio", "range", "color", "file", "image", "hidden"].includes(e.type));
}"""
UNDER_JS = r"""([x, y]) => {
  let e = document.elementFromPoint(x, y);
  while (e && e.shadowRoot && e.shadowRoot.elementFromPoint(x, y) && e.shadowRoot.elementFromPoint(x, y) !== e) e = e.shadowRoot.elementFromPoint(x, y);
  if (!e) return {};
  const link = e.closest('a[href]'), pick = e.closest('select');
  window.__rioPick = pick;
  return {link: link ? link.href : '', image: e.tagName === 'IMG' ? e.currentSrc || e.src : '',
          editable: e.isContentEditable || e.tagName === 'TEXTAREA' ||
                    e.tagName === 'INPUT' && !/^(button|submit|reset|checkbox|radio|file|image|range|color)$/.test(e.type),
          options: pick && !pick.disabled && !pick.multiple && pick.size < 2 ?
                   [...pick.options].slice(0, 500).map((o, i) => ({i, label: o.label || o.text, on: o.selected, off: o.disabled})) : null};
}"""
PICK_JS = r"""i => { const s = window.__rioPick; if (!s || !s.isConnected) return; s.focus(); s.selectedIndex = i;
  s.dispatchEvent(new Event('input', {bubbles: true})); s.dispatchEvent(new Event('change', {bubbles: true})); }"""
SELECTED_JS = r"""() => { const a = document.activeElement;
  if (a && (a.tagName === 'TEXTAREA' || a.tagName === 'INPUT' && a.type !== 'password') && a.selectionStart != null && a.selectionEnd > a.selectionStart)
    return a.value.slice(a.selectionStart, a.selectionEnd);
  return String(getSelection() || ''); }"""
SNAPSHOT_JS = r"""() => {
  document.querySelectorAll('[data-rio-ref]').forEach(e => e.removeAttribute('data-rio-ref'));
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],' +
              '[role=checkbox],[role=radio],[role=option],[role=switch],[role=combobox],[contenteditable=""],[contenteditable=true],[onclick]';
  const out = []; let n = 0;
  for (const e of document.querySelectorAll(sel)) {
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (r.bottom < -innerHeight || r.top > innerHeight * 3) continue;
    if (e.disabled) continue;
    n += 1; e.setAttribute('data-rio-ref', n);
    const tag = e.tagName.toLowerCase();
    let role = e.getAttribute('role') || ({a: 'link', select: 'dropdown', textarea: 'text box'}[tag]) ||
               (tag === 'input' ? (e.type || 'text') + ' input' : tag);
    let name = (e.getAttribute('aria-label') || e.innerText || e.value || e.title || e.alt || '').trim();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      const label = e.labels && e.labels[0] ? e.labels[0].innerText : '';
      name = (e.getAttribute('aria-label') || label || e.placeholder || e.name || '').trim();
      if (e.type === 'checkbox' || e.type === 'radio') name += e.checked ? ' [checked]' : ' [unchecked]';
      else if (e.value && e.type !== 'password') name += ` = "${String(e.value).slice(0, 60)}"`;
    }
    name = name.replace(/\s+/g, ' ').slice(0, 90);
    const where = r.top > innerHeight ? ' (below the visible area)' : r.bottom < 0 ? ' (above the visible area)' : '';
    out.push(`[${n}] ${role} "${name}"${where}`);
    if (n >= 200) break;
  }
  const text = (document.body ? document.body.innerText : '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n');
  return {url: location.href, title: document.title, elements: out, text};
}"""


class Browser:
    def __init__(self):
        self.jobs: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.frame: bytes | None = None
        self.seq = 0
        self.cond = threading.Condition()
        self.info = {"url": "", "title": "", "running": False, "error": "", "back": False, "forward": False,
                     "loading": False, "tabs": [], "view": VIEW}
        self.view = dict(VIEW)
        self._ack: list = []
        self._new: list = []                                   # tabs the page opened, not shown yet

    # ----------------------------------------------------------- thread plumbing
    def _ensure(self):
        if self.thread and self.thread.is_alive():
            return
        ready = threading.Event()
        self.thread = threading.Thread(target=self._main, args=(ready,), daemon=True)
        self.thread.start()
        ready.wait(60)
        if self.info["error"]:
            raise RuntimeError(self.info["error"])

    def run(self, fn, *args, timeout: float = 90, shot: bool = True):
        """Run fn(self, *args) on the browser thread and return its result."""
        self._ensure()
        box: queue.Queue = queue.Queue()
        late = threading.Event()
        self.jobs.put((fn, args, box, late, shot))
        try:
            ok, value = box.get(timeout=timeout)
        except queue.Empty:
            late.set()                                         # not started yet: a click must not land much later
            raise RuntimeError("The browser is busy right now. Try again in a moment.") from None
        if not ok:
            raise value
        return value

    def _main(self, ready: threading.Event):
        from playwright.sync_api import sync_playwright
        try:
            self.pw = sync_playwright().start()
            self.ctx = self.pw.chromium.launch_persistent_context(
                str(config.BROWSER_PROFILE), channel="msedge", headless=True, viewport=VIEW,
                args=["--disable-blink-features=AutomationControlled"])
            self.ctx.on("page", self._new.append)              # new tabs and pop-ups become the shown page
            self.page = self.cdp = None
            self.pages, self.titles, self.opener = [], {}, {}
            self._adopt(self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page())
            self._new.clear()
            self.info.update(running=True, error="")
        except Exception as exc:
            self.info["error"] = f"Could not start the browser (Microsoft Edge): {exc}"
            ready.set()
            return
        ready.set()
        last_shot = last_look = 0.0
        while True:
            try:
                fn, args, box, late, shot = self.jobs.get(timeout=0.02)
            except queue.Empty:
                fn = None
            if fn is not None and not late.is_set():
                try:
                    result = (True, fn(self, *args))
                except Exception as exc:
                    result = (False, exc)
                self._settle()
                self._look()
                box.put(result)
                if shot:
                    self._shot()                               # make sure the pane shows the result
                    last_shot = time.time()
            try:
                while self._ack:
                    self.cdp.send("Page.screencastFrameAck", {"sessionId": self._ack.pop()})
                self.page.wait_for_timeout(20)                 # lets Playwright deliver events (frames, tabs)
                self._settle()
                if time.time() - last_look > 0.7:
                    self._look()
                    last_look = time.time()
                if time.time() - last_shot > 5:
                    self._shot()
                    last_shot = time.time()
            except Exception:
                self._settle()

    # ----------------------------------------------------------- tabs
    def _settle(self):
        """Show a tab that just opened; when the shown one closed, go back to the one it came from."""
        while self._new:
            page = self._new.pop(0)
            if not page.is_closed() and page not in self.pages:
                self.opener[page] = self.page
                self._adopt(page)
        if self.page.is_closed():
            gone, came_from = self.page, self.opener.get(self.page)
            self.pages = [p for p in self.pages if not p.is_closed()]
            self._adopt(came_from if came_from in self.pages else self.pages[-1] if self.pages else self.ctx.new_page())
            self.titles.pop(gone, None), self.opener.pop(gone, None)
            self._new = [p for p in self._new if p not in self.pages]
        self.pages = [p for p in self.pages if not p.is_closed()]

    def _adopt(self, page):
        if self.cdp:
            try:
                self.cdp.detach()                              # else the tab behind keeps sending its picture too
            except Exception:
                pass
        self._ack.clear()
        self.page = page
        self.info["loading"] = False
        if page not in self.pages:
            self.pages.append(page)
        try:
            page.set_viewport_size(self.view)
            page.bring_to_front()
            self.cdp = cdp = self.ctx.new_cdp_session(page)
            main = cdp.send("Page.getFrameTree")["frameTree"]["frame"]["id"]

            def loading(on):
                def note(ev):
                    if ev["frameId"] == main and self.cdp is cdp:
                        self.info["loading"] = on
                return note
            cdp.on("Page.screencastFrame", self._on_frame)
            cdp.on("Page.frameStartedLoading", loading(True))
            cdp.on("Page.frameStoppedLoading", loading(False))
            cdp.send("Page.enable")
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 75, "maxWidth": 2560, "maxHeight": 1600})
        except Exception:
            pass

    def _ask(self, method: str, **params) -> dict:
        """A command to the page. While the page changes to another site, Edge has none to give it to for a moment."""
        end = time.time() + 3
        while True:
            try:
                return self.cdp.send(method, params)
            except Exception as exc:
                if "active page" not in str(exc) or time.time() > end:
                    raise
                self.page.wait_for_timeout(50)

    def _history(self) -> tuple[list[dict], int]:
        h = self._ask("Page.getNavigationHistory")
        return h["entries"], h["currentIndex"]

    def _step(self, way: int) -> int | None:
        """The history entry that Back (-1) or Forward (1) goes to."""
        entries, at = self._history()
        i = at + way
        while 0 <= i < len(entries) and entries[i]["url"] == entries[at]["url"]:
            i += way                                           # the same address twice looks like a dead button
        blank = 0 <= i < len(entries) and entries[i]["url"] == "about:blank"
        return entries[i]["id"] if 0 <= i < len(entries) and not blank else None

    def _look(self):
        """What the address bar and the tabs show. The history knows the real address of a page that failed to load."""
        try:
            entries, at = self._history()
            now = entries[at]
            self.titles[self.page] = now["title"] or now["url"]
            self.info.update(
                view=self.view, url="" if now["url"] == "about:blank" else now["url"], title=now["title"],
                back=self._step(-1) is not None or self.opener.get(self.page) in self.pages, forward=self._step(1) is not None,
                tabs=[{"title": "New tab" if self.titles.get(p, "about:blank") == "about:blank" else self.titles[p][:80],
                       "on": p is self.page} for p in self.pages])
        except Exception:
            pass

    def _go(self, way: int):
        entry = self._step(way)
        if entry is not None:
            self._ask("Page.navigateToHistoryEntry", entryId=entry)
        elif way < 0 and self.opener.get(self.page) in self.pages:
            self.page.close()                                  # a tab that a link opened: Back returns to that page

    def _on_frame(self, params):
        self._ack.append(params["sessionId"])
        self._publish(base64.b64decode(params["data"]))

    def _shot(self):
        try:
            self._publish(self.page.screenshot(type="jpeg", quality=75, timeout=4000))
        except Exception:
            pass

    def _publish(self, jpeg: bytes):
        with self.cond:
            self.frame, self.seq = jpeg, self.seq + 1
            self.cond.notify_all()

    def wait_frame(self, after: int, timeout: float = 2.0):
        with self.cond:
            self.cond.wait_for(lambda: self.seq > after, timeout)
            return self.seq, self.frame

    def _typing(self) -> bool:
        """Whether the cursor is in something you can type into, also inside a frame."""
        for frame in self.page.frames:
            try:
                if frame.evaluate(TYPING_JS):
                    return True
            except Exception:                              # a frame that is just going away
                continue
        return False

    # ----------------------------------------------------------- user input from the pane
    def user_input(self, ev: dict) -> dict:
        """x and y are parts (0 to 1) of the picture, so they fit whatever size the page has now."""
        def act(b, ev):
            p, kind, out = b.page, ev["type"], {}
            x = min(1.0, max(0.0, float(ev.get("x", .5)))) * b.view["width"]
            y = min(1.0, max(0.0, float(ev.get("y", .5)))) * b.view["height"]
            button = ev.get("button") if ev.get("button") in ("left", "right", "middle") else "left"
            if kind == "move":
                p.mouse.move(x, y)
            elif kind == "down":
                p.mouse.move(x, y)
                if button == "left":
                    options = p.evaluate(UNDER_JS, [x, y]).get("options")
                    if options:
                        return {"options": options}
                p.mouse.down(button=button, click_count=max(1, min(3, int(ev.get("count", 1)))))
                if ev.get("touch"):                        # a phone opens its keyboard for a text field
                    out["typing"] = b._typing()
            elif kind == "up":
                p.mouse.move(x, y)
                p.mouse.up(button=button, click_count=max(1, min(3, int(ev.get("count", 1)))))
            elif kind == "menu":
                p.evaluate("() => { window.__rioOwn = false; addEventListener('contextmenu', "
                           "e => { window.__rioOwn = e.defaultPrevented; }, {once: true}); }")
                out = p.evaluate(UNDER_JS, [x, y])
                out["selected"] = p.evaluate(SELECTED_JS)
                p.mouse.click(x, y, button="right")
                out["own"] = p.evaluate("() => !!window.__rioOwn")     # the page showed a menu itself
            elif kind == "pick":
                p.evaluate(PICK_JS, int(ev["index"]))
            elif kind == "selected":
                out["selected"] = p.evaluate(SELECTED_JS)
            elif kind == "wheel":
                p.mouse.move(x, y)
                p.mouse.wheel(float(ev.get("dx", 0)), float(ev.get("dy", 0)))
            elif kind == "key":
                p.keyboard.press(ev["key"])
            elif kind == "text":
                p.keyboard.type(ev["text"]) if len(ev["text"]) < 20 else p.keyboard.insert_text(ev["text"])
            elif kind == "size":
                size = {"width": max(320, min(2560, int(ev["width"]))), "height": max(240, min(1600, int(ev["height"])))}
                if size != b.view:
                    b.view = size
                    p.set_viewport_size(size)
                    p.evaluate("() => { const e = document.activeElement; if (e && e !== document.body) e.scrollIntoView({block: 'nearest'}); }")
            elif kind == "navigate":
                b._open(ev["url"])
            elif kind in ("back", "forward"):
                b._go(-1 if kind == "back" else 1)
            elif kind == "reload":
                b._ask("Page.reload")
            elif kind == "stop":
                b._ask("Page.stopLoading")
            elif kind == "newtab":
                came_from = b.page
                b._adopt(b.ctx.new_page())
                b._new.clear()
                if ev.get("url"):
                    b.opener[b.page] = came_from
                    b._open(ev["url"])
            elif kind in ("tab", "closetab"):
                i = int(ev["index"])
                if 0 <= i < len(b.pages):
                    b._adopt(b.pages[i]) if kind == "tab" else b.pages[i].close()
            return out
        return self.run(act, ev, timeout=USER_WAIT, shot=False)

    def _open(self, url: str):
        """For the user: start going there, without holding up the next click until the page is done."""
        from playwright.sync_api import Error
        try:
            self.page.goto(self._address(url), wait_until="commit", timeout=2000)
        except Error:
            pass                                               # still loading, or the page itself now shows what is wrong

    @staticmethod
    def _address(url: str) -> str:
        url = url.strip()
        local = re.match(r"(localhost|\d+\.\d+\.\d+\.\d+)(:\d+)?(/|$)", url)
        if url.startswith(("http://", "https://", "about:", "file:")):
            return url
        if local:
            return "http://" + url
        if " " in url or "." not in url:
            return "https://duckduckgo.com/?q=" + quote_plus(url)
        return "https://" + url

    def _goto(self, url: str):
        self.page.goto(self._address(url), wait_until="domcontentloaded", timeout=45000)
        try:
            self.page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            pass

    # ----------------------------------------------------------- tools for the model
    def snapshot(self, max_text: int = 3500) -> dict:
        def snap(b):
            d = b.page.evaluate(SNAPSHOT_JS)
            text = d["text"]
            return {"url": d["url"], "title": d["title"], "elements": d["elements"],
                    "page_text": text[:max_text] + ("\n...[more text: use browser_read_text]" if len(text) > max_text else "")}
        return self.run(snap)

    def navigate(self, url: str) -> dict:
        def go(b, url):
            if url in ("back", "forward"):
                b._go(-1 if url == "back" else 1)
                b.page.wait_for_timeout(300)
                b._settle()
                b.page.wait_for_load_state("domcontentloaded", timeout=30000)
            else:
                b._goto(url)
        self.run(go, url)
        return self.snapshot(2000)

    def _locator(self, ref):
        loc = self.page.locator(f'[data-rio-ref="{int(ref)}"]').first
        if loc.count() == 0:
            raise ValueError(f"element [{ref}] is not on the page any more; call browser_snapshot for fresh numbers")
        return loc

    def click(self, ref=None, x=None, y=None) -> dict:
        def do(b, ref, x, y):
            if ref is not None:
                b._locator(ref).click(timeout=10000)
            elif x is not None and y is not None:
                b.page.mouse.click(float(x), float(y))
            else:
                raise ValueError("give ref (from browser_snapshot) or x and y")
            try:
                b.page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            b.page.wait_for_timeout(600)
        self.run(do, ref, x, y)
        return self.snapshot(1500)

    def type(self, ref, text: str, submit: bool = False) -> dict:
        def do(b, ref, text, submit):
            loc = b._locator(ref)
            try:
                loc.fill(text, timeout=10000)
            except Exception:                                 # contenteditable and custom widgets
                loc.click(timeout=10000)
                b.page.keyboard.type(text)
            if submit:
                loc.press("Enter")
                b.page.wait_for_timeout(1200)
        self.run(do, ref, text, bool(submit))
        return self.snapshot(1500)

    def press_key(self, key: str) -> dict:
        self.run(lambda b, k: (b.page.keyboard.press(k), b.page.wait_for_timeout(500)), key)
        return {"pressed": key, "url": self.info["url"]}

    def scroll(self, direction: str = "down", amount: int = 3) -> dict:
        dy = {"down": 1, "up": -1}.get(direction, 1) * 400 * max(1, min(int(amount or 3), 20))
        self.run(lambda b, dy: (b.page.mouse.wheel(0, dy), b.page.wait_for_timeout(400)), dy)
        return self.snapshot(1500)

    def read_text(self, offset: int = 0) -> dict:
        def read(b, offset):
            text = b.page.evaluate("() => document.body ? document.body.innerText : ''")
            return {"url": b.page.url, "title": b.page.title(), "text": text[offset:offset + 12000],
                    "total_chars": len(text), "next_offset": offset + 12000 if len(text) > offset + 12000 else None}
        return self.run(read, int(offset or 0))

    def evaluate(self, script: str):
        return self.run(lambda b, s: b.page.evaluate(s), script)


BROWSER = Browser()
