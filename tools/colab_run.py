"""Drives training on a Colab runtime through data/colab_worker.py (nothing heavy runs on this PC).

    python tools/colab_run.py upload            # train.py, Rio's chat template, data/train_9b.jsonl (as train.jsonl), val
    python tools/colab_run.py train
    python tools/colab_run.py sync              # leave running: copies each 15-min checkpoint to checkpoints/colab/
    # Colab took the GPU away mid-run? On a new runtime (after prep.sh):
    python tools/colab_run.py upload --resume   # also pushes the last checkpoint back
    python tools/colab_run.py train --resume
    python tools/colab_run.py export            # merge + GGUF Q4_K_M + serve Rio on the Colab tunnel
    python tools/colab_run.py upload --train train_r2.jsonl     # round 2: Rio's own verified solutions + replay
    python tools/colab_run.py train --round2                    # continues rio-lora -> rio-lora-r2
    python tools/colab_run.py export --round2
    python tools/colab_run.py status [job]
    python tools/colab_run.py basegguf ; serve base|rio   # benchmark the untouched base on :8091
    python tools/colab_run.py download [--round2]   # models/gguf/rio-9b-q4_k_m.gguf (+ the LoRA adapter), resumable

Needs RIO_WORKER (the worker's tunnel URL) and RIO_SERVER_KEY, e.g. from data/gen_server.env.
"""
import argparse
import os
import shutil
import sys
import time
from pathlib import Path

import requests

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
URL = os.environ["RIO_WORKER"].rstrip("/")
H = {"Authorization": f"Bearer {os.environ['RIO_SERVER_KEY']}"}
ADAPTER_FILES = ("adapter_config.json", "adapter_model.safetensors", "tokenizer.json", "tokenizer_config.json",
                 "chat_template.jinja")


def put(local: Path, remote: str):
    with open(local, "rb") as f:
        r = requests.put(f"{URL}/f/{remote}", data=f, headers=H, timeout=600)
    r.raise_for_status()
    print(f"uploaded {local.name} -> {remote} ({local.stat().st_size / 2**20:.1f} MB)")


def run(job: str, script: Path, env: dict | None = None):
    body = "".join(f"export {k}={v}\n" for k, v in (env or {}).items()) + script.read_text(encoding="utf-8")
    r = requests.post(f"{URL}/run/{job}", data=body.encode(), headers=H, timeout=60)
    print(r.status_code, r.text)


def status(job: str | None, n: int = 15):
    print(requests.get(f"{URL}/jobs", headers=H, timeout=60).text)
    if job:
        print(requests.get(f"{URL}/log/{job}", params={"n": n}, headers=H, timeout=60).text)


def download(remote: str, local: Path):
    local.parent.mkdir(parents=True, exist_ok=True)
    part = local.with_name(local.name + ".part")
    for attempt in range(20):
        have = part.stat().st_size if part.exists() else 0
        try:
            with requests.get(f"{URL}/f/{remote}", headers={**H, "Range": f"bytes={have}-"}, stream=True,
                              timeout=120) as r:
                if r.status_code == 404:
                    sys.exit(f"{remote}: not on the runtime")
                r.raise_for_status()
                if have and r.status_code != 206:      # server ignored the range: start over
                    have = 0
                total = have + int(r.headers["Content-Length"])
                with open(part, "ab" if have else "wb") as f:
                    t0, got = time.time(), 0
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        got += len(chunk)
                        if got % (256 << 20) < (1 << 20):
                            print(f"  {remote}: {(have + got) / 2**30:.2f}/{total / 2**30:.2f} GB "
                                  f"({got / 2**20 / max(1e-6, time.time() - t0):.0f} MB/s)", flush=True)
            if part.stat().st_size == total:
                part.replace(local)
                print(f"downloaded {remote} -> {local}")
                return
        except (requests.RequestException, OSError) as e:
            print(f"  retry {attempt + 1}: {e}")
            time.sleep(5)
    sys.exit(f"{remote}: download failed")


def fetch_adapter(out: str):
    for f in ADAPTER_FILES:
        try:
            download(f"{out}/{f}", ROOT / "checkpoints" / out / f)
        except SystemExit as e:                       # e.g. no chat_template.jinja: the tokenizer config has it
            print(e)


