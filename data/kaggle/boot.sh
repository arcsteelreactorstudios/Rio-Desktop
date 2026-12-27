#!/bin/bash
# Kaggle notebook (GPU T4 x2, internet on): starts Rio's job worker (port 8092) and two Cloudflare quick tunnels
# (worker, and port 8091 for a llama-server later). The Colab scripts expect /content, so it points there.
set -e
mkdir -p /tmp/content/rio
[ -e /content ] || ln -s /tmp/content /content
cd /content
# a fresh random key for this runtime (kept across re-runs); copy the printed line into data/gen_server.env
[ -f key ] || python3 -c "import secrets; print(secrets.token_hex(20))" > key
K=$(cat key)
B=b13544
if [ ! -x llama/llama-server ]; then
  mkdir -p llama
  for f in llama-$B-bin-ubuntu-cuda-12.8-x64.tar.gz cudart-llama-$B-bin-ubuntu-cuda-12.8-x64.tar.gz; do
    wget -q https://github.com/ggml-org/llama.cpp/releases/download/$B/$f && tar xzf $f -C llama --strip-components=1 && rm $f
  done
fi
[ -x cloudflared ] || { wget -q -O cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64; chmod +x cloudflared; }
pkill -f colab_worker.py || true; pkill -f cloudflared || true
echo "$WORKER_B64" | base64 -d > colab_worker.py
RIO_SERVER_KEY="$K" setsid nohup python3 colab_worker.py 8092 > worker.log 2>&1 &
setsid nohup ./cloudflared tunnel --url http://127.0.0.1:8092 > tunnel_worker.log 2>&1 &
setsid nohup ./cloudflared tunnel --url http://127.0.0.1:8091 > tunnel_gen.log 2>&1 &
url() { until grep -qo 'https://[a-z0-9-]*\.trycloudflare\.com' "$1"; do sleep 2; done; grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$1" | head -1; }
echo "RIO_SERVER_KEY=$K"
echo "RIO_WORKER=$(url tunnel_worker.log)"
echo "RIO_GEN_SERVER=$(url tunnel_gen.log)"
nvidia-smi --query-gpu=name,memory.total --format=csv
df -h / /tmp /kaggle/working 2>/dev/null
free -g | head -2
# Kaggle shows a %%bash cell's output only once it ends, so this cell ends here; the worker and tunnels keep
# running (setsid). Keep the session open with a second cell: data/kaggle/keepalive.txt
