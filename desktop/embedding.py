"""Texts as numbers, so that a question finds the passage that answers it even when it uses other words. The model is
bge-small-en-v1.5 by BAAI (MIT licence); it runs on the processor, never on the graphics card, and no text leaves this PC."""
from __future__ import annotations

import unicodedata

from desktop import config
from desktop.local_models import Files, Kept

DIR = config.HOME / "embedding"
SOURCES = {"bge-small-en": "https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/"}
FILES = {
    "bge-small-en/vocab.txt": (231508, "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"),
    "bge-small-en/onnx/model.onnx": (133093490, "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"),
}
QUESTION = "Represent this sentence for searching relevant passages: "         # what the model was trained to see before a question
MOST, AT_ONCE, THREADS = 512, 8, 4             # word pieces of one text, texts at once
SIZE = 384                                     # numbers of one text

_files = Files(DIR, SOURCES, lambda: FILES)
ready, status, download = _files.ready, _files.status, _files.download


class WordPieces:
    """BERT's way of cutting text (lower case, no accents), with the model's own list of pieces."""
    def __init__(self, vocab: list[str]):
        self.ids = {piece: i for i, piece in enumerate(vocab)}

    def words(self, text: str) -> list[str]:
        out, word = [], ""
        for c in unicodedata.normalize("NFD", text.lower()):
            kind = unicodedata.category(c)
            if kind == "Mn" or c in "\0\ufffd" or kind[0] == "C" and c not in "\t\n\r":
                continue
            alone = kind[0] == "P" or c in "$+<=>^`|~" or 0x4E00 <= ord(c) <= 0x9FFF or 0x3400 <= ord(c) <= 0x4DBF or 0xF900 <= ord(c) <= 0xFAFF
            if (alone or c.isspace()) and word:
                out.append(word)
                word = ""
            if alone:
                out.append(c)
            elif not c.isspace():
                word += c
        return [*out, word] if word else out

    def __call__(self, text: str) -> list[int]:
        out = [self.ids["[CLS]"]]
        for word in self.words(text[:MOST * 12]):
            at, pieces = 0, []
            while at < len(word) and len(word) <= 100:
                end = next((e for e in range(len(word), at, -1) if ("##" if at else "") + word[at:e] in self.ids), 0)
                if not end:
                    pieces = []
                    break
                pieces.append(self.ids[("##" if at else "") + word[at:end]])
                at = end
            out += pieces or [self.ids["[UNK]"]]
            if len(out) >= MOST - 1:
                break
        return [*out[:MOST - 1], self.ids["[SEP]"]]


class _Model:
    def __init__(self):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = THREADS
        folder = DIR / "bge-small-en"
        self.cut = WordPieces((folder / "vocab.txt").read_text(encoding="utf-8").splitlines())
        self.net = ort.InferenceSession(str(folder / "onnx" / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.takes = {i.name for i in self.net.get_inputs()}

    def __call__(self, texts: list[str]):
        import numpy as np
        ids = [self.cut(t) for t in texts]
        grid = np.zeros((len(ids), max(map(len, ids))), dtype=np.int64)
        for row, x in zip(grid, ids):
            row[:len(x)] = x
        feed = {"input_ids": grid, "attention_mask": (np.arange(grid.shape[1]) < np.array([[len(x)] for x in ids])).astype(np.int64), "token_type_ids": np.zeros_like(grid)}
        first = self.net.run(None, {k: v for k, v in feed.items() if k in self.takes})[0][:, 0]
        return (first / np.linalg.norm(first, axis=1, keepdims=True)).astype(np.float32)


MODEL = Kept(_Model, lambda: ready(), "The search model isn't downloaded yet")


def embed(texts: list[str], question: bool = False):
    """One row of SIZE numbers for each text; the closer two texts are in meaning, the bigger the product of their rows."""
    import numpy as np
    texts = [QUESTION + t if question else t for t in texts]
    order, out = sorted(range(len(texts)), key=lambda i: len(texts[i])), np.zeros((len(texts), SIZE), dtype=np.float32)
    for i in range(0, len(order), AT_ONCE):    # alike lengths together: less to fill up
        with MODEL as model:                   # for each few, so that a question from a chat gets its turn in between
            out[order[i:i + AT_ONCE]] = model([texts[j] for j in order[i:i + AT_ONCE]])
    return out
