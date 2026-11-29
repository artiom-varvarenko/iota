"""Listening: segmentation on synthetic audio, transcript parsing, the phantom filter, the listener."""

from __future__ import annotations

import array
import asyncio
import math
import random
import sys
from pathlib import Path

import pytest

from oneletter import config
from oneletter.stt import (
    RATE,
    FakeListener,
    Listener,
    Segmenter,
    clean_transcript,
    filter_transcript,
    is_phantom,
    parse_transcript,
    read_wav,
    rms,
    write_wav,
)


def silence(seconds: float, level: float = 30.0, seed: int = 1) -> bytes:
    """Low room noise rather than digital zero, so the floor is realistic."""
    rnd = random.Random(seed)  # noqa: S311  (test noise, not security)
    n = int(RATE * seconds)
    a = array.array("h", (int(rnd.gauss(0, level)) for _ in range(n)))
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


def tone(seconds: float, amp: float = 8000.0, freq: float = 220.0) -> bytes:
    n = int(RATE * seconds)
    a = array.array("h", (int(amp * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n)))
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


@pytest.fixture(autouse=True)
def _no_real_server(monkeypatch: pytest.MonkeyPatch) -> None:
    # A recogniser server running on this laptop must not answer the tests.
    monkeypatch.setenv("ONELETTER_STT_SERVER", "")


def seg(**kw) -> Segmenter:
    return Segmenter(min_seconds=0.5, max_seconds=12.0, silence_seconds=0.7, **kw)


# --- loudness -----------------------------------------------------------------------------------------------


def test_rms_of_sine_and_silence() -> None:
    assert rms(b"") == 0.0
    assert rms(b"\x00\x00" * 100) == 0.0
    assert rms(tone(0.1, amp=10000)) == pytest.approx(10000 / math.sqrt(2), rel=0.02)
    assert rms(b"\x00\x00\x01") == 0.0  # odd trailing byte ignored


# --- segmentation -------------------------------------------------------------------------------------------


def test_silence_gives_nothing() -> None:
    s = seg()
    assert s.feed(silence(5.0)) == []
    assert s.flush() == []
    assert 10 < s.floor < 60


def test_one_burst_is_one_utterance_with_preroll() -> None:
    s = seg()
    out = s.feed(silence(1.0) + tone(1.0) + silence(1.5))
    assert len(out) == 1
    u = out[0]
    assert not u.cut and not u.quiet
    assert u.speech_seconds == pytest.approx(1.0, abs=0.06)
    # 0.2 s pre-roll before the tone and at most 0.2 s of tail after it.
    assert 1.3 <= u.seconds <= 1.45
    assert u.pcm[:640] != tone(0.02)  # starts with room noise, not the tone
    assert len(u.pcm) == int(u.seconds * RATE) * 2


def test_two_bursts_with_a_long_gap_are_two_utterances() -> None:
    s = seg()
    out = s.feed(silence(1.0) + tone(0.8) + silence(1.2) + tone(0.9) + silence(1.0))
    assert len(out) == 2


def test_a_short_pause_does_not_split() -> None:
    s = seg()
    out = s.feed(silence(1.0) + tone(0.6) + silence(0.3) + tone(0.6) + silence(1.0))
    assert len(out) == 1
    assert out[0].speech_seconds == pytest.approx(1.5, abs=0.08)


def test_too_short_bursts_are_dropped() -> None:
    s = seg()
    # 100 ms never starts (needs 150 ms); 300 ms starts but is under the 0.5 s minimum.
    assert s.feed(silence(1.0) + tone(0.1) + silence(1.0) + tone(0.3) + silence(1.0)) == []


def test_long_burst_is_cut_at_the_maximum() -> None:
    s = Segmenter(min_seconds=0.5, max_seconds=2.0, silence_seconds=0.7)
    out = s.feed(silence(1.0) + tone(5.0) + silence(1.0))
    assert len(out) >= 2
    assert out[0].cut
    assert out[0].seconds == pytest.approx(2.0, abs=0.03)
    assert sum(u.speech_seconds for u in out) > 4.0


