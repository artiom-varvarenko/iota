"""Record a running hub's state stream to a JSON-lines file, and play sync beeps for the cameras.

    uv run python tools/record_session.py --port 8765 --out ~/takes/take3.jsonl
        Enter              play the sync beep through the speakers and write its time into the file
        b <label> Enter    the same, with a label ("b S03 take 2")
        m <text> Enter     write a marker ("m she asks the second question")
        q Enter / Ctrl+C   stop
    kill -USR1 <pid>       a beep from another terminal

The recorder connects to the hub's /ws like a page on this machine (a loopback connection needs no pairing
token; for a hub on another machine pass --token, the `t=` value of the phone URL). It only listens: it
never sends an action, so it cannot change what the app does. When the hub restarts or the link drops it
connects again with back-off and notes the gap in the file. It writes nothing but its own file (the beep's
WAV lives in a temporary folder that is removed on exit).

One JSON object per line, each with `kind`, `wall` (time.time(), epoch seconds, millisecond precision) and
`mono` (time.monotonic() of this process, for exact intervals):

    start       format, version, url (without the token), beep (its parameters), play (the command)
    connect / disconnect
    hello       msg: the hub's hello frame
    state       n (1, 2, ...), state: the exact state the pages receive, with glasses.scene (the draw list)
    voice       derived: event "start" (the frame where `speaking` became the text; "approx" when the hub's
                speak_ms report was not in it, and a second "start" with "refines": true when it came later)
                or "end", with the text being spoken
    beep        n, label, sr, mark_at (seconds from the start of the WAV to the first chirp), wall/mono taken
                just before the play command starts; chirp_wall = wall + mark_at
    beep_end    n, rc (the play command's exit code), audio_seconds, wall/mono when the command returned
    marker      text
    end         states, beeps

The beep is the same double chirp as the film's tools/sync.py (two rising chirps, 2 to 6 kHz, 0.40 s each,
0.15 s apart), so either tool finds it in a camera clip. It is played with the app's own play command
([tts] play in the config, pw-play by default), which has the same output latency as the device voice.

The file holds what the microphone heard in the room. It is private: keep it out of the repo.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import os
import shlex
import shutil
import signal
import struct
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlencode, urlsplit, urlunsplit

import aiohttp

FORMAT = "oneletter-session"
VERSION = 1

# The sync mark: identical to video/tools/sync.py's `mark()`, so both tools can find it.
BEEP = {
    "shape": "double-chirp",
    "sr": 48000,
    "lead": 0.05,  # silence before the first chirp, s
    "chirp": 0.40,  # one chirp, s
    "gap": 0.15,  # silence between the chirps, s
    "f0": 2000.0,  # Hz, start of each chirp
    "f1": 6000.0,  # Hz, end of each chirp (linear sweep)
    "amp": 0.7,
    "fade": 0.01,  # s, fade at each end of a chirp
}

RETRY_FIRST = 0.3
RETRY_MAX = 5.0
HEARTBEAT = 5.0  # s: a link that stops answering pings is dropped and reconnected
FSYNC_EVERY = 2.0  # s


def beep_samples(p: dict[str, Any] = BEEP) -> list[float]:
    """The sync mark as floats in -1..1: lead, chirp, gap, chirp, lead."""
    sr = int(p["sr"])
    n = int(p["chirp"] * sr)
    k = (p["f1"] - p["f0"]) / p["chirp"]
    fade = max(1, int(p["fade"] * sr))
    one = []
    for i in range(n):
        t = i / sr
        x = math.sin(2 * math.pi * (p["f0"] * t + 0.5 * k * t * t))
        if i < fade:
            x *= i / (fade - 1) if fade > 1 else 1.0
        elif i >= n - fade:
            x *= (n - 1 - i) / (fade - 1) if fade > 1 else 1.0
        one.append(x * p["amp"])
    lead = [0.0] * int(p["lead"] * sr)
    gap = [0.0] * int(p["gap"] * sr)
    return lead + one + gap + one + lead


def write_beep(path: Path, p: dict[str, Any] = BEEP) -> float:
    """Write the sync mark as a 16-bit mono WAV; returns its length in seconds."""
    x = beep_samples(p)
    pcm = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767)) for v in x)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(p["sr"]))
        w.writeframes(pcm)
    return len(x) / p["sr"]


def play_template(cmd: list[str]) -> list[str]:
    """The app's rule (oneletter/tts.py): {wav} is replaced by the file; without it the file goes last."""
    return cmd if any("{wav}" in a for a in cmd) else [*cmd, "{wav}"]


