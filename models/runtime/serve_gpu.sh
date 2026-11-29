#!/usr/bin/env bash
# Serve a tuned model on the graphics card with llama.cpp's official Vulkan build (llama-server), on
# 127.0.0.1 with an OpenAI-compatible API. Same idea as serve.sh (base GGUF + the distil labs LoRA applied at
# load time, the adapter's own chat template, thinking off), but every layer is offloaded to one GPU.
#
# Usage: models/runtime/serve_gpu.sh [RUNTIME_DIR] [4b|2b|buttons]
#   4b       tuned Qwen3.5-4B sentence model     PORT 8083, alias initials-expand, 8 slots, ctx 8192
#   2b       tuned Qwen3.5-2B sentence model     PORT 8084, alias initials-expand, 8 slots, ctx 8192
#   buttons  tuned Qwen3.5-0.8B answer buttons   PORT 8082, alias quick-replies,   2 slots, ctx 4096
# Environment: PORT, PARALLEL, CTX, THREADS (4), DEVICE (Vulkan1), LLAMA_TAG (b12842), LOG_LEVEL (3),
#   NO_LORA=1 serves the untouched base model (no adapter), for the untouched baseline; give it another PORT.
# List the devices with: RUNTIME_DIR/dl/vulkan/llama-$LLAMA_TAG/llama-server --list-devices
# (on the laptop used here Vulkan0 is the integrated Radeon 780M and Vulkan1 the Radeon RX 7700S).
#
# Expected layout in RUNTIME_DIR (fetch.sh downloads and unpacks it, convert.sh writes the gguf/ files):
#   dl/vulkan/llama-b12842/llama-server
#   base/Qwen3.5-4B-Q6_K.gguf, base/Qwen3.5-2B-Q8_0.gguf, base/Qwen3.5-0.8B-Q8_0.gguf
#   gguf/initials-expand-4b-lora-f16.gguf, gguf/initials-expand-2b-lora-f16.gguf,
#   gguf/quick-replies-0.8b-lora-f16.gguf
#   models/<name>/model-adapter/chat_template.jinja
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
ROLE="${2:-4b}"
LLAMA_TAG="${LLAMA_TAG:-b12842}"
cd "$RUNTIME"

case "$ROLE" in
  4b)      base=base/Qwen3.5-4B-Q6_K.gguf;   name=initials-expand-4b; alias=initials-expand
           port=8083; parallel=8; ctx=8192 ;;
  2b)      base=base/Qwen3.5-2B-Q8_0.gguf;   name=initials-expand-2b; alias=initials-expand
           port=8084; parallel=8; ctx=8192 ;;
  buttons) base=base/Qwen3.5-0.8B-Q8_0.gguf; name=quick-replies-0.8b; alias=quick-replies
           port=8082; parallel=2; ctx=4096 ;;
  *) echo "role must be 4b, 2b or buttons" >&2; exit 2 ;;
esac
lora="gguf/$name-lora-f16.gguf"
template="models/$name/model-adapter/chat_template.jinja"   # the template it was trained with
extra=()
[ -f "$template" ] && extra+=(--chat-template-file "$template")
if [ "${NO_LORA:-0}" != "1" ]; then
  extra+=(--lora "$lora")
fi

exec "dl/vulkan/llama-$LLAMA_TAG/llama-server" \
  -m "$base" \
  --host 127.0.0.1 --port "${PORT:-$port}" --alias "$alias" \
  --jinja --chat-template-kwargs '{"enable_thinking": false}' \
  --parallel "${PARALLEL:-$parallel}" --ctx-size "${CTX:-$ctx}" --threads "${THREADS:-4}" \
  --device "${DEVICE:-Vulkan1}" --n-gpu-layers 999 -lv "${LOG_LEVEL:-3}" \
  "${extra[@]}"
