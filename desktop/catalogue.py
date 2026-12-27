"""The model catalogue: find GGUF models on Hugging Face, say whether they fit this PC, and download them.

Search and downloads use Hugging Face's public API, without an account. Every file is taken at one exact version of its
repository and checked against the SHA-256 published there. Downloaded models are run by desktop/runtime.py, which holds
one model at a time, in place of RioFlow's own.

"Known publisher" says who made the file, not how good the model is: nobody tests that.
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import re
import shutil
import struct
import threading
import time
import winreg
from pathlib import Path
from urllib.parse import quote

import requests

from desktop import config

HUB = "https://huggingface.co"
FOLDER = config.MODELS / "catalogue"
# the makers of the best known models, and the people whose GGUF conversions of them are widely used
PUBLISHERS = {p.lower() for p in (
    "Qwen", "google", "meta-llama", "mistralai", "microsoft", "nvidia", "deepseek-ai", "openai", "ibm-granite", "LiquidAI",
    "HuggingFaceTB", "allenai", "zai-org", "moonshotai", "CohereLabs", "tiiuae", "ggml-org", "unsloth", "bartowski",
    "lmstudio-community", "mradermacher", "TheBloke", "ISTA-DASLab", "howlow3")}
# offered first to someone who has no model yet: made by well known labs, with tools, in sizes from an old laptop to a big PC
SUGGESTED = {"unsloth/Qwen3.5-9B-GGUF": "A good all-rounder for most PCs.",
             "unsloth/gemma-4-12b-it-GGUF": "Google's model. A little bigger, good at writing.",
             "unsloth/Qwen3.6-35B-A3B-GGUF": "The most capable of these. Needs a lot of memory.",
             "unsloth/Qwen3.5-4B-GGUF": "Small and quick, also on older PCs."}
SHOWN = 24
KEEP_FREE = 10e9                       # disk space that downloads leave alone: Windows needs room
SPLIT = re.compile(r"^(?P<stem>.+?)(?:-(?P<n>\d{5})-of-(?P<of>\d{5}))?\.gguf$", re.I)
NOT_A_MODEL = re.compile(r"mmproj|imatrix|(?:^|[/_.-])(?:mtp|draft|drafter|dflash|dspark|ngram|engram|vocoder|encoder|decoder)(?:[_.-]|$)", re.I)
QUANT = re.compile(r"(?:UD-)?(?:I?Q\d(?:_[0-9A-Z]+)*|BF16|F16|F32)(?=$|[-_.])", re.I)
SPARSE = re.compile(r"\bA\d+(?:\.\d+)?B\b|moe|gpt-oss|\d+x\d+B|qwen4exp|deepseek[234]|nemochonk", re.I)      # mixtures of experts
OTHER_KINDS = {"text-to-image", "image-to-image", "text-to-speech", "text-to-video", "image-to-video", "automatic-speech-recognition",
               "feature-extraction", "sentence-similarity", "text-ranking", "text-to-audio", "audio-to-audio", "image-to-3d"}
REPO = re.compile(r"\w[\w.-]*/\w[\w.-]*")


# ===================================================================== this PC
def _graphics_memory() -> int:
    """Bytes on the biggest graphics card, from the registry: asking the driver could disturb a model that is running."""
    best, base = 0, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(16):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{i:04d}") as k:
                best = max(best, int(winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]))
        except (OSError, ValueError, TypeError):
            continue
    return best if best >= 3e9 else 0                          # less is a processor's own graphics


_pc: dict = {}


def pc() -> dict:
    if not _pc:
        import psutil
        _pc.update(memory=psutil.virtual_memory().total, graphics=_graphics_memory())
    return {**_pc, "free": shutil.disk_usage(config.HOME).free}


def fit(size: int, name: str, arch: str = "") -> str:
    """"good", "slow" or "big": an estimate from the sizes alone. Room is left for the chat and for Windows."""
    here = pc()
    card, both = here["graphics"], here["graphics"] + here["memory"] * 0.75
    if size + 4e9 > both:
        return "big"
    # a mixture of experts only uses a small part of itself for each word, so the rest can wait in normal memory
    light = SPARSE.search(f"{name} {arch}") and size <= here["memory"] * 0.6
    return "good" if light or size + 2e9 <= max(card, 6e9) else "slow"


def knows(arch: str) -> bool:
    """Whether RioFlow's engine can run this kind of model: the names are in its library."""
    if not arch:
        return True                                            # not said: found out when the download starts
    if arch not in _known:
        folders = [*config.BIN.glob(f"llama-{config.LLAMA_BUILD}*"), *config.LLAMA_LOCAL_COPIES]
        dll = next((f for d in folders for f in d.rglob("llama.dll")), None)
        _known[arch] = not dll or b"\0" + arch.encode() + b"\0" in dll.read_bytes()
    return _known[arch]