def test_floor_adapts_to_a_louder_room() -> None:
    s = seg()
    s.feed(silence(3.0, level=30))
    quiet_floor = s.floor
    # A fan comes on: steady noise ten times louder. After a few seconds it is the new floor, not speech.
    out = s.feed(silence(8.0, level=300, seed=2))
    assert s.floor > 5 * quiet_floor
    assert out == [] or all(u.quiet for u in out)
    # Speech well above the new floor is still found.
    out = s.feed(tone(1.0, amp=12000) + silence(1.5, level=300, seed=3))
    assert len(out) == 1 and not out[0].quiet


def test_quiet_burst_is_marked_quiet() -> None:
    s = seg()
    out = s.feed(silence(1.0, level=100) + tone(1.0, amp=700) + silence(1.5, level=100))
    assert len(out) == 1
    assert out[0].quiet


def test_feeding_in_odd_chunks_gives_the_same_result() -> None:
    audio = silence(1.0) + tone(1.0) + silence(1.5)
    whole = seg().feed(audio)
    s = seg()
    parts = []
    for i in range(0, len(audio), 777):
        parts += s.feed(audio[i : i + 777])
    assert [u.pcm for u in parts] == [u.pcm for u in whole]


def test_flush_returns_speech_in_progress_and_reset_drops_it() -> None:
    s = seg()
    s.feed(silence(1.0) + tone(1.0))
    assert s.speaking
    assert len(s.flush()) == 1
    s.feed(silence(1.0) + tone(1.0))
    s.reset()
    assert not s.speaking and s.flush() == []


# --- parsing ------------------------------------------------------------------------------------------------

VOXTYPE_STDOUT = (
    'Loading audio file: "test16k.wav"\n'
    "Audio format: 16000 Hz, 1 channel(s), Int\n"
    "Processing 46191 samples (2.89s)...\n"
    "\x1b[2m2026-11-28T22:08:25.680841Z\x1b[0m \x1b[32m INFO\x1b[0m Using local whisper transcription mode\n"
    "\x1b[2m2026-11-28T22:08:26.628352Z\x1b[0m \x1b[32m INFO\x1b[0m Model loaded in 0.95s\n"
    '\x1b[2m2026-11-28T22:08:27.371180Z\x1b[0m \x1b[32m INFO\x1b[0m Transcription completed: "Do you"\n'
    "\x1b[2m2026-11-28T22:08:27.371180Z\x1b[0m \x1b[33m WARN\x1b[0m something odd\n"
    "\n"
    "Do you want something to drink? Tea or coffee?\n"
)


def test_parse_real_voxtype_output() -> None:
    assert parse_transcript(VOXTYPE_STDOUT) == "Do you want something to drink? Tea or coffee?"


def test_parse_joins_lines_and_handles_empty() -> None:
    assert parse_transcript("  hello there\nhow are you  \n") == "hello there how are you"
    assert parse_transcript("") == ""
    assert parse_transcript("Loading audio file: x\nProcessing 10 samples\n\n") == ""
    assert parse_transcript("whisper_init: x\nggml_vulkan: y\nfine\n") == "fine"


def test_parse_keeps_words_that_merely_contain_log_words() -> None:
    assert parse_transcript("Information about the warning\n") == "Information about the warning"


def test_clean_removes_tags_and_caps_length() -> None:
    assert clean_transcript("[BLANK_AUDIO]") == ""
    assert clean_transcript(" (music)  hello   [laughs] world ") == "hello world"
    long = "word " * 100
    out = clean_transcript(long)
    assert len(out) <= 300 and out.endswith("word")


# --- phantom filter -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["Thank you.", "you", "You", "Thanks for watching!", "Bye.", "thank you"])
def test_phantoms_dropped_when_quiet(text: str) -> None:
    assert is_phantom(text, quiet=True)
    assert filter_transcript(text, quiet=True) == (None, "phantom")


@pytest.mark.parametrize("text", ["Thank you.", "you"])
def test_phantom_words_kept_when_loud(text: str) -> None:
    assert filter_transcript(text, quiet=False) == (text, "ok")


@pytest.mark.parametrize("raw", ["", "   ", "[BLANK_AUDIO]", "(silence)", "...", "♪♪"])
def test_empty_results_dropped_even_when_loud(raw: str) -> None:
    assert filter_transcript(raw, quiet=False) == (None, "empty")


