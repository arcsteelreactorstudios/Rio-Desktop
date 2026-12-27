# Kaggle (T4 x2): everything for the Rio-vs-base benchmark on a fresh runtime, in one job.
# Before posting it, upload prep.sh, base_gguf.sh and bench_bundle.tgz (agent/, eval/*.py, the test sets, the
# tokenizer): data/colab/start_bench.py does that and starts it.
# Downloads the published Rio GGUF (checked against its sha256), builds the base GGUF with the same quantization,
# then serves Rio on GPU 0 and the base on GPU 1 and runs both benchmarks at the same time.
set -e
cd /content/rio
wget -q -O rio-9b-q4_k_m.gguf https://huggingface.co/howlow3/Rio-9B-GGUF/resolve/main/rio-9b-q4_k_m.gguf &
RIO_DL=$!
bash prep.sh
bash base_gguf.sh
wait $RIO_DL
echo "905fa77e1a14e494c3629cf6583326a6a5186462325ea30c309f8d6a0926996d  rio-9b-q4_k_m.gguf" | sha256sum -c
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
pkill -f llama-server || true
sleep 2
serve() {   # gpu model port   (8 slots of 16K tokens)
  CUDA_VISIBLE_DEVICES=$1 nohup /content/llama/llama-server -m "$2" --jinja -ngl 99 -c 131072 -np 8 -fa on \
    --cache-type-k q8_0 --cache-type-v q8_0 --chat-template-kwargs '{"enable_thinking":false}' \
    --alias rio --host 127.0.0.1 --port "$3" --api-key "$RIO_SERVER_KEY" > "/content/server_$3.log" 2>&1 &
}
serve 0 rio-9b-q4_k_m.gguf 8091
serve 1 base-9b-q4_k_m.gguf 8093
for p in 8091 8093; do until curl -s "localhost:$p/health" | grep -q ok; do sleep 3; done; done
nvidia-smi --query-gpu=index,memory.used --format=csv
echo BOTH_SERVING

# The questions run here too, so no tunnel or home PC sits between them and the models. One copy of the code per
# model: run_python writes into its workspace folder.
pip install -q ddgs beautifulsoup4 pandas pyarrow tzdata requests
bench() {   # label port
  rm -rf "eval_$1" && mkdir "eval_$1" && tar xzf bench_bundle.tgz -C "eval_$1" && cd "eval_$1" && mkdir -p workspace
  python eval/run_eval.py  --server "http://127.0.0.1:$2" --label "$1" | tail -1
  python eval/humaneval.py --server "http://127.0.0.1:$2" --label "$1" --workers 8
  python eval/bench.py     --server "http://127.0.0.1:$2" --label "$1" --workers 8
  echo "BENCH_DONE $1"
}
(bench rio 8091) & (bench base 8093) &
wait
echo ALL_DONE
