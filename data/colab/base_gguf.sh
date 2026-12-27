# Kaggle/Colab: the untouched Qwen3.5-9B as a Q4_K_M GGUF (same quantization as Rio), for the Rio-vs-base benchmark.
set -e
cd /content/rio
export LD_LIBRARY_PATH=/content/llama:$LD_LIBRARY_PATH
[ -f base-9b-q4_k_m.gguf ] || {
  python llama.cpp/convert_hf_to_gguf.py base9b --outtype bf16 --outfile base-bf16.gguf
  /content/llama/llama-quantize base-bf16.gguf base-9b-q4_k_m.gguf Q4_K_M
  rm -f base-bf16.gguf
}
ls -la base-9b-q4_k_m.gguf
echo BASE_GGUF_READY
