"""How the user's PC is doing: a look at it for the model (check_pc), and a quiet watch over it that tells the user when
something needs them (the "watch_pc" setting, off at first). Everything comes from Windows itself and stays on this PC."""
from __future__ import annotations

import base64
import ctypes
import json
import subprocess
import threading
import time

import psutil

from desktop import config, notices, safety

SOURCES = {                                    # who writes to Windows' System log -> what it means
    "Microsoft-Windows-WHEA-Logger": "hardware error", "disk": "disk error", "Ntfs": "file system error", "volmgr": "disk error",
    "storahci": "disk controller error", "nvlddmkm": "NVIDIA driver error", "Display": "graphics driver restart", "amdkmdag": "AMD driver error",
    "Microsoft-Windows-Kernel-Power": "unexpected restart, crash or power loss", "Microsoft-Windows-WER-SystemErrorReporting": "crash (blue or green screen)",
    "BugCheck": "crash (blue or green screen)", "Microsoft-Windows-Resource-Exhaustion-Detector": "memory ran out"}
SEEN = config.HOME / "pc_watch.txt"            # when the log was last looked at, so a crash while RioFlow was closed counts
LOOK, LOG = 60, 300                            # seconds between two looks at the PC, and at Windows' log
AGAIN = 6 * 3600                               # the same thing isn't said more often than this
_told: dict[str, float] = {}
_hung: set[int] = set()
_started = False


def _powershell(script: str, seconds: int = 60) -> str:
    code = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$ProgressPreference='SilentlyContinue';" + script
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(code.encode("utf-16-le")).decode()],
                          capture_output=True, timeout=seconds, creationflags=0x08000000, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")


def _rows(text: str) -> list[dict]:
    got = json.loads(text) if text.strip() else []
    return got if isinstance(got, list) else [got]


def events(seconds: float) -> list[dict]:
    """[{"at", "source", "id", "text"}], newest first: the serious ones of the last seconds."""
    who = " or ".join(f"@Name='{s}'" for s in SOURCES)
    query = f"*[System[Provider[{who}] and (Level=1 or Level=2 or EventID=41) and TimeCreated[timediff(@SystemTime) <= {int(seconds * 1000)}]]]"
    return _rows(_powershell(
        f'$e=Get-WinEvent -LogName System -FilterXPath "{query}" -MaxEvents 500 -ErrorAction SilentlyContinue; if($e){{ConvertTo-Json -Compress @($e|%{{'
        "[pscustomobject]@{at=$_.TimeCreated.ToString('yyyy-MM-dd HH:mm');source=$_.ProviderName;id=$_.Id;text=([string]$_.Message).Trim()}})}"))


def _drives() -> list[tuple[str, float, float]]:
    out = []
    for part in psutil.disk_partitions():
        try:
            if "fixed" in part.opts:
                use = psutil.disk_usage(part.mountpoint)
                out.append((part.mountpoint, use.free / 1e9, use.total / 1e9))
        except OSError:
            continue
    return out


def _biggest(n: int) -> list[str]:
    sizes: dict[str, int] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"]:
            sizes[p.info["name"]] = sizes.get(p.info["name"], 0) + p.info["memory_info"].rss
    return [f"{name} {size / 1e9:.1f} GB" for name, size in sorted(sizes.items(), key=lambda s: -s[1])[:n]]


def report(days: float = 3) -> dict:
    days, ram = min(max(float(days), 0.1), 30), psutil.virtual_memory()
    found: dict[str, dict] = {}
    for e in events(days * 86400):             # newest first
        f = found.setdefault(e["source"], {"what": SOURCES.get(e["source"], e["source"]), "times": 0, "last": e["at"], "first": e["at"], "latest_message": e["text"][:400]})
        f.update(times=f["times"] + 1, first=e["at"])
    return {"processor_percent": psutil.cpu_percent(0.5), "memory": f"{ram.used / 1e9:.1f} of {ram.total / 1e9:.1f} GB used", "biggest_programs": _biggest(8),
            "drives": [f"{name} {free:.0f} GB free of {total:.0f}" for name, free, total in _drives()],
            "graphics_card_celsius": safety.temperature() or "not known", "running_since": time.strftime("%Y-%m-%d %H:%M", time.localtime(psutil.boot_time())),
            "problems": sorted(found.values(), key=lambda f: -f["times"]) or f"Windows' log has no crash, driver or hardware error in the last {days:g} days."}


