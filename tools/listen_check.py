"""Check the microphone and speech recognition: print each utterance and its timing as it happens.

uv run python tools/listen_check.py --list                 # show the capture sources
uv run python tools/listen_check.py                        # default source, until Ctrl+C
uv run python tools/listen_check.py --target <source name> # a chosen source, e.g. the DJI Mic 2 receiver
uv run python tools/listen_check.py --wav a.wav b.wav      # 16 kHz mono WAVs, fed at speaking pace
uv run python tools/listen_check.py --wav a.wav --fast     # the same, fed all at once (no early start)

Each utterance prints how it was recognised (server = the loaded recogniser of models/runtime/serve_stt.sh,
early = started during the silence wait, command = the per-utterance fallback), the time from the end of
the silence wait to the text, and from the end of speech to the text.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import shutil
import subprocess  # noqa: S404  (argument lists only, no shell)
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter import config  # noqa: E402
from oneletter.stt import RATE, SAMPLE_BYTES, Listener, Result, read_wav  # noqa: E402

EPILOG = """\
Choosing the microphone
  1. Run with --list. It prints `pactl list short sources`: one line per source, its name in the second
     column. Names ending in ".monitor" are what the speakers play, not a microphone: never pick those.
  2. Plug in the receiver of the wireless clip-on microphone (DJI Mic 2: the USB-C receiver into the
     laptop, both transmitter and receiver switched on and linked). Run --list again; the line that
     was not there before is the receiver, and its name is the one to use.
  3. Try it: listen_check.py --target <that name>. Speak; each sentence prints after a short pause
     with its timing. Watch the floor line: it should drop back when nobody speaks. pw-record
     --target takes a node name or serial.
  4. Make it permanent in config.toml:
         [stt]
         capture = ["pw-record", "--target", "<that name>", "--rate", "16000", "--channels", "1",
                    "--format", "s16", "-"]
     or make it the system default (pactl set-default-source <name>) and keep the default capture.
"""


def list_sources() -> int:
    pactl = shutil.which("pactl")
    if pactl is None:
        print("pactl is not installed; use `pw-cli ls Node` to see the sources")
        return 1
    print("Capture sources (name is the second column; *.monitor entries are not microphones):")
    out = subprocess.run([pactl, "list", "short", "sources"], capture_output=True, text=True, check=False)  # noqa: S603
    print(out.stdout.rstrip() or out.stderr.rstrip())
    default = subprocess.run([pactl, "get-default-source"], capture_output=True, text=True, check=False)  # noqa: S603
    print(f"\nDefault source: {default.stdout.strip() or '(unknown)'}")
    return 0


def with_target(capture: list[str], target: str | None) -> list[str]:
    if not target:
        return capture
    if Path(capture[0]).name not in {"pw-record", "pw-cat"}:
        raise SystemExit("--target only works with a pw-record capture command")
    return [capture[0], "--target", target, *capture[1:]]


def report(start: float):
    def show(r: Result) -> None:
        at = time.monotonic() - start
        head = (
            f"[{at:6.1f}s] {r.seconds:4.1f} s audio, peak {r.peak:5.0f} / floor {r.floor:4.0f}"
            f"{' (quiet)' if r.quiet else ''}{' (cut at max)' if r.cut else ''}, "
            f"{r.via}: {r.transcribe_seconds * 1000:.0f} ms after the wait, "
            f"{r.latency_seconds * 1000:.0f} ms after speech"
        )
        body = f"  -> {r.text}" if r.text is not None else f"  dropped ({r.reason}): {r.raw!r}"
        print(head, body, sep="\n", flush=True)

    return show


async def nothing(_text: str, _ended_at: float | None = None) -> None:
    return None


async def run_wav(listener: Listener, path: str, fast: bool) -> int:
    pcm = read_wav(path)
    tail = b"\x00" * int(RATE * SAMPLE_BYTES * 1.2)
    seg = listener.segmenter
    print(f"{path}: {len(pcm) / (RATE * SAMPLE_BYTES):.2f} s", flush=True)
    if fast:
        for utt in seg.feed(pcm) + seg.feed(tail) + seg.flush():
            await listener.handle(utt, time.monotonic())
        return 0
    # At speaking pace, in the capture's 0.1 s chunks, so the early start and the silence wait are real.
    chunk = int(RATE * SAMPLE_BYTES * 0.1)
    audio = pcm + tail
    t0 = time.monotonic()
    for i, at in enumerate(range(0, len(audio), chunk)):
        await asyncio.sleep(max(t0 + (i + 1) * 0.1 - time.monotonic(), 0.0))
        listener.feed(audio[at : at + chunk])
    await asyncio.sleep(0.05)
    while not listener._queue.empty():  # noqa: SLF001  (wait for the last transcript)
        await asyncio.sleep(0.05)
    return 0


async def run_wavs(listener: Listener, paths: list[str], fast: bool) -> int:
    await listener.start(capture=False)
    try:
        for path in paths:
            await run_wav(listener, path, fast)
            await asyncio.sleep(0.8)  # let the last one finish printing
    finally:
        await listener.stop()
    return 0


async def run_live(listener: Listener, seconds: float | None) -> int:
    print("Listening. Speak; Ctrl+C to stop.", flush=True)
    await listener.start()
    t0 = time.monotonic()
    try:
        while listener.running and (seconds is None or time.monotonic() - t0 < seconds):
            await asyncio.sleep(2.0)
            seg = listener.segmenter
            start_thr, _ = seg.thresholds()
            state = "speech" if seg.speaking else "quiet"
            print(f"  ... floor {seg.floor:4.0f}, start at {start_thr:4.0f}, {state}", flush=True)
    finally:
        await listener.stop()
    return 0 if seconds is None or time.monotonic() - t0 >= seconds else 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--config", help="config TOML (default: built-in defaults)")
    ap.add_argument("--list", action="store_true", help="list the capture sources and exit")
    ap.add_argument("--target", help="pw-record source (node name or serial) to capture from")
    ap.add_argument("--wav", nargs="+", help="16 kHz mono 16-bit WAVs through segmentation and transcription")
    ap.add_argument("--fast", action="store_true", help="with --wav: feed the audio at once, not at pace")
    ap.add_argument("--seconds", type=float, help="stop after this many seconds")
    ap.add_argument("-v", "--verbose", action="store_true", help="show the library's log lines")
    args = ap.parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    if args.list:
        return list_sources()
    cfg = config.load(args.config)
    cfg.stt.capture = with_target(cfg.stt.capture, args.target)
    listener = Listener(cfg, nothing, on_result=report(time.monotonic()))
    where = listener.server.url if listener.server else "off"
    print(f"loaded recogniser: {where}; fallback command: {' '.join(listener.transcribe)}", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        if args.wav:
            return asyncio.run(run_wavs(listener, args.wav, args.fast))
        return asyncio.run(run_live(listener, args.seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
