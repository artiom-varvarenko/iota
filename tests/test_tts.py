"""Tests for the voice: back ends, cache, playback order, fallback. Real subprocesses, no audio device."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import wave
from pathlib import Path

import pytest

from oneletter import tts
from oneletter.config import TtsConfig
from oneletter.tts import CommandBackend, EspeakBackend, FakeSpeaker, Speaker, TTSError

# Writes a silent 16 kHz WAV of 0.1 s per word and logs each call; argv: log wav text-or-stdin.
SYNTH = r"""
import sys, wave
log, out = sys.argv[1], sys.argv[2]
text = sys.argv[3] if len(sys.argv) > 3 else sys.stdin.read()
open(log, "a").write(text + "\n")
with wave.open(out, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(b"\0\0" * 1600 * len(text.split()))
"""
# A player that logs start and end times, so overlapping playback can be detected.
PLAY = r"""
import sys, time
log, path = sys.argv[1], sys.argv[2]
open(log, "a").write(f"start {time.monotonic()} {path}\n")
time.sleep(0.15)
open(log, "a").write(f"end {time.monotonic()} {path}\n")
"""
BAD = "import sys; open(sys.argv[1], 'w').write('not a wav')"
FAIL = "import sys; sys.exit(3)"


def py(code: str, *args: str) -> list[str]:
    return [sys.executable, "-I", "-c", code, *args]


@pytest.fixture
def cfg(tmp_path: Path) -> TtsConfig:
    play_log = tmp_path / "play.log"
    return TtsConfig(
        backend="phonon", voice="en", play=py(PLAY, str(play_log), "{wav}"), cache=str(tmp_path / "c")
    )


def synth_backend(tmp_path: Path, stdin: bool = False) -> CommandBackend:
    log = str(tmp_path / "synth.log")
    template = py(SYNTH, log, "{wav}") if stdin else py(SYNTH, log, "{wav}", "{text}")
    return CommandBackend(template, name="test", label="test voice")


def synth_calls(tmp_path: Path) -> list[str]:
    p = tmp_path / "synth.log"
    return p.read_text().splitlines() if p.exists() else []


def plays(tmp_path: Path) -> list[tuple[str, float, str]]:
    p = tmp_path / "play.log"
    rows = [line.split(" ", 2) for line in p.read_text().splitlines()] if p.exists() else []
    return [(kind, float(t), wav) for kind, t, wav in rows]


def test_fill_replaces_inside_arguments_only():
    assert tts.fill(["say", "--text={text}", "{wav}"], text="a b; rm -rf /", wav="/x.wav") == [
        "say",
        "--text=a b; rm -rf /",
        "/x.wav",
    ]


def test_fill_does_not_rescan_inserted_text():
    template = ["prog", "--voice", "{voice}", "--out", "{wav}", "--text={text}", "{other}"]
    text = "path is {wav} voice {voice}"
    assert tts.fill(template, text=text, wav="/c/tmpX.wav", voice="en") == [
        "prog",
        "--voice",
        "en",
        "--out",
        "/c/tmpX.wav",
        "--text=path is {wav} voice {voice}",
        "{other}",
    ]


async def test_command_backend_guards_leading_dash_in_bare_text_argument(tmp_path):
    backend = synth_backend(tmp_path)
    await backend.synthesize("-x marks the spot", "en", tmp_path / "a.wav")
    assert synth_calls(tmp_path) == [" -x marks the spot"]


async def test_command_backend_keeps_dash_in_embedded_or_stdin_text(tmp_path):
    log = str(tmp_path / "synth.log")
    embedded = CommandBackend(py(SYNTH, log, "{wav}", "--text={text}"))
    await embedded.synthesize("-x", "en", tmp_path / "a.wav")
    await synth_backend(tmp_path, stdin=True).synthesize("-y", "en", tmp_path / "b.wav")
    assert synth_calls(tmp_path) == ["--text=-x", "-y"]


def test_clean_text():
    assert tts.clean_text("  hello\n\tthere\x07 ") == "hello there"
    assert len(tts.clean_text("a" * 5000)) == tts.MAX_TEXT
    for bad in ("", "   ", "\n\x00"):
        with pytest.raises(ValueError):
            tts.clean_text(bad)
    with pytest.raises(ValueError):
        tts.clean_text(None)  # type: ignore[arg-type]


def test_cache_key_depends_on_backend_voice_and_text():
    keys = {
        tts.cache_key("phonon", "en", "Yes."),
        tts.cache_key("espeak", "en", "Yes."),
        tts.cache_key("phonon", "de", "Yes."),
        tts.cache_key("phonon", "en", "No."),
    }
    assert len(keys) == 4
    assert tts.cache_key("a", "b", "c") == tts.cache_key("a", "b", "c")


def test_command_template_needs_wav():
    with pytest.raises(ValueError):
        CommandBackend(["say", "{text}"])
    with pytest.raises(ValueError):
        CommandBackend([])


async def test_say_returns_wave_length_and_caches(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    seconds = await speaker.say("I would like tea")
    assert seconds == pytest.approx(0.4)
    assert await speaker.say("I would like tea") == pytest.approx(0.4)
    assert synth_calls(tmp_path) == ["I would like tea"]  # second call came from the cache
    assert [k for k, _, _ in plays(tmp_path)] == ["start", "end", "start", "end"]
    cached = list(Path(cfg.cache).glob("*.wav"))
    assert len(cached) == 1
    assert cached[0].name == tts.cache_key("test", "en", "I would like tea") + ".wav"


async def test_text_on_stdin_when_template_has_no_text(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path, stdin=True))
    path, seconds = await speaker.synthesize("one two three")
    assert seconds == pytest.approx(0.3)
    assert synth_calls(tmp_path) == ["one two three"]
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000


async def test_concurrent_says_play_one_after_another(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    results = await asyncio.gather(speaker.say("first one"), speaker.say("second"), speaker.say("third x y"))
    assert results == [pytest.approx(0.2), pytest.approx(0.1), pytest.approx(0.3)]
    events = plays(tmp_path)
    assert len(events) == 6
    kinds = [k for k, _, _ in events]
    assert kinds == ["start", "end"] * 3  # never two starts in a row
    for i in range(0, 6, 2):
        assert events[i][2] == events[i + 1][2]


async def test_on_start_gets_length_before_playback(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    seen: list[tuple[float, int]] = []
    await speaker.say("a b c d e", on_start=lambda s: seen.append((s, len(plays(tmp_path)))))
    assert seen == [(pytest.approx(0.5), 0)]


async def test_prepare_fills_cache_without_playing(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    assert await speaker.prepare(["Yes.", "No.", "   ", "Thank you."]) == 3
    assert sorted(synth_calls(tmp_path)) == ["No.", "Thank you.", "Yes."]
    assert plays(tmp_path) == []
    await speaker.say("Yes.")
    assert len(synth_calls(tmp_path)) == 3


async def test_concurrent_synthesis_of_same_text_runs_once(tmp_path, cfg):
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    await asyncio.gather(*(speaker.synthesize("same words") for _ in range(4)))
    assert synth_calls(tmp_path) == ["same words"]


async def test_invalid_wav_raises_without_fallback(tmp_path, cfg):
    speaker = Speaker(cfg, backend=CommandBackend(py(BAD, "{wav}"), name="bad"))
    speaker.fallback = None
    with pytest.raises(TTSError):
        await speaker.synthesize("hello")
    assert list(Path(cfg.cache).glob("*.wav")) == []  # no broken file left in the cache


async def test_failing_backend_falls_back(tmp_path, cfg):
    speaker = Speaker(cfg, backend=CommandBackend(py(FAIL, "{wav}", "{text}"), name="broken"))
    speaker.fallback = synth_backend(tmp_path)
    assert await speaker.say("still spoken") == pytest.approx(0.2)
    assert synth_calls(tmp_path) == ["still spoken"]


async def test_missing_program_raises(tmp_path, cfg):
    speaker = Speaker(cfg, backend=CommandBackend(["/nonexistent/tts", "{wav}"], name="gone"))
    speaker.fallback = None
    with pytest.raises(TTSError):
        await speaker.synthesize("hello")


async def test_playback_failure_is_logged_not_raised(tmp_path, cfg):
    cfg.play = ["/nonexistent/player", "{wav}"]
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    assert await speaker.say("hello there") == pytest.approx(0.2)


async def test_play_template_without_wav_gets_path_appended(tmp_path, cfg):
    cfg.play = py(PLAY, str(tmp_path / "play.log"))
    speaker = Speaker(cfg, backend=synth_backend(tmp_path))
    await speaker.say("hello")
    assert plays(tmp_path)[0][2].endswith(".wav")


async def test_cancel_kills_the_process(tmp_path, cfg):
    slow = CommandBackend(py("import time; time.sleep(30)", "{wav}"), name="slow")
    speaker = Speaker(cfg, backend=slow)
    task = asyncio.create_task(speaker.synthesize("hello"))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)


def test_make_backend_falls_back_to_espeak(monkeypatch, tmp_path):
    monkeypatch.delenv(tts.COMMAND_ENV, raising=False)
    monkeypatch.setattr(tts, "PHONON_RUNTIME", tmp_path / "missing")
    monkeypatch.setattr(tts.shutil, "which", lambda name: None)
    assert isinstance(tts.make_backend(TtsConfig(backend="phonon")), EspeakBackend)
    monkeypatch.setattr(tts, "find_piper", lambda: None)
    assert isinstance(tts.make_backend(TtsConfig(backend="piper")), EspeakBackend)


def test_phonon_from_env_command(monkeypatch, tmp_path):
    template = py(SYNTH, str(tmp_path / "l"), "{wav}", "{text}")
    monkeypatch.setenv(tts.COMMAND_ENV, json.dumps(template))
    backend = tts.make_backend(TtsConfig(backend="phonon"))
    assert isinstance(backend, CommandBackend)
    assert backend.template == template
    monkeypatch.setenv(tts.COMMAND_ENV, "not json")
    assert tts.command_from_env() is None
    monkeypatch.setenv(tts.COMMAND_ENV, json.dumps({"a": 1}))
    assert tts.command_from_env() is None


def test_phonon_launcher_template(monkeypatch, tmp_path):
    monkeypatch.delenv(tts.COMMAND_ENV, raising=False)
    launcher = tmp_path / tts.PHONON_PROGRAM
    launcher.write_text("")
    monkeypatch.setattr(tts, "PHONON_RUNTIME", launcher)
    monkeypatch.setattr(tts.shutil, "which", lambda name: None)
    cmd = tts.phonon_command(TtsConfig(backend="phonon"))
    assert cmd == [str(launcher), "--voice", "{voice}", "--out", "{wav}", "--text={text}"]


def test_piper_voice_lookup(monkeypatch, tmp_path):
    (tmp_path / "en_US-lessac-medium.onnx").write_text("")
    monkeypatch.setattr(tts, "PIPER_DIRS", (tmp_path,))
    assert tts.find_piper_voice("en") == tmp_path / "en_US-lessac-medium.onnx"
    assert tts.find_piper_voice("en_US-lessac-medium") == tmp_path / "en_US-lessac-medium.onnx"
    assert tts.find_piper_voice("de_DE-x") is None
    assert tts.find_piper_voice(str(tmp_path / "en_US-lessac-medium.onnx")) is not None


async def test_fake_speaker():
    fake = FakeSpeaker()
    starts: list[float] = []
    secs = await fake.say("  Yes. ", on_start=starts.append)
    assert fake.said == ["Yes."]
    assert starts == [secs] and secs > 0
    assert await fake.prepare(["No.", "Thank you."]) == 2
    assert fake.prepared == ["No.", "Thank you."]
    with pytest.raises(ValueError):
        await fake.say("")


@pytest.mark.skipif(shutil.which("espeak-ng") is None, reason="espeak-ng not installed")
async def test_espeak_real(tmp_path, cfg):
    speaker = Speaker(cfg, backend=EspeakBackend())
    path, seconds = await speaker.synthesize("-hello there")
    assert 0.3 < seconds < 5.0
    assert path.stat().st_size > 1000