_known: dict[str, bool] = {}


# ===================================================================== Hugging Face
_cache: dict[str, tuple[float, object]] = {}


def _ask(path: str):
    at, answer = _cache.get(path, (0.0, None))
    if time.time() - at < 600:
        return answer
    try:
        r = requests.get(f"{HUB}/api/{path}", timeout=20)
    except requests.RequestException as exc:
        raise RuntimeError("Hugging Face can't be reached. Check the internet connection.") from exc
    if r.status_code == 429:
        raise RuntimeError("Hugging Face wants a break after so many searches. Try again in a few minutes.")
    if r.status_code in (401, 403, 404):
        raise ValueError("That model isn't on Hugging Face, or needs an account there.")
    if not r.ok:
        raise RuntimeError(f"Hugging Face has a problem right now (error {r.status_code}). Try again later.")
    answer = r.json()
    if len(_cache) > 400:
        _cache.clear()
    _cache[path] = (time.time(), answer)
    return answer


def _versions(repo: str, sha: str, arch: str = "") -> list[dict]:
    """The model files of a repository, smallest first. A model split in parts counts as one."""
    groups: dict[str, dict] = {}
    for f in _ask(f"models/{repo}/tree/{sha}?recursive=true"):
        m, sum_ = SPLIT.match(f.get("path", "")), (f.get("lfs") or {}).get("oid")
        if not m or not sum_ or NOT_A_MODEL.search(f["path"]):
            continue
        g = groups.setdefault(m["stem"], {"file": m["stem"], "of": int(m["of"] or 1), "parts": []})
        g["parts"].append({"path": f["path"], "size": f["size"], "sha256": sum_})
    out = []
    for g in groups.values():
        if len(g["parts"]) != g["of"]:
            continue
        g["parts"].sort(key=lambda p: p["path"])
        size, stem = sum(p["size"] for p in g["parts"]), g["file"].split("/")[-1]
        quant = QUANT.search(stem)
        out.append({"file": g["file"], "size": size, "quant": quant[0].upper() if quant else "", "parts": g["parts"],
                    "fit": fit(size, f"{repo} {stem}", arch)})
    return sorted(out, key=lambda v: v["size"])


def _best(versions: list[dict]) -> str:
    """The version to offer first: 4-bit is the usual balance of size and quality, else the largest that isn't bigger."""
    for want in ("good", "slow"):
        some = [v for v in versions if v["fit"] == want]
        four = [v for v in some if re.search(r"Q4_K|IQ4|Q4_", v["quant"])]
        less = [v for v in some if re.search(r"Q[1-6]", v["quant"])]
        if some:
            return next((v for v in four if v["quant"].endswith("Q4_K_M")), (four or less or some)[-1])["file"]
    return versions[0]["file"] if versions else ""


FIELDS = "&".join(f"expand[]={f}" for f in ("gguf", "downloads", "likes", "gated", "pipeline_tag", "sha"))


def search(query: str = "", everyone: bool = False) -> list[dict]:
    query = query.strip()[:100].removeprefix(HUB + "/")
    sort = "downloads" if query else "trendingScore"
    found = _ask(f"models?filter=gguf&sort={sort}&limit=100&{FIELDS}" + (f"&search={quote(query, safe='')}" if query else ""))
    rows = []
    for m in found:
        if (everyone or m["id"].split("/")[0].lower() in PUBLISHERS) and m.get("pipeline_tag") not in OTHER_KINDS:
            rows.append(m)
    with cf.ThreadPoolExecutor(8) as pool:
        return [r for r in pool.map(_row, rows[:SHOWN]) if r["versions"] or r["gated"]]


