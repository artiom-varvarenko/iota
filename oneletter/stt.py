"""Listening: microphone capture, voice activity detection, transcription.

The capture command (pw-record by default) writes raw signed 16-bit little-endian 16 kHz mono PCM to its
stdout. A Segmenter cuts that stream into utterances with an energy threshold that follows the room's noise
floor. Each utterance is written to a temporary WAV and handed to the transcribe command (Whisper through
voxtype by default); the transcript is cleaned, phantom phrases are dropped, and the rest goes to the hub.
"""

from __future__ import annotations

import array
import asyncio
import contextlib
import io
import logging
import math
import os
import re
import sys
import tempfile
import time
import wave
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

RATE = 16000
SAMPLE_BYTES = 2
FRAME_SECONDS = 0.02
MAX_TEXT = 300  # the hub's `heard` action accepts 1 to 300 characters

# --- loudness -----------------------------------------------------------------------------------------------


def rms(pcm: bytes) -> float:
    """Root mean square of signed 16-bit little-endian samples (audioop is gone since Python 3.13)."""
    n = len(pcm) // SAMPLE_BYTES
    if n == 0:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm[: n * SAMPLE_BYTES])
    if sys.byteorder == "big":
        samples.byteswap()
    return math.sqrt(math.fsum(x * x for x in samples) / n)


# --- segmentation -------------------------------------------------------------------------------------------


@dataclass
class Utterance:
    pcm: bytes  # raw s16le mono at RATE, including the pre-roll
    seconds: float  # length of pcm
    speech_seconds: float  # from the first loud frame to the last loud frame
    peak: float  # loudest frame RMS
    floor: float  # noise floor when the utterance started
    cut: bool  # ended because it reached the maximum length
    quiet: bool  # barely above the room: Whisper tends to invent text for these
    trailing_seconds: float = 0.0  # silence heard after the last loud frame before this was returned


