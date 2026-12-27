# Colab: install training deps, fetch Qwen3.5-9B and llama.cpp's GGUF converter. Safe to re-run on a fresh runtime.
set -e
cd /content/rio
pip install -q transformers==5.27.1 peft==0.22.0 bitsandbytes accelerate sentencepiece protobuf flash-linear-attention
python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("Qwen/Qwen3.5-9B", local_dir="/content/rio/base9b",
                  allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"])
PY
[ -d llama.cpp ] || git clone -q --depth 1 --branch b13544 https://github.com/ggml-org/llama.cpp
pip install -q ./llama.cpp/gguf-py
# Triton/fla kernel autotuning takes ~15 min on the first step; a cache saved from an earlier runtime skips it.
[ -f triton_cache.tgz ] && tar xzf triton_cache.tgz -C ~ && echo "restored kernel cache"
python -c "import torch, transformers, peft, fla; print('torch', torch.__version__, 'transformers', transformers.__version__, 'peft', peft.__version__, 'fla', fla.__version__)"
du -sh base9b
echo PREP_DONE
