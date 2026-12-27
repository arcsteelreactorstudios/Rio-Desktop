# Kaggle: HumanEval problems 0-47 again for Rio and the base. A 35 GB download overloaded the machine for ~4 minutes
# while they ran (about 25 problems in), and slow code runs count as failures. The new results replace the old ones for
# all 48 problems, better or worse.
set -e
cd /content/rio
cat > rehe.py <<'PY'
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, ".")
from eval.humaneval import Agent, ROOT, pd, solve
label, port, N = sys.argv[1], sys.argv[2], 48
path = Path(f"eval/humaneval_{label}.json")
d = json.loads(path.read_text())
Path(f"eval/humaneval_{label}_first_pass.json").write_text(json.dumps(d))
df = pd.read_parquet(ROOT / "data/raw/humaneval/openai_humaneval/test-00000-of-00001.parquet")
agent = Agent(server=f"http://127.0.0.1:{port}", temperature=0.0)
with ThreadPoolExecutor(8) as pool:
    new = list(pool.map(lambda r: solve(agent, r), [r for _, r in df.head(N).iterrows()]))
old = d["results"][:N]
assert [r["task"] for r in old] == [r["task"] for r in new]
d["results"][:N] = new
d["passed"] = sum(r["pass"] for r in d["results"])
d["tested"] = sum(r["used_tools"] > 0 for r in d["results"])
path.write_text(json.dumps(d, indent=1, ensure_ascii=False))
print(f"{label}: first {N}: {sum(r['pass'] for r in old)} -> {sum(r['pass'] for r in new)}; "
      f"HumanEval pass@1 {d['passed']}/{d['total']}", flush=True)
PY
# The base finished long before Rio, so its GPU also runs Rio's bench.py tasks (same GGUF, same server flags).
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
gpu0() { while pgrep -f "humaneval.py --server http://127.0.0.1:8091" > /dev/null; do sleep 5; done
  [ -f eval_rio/eval/humaneval_rio.json ] || { echo "Error: no Rio HumanEval result"; return 1; }
  (cd eval_rio && python ../rehe.py rio 8091); }
gpu1() { (cd eval_base && python ../rehe.py base 8093) || return 1
  pkill -f -- "--port 8093"; sleep 5
  CUDA_VISIBLE_DEVICES=1 nohup /content/llama/llama-server -m rio-9b-q4_k_m.gguf --jinja -ngl 99 -c 131072 -np 8 -fa on \
    --cache-type-k q8_0 --cache-type-v q8_0 --chat-template-kwargs '{"enable_thinking":false}' \
    --alias rio --host 127.0.0.1 --port 8095 --api-key "$RIO_SERVER_KEY" > /content/server_8095.log 2>&1 &
  for i in $(seq 60); do curl -s localhost:8095/health | grep -q ok && break; sleep 3; done
  (cd eval_rio && python eval/bench.py --server http://127.0.0.1:8095 --label rio --workers 8); }
gpu0 & A=$!
gpu1 & B=$!
ok=1; wait $A || ok=0; wait $B || ok=0
[ $ok = 1 ] && echo REHE_DONE || { echo "Error: a part failed"; exit 1; }