class Segmenter:
    """Pure voice activity detection on a PCM stream; no I/O, no clock.

    The noise floor is a low percentile of recent frame loudness, so it follows the room up and down
    without being pulled up by speech. Speech starts after `start_seconds` of frames above
    `start_ratio` x floor and ends after `silence_seconds` below `end_ratio` x floor. The floor is frozen
    at the start, so a long utterance does not raise its own bar, unless the room itself gets louder.
    `preroll_seconds` of audio from before the first loud frame are kept so the first consonant is not lost.
    With `early_seconds` set, the utterance as it would end is also offered through `take_early()` after
    that much silence, so the listener can start recognising it while the full silence wait runs; if
    nobody speaks again the final utterance has exactly the same audio and the early transcript is used.
    """

    def __init__(
        self,
        *,
        rate: int = RATE,
        min_seconds: float = 0.5,
        max_seconds: float = 12.0,
        silence_seconds: float = 0.7,
        start_seconds: float = 0.15,
        preroll_seconds: float = 0.2,
        tail_seconds: float = 0.2,
        start_ratio: float = 3.0,
        end_ratio: float = 2.0,
        min_level: float = 200.0,
        quiet_ratio: float = 8.0,
        quiet_level: float = 1000.0,
        floor_seconds: float = 5.0,
        floor_percentile: float = 0.1,
        warmup_seconds: float = 0.3,
        early_seconds: float | None = None,
    ) -> None:
        self.rate = rate
        self.frame_bytes = int(rate * FRAME_SECONDS) * SAMPLE_BYTES
        frames = self._frames
        self.min_frames = frames(min_seconds)
        self.max_frames = max(frames(max_seconds), 1)
        self.silence_frames = max(frames(silence_seconds), 1)
        self.start_frames = max(frames(start_seconds), 1)
        self.preroll_frames = frames(preroll_seconds)
        self.tail_frames = frames(tail_seconds)
        self.start_ratio = start_ratio
        self.end_ratio = end_ratio
        self.min_level = min_level
        self.quiet_ratio = quiet_ratio
        self.quiet_level = quiet_level
        self.floor_percentile = floor_percentile
        self.warmup_frames = frames(warmup_seconds)
        # Early audio must already contain the whole kept tail, or it could differ from the final one.
        self.early_frames = (
            None
            if early_seconds is None
            else min(max(frames(early_seconds), self.tail_frames, 1), self.silence_frames)
        )
        self._early: list[Utterance] = []
        self._history: deque[float] = deque(maxlen=max(frames(floor_seconds), 1))
        self._leftover = b""
        self.reset()

    def take_early(self) -> list[Utterance]:
        """Utterances offered early (see the class notes) since the last call."""
        out, self._early = self._early, []
        return out

    @staticmethod
    def _frames(seconds: float) -> int:
        return round(seconds / FRAME_SECONDS)

    def reset(self) -> None:
        """Forget any utterance in progress (used while muted). The noise floor is kept."""
        self._preroll: deque[tuple[bytes, float]] = deque(maxlen=self.preroll_frames + self.start_frames)
        self._loud_run = 0
        self._speaking = False
        self._frames_buf: list[bytes] = []
        self._levels: list[float] = []
        self._silent_run = 0
        self._last_loud = 0
        self._speech_start = 0
        self._start_floor = 0.0
        self._leftover = b""
        self._early = []

    @property
    def floor(self) -> float:
        if not self._history:
            return 0.0
        ordered = sorted(self._history)
        return ordered[min(int(len(ordered) * self.floor_percentile), len(ordered) - 1)]

    @property
    def speaking(self) -> bool:
        return self._speaking

    def thresholds(self, floor: float | None = None) -> tuple[float, float]:
        f = self.floor if floor is None else floor
        start = max(f * self.start_ratio, self.min_level)
        end = max(f * self.end_ratio, self.min_level * self.end_ratio / self.start_ratio)
        return start, end

    def feed(self, pcm: bytes) -> list[Utterance]:
        data = self._leftover + pcm
        out: list[Utterance] = []
        whole = len(data) - len(data) % self.frame_bytes
        for i in range(0, whole, self.frame_bytes):
            done = self._frame(data[i : i + self.frame_bytes])
            if done is not None:
                out.append(done)
        self._leftover = data[whole:]
        return out

    def flush(self) -> list[Utterance]:
        """End of stream: return the utterance in progress if it is long enough."""
        done = self._finish(cut=False) if self._speaking else None
        self.reset()
        return [done] if done is not None else []

    def _frame(self, frame: bytes) -> Utterance | None:
        level = rms(frame)
        if not self._speaking:
            start_thr, end_thr = self.thresholds()
            self._history.append(level)
            self._preroll.append((frame, level))
            if len(self._history) < self.warmup_frames:
                return None
            if level >= start_thr:
                self._loud_run += 1
            elif level < end_thr:
                self._loud_run = 0
            if self._loud_run >= self.start_frames:
                self._begin()
            return None
        self._history.append(level)
        self._frames_buf.append(frame)
        self._levels.append(level)
        # The floor frozen at the start, unless the room itself got louder (a fan came on) meanwhile.
        _, end_thr = self.thresholds(max(self._start_floor, self.floor))
        if level >= end_thr:
            self._silent_run = 0
            self._last_loud = len(self._frames_buf)
        else:
            self._silent_run += 1
            if self._silent_run == self.early_frames and self._silent_run < self.silence_frames:
                early = self._build(cut=False)
                if early is not None:
                    self._early.append(early)
        if self._silent_run >= self.silence_frames:
            return self._finish(cut=False)
        if len(self._frames_buf) >= self.max_frames:
            return self._finish(cut=True)
        return None

    def _begin(self) -> None:
        self._start_floor = self.floor
        self._speaking = True
        self._frames_buf = [f for f, _ in self._preroll]
        self._levels = [lvl for _, lvl in self._preroll]
        self._preroll.clear()
        self._silent_run = 0
        self._last_loud = len(self._frames_buf)
        # The loud run that triggered the start is speech; what came before it is pre-roll.
        self._speech_start = max(len(self._frames_buf) - self._loud_run, 0)
        self._loud_run = 0

    def _finish(self, *, cut: bool) -> Utterance | None:
        done = self._build(cut=cut)
        self._speaking = False
        self._frames_buf, self._levels = [], []
        self._silent_run = 0
        self._loud_run = 0
        return done

    def _build(self, *, cut: bool) -> Utterance | None:
        """The utterance as it stands, without changing any state."""
        keep = (
            len(self._frames_buf) if cut else min(len(self._frames_buf), self._last_loud + self.tail_frames)
        )
        frames, levels = self._frames_buf[:keep], self._levels[:keep]
        floor = self._start_floor
        speech_frames = max((len(frames) if cut else self._last_loud) - self._speech_start, 0)
        if speech_frames < self.min_frames:
            return None
        peak = max(levels) if levels else 0.0
        quiet = peak < max(floor * self.quiet_ratio, self.quiet_level)
        return Utterance(
            pcm=b"".join(frames),
            seconds=len(frames) * FRAME_SECONDS,
            speech_seconds=speech_frames * FRAME_SECONDS,
            peak=peak,
            floor=floor,
            cut=cut,
            quiet=quiet,
            trailing_seconds=0.0 if cut else self._silent_run * FRAME_SECONDS,
        )