def sync(out: str, every_min: float = 5):
    """Copies each new full checkpoint (listed in <out>/latest.txt) to checkpoints/colab/<out>/ until the training
    job ends, then fetches the final adapter. Light work for this PC: a ~0.5 GB download every 15 minutes."""
    local, last, fails = ROOT / "checkpoints" / "colab" / out, None, 0
    while True:
        try:
            r = requests.get(f"{URL}/f/{out}/latest.txt", headers=H, timeout=60)
            if r.ok and r.text != last:
                for f in r.text.split():
                    download(f"{out}/{f}", local / f)
                (local / "latest.txt").write_text(r.text)        # written only once the whole checkpoint is here
                last = r.text
                keep = r.text.split("/", 1)[0]
                for d in local.glob("checkpoint-*"):
                    if d.name != keep:
                        shutil.rmtree(d)
                print(f"{time.strftime('%H:%M')} synced {keep}", flush=True)
            cache = ROOT / "checkpoints" / "colab" / "triton_cache.tgz"
            if not cache.exists() and requests.get(f"{URL}/f/triton_cache.tgz", headers={**H, "Range": "bytes=0-0"},
                                                   timeout=60).ok:
                download("triton_cache.tgz", cache)          # tuned kernels, saved by train.sh after ~25 min
            if requests.get(f"{URL}/jobs", headers=H, timeout=60).json().get("train") != "running":
                fetch_adapter(out)
                print("training job finished; final adapter in", ROOT / "checkpoints" / out)
                return
            fails = 0
        except (requests.RequestException, ValueError, SystemExit) as e:
            fails += 1
            print(f"{time.strftime('%H:%M')} runtime unreachable ({e}); {fails}/6", flush=True)
            if fails >= 6:
                sys.exit(f"runtime gone; the last complete checkpoint is in {local} (upload --resume on a new one)")
        time.sleep(every_min * 60)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "upload", "train", "sync", "export", "status", "download", "basegguf", "serve"])
    ap.add_argument("job", nargs="?")
    ap.add_argument("--round2", action="store_true", help="self-improvement round: continue from round 1")
    ap.add_argument("--resume", action="store_true", help="continue a run from the checkpoint synced to this PC")
    ap.add_argument("--train", default="train_9b.jsonl", help="file in data/ uploaded as the training set")
    a = ap.parse_args()
    out = "rio-lora-r2" if a.round2 else "rio-lora"
    if a.cmd == "prep":                       # libraries + the 9B download on a fresh runtime
        run("prep", ROOT / "data" / "colab" / "prep.sh")
    elif a.cmd == "upload":
        put(ROOT / "train.py", "train.py")
        put(ROOT / "data" / "rio_template_qwen35.jinja", "rio_template_qwen35.jinja")
        put(ROOT / "data" / a.train, "data/train.jsonl")
        put(ROOT / "data" / "val.jsonl", "data/val.jsonl")
        if a.round2:
            for f in ADAPTER_FILES:
                put(ROOT / "checkpoints" / "rio-lora" / f, f"rio-lora/{f}")
        if a.resume:
            local = ROOT / "checkpoints" / "colab" / out
            files = (local / "latest.txt").read_text().split()
            for f in files:
                put(local / f, f"{out}/{f}")
            if (cache := ROOT / "checkpoints" / "colab" / "triton_cache.tgz").exists():
                put(cache, "triton_cache.tgz")
    elif a.cmd == "train":
        env = {"OUT": out}
        if a.round2:
            env["EXTRA"] = '"--init-adapter rio-lora --lr 5e-5"'
        if a.resume:
            env["RESUME"] = 1
        run("train", ROOT / "data" / "colab" / "train.sh", env)
    elif a.cmd == "sync":
        sync(out)
    elif a.cmd == "export":
        run("export", ROOT / "data" / "colab" / "export.sh", {"LORA": out})
    elif a.cmd == "basegguf":                 # untouched Qwen3.5-9B GGUF, for the benchmark
        run("basegguf", ROOT / "data" / "colab" / "base_gguf.sh")
    elif a.cmd == "serve":                    # serve rio (default) or base on :8091
        run("serve", ROOT / "data" / "colab" / "serve.sh",
            {"MODEL": "base-9b-q4_k_m.gguf" if a.job == "base" else "rio-9b-q4_k_m.gguf"})
    elif a.cmd == "status":
        status(a.job, 40)
    elif a.cmd == "download":
        fetch_adapter(out)
        download("rio-9b-q4_k_m.gguf", ROOT / "models" / "gguf" / "rio-9b-q4_k_m.gguf")


if __name__ == "__main__":
    main()
