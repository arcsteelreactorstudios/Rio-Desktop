"""RioFlow and Companion updating themselves: from a made-up releases page with a made-up key, then the real installer script with a small
stand-in for RioFlow (its own name, folder and mutex, so the RioFlow of this PC isn't touched), then the real Companion program."""
import ctypes, json, os, re, subprocess, sys, threading, time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

H = Path(sys.argv[1]).resolve()
REAL = dict(os.environ)
os.environ.update(RIO_HOME=str(H / "rio"), USERPROFILE=str(H), APPDATA=str(H / "roaming"))
sys.path[:0] = [".", "packaging"]
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import release
from desktop import config, engine, notices, providers, safety, server, updates
from desktop.mcp import HUB

HUB.start_all = lambda: None
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:500], flush=True)


def until(cond, limit=30):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(.1)
    return False


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


site = H / "site"
(site / "latest/download").mkdir(parents=True)
web = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
threading.Thread(target=web.serve_forever, daemon=True).start()
ADDRESS = f"http://127.0.0.1:{web.server_port}"
key, other = rsa.generate_private_key(65537, 3072), rsa.generate_private_key(65537, 3072)
ok("the real key is a whole one", updates.KEY.key_size == 3072)
updates.RELEASES, updates.KEY = ADDRESS, key.public_key()


def publish(version, program, companion=("0.0.1", None), by=key, **wrong):
    (site / "download" / f"v{version}").mkdir(parents=True, exist_ok=True)
    about = {"tag": f"v{version}", "rioflow": {**release.entry(version, program), **wrong}, "companion": release.entry(companion[0], companion[1] or program)}
    for f in {program, companion[1] or program}:
        (site / "download" / f"v{version}" / f.name).write_bytes(f.read_bytes())
    (site / "latest/download/update.signed").write_bytes(release.signed(by, about))


# ------------------------------------------------------------------ what is accepted
class Tray:
    hidden, typed = True, False
    def unsent(self): return self.typed


c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
setup = H / "RioFlowSetup-9.0.0.exe"
setup.write_bytes(b"MZ" + os.urandom(300_000))
got = updates.DIR / setup.name
ok("nothing published: said, nothing broken", not updates.check() and updates.public()["problem"])
publish(config.VERSION, setup)
ok("the same version: nothing to do", not updates.check() and not updates.public()["problem"] and not got.exists(), updates.public())
publish("1.0.9", setup)
ok("an older one is no update", not updates.check() and not got.exists())
publish("9.0.0", setup, by=other)
ok("signed by someone else: refused", not updates.check() and "signed" in updates.public()["problem"] and not got.exists(), updates.public())
publish("9.0.0", setup)
f = site / "latest/download/update.signed"
f.write_bytes(f.read_bytes().replace(b"9.0.0", b"9.0.1", 1))
ok("a changed description: refused", not updates.check() and "signed" in updates.public()["problem"])
publish("9.0.0", setup)
served = site / "download/v9.0.0" / setup.name
served.write_bytes(b"MZ" + os.urandom(300_000))
ok("another program of the same size: refused", not updates.check() and "whole" in updates.public()["problem"] and not list(updates.DIR.glob("*")), updates.public())
served.write_bytes(b"MZ" + os.urandom(900_000))
ok("a bigger one: refused", not updates.check() and "bigger" in updates.public()["problem"] and not got.exists(), updates.public())
publish("9.0.0", setup, file="..\\evil.exe")
ok("a name that leads elsewhere: refused", not updates.check() and not got.exists(), updates.public())
publish("9.0.0", setup)
ok("a good one is downloaded", updates.check() and got.read_bytes() == setup.read_bytes() and updates.public()["new"] == "9.0.0", updates.public())
hidden_address, updates.RELEASES = updates.RELEASES, "http://127.0.0.1:9"
ok("no connection later: it stays ready", not updates.check() and updates.public()["state"] == "ready")
updates.RELEASES = hidden_address

# ------------------------------------------------------------------ when it is installed
started = []
real_popen = subprocess.Popen
updates.subprocess = type("S", (), {"Popen": staticmethod(lambda *a, **k: started.append(a[0]))})
safety.full_screen = lambda: False
notices.idle = lambda: 9999
ok("not from the source code", c.post("/api/updates/install").status_code == 400)
updates._tray = tray = Tray()
long_ago = time.monotonic() - updates.QUIET - 5
now = time.monotonic()
step = lambda: updates._step(now, long_ago)


class Run:
    done, chat_id = False, "x"