def app_play_command(config_path: str | None) -> list[str]:
    """[tts] play from the app's config (the same file the hub was started with), or the app's default."""
    try:
        from oneletter import config

        return list(config.load(config_path).tts.play)
    except Exception as exc:  # noqa: BLE001 - outside the repo, or a bad config: fall back to the default
        print(f"note: could not read the app config ({exc}); playing with pw-play", file=sys.stderr)
        return ["pw-play", "{wav}"]


def hub_url(host: str, port: int, path: str = "/ws") -> str:
    return f"ws://{host}:{port}{path}"


def with_token(url: str, token: str | None) -> str:
    if not token:
        return url
    parts = urlsplit(url)
    query = (parts.query + "&" if parts.query else "") + urlencode({"t": token})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def without_query(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


class VoiceTracker:
    """Derives when each spoken line started and ended from the state stream.

    The hub sets `speaking` when a line is taken for playback and writes timing.speak_ms in the change made
    just before the player starts (tts.Speaker.say calls on_start right before the play command). When the
    audio was prepared ahead, both land in the same frame, and speak_ms may repeat its old value. So: the
    frame in which `speaking` becomes a text is the start (exact when speak_ms changed in it, else "approx");
    a later frame with a new speak_ms for the same text is the real start ("refines": true)."""

    def __init__(self) -> None:
        self.text: str | None = None
        self.speak_ms: Any = None
        self.exact = False

    def feed(self, st: dict) -> list[dict]:
        out: list[dict] = []
        raw = st.get("speaking")
        speaking = raw if isinstance(raw, str) and raw else None
        timing = st.get("timing") if isinstance(st.get("timing"), dict) else {}
        ms = timing.get("speak_ms")
        fresh = ms is not None and ms != self.speak_ms
        if speaking != self.text:
            if self.text is not None:
                out.append({"event": "end", "text": self.text})
            if speaking is not None:
                self.exact = fresh
                ev: dict = {"event": "start", "text": speaking}
                if fresh:
                    ev["speak_ms"] = ms
                else:
                    ev["approx"] = True
                out.append(ev)
            self.text = speaking
        elif speaking is not None and not self.exact and fresh:
            self.exact = True
            out.append({"event": "start", "text": speaking, "speak_ms": ms, "refines": True})
        self.speak_ms = ms
        return out


class Recorder:
    def __init__(
        self,
        url: str,
        out: Path,
        play: list[str],
        *,
        token: str | None = None,
        append: bool = False,
        beep_on_connect: bool = False,
        clock: Callable[[], float] = time.time,
        mono: Callable[[], float] = time.monotonic,
        quiet: bool = False,
    ) -> None:
        self.url = url
        self.token = token
        self.out = out
        self.play = play_template(play)
        self.append = append
        self.beep_on_connect = beep_on_connect
        self.clock = clock
        self.mono = mono
        self.quiet = quiet
        self.states = 0
        self.beeps = 0
        self.connected = asyncio.Event()
        self.stopping = asyncio.Event()
        self._file: TextIO | None = None
        self._last_sync = 0.0
        self._beep_lock = asyncio.Lock()
        self._tmp: Path | None = None
        self._wav: Path | None = None
        self._beep_seconds = 0.0
        self._voice = VoiceTracker()
        self._beep_tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ the file

    def open(self) -> None:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if self.append else "x"  # never overwrite a take by accident
        self._file = open(self.out, mode, encoding="utf-8", buffering=1)  # noqa: SIM115 - closed in close()
        self._tmp = Path(tempfile.mkdtemp(prefix="oneletter-beep-"))
        self._wav = self._tmp / "sync-beep.wav"
        self._beep_seconds = write_beep(self._wav)
        self.write(
            "start",
            format=FORMAT,
            version=VERSION,
            url=without_query(self.url),
            beep={**BEEP, "mark_at": BEEP["lead"], "seconds": round(self._beep_seconds, 4)},
            play=[a for a in self.play],
            tool="tools/record_session.py",
        )

    def write(
        self, kind: str, *, wall: float | None = None, mono: float | None = None, **fields: Any
    ) -> None:
        if self._file is None:
            return
        rec = {
            "kind": kind,
            "wall": round(self.clock() if wall is None else wall, 3),
            "mono": round(self.mono() if mono is None else mono, 4),
            **fields,
        }
        self._file.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        now = time.monotonic()
        if now - self._last_sync >= FSYNC_EVERY or kind in ("beep", "beep_end", "marker", "end"):
            self._last_sync = now
            with contextlib.suppress(OSError):
                os.fsync(self._file.fileno())

    def close(self) -> None:
        if self._file is not None:
            self.write("end", states=self.states, beeps=self.beeps)
            self._file.close()
            self._file = None
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def say(self, line: str) -> None:
        if not self.quiet:
            print(line, file=sys.stderr, flush=True)

    # ------------------------------------------------------------ beeps and markers

    def marker(self, text: str) -> None:
        self.write("marker", text=text[:500])
        self.say(f"marker: {text}")

    def request_beep(self, label: str = "") -> None:
        """Safe to call from a signal handler or the stdin thread (through call_soon_threadsafe)."""
        task = asyncio.ensure_future(self.beep(label))
        self._beep_tasks.add(task)
        task.add_done_callback(self._beep_tasks.discard)

    async def beep(self, label: str = "") -> dict:
        """Play the sync mark now and write its time. Beeps asked for together play one after another."""
        assert self._wav is not None, "open() first"
        async with self._beep_lock:
            self.beeps += 1
            n = self.beeps
            args = [a.replace("{wav}", str(self._wav)) for a in self.play]
            wall, mono = self.clock(), self.mono()
            self.write(
                "beep",
                wall=wall,
                mono=mono,
                n=n,
                label=label,
                sr=BEEP["sr"],
                mark_at=BEEP["lead"],
                chirp_wall=round(wall + BEEP["lead"], 3),
                audio_seconds=round(self._beep_seconds, 4),
            )
            rc: int | None
            try:
                proc = await asyncio.create_subprocess_exec(
                    *args,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    async with asyncio.timeout(self._beep_seconds + 10.0):
                        _, err = await proc.communicate()
                    rc = proc.returncode
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                    rc, err = None, b"timed out"
            except OSError as exc:
                rc, err = None, str(exc).encode()
            done = {"n": n, "rc": rc, "audio_seconds": round(self._beep_seconds, 4)}
            if rc != 0:
                done["error"] = (err or b"").decode("utf-8", "replace").strip()[:300]
            self.write("beep_end", **done)
            self.say(
                f"beep {n}{' ' + label if label else ''} at {wall:.3f}"
                + ("" if rc == 0 else f" (player: {rc})")
            )
            return {"n": n, "wall": wall, "mono": mono, "rc": rc}

    # ------------------------------------------------------------ the connection

    async def run(self) -> None:
        """Connect, record, reconnect, until stopping is set."""
        delay = RETRY_FIRST
        first = True
        async with aiohttp.ClientSession() as http:
            while not self.stopping.is_set():
                try:
                    async with http.ws_connect(
                        with_token(self.url, self.token), heartbeat=HEARTBEAT, max_msg_size=4 * 1024 * 1024
                    ) as ws:
                        delay = RETRY_FIRST
                        self._voice = VoiceTracker()
                        self.write("connect")
                        self.connected.set()
                        self.say(f"connected to {without_query(self.url)}")
                        if first and self.beep_on_connect:
                            self.request_beep("on connect")
                        first = False
                        reason = await self._read(ws)
                        self.connected.clear()
                        self.write("disconnect", reason=reason)
                        if not self.stopping.is_set():
                            self.say(f"disconnected ({reason}); reconnecting")
                except (aiohttp.ClientError, OSError, TimeoutError) as exc:
                    if first:
                        self.say(f"hub not reachable ({type(exc).__name__}); retrying")
                if self.stopping.is_set():
                    break
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(delay):
                        await self.stopping.wait()
                delay = min(delay * 2, RETRY_MAX)

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> str:
        stop = asyncio.ensure_future(self.stopping.wait())
        try:
            while True:
                recv = asyncio.ensure_future(ws.receive())
                done, _ = await asyncio.wait({recv, stop}, return_when=asyncio.FIRST_COMPLETED)
                if stop in done:
                    recv.cancel()
                    with contextlib.suppress(BaseException):
                        await recv
                    return "stopped"
                msg = recv.result()
                wall, mono = self.clock(), self.mono()  # the moment the frame arrived
                if msg.type == aiohttp.WSMsgType.TEXT:
                    self._frame(msg.data, wall, mono)
                elif msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.CLOSED,
                ):
                    return f"closed {ws.close_code}"
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    return f"error {ws.exception()}"
                # binary frames and anything else: not part of the protocol, ignored
        finally:
            stop.cancel()

    def _frame(self, data: str, wall: float, mono: float) -> None:
        try:
            msg = json.loads(data)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        if kind == "state" and isinstance(msg.get("state"), dict):
            self.states += 1
            self.write("state", wall=wall, mono=mono, n=self.states, state=msg["state"])
            for ev in self._voice.feed(msg["state"]):
                self.write("voice", wall=wall, mono=mono, derived=True, **ev)
            if not self.quiet and self.states % 50 == 0:
                self.say(f"{self.states} states")
        elif kind == "hello":
            self.write("hello", wall=wall, mono=mono, msg=msg)
        elif kind == "error":
            self.write("hub_error", wall=wall, mono=mono, message=str(msg.get("message", ""))[:300])


# ---------------------------------------------------------------- command line


def _stdin_thread(loop: asyncio.AbstractEventLoop, rec: Recorder) -> None:
    """Reads commands from the terminal; runs in a daemon thread so it never blocks the event loop."""
    for raw in sys.stdin:
        line = raw.strip()
        if line in ("q", "quit", "exit"):
            loop.call_soon_threadsafe(rec.stopping.set)
            return
        if line.startswith("m "):
            loop.call_soon_threadsafe(rec.marker, line[2:].strip())
        elif line == "" or line == "b" or line.startswith("b "):
            loop.call_soon_threadsafe(rec.request_beep, line[2:].strip() if line.startswith("b ") else "")
        else:
            print('commands: Enter = beep, "b <label>", "m <text>", "q"', file=sys.stderr, flush=True)


async def amain(args: argparse.Namespace) -> int:
    url = args.url or hub_url(args.host, args.port)
    play = shlex.split(args.play) if args.play else app_play_command(args.config)
    out = Path(args.out).expanduser() if args.out else default_out()
    rec = Recorder(url, out, play, token=args.token, append=args.append, beep_on_connect=args.beep_on_connect)
    try:
        rec.open()
    except FileExistsError:
        print(f"{out} exists; pass --append to add to it, or choose another --out", file=sys.stderr)
        return 2
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, rec.stopping.set)
    loop.add_signal_handler(signal.SIGUSR1, rec.request_beep, "signal")
    if not args.no_stdin and sys.stdin is not None and sys.stdin.isatty():
        threading.Thread(target=_stdin_thread, args=(loop, rec), daemon=True).start()
    print(f"recording to {out} (pid {os.getpid()}); Enter = sync beep, q = stop", file=sys.stderr, flush=True)
    runner = asyncio.ensure_future(rec.run())
    try:
        if args.seconds:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(args.seconds):
                    await rec.stopping.wait()
            rec.stopping.set()
        await runner
        if rec._beep_tasks:  # let a beep that is playing finish and be written
            await asyncio.gather(*list(rec._beep_tasks), return_exceptions=True)
    finally:
        rec.close()
    print(f"wrote {rec.states} states and {rec.beeps} beeps to {out}", file=sys.stderr, flush=True)
    return 0


def default_out() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return Path("~/.local/share/oneletter/sessions").expanduser() / f"session-{stamp}.jsonl"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--url", help="full WebSocket URL instead of --host/--port (ws://host:port/ws)")
    p.add_argument("--token", help="pairing token, only for a hub on another machine")
    p.add_argument(
        "--out", help="the JSON-lines file (default ~/.local/share/oneletter/sessions/session-<time>.jsonl)"
    )
    p.add_argument("--append", action="store_true", help="add to an existing file instead of refusing")
    p.add_argument(
        "--config", help="the app's config, for its play command (the file the hub was started with)"
    )
    p.add_argument("--play", help='play command instead of the config\'s, e.g. "pw-play --volume 0.5 {wav}"')
    p.add_argument("--beep-on-connect", action="store_true", help="play one beep as soon as the hub answers")
    p.add_argument(
        "--seconds", type=float, default=0.0, help="stop after this many seconds (0 = run until q)"
    )
    p.add_argument("--no-stdin", action="store_true", help="do not read commands from the terminal")
    return asyncio.run(amain(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