def _row(m: dict) -> dict:
    """What the page shows of a model on Hugging Face."""
    (owner, name), info, gated = m["id"].split("/"), m.get("gguf") or {}, bool(m.get("gated"))
    arch = info.get("architecture") or ""
    try:
        all_ = [] if gated else _versions(m["id"], m["sha"], arch)
    except (RuntimeError, ValueError):
        all_ = []
    return {"id": m["id"], "owner": owner, "name": name, "known": owner.lower() in PUBLISHERS, "gated": gated,
            "downloads": m.get("downloads", 0), "likes": m.get("likes", 0), "runs": knows(arch), "context": info.get("context_length") or 0,
            "versions": [{k: v[k] for k in ("file", "size", "quant", "fit")} for v in all_], "best": _best(all_)}


def suggested() -> list[dict]:
    """A few models for a first choice, the ones that run well on this PC first. None that only fits when shrunk to 1 or 2 bits: it answers badly."""
    def one(repo: str) -> dict | None:
        try:
            row = _row(_ask(f"models/{repo}?{FIELDS}"))
        except ValueError:                                     # its maker took it away
            return None
        best = next((v for v in row["versions"] if v["file"] == row["best"]), None)
        return {**row, "about": SUGGESTED[repo], "fit": best["fit"]} if best and best["fit"] != "big" and row["runs"] and not re.search(r"Q[12]", best["quant"]) else None
    with cf.ThreadPoolExecutor(4) as pool:
        return sorted(filter(None, pool.map(one, SUGGESTED)), key=lambda r: r["fit"] != "good")


# ===================================================================== downloads
_lock = threading.RLock()
_stop: dict[str, threading.Event] = {}                         # the download that is running
_speed: dict[str, float] = {}


def _load() -> list[dict]:
    return config.downloads()


def _find(mid: str) -> dict:
    return next((i for i in _load() if i["id"] == mid), None) or _missing(mid)


def _missing(mid: str):
    raise KeyError(mid)


def path(mid: str) -> Path:
    """The file the engine opens: the first part, when there are several."""
    item = next((i for i in _load() if i["id"] == mid and i["state"] == "ready"), None)
    file = item and FOLDER / mid / item["parts"][0]["name"]
    if not mid:
        raise RuntimeError("There is no model yet. Choose one under Models.")
    if not item and (coming := next((i for i in _load() if i["id"] == mid), None)):
        done = int(100 * _done(coming) / coming["size"])
        raise RuntimeError(f"{mid} isn't ready: {done}% is downloaded. You can talk to it when it's all here. Its progress is under Models.")
    if not file or not file.is_file():
        raise RuntimeError(f"{mid} is no longer on this PC. Pick another model, or download it again under Models.")
    return file


def context(mid: str) -> dict:
    item = next((i for i in _load() if i["id"] == mid), None)
    return {"size": item["context"], "max": item["most"] or item["context"]} if item else {"size": 0, "max": 0}


def _change(mid: str, **changes) -> dict:
    with _lock:
        items = _load()
        item = next((i for i in items if i["id"] == mid), None)
        if not item:
            raise KeyError(mid)
        item.update(changes)
        config.save_downloads(items)
        return item


def _done(item: dict) -> int:
    total = 0
    for p in item["parts"]:
        f = FOLDER / item["id"] / p["name"]
        for candidate in (f, f.with_name(f.name + ".part")):
            if candidate.exists():
                total += candidate.stat().st_size
                break
    return total


def mine() -> dict:
    out = []
    for i in _load():
        row = {k: i[k] for k in ("id", "repo", "quant", "size", "state", "error", "fit", "context", "most")}
        row["done"] = i["size"] if i["state"] == "ready" else _done(i)
        row["speed"] = _speed.get(i["id"], 0) if i["state"] == "downloading" else 0
        out.append(row)
    return {"models": out, "pc": pc()}


