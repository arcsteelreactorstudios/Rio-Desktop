# Colab T4: QLoRA-train Rio on Qwen3.5-9B. A full checkpoint is saved every 15 min (tools/colab_run.py sync copies it
# to the PC), so a run cut off by Colab's GPU limit continues on a new runtime with RESUME=1.
cd /content/rio
pkill -f llama-server || true
# Kaggle has two T4s: train on the first (single-GPU, as tested); the second stays free for serving.
export CUDA_VISIBLE_DEVICES=${TRAIN_GPU:-0}
sleep 5
nvidia-smi --query-gpu=name,memory.used --format=csv
# once the first steps have autotuned the kernels, keep them so a new runtime can skip that
( sleep 1500; tar czf triton_cache.tgz -C ~ .triton .cache/fla 2>/dev/null; echo "kernel cache saved" ) &
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python -u train.py --base base9b --chat-template rio_template_qwen35.jinja \
  --data-dir data --out ${OUT:-rio-lora} --quant 4bit --batch 1 --accum 16 --max-len 8500 \
  --save-every-min 15 --no-eval ${RESUME:+--resume} ${EXTRA}
echo TRAIN_EXIT=$?
