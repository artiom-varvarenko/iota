#!/usr/bin/env bash
# Download everything needed to run the tuned models on a laptop with no internet afterwards:
# a pre-built llama.cpp (CPU, x86-64 Linux), its source (for the conversion scripts), the base model
# GGUFs, the base model configs, and the tuned LoRA adapters from distil labs.
#
# Every download resumes where it stopped, so run this again after a network drop.
#
# Usage: models/runtime/fetch.sh [RUNTIME_DIR]
#   RUNTIME_DIR defaults to $ONELETTER_RUNTIME or ./runtime. Keep it outside the git repo.
# Needs: curl, tar, and the distil CLI signed in (distil auth login) for the adapters.
# Set SKIP_ADAPTERS=1 to fetch only the public files.
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
LLAMA_TAG="${LLAMA_TAG:-b12842}"
SENTENCE_2B="${SENTENCE_2B:-de517c36-06ba-41d7-bb58-e3912cd9edb9}"
SENTENCE_08B="${SENTENCE_08B:-c43b0bc2-e1ae-4c6b-99e2-1f222dffed58}"
HF="https://huggingface.co"

mkdir -p "$RUNTIME"/{dl,base/Qwen3.5-2B,base/Qwen3.5-0.8B,models,logs}
cd "$RUNTIME"

get() { # url out: resumable, retries through network drops
  local url="$1" out="$2" i
  for i in $(seq 1 100); do
    if curl -fL -C - --retry 5 --retry-all-errors --retry-delay 3 --speed-limit 1000 --speed-time 60 \
        -o "$out" "$url"; then
      return 0
    fi
    echo "retry $i: $out" >&2
    sleep 5
  done
  return 1
}

# llama.cpp: pre-built CPU binaries and the matching source tree.
get "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_TAG/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz" \
  "dl/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz"
get "https://github.com/ggml-org/llama.cpp/archive/refs/tags/$LLAMA_TAG.tar.gz" "dl/llama-$LLAMA_TAG-src.tar.gz"
mkdir -p dl/llama-bin dl/llama-src
tar -xzf "dl/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz" -C dl/llama-bin
tar -xzf "dl/llama-$LLAMA_TAG-src.tar.gz" -C dl/llama-src

# Base model configs and tokenizers (small; convert_lora_to_gguf.py reads them).
for f in config.json tokenizer.json tokenizer_config.json vocab.json merges.txt chat_template.jinja; do
  get "$HF/Qwen/Qwen3.5-2B/resolve/main/$f" "base/Qwen3.5-2B/$f"
  get "$HF/Qwen/Qwen3.5-0.8B/resolve/main/$f" "base/Qwen3.5-0.8B/$f"
done

# Tuned adapters (about 175 MB for the 2B). The distil CLI does not resume, so it is retried whole.
if [ "${SKIP_ADAPTERS:-0}" != "1" ]; then
  for pair in "initials-expand-2b:$SENTENCE_2B" "initials-expand-0.8b:$SENTENCE_08B"; do
    name="${pair%%:*}" id="${pair#*:}"
    mkdir -p "models/$name"
    until [ -f "models/$name/model-adapter/adapter_model.safetensors" ]; do
      if distil slm download --destination "models/$name" "$id" && tar -xf "models/$name/model.tar" -C "models/$name"; then
        break
      fi
      echo "retrying adapter $name" >&2
      sleep 10
    done
  done
fi

# Base model weights as GGUF (8-bit). The LoRA adapter is applied on top at load time.
get "$HF/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q8_0.gguf" base/Qwen3.5-2B-Q8_0.gguf
get "$HF/ggml-org/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q8_0.gguf" base/Qwen3.5-0.8B-Q8_0.gguf

echo "fetch done: $RUNTIME"
