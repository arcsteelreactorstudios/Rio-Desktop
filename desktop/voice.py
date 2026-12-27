"""Voice mode: RioFlow hears the user and answers out loud. Both models run on this PC's processor, never on the graphics
card, and no sound leaves the PC (the phone sends its sound to the PC).

Speaking: Supertonic 3 by Supertone Inc. (OpenRAIL-M; the steps in _Speaker follow its MIT example code).
Hearing: NVIDIA Parakeet TDT 0.6B v2 (CC-BY-4.0, English), run with sherpa-onnx.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import threading
import time
import unicodedata
import wave

import requests

from desktop import config, identity

DIR = config.HOME / "voice"
SOURCES = {
    "supertonic-3": "https://huggingface.co/supertone-oss-archive/supertonic-3/resolve/aafc6e32416a594460b32413efc49d7fe4ce6d46/",
    "parakeet-v2": "https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8/resolve/c71fb9dd741f3f98f5149db796c59affd29341f3/",
}
FILES = {                                                    # path: (size, sha256)
    "supertonic-3/LICENSE": (15007, "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
    "supertonic-3/onnx/duration_predictor.onnx": (3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    "supertonic-3/onnx/text_encoder.onnx": (36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    "supertonic-3/onnx/tts.json": (8253, "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
    "supertonic-3/onnx/unicode_indexer.json": (277676, "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
    "supertonic-3/onnx/vector_estimator.onnx": (256534781, "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    "supertonic-3/onnx/vocoder.onnx": (101424195, "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    "supertonic-3/voice_styles/F1.json": (292046, "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
    "supertonic-3/voice_styles/F2.json": (292423, "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
    "supertonic-3/voice_styles/F3.json": (290794, "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
    "supertonic-3/voice_styles/F4.json": (291808, "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
    "supertonic-3/voice_styles/F5.json": (291479, "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
    "supertonic-3/voice_styles/M1.json": (291748, "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
    "supertonic-3/voice_styles/M2.json": (292055, "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50"),
    "supertonic-3/voice_styles/M3.json": (290198, "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
    "supertonic-3/voice_styles/M4.json": (291522, "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303"),
    "supertonic-3/voice_styles/M5.json": (291469, "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"),
    "parakeet-v2/decoder.int8.onnx": (7257753, "4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41"),
    "parakeet-v2/encoder.int8.onnx": (652282309, "928beda4b0aeebed5f577a60d7047a798228073fc3d32782ed3e7526f5760353"),
    "parakeet-v2/joiner.int8.onnx": (1739080, "77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428"),
    "parakeet-v2/tokens.txt": (9384, "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d"),
}
VOICES = {"F": "Female", "M": "Male"}
NAMES = {f"{g}{n}": f"{label} {n}" for g, label in VOICES.items() for n in range(1, 6)}
STEPS, SPEED, THREADS = 8, 1.05, 4
RATE_IN = 16000                                              # what the page records: 16-bit mono
LONGEST = 65 * RATE_IN * 2                                   # bytes of one spoken message
KEEP = 600                                                   # seconds without use after which the models leave memory

_get = threading.Lock()
_progress: dict = {}                                         # {"done": bytes} while downloading, {"error": text} after a failure


# ===================================================================== the files
def ready() -> bool:
    return all((DIR / f).is_file() and (DIR / f).stat().st_size == size for f, (size, _) in FILES.items())


def status() -> dict:
    total = sum(size for size, _ in FILES.values())
    return {"ready": ready(), "size": total, "done": _progress.get("done"), "error": _progress.get("error", ""), "voices": NAMES}


def download():
    """Get what is missing, in the background."""
    if ready() or not _get.acquire(blocking=False):
        return
    _progress.clear()
    _progress["done"] = 0
    threading.Thread(target=_download, daemon=True).start()


def _download():
    try:
        for name, (size, sha) in FILES.items():
            dest = DIR / name
            if not (dest.is_file() and dest.stat().st_size == size):
                if shutil.disk_usage(config.HOME).free < size + 1e9:
                    raise RuntimeError("There isn't enough free space on this PC")
                folder, _, rest = name.partition("/")
                dest.parent.mkdir(parents=True, exist_ok=True)
                part, digest, start = dest.with_name(dest.name + ".part"), hashlib.sha256(), _progress["done"]
                with requests.get(SOURCES[folder] + rest, stream=True, timeout=60) as r, open(part, "wb") as f:
                    r.raise_for_status()
                    for block in r.iter_content(1 << 20):
                        f.write(block)
                        digest.update(block)
                        _progress["done"] += len(block)
                if digest.hexdigest() != sha:
                    part.unlink()
                    raise RuntimeError("A voice file arrived damaged. Try again")
                part.replace(dest)
                _progress["done"] = start
            _progress["done"] += size
        _progress.clear()
    except (OSError, RuntimeError) as exc:                   # requests' errors are OSErrors
        _progress.clear()
        _progress["error"] = str(exc) if isinstance(exc, RuntimeError) else "The download stopped. Check the internet connection"
    finally:
        _get.release()


# ===================================================================== the models, in memory only while they are used
class _Speaker:
    def __init__(self):
        import onnxruntime as ort
        folder = DIR / "supertonic-3" / "onnx"
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = THREADS
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")          # leave the processor to the model between steps
        self.net = {n: ort.InferenceSession(str(folder / f"{n}.onnx"), opts, providers=["CPUExecutionProvider"])
                    for n in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")}
        cfg = json.loads((folder / "tts.json").read_text(encoding="utf-8"))
        self.rate = cfg["ae"]["sample_rate"]
        self.chunk = cfg["ae"]["base_chunk_size"] * cfg["ttl"]["chunk_compress_factor"]
        self.depth = cfg["ttl"]["latent_dim"] * cfg["ttl"]["chunk_compress_factor"]
        self.index = json.loads((folder / "unicode_indexer.json").read_text(encoding="utf-8"))
        self.styles = {}

    def style(self, voice: str) -> list:
        if voice not in self.styles:
            import numpy as np
            data = json.loads((DIR / "supertonic-3" / "voice_styles" / f"{voice}.json").read_text(encoding="utf-8"))
            self.styles[voice] = [np.array(data[k]["data"], dtype=np.float32).reshape(1, *data[k]["dims"][1:]) for k in ("style_ttl", "style_dp")]
        return self.styles[voice]

    def __call__(self, text: str, voice: str):
        import numpy as np
        ttl, dp = self.style(voice)
        ids = np.array([[self.index[ord(c)] if ord(c) < len(self.index) else -1 for c in text]], dtype=np.int64)
        mask = np.ones((1, 1, ids.shape[1]), dtype=np.float32)
        seconds = self.net["duration_predictor"].run(None, {"text_ids": ids, "style_dp": dp, "text_mask": mask})[0] / SPEED
        words = self.net["text_encoder"].run(None, {"text_ids": ids, "style_ttl": ttl, "text_mask": mask})[0]
        samples = int(seconds[0] * self.rate)
        length = max(1, -(-samples // self.chunk))
        x = np.random.randn(1, self.depth, length).astype(np.float32)
        for step in range(STEPS):
            x = self.net["vector_estimator"].run(None, {
                "noisy_latent": x, "text_emb": words, "style_ttl": ttl, "text_mask": mask, "latent_mask": np.ones((1, 1, length), dtype=np.float32),
                "current_step": np.array([step], dtype=np.float32), "total_step": np.array([STEPS], dtype=np.float32)})[0]
        return self.net["vocoder"].run(None, {"latent": x})[0][0][:samples]


def _hearer():
    import sherpa_onnx
    d = DIR / "parakeet-v2"
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        **{k: str(d / f"{k}.int8.onnx") for k in ("encoder", "decoder", "joiner")}, tokens=str(d / "tokens.txt"),
        num_threads=THREADS, model_type="nemo_transducer")


class _Kept:
    """A model that is loaded at its first use and leaves memory when nobody used it for a while. One user at a time."""
    def __init__(self, make):
        self.make, self.lock, self.model, self.used = make, threading.Lock(), None, 0.0

    def __enter__(self):
        self.lock.acquire()
        try:
            if self.model is None:
                if not ready():
                    raise RuntimeError("Voice mode's files aren't downloaded yet")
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


SPEAKER, HEARER = _Kept(_Speaker), _Kept(_hearer)


def warm_up():
    """Load both now, so that the first words don't wait for it."""
    for kept in (SPEAKER, HEARER):
        with kept:
            pass


