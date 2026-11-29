"""The Glassly driver without a radio: finding the arms, forgetting one arm's address, refused scenes."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from oneletter.glasses import cfwproto as p
from oneletter.glasses import g1cfw

ONLY_R = {"r": ("devR", "Even G1_47_R_DDDDDD", -60)}
BOTH = {**ONLY_R, "l": ("devL", "Even G1_47_L_CCCCCC", -60)}


def _fake_scan(monkeypatch: pytest.MonkeyPatch, seen: dict) -> list[int]:
    calls: list[int] = []

    async def scan(seconds: float = 0, channel: str | None = None) -> dict:
        calls.append(1)
        return dict(seen)

    monkeypatch.setattr(g1cfw, "scan", scan)
    return calls


async def test_one_arm_on_the_named_channel_is_used_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_scan(monkeypatch, ONLY_R)
    glasses = g1cfw.G1Cfw(channel="47", scan_seconds=0.01)
    assert await glasses._locate("R") == "devR"
    with pytest.raises(ConnectionError, match="only one arm found on channel 47"):
        await glasses._locate("L")
    assert await glasses._locate("R") == "devR"  # cached: no new scan for the arm that is there
    assert len(calls) == 2


async def test_a_lone_arm_is_not_used_without_a_named_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_scan(monkeypatch, ONLY_R)
    glasses = g1cfw.G1Cfw(channel=None, scan_seconds=0.01)
    with pytest.raises(ConnectionError, match="only one arm found"):
        await glasses._locate("R")


async def test_failures_of_one_arm_forget_only_its_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_scan(monkeypatch, BOTH)
    monkeypatch.setattr(g1cfw, "BACKOFF_START", 0.0)
    glasses = g1cfw.G1Cfw(channel="47", scan_seconds=0.01)
    assert await glasses._locate("L") == "devL"
    failed: list[str] = []

    async def session(arm: Any, device: Any) -> None:
        failed.append(device)
        if len(failed) >= g1cfw.FORGET_AFTER:
            glasses._stopping = True
        raise ConnectionError("gone")

    monkeypatch.setattr(glasses, "_session", session)
    await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert glasses._pair is not None and "L" not in glasses._pair and glasses._pair["R"] == "devR"


class _RefusingLink:
    revision = 56

    def __init__(self, statuses: list[int]) -> None:
        self.statuses = statuses
        self.sent = 0

    async def send_message(self, message: bytes, once: bool = False) -> int:
        self.sent += 1
        return self.statuses.pop(0) if self.statuses else p.OK


async def test_a_refused_scene_is_drawn_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(g1cfw, "RETRY_DELAY", 0.01)
    glasses = g1cfw.G1Cfw(channel="47")
    arm = glasses._arms["R"]
    scene = [{"t": "fill", "x": 0, "y": 0, "w": 640, "h": 200, "level": 0}]
    await glasses.show_scene(scene)
    link = _RefusingLink([p.BAD_SEQUENCE])
    arm.wake.clear()
    await glasses._push(arm, link)  # type: ignore[arg-type]
    assert arm.last_scene is None and not arm.wake.is_set()
    await asyncio.wait_for(arm.wake.wait(), 1.0)  # the retry is scheduled
    arm.wake.clear()
    await glasses._push(arm, link)  # type: ignore[arg-type]
    assert arm.last_scene == scene and link.sent == 2 and arm.refused == 0


async def test_a_scene_always_refused_is_retried_a_few_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(g1cfw, "RETRY_DELAY", 0.0)
    glasses = g1cfw.G1Cfw(channel="47")
    arm = glasses._arms["R"]
    await glasses.show_scene([{"t": "fill", "x": 0, "y": 0, "w": 640, "h": 200, "level": 0}])
    link = _RefusingLink([p.NO_MEMORY] * 20)
    for _ in range(g1cfw.MAX_RETRIES + 1):
        arm.wake.clear()
        await glasses._push(arm, link)  # type: ignore[arg-type]
        await asyncio.sleep(0.02)
    assert not arm.wake.is_set()  # the last refusal scheduled nothing


async def test_stop_does_not_wait_for_a_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_scan(seconds: float = 0, channel: str | None = None) -> dict:
        await asyncio.sleep(8)
        return {}

    monkeypatch.setattr(g1cfw, "scan", slow_scan)
    glasses = g1cfw.G1Cfw(channel="47")
    await glasses.start()
    await asyncio.sleep(0.05)
    started = asyncio.get_running_loop().time()
    await asyncio.wait_for(glasses.stop(), 2.0)
    assert asyncio.get_running_loop().time() - started < 0.5


async def test_arms_already_connected_are_found_without_a_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    # A bonded arm that woke up reconnects to the laptop by itself and stops advertising: use that link.
    async def connected() -> dict:
        return dict(BOTH)

    import bleak

    class NoScanner:
        def __init__(self, *a: Any, **k: Any) -> None:
            raise AssertionError("no radio scan when both arms are already connected")

    monkeypatch.setattr(g1cfw, "connected_arms", connected)
    monkeypatch.setattr(bleak, "BleakScanner", NoScanner)
    seen = await g1cfw.scan(seconds=0.01, channel="47")
    assert g1cfw.choose_pair(seen, "47") == {"L": "devL", "R": "devR", "channel": "47"}


async def test_connected_arms_is_empty_when_the_stack_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    import bleak

    class Broken:
        @classmethod
        async def get(cls) -> Any:
            raise OSError("no system bus")

    monkeypatch.setattr(bleak, "BleakAdapter", Broken)
    assert await g1cfw.connected_arms() == {}
