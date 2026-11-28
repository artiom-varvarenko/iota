"""The voice: speech synthesis back ends, a WAV cache and playback.

Back ends share one small interface (`Backend.synthesize(text, voice, wav)`):
- `phonon`: Gradium's on-device Phonon model, run as an external command (see `phonon_command`);
- `piper`: a `piper` program or the `piper` Python module, if installed;
- `espeak`: `espeak-ng -w`, always available on the target machine;
- `CommandBackend`: any synthesiser installed outside the repo, given as an argument-list template.

Every subprocess gets an argument list; no shell is ever involved.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import wave
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from oneletter.config import REPO_ROOT, Config, TtsConfig

log = logging.getLogger(__name__)

MAX_TEXT = 1000
SYNTH_TIMEOUT = 30.0
# Env var with a JSON argument list, e.g. ["/opt/tts/say", "--out", "{wav}", "--text={text}"].
COMMAND_ENV = "ONELETTER_TTS_COMMAND"
PHONON_PROGRAM = "oneletter-phonon"
# Where the runtime set-up puts the Phonon launcher: a sibling `runtime/` folder next to the repo.
PHONON_RUNTIME = REPO_ROOT.parent / "runtime" / "tts" / "bin" / PHONON_PROGRAM
PIPER_DIRS = (
    REPO_ROOT.parent / "runtime" / "tts" / "piper" / "voices",
    Path("~/.local/share/piper/voices").expanduser(),
)

OnStart = Callable[[float], None]


class TTSError(RuntimeError):
    """Synthesis failed."""


def clean_text(text: str) -> str:
    """Strip, drop control characters, cap the length; raise ValueError when nothing is left."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text).strip()
    cleaned = " ".join(cleaned.split())[:MAX_TEXT]
    if not cleaned:
        raise ValueError("nothing to say")
    return cleaned


def wav_seconds(path: str | Path) -> float:
    """Length of a WAV file, read with the wave module."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        return w.getnframes() / rate if rate else 0.0


def fill(template: Sequence[str], **values: str) -> list[str]:
    """Replace {name} placeholders inside each argument; never splits or joins arguments.

    One pass per argument, so a value that itself contains "{wav}" or "{voice}" is never re-scanned.
    Unknown placeholders are left as they are.
    """
    out = []
    for arg in template:
        out.append(re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), arg))
    return out


async def run(argv: Sequence[str], *, stdin: bytes | None = None, timeout: float = SYNTH_TIMEOUT) -> None:
    """Run one command (argument list, no shell); raise TTSError on failure, kill it on timeout or cancel."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as e:
        raise TTSError(f"cannot start {argv[0]}: {e}") from e
    try:
        _, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-1:] if err else []
        raise TTSError(f"{Path(argv[0]).name} exited with {proc.returncode}: {' '.join(tail)}")


class Backend(Protocol):
    name: str  # short id, part of the cache key
    label: str  # what the stage page shows

    def available(self) -> bool: ...
    async def synthesize(self, text: str, voice: str, wav: Path) -> None: ...


@dataclass
class CommandBackend:
    """A synthesiser given as an argument-list template with {text}, {wav} and optionally {voice}.

    Without {text} in the template the text is written to the program's standard input.
    """

    template: list[str]
    name: str = "command"
    label: str = ""
    timeout: float = SYNTH_TIMEOUT

    def __post_init__(self) -> None:
        if not self.template or not all(isinstance(a, str) for a in self.template):
            raise ValueError("command template must be a non-empty list of strings")
        if not any("{wav}" in a for a in self.template):
            raise ValueError("command template needs a {wav} placeholder")
        self.label = self.label or Path(self.template[0]).name

    def available(self) -> bool:
        prog = self.template[0]
        return Path(prog).is_file() if os.sep in prog else shutil.which(prog) is not None

    async def synthesize(self, text: str, voice: str, wav: Path) -> None:
        # Where {text} is a whole argument, a leading space keeps text such as "-x" from being an option.
        arg_text = " " + text if text.startswith("-") and "{text}" in self.template else text
        argv = fill(self.template, text=arg_text, wav=str(wav), voice=voice)
        stdin = None if any("{text}" in a for a in self.template) else text.encode()
        await run(argv, stdin=stdin, timeout=self.timeout)


