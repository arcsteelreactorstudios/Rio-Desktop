# Kaggle/Colab: serve one GGUF on :8091 (the RIO_GEN_SERVER tunnel). MODEL=rio-9b-q4_k_m.gguf or base-9b-q4_k_m.gguf
set -e
cd /content/rio
MODEL=${MODEL:-rio-9b-q4_k_m.gguf}
pkill -f llama-server || true
sleep 2
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
nohup /content/llama/llama-server -m "$MODEL" --jinja -ngl 99 -c 65536 -np 4 -fa on \
  --cache-type-k q8_0 --cache-type-v q8_0 --chat-template-kwargs '{"enable_thinking":false}' \
  --alias rio --host 127.0.0.1 --port 8091 --api-key "$RIO_SERVER_KEY" > /content/server.log 2>&1 &
until curl -s localhost:8091/health | grep -q ok; do sleep 3; done
echo "SERVING $MODEL"
