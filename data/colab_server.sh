#!/bin/bash
# Runs on Google Colab (T4). Serves the base model with llama.cpp (CUDA) behind a key, via a Cloudflare quick tunnel.
set -e
cd /content
B=b13544
if [ ! -x llama/llama-server ]; then
  mkdir -p llama
  for f in llama-$B-bin-ubuntu-cuda-12.8-x64.tar.gz cudart-llama-$B-bin-ubuntu-cuda-12.8-x64.tar.gz; do
    wget -q https://github.com/ggml-org/llama.cpp/releases/download/$B/$f && tar xzf $f -C llama --strip-components=1 && rm $f
  done
fi
[ -f base.gguf ] || wget -q -O base.gguf https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q8_0.gguf
[ -x cloudflared ] || { wget -q -O cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64; chmod +x cloudflared; }
pkill -f llama-server || true; pkill -f cloudflared || true
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
nohup ./llama/llama-server -m base.gguf -ngl 99 -c 98304 -np 8 -fa on --cache-type-k q8_0 --cache-type-v q8_0 \
  --host 127.0.0.1 --port 8091 --api-key y79uBvUh70Bvx76gR4Ldhkjhg4O3kO1E > server.log 2>&1 &
until curl -s localhost:8091/health | grep -q ok; do sleep 3; tail -n 1 server.log; done
nohup ./cloudflared tunnel --url http://127.0.0.1:8091 > tunnel.log 2>&1 &
until grep -qo 'https://[a-z0-9-]*\.trycloudflare\.com' tunnel.log; do sleep 2; done
echo "RIO_TUNNEL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunnel.log | head -1)"
nvidia-smi --query-gpu=name,memory.used --format=csv
while true; do sleep 300; echo "alive $(date +%H:%M) slots-busy=$(curl -s -H 'Authorization: Bearer y79uBvUh70Bvx76gR4Ldhkjhg4O3kO1E' localhost:8091/slots | grep -o '"is_processing":true' | wc -l)"; done