def get(repo: str, file: str) -> dict:
    """Download this version of a model, after the ones already waiting."""
    if not REPO.fullmatch(repo):
        raise ValueError("Pick a model from the list.")
    info = _ask(f"models/{repo}?{FIELDS}")
    if info.get("gated"):
        raise ValueError("Its maker only gives this model to people who signed up on Hugging Face.")
    details = info.get("gguf") or {}
    arch = details.get("architecture") or ""
    if not knows(arch):
        raise ValueError(f"RioFlow's engine can't run this kind of model yet ({arch}).")
    version = next((v for v in _versions(repo, info["sha"], arch) if v["file"] == file), None)
    if not version:
        raise ValueError("That version is no longer there. Search again.")
    if version["fit"] == "big":
        raise ValueError("This version is too big for this PC's memory. Pick a smaller one.")
    names = [p["path"].split("/")[-1] for p in version["parts"]]
    if not all(re.fullmatch(r"[\w.+ -]+", n) for n in names):
        raise ValueError("This model's file names can't be used on this PC.")
    with _lock:
        items = _load()
        if any(i["repo"] == repo and i["file"] == file for i in items):
            raise ValueError("You already have this one.")
        waiting = sum(i["size"] - _done(i) for i in items if i["state"] != "ready")
        if shutil.disk_usage(config.HOME).free < version["size"] + waiting + KEEP_FREE:
            raise ValueError(f"There isn't enough free space: this needs {version['size'] / 1e9:.0f} GB, and RioFlow leaves 10 GB free for Windows.")
        mid = re.sub(r"[^\w.-]+", "-", file.split("/")[-1])
        if mid == "rio" or any(i["id"].lower() == mid.lower() for i in items):
            mid = f"{repo.split('/')[0]}-{mid}"
        if any(i["id"].lower() == mid.lower() for i in items):
            raise ValueError("You already have a model with this name.")
        most = int(details.get("context_length") or 0)
        items.append({"id": mid, "repo": repo, "sha": info["sha"], "file": file, "quant": version["quant"], "size": version["size"],
                      "parts": [{**p, "name": n} for p, n in zip(version["parts"], names)], "fit": version["fit"],
                      "most": most, "context": min(most or config.DOWNLOADED_CONTEXT, config.DOWNLOADED_CONTEXT),
                      "state": "waiting", "error": ""})
        config.save_downloads(items)
    _work()
    return {"id": mid}


def resume(mid: str):
    with _lock:
        if _find(mid)["state"] in ("paused", "error"):
            _change(mid, state="waiting", error="")
    _work()


def pause(mid: str):
    with _lock:
        if mid in _stop:
            _stop[mid].set()
        elif _find(mid)["state"] == "waiting":
            _change(mid, state="paused")


def remove(mid: str):
    """Delete the model's files. The runtime must have let go of them first (desktop/api_settings.py)."""
    pause(mid)
    for _ in range(100):                                       # the download closes its file
        if mid not in _stop:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("The download is still stopping. Try again in a moment.")
    with _lock:
        items = _load()
        if not any(i["id"] == mid for i in items):
            raise KeyError(mid)
        folder = (FOLDER / mid).resolve()
        if folder.parent != FOLDER.resolve():
            raise ValueError("That isn't a downloaded model.")
        if folder.exists():
            shutil.rmtree(folder)
        config.save_downloads([i for i in items if i["id"] != mid])


def set_context(mid: str, size: int):
    item = _find(mid)
    most = item["most"] or 1 << 20
    if isinstance(size, bool) or not isinstance(size, int) or not 4096 <= size <= most:
        raise ValueError(f"Choose a context size from 4,096 to {most:,} tokens.")
    _change(mid, context=size)


def after_restart():
    """RioFlow was closed in the middle of a download: go on with it."""
    with _lock:
        for i in _load():
            if i["state"] in ("downloading", "checking"):
                _change(i["id"], state="waiting")
    _work()


_busy = threading.Lock()


def _work():
    threading.Thread(target=_worker, daemon=True, name="model-download").start()


def _worker():
    while True:
        with _busy:                                            # one download at a time
            with _lock:
                item = next((i for i in _load() if i["state"] == "waiting"), None)
                if not item:
                    return
                stop = _stop[item["id"]] = threading.Event()
                _change(item["id"], state="downloading", error="")
            try:
                for part in item["parts"]:
                    if not _fetch(item, part, stop):
                        _change(item["id"], state="paused")
                        break
                else:
                    _change(item["id"], state="ready")
                    from desktop import notices                 # here: it needs the runtime, which needs this file
                    notices.push("done", "Model ready", f"{item['id']} is downloaded. " + ("You can start talking." if config.default_model()["model"] == item["id"] else "Pick it under the message box."))
            except (requests.RequestException, OSError) as exc:
                _change(item["id"], state="paused", error="There is no more room on the disk." if getattr(exc, "errno", 0) == 28
                        else "The connection was lost. Press Continue: what is here already is kept.")
            except (RuntimeError, ValueError) as exc:
                _change(item["id"], state="error", error=str(exc))
            finally:
                _stop.pop(item["id"], None)
                _speed.pop(item["id"], None)