# --- transcript parsing and filtering -----------------------------------------------------------------------

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_LOG_PREFIXES = ("loading audio", "audio format", "processing", "whisper_", "ggml_")
_LOG_WORDS = re.compile(r"\b(INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\b")
_BRACKETED = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪+")
_SPACES = re.compile(r"\s+")
_LETTERS = re.compile(r"[A-Za-z0-9]")
_PUNCT = re.compile(r"[^a-z' ]+")

# What Whisper writes for near-silence, breathing or room noise (normalised: lower case, no punctuation).
PHANTOMS = frozenset(
    {
        "you",
        "thank you",
        "thank you very much",
        "thanks",
        "thanks for watching",
        "thank you for watching",
        "thanks for watching and see you next time",
        "please subscribe",
        "subscribe",
        "bye",
        "bye bye",
        "okay",
        "ok",
        "so",
        "oh",
        "uh",
        "um",
        "hmm",
        "mm",
        "the end",
        "silence",
        "blank audio",
        "subtitles by the amara org community",
    }
)


def parse_transcript(output: str) -> str:
    """The transcript from the recogniser's stdout: drop ANSI codes and log lines, join what is left."""
    kept: list[str] = []
    for raw in _ANSI.sub("", output).splitlines():
        line = raw.strip()
        if not line or _LOG_WORDS.search(line) or line.lower().startswith(_LOG_PREFIXES):
            continue
        kept.append(line)
    return _SPACES.sub(" ", " ".join(kept)).strip()


def clean_transcript(text: str) -> str:
    """Remove bracketed non-speech tags ([BLANK_AUDIO], (music), *cough*), squeeze spaces, cap the length."""
    out = _SPACES.sub(" ", _BRACKETED.sub(" ", text)).strip()
    if len(out) > MAX_TEXT:
        out = out[:MAX_TEXT].rsplit(" ", 1)[0].strip() or out[:MAX_TEXT]
    return out


def _phantom_key(text: str) -> str:
    return _SPACES.sub(" ", _PUNCT.sub(" ", text.lower().replace("’", "'"))).strip(" '")


def is_phantom(text: str, quiet: bool) -> bool:
    """True for phrases Whisper invents on near-silence, when the utterance was quiet."""
    return quiet and _phantom_key(text) in PHANTOMS


def filter_transcript(raw: str, quiet: bool) -> tuple[str | None, str]:
    """(text to pass on, or None) and the reason, for logs and listen_check."""
    text = clean_transcript(raw)
    if not text or not _LETTERS.search(text):
        return None, "empty"
    if is_phantom(text, quiet):
        return None, "phantom"
    return text, "ok"


# --- WAV and the transcribe command -------------------------------------------------------------------------


def write_wav(path: str | Path, pcm: bytes, rate: int = RATE) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(SAMPLE_BYTES)
        w.setframerate(rate)
        w.writeframes(pcm)


def read_wav(path: str | Path) -> bytes:
    """PCM of a 16-bit mono WAV at RATE (as made by ffmpeg -ar 16000 -ac 1 -sample_fmt s16)."""
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != SAMPLE_BYTES or w.getframerate() != RATE:
            raise ValueError(f"{path}: need 16-bit mono {RATE} Hz")
        return w.readframes(w.getnframes())


def fill(command: Sequence[str], wav: str) -> list[str]:
    return [part.replace("{wav}", wav) for part in command]


async def run_transcribe(command: Sequence[str], wav: str, timeout: float = 30.0) -> str:
    """Run the transcribe command on one WAV and return the parsed transcript ('' on failure)."""
    args = fill(command, wav)
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except OSError as e:
        log.warning("cannot run %s: %s", args[0], e)
        return ""
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError) as e:
        # Never leave a recogniser running on the GPU after a timeout or a stop().
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await asyncio.shield(proc.wait())
        if isinstance(e, asyncio.CancelledError):
            raise
        log.warning("transcribe timed out after %.0f s", timeout)
        return ""
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-1:] or ["(no output)"]
        log.warning("transcribe exited with %s: %s", proc.returncode, tail[0][:200])
        return ""
    return parse_transcript(out.decode(errors="replace"))


