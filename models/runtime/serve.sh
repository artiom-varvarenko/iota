#!/usr/bin/env bash
# Serve the tuned sentence model on 127.0.0.1 with an OpenAI-compatible API (llama.cpp's llama-server).
# Each request may carry a GBNF "grammar"; thinking is off; 8 parallel slots with a small context.
#
# Usage: models/runtime/serve.sh [RUNTIME_DIR] [2b|0.8b]
#   PORT (default 8081), PARALLEL (8), CTX (total context, 8192 = 1024 per slot), THREADS (8)
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
SIZE="${2:-2b}"
LLAMA_TAG="${LLAMA_TAG:-b12842}"
cd "$RUNTIME"

case "$SIZE" in
  2b)   base=base/Qwen3.5-2B-Q8_0.gguf;   lora=gguf/initials-expand-2b-lora-f16.gguf ;;
  0.8b) base=base/Qwen3.5-0.8B-Q8_0.gguf; lora=gguf/initials-expand-0.8b-lora-f16.gguf ;;
  *) echo "size must be 2b or 0.8b" >&2; exit 2 ;;
esac
template="models/initials-expand-$SIZE/model-adapter/chat_template.jinja"   # the template it was trained with
extra=()
[ -f "$template" ] && extra+=(--chat-template-file "$template")

exec "dl/llama-bin/llama-$LLAMA_TAG/llama-server" \
  -m "$base" --lora "$lora" \
  --host 127.0.0.1 --port "${PORT:-8081}" --alias initials-expand \
  --jinja --chat-template-kwargs '{"enable_thinking": false}' \
  --parallel "${PARALLEL:-8}" --ctx-size "${CTX:-8192}" --threads "${THREADS:-8}" \
  "${extra[@]}"
