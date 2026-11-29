#!/usr/bin/env bash
# Keep a speech recogniser loaded for the listener: whisper.cpp's whisper-server with Whisper small.en,
# on 127.0.0.1:8085 (what oneletter/stt.py tries first; it falls back to the per-utterance [stt] transcribe
# command when nothing answers there). The model is loaded once, so each utterance costs only recognition.
#
# Usage: models/runtime/serve_stt.sh [RUNTIME_DIR] [gpu|cpu]
#   gpu  (default) Vulkan device $DEVICE (1 = the discrete card on the laptop used here; whisper-server
#        prints the list at start-up). Measured there: about 0.73 GB of graphics memory.
#   cpu  no graphics memory; slower (see docs or the listener's log for the measured times).
# Environment: PORT (8085), DEVICE (1), THREADS (4 on gpu, 8 on cpu), MODEL (ggml-small.en.bin),
#   AUDIO_CTX (0 on gpu = the full window; 640 on cpu = 12.8 s, the listener's longest utterance is 12 s).
#
# Expected layout in RUNTIME_DIR/stt (made once, with the network):
#   bin/whisper-server      git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp
#                           cmake -B build -DGGML_VULKAN=ON -DCMAKE_BUILD_TYPE=Release   (Vulkan headers,
#                           SPIRV-Headers and glslc needed; -DGGML_VULKAN=OFF for a CPU-only build)
#                           cmake --build build -j --target whisper-server; cp build/bin/whisper-server bin/
#   models/ggml-small.en.bin  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.en.bin
# Check it: uv run python tools/listen_check.py --wav some-16k-mono.wav
set -euo pipefail

RUNTIME="${1:-${ONELETTER_RUNTIME:-./runtime}}"
WHERE="${2:-gpu}"
cd "$RUNTIME/stt"

model="models/${MODEL:-ggml-small.en.bin}"
[ -f "$model" ] || { echo "missing $RUNTIME/stt/$model (see the header of this script)" >&2; exit 1; }
[ -x bin/whisper-server ] || { echo "missing $RUNTIME/stt/bin/whisper-server" >&2; exit 1; }

case "$WHERE" in
  gpu) dev=(-dev "${DEVICE:-1}"); threads="${THREADS:-4}"; ctx="${AUDIO_CTX:-0}" ;;
  cpu) dev=(-ng);                 threads="${THREADS:-8}"; ctx="${AUDIO_CTX:-640}" ;;
  *) echo "second argument must be gpu or cpu" >&2; exit 2 ;;
esac

# Live translation (docs/translation.md): a multilingual model, LANGUAGE=de (the other person's language)
# and TRANSLATE=1 (Whisper writes English). Without them: English only, as before.
tr=(); [ "${TRANSLATE:-0}" = 1 ] && tr=(-tr)
exec bin/whisper-server -m "$model" --host 127.0.0.1 --port "${PORT:-8085}" \
  -t "$threads" "${dev[@]}" -ac "$ctx" -l "${LANGUAGE:-en}" "${tr[@]}" -nt
