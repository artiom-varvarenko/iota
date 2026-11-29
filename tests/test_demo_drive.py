"""tools/demo_drive.py's timing bookkeeping, without a hub."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import demo_drive  # noqa: E402


def _frames(d: demo_drive.Drive, *timings: dict) -> None:
    for t in timings:
        d.state = {"timing": t}
        d.note_timing(d.state)


def test_watching_counts_every_key_when_it_changes() -> None:
    d = demo_drive.Drive(ws=None, timeout=1.0)  # type: ignore[arg-type]
    d.watching = True
    _frames(d, {"heard_ms": 900, "buttons_ms": 400}, {"heard_ms": 830, "buttons_ms": 330}, {"heard_ms": 830})
    assert d.reported["heard_ms"] == [830]  # the value present on connect is older work
    assert d.reported["buttons_ms"] == [330]


def test_driving_leaves_result_keys_to_take() -> None:
    d = demo_drive.Drive(ws=None, timeout=1.0)  # type: ignore[arg-type]
    _frames(d, {"buttons_ms": 400}, {"buttons_ms": 330, "glasses_ms": 120})
    assert d.reported["buttons_ms"] == []
    assert d.reported["glasses_ms"] == [120]


def test_the_summary_has_every_key_with_median_and_slowest() -> None:
    out = demo_drive.timing_summary({"suggest_ms": [600, 620, 1071], "heard_ms": []})
    assert set(out) == set(demo_drive.TIMING_KEYS)
    want = {"count": 3, "median_ms": 620, "slowest_ms": 1071, "values_ms": [600, 620, 1071]}
    assert out["suggest_ms"] == want
    assert out["heard_ms"] == {"count": 0, "median_ms": None, "slowest_ms": None, "values_ms": []}