@dataclass
class EspeakBackend:
    name: str = "espeak"
    label: str = "espeak-ng"
    program: str = "espeak-ng"

    def available(self) -> bool:
        return shutil.which(self.program) is not None

    async def synthesize(self, text: str, voice: str, wav: Path) -> None:
        # A leading space keeps text such as "-x" from being read as an option.
        arg = " " + text if text.startswith("-") else text
        await run([self.program, "-v", voice or "en", "-w", str(wav), arg])


def find_piper() -> list[str] | None:
    """The command that starts Piper: a `piper` program, or this Python's `piper` module."""
    prog = shutil.which("piper")
    if prog:
        return [prog]
    import importlib.util

    if importlib.util.find_spec("piper") is not None:
        return [sys.executable, "-m", "piper"]
    return None


def find_piper_voice(voice: str) -> Path | None:
    """`voice` is an .onnx path or a voice name such as en_US-lessac-medium; 'en' picks any English voice."""
    p = Path(voice).expanduser()
    if p.suffix == ".onnx":
        return p if p.is_file() else None
    for d in PIPER_DIRS:
        if not d.is_dir():
            continue
        exact = d / f"{voice}.onnx"
        if exact.is_file():
            return exact
        if voice in ("", "en"):
            found = sorted(d.glob("en*.onnx"))
            if found:
                return found[0]
    return None


@dataclass
class PiperBackend:
    name: str = "piper"
    label: str = "Piper"
    command: list[str] | None = field(default_factory=find_piper)

    def available(self) -> bool:
        return self.command is not None

    async def synthesize(self, text: str, voice: str, wav: Path) -> None:
        if self.command is None:
            raise TTSError("piper is not installed")
        model = find_piper_voice(voice)
        if model is None:
            raise TTSError(f"no Piper voice found for {voice!r}")
        self.label = f"Piper ({model.stem})"
        # Text goes in on standard input: the old C++ piper and the new module both read it there.
        await run([*self.command, "-m", str(model), "-f", str(wav)], stdin=text.encode())


