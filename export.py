"""Merge the trained LoRA adapter into the base model and convert it to a GGUF for llama.cpp.

Usage: python export.py [--adapter checkpoints/rio-lora] [--quant q8_0]
  -> models/rio-merged (safetensors) and models/gguf/rio-<quant>.gguf
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "models" / "Qwen3-4B-Instruct-2507"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", default=str(ROOT / "checkpoints" / "rio-lora"))
    ap.add_argument("--quant", default="q8_0", help="q8_0, bf16, or f16 (converter output types)")
    args = ap.parse_args()

    merged = ROOT / "models" / "rio-merged"
    print("merging adapter into bf16 base (CPU)...")
    model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.bfloat16, device_map="cpu", use_kernels=False)
    model = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
    model.save_pretrained(merged, safe_serialization=True)
    AutoTokenizer.from_pretrained(BASE).save_pretrained(merged)

    out = ROOT / "models" / "gguf" / f"rio-{args.quant}.gguf"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / "tools" / "llama.cpp" / "convert_hf_to_gguf.py"), str(merged),
                    "--outfile", str(out), "--outtype", args.quant], check=True)
    print(f"done -> {out}")


if __name__ == "__main__":
    main()
