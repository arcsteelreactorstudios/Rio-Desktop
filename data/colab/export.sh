# Colab: merge Rio's LoRA into Qwen3.5-9B one safetensors shard at a time (the full 16-bit model does not fit in
# the T4's 15 GB or Colab's 12 GB of RAM), convert to GGUF, quantize to Q4_K_M (fits an 8 GB GPU), and serve it.
set -e
cd /content/rio
LORA=${LORA:-rio-lora}
rm -rf merged && mkdir merged
python - "$LORA" <<'PY'
import json, shutil, sys, torch
from pathlib import Path
from safetensors.torch import load_file, save_file
base, lora, out = Path("base9b"), Path(sys.argv[1]), Path("merged")
cfg = json.loads((lora / "adapter_config.json").read_text())
scale = cfg["lora_alpha"] / cfg["r"]
ad = load_file(lora / "adapter_model.safetensors")
# peft (text-only Qwen3_5ForCausalLM): base_model.model.model.layers.N.X.lora_A.weight
# checkpoint (Qwen3_5ForConditionalGeneration):      model.language_model.layers.N.X.weight
pairs = {}
for k in ad:
    if ".lora_A." in k:
        name = k.replace("base_model.model.model.", "model.language_model.").replace(".lora_A.weight", ".weight")
        pairs[name] = (ad[k], ad[k.replace(".lora_A.", ".lora_B.")])
done = 0
for shard in sorted(base.glob("*.safetensors")):
    t = load_file(shard)
    for name in t.keys() & pairs.keys():
        A, B = pairs[name]
        w = t[name].float()
        w += scale * (B.float() @ A.float())
        t[name] = w.to(torch.bfloat16)
        done += 1
    save_file(t, out / shard.name, metadata={"format": "pt"})
    del t
assert done == len(pairs), f"merged {done} of {len(pairs)} LoRA pairs"
print(f"merged {done} LoRA pairs (scale {scale})")
for f in base.iterdir():
    if f.is_file() and not f.name.endswith(".safetensors"):      # (skips the hub's .cache folder)
        shutil.copy(f, out / f.name)
rio = Path("rio_template_qwen35.jinja").read_text()                    # Rio's template goes into the GGUF
(out / "chat_template.jinja").write_text(rio)
tc = json.loads((out / "tokenizer_config.json").read_text())
tc["chat_template"] = rio
(out / "tokenizer_config.json").write_text(json.dumps(tc, ensure_ascii=False, indent=2))
PY
python llama.cpp/convert_hf_to_gguf.py merged --outtype bf16 --outfile rio-bf16.gguf
rm -rf merged
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
/content/llama/llama-quantize rio-bf16.gguf rio-9b-q4_k_m.gguf Q4_K_M
rm -f rio-bf16.gguf
ls -la rio-9b-q4_k_m.gguf
[ -n "$NOSERVE" ] && exit 0      # dry run while the GPU is still training
pkill -f llama-server || true
nohup /content/llama/llama-server -m rio-9b-q4_k_m.gguf --jinja -ngl 99 -c 65536 -np 4 -fa on \
  --cache-type-k q8_0 --cache-type-v q8_0 --chat-template-kwargs '{"enable_thinking":false}' \
  --alias rio --host 127.0.0.1 --port 8091 --api-key "$RIO_SERVER_KEY" > /content/server.log 2>&1 &
until curl -s localhost:8091/health | grep -q ok; do sleep 3; done
echo RIO_SERVING
