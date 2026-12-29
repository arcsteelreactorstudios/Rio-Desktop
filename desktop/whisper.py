"""What is said in a video that the user teaches an automation with, written down by OpenAI's Whisper large-v3 (Apache-2.0),
its most exact model. It runs on the processor with sherpa-onnx, in the language that is spoken; no sound leaves this PC.

"full" has the weights as OpenAI published them; "small" has them rounded to 8 bits, for a PC with little memory.
"""
from __future__ import annotations

import threading
from pathlib import Path

from desktop import config
from desktop.local_models import Files, Kept

DIR = config.HOME / "whisper"
SOURCES = {"large-v3": "https://huggingface.co/csukuangfj/sherpa-onnx-whisper-large-v3/resolve/2a6507094dd6020d939d78e3f1834a1d06267fca/"}
_TOKENS = {"large-v3/large-v3-tokens.txt": (816730, "b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126")}
SIZES = {
    "full": {
        "large-v3/large-v3-encoder.onnx": (762135, "a55051fb0570a1a1c1d05b57988b949bf029fee2bd218245250720353076b756"),
        "large-v3/large-v3-encoder.weights": (2967470080, "23ed0376b33fd0e2b9de5043ca2830ce5cdb0219ef18f79ced25987fe38e1cb4"),
        "large-v3/large-v3-decoder.onnx": (2835288, "fc6e718cd7863e5d7330fb581347cb397dee756a0ed2063990f37ca20a4ad666"),
        "large-v3/large-v3-decoder.weights": (3206492160, "b66bdf300b57c68ef7b31b2e4038fcd1377a105928af1ef621afd4dce7aa6b49"), **_TOKENS},
    "small": {
        "large-v3/large-v3-encoder.int8.onnx": (766671985, "d531cf17248acc43e8c09b472a0877055e770877857a5332fc1304b36534ec85"),
        "large-v3/large-v3-decoder.int8.onnx": (1008265203, "ebc6bfd88e162a46cb3edee8a7e727e1dcbc65cabecb19e2573695e4d495e1af"), **_TOKENS},
}
RATE = 16000                                                 # what the page sends: 16-bit mono
THREADS = 8
LONGEST_PART, LEAST_PART = 29, 18                            # seconds Whisper gets at once: it knows 30
SILENT = 0.002                                               # below this loudness Whisper invents words

_files = {size: Files(DIR, SOURCES, lambda size=size: SIZES[size]) for size in SIZES}


def _size() -> str:
    """The better of the two that is here, or ""."""
    return next((size for size, files in _files.items() if files.ready()), "")


def ready() -> bool:
    return bool(_size())


def status() -> dict:
    return {"ready": ready(), "using": _size(), "sizes": {size: files.status() for size, files in _files.items()}}


def arriving() -> dict | None:
    """How far the download is that runs now."""
    return next((s for s in (f.status() for f in _files.values()) if s["done"] is not None and not s["ready"]), None)


def download(size: str):
    if size not in _files:
        raise ValueError("size must be full or small")
    if arriving():
        raise RuntimeError("It is being downloaded already")
    _files[size].download()


def _load():
    import sherpa_onnx
    folder, end = DIR / "large-v3", ".onnx" if _size() == "full" else ".int8.onnx"
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(folder / f"large-v3-encoder{end}"), decoder=str(folder / f"large-v3-decoder{end}"), tokens=str(folder / "large-v3-tokens.txt"),
        language="", num_threads=THREADS)                    # no language: it finds out itself


WHISPER = Kept(_load, lambda: ready(), "Whisper isn't downloaded yet")


def parts(sound) -> list[tuple[int, int]]:
    """Where to cut a recording (floats) so that no word is cut in two: at the quietest moment of the last seconds that still fit."""
    import numpy as np
    out, at, tenth = [], 0, RATE // 10
    while at < len(sound):
        end = at + LONGEST_PART * RATE
        if end < len(sound):
            late = sound[at + LEAST_PART * RATE:end]
            loud = np.square(late[:len(late) // tenth * tenth]).reshape(-1, tenth).mean(axis=1)
            end = at + LEAST_PART * RATE + (int(np.convolve(loud, np.ones(3), "valid").argmin()) + 1) * tenth + tenth // 2
        out.append((at, min(end, len(sound))))
        at = end
    return out


def write_down(pcm: Path, cancel: threading.Event, progress=lambda done, total, said: None, said=(), done: int = 0) -> list[dict]:
    """[{"at": seconds, "to": seconds, "text"}] for a file of 16 kHz, 16-bit mono sound. said, done: what an earlier try already
    wrote down, and how many parts that were."""
    import numpy as np
    sound = np.fromfile(pcm, dtype="<i2").astype(np.float32) / 32768
    said, cuts = list(said), parts(sound)
    with WHISPER as whisper:
        for i, (start, end) in list(enumerate(cuts))[done:]:
            if cancel.is_set():
                break
            progress(i, len(cuts), said)
            piece = sound[start:end]
            if len(piece) < RATE // 5 or float(np.sqrt(np.square(piece).mean())) < SILENT:
                continue
            stream = whisper.create_stream()
            stream.accept_waveform(RATE, piece)
            whisper.decode_stream(stream)
            if text := stream.result.text.strip():
                said.append({"at": round(start / RATE, 1), "to": round(end / RATE, 1), "text": text})
    return said