TRIES = 5


def _fetch(item: dict, part: dict, stop: threading.Event) -> bool:
    """One file, continued where it stopped and checked. False when it was paused."""
    dest = FOLDER / item["id"] / part["name"]
    if dest.exists() and dest.stat().st_size == part["size"]:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    url = f"{HUB}/{item['repo']}/resolve/{item['sha']}/{quote(part['path'])}"
    failed = 0
    while (have := tmp.stat().st_size if tmp.exists() else 0) < part["size"]:
        try:
            with requests.get(url, stream=True, timeout=(15, 60), headers={"Range": f"bytes={have}-"} if have else {}) as r:
                r.raise_for_status()
                at, got, first = time.time(), 0, have == 0
                with open(tmp, "ab" if have and r.status_code == 206 else "wb") as f:
                    for block in r.iter_content(1 << 20):
                        if stop.is_set():
                            return False
                        if first and part is item["parts"][0]:
                            _check_kind(item, block)
                        first = False
                        f.write(block)
                        got += len(block)
                        if f.tell() > part["size"]:
                            raise RuntimeError("The file isn't the one that was announced. Remove it and try again.")
                        if time.time() - at > 3:
                            _speed[item["id"]], at, got = got / (time.time() - at), time.time(), 0
            failed = 0 if tmp.stat().st_size > have else failed + 1
            if failed >= TRIES:
                raise requests.ConnectionError("nothing arrives")
        except requests.HTTPError as exc:
            if exc.response.status_code < 500:
                raise RuntimeError(f"Hugging Face refused the download (error {exc.response.status_code}).") from exc
            failed = _again(failed, stop)
        except requests.RequestException:
            failed = _again(failed, stop)
        if stop.is_set():
            return False
    _change(item["id"], state="checking")
    digest = hashlib.sha256()
    with open(tmp, "rb") as f:
        while block := f.read(8 << 20):
            if stop.is_set():
                return False
            digest.update(block)
    if digest.hexdigest() != part["sha256"]:
        tmp.unlink()
        raise RuntimeError("The download arrived damaged and was thrown away. Press Continue to get it again.")
    tmp.replace(dest)
    _change(item["id"], state="downloading")
    return True


def _again(failed: int, stop: threading.Event) -> int:
    if failed + 1 >= TRIES:
        raise requests.ConnectionError("the connection was lost")
    stop.wait(3 * (failed + 1))
    return failed + 1


def _check_kind(item: dict, start: bytes):
    """The first bytes say what kind of model it is: stop before gigabytes of one that RioFlow can't run."""
    facts = header(start)
    if not facts:
        raise RuntimeError("This isn't a model file that RioFlow can use.")
    arch = facts.get("general.architecture", "")
    if not knows(arch):
        raise RuntimeError(f"RioFlow's engine can't run this kind of model yet ({arch}).")
    most = facts.get(f"{arch}.context_length")
    if isinstance(most, int) and most > 0:
        item.update(most=most, context=min(most, config.DOWNLOADED_CONTEXT))
        _change(item["id"], most=item["most"], context=item["context"])


def header(data: bytes) -> dict:
    """The plain facts at the start of a GGUF file, without its lists. {} when it isn't one."""
    kinds = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
    if data[:4] != b"GGUF":
        return {}
    facts, at = {"version": struct.unpack_from("<I", data, 4)[0]}, 24

    def text() -> str:
        nonlocal at
        size = struct.unpack_from("<Q", data, at)[0]
        if at + 8 + size > len(data):
            raise struct.error("cut off")
        at += 8 + size
        return data[at - size:at].decode("utf-8", "replace")

    def value(kind: int):
        nonlocal at
        if kind == 8:
            return text()
        if kind == 9:                                          # a list: only skipped
            of, count = struct.unpack_from("<IQ", data, at)
            at += 12
            for _ in range(count):
                value(of)
            return None
        if kind not in kinds:
            raise struct.error("unknown kind")
        got = struct.unpack_from("<" + kinds[kind], data, at)[0]
        at += struct.calcsize("<" + kinds[kind])
        return got
    try:
        for _ in range(struct.unpack_from("<Q", data, 16)[0]):
            key, kind = text(), struct.unpack_from("<I", data, at)[0]
            at += 4
            facts[key] = value(kind)
    except struct.error:
        pass
    return facts
