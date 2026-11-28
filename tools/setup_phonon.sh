#!/usr/bin/env bash
# Install Gradium Phonon (phonon-31m-en, Apache-2.0) as One Letter's offline voice.
#
# Usage: tools/setup_phonon.sh [TARGET]
#   TARGET defaults to ../runtime/tts next to this repo, which is where oneletter/tts.py looks for
#   bin/oneletter-phonon. Elsewhere, put TARGET/bin on PATH or set ONELETTER_TTS_COMMAND.
#
# It makes a separate venv with Gradium's ptts runtime (not a dependency of the app), downloads the model at a
# pinned revision (about 65 MB; every file resumes after a network drop: run the script again), and writes
# the launcher the app calls as: oneletter-phonon --voice {voice} --out {wav} --text={text}
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-$REPO/../runtime/tts}"
REV=92741c5b07d085ff840e26fea8ce43110b87852f
URL="https://huggingface.co/gradium/phonon-31m-en/resolve/$REV"
FILES=(config.json generation_config.json processor_config.json chat_template.jinja tokenizer_config.json
       tokenizer.json tokenizer.model tokenizer.5.0.0.json default-voice.safetensors model.q8.gguf)

mkdir -p "$TARGET/bin" "$TARGET/models/phonon-31m-en"
TARGET="$(cd "$TARGET" && pwd)"
MODEL="$TARGET/models/phonon-31m-en"

if [ ! -x "$TARGET/phonon-venv/bin/python" ]; then
  uv venv -q "$TARGET/phonon-venv"
fi
UV_HTTP_TIMEOUT=120 uv pip install -q --python "$TARGET/phonon-venv/bin/python" ptts==0.8.0

for f in "${FILES[@]}"; do
  [ -s "$MODEL/$f" ] && continue
  echo "downloading $f"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$MODEL/$f.part" "$URL/$f"
  mv "$MODEL/$f.part" "$MODEL/$f"
done

launcher="$TARGET/bin/oneletter-phonon"
{
  echo "#!$TARGET/phonon-venv/bin/python -I"
  cat <<'EOF'
"""Synthesise one sentence with Gradium Phonon (phonon-31m-en) into a WAV file, fully offline."""

import argparse
import os
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
MODEL = Path(__file__).resolve().parent.parent / "models" / "phonon-31m-en"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--text", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--voice", default="")
    p.add_argument("--threads", type=int, default=0)
    args = p.parse_args()

    import ptts

    if args.threads > 0:
        ptts.set_num_threads(args.threads)
    tts = ptts.TTS(str(MODEL), lang="en", quant="q8_0")
    kwargs = {}
    # "en" is One Letter's default voice setting; it means the checkpoint's own voice.
    if args.voice and args.voice not in ("en", "default"):
        kwargs["voice"] = args.voice
    tts.save(args.out, args.text, **kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF
} > "$launcher"
chmod +x "$launcher"
echo "Phonon is ready: $launcher"
echo "Test it: uv run python tools/say.py --backend phonon \"I would like a cup of tea, please.\""