engine.RUNS["x"] = Run()
_, quiet = step()
ok("a working chat: it waits, and the quiet time starts again", not started and quiet > long_ago + 100)
r = c.post("/api/updates/install")
ok("also by hand, and says why", r.status_code == 409 and "a chat" in r.text and not started, r.text)
Run.done = True
tray.typed = True; step()
ok("something typed isn't lost", not started)
tray.typed, tray.hidden, notices.idle = False, False, lambda: 5; step()
ok("not while the user is at the window", not started)
notices.idle, safety.full_screen = (lambda: 9999), lambda: True; step()
ok("not during a game", not started)
safety.full_screen = lambda: False
config.update(auto_update=False); step()
ok("not when it is switched off", not started)
ok("the switch is a setting", c.patch("/api/settings", json={"auto_update": True}).status_code == 200 and c.patch("/api/settings", json={"auto_update": "yes"}).status_code == 400)
got.write_bytes(b"MZ" + os.urandom(300_000)); step()
ok("a file changed after the download isn't started", not started and updates.public()["state"] == "", updates.public())
updates.check(); step()
ok("quiet: it is installed", len(started) == 1 and started[0][0] == str(got) and "/UPDATE=window" in started[0], started)
updates._say("ready"); step(); updates._say("ready"); step()
ok("after two failures it waits for the user", len(started) == 2 and updates.public()["stuck"], started)
was, config.VERSION = config.VERSION, "9.0.0"
updates._after()
ok("the new version says so once", notices._items[-1]["title"] == "RioFlow was updated" and not updates.TRIED.exists())
updates._say(""); updates.check()
ok("and the setup is cleared away", not got.exists())
config.VERSION = was
from desktop import people
ok("other people's accounts can't", not people.may("POST", "/api/updates/install") and not people.may("GET", "/api/updates"))

# ------------------------------------------------------------------ the installer
CSC = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
ISCC = Path(REAL["LOCALAPPDATA"]) / "Programs/Inno Setup 6/ISCC.exe"


def csc(out, *files, more=()):
    r = subprocess.run([CSC, "/nologo", "/target:winexe", "/platform:x64", f"/out:{out}", *more, *files], capture_output=True, text=True)
    if r.returncode:
        print("FAIL compiling", r.stdout[-800:])


if ISCC.exists():
    mine, app = f"Local\\RioTest{os.getpid()}", H / "Programs" / "Rio"
    (H / "stub").mkdir()
    (H / "stub.cs").write_text('''using System; using System.IO; using System.Threading;
class A { static void Main(string[] a) { bool n; using (var m = new Mutex(false, @"%sSingleInstance", out n)) using (var q = new EventWaitHandle(false, EventResetMode.AutoReset, @"%sQuit")) {
  File.AppendAllText(@"%s", File.ReadAllText(AppDomain.CurrentDomain.BaseDirectory + "version.txt") + " " + string.Join(" ", a) + "\\n"); if (Array.IndexOf(a, "--deaf") >= 0) Thread.Sleep(60000); else q.WaitOne(120000); } } }''' % (mine, mine, H / "log.txt"))
    csc(H / "stub/Rio.exe", H / "stub.cs")
    script = Path("packaging/rio.iss").read_text(encoding="utf-8-sig")
    for section in ("Icons", "InstallDelete", "Registry"):                    # they would change this PC's own RioFlow
        script = re.sub(rf"^\[{section}\]\n.*?(?=^\[)", "", script, flags=re.M | re.S)
    script = (script.replace("Local\\RioDesktop", mine).replace("{localappdata}\\Programs\\Rio", str(app)).replace("dist\\Rio\\*", f"{H}\\stub\\*")
              .replace("{{6F2B7C1E-4A3D-4E59-9B1F-52C0A7D3E8B4}", mine[6:]).replace("OutputDir=Output", f"OutputDir={H}\nUninstallable=no")
              .replace("SetupIconFile=rio.ico", f"SetupIconFile={Path('packaging/rio.ico').resolve()}").replace("lzma2/max", "none"))
    assert "RioDesktop" not in script and "6F2B7C1E" not in script and "localappdata" not in script
    (H / "test.iss").write_text(script, encoding="utf-8-sig")
    (H / "stub/version.txt").write_text("new")
    r = subprocess.run([ISCC, "/Qp", "/Fsetup-test", H / "test.iss"], capture_output=True, text=True)
    ok("the installer builds", r.returncode == 0, r.stdout + r.stderr)
    import shutil
    shutil.copytree(H / "stub", app)
    log = lambda: (H / "log.txt").read_text().splitlines() if (H / "log.txt").exists() else []

    def round_(start, how):
        (H / "log.txt").unlink(missing_ok=True)
        (app / "version.txt").write_text("old")
        old = real_popen([app / "Rio.exe", *start])
        until(lambda: log())
        s = subprocess.run([H / "setup-test.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/MERGETASKS=!desktopicon,!kalibridge", f"/UPDATE={how}"], timeout=90)
        return old, s.returncode

    def close():
        k = ctypes.WinDLL("kernel32"); k.OpenEventW.restype = ctypes.c_void_p
        k.SetEvent(ctypes.c_void_p(k.OpenEventW(2, False, mine + "Quit")))
        time.sleep(1)

    old, code = round_([], "hidden")
    until(lambda: len(log()) > 1, 10)
    ok("setup closes the old one, installs and opens the new one in the background", code == 0 and old.poll() is not None and log() == ["old ", "new --updated --hidden"], (code, log()))
    ok("no name is asked or written", not (H / ".rio/welcome.json").exists())
    close()
    old, code = round_([], "window")
    until(lambda: len(log()) > 1, 10)
    ok("with its window when that was open", log() == ["old ", "new --updated"], (code, log()))
    close()
    old, code = round_(["--deaf"], "window")
    time.sleep(1)
    ok("one that doesn't close is left alone", code != 0 and old.poll() is None and (app / "version.txt").read_text() == "old" and log() == ["old --deaf"], (code, log()))
    old.kill()