def test_real_sentence_kept_when_quiet() -> None:
    assert filter_transcript("Do you want tea?", quiet=True) == ("Do you want tea?", "ok")


# --- WAV and the listener -----------------------------------------------------------------------------------


def test_wav_round_trip(tmp_path: Path) -> None:
    pcm = tone(0.5)
    write_wav(tmp_path / "a.wav", pcm)
    assert read_wav(tmp_path / "a.wav") == pcm


def _script(tmp_path: Path, name: str, body: str) -> str:
    p = tmp_path / name
    p.write_text(f"#!{sys.executable}\nimport sys\n{body}\n")
    p.chmod(0o755)
    return str(p)


def _cfg(capture: list[str], transcribe: list[str]) -> config.Config:
    cfg = config.load(None)
    cfg.stt.capture = capture
    cfg.stt.transcribe = transcribe
    return cfg


async def test_listener_end_to_end_with_fake_commands(tmp_path: Path) -> None:
    audio = tmp_path / "audio.raw"
    audio.write_bytes(silence(1.0) + tone(1.0) + silence(1.0) + tone(0.8, amp=700) + silence(1.2))
    capture = _script(tmp_path, "cap.py", f"sys.stdout.buffer.write(open({str(audio)!r}, 'rb').read())")
    # The fake recogniser checks it got a real WAV, prints log lines and then a transcript; the quiet
    # second burst gets Whisper's favourite phantom.
    transcribe = _script(
        tmp_path,
        "tr.py",
        "import wave\n"
        "w = wave.open(sys.argv[1]); n = w.getnframes(); w.close()\n"
        "print('Loading audio file: x'); print('\\x1b[32m INFO\\x1b[0m loaded')\n"
        "print('Do you want tea?' if n > 21000 else 'Thank you.')",
    )
    heard: list[str] = []
    results = []

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        heard.append(text)

    listener = Listener(_cfg([capture], [transcribe, "{wav}"]), on_utterance, on_result=results.append)
    await listener.start()
    for _ in range(100):
        if len(results) >= 2:
            break
        await asyncio.sleep(0.05)
    await listener.stop()
    assert heard == ["Do you want tea?"]
    assert [r.reason for r in results] == ["ok", "phantom"]
    assert results[0].transcribe_seconds > 0


async def test_listener_keeps_heard_words_out_of_the_default_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging
    import time

    from oneletter.stt import Utterance

    transcribe = _script(tmp_path, "tr.py", "print('The biopsy came back positive.')")

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        pass

    listener = Listener(_cfg(["true"], [transcribe, "{wav}"]), on_utterance)
    utt = Utterance(
        pcm=tone(1.0), seconds=1.0, speech_seconds=1.0, peak=8000.0, floor=30.0, cut=False, quiet=False
    )
    with caplog.at_level(logging.INFO, logger="oneletter.stt"):
        result = await listener.handle(utt, time.monotonic())
    assert result.text is not None and "biopsy" in result.text
    assert "biopsy" not in caplog.text
    assert "heard 30 characters" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="oneletter.stt"):
        await listener.handle(utt, time.monotonic())
    assert "biopsy" in caplog.text  # visible with --verbose only


async def test_listener_accepts_stt_section_and_stops_on_missing_command(tmp_path: Path) -> None:
    cfg = _cfg([str(tmp_path / "no-such-recorder")], ["true", "{wav}"])

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        raise AssertionError(text)

    listener = Listener(cfg.stt, on_utterance)
    await listener.start()
    await asyncio.sleep(0.2)
    assert not listener.running
    await listener.stop()


async def test_transcribe_failure_gives_no_utterance(tmp_path: Path) -> None:
    transcribe = _script(tmp_path, "bad.py", "print('partial'); sys.exit(3)")
    called: list[str] = []

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        called.append(text)

    listener = Listener(_cfg(["true"], [transcribe, "{wav}"]), on_utterance)
    utt = seg().feed(silence(1.0) + tone(1.0) + silence(1.5))[0]
    r = await listener.handle(utt, 0.0)
    assert r.reason == "empty" and called == []


