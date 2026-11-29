#!/usr/bin/env bash
# Download everything needed to run the tuned models on a laptop with no internet afterwards:
# pre-built llama.cpp (CPU and Vulkan builds, x86-64 Linux), its source (for the conversion scripts), the
# base model GGUFs, the base model configs, and the tuned LoRA adapters from distil labs. That covers the
# two models the app uses (the tuned 4B sentence model and the tuned 0.8B answer-buttons model) and the
# older tuned 2B and 0.8B sentence models.
#
# Every download resumes where it stopped, so run this again after a network drop. The one exception is
# the llama.cpp source archive (40 MB): GitHub cannot resume it, so it is downloaded whole again.
# Every file comes from a fixed release or revision and is checked by SHA-256 before it is used.
#
# Usage: models/runtime/fetch.sh [RUNTIME_DIR]
#   RUNTIME_DIR defaults to $ONELETTER_RUNTIME or ./runtime. Keep it outside the git repo.
# Needs: curl, tar, and the distil CLI signed in (distil auth login) for the adapters. The adapters are not
# public: `distil slm download` serves them to a signed-in account only. Everything else is public.
# Set SKIP_ADAPTERS=1 to fetch only the public files.
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
LLAMA_TAG="${LLAMA_TAG:-b12842}"
SENTENCE_2B="${SENTENCE_2B:-de517c36-06ba-41d7-bb58-e3912cd9edb9}"
SENTENCE_08B="${SENTENCE_08B:-c43b0bc2-e1ae-4c6b-99e2-1f222dffed58}"
SENTENCE_4B="${SENTENCE_4B:-6c3bc265-bcce-4a2b-8a2d-05ba49f9de49}"   # the app's sentence model
BUTTONS_08B="${BUTTONS_08B:-fae7eb3c-3846-40b2-8643-3ab4e49533c5}"   # the app's answer-buttons model
HF="https://huggingface.co"
# Hugging Face revisions (commit hashes) of the six model repos.
QWEN_2B_REV=15852e8c16360a2fea060d615a32b45270f8a8fc
QWEN_08B_REV=2fc06364715b967f1860aea9cf38778875588b17
QWEN_4B_REV=851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a
UNSLOTH_4B_GGUF_REV=e87f176479d0855a907a41277aca2f8ee7a09523
UNSLOTH_2B_GGUF_REV=f6d5376be1edb4d416d56da11e5397a961aca8ae
GGML_08B_GGUF_REV=1c0b5292de5ccd62235595d1557c0d70d46c3d9d
# SHA-256 of the files that are run or loaded. A different LLAMA_TAG needs both llama hashes set as well.
if [ "$LLAMA_TAG" = b12842 ]; then
  LLAMA_BIN_SHA256="${LLAMA_BIN_SHA256:-4d20f3725f1bf8e1953e631ddeb3ee6bf4794f1d8be93caab416fc12e1e25cc1}"
  LLAMA_SRC_SHA256="${LLAMA_SRC_SHA256:-b589466058c47460783212ce384bddab9452c59360e6635dbb1561c5383ab006}"
  LLAMA_VULKAN_SHA256="${LLAMA_VULKAN_SHA256:-6aad14319defa177d2da9cbd83bd2e4e65076a67441fe287467aea7017cf1f29}"
fi
if [ -z "${LLAMA_BIN_SHA256:-}" ] || [ -z "${LLAMA_SRC_SHA256:-}" ] || [ -z "${LLAMA_VULKAN_SHA256:-}" ]; then
  echo "LLAMA_TAG=$LLAMA_TAG: set LLAMA_BIN_SHA256, LLAMA_SRC_SHA256 and LLAMA_VULKAN_SHA256 to the SHA-256" \
    "of its three archives" >&2
  exit 1
fi
QWEN_2B_GGUF_SHA256="${QWEN_2B_GGUF_SHA256:-1b04acba824817554f4ce23639bc8495ff70453b8fcb047900c731521021f2c1}"
QWEN_08B_GGUF_SHA256="${QWEN_08B_GGUF_SHA256:-49738991d8d1441056f9048043a518bf61ff8c83bb51eed9b621358f7797da30}"
QWEN_4B_GGUF_SHA256="${QWEN_4B_GGUF_SHA256:-fdedd781c9ce676ab66b018ca247ff78e8a33c98098a822c1e2d5075e7718f66}"

mkdir -p "$RUNTIME"/{dl,base/Qwen3.5-2B,base/Qwen3.5-0.8B,base/Qwen3.5-4B,models,logs}
cd "$RUNTIME"

get() { # url out: resumable, retries through network drops
  local url="$1" out="$2" i rc
  for i in $(seq 1 100); do
    rc=0
    curl -fL -C - --retry 5 --retry-all-errors --retry-delay 3 --speed-limit 1000 --speed-time 60 \
      -o "$out" "$url" || rc=$?
    [ "$rc" -eq 0 ] && return 0
    if [ "$rc" -eq 33 ]; then # the server cannot resume: start this file again from the beginning
      echo "cannot resume, downloading again: $out" >&2
      rm -f "$out"
      continue
    fi
    echo "retry $i: $out" >&2
    sleep 5
  done
  return 1
}

