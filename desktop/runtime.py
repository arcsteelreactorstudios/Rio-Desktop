"""Rio's local model server: get llama.cpp and Rio's weights onto this PC, then run them.

On first start this downloads (or reuses a copy already on the PC):
  1. llama.cpp's llama-server: the CUDA build on NVIDIA cards (checked to work, else Vulkan), the Vulkan build
     on AMD and Intel GPUs and on PCs without a GPU (it carries the CPU backends), and
  2. Rio's GGUF (resumable download, checked against its SHA-256),
then starts llama-server on the best device, --fit splitting layers between GPU and CPU, flash attention, a
quantized KV cache and Rio's built-in MTP draft head (about 2x faster). Its context starts small, which leaves the
graphics card more room for the model, and grows with the chat up to the full 256K (see room_for).
Progress is in `Runtime.status`.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import requests

from desktop import catalogue, config, local_server, safety

INTEGRATED = re.compile(r"UHD|Iris|Intel\(R\) Graphics|Radeon\(TM\) Graphics|Vega \d+ Graphics|Microsoft Basic", re.I)
DEVICE_RE = re.compile(r"^\s*(\S+): (.+?) \((\d+) MiB, (\d+) MiB free\)", re.M)
MOE_VARS = ("LLAMA_ARG_CPU_MOE", "LLAMA_ARG_MOE_CACHE_MIB", "LLAMA_ARG_MOE_CACHE_CPU_SHARE")


def _die_with_app(proc: subprocess.Popen):
    """Tie the engine to this app with a Windows job object: however Rio exits (even a crash), Windows ends the
    engine too. A leftover engine would hold its memory while the next start loads a second copy of the model."""
    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", ctypes.c_uint32),
                    ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("active", ctypes.c_uint32),
                    ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_mem", ctypes.c_size_t),
                    ("job_mem", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    global _JOB
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    if _JOB is None:
        job = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.basic.flags = 0x2000                             # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        _JOB = job                                            # held open until this process ends
    if not k32.AssignProcessToJobObject(_JOB, int(proc._handle)):
        raise ctypes.WinError(ctypes.get_last_error())


_JOB = None
FIRST_ROOM = 32768                            # tokens of context Rio starts with
SETTLE = 6                                    # seconds a graphics card gets between letting go of one model and loading the next
QUIET = 60                                    # seconds without a reply before a full-screen app gets the graphics card
QUIETLY = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)   # the PC stays usable


def _free_port(preferred: int = 8095) -> int:
    for port in [preferred] + list(range(8096, 8120)):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("no free port for the model server")


class Runtime:
    def __init__(self):
        self.model = "rio"                # what it holds or loads next: Rio, or a downloaded model (desktop/catalogue.py)
        self.status = {"state": "idle", "message": "", "progress": None, "device": None, "model": "rio"}
        self.url = ""                     # OpenAI-compatible base, e.g. http://127.0.0.1:8095/v1
        self.proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.gpu_failed = False           # the graphics card crashed under Rio: use the CPU until the user retries
        self._turn = threading.Lock()
        self.room = FIRST_ROOM            # Rio's context size now, or at its next start
        self.on_gpu = False               # what is loaded uses the graphics card
        self._released = 0.0              # when the graphics card last let go of a model
        self._answered = 0.0              # when the last reply ended

    # ------------------------------------------------------------- public
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        if self.status["state"] == "idle" and self._other():
            return                                            # the next message says why, see ensure()
        self._thread = threading.Thread(target=self._bring_up, daemon=True)
        self._thread.start()

    def ready(self) -> bool:
        return self.status["state"] == "ready"

    def holds(self, model: str) -> bool:
        return self.model == model and self.ready()

    def _other(self) -> str:
        """Another model server that is running, when this one would share the graphics card with it."""
        attached = self.model == "rio" and (config.ATTACH or config.load()["rio_server_url"])
        return "" if attached or (self.model == "rio" and self._wanted_device() == "cpu") else local_server.on_this_pc()

    def room_for(self, need: int) -> int:
        """The context size for this many tokens: doubled from the first size until they fit, up to the limit."""
        most, room = config.load()["rio_context"] or config.RIO_CONTEXT, FIRST_ROOM
        while room < min(need, most):
            room *= 2
        return min(room, most)

    def too_small(self, need: int) -> bool:
        """Rio is loaded with less context than this takes, and can have more."""
        return self.model == "rio" and self.ready() and self.proc is not None and self.room < self.room_for(need)

    def ensure(self, cancelled: threading.Event, model: str = "rio", need: int = 0):
        """Load this model if it isn't loaded yet, in place of the one that is, and wait until it can answer.
        need: tokens this reply takes, for Rio's growing context. Only within turn(): nothing else is being answered then."""
        if self.model == model and self.too_small(need):
            self.stop()
            self._set("idle")
        if self.model != model:
            while self.status["state"] == "starting" and not cancelled.wait(0.2):
                pass
            if cancelled.is_set():
                return
            if self.status["state"] in ("downloading", "installing", "verifying"):
                raise RuntimeError(f"{self._name()} is still being set up. Try again when that is done.")
            self.stop()
            self.model, self.gpu_failed = model, False
            self._set("idle", model=model, device=None)
        if self.status["state"] == "idle":
            if other := self._other():
                raise RuntimeError(f"{other} is running and uses this PC's graphics card. Two models at once can crash the PC, "
                                   f"so close {other} first, then press Try again.")
            if self._thread:
                self._thread.join(15)
            self.room = self.room_for(need)
            self._set("starting", f"Starting {self._name()}...")
            self.start()
        while self.status["state"] == "starting" and not cancelled.wait(0.2):
            pass

    def _name(self) -> str:
        return "Rio" if self.model == "rio" else self.model

    def restart(self):
        """The user's Retry, or a changed setting. Lets a start in progress finish stopping first."""
        self.stop()
        self.gpu_failed = False
        if self._thread:
            self._thread.join(15)
        if not (self._thread and self._thread.is_alive()):    # else it is downloading: it carries on
            self._set("idle")
            if self.model == "rio":                           # a downloaded model loads with the next message, see ensure()
                self.start()

    @contextmanager
    def turn(self, cancelled: threading.Event):
        """One request at a time on Rio's engine: two at once (two chats, sub-agents) can hang the graphics card."""
        while not self._turn.acquire(timeout=0.2):
            if cancelled.is_set():
                break
        else:
            try:
                yield True
            finally:
                self._answered = time.monotonic()
                self._turn.release()
            return
        yield False

    def stop(self):
        proc, self.proc = self.proc, None                     # None first: _watch must not restart it
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
            self._let_go()

    def _let_go(self):
        if self.on_gpu:
            self.on_gpu, self._released = False, time.monotonic()

    def make_way(self):
        """A full-screen app or game is in front: let it have the graphics card. The next message loads the model again."""
        if self.on_gpu and self.ready() and time.monotonic() - self._answered > QUIET:
            try:
                self.unload()
            except ValueError:
                pass                                          # a reply has just started

    def heat(self) -> int:
        """Degrees, when the graphics card Rio's engine uses is too hot for another reply; otherwise 0."""
        degrees = safety.temperature() if self.on_gpu else 0
        return degrees if degrees >= safety.HOT else 0

    def cool(self, cancelled: threading.Event):
        """Wait until it has cooled down, at most five minutes."""
        until = time.monotonic() + 300
        while safety.temperature() > safety.COOL and time.monotonic() < until and not cancelled.wait(3):
            pass

    def unload(self):
        """Take the model in Rio's engine out of memory, so another one can use the graphics card. The next message loads it."""
        if self.status["state"] in ("starting", "downloading"):
            raise ValueError(f"{self._name()} is still getting ready. Try again in a moment.")
        if not self.proc:
            return
        if not self._turn.acquire(blocking=False):
            raise ValueError(f"{'Rio' if self.model == 'rio' else self.model} is answering right now. Wait for it to finish or stop it first.")
        try:
            self.stop()
            self._set("idle")
        finally:
            self._turn.release()

    def _watch(self, proc: subprocess.Popen, on_gpu: bool):
        """Bring Rio back when its engine dies: on the CPU if it was using the graphics card, else ask the user."""
        proc.wait()
        if self.proc is not proc:                             # stopped on purpose
            return
        self.proc = None
        self._let_go()
        if on_gpu:
            self.gpu_failed = True
            self._set("starting", f"{self._name()} crashed on the graphics card. Restarting on the CPU...")
            self._bring_up()
        else:
            self._set("error", f"{self._name()} stopped unexpectedly")

    # ------------------------------------------------------------- steps
    def _set(self, state, message="", progress=None, **extra):
        self.status.update(state=state, message=message, progress=progress, **extra)

    def _bring_up(self):
        try:
            override = (config.ATTACH or config.load()["rio_server_url"]).rstrip("/")
            if override and self.model == "rio":                                    # an already running server (e.g. for development)
                self._set("starting", "Connecting to Rio's server...")
                self._wait_healthy(override, None)
                self.url = override + "/v1"
                self._set("ready", "Rio is running", device="external server")
                return
            server = self._ensure_llama()
            model = self._ensure_model() if self.model == "rio" else catalogue.path(self.model)
            self._launch(server, model)
        except Exception as exc:                            # shown in the UI with a Retry button
            self.stop()
            self._set("error", f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------- the engine
    def _ensure_llama(self) -> Path:
        """The fastest llama.cpp build for this PC: CUDA on NVIDIA cards, Vulkan for everything else."""
        engine = self._best_engine()
        if engine != "vulkan":
            try:
                exe = self._install(engine)
                if any(d[0].startswith("CUDA") for d in self._devices(exe)):
                    self.status["engine"] = "CUDA"
                    return exe
                (exe.parent / "unusable").write_text("this PC's driver could not run it", encoding="utf-8")
            except Exception as exc:                          # no download, old driver ...: Vulkan still works
                self.status["engine_note"] = f"NVIDIA engine unavailable ({exc}); using Vulkan"
        self.status["engine"] = "Vulkan"
        return self._install("vulkan")

    @staticmethod
    def _nvidia() -> dict | None:
        exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
        try:
            out = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version,compute_cap",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            name, mem, driver, cc = [x.strip() for x in out.splitlines()[0].split(",")]
            return {"name": name, "mib": int(float(mem)), "driver": float(driver.split(".")[0]), "cc": float(cc)}
        except (OSError, IndexError, ValueError, subprocess.SubprocessError):
            return None

    def _wanted_device(self) -> str:
        return "cpu" if self.gpu_failed else config.load()["rio_device"]

    def _best_engine(self) -> str:
        if self._wanted_device() == "cpu":
            return "vulkan"                                   # the Vulkan build carries the CPU backends too
        gpu = self._nvidia()
        if not gpu:
            return "vulkan"
        if gpu["driver"] >= 580 and gpu["cc"] >= 7.5:        # CUDA 13: Turing and newer, R580+ drivers
            engine = "cuda13"
        elif gpu["driver"] >= 528:
            engine = "cuda12"
        else:
            return "vulkan"
        return "vulkan" if (config.BIN / f"llama-{config.LLAMA_BUILD}-{engine}" / "unusable").exists() else engine

    def _install(self, engine: str) -> Path:
        dest = config.BIN / f"llama-{config.LLAMA_BUILD}-{engine}"
        local = [config.BIN / f"llama-{config.LLAMA_BUILD}", *config.LLAMA_LOCAL_COPIES] if engine == "vulkan" else []
        for d in [dest, *local]:
            if (d / "llama-server.exe").exists():
                return d / "llama-server.exe"
        label = {"vulkan": "Rio's engine", "cuda13": "Rio's NVIDIA engine (CUDA)",
                 "cuda12": "Rio's NVIDIA engine (CUDA)"}[engine]
        part = dest.with_name(dest.name + ".part")
        shutil.rmtree(part, ignore_errors=True)
        for i, name in enumerate(config.LLAMA_BUILDS[engine], 1):
            zpath = config.BIN / name
            self._download(config.LLAMA_RELEASE + name, zpath, f"Downloading {label} ({i} of {len(config.LLAMA_BUILDS[engine])})")
            self._set("installing", f"Unpacking {label}...")
            with zipfile.ZipFile(zpath) as z:
                for member in z.namelist():                   # refuse paths that escape the folder
                    target = (part / member).resolve()
                    if part.resolve() not in target.parents and target != part.resolve():
                        raise RuntimeError(f"unsafe path in archive: {member}")
                z.extractall(part)
            zpath.unlink()
        exe = next(part.rglob("llama-server.exe"), None)
        if not exe:
            raise RuntimeError("llama-server.exe not found in the downloaded archive")
        for dll in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):   # the C++ runtime the app ships
            src = next((d / dll for d in config.LLAMA_LOCAL_COPIES if (d / dll).exists()), None)
            if src and not (exe.parent / dll).exists():
                shutil.copy2(src, exe.parent / dll)
        part.replace(dest)                                    # only a complete install gets the real name
        return dest / exe.relative_to(part)

    def _ensure_model(self) -> Path:
        spec = config.RIO_MODEL
        dest = config.MODELS / spec["file"]
        if dest.exists() and dest.stat().st_size == spec["size"]:
            return dest
        chosen = Path(config.load().get("rio_model_path") or "")
        if chosen.suffix.lower() == ".gguf" and chosen.is_file():   # a file the user pointed Rio at
            return chosen
        for copy in spec["local_copies"]:                   # a copy already on this PC: link it, no 6 GB duplicate
            if copy.exists() and copy.stat().st_size == spec["size"]:
                try:
                    os.link(copy, dest)
                except OSError:
                    return copy                             # other drive: use it where it is
                return dest
        part = dest.with_suffix(".part")
        self._download(spec["url"], part, "Downloading Rio (5.8 GB, one time only)", resume=True)
        self._set("verifying", "Checking Rio's download...")
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for block in iter(lambda: f.read(8 << 20), b""):
                h.update(block)
        if h.hexdigest() != spec["sha256"]:
            part.unlink()
            raise RuntimeError("Rio's download was corrupted; press Retry to download it again")
        part.replace(dest)
        return dest

    def _download(self, url: str, dest: Path, label: str, resume: bool = False):
        have = dest.stat().st_size if resume and dest.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        with requests.get(url, stream=True, timeout=60, headers=headers, allow_redirects=True) as r:
            if r.status_code == 404:
                raise RuntimeError(f"not found: {url}")
            r.raise_for_status()
            if have and r.status_code != 206:               # server ignored the range: start over
                have = 0
            total = have + int(r.headers.get("Content-Length", 0))
            done, t0 = have, time.time()
            with open(dest, "ab" if have else "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    rate = (done - have) / max(time.time() - t0, 0.1)
                    self._set("downloading", label, done / total if total else None,
                              detail=f"{done / 1e9:.2f} / {total / 1e9:.2f} GB  ({rate / 1e6:.1f} MB/s)")

    def _devices(self, exe: Path) -> list[tuple[str, str, int]]:
        """(name, label, free MiB) of each device this build can use, e.g. ("CUDA0", "NVIDIA RTX A1000", 7900)."""
        out = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True, timeout=60,
                             env=self._env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return [(m[0], m[1], int(m[3])) for m in DEVICE_RE.findall(out.stdout + out.stderr)]

    def _pick_device(self, exe: Path) -> tuple[str | None, int]:
        """The dedicated GPU with the most free memory; None (the CPU) when there is only a weak integrated one."""
        want = self._wanted_device()
        self.status["device"] = None
        if want == "cpu":
            return None, 0
        devs = self._devices(exe)
        devs.sort(key=lambda d: (not INTEGRATED.search(d[1]), d[0].startswith("CUDA"), d[2]), reverse=True)
        if not devs or (want != "gpu" and INTEGRATED.search(devs[0][1]) and "Radeon" not in devs[0][1]):
            return None, 0                                    # Auto: Intel integrated graphics are slower than the CPU
        name, label, free = devs[0]
        self.status["device"] = label
        return name, free

    @staticmethod
    def _env() -> dict:
        env = dict(os.environ)
        for v in MOE_VARS:                                  # MoE offload settings break dense models
            env.pop(v, None)
        return env

    @staticmethod
    def _free_ram_mib() -> int:
        class MS(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("pt", ctypes.c_ulonglong), ("pa", ctypes.c_ulonglong),
                        ("vt", ctypes.c_ulonglong), ("va", ctypes.c_ulonglong), ("ve", ctypes.c_ulonglong)]
        m = MS(); m.len = ctypes.sizeof(MS)
        return ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) and m.avail >> 20

    def args(self, exe: Path, model: Path, port: int, mtp: bool = True) -> list[str]:
        """The fastest settings for this PC, with as much context as the chat needs now."""
        dev, free = self._pick_device(exe)
        ctx = self.room = min(self.room, config.load()["rio_context"] or config.RIO_CONTEXT)
        # 256K of KV cache is ~3.5 GB at q8_0; on a PC short of memory use q4_0 (half) rather than a smaller window
        need = model.stat().st_size / 2**20 + ctx * 14 / 1024 + 1500
        kv = "q8_0" if self._free_ram_mib() + free >= need else "q4_0"
        args = [str(exe), "-m", str(model), "--port", str(port), "--host", "127.0.0.1", "--alias", "rio",
                "-c", str(ctx), "-np", "1",                    # one request at a time, see turn()
                "-fa", "on", "-ctk", kv, "-ctv", kv,
                "--jinja", "--reasoning", "off", "--chat-template-file", str(config.RIO_TEMPLATE)]
        if dev:
            args += ["-dev", dev, "--fit", "on"]               # as many layers on the GPU as fit, the rest on the CPU
        else:
            args += ["--device", "none", "-ngl", "0"]
        if mtp:                                               # Rio's built-in draft head: ~2x faster replies
            args += ["--spec-type", "draft-mtp"]
        return args

    def downloaded_args(self, exe: Path, model: Path, port: int) -> list[str]:
        """A model from the catalogue: its own chat template and llama.cpp's own choices, which fit every kind."""
        dev, _ = self._pick_device(exe)
        return [str(exe), "-m", str(model), "--port", str(port), "--host", "127.0.0.1", "--alias", self.model,
                "-c", str(catalogue.context(self.model)["size"]), "-np", "1", "--jinja",
                *(["-dev", dev, "--fit", "on"] if dev else ["--device", "none", "-ngl", "0"])]

    def _launch(self, exe: Path, model: Path):
        self._set("starting", f"Starting {self._name()}...")
        if 0 < self._free_ram_mib() < 1500:
            raise RuntimeError("this PC has almost no memory left. Close some programs, then press Retry.")
        for mtp in (True, False) if self.model == "rio" else (False,):                             # a model without a draft head runs without it
            rest = self._released + SETTLE - time.monotonic()
            if self._released and rest > 0:                   # loading straight after another model can hang the driver
                time.sleep(rest)
            port = _free_port()
            args = self.args(exe, model, port, mtp) if self.model == "rio" else self.downloaded_args(exe, model, port)
            log = open(config.HOME / "rio-server.log", "w", encoding="utf-8", errors="replace")
            self.proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=self._env(), creationflags=QUIETLY)
            self.on_gpu = "-dev" in args
            _die_with_app(self.proc)
            base = f"http://127.0.0.1:{port}"
            try:
                self._wait_healthy(base, self.proc)
                break
            except RuntimeError:
                self._let_go()
                if not mtp or self.proc is None:              # no fallback left, or stopped while loading
                    raise
        self.url = base + "/v1"
        self.status["settings"] = " ".join(a for a in args[args.index("-c"):] if not a.endswith(".jinja"))
        threading.Thread(target=self._watch, args=(self.proc, "-dev" in args), daemon=True).start()
        self._set("ready", f"{self._name()} is running",
                  device=f"{self.status.get('device') or 'CPU'} · {self.status.get('engine', 'Vulkan')}")

    def _wait_healthy(self, base: str, proc, timeout: float = 600):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if proc is not None and proc.poll() is not None:
                tail = (config.HOME / "rio-server.log").read_text(encoding="utf-8", errors="replace")[-800:]
                raise RuntimeError(f"the model server stopped while loading:\n{tail}")
            try:
                if requests.get(base + "/health", timeout=3).json().get("status") == "ok":
                    return
            except (requests.RequestException, ValueError):
                pass
            time.sleep(1)
        raise TimeoutError("Rio's server did not become ready in 10 minutes")


RUNTIME = Runtime()