def command_from_env() -> list[str] | None:
    raw = os.environ.get(COMMAND_ENV, "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("%s is not a JSON list; ignored", COMMAND_ENV)
        return None
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        log.warning("%s must be a JSON list of strings; ignored", COMMAND_ENV)
        return None
    return value


def phonon_command(cfg: TtsConfig) -> list[str] | None:
    """The argument list for Phonon: config `command`, the env var, a launcher on PATH, or the runtime one."""
    configured = getattr(cfg, "command", None)
    if configured:
        return list(configured)
    from_env = command_from_env()
    if from_env:
        return from_env
    prog = shutil.which(PHONON_PROGRAM) or (str(PHONON_RUNTIME) if PHONON_RUNTIME.is_file() else None)
    if prog is None:
        return None
    # --text=... keeps a sentence that starts with '-' from being read as an option.
    return [prog, "--voice", "{voice}", "--out", "{wav}", "--text={text}"]


def make_backend(cfg: TtsConfig) -> Backend:
    """The configured back end if it can run here, else espeak (logged once)."""
    wanted = cfg.backend
    backend: Backend | None = None
    if wanted == "phonon":
        cmd = phonon_command(cfg)
        if cmd:
            is_phonon = Path(cmd[0]).name in (PHONON_PROGRAM, "ptts")
            backend = CommandBackend(
                cmd, name="phonon", label="Gradium Phonon (phonon-31m-en)" if is_phonon else ""
            )
    elif wanted == "piper":
        backend = PiperBackend()
    if backend is not None and backend.available():
        return backend
    if wanted != "espeak":
        log.warning("voice back end %r is not available here; using espeak-ng", wanted)
    return EspeakBackend()


def cache_key(backend: str, voice: str, text: str) -> str:
    return hashlib.sha256("\x00".join((backend, voice, text)).encode()).hexdigest()


class Speaker:
    """Synthesises with one back end (espeak as the fallback), caches WAVs and plays them one at a time."""

    def __init__(self, cfg: Config | TtsConfig, backend: Backend | None = None) -> None:
        self.cfg: TtsConfig = cfg.tts if isinstance(cfg, Config) else cfg
        self.backend: Backend = backend or make_backend(self.cfg)
        self.fallback: Backend | None = None if isinstance(self.backend, EspeakBackend) else EspeakBackend()
        self.cache_dir = Path(self.cfg.cache).expanduser()
        self._play_lock = asyncio.Lock()
        self._synth_locks: dict[str, asyncio.Lock] = {}
        self.last_synth_seconds: float | None = None  # time of the last synthesis that was not a cache hit

    @property
    def name(self) -> str:
        return self.backend.label

    def cache_path(self, backend: Backend, text: str) -> Path:
        return self.cache_dir / f"{cache_key(backend.name, self.cfg.voice, text)}.wav"

    async def _synth_with(self, backend: Backend, text: str) -> Path:
        path = self.cache_path(backend, text)
        lock = self._synth_locks.setdefault(path.name, asyncio.Lock())
        async with lock:
            if path.is_file() and path.stat().st_size > 44:
                return path
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", dir=self.cache_dir)
            os.close(fd)
            tmp = Path(tmp_name)
            try:
                start = time.perf_counter()
                await backend.synthesize(text, self.cfg.voice, tmp)
                self.last_synth_seconds = time.perf_counter() - start
                wav_seconds(tmp)  # raises if the program wrote no valid WAV
                os.replace(tmp, path)
            except (wave.Error, EOFError) as e:
                raise TTSError(f"{backend.name} wrote no valid WAV: {e}") from e
            finally:
                tmp.unlink(missing_ok=True)
            self._synth_locks.pop(path.name, None)
            return path

    async def synthesize(self, text: str) -> tuple[Path, float]:
        """The cached WAV for `text` and its length in seconds; falls back to espeak if the back end fails."""
        text = clean_text(text)
        try:
            path = await self._synth_with(self.backend, text)
        except (TTSError, TimeoutError) as e:
            if self.fallback is None:
                raise
            log.warning("voice %s failed (%s); using espeak-ng for this sentence", self.backend.name, e)
            path = await self._synth_with(self.fallback, text)
        return path, wav_seconds(path)

    async def play(self, wav: Path, seconds: float) -> None:
        template = self.cfg.play if any("{wav}" in a for a in self.cfg.play) else [*self.cfg.play, "{wav}"]
        try:
            await run(fill(template, wav=str(wav)), timeout=seconds + 10.0)
        except (TTSError, TimeoutError) as e:
            log.warning("playback failed: %s", e)

    async def say(self, text: str, on_start: OnStart | None = None) -> float:
        """Synthesise (or take from the cache) and play; returns the audio length in seconds.

        Calls made at the same time are played one after another. `on_start(seconds)` runs just before
        playback starts, so the caller can mute the microphone for exactly that long.
        """
        path, seconds = await self.synthesize(text)
        async with self._play_lock:
            if on_start is not None:
                on_start(seconds)
            await self.play(path, seconds)
        return seconds

    async def prepare(self, texts: Iterable[str]) -> int:
        """Fill the cache ahead of time; returns how many texts are ready. Failures are logged, not raised."""
        ready = 0
        for t in texts:
            try:
                await self.synthesize(t)
                ready += 1
            except (TTSError, TimeoutError, ValueError) as e:
                log.warning("could not prepare a sentence of %d characters: %s", len(t), e)
        return ready


class FakeSpeaker:
    """Records what it was asked to say; no audio. Length is a rough 15 characters per second."""

    name = "fake"

    def __init__(self, cfg: Config | TtsConfig | None = None) -> None:
        self.said: list[str] = []
        self.prepared: list[str] = []

    @staticmethod
    def seconds(text: str) -> float:
        return round(max(0.3, len(text) / 15.0), 3)

    async def say(self, text: str, on_start: OnStart | None = None) -> float:
        text = clean_text(text)
        self.said.append(text)
        secs = self.seconds(text)
        if on_start is not None:
            on_start(secs)
        return secs

    async def prepare(self, texts: Iterable[str]) -> int:
        items = [clean_text(t) for t in texts]
        self.prepared.extend(items)
        return len(items)
