"""tools/record_session.py against a fake hub: it records every state with times, plays and logs the beep,
never sends anything, and reconnects when the hub restarts."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import sys
import wave
from pathlib import Path

import pytest
from aiohttp import WSMsgType, web

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("record_session", ROOT / "tools" / "record_session.py")
assert _spec and _spec.loader
rs = importlib.util.module_from_spec(_spec)
sys.modules["record_session"] = rs
_spec.loader.exec_module(rs)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def state(n: int, **extra: object) -> dict:
    base = {
        "heard": None,
        "typed": [],
        "suggestions": [],
        "speaking": None,
        "version": n,
        "glasses": {
            "driver": "sim",
            "connected": False,
            "lines": [],
            "scene": [{"t": "text", "x": 0, "y": 0}],
        },
        "timing": {"speak_ms": None},
    }
    base.update(extra)
    return base


class FakeHub:
    """A /ws endpoint that sends hello and the given states, then holds the socket open (or closes it)."""

    def __init__(self, port: int, states: list[dict], close_after: bool = False) -> None:
        self.port = port
        self.states = states
        self.close_after = close_after
        self.received: list[object] = []  # every frame a client sent: must stay empty
        self.connections = 0
        self.runner: web.AppRunner | None = None
        self.open: set[web.WebSocketResponse] = set()

    async def ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.open.add(ws)
        self.connections += 1
        await ws.send_str(
            json.dumps({"type": "hello", "app": "One Letter", "quick": [], "keyboard": "qwerty"})
        )
        for st in self.states:
            await ws.send_str(json.dumps({"type": "state", "state": st}))
            await asyncio.sleep(0.01)
        if self.close_after:
            await ws.close()
            return ws
        async for msg in ws:
            if msg.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                self.received.append(msg.data)
        return ws

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self.ws)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    async def stop(self) -> None:
        # Like the real hub's shutdown (close_pages): every page gets a close frame, code 1001.
        for ws in list(self.open):
            await ws.close(code=1001, message=b"server shutting down")
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


async def wait_for(cond, timeout: float = 5.0) -> None:  # noqa: ANN001
    deadline = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


# A play command that checks it was handed a valid WAV of the beep's length, then exits.
CHECK_WAV = [
    sys.executable,
    "-c",
    "import sys, wave; w = wave.open(sys.argv[1]); "
    "assert w.getframerate() == 48000 and w.getnchannels() == 1; "
    "assert abs(w.getnframes() / 48000 - 1.05) < 0.002",
    "{wav}",
]


def test_beep_wav_matches_the_sync_mark(tmp_path: Path) -> None:
    path = tmp_path / "b.wav"
    seconds = rs.write_beep(path)
    assert abs(seconds - 1.05) < 1e-6  # 0.05 + 0.40 + 0.15 + 0.40 + 0.05
    with wave.open(str(path)) as w:
        frames = w.readframes(w.getnframes())
    x = [int.from_bytes(frames[i : i + 2], "little", signed=True) for i in range(0, len(frames), 2)]
    sr = 48000
    assert max(abs(v) for v in x[: int(0.05 * sr)]) == 0  # silent lead
    gap = x[int(0.45 * sr) + 10 : int(0.60 * sr) - 10]
    assert max(abs(v) for v in gap) == 0  # silent gap
    assert max(abs(v) for v in x[int(0.1 * sr) : int(0.4 * sr)]) > 0.6 * 32767  # loud chirp


def test_play_template_follows_the_app_rule() -> None:
    assert rs.play_template(["pw-play"]) == ["pw-play", "{wav}"]
    assert rs.play_template(["aplay", "-q", "{wav}"]) == ["aplay", "-q", "{wav}"]


def test_token_is_sent_but_not_written() -> None:
    url = rs.with_token("ws://10.0.0.2:8765/ws", "secret")
    assert url == "ws://10.0.0.2:8765/ws?t=secret"
    assert rs.without_query(url) == "ws://10.0.0.2:8765/ws"


async def test_records_states_and_beep_and_never_sends(tmp_path: Path) -> None:
    port = free_port()
    hub = FakeHub(port, [state(1), state(2, typed=["t"]), state(3, typed=["t", "c"])])
    await hub.start()
    out = tmp_path / "take.jsonl"
    rec = rs.Recorder(rs.hub_url("127.0.0.1", port), out, CHECK_WAV, quiet=True)
    rec.open()
    task = asyncio.ensure_future(rec.run())
    try:
        await wait_for(lambda: rec.states == 3)
        result = await rec.beep("S03 take 2")
        assert result["rc"] == 0
        rec.marker("she asks")
    finally:
        rec.stopping.set()
        await task
        rec.close()
        await hub.stop()
    assert hub.received == []  # the recorder never sent a frame
    recs = read(out)
    kinds = [r["kind"] for r in recs]
    assert kinds[0] == "start" and kinds[-1] == "end"
    assert kinds.count("state") == 3 and "hello" in kinds and "connect" in kinds
    start = recs[0]
    assert start["format"] == "oneletter-session" and start["beep"]["f0"] == 2000.0
    assert start["play"][-1] == "{wav}"
    states = [r for r in recs if r["kind"] == "state"]
    assert [s["n"] for s in states] == [1, 2, 3]
    assert states[2]["state"]["typed"] == ["t", "c"]
    assert states[0]["state"]["glasses"]["scene"] == [{"t": "text", "x": 0, "y": 0}]  # the draw list, as sent
    walls = [r["wall"] for r in recs]
    monos = [r["mono"] for r in recs]
    assert walls == sorted(walls) and monos == sorted(monos)
    beep = next(r for r in recs if r["kind"] == "beep")
    assert beep["label"] == "S03 take 2" and beep["mark_at"] == 0.05
    assert abs(beep["chirp_wall"] - (beep["wall"] + 0.05)) < 0.002
    end = next(r for r in recs if r["kind"] == "beep_end")
    assert end["rc"] == 0 and end["mono"] >= beep["mono"]
    assert any(r["kind"] == "marker" and r["text"] == "she asks" for r in recs)
    assert recs[-1]["states"] == 3 and recs[-1]["beeps"] == 1
    assert not list(tmp_path.glob("*.wav"))  # nothing but the session file next to it


async def test_reconnects_after_the_hub_restarts(tmp_path: Path) -> None:
    port = free_port()
    out = tmp_path / "take.jsonl"
    first = FakeHub(port, [state(1)])
    await first.start()
    rec = rs.Recorder(rs.hub_url("127.0.0.1", port), out, CHECK_WAV, quiet=True)
    rec.open()
    task = asyncio.ensure_future(rec.run())
    try:
        await wait_for(lambda: rec.states == 1)
        await first.stop()  # the hub goes away
        await wait_for(lambda: not rec.connected.is_set())
        await asyncio.sleep(0.5)  # a retry or two fails while it is down
        second = FakeHub(port, [state(7, typed=["s"])])
        await second.start()
        try:
            await wait_for(lambda: rec.states == 2, timeout=10.0)
        finally:
            rec.stopping.set()
            await task
            await second.stop()
    finally:
        rec.stopping.set()
        rec.close()
    recs = read(out)
    kinds = [r["kind"] for r in recs]
    assert kinds.count("connect") == 2 and kinds.count("disconnect") == 2  # dropped, then stopped
    assert [r["state"]["version"] for r in recs if r["kind"] == "state"] == [1, 7]
    assert first.received == [] and second.received == []


async def test_refuses_to_overwrite_a_take(tmp_path: Path) -> None:
    out = tmp_path / "take.jsonl"
    out.write_text("{}\n")
    rec = rs.Recorder("ws://127.0.0.1:1/ws", out, CHECK_WAV, quiet=True)
    with pytest.raises(FileExistsError):
        rec.open()


async def test_failed_player_is_logged_not_fatal(tmp_path: Path) -> None:
    out = tmp_path / "take.jsonl"
    rec = rs.Recorder("ws://127.0.0.1:1/ws", out, ["/nonexistent/player", "{wav}"], quiet=True)
    rec.open()
    result = await rec.beep()
    rec.close()
    assert result["rc"] is None
    end = next(r for r in read(out) if r["kind"] == "beep_end")
    assert end["rc"] is None and end["error"]


def test_voice_start_and_end_from_the_state_stream() -> None:
    v = rs.VoiceTracker()
    assert v.feed({"speaking": None, "timing": {"speak_ms": 40}}) == []
    # taken for playback; the voice is still being made: approximate start, refined when speak_ms arrives
    assert v.feed({"speaking": "Coffee", "timing": {"speak_ms": 40}}) == [
        {"event": "start", "text": "Coffee", "approx": True}
    ]
    assert v.feed({"speaking": "Coffee", "timing": {"speak_ms": 180}}) == [
        {"event": "start", "text": "Coffee", "speak_ms": 180, "refines": True}
    ]
    assert v.feed({"speaking": "Coffee", "timing": {"speak_ms": 180}}) == []
    assert v.feed({"speaking": None, "timing": {"speak_ms": 180}}) == [{"event": "end", "text": "Coffee"}]
    # prepared audio: the report comes in the same frame as the text
    assert v.feed({"speaking": "Yes.", "timing": {"speak_ms": 3}}) == [
        {"event": "start", "text": "Yes.", "speak_ms": 3}
    ]
    # one line straight after another
    assert v.feed({"speaking": "No.", "timing": {"speak_ms": 3}}) == [
        {"event": "end", "text": "Yes."},
        {"event": "start", "text": "No.", "approx": True},
    ]
