"""Train Rio on Modal with a hard spending cap, then build the GGUF there too (nothing heavy runs locally).

    python -m modal run modal_train.py                 # upload data, train (time-capped), merge + GGUF, download
    python -m modal run modal_train.py --dry-run       # cost estimate only (CPU, ~1 cent)

Cost control:
  * The base model is downloaded by a cheap CPU function into a Modal Volume (cached across runs).
  * Training runs on one H100 with train.py --time-budget-min: the LR schedule ends when the budget ends,
    and the adapter is saved then. The function's own timeout is a hard kill a few minutes later.
  * Merge + GGUF conversion run on CPU (fractions of a cent).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent
BASE_REPO = "Qwen/Qwen3-4B-Instruct-2507"
GPU = "H100"
TRAIN_MINUTES = 8          # training wall-clock budget (H100 ~$4.29/h -> ~$0.57)
HARD_TIMEOUT_MIN = 12      # GPU function is killed after this: worst case ~$0.86

app = modal.App("rio-train")
vol = modal.Volume.from_name("rio-vol", create_if_missing=True)
V = "/vol"

train_image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install("torch==2.11.0", index_url="https://download.pytorch.org/whl/cu128")
    .pip_install("transformers==5.27.1", "peft==0.22.0", "accelerate", "huggingface_hub[hf_transfer]",
                 "bitsandbytes", "sentencepiece", "protobuf")
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "1"})
    .add_local_file(ROOT / "train.py", "/root/train.py")
)
gguf_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git")
    .pip_install("torch==2.11.0", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install("transformers==5.27.1", "peft==0.22.0", "accelerate", "sentencepiece", "protobuf", "numpy")
    .run_commands("git clone --depth 1 https://github.com/ggml-org/llama.cpp /llama.cpp",
                  "pip install -e /llama.cpp/gguf-py")
)


@app.function(image=train_image, volumes={V: vol}, cpu=2, memory=4096, timeout=1200)
def fetch_base():
    from huggingface_hub import snapshot_download
    dst = f"{V}/base"
    if not Path(dst, "config.json").exists():
        snapshot_download(BASE_REPO, local_dir=dst, allow_patterns=["*.json", "*.safetensors", "*.txt", "merges.txt"])
        vol.commit()
    return sorted(p.name for p in Path(dst).iterdir())


@app.function(image=train_image, volumes={V: vol}, cpu=2, memory=8192, timeout=600)
def token_stats(max_len: int = 12288):
    """Counts tokens on CPU so the GPU budget can be sanity-checked before paying for it."""
    import sys
    sys.path.insert(0, "/root")
    from transformers import AutoTokenizer
    import train
    tok = AutoTokenizer.from_pretrained(f"{V}/base")
    rows = train.load(Path(f"{V}/data/train.jsonl"), tok, max_len)
    total = sum(len(r["input_ids"]) for r in rows)
    sup = sum(sum(t != -100 for t in r["labels"]) for r in rows)
    return {"examples": len(rows), "tokens": total, "supervised": sup}


@app.function(image=train_image, gpu=GPU, volumes={V: vol}, timeout=HARD_TIMEOUT_MIN * 60)
def train_gpu(budget_min: float, max_len: int):
    vol.reload()
    cmd = ["python", "/root/train.py", "--base", f"{V}/base", "--data-dir", f"{V}/data",
           "--out", f"{V}/rio-lora", "--quant", "none", "--batch", "4", "--accum", "4",
           "--max-len", str(max_len), "--time-budget-min", str(budget_min), "--no-eval"]
    subprocess.run(cmd, check=True)
    vol.commit()


@app.function(image=gguf_image, volumes={V: vol}, cpu=4, memory=24576, timeout=1800)
def merge_and_gguf():
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    vol.reload()
    model = AutoModelForCausalLM.from_pretrained(f"{V}/base", dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(model, f"{V}/rio-lora").merge_and_unload()
    model.save_pretrained("/tmp/rio-merged", safe_serialization=True)
    AutoTokenizer.from_pretrained(f"{V}/rio-lora").save_pretrained("/tmp/rio-merged")
    subprocess.run(["python", "/llama.cpp/convert_hf_to_gguf.py", "/tmp/rio-merged", "--outtype", "q8_0",
                    "--outfile", f"{V}/rio-q8_0.gguf"], check=True)
    vol.commit()
    return Path(f"{V}/rio-q8_0.gguf").stat().st_size


@app.local_entrypoint()
def main(dry_run: bool = False, budget_min: float = TRAIN_MINUTES, max_len: int = 12288, skip_train: bool = False):
    with vol.batch_upload(force=True) as up:
        up.put_file(str(ROOT / "data" / "train.jsonl"), "/data/train.jsonl")
        up.put_file(str(ROOT / "data" / "val.jsonl"), "/data/val.jsonl")
    print("base model files:", fetch_base.remote())
    stats = token_stats.remote(max_len)
    print("dataset:", stats)
    if dry_run:
        return
    if not skip_train:
        train_gpu.remote(budget_min, max_len)
    size = merge_and_gguf.remote()
    out = ROOT / "models" / "gguf" / "rio-q8_0.gguf"
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading GGUF ({size / 2**30:.1f} GB) -> {out}")
    with open(out, "wb") as f:
        for chunk in vol.read_file("rio-q8_0.gguf"):
            f.write(chunk)
    lora = ROOT / "checkpoints" / "rio-lora"
    lora.mkdir(parents=True, exist_ok=True)
    for e in vol.listdir("rio-lora"):
        if e.type == modal.volume.FileEntryType.FILE:
            with open(lora / Path(e.path).name, "wb") as f:
                for chunk in vol.read_file(e.path):
                    f.write(chunk)
    print("done")
