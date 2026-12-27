"""Uploads what bench_setup.sh needs to the Kaggle worker and starts it as job "bench" (needs data/gen_server.env)."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from colab_run import put, run  # noqa: E402

C = ROOT / "data" / "colab"
files = [(C / f, f) for f in ("prep.sh", "base_gguf.sh", "bench_bundle.tgz")]
with ThreadPoolExecutor(5) as pool:
    list(pool.map(lambda a: put(*a), files))
run("bench", C / "bench_setup.sh")
