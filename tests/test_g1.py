"""How the stock-protocol G1 driver chooses which pair to connect to (no radio: scan and arms are faked)."""

from __future__ import annotations

import pytest

from oneletter.glasses import g1

TWO_PAIRS = [
    g1.Found("Even G1_9_L_AA", "1"),
    g1.Found("Even G1_9_R_BB", "2"),
    g1.Found("Even G1_47_L_CC", "3"),
    g1.Found("Even G1_47_R_DD", "4"),
    g1.Found("Speaker", "5"),
]


class _Picked(Exception):
    """Raised by the fake arm on connect, so the session stops right after choosing a pair."""


def _fake_radio(monkeypatch: pytest.MonkeyPatch, devices: list[g1.Found]) -> tuple[list[dict], list[str]]:
    scans: list[dict] = []
    connected: list[str] = []

    async def fake_scan(seconds: float = 0, channel: str | None = None, stop_on_pair: bool = True):
        scans.append({"channel": channel, "stop_on_pair": stop_on_pair})
        return list(devices)

    class FakeArm:
        def __init__(self, side, found, on_notify, on_lost) -> None:  # noqa: ANN001
            self.side, self.found = side, found

        async def connect(self) -> None:
            connected.append(self.found.name)
            if len(connected) == 2:
                raise _Picked

        async def close(self) -> None:
            pass

    monkeypatch.setattr(g1, "scan", fake_scan)
    monkeypatch.setattr(g1, "_Arm", FakeArm)
    return scans, connected


async def test_no_channel_and_two_pairs_in_range_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    scans, connected = _fake_radio(monkeypatch, TWO_PAIRS)
    glasses = g1.G1Glasses(channel=None, scan_seconds=0.01)
    with pytest.raises(ConnectionError, match=r"several G1 pairs in range \(channels \['47', '9'\]\)"):
        await glasses._session()
    assert connected == []
    assert scans == [{"channel": None, "stop_on_pair": False}]  # the scan ran its full time


async def test_channel_set_picks_that_pair_among_two(monkeypatch: pytest.MonkeyPatch) -> None:
    scans, connected = _fake_radio(monkeypatch, TWO_PAIRS)
    glasses = g1.G1Glasses(channel="47", scan_seconds=0.01)
    with pytest.raises(_Picked):
        await glasses._session()
    assert connected == ["Even G1_47_L_CC", "Even G1_47_R_DD"]
    assert scans == [{"channel": "47", "stop_on_pair": True}]  # early stop kept when a channel is set


async def test_no_channel_and_one_pair_in_range_connects(monkeypatch: pytest.MonkeyPatch) -> None:
    one_pair = [d for d in TWO_PAIRS if "_47_" not in d.name]
    _, connected = _fake_radio(monkeypatch, one_pair)
    glasses = g1.G1Glasses(channel=None, scan_seconds=0.01)
    with pytest.raises(_Picked):
        await glasses._session()
    assert connected == ["Even G1_9_L_AA", "Even G1_9_R_BB"]


async def test_no_channel_and_a_lone_stranger_arm_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # One arm of another pair is enough to make the choice unsafe.
    devices = [*TWO_PAIRS[:2], g1.Found("Even G1_47_L_CC", "3")]
    _, connected = _fake_radio(monkeypatch, devices)
    glasses = g1.G1Glasses(channel=None, scan_seconds=0.01)
    with pytest.raises(ConnectionError, match="several G1 pairs"):
        await glasses._session()
    assert connected == []
