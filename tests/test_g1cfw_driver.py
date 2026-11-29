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


# ---------------------------------------------------------------- a stale bond repairs itself


class _Device:
    """A BLEDevice as bleak's BlueZ backend makes it: address, name and the D-Bus properties."""

    def __init__(self, address: str, name: str, is_bonded: bool | None = True) -> None:
        self.address = address
        self.name = name
        props = {} if is_bonded is None else {"Paired": is_bonded, "Bonded": is_bonded}
        self.details = {"path": "/org/bluez/hci0/dev_" + address.replace(":", "_"), "props": props}


class _FakeClient:
    """Stands in for bleak.BleakClient: records unpair calls, never touches a radio."""

    unpaired: list[Any] = []
    fail_with: BaseException | None = None

    def __init__(self, device: Any, *a: Any, **k: Any) -> None:
        self.device = device

    async def unpair(self) -> None:
        _FakeClient.unpaired.append(self.device)
        if _FakeClient.fail_with is not None:
            raise _FakeClient.fail_with


STALE_ERROR = "[org.bluez.Error.Failed] le-connection-abort-by-local"


def _setup_stale(
    monkeypatch: pytest.MonkeyPatch, *, is_bonded: bool | None = True, other_ready: bool = True
) -> tuple[g1cfw.G1Cfw, _Device]:
    import bleak

    left = _Device("C0:00:00:00:00:01", "Even G1_47_L_CCCCCC", is_bonded)
    right = _Device("C0:00:00:00:00:02", "Even G1_47_R_DDDDDD", True)
    seen = {left.address: (left, left.name, -60), right.address: (right, right.name, -60)}
    scans = _fake_scan(monkeypatch, seen)
    monkeypatch.setattr(g1cfw, "BACKOFF_START", 0.0)
    _FakeClient.unpaired = []
    _FakeClient.fail_with = None
    monkeypatch.setattr(bleak, "BleakClient", _FakeClient)
    glasses = g1cfw.G1Cfw(channel="47", scan_seconds=0.01)
    glasses.scans = scans  # type: ignore[attr-defined]
    if other_ready:
        r = glasses._arms["R"]
        r.state, r.link = "ready", object()  # type: ignore[assignment]
    return glasses, left


def _failing_session(glasses: g1cfw.G1Cfw, errors: list[BaseException], stop_after: int) -> list[Any]:
    """A session that gets as far as connecting and then fails with the next error."""
    tried: list[Any] = []

    async def session(arm: Any, device: Any) -> None:
        tried.append(device)
        glasses._set_state(arm, "connecting")
        if len(tried) >= stop_after:
            glasses._stopping = True
        raise errors[min(len(tried), len(errors)) - 1]

    glasses._session = session  # type: ignore[method-assign]
    return tried


async def test_the_bluez_abort_text_removes_the_record_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    glasses, left = _setup_stale(monkeypatch, other_ready=False)
    tried = _failing_session(glasses, [ConnectionError(STALE_ERROR)], stop_after=3)
    with caplog.at_level("WARNING", logger="oneletter.glasses.g1cfw"):
        await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == [left]  # once, although the error came three times
    assert len(tried) == 3
    lines = [r.getMessage() for r in caplog.records if "stale" in r.getMessage()]
    assert lines == [
        "glasses L: pairing looked stale (BlueZ: le-connection-abort-by-local); removed the laptop's record"
        " for this arm, pairing afresh"
    ]


async def test_repeated_failed_connects_on_a_bonded_arm_while_the_other_is_fine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    glasses, left = _setup_stale(monkeypatch)
    _failing_session(glasses, [TimeoutError()], stop_after=g1cfw.STALE_AFTER + 1)
    with caplog.at_level("WARNING", logger="oneletter.glasses.g1cfw"):
        await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == [left]
    assert f"{g1cfw.STALE_AFTER} failed connects in a row while R is fine" in caplog.text
    # One scan to find the pair, one to see that the arm is in range, and, the record being gone, one more
    # to find it again after the repair.
    assert len(glasses.scans) == 3  # type: ignore[attr-defined]


async def test_a_fresh_pairing_follows_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    glasses, left = _setup_stale(monkeypatch)
    arm = glasses._arms["L"]
    tried = _failing_session(glasses, [ConnectionError(STALE_ERROR)], stop_after=2)
    sleeps: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(g1cfw, "BACKOFF_START", 1.0)
    monkeypatch.setattr(g1cfw.asyncio, "sleep", sleep)
    await asyncio.wait_for(glasses._run_arm(arm), 2.0)
    assert tried == [left, left] and sleeps == [1.0]  # no growing back-off before the fresh pairing


