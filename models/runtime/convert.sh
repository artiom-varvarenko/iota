#!/usr/bin/env bash
# Turn the downloaded distil labs LoRA adapters into GGUF LoRA files for llama.cpp.
#
# Path taken: the adapter is converted on its own (convert_lora_to_gguf.py) and applied at load time on top
# of a ready-made base GGUF (8-bit; Q6_K for the 4B). This needs only the base model's config.json, not its full weights,
# which matters on a slow network (2 GB base GGUF instead of 4.5 GB of safetensors plus a torch merge).
# The documented alternative (merge.py, convert_hf_to_gguf.py, llama-quantize) gives one merged file;
# see models/README.md.
#
# Usage: models/runtime/convert.sh [RUNTIME_DIR]     (run fetch.sh first)
# Needs: uv (it creates a Python 3.12 venv with a CPU-only torch inside RUNTIME_DIR).
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
LLAMA_TAG="${LLAMA_TAG:-b12842}"
cd "$RUNTIME"
SRC="dl/llama-src/llama.cpp-$LLAMA_TAG"

if [ ! -x convert-venv/bin/python ]; then
  uv venv -p 3.12 convert-venv
fi
uv pip install -p convert-venv/bin/python \
  --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple \
  --index-strategy unsafe-best-match \
  "torch>=2.11,<3" "transformers==4.57.6" "numpy>=2.2" "sentencepiece>=0.1.98,<0.3.0" \
  "protobuf>=4.21.0,<5.0.0" safetensors "./$SRC/gguf-py"

mkdir -p gguf
# The app's two models first (tuned 4B sentences, tuned 0.8B answer buttons), then the older sentence models.
for pair in "initials-expand-4b:Qwen3.5-4B" "quick-replies-0.8b:Qwen3.5-0.8B" \
            "initials-expand-2b:Qwen3.5-2B" "initials-expand-0.8b:Qwen3.5-0.8B"; do
  name="${pair%%:*}" base="${pair#*:}"
  adapter="models/$name/model-adapter"
  [ -f "$adapter/adapter_model.safetensors" ] || { echo "skip $name: adapter not downloaded" >&2; continue; }
  convert-venv/bin/python "$SRC/convert_lora_to_gguf.py" --base "base/$base" --outtype f16 \
    --outfile "gguf/$name-lora-f16.gguf" "$adapter"
done
ls -l gguf