get_whole() { # url out: for a server that cannot resume; kept once it is a complete archive
  local url="$1" out="$2" i
  if [ -s "$out" ] && tar -tzf "$out" >/dev/null 2>&1; then
    return 0
  fi
  for i in $(seq 1 100); do
    if curl -fL --retry 5 --retry-all-errors --retry-delay 3 --speed-limit 1000 --speed-time 60 \
        -o "$out.part" "$url"; then
      mv "$out.part" "$out"
      return 0
    fi
    echo "retry $i: $out" >&2
    sleep 5
  done
  return 1
}

check() { # sha256 file: stop before a file is run or loaded if it is not the expected one
  if ! echo "$1  $2" | sha256sum -c --quiet - >/dev/null 2>&1; then
    echo "checksum mismatch: $2 is not the expected file; delete it and run this again" >&2
    return 1
  fi
}

# llama.cpp: pre-built CPU binaries and the matching source tree.
get "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_TAG/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz" \
  "dl/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz"
get_whole "https://github.com/ggml-org/llama.cpp/archive/refs/tags/$LLAMA_TAG.tar.gz" "dl/llama-$LLAMA_TAG-src.tar.gz"
check "$LLAMA_BIN_SHA256" "dl/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz"
check "$LLAMA_SRC_SHA256" "dl/llama-$LLAMA_TAG-src.tar.gz"
mkdir -p dl/llama-bin dl/llama-src
tar -xzf "dl/llama-$LLAMA_TAG-bin-ubuntu-x64.tar.gz" -C dl/llama-bin
tar -xzf "dl/llama-$LLAMA_TAG-src.tar.gz" -C dl/llama-src
# The Vulkan build (serve_gpu.sh): the same release, built for graphics cards with a Vulkan driver.
get "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_TAG/llama-$LLAMA_TAG-bin-ubuntu-vulkan-x64.tar.gz" \
  "dl/llama-$LLAMA_TAG-bin-ubuntu-vulkan-x64.tar.gz"
check "$LLAMA_VULKAN_SHA256" "dl/llama-$LLAMA_TAG-bin-ubuntu-vulkan-x64.tar.gz"
mkdir -p dl/vulkan
tar -xzf "dl/llama-$LLAMA_TAG-bin-ubuntu-vulkan-x64.tar.gz" -C dl/vulkan

# Base model configs and tokenizers (small; convert_lora_to_gguf.py reads them).
for f in config.json tokenizer.json tokenizer_config.json vocab.json merges.txt chat_template.jinja; do
  get "$HF/Qwen/Qwen3.5-2B/resolve/$QWEN_2B_REV/$f" "base/Qwen3.5-2B/$f"
  get "$HF/Qwen/Qwen3.5-0.8B/resolve/$QWEN_08B_REV/$f" "base/Qwen3.5-0.8B/$f"
  get "$HF/Qwen/Qwen3.5-4B/resolve/$QWEN_4B_REV/$f" "base/Qwen3.5-4B/$f"
done

# Tuned adapters (about 175 MB for the 2B, 340 MB for the 4B). The distil CLI does not resume, so it is
# retried whole. The folder names are the ones convert.sh and serve_gpu.sh expect.
if [ "${SKIP_ADAPTERS:-0}" != "1" ]; then
  for pair in "initials-expand-4b:$SENTENCE_4B" "quick-replies-0.8b:$BUTTONS_08B" \
              "initials-expand-2b:$SENTENCE_2B" "initials-expand-0.8b:$SENTENCE_08B"; do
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
get "$HF/unsloth/Qwen3.5-2B-GGUF/resolve/$UNSLOTH_2B_GGUF_REV/Qwen3.5-2B-Q8_0.gguf" base/Qwen3.5-2B-Q8_0.gguf
get "$HF/ggml-org/Qwen3.5-0.8B-GGUF/resolve/$GGML_08B_GGUF_REV/Qwen3.5-0.8B-Q8_0.gguf" base/Qwen3.5-0.8B-Q8_0.gguf
# The 4B base as Q6_K (3.5 GB), so that it fits on an 8 GB card beside the 0.8B answer-buttons model.
get "$HF/unsloth/Qwen3.5-4B-GGUF/resolve/$UNSLOTH_4B_GGUF_REV/Qwen3.5-4B-Q6_K.gguf" base/Qwen3.5-4B-Q6_K.gguf
check "$QWEN_2B_GGUF_SHA256" base/Qwen3.5-2B-Q8_0.gguf
check "$QWEN_08B_GGUF_SHA256" base/Qwen3.5-0.8B-Q8_0.gguf
check "$QWEN_4B_GGUF_SHA256" base/Qwen3.5-4B-Q6_K.gguf

echo "fetch done: $RUNTIME"
