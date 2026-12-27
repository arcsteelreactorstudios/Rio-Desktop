"""The phone's page when the connection to the PC comes and goes: it must recover by itself and bring the chat back."""
import os
import sys
import time

os.environ["RIO_HOME"] = sys.argv[1]
sys.path.insert(0, ".")
from playwright.sync_api import sync_playwright

from desktop import chats, config, phone, providers

providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
providers.context_window = lambda *a: 0
phone._key = "L" * 43
phone.PHONE_PORT = 47733
config.update(introduction="done", learn=False, mode="chat", user_name="Zed")
c = chats.new_chat()
c.update(mode="chat", title="Kept chat", messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello there"}])
chats.save_chat(c)
assert phone.serve()
bad = 0


def ok(name, cond):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, flush=True)


with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    page = b.new_context(ignore_https_errors=True, viewport={"width": 400, "height": 800}, has_touch=True, is_mobile=True).new_page()
    line = {"how": "fail"}
    held = []

    def route(r):
        if line["how"] == "fail":
            r.abort()
        elif line["how"] == "hang":
            held.append(r)                    # a dead line: no answer and no error
        else:
            r.continue_()

    page.route("**/api/**", route)
    page.goto(f"https://127.0.0.1:{phone.PHONE_PORT}/#t={phone._key}&c={c['id']}")
    page.wait_for_selector("#offline:not(.hidden)", timeout=9000)
    ok("opened without a connection: it says so", True)
    line["how"] = "ok"
    try:
        page.wait_for_function("document.querySelector('#transcript').textContent.includes('hello there')", timeout=9000)
        ok("the connection is back: the last chat opens by itself", True)
    except Exception:
        ok("the connection is back: the last chat opens by itself", False)
    ok("and the warning is gone", page.locator("#offline.hidden").count() == 1)
    line["how"] = "hang"
    try:
        page.wait_for_selector("#offline:not(.hidden)", timeout=30000)
        ok("a dead line is noticed", True)
    except Exception:
        ok("a dead line is noticed", False)
    ok("the chat stays on the screen meanwhile", "hello there" in page.inner_text("#transcript"))
    line["how"] = "ok"
    at = time.time()
    try:
        page.wait_for_selector("#offline", state="hidden", timeout=15000)
        ok(f"it mends itself ({time.time() - at:.0f} s)", page.locator("#chatList").text_content().find("Kept chat") >= 0)
    except Exception:
        ok("it mends itself", False)
    b.close()
print("failed", bad)
os._exit(bool(bad))
