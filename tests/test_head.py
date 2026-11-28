"""The head-gesture detector on synthetic attitude traces (20 samples a second)."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest

from oneletter.glasses.head import HeadGestures

RATE = 20
REST = (93.0, 329.0, 10.0)  # roll-like, yaw, pitch while worn


def run(det: HeadGestures, seconds: float, pose: Callable[[float], tuple[float, float, float]],
        start: float = 0.0) -> list[tuple[float, str]]:  # fmt: skip
    events = []
    for i in range(int(seconds * RATE)):
        t = start + i / RATE
        got = det.feed(t, pose(t))
        if got:
            events.append((t, got))
    return events


def bump(t: float, at: float, width: float, height: float) -> float:
    """A smooth swing out and back: zero outside [at, at + width]."""
    if not at <= t <= at + width:
        return 0.0
    return height * math.sin(math.pi * (t - at) / width) ** 2


def test_still_head_is_silent() -> None:
    assert run(HeadGestures(), 10, lambda t: REST) == []


def test_slow_drift_is_silent() -> None:
    # Yaw drifts 2 degrees a second, roll and pitch creep 30 degrees over 30 s.
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0] + t, (REST[1] + 2 * t) % 360, REST[2] + t)

    assert run(HeadGestures(), 30, pose) == []


def test_walking_noise_is_silent() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        bob = 5 * math.sin(2 * math.pi * 1.8 * t) + 2 * math.sin(2 * math.pi * 3.1 * t + 1)
        sway = 4 * math.sin(2 * math.pi * 0.9 * t)
        return (REST[0] + sway, REST[1], REST[2] + bob)

    assert run(HeadGestures(), 20, pose) == []


@pytest.mark.parametrize(("height", "word"), [(25.0, "right"), (-25.0, "left")])
def test_tilt_each_way(height: float, word: str) -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0] + bump(t, 2.0, 0.6, height), REST[1], REST[2])

    events = run(HeadGestures(), 4, pose)
    assert [e for _t, e in events] == [word]


def test_nod() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0], REST[1], REST[2] + bump(t, 1.5, 0.5, 30.0))

    assert [e for _t, e in run(HeadGestures(), 3, pose)] == ["ok"]


def test_looking_up_is_not_a_nod() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0], REST[1], REST[2] + bump(t, 1.5, 0.5, -30.0))

    assert run(HeadGestures(), 3, pose) == []


def test_signs_and_axes_are_parameters() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0], REST[1], REST[2] + bump(t, 1.5, 0.5, 30.0))

    det = HeadGestures(tilt_axis=2, nod_axis=0, tilt_sign=-1)
    assert [e for _t, e in run(det, 3, pose)] == ["left"]


def test_held_pose_re_anchors_without_event() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0], REST[1], REST[2] + (30.0 if t >= 1.0 else 0.0))

    det = HeadGestures()
    assert run(det, 6, pose) == []
    assert det.baseline is not None and abs(det.baseline[1] - 40.0) < 1.0


def test_refractory_time() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0] + bump(t, 1.0, 0.4, 25.0) + bump(t, 1.5, 0.4, 25.0), REST[1], REST[2])

    assert len(run(HeadGestures(refractory=2.0), 3, pose)) == 1
    assert len(run(HeadGestures(refractory=0.2), 3, pose)) == 2


def test_both_axes_at_once_is_ignored() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return (REST[0] + bump(t, 1.0, 0.6, 25.0), REST[1], REST[2] + bump(t, 1.0, 0.6, 25.0))

    assert run(HeadGestures(), 3, pose) == []


def test_wraps_round_360() -> None:
    def pose(t: float) -> tuple[float, float, float]:
        return ((359.0 + bump(t, 1.0, 0.6, 25.0)) % 360, REST[1], REST[2])

    assert [e for _t, e in run(HeadGestures(), 3, pose)] == ["right"]


def test_bad_input_is_ignored() -> None:
    det = HeadGestures()
    assert det.feed(0.0, ()) is None
    assert det.feed(0.1, ("x", 1, 2)) is None
    with pytest.raises(ValueError):
        HeadGestures(tilt_axis=1, nod_axis=1)
