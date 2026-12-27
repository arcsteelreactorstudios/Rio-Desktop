# Colab: can Qwen3.5-9B be QLoRA-trained on a T4? Loads it in 4-bit, checks the chat template on a real row,
# then times one forward+backward pass on a short and a long training conversation.
cd /content/rio
pkill -f train.py; pkill -f "pip3 install"; sleep 5
pip install -q flash-linear-attention 2>&1 | tail -2
python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("Qwen/Qwen3.5-9B", local_dir="/content/rio/base9b",
                  allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"])
PY
du -sh base9b
python -u - <<'PY'
import json, time, torch, transformers
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from peft import LoraConfig, get_peft_model
print("transformers", transformers.__version__)
try:
    import fla; print("fla", fla.__version__)
except Exception as e: print("no fla:", e)
tok = AutoTokenizer.from_pretrained("base9b")
rows = [json.loads(l) for l in open("data/train.jsonl", encoding="utf-8")]
cc = max((r for r in rows if r.get("source") == "claude_code"),
         key=lambda r: len(json.dumps(r)))
short = next(r for r in rows if any(m.get("tool_calls") for m in r["messages"]))
t = tok.apply_chat_template(short["messages"], tools=short["tools"], tokenize=False)
print("TEMPLATE SAMPLE:\n", t[-1500:])
model = AutoModelForCausalLM.from_pretrained("base9b", dtype=torch.float16, device_map="cuda:0",
    attn_implementation="sdpa", quantization_config=BitsAndBytesConfig(load_in_4bit=True,
    bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True))
print(type(model).__name__, "mem after load GB", torch.cuda.memory_allocated() / 2**30)
names = sorted({n.split(".")[-1] for n, m in model.named_modules() if isinstance(m, torch.nn.Linear)})
print("linear names:", names)
model.enable_input_require_grads()
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
tm = [n for n in ["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj",
                  "in_proj_qkv","in_proj_z","in_proj_qkvz","out_proj"] if n in names]
model = get_peft_model(model, LoraConfig(r=32, lora_alpha=64, target_modules=tm, task_type="CAUSAL_LM"))
model.print_trainable_parameters()
from torch.nn.attention import SDPBackend, sdpa_kernel
for name, r in [("short", short), ("long", cc)]:
    ids = tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=True, return_dict=True)["input_ids"]
    x = torch.tensor([ids], device="cuda:0")
    torch.cuda.reset_peak_memory_stats(); torch.cuda.synchronize(); t0 = time.time()
    with torch.autocast("cuda", dtype=torch.float16):
        out = model(input_ids=x, labels=x)
    out.loss.backward(); torch.cuda.synchronize()
    print(f"{name}: {len(ids)} tokens  loss {out.loss.item():.3f}  {time.time()-t0:.1f}s  "
          f"peak {torch.cuda.max_memory_allocated()/2**30:.1f} GB", flush=True)
    model.zero_grad(set_to_none=True)
print("TEST9B_DONE")
PY
