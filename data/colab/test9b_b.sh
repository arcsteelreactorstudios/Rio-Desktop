# Second timing pass (fla kernels already autotuned and cached): short row twice, then a long Claude Code row.
cd /content/rio
python -u - <<'PY'
import json, time, torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from peft import LoraConfig, get_peft_model
import torch.nn.functional as F
tok = AutoTokenizer.from_pretrained("base9b"); tok.chat_template = open("rio_template_qwen35.jinja").read()
rows = [json.loads(l) for l in open("data/train.jsonl", encoding="utf-8")]
short = next(r for r in rows if "messages" in r and any(m.get("tool_calls") for m in r["messages"]))
cc = [json.loads(l) for l in open("data/cc_train.jsonl", encoding="utf-8")]
lens = sorted(((len(tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=False)), i) for i, r in enumerate(cc)))
med, big = cc[lens[len(lens) // 2][1]], cc[lens[-1][1]]
model = AutoModelForCausalLM.from_pretrained("base9b", dtype=torch.float16, device_map="cuda:0",
    attn_implementation="sdpa", quantization_config=BitsAndBytesConfig(load_in_4bit=True,
    bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True))
model.enable_input_require_grads()
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
tm = ["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj","in_proj_qkv","in_proj_z","out_proj"]
model = get_peft_model(model, LoraConfig(r=32, lora_alpha=64, target_modules=tm, task_type="CAUSAL_LM"))
print("loaded", torch.cuda.memory_allocated() / 2**30, flush=True)
for name, r in [("short", short), ("short", short), ("median cc", med), ("longest cc", big)]:
    ids = tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=True, return_dict=True)["input_ids"]
    x = torch.tensor([ids], device="cuda:0")
    K = min(1500, len(ids) - 1)
    torch.cuda.reset_peak_memory_stats(); torch.cuda.synchronize(); t0 = time.time()
    with torch.autocast("cuda", dtype=torch.float16):
        out = model(input_ids=x, logits_to_keep=K + 1)
        loss = F.cross_entropy(out.logits[0, :-1].float(), x[0, -K:])
    loss.backward(); torch.cuda.synchronize()
    print(f"{name}: {len(ids)} tokens  loss {loss.item():.3f}  {time.time()-t0:.1f}s  "
          f"peak {torch.cuda.max_memory_allocated()/2**30:.1f} GB", flush=True)
    model.zero_grad(set_to_none=True); del out, loss; torch.cuda.empty_cache()
print("TEST9B_DONE")
PY
