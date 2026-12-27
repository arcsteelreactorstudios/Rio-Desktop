# Kaggle (T4 x2): the same benchmark for Qwen4-35B-A3B (unsloth UD-Q4_K_M, already in qwen4/), in its own chat format,
# thinking off like Rio and the base. Waits for the Rio-vs-base jobs (bench, then rehe) to end, then uses both GPUs.
set -e
cd /content/rio
until grep -q "^REHE_DONE" rehe.log && [ -f qwen4/Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf ] && ! pgrep -x wget > /dev/null; do sleep 10; done
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
pkill -x llama-server || true
sleep 5
nohup /content/llama/llama-server -m qwen4/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf --jinja -c 131072 -np 8 \
  --alias rio --host 127.0.0.1 --port 8094 --api-key "$RIO_SERVER_KEY" > /content/server_8094.log 2>&1 &
SRV=$!
until curl -s localhost:8094/health | grep -q ok; do kill -0 $SRV || { tail -20 /content/server_8094.log; exit 1; }; sleep 3; done
nvidia-smi --query-gpu=index,memory.used --format=csv
echo QWEN4_SERVING
rm -rf eval_qwen4 && mkdir eval_qwen4 && tar xzf bench_bundle.tgz -C eval_qwen4
cp agent_new.py eval_qwen4/agent/agent.py
cd eval_qwen4 && mkdir -p workspace
export RIO_CHAT_TEMPLATE=/content/rio/qwen4_template.jinja
python eval/run_eval.py  --server http://127.0.0.1:8094 --label qwen4 | tail -1
python eval/humaneval.py --server http://127.0.0.1:8094 --label qwen4 --workers 8
python eval/bench.py     --server http://127.0.0.1:8094 --label qwen4 --workers 8
echo QWEN4_DONE