def test_mute_resets_segmenter_and_sets_window() -> None:
    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        return None

    listener = Listener(config.load(None), on_utterance)
    listener.segmenter.feed(silence(1.0) + tone(0.5))
    assert listener.segmenter.speaking
    listener.mute(1.5)
    assert listener.muted and not listener.segmenter.speaking
    listener.mute(0.0)  # a shorter mute never shortens a longer one
    assert listener.muted


async def test_fake_listener() -> None:
    got: list[str] = []

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        got.append(text)

    fake = FakeListener(config.load(None), on_utterance)
    await fake.start()
    fake.mute(2.0)
    await fake.inject("hello")
    await fake.stop()
    assert got == ["hello"] and fake.muted_for == [2.0] and not fake.running


async def test_missing_recogniser_gives_empty_transcript(tmp_path: Path) -> None:
    from oneletter.stt import run_transcribe

    assert await run_transcribe([str(tmp_path / "no-such-whisper"), "{wav}"], "x.wav") == ""


async def test_stop_kills_a_slow_recogniser(tmp_path: Path) -> None:
    slow = _script(tmp_path, "slow.py", "import time\ntime.sleep(30)")

    async def on_utterance(text: str, ended_at: float | None = None) -> None:
        raise AssertionError(text)

    listener = Listener(_cfg(["true"], [slow, "{wav}"]), on_utterance)
    utt = seg().feed(silence(1.0) + tone(1.0) + silence(1.5))[0]
    task = asyncio.create_task(listener.handle(utt, 0.0))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3.0)


# --- the loaded recogniser and the early start --------------------------------------------------------------


def test_early_offer_has_the_final_audio() -> None:
    s = seg(early_seconds=0.3)
    finals = s.feed(silence(1.0) + tone(1.0) + silence(0.4))
    early = s.take_early()
    assert finals == [] and len(early) == 1
    final = s.feed(silence(0.5))
    assert len(final) == 1 and final[0].pcm == early[0].pcm
    assert final[0].trailing_seconds == pytest.approx(0.7)
    assert early[0].trailing_seconds == pytest.approx(0.3)
    assert s.take_early() == []


def test_early_offer_is_stale_when_speech_resumes() -> None:
    s = seg(early_seconds=0.3)
    s.feed(silence(1.0) + tone(1.0) + silence(0.4))
    first = s.take_early()
    final = s.feed(tone(0.6) + silence(1.0))
    assert len(final) == 1 and final[0].pcm != first[0].pcm


