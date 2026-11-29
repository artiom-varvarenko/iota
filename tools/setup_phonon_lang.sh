#!/usr/bin/env bash
# Install a Gradium Phonon voice for another language (live translation, docs/translation.md), next to the
# English one that tools/setup_phonon.sh installs.
#
# Usage: HF_TOKEN=... tools/setup_phonon_lang.sh LANG [TARGET]
#   LANG    de, fr, es or pt (phonon-40m-LANG)
#   TARGET  defaults to ../runtime/tts next to this repo, where oneletter/translate.py looks for
#           bin/oneletter-phonon-LANG. Then set [translate] voice = "phonon".
#
# LICENCE: phonon-40m-de, -fr, -es and -pt are published under CC BY-NC 4.0 (non-commercial use only), not
# Apache-2.0 like phonon-31m-en, and they are GATED on Hugging Face: the account must accept the terms on
# the model page first, and the download needs that account's token (HF_TOKEN). Nothing of it is bundled
# with this repo. The token is read from the environment only and never written anywhere.
#
# It reuses the ptts runtime that tools/setup_phonon.sh installed (phonon-venv), downloads the model files at
# a pinned revision (every file resumes after a network drop: run the script again) and writes the launcher
# the app calls as: oneletter-phonon-LANG --out {wav} --text={text}
set -euo pipefail

LANG_CODE="${1:?usage: HF_TOKEN=... tools/setup_phonon_lang.sh de|fr|es|pt [TARGET]}"
case "$LANG_CODE" in de | fr | es | pt) ;; *) echo "LANG must be de, fr, es or pt" >&2; exit 2 ;; esac
: "${HF_TOKEN:?set HF_TOKEN to the token of an account that accepted the terms of the model on Hugging Face}"

REPO="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${2:-$REPO/../runtime/tts}"
NAME="phonon-40m-$LANG_CODE"
# Revisions read from the Hugging Face API on 29 Nov 2026; only de was checked.
case "$LANG_CODE" in
  de) REV=79cfc7b47fcfc0b666657b981eb366415023a862 ;;
  *) REV=main ;;
esac
URL="https://huggingface.co/gradium/$NAME/resolve/$REV"
FILES=(config.json generation_config.json processor_config.json chat_template.jinja tokenizer_config.json
       tokenizer.json tokenizer.model tokenizer.5.0.0.json default-voice.safetensors model.q8.gguf)

[ -x "$TARGET/phonon-venv/bin/python" ] || { echo "run tools/setup_phonon.sh first (it makes phonon-venv)" >&2; exit 1; }
mkdir -p "$TARGET/bin" "$TARGET/models/$NAME"
TARGET="$(cd "$TARGET" && pwd)"
MODEL="$TARGET/models/$NAME"

for f in "${FILES[@]}"; do
  [ -s "$MODEL/$f" ] && continue
  echo "downloading $f"
  curl -fL --retry 5 --retry-delay 3 -C - -H @- -o "$MODEL/$f.part" "$URL/$f" <<<"Authorization: Bearer $HF_TOKEN"
  mv "$MODEL/$f.part" "$MODEL/$f"
done

launcher="$TARGET/bin/oneletter-phonon-$LANG_CODE"
{
  echo "#!$TARGET/phonon-venv/bin/python -I"
  cat <<EOF
"""Synthesise one sentence with Gradium Phonon ($NAME, CC BY-NC 4.0) into a WAV file, fully offline."""

import argparse
import os
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
MODEL = Path(__file__).resolve().parent.parent / "models" / "$NAME"
LANG = "$LANG_CODE"
EOF
  cat <<'EOF'


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--text", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--threads", type=int, default=0)
    args = p.parse_args()

    import ptts

    if args.threads > 0:
        ptts.set_num_threads(args.threads)
    tts = ptts.TTS(str(MODEL), lang=LANG, quant="q8_0")
    tts.save(args.out, args.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF
} > "$launcher"
chmod +x "$launcher"
echo "Phonon ($NAME) is ready: $launcher"
echo "Use it: [translate] voice = \"phonon\" in the config; check it writes a WAV without playing it:"
echo "  $launcher --out /tmp/phonon-$LANG_CODE.wav --text='Ja, gerne.'"