async def transcribe_pcm(command: Sequence[str], pcm: bytes, timeout: float = 30.0) -> str:
    fd, path = tempfile.mkstemp(prefix="oneletter-", suffix=".wav")
    os.close(fd)
    try:
        write_wav(path, pcm)
        return await run_transcribe(command, path, timeout)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


# --- the loaded recogniser (whisper.cpp's whisper-server, see models/runtime/serve_stt.sh) -----------------

SERVER_ENV = "ONELETTER_STT_SERVER"  # overrides [stt] server; an empty value turns the fast path off
DEFAULT_SERVER = "http://127.0.0.1:8085"
KEEPALIVE_SECONDS = 2.0  # below whisper-server's 5 s idle close (see llm.KEEPALIVE_SECONDS)
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
STOP_WAIT = 3.0  # seconds stop() waits for each listening task after cancelling it


def _is_local(url: str) -> bool:
    """http, a host on this laptop, an explicit port, and no user info (which could hide another host)."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "http"
        and parts.hostname in _LOCAL_HOSTS
        and port is not None
        and parts.username is None
        and parts.password is None
        and "@" not in parts.netloc
    )


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(SAMPLE_BYTES)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def server_url(stt: Any) -> str:
    """The recogniser server to use: env var, then `[stt] server`, then the default. '' means none."""
    raw = os.environ.get(SERVER_ENV)
    url = raw if raw is not None else getattr(stt, "server", DEFAULT_SERVER)
    url = (url or "").strip().rstrip("/")
    if url and not _is_local(url):
        log.warning("recogniser server %r is not on this laptop; not used", url)
        return ""
    return url


class WhisperServer:
    """Client for a recogniser that stays loaded; `transcribe` returns None when it cannot be reached.

    After a failure the server is not tried again for `retry_seconds`, so a recogniser that is not running
    costs one refused connection, not a wait, before the per-utterance command takes over.
    """

    def __init__(
        self, url: str, *, timeout: float = 10.0, retry_seconds: float = 20.0, fields: dict | None = None
    ) -> None:
        self.url = url.rstrip("/")
        # Extra form fields for every request, e.g. {"language": "de", "translate": "true"} (translation).
        self.fields = {str(k): str(v) for k, v in (fields or {}).items()}
        self.timeout = timeout
        self.retry_seconds = retry_seconds
        self._down_until = 0.0
        self._session: Any = None

    @property
    def up(self) -> bool:
        return time.monotonic() >= self._down_until

    async def close(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            await session.close()

    async def transcribe(self, pcm: bytes) -> str | None:
        if not self.up:
            return None
        import aiohttp

        if self._session is None:
            # whisper-server closes a connection after 5 s without a request; drop idle ones sooner (llm.py).
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                connector=aiohttp.TCPConnector(keepalive_timeout=KEEPALIVE_SECONDS),
            )
        try:
            body = await self._post(pcm)
            text = body.get("text") if isinstance(body, dict) else None
            if not isinstance(text, str):
                raise ValueError("no text in the answer")
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            if self.up:
                log.warning("recogniser server %s not usable (%s); using the command", self.url, e)
            self._down_until = time.monotonic() + self.retry_seconds
            return None
        return parse_transcript(text)

    async def _post(self, pcm: bytes) -> Any:
        """POST one utterance; again once when the server dropped a reused connection (never reached it)."""
        import aiohttp

        for attempt in (1, 2):
            form = aiohttp.FormData()  # a form can be sent only once
            form.add_field("file", wav_bytes(pcm), filename="utterance.wav", content_type="audio/wav")
            form.add_field("temperature", "0.0")
            form.add_field("response_format", "json")
            for key, value in self.fields.items():
                form.add_field(key, value)
            try:
                async with self._session.post(f"{self.url}/inference", data=form) as resp:
                    if resp.status != 200:
                        raise ValueError(f"HTTP {resp.status}")
                    return await resp.json(content_type=None)
            except aiohttp.ServerDisconnectedError:
                if attempt == 2:
                    raise
        return None


# --- the listener -------------------------------------------------------------------------------------------


@dataclass
class Result:
    """What happened to one utterance; passed to `on_result` for tools and logs."""

    text: str | None  # what went to on_utterance, or None if dropped
    raw: str  # the recogniser's transcript
    reason: str  # "ok" | "empty" | "phantom"
    seconds: float  # audio length
    peak: float
    floor: float
    quiet: bool
    cut: bool
    transcribe_seconds: float  # from the end of the silence wait to the transcript
    latency_seconds: float  # from the end of speech (the last loud frame) to the transcript
    via: str = "command"  # "server" (the loaded recogniser), "early" (started during the wait), "command"


def _stt_config(cfg: Any) -> Any:
    # Accept the whole Config or just its [stt] section.
    return getattr(cfg, "stt", cfg)


# Start recognising after this much silence; the result counts only once the full silence wait has passed
# with nobody speaking again. 0.3 s is longer than the kept tail (0.2 s), so the early audio is final.
EARLY_SECONDS = 0.3

OnUtterance = Callable[[str, float], Awaitable[None]]


@dataclass
class _Early:
    pcm: bytes
    task: asyncio.Task[str | None]


class Listener:
    """Runs the capture command, segments its audio and transcribes each utterance in order.

    With a loaded recogniser (`[stt] server`, default http://127.0.0.1:8085, or ONELETTER_STT_SERVER) each
    utterance goes to it over HTTP, and recognition starts EARLY_SECONDS into the silence instead of after
    the whole wait. When the server cannot be reached the per-utterance `transcribe` command is used.
    `on_utterance(text, ended_at)` gets ended_at = time.monotonic() at the end of speech.
    """

    def __init__(
        self,
        cfg: Any,
        on_utterance: OnUtterance,
        *,
        on_result: Callable[[Result], None] | None = None,
        segmenter: Segmenter | None = None,
        transcribe_timeout: float = 30.0,
        server: str | None = None,
        fields: dict | None = None,
        original: dict | None = None,
        on_original: Callable[[str, str], None] | None = None,
    ) -> None:
        stt = _stt_config(cfg)
        self.capture: list[str] = list(stt.capture)
        self.transcribe: list[str] = list(stt.transcribe)
        url = server_url(stt) if server is None else server
        self.server = WhisperServer(url, fields=fields) if url else None
        # Live translation: `fields` make the server answer in English; `original` are the fields of a second
        # request for the speaker's own words, passed to on_original(english, original) after on_utterance.
        self.original = WhisperServer(url, fields=original) if url and original else None
        self.on_original = on_original
        self.segmenter = segmenter or Segmenter(
            min_seconds=stt.min_seconds,
            max_seconds=stt.max_seconds,
            silence_seconds=stt.silence_seconds,
            early_seconds=EARLY_SECONDS if self.server else None,
        )
        self.on_utterance = on_utterance
        self.on_result = on_result
        self.transcribe_timeout = transcribe_timeout
        self.name = Path(self.transcribe[0]).name if self.transcribe else "stt"
        self._muted_until = 0.0
        self._queue: asyncio.Queue[tuple[Utterance, float, _Early | None]] = asyncio.Queue(maxsize=4)
        self._early: _Early | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self.running = False

    def mute(self, seconds: float) -> None:
        """Ignore the microphone for `seconds` from now (the app's own voice), plus a short echo tail."""
        until = time.monotonic() + max(seconds, 0.0) + 0.3
        self._muted_until = max(self._muted_until, until)
        self.segmenter.reset()
        self._drop_early()

    @property
    def muted(self) -> bool:
        return time.monotonic() < self._muted_until

    async def start(self, *, capture: bool = True) -> None:
        """Start listening. capture=False runs only the recognition side, for audio given to `feed`."""
        if self.running:
            return
        self.running = True
        self._tasks = [asyncio.create_task(self._transcribe_loop(), name="stt-transcribe")]
        if capture:
            self._tasks.append(asyncio.create_task(self._capture_loop(), name="stt-capture"))

    async def stop(self) -> None:
        self.running = False
        await self._kill()  # the microphone closes first, whatever the tasks do next
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(task, STOP_WAIT)
        self._tasks = []
        await self._kill()
        self.segmenter.reset()
        self._drop_early()
        while not self._queue.empty():
            _, _, early = self._queue.get_nowait()
            if early is not None:
                early.task.cancel()
        if self.server is not None:
            await self.server.close()
        if self.original is not None:
            await self.original.close()

    async def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 2.0)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    async def _capture_loop(self) -> None:
        backoff = 1.0
        while self.running:
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    *self.capture, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
                )
            except (FileNotFoundError, PermissionError) as e:
                log.error("microphone off: cannot run %s (%s)", self.capture[0], e)
                self.running = False
                return
            log.info("listening with %s", " ".join(self.capture))
            started = time.monotonic()
            await self._read(self._proc)
            await self._kill()
            self.segmenter.reset()  # half an utterance from a dead capture is not worth sending
            self._drop_early()
            if not self.running:
                return
            if time.monotonic() - started > 10:
                backoff = 1.0
            log.warning("capture stopped; restarting in %.0f s", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10.0)

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(3200)
            if not chunk:
                return
            if self.muted:
                self.segmenter.reset()
                continue
            self.feed(chunk)

    def feed(self, chunk: bytes) -> None:
        """Segment captured audio; start early recognition and queue finished utterances."""
        finals = self.segmenter.feed(chunk)
        for early in self.segmenter.take_early():
            self._start_early(early)
        for utt in finals:
            self._enqueue(utt)

    def _start_early(self, utt: Utterance) -> None:
        self._drop_early()  # the speaker went on after the last early start
        # Only with the loaded recogniser: a second per-utterance process would load a second model.
        if self.server is None or not self.server.up:
            return
        task = asyncio.create_task(self.server.transcribe(utt.pcm), name="stt-early")
        self._early = _Early(utt.pcm, task)

    def _drop_early(self) -> None:
        early, self._early = self._early, None
        if early is not None:
            early.task.cancel()

    def _enqueue(self, utt: Utterance) -> None:
        early, self._early = self._early, None
        if early is not None and early.pcm != utt.pcm:
            early.task.cancel()
            early = None
        if self._queue.full():
            dropped, _, old = self._queue.get_nowait()
            if old is not None:
                old.task.cancel()
            log.warning("transcription is behind; dropped %.1f s of audio", dropped.seconds)
        ended = time.monotonic() - utt.trailing_seconds
        self._queue.put_nowait((utt, ended, early))

    async def _transcribe_loop(self) -> None:
        while True:
            utt, ended, early = await self._queue.get()
            try:
                await self.handle(utt, ended, early)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("utterance handling failed")

    async def _recognise(self, utt: Utterance, early: _Early | None) -> tuple[str, str]:
        if early is not None:
            try:
                raw = await early.task
            except asyncio.CancelledError:
                # Only the early request was cancelled: go on. A cancel of this loop (stop()) must stop it.
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise
                raw = None
            if raw is not None:
                return raw, "early"
        if self.server is not None:
            raw = await self.server.transcribe(utt.pcm)
            if raw is not None:
                return raw, "server"
        return await transcribe_pcm(self.transcribe, utt.pcm, self.transcribe_timeout), "command"

    async def handle(self, utt: Utterance, ended: float, early: _Early | None = None) -> Result:
        """Transcribe one utterance, filter it, and pass it on. Public so tools can feed WAV files.

        `ended` is time.monotonic() at the end of speech; it goes on to on_utterance for the hub's timing.
        """
        t0 = time.monotonic()
        raw, via = await self._recognise(utt, early)
        t1 = time.monotonic()
        text, reason = filter_transcript(raw, utt.quiet)
        result = Result(
            text=text,
            raw=raw,
            reason=reason,
            seconds=utt.seconds,
            peak=utt.peak,
            floor=utt.floor,
            quiet=utt.quiet,
            cut=utt.cut,
            transcribe_seconds=t1 - t0,
            latency_seconds=t1 - ended,
            via=via,
        )
        # The other person's words stay out of the default log; --verbose shows them.
        log.info(
            "heard %d characters (%s, %.1f s audio, %.2f s to text after the wait, %.2f s after speech, %s)",
            len(raw or ""),
            reason,
            utt.seconds,
            t1 - t0,
            t1 - ended,
            via,
        )
        log.debug("heard %r", raw)
        if self.on_result is not None:
            self.on_result(result)
        if text is not None:
            await self.on_utterance(text, ended)
            if self.original is not None and self.on_original is not None and via != "command":
                own = await self.original.transcribe(utt.pcm)
                own = clean_transcript(own or "")
                if own:
                    self.on_original(text, own)
        return result


class FakeListener:
    """Same interface, no microphone. `inject` lets tests and demos push a transcript."""

    def __init__(self, cfg: Any = None, on_utterance: OnUtterance | None = None, **_: Any):
        self.on_utterance = on_utterance
        self.name = "fake"
        self.running = False
        self.muted_for: list[float] = []

    def mute(self, seconds: float) -> None:
        self.muted_for.append(seconds)

    async def start(self) -> None:
        self.running = True

    async def stop(self) -> None:
        self.running = False

    async def inject(self, text: str) -> None:
        if self.on_utterance is not None:
            await self.on_utterance(text, time.monotonic())