def test_server_url_only_local(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from oneletter.stt import DEFAULT_SERVER, server_url

    monkeypatch.delenv("ONELETTER_STT_SERVER")
    assert server_url(SimpleNamespace()) == DEFAULT_SERVER
    assert server_url(SimpleNamespace(server="http://127.0.0.1:9/")) == "http://127.0.0.1:9"
    assert server_url(SimpleNamespace(server="http://example.com:8085")) == ""
    monkeypatch.setenv("ONELETTER_STT_SERVER", "")
    assert server_url(SimpleNamespace(server="http://127.0.0.1:9")) == ""


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:1@example.com",
        "http://localhost:80@10.0.0.5",
        "http://user@127.0.0.1:8085",
        "https://127.0.0.1:8085",
        "http://127.0.0.1",
        "http://127.0.0.1.example.com:8085",
    ],
)
def test_server_url_refuses_hidden_or_remote_hosts(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    from types import SimpleNamespace

    from oneletter.stt import server_url

    monkeypatch.delenv("ONELETTER_STT_SERVER", raising=False)
    assert server_url(SimpleNamespace(server=url)) == ""
    monkeypatch.setenv("ONELETTER_STT_SERVER", url)
    assert server_url(SimpleNamespace()) == ""


def test_server_url_accepts_local_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from oneletter.stt import server_url

    monkeypatch.delenv("ONELETTER_STT_SERVER", raising=False)
    for url in ("http://localhost:8085", "http://[::1]:8085", "http://127.0.0.1:8085"):
        assert server_url(SimpleNamespace(server=url)) == url


async def _fake_server(answer: str, delay: float = 0.0):
    from aiohttp import web

    calls: list[int] = []

    async def inference(request: web.Request) -> web.Response:
        form = await request.post()
        data = form["file"].file.read()
        assert data[:4] == b"RIFF"
        calls.append(len(data))
        await asyncio.sleep(delay)
        return web.json_response({"text": answer})

    app = web.Application()
    app.router.add_post("/inference", inference)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001
    return runner, f"http://127.0.0.1:{port}", calls


async def test_listener_uses_the_server_and_starts_early(tmp_path: Path) -> None:
    runner, url, calls = await _fake_server(" Tea or coffee?\n")
    never = _script(tmp_path, "never.py", "raise SystemExit('the command must not run')")
    heard: list[tuple[str, float]] = []
    results = []

    async def on_utterance(text: str, ended_at: float) -> None:
        heard.append((text, ended_at))

    listener = Listener(_cfg(["true"], [never, "{wav}"]), on_utterance, on_result=results.append, server=url)
    try:
        listener.feed(silence(1.0) + tone(1.0) + silence(0.4))  # early start here
        await asyncio.sleep(0.2)
        assert len(calls) == 1
        listener.feed(silence(0.5))  # the full wait is over: the early transcript is used
        utt, ended, early = listener._queue.get_nowait()  # noqa: SLF001
        assert early is not None
        await listener.handle(utt, ended, early)
        assert [h[0] for h in heard] == ["Tea or coffee?"]
        assert len(calls) == 1 and results[0].via == "early"
        assert results[0].latency_seconds >= results[0].transcribe_seconds
    finally:
        await listener.stop()
        await runner.cleanup()


async def test_stop_during_early_recognition_returns_and_delivers_nothing(tmp_path: Path) -> None:
    transcribe = _script(tmp_path, "tr.py", "print('from command')")
    got: list[str] = []

    async def on_utterance(text: str, ended_at: float) -> None:
        got.append(text)

    listener = Listener(_cfg(["true"], [transcribe, "{wav}"]), on_utterance, server="")
    from oneletter.stt import _Early

    async def slow() -> str:
        await asyncio.sleep(5)
        return "too late"

    utt = seg().feed(silence(1.0) + tone(1.0) + silence(1.5))[0]
    early = _Early(utt.pcm, asyncio.create_task(slow()))
    listener._queue.put_nowait((utt, 0.0, early))  # noqa: SLF001
    await listener.start(capture=False)
    await asyncio.sleep(0.1)  # the loop now waits on the early request
    await asyncio.wait_for(listener.stop(), 2.0)
    await asyncio.sleep(0.3)
    assert got == []
    assert early.task.cancelled()


async def test_listener_falls_back_to_the_command_when_the_server_is_down(tmp_path: Path) -> None:
    transcribe = _script(tmp_path, "tr.py", "print('Do you want tea?')")
    got: list[str] = []

    async def on_utterance(text: str, ended_at: float) -> None:
        got.append(text)

    # Port 9 (discard) is not listening here: the connection is refused at once.
    listener = Listener(_cfg(["true"], [transcribe, "{wav}"]), on_utterance, server="http://127.0.0.1:9")
    utt = seg().feed(silence(1.0) + tone(1.0) + silence(1.5))[0]
    r = await listener.handle(utt, 0.0)
    assert got == ["Do you want tea?"] and r.via == "command"
    assert listener.server is not None and not listener.server.up
    await listener.stop()


async def test_the_server_is_asked_again_when_it_dropped_the_connection() -> None:
    # whisper-server closes idle connections after 5 s; a request on such a connection must not send the
    # listener to the slow per-utterance command for 20 s.
    from aiohttp import web

    from oneletter.stt import WhisperServer

    dropped: list[int] = []

    async def inference(request: web.Request) -> web.Response:
        await request.post()
        if not dropped:
            dropped.append(1)
            assert request.transport is not None
            request.transport.close()
            return web.Response()
        return web.json_response({"text": " Small or large?\n"})

    app = web.Application()
    app.router.add_post("/inference", inference)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001
    server = WhisperServer(f"http://127.0.0.1:{port}", timeout=2.0)
    try:
        assert await server.transcribe(b"\x00\x00" * 1600) == "Small or large?"
        assert server.up
    finally:
        await server.close()
        await runner.cleanup()
