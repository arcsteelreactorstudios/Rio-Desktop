cd /content/rio
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python -u - <<'PY'
import json, time, torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from peft import LoraConfig, get_peft_model
import torch.nn.functional as F
G = lambda: f"{torch.cuda.max_memory_allocated()/2**30:.2f}"
model = AutoModelForCausalLM.from_pretrained("base9b", dtype=torch.float16, device_map="cuda:0",
    attn_implementation="sdpa", quantization_config=BitsAndBytesConfig(load_in_4bit=True,
    bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16, bnb_4bit_use_double_quant=True))
for n, p in model.named_parameters():
    if p.numel() > 2e8 or p.dtype == torch.float32: print("param", n, tuple(p.shape), p.dtype)
model.enable_input_require_grads()
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
tm = ["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj","in_proj_qkv","in_proj_z","out_proj"]
model = get_peft_model(model, LoraConfig(r=32, lora_alpha=64, target_modules=tm, task_type="CAUSAL_LM"))
model.train(); print("loaded", torch.cuda.memory_allocated()/2**30, flush=True)
for L in (512, 2048, 4096, 8192, 12288):
    x = torch.randint(0, 200000, (1, L), device="cuda:0")
    torch.cuda.reset_peak_memory_stats(); base = torch.cuda.memory_allocated()/2**30; t0 = time.time()
    out = model(input_ids=x, logits_to_keep=257)
    f = G()
    loss = F.cross_entropy(out.logits[0, :-1].float(), x[0, -256:])
    loss.backward(); torch.cuda.synchronize()
    print(f"L={L}: base {base:.2f}  fwd peak {f}  bwd peak {G()}  {time.time()-t0:.1f}s", flush=True)
    model.zero_grad(set_to_none=True); del out, loss; torch.cuda.empty_cache()
print("TEST_C_DONE")
PY
