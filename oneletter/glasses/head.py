"""Head gestures from the glasses' attitude words: a deliberate tilt left or right, and a nod.

Pure: fed with (time in seconds, three attitude words in degrees), it returns "left", "right", "ok" or None.
A gesture is a quick swing away from the resting pose past a threshold and back again. A slow drift moves
the baseline instead, small shakes (walking) stay under the threshold, a pose held for long re-anchors the
baseline without an event, and a swing on both axes at once (looking about) is ignored.

Which word is the tilt and which the nod, and their signs, are not known for every pair: they are parameters.
"""

from __future__ import annotations

from collections.abc import Sequence


def _wrap(deg: float) -> float:
    """An angle difference in -180..180."""
    return (deg + 180.0) % 360.0 - 180.0


class HeadGestures:
    def __init__(
        self,
        tilt_axis: int = 0,
        tilt_sign: float = 1.0,
        nod_axis: int = 2,
        nod_sign: float = 1.0,
        tilt_threshold: float = 14.0,
        nod_threshold: float = 14.0,
        return_fraction: float = 0.5,
        min_duration: float = 0.12,
        max_duration: float = 1.2,
        cross_ratio: float = 0.8,
        baseline_seconds: float = 4.0,
        refractory: float = 0.8,
        max_gap: float = 1.0,
    ) -> None:
        if tilt_axis == nod_axis or not {tilt_axis, nod_axis} <= {0, 1, 2}:
            raise ValueError("tilt and nod need two different axes out of 0, 1, 2")
        self.axes = (int(tilt_axis), int(nod_axis))
        self.signs = (1.0 if tilt_sign >= 0 else -1.0, 1.0 if nod_sign >= 0 else -1.0)
        self.thresholds = (float(tilt_threshold), float(nod_threshold))
        self.return_fraction = return_fraction
        self.min_duration = min_duration
        self.max_duration = max_duration
        self.cross_ratio = cross_ratio
        self.baseline_seconds = baseline_seconds
        self.refractory = refractory
        self.max_gap = max_gap
        self.reset()

    def reset(self) -> None:
        self.baseline: list[float] | None = None
        self._last_t: float | None = None
        self._last_event = float("-inf")
        self._swing: dict | None = None  # {"axis", "dir", "start", "spoiled"}

    def _deviation(self, values: tuple[float, float]) -> tuple[float, float]:
        assert self.baseline is not None
        return (
            _wrap(values[0] - self.baseline[0]) * self.signs[0],
            _wrap(values[1] - self.baseline[1]) * self.signs[1],
        )

    def feed(self, t: float, words: Sequence[float]) -> str | None:
        try:
            values = (float(words[self.axes[0]]), float(words[self.axes[1]]))
        except (IndexError, TypeError, ValueError):
            return None
        if self.baseline is None or self._last_t is None or not 0 <= t - self._last_t <= self.max_gap:
            self.baseline = list(values)  # first sample or a gap: start over here
            self._last_t = t
            self._swing = None
            return None
        dt = t - self._last_t
        self._last_t = t
        dev = self._deviation(values)
        ratio = (abs(dev[0]) / self.thresholds[0], abs(dev[1]) / self.thresholds[1])

        swing = self._swing
        if swing is None:
            if max(ratio) >= 1.0 and t - self._last_event >= self.refractory:
                axis = 0 if ratio[0] >= ratio[1] else 1
                other = ratio[1 - axis]
                self._swing = {"axis": axis, "dir": 1 if dev[axis] > 0 else -1, "start": t,
                               "spoiled": other >= self.cross_ratio}  # fmt: skip
                return None
            self._adapt(values, dt)
            return None

        axis = swing["axis"]
        if ratio[1 - axis] >= self.cross_ratio:
            swing["spoiled"] = True
        if (1 if dev[axis] > 0 else -1) != swing["dir"] and ratio[axis] >= 1.0:
            swing["spoiled"] = True  # swung through to the other side
        duration = t - swing["start"]
        if duration > self.max_duration:
            self.baseline = list(values)  # a new pose, not a gesture
            self._swing = None
            return None
        if ratio[axis] > self.return_fraction:
            return None
        self._swing = None
        if swing["spoiled"] or duration < self.min_duration:
            return None
        if axis == 0:
            self._last_event = t
            return "right" if swing["dir"] > 0 else "left"
        if swing["dir"] > 0:
            self._last_event = t
            return "ok"
        return None  # looking up and back is not a nod

    def _adapt(self, values: tuple[float, float], dt: float) -> None:
        assert self.baseline is not None
        k = min(1.0, dt / self.baseline_seconds) if self.baseline_seconds > 0 else 1.0
        for i in range(2):
            self.baseline[i] += _wrap(values[i] - self.baseline[i]) * k
