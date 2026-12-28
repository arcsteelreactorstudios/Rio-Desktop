"""Models that run on this PC's processor (voice mode, Whisper): getting their files, and keeping them in memory only while
they are used."""
from __future__ import annotations

import hashlib
import shutil
import threading
import time
from pathlib import Path

import requests

from desktop import config

KEEP = 600                                                   # seconds without use after which a model leaves memory


class Files:
    """files(): {"source/path": (size, sha256)}, kept under folder. sources: {source: the address its paths are added to}."""
    def __init__(self, folder: Path, sources: dict[str, str], files):
        self.folder, self.sources, self.files = folder, sources, files
        self._get, self._progress = threading.Lock(), {}     # {"done": bytes} while downloading, {"error": text} after a failure

    def ready(self) -> bool:
        return all((self.folder / f).is_file() and (self.folder / f).stat().st_size == size for f, (size, _) in self.files().items())

    def status(self) -> dict:
        total = sum(size for size, _ in self.files().values())
        return {"ready": self.ready(), "size": total, "done": self._progress.get("done"), "error": self._progress.get("error", "")}

    def download(self):
        """Get what is missing, in the background."""
        if self.ready() or not self._get.acquire(blocking=False):
            return
        self._progress.clear()
        self._progress["done"] = 0
        threading.Thread(target=self._download, args=(dict(self.files()),), daemon=True).start()

    def _download(self, files: dict):
        progress = self._progress
        try:
            for name, (size, sha) in files.items():
                dest = self.folder / name
                if not (dest.is_file() and dest.stat().st_size == size):
                    if shutil.disk_usage(config.HOME).free < size + 1e9:
                        raise RuntimeError("There isn't enough free space on this PC")
                    source, _, rest = name.partition("/")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    part, digest, start = dest.with_name(dest.name + ".part"), hashlib.sha256(), progress["done"]
                    with requests.get(self.sources[source] + rest, stream=True, timeout=60) as r, open(part, "wb") as f:
                        r.raise_for_status()
                        for block in r.iter_content(1 << 20):
                            f.write(block)
                            digest.update(block)
                            progress["done"] += len(block)
                    if digest.hexdigest() != sha:
                        part.unlink()
                        raise RuntimeError("A file arrived damaged. Try again")
                    part.replace(dest)
                    progress["done"] = start
                progress["done"] += size
            progress.clear()
        except (OSError, RuntimeError) as exc:               # requests' errors are OSErrors
            progress.clear()
            progress["error"] = str(exc) if isinstance(exc, RuntimeError) else "The download stopped. Check the internet connection"
        finally:
            self._get.release()


class Kept:
    """A model that is loaded at its first use and leaves memory when nobody used it for a while. One user at a time."""
    def __init__(self, make, ready, missing: str):
        self.make, self.ready, self.missing = make, ready, missing
        self.lock, self.model, self.used = threading.Lock(), None, 0.0

    def __enter__(self):
        self.lock.acquire()
        try:
            if self.model is None:
                if not self.ready():
                    raise RuntimeError(self.missing)
                self.model = self.make()
                threading.Thread(target=self._let_go, daemon=True).start()
            return self.model
        except BaseException:
            self.lock.release()
            raise

    def __exit__(self, *_):
        self.used = time.monotonic()
        self.lock.release()

    def _let_go(self):
        while True:
            time.sleep(KEEP / 10)
            with self.lock:
                if time.monotonic() - self.used > KEEP:
                    self.model = None
                    return