else:
    print("skipped: Inno Setup isn't here")

# ------------------------------------------------------------------ Companion
built = Path("packaging/dist/Companion").resolve()
if (built / "WebView2Loader.dll").exists():
    program = H / "companion"
    program.mkdir()
    for dll in built.glob("*.dll"):
        (program / dll.name).write_bytes(dll.read_bytes())
    code = Path("packaging/companion/Companion.cs").read_text(encoding="utf-8")
    ok("both programs know the same key", "".join(re.findall(r'"([0-9a-f]{128})"', code)) == "".join(re.findall(r'^    "([0-9a-f]{128})"', Path("desktop/updates.py").read_text(encoding="utf-8"), re.M)))
    n = "%x" % key.public_key().public_numbers().n
    code = re.sub(r'(const string Key =[^\n]*\n).*?;', rf'\1 "{n}";', code, count=1, flags=re.S).replace("https://github.com/arcsteelreactorstudios/RioFlow/releases", ADDRESS)
    (H / "C.cs").write_text(code, encoding="utf-8")
    refs = [f"/reference:{program / d}" for d in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll")] + ["/reference:System.Web.Extensions.dll", "/codepage:65001"]
    exe = program / f"Companion{os.getpid()}.exe"
    csc(exe, H / "C.cs", more=refs)
    (H / "s.cs").write_text('class A { static void Main(string[] a) { System.IO.File.WriteAllText(@"%s", string.Join(" ", a)); } }' % (H / "installed.txt"))
    fake, home = H / "RioFlowCompanionSetup-9.0.0.exe", H / "companion-home"
    csc(fake, H / "s.cs")
    env = {**REAL, "RIO_COMPANION_HOME": str(home)}
    mark = H / "installed.txt"

    def visit(ready):
        """Open it, wait for ready, and close its window."""
        p = real_popen([exe], env=env)
        fine = until(ready, 25)
        time.sleep(1.5)
        u = ctypes.windll.user32

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(w, _):
            pid = ctypes.c_ulong()
            u.GetWindowThreadProcessId(ctypes.c_void_p(w), ctypes.byref(pid))
            if pid.value == p.pid and u.IsWindowVisible(ctypes.c_void_p(w)):
                u.PostMessageW(ctypes.c_void_p(w), 0x112, 0xF060, None)      # the X of the window
            return True
        u.EnumWindows(each, None)
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
            fine = False
        return fine

    there = home / "updates" / fake.name
    publish("9.0.0", setup, ("9.0.0", fake), by=other)
    visit(lambda: False if time.sleep(4) else True)
    ok("Companion refuses another signature", not there.exists() and not mark.exists())
    publish("9.0.0", setup, ("9.0.0", fake))
    (site / "download/v9.0.0" / fake.name).write_bytes(os.urandom(fake.stat().st_size))
    visit(lambda: False if time.sleep(4) else True)
    ok("and another program", not there.exists() and not mark.exists())
    publish("9.0.0", setup, ("9.0.0", fake))
    ok("a good one is downloaded and installed when its window closes", visit(there.exists) and until(mark.exists, 10) and "/VERYSILENT" in mark.read_text(), list(home.rglob("*.exe")))
    mark.unlink(missing_ok=True)
    publish("9.0.0", setup, ("1.0.0", fake))
    visit(lambda: not there.exists())
    ok("nothing newer: cleared away, nothing started", not there.exists() and not mark.exists())
else:
    print("skipped: RioFlow Companion isn't built")
print("failed:", bad)
sys.exit(bool(bad))
