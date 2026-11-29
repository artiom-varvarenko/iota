"""Speak a sentence with One Letter's voice and report how long synthesis took.

uv run python tools/say.py "I would like a cup of tea, please."
uv run python tools/say.py --backend phonon --no-play --no-cache "Could you say that again?"
uv run python tools/say.py --prepare-quick          # fill the cache with the quick replies
uv run python tools/say.py --backend phonon --measure 3   # choice -> playback start, cold and prepared

--measure N times, for N sentences in a fresh cache, how long say() takes from being called until playback
starts: first with nothing prepared (synthesis after the choice), then after prepare() (audio made while the
options were on screen). With --no-play the player is `true`, so nothing is heard.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter import config  # noqa: E402
from oneletter.state import QUICK  # noqa: E402
from oneletter.tts import Speaker  # noqa: E402


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("text", nargs="*", help="what to say")
    p.add_argument("--config", help="config TOML (default: built-in defaults)")
    p.add_argument("--backend", choices=["phonon", "piper", "espeak"], help="override tts.backend")
    p.add_argument("--voice", help="override tts.voice")
    p.add_argument("--no-play", action="store_true", help="synthesise only")
    p.add_argument("--no-cache", action="store_true", help="use a fresh, empty cache folder")
    p.add_argument("--prepare-quick", action="store_true", help="synthesise the quick replies into the cache")
    p.add_argument("--measure", type=int, metavar="N", default=0, help="time choice -> playback, see above")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    cfg = config.load(args.config)
    if args.backend:
        cfg.tts.backend = args.backend
    if args.voice:
        cfg.tts.voice = args.voice
    tmp = tempfile.TemporaryDirectory() if args.no_cache or args.measure else None
    if tmp is not None:
        cfg.tts.cache = tmp.name

    if args.measure and args.no_play:
        cfg.tts.play = ["true", "{wav}"]
    speaker = Speaker(cfg)
    print(f"voice: {speaker.name} (asked for {cfg.tts.backend}), cache: {speaker.cache_dir}")
    if args.measure:
        await measure(speaker, args.measure)
        if tmp is not None:
            tmp.cleanup()
        return 0
    if args.prepare_quick:
        start = time.perf_counter()
        n = await speaker.prepare(spoken for _, _, spoken in QUICK)
        print(f"prepared {n}/{len(QUICK)} quick replies in {time.perf_counter() - start:.3f} s")
    text = " ".join(args.text).strip()
    if text:
        speaker.last_synth_seconds = None
        start = time.perf_counter()
        path, seconds = await speaker.synthesize(text)
        took = time.perf_counter() - start
        hit = "cache hit" if speaker.last_synth_seconds is None else "synthesised"
        print(f"{hit} in {took:.3f} s, audio {seconds:.2f} s, {path}")
        if not args.no_play:
            start = time.perf_counter()
            await speaker.say(text)
            print(f"played in {time.perf_counter() - start:.3f} s")
    elif not args.prepare_quick:
        p.error("give a sentence or --prepare-quick")
    if tmp is not None:
        tmp.cleanup()
    return 0


SENTENCES = [
    "I would like a cup of tea, please.",
    "Can we go outside for a bit?",
    "My back hurts a little today.",
    "Thank you for coming to see me.",
    "Could you open the window, please?",
    "I am not hungry right now.",
    "Let us watch the match tonight.",
    "Please call my sister after lunch.",
]


async def until_playback(speaker: Speaker, text: str) -> float:
    """Seconds from calling say() until playback starts (on_start)."""
    start = time.perf_counter()
    started: list[float] = []
    await speaker.say(text, on_start=lambda _s: started.append(time.perf_counter()))
    return (started[0] if started else time.perf_counter()) - start


async def measure(speaker: Speaker, n: int) -> None:
    texts = [SENTENCES[i % len(SENTENCES)] + ("" if i < len(SENTENCES) else f" {i}") for i in range(n)]
    cold = [await until_playback(speaker, t) for t in texts]
    ahead = [f"Prepared: {t}" for t in texts]  # new texts, so nothing is in the cache yet
    prep_start = time.perf_counter()
    await speaker.prepare(ahead)
    prep = time.perf_counter() - prep_start
    warm = [await until_playback(speaker, t) for t in ahead]
    for name, values in (("not prepared", cold), ("prepared", warm)):
        ms = [round(v * 1000, 1) for v in values]
        line = f"median {statistics.median(ms):.1f} ms, slowest {max(ms):.1f} ms, each {ms}"
        print(f"choice -> playback start, {name}: {line}")
    print(f"prepare() of {n} sentences took {prep:.3f} s, one after another")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