@pytest.mark.parametrize(
    ("is_bonded", "other_ready"),
    [(True, False), (False, True), (None, True)],
    ids=["other-arm-down-too", "not-bonded", "bond-unknown"],
)
async def test_timeouts_alone_do_not_unpair_without_the_signs(
    monkeypatch: pytest.MonkeyPatch, is_bonded: bool | None, other_ready: bool
) -> None:
    glasses, _left = _setup_stale(monkeypatch, is_bonded=is_bonded, other_ready=other_ready)
    _failing_session(glasses, [TimeoutError()], stop_after=g1cfw.STALE_AFTER + 2)
    await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == []


async def test_failures_after_the_arm_answered_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    glasses, _left = _setup_stale(monkeypatch)
    runs: list[int] = []

    async def session(arm: Any, device: Any) -> None:
        runs.append(1)
        glasses._set_state(arm, "ready")  # connected and answering, then the link drops
        if len(runs) >= g1cfw.STALE_AFTER + 2:
            glasses._stopping = True
        raise ConnectionError("connection lost")

    glasses._session = session  # type: ignore[method-assign]
    await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == []


async def test_at_most_one_repair_per_arm_every_few_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    glasses, left = _setup_stale(monkeypatch)
    arm = glasses._arms["L"]
    _failing_session(glasses, [TimeoutError()], stop_after=3 * g1cfw.STALE_AFTER)
    await asyncio.wait_for(glasses._run_arm(arm), 2.0)
    assert _FakeClient.unpaired == [left]

    arm.repaired_at = arm.repaired_at - g1cfw.REPAIR_EVERY - 1  # the few minutes have passed
    glasses._stopping = False
    _failing_session(glasses, [TimeoutError()], stop_after=g1cfw.STALE_AFTER + 1)
    await asyncio.wait_for(glasses._run_arm(arm), 2.0)
    assert _FakeClient.unpaired == [left, left]


async def test_a_failed_removal_is_logged_and_the_driver_goes_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    glasses, left = _setup_stale(monkeypatch)
    _FakeClient.fail_with = OSError("no system bus")
    tried = _failing_session(glasses, [ConnectionError(STALE_ERROR)], stop_after=3)
    with caplog.at_level("WARNING", logger="oneletter.glasses.g1cfw"):
        await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == [left] and len(tried) == 3
    assert "could not be removed (OSError: no system bus)" in caplog.text


async def test_a_record_already_gone_counts_as_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    class BleakDeviceNotFoundError(Exception):
        pass

    _glasses, left = _setup_stale(monkeypatch)
    _FakeClient.fail_with = BleakDeviceNotFoundError("gone")
    await g1cfw.unpair(left)  # no error
    assert _FakeClient.unpaired == [left]


def test_bond_and_error_text_are_read_from_bluez() -> None:
    assert g1cfw.bonded(_Device("A", "x", True)) is True
    assert g1cfw.bonded(_Device("A", "x", False)) is False
    assert g1cfw.bonded(_Device("A", "x", None)) is None
    assert g1cfw.bonded("devL") is None  # another backend: unknown
    assert g1cfw.says_stale(ConnectionError(STALE_ERROR))
    assert g1cfw.says_stale(TimeoutError("LE-Connection-Abort-By-Local"))
    assert not g1cfw.says_stale(TimeoutError())
    assert not g1cfw.says_stale(ConnectionError("connection lost"))


async def test_an_arm_that_is_away_keeps_its_bond(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Out of range, asleep or out of battery: connects time out while the other arm works, as on 29 Nov.
    glasses, left = _setup_stale(monkeypatch)
    away: dict = {}
    _fake_scan(monkeypatch, away)  # from now on no scan sees the left arm
    glasses._pair = {"L": left, "R": object(), "channel": "47"}
    _failing_session(glasses, [TimeoutError()], stop_after=g1cfw.STALE_AFTER + 1)
    with caplog.at_level("INFO", logger="oneletter.glasses.g1cfw"):
        await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == []
    assert "not in range now; its pairing is kept" in caplog.text


async def test_a_failure_after_ping_does_not_count_even_with_the_abort_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    glasses, _left = _setup_stale(monkeypatch, other_ready=False)
    runs: list[int] = []

    async def session(arm: Any, device: Any) -> None:
        runs.append(1)
        glasses._set_state(arm, "connecting")
        arm.answered = True  # PING answered, then the info request or the set-up fails
        if len(runs) >= 3:
            glasses._stopping = True
        raise ConnectionError(STALE_ERROR)

    glasses._session = session  # type: ignore[method-assign]
    await asyncio.wait_for(glasses._run_arm(glasses._arms["L"]), 2.0)
    assert _FakeClient.unpaired == [] and glasses._arms["L"].connect_failures == 0