# ===================================================================== watching
def _tell(key: str, title: str, text: str):
    if time.time() - _told.get(key, 0) > AGAIN:
        _told[key] = time.time()
        notices.push("needs", title, text)


def _not_responding() -> dict[int, str]:
    user32, out = ctypes.windll.user32, {}

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(window, _):
        if user32.IsWindowVisible(ctypes.c_void_p(window)) and user32.IsHungAppWindow(ctypes.c_void_p(window)):
            name = ctypes.create_unicode_buffer(120)
            user32.InternalGetWindowText(ctypes.c_void_p(window), name, 120)       # unlike GetWindowText it doesn't wait for the app
            if name.value:
                out[window] = name.value
        return True
    user32.EnumWindows(each, None)
    return out


def look():
    """The quick things."""
    global _hung
    ram = psutil.virtual_memory()
    if ram.percent >= 95:
        _tell("ram", "The PC's memory is almost full", f"{ram.percent:.0f}% is in use. The biggest: {', '.join(_biggest(2))}.")
    for name, free, total in _drives():
        if free < 5 and total > 20:
            _tell(f"disk {name}", f"Drive {name} is almost full", f"Only {free:.1f} GB is free. Windows and apps can fail when a drive is full.")
    now = _not_responding()
    for window in now.keys() & _hung:          # at two looks, so for a minute
        _tell(f"hung {window}", "An app doesn't respond", f"“{now[window].removesuffix(' (Not Responding)')}” has been frozen for a minute.")
    _hung = set(now)


def look_at_log():
    try:
        since = float(SEEN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        since = time.time()                    # the first time: nothing from before the user switched it on
    now = time.time()
    for e in events(min(now - since, 86400)) if now - since > 1 else ():
        what = SOURCES.get(e["source"], "problem")
        _tell(f"log {what}", f"Windows noted: {what}", f"{e['at']}. {' '.join(e['text'].split())[:250]} Ask RioFlow to check your PC to find out more.")
    SEEN.write_text(str(now), encoding="utf-8")
    state = _rows(_powershell("$s=Get-MpComputerStatus; ConvertTo-Json -Compress @{off=($s.AMRunningMode -eq 'Normal' -and -not $s.RealTimeProtectionEnabled);"
                              f"threats=@(Get-MpThreatDetection | ? {{$_.InitialDetectionTime.ToUniversalTime() -gt [DateTimeOffset]::FromUnixTimeSeconds({int(since)}).UtcDateTime}} | "
                              "% {[string]($_.Resources | select -First 1)})}", 90))
    if state and state[0].get("off"):
        _tell("defender", "Virus protection is off", "Windows Defender's real-time protection is switched off. Turn it on again in Windows Security.")
    for threat in (state[0].get("threats") or [])[:3] if state else ():
        _tell(f"threat {threat}", "Windows Defender found a threat", f"{threat[:200]}. Open Windows Security to see what was done with it.")


def start():
    global _started
    if _started or config.ATTACH:
        return
    _started = True

    def watch():
        log = 0.0
        while True:
            time.sleep(LOOK)
            if not config.load()["watch_pc"]:
                continue
            try:
                look()
                if time.time() - log > LOG:
                    log = time.time()
                    look_at_log()
            except Exception as exc:           # Windows didn't answer: the next look tries again
                print(f"pc: {type(exc).__name__}", flush=True)
    threading.Thread(target=watch, daemon=True, name="pc").start()