# ===================================================================== speaking and hearing
_PLAIN = str.maketrans({"–": "-", "‑": "-", "—": "-", "_": " ", "“": '"', "”": '"', "‘": "'", "’": "'", "´": "'", "`": " ", "[": " ", "]": " ",
                        "|": " ", "/": " ", "#": " ", "*": " ", "→": " ", "←": " ", "<": " ", ">": " ", "~": " ", "\\": " ", "…": "...",
                        "@": " at ", "&": " and ", "=": " equals ", "©": "", "♥": "", "♡": "", "☆": ""})


def _spoken(text: str) -> str:
    """The text as the voice reads it: no symbols or emoji, an end mark, and the marks that say its language."""
    lang = "en" if sum(ord(c) > 0x24F and c.isalpha() for c in text) == 0 else "na"
    text = re.sub(r"[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d]+", " ", text.translate(_PLAIN))
    text = unicodedata.normalize("NFKD", text).replace("e.g.", "for example").replace("i.e.", "that is")
    text = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", text)).strip()
    if not re.search(r"\w", text):
        return ""
    return f"<{lang}>{text if text[-1] in '.!?;:,)' else text + '.'}</{lang}>"


def speak(text: str, voice: str = "") -> bytes:
    """A piece of a reply as a WAV file; nothing when there is nothing to say in it."""
    voice = voice or config.load()["voice"]
    if voice not in NAMES:
        raise ValueError("There is no such voice")
    if len(text) > 600:
        raise ValueError("That is too long to say in one piece")
    text = _spoken(text)
    if not text:
        return b""
    import numpy as np
    with SPEAKER as speaker:
        sound, rate = speaker(text, voice), speaker.rate
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def hear(pcm: bytes) -> str:
    """What was said in a 16 kHz, 16-bit mono recording."""
    if len(pcm) % 2 or not 3200 <= len(pcm) <= LONGEST:
        raise ValueError("The recording must be between 0.1 and 65 seconds of 16 kHz sound")
    import numpy as np
    sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    with HEARER as hearer:
        stream = hearer.create_stream()
        stream.accept_waveform(RATE_IN, sound)
        hearer.decode_stream(stream)
        text = stream.result.text.strip()
    if identity.get("ai_name") != "Ryo":
        text = re.sub(r"\bRyo\b", "Rio", text)               # how it spells the name
    return text if re.search(r"\w", text) else ""
