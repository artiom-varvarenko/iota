"""Tests for the optional Bluetooth remote reader: key mapping, switched-off paths, a fake evdev device."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from oneletter import remote
from oneletter.config import Config, RemoteConfig
from oneletter.remote import KEY_NAV, NAV_DIRS, FakeRemote, KeyMapper, Remote, make_remote, nav_for_key

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _input_readable(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake devices stand for /dev/input; do not look at this machine's real nodes.
    monkeypatch.setattr(remote, "_unreadable_inputs", lambda: 0)


# ---- mapping ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "direction"),
    [
        ("KEY_LEFT", "left"),
        ("KEY_RIGHT", "right"),
        ("KEY_UP", "up"),
        ("KEY_DOWN", "down"),
        ("KEY_ENTER", "ok"),
        ("KEY_KPENTER", "ok"),
        ("KEY_SPACE", "ok"),
        ("KEY_SELECT", "ok"),
        ("KEY_BACKSPACE", "back"),
        ("KEY_ESC", "back"),
        ("KEY_BACK", "back"),
    ],
)
def test_nav_for_key(name: str, direction: str) -> None:
    assert nav_for_key(name) == direction


@pytest.mark.parametrize("name", ["KEY_A", "KEY_VOLUMEUP", "KEY_PLAYPAUSE", "", "left"])
def test_other_keys_are_ignored(name: str) -> None:
    assert nav_for_key(name) is None


def test_every_mapping_is_a_nav_dir() -> None:
    assert set(KEY_NAV.values()) == set(NAV_DIRS)


def test_mapper_counts_presses_only() -> None:
    m = KeyMapper()
    assert m.feed("KEY_LEFT", 1, 0.0) == "left"
    assert m.feed("KEY_LEFT", 2, 0.1) is None  # auto-repeat
    assert m.feed("KEY_LEFT", 0, 0.2) is None  # release


def test_mapper_accepts_alias_lists() -> None:
    assert KeyMapper().feed(["KEY_MIN_INTERESTING", "KEY_MUTE"], 1, 0.0) is None
    assert KeyMapper().feed(["KEY_OK", "KEY_SELECT"], 1, 0.0) == "ok"


def test_flipper_back_press_counts_once() -> None:
    # One Back press on the Flipper sends Backspace and then AC Back (KEY_BACK) right after it.
    m = KeyMapper()
    assert m.feed("KEY_BACKSPACE", 1, 10.00) == "back"
    assert m.feed("KEY_BACK", 1, 10.01) is None
    # The next real press, later, counts again.
    assert m.feed("KEY_BACKSPACE", 1, 11.00) == "back"
    assert m.feed("KEY_BACK", 1, 11.02) is None


def test_two_quick_presses_of_the_same_back_key_both_count() -> None:
    m = KeyMapper()
    assert m.feed("KEY_BACKSPACE", 1, 0.0) == "back"
    assert m.feed("KEY_BACKSPACE", 1, 0.1) == "back"


def test_back_from_another_key_after_the_window_counts() -> None:
    m = KeyMapper()
    assert m.feed("KEY_ESC", 1, 0.0) == "back"
    assert m.feed("KEY_BACK", 1, 0.0 + remote.BACK_PAIR_SECONDS + 0.01) == "back"


# ---- switched-off paths ----------------------------------------------------------------------------


async def test_off_without_a_name(caplog: pytest.LogCaptureFixture) -> None:
    r = make_remote(Config(), lambda d: None)
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert not r.enabled and not r.active
    assert len(caplog.records) == 1
    await r.stop()


async def test_off_without_evdev(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(remote, "_evdev", None)
    r = make_remote(RemoteConfig(evdev_name="Flipper"), lambda d: None)
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert len(caplog.records) == 1
    assert "evdev" in caplog.records[0].getMessage()
    assert not r.enabled


async def test_off_without_permission(caplog: pytest.LogCaptureFixture) -> None:
    ev = fake_evdev([FakeDevice("Control Flipper", denied=True)])
    r = Remote("flipper", lambda d: None, evdev_module=ev)
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert len(caplog.records) == 1
    assert "permission" in caplog.records[0].getMessage()


async def test_off_when_no_device_matches(caplog: pytest.LogCaptureFixture) -> None:
    keyboard = FakeDevice("Laptop Keyboard")
    ev = fake_evdev([keyboard])
    r = Remote("flipper", lambda d: None, evdev_module=ev)
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert len(caplog.records) == 1
    assert "no readable input device" in caplog.records[0].getMessage()
    assert keyboard.closed


async def test_no_match_mentions_unreadable_nodes(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(remote, "_unreadable_inputs", lambda: 7)
    r = Remote("flipper", lambda d: None, evdev_module=fake_evdev([FakeDevice("Laptop Keyboard")]))
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert len(caplog.records) == 1
    assert "7 other input devices need group 'input'" in caplog.records[0].getMessage()


async def test_nothing_readable_means_no_permission(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(remote, "_unreadable_inputs", lambda: 12)
    r = Remote("flipper", lambda d: None, evdev_module=fake_evdev([]))
    with caplog.at_level(logging.INFO, logger="oneletter.remote"):
        assert await r.start() is False
    assert "permission" in caplog.records[0].getMessage()


async def test_device_without_nav_keys_is_skipped() -> None:
    mouse = FakeDevice("Control Flipper Mouse", keys=[])
    ev = fake_evdev([mouse])
    assert await Remote("flipper", lambda d: None, evdev_module=ev).start() is False
    assert mouse.closed


# ---- reading a (fake) device -----------------------------------------------------------------------


async def test_reads_nav_keys_from_a_matching_device() -> None:
    events = [
        ("KEY_RIGHT", 1),
        ("KEY_RIGHT", 0),
        ("KEY_A", 1),
        ("KEY_SPACE", 1),
        ("KEY_SPACE", 0),
        ("KEY_BACKSPACE", 1),
        ("KEY_BACK", 1),
    ]
    dev = FakeDevice("Control Flipper Keyboard", events=events)
    ev = fake_evdev([FakeDevice("Laptop Keyboard"), dev])
    got: list[str] = []
    r = Remote("FLIPPER", got.append, evdev_module=ev, retry_seconds=10)
    assert await r.start() is True
    await wait_for(lambda: len(got) >= 3)
    assert got == ["right", "ok", "back"]
    assert dev.grabbed_once
    await r.stop()
    assert not r.active


async def test_async_handler_is_awaited_and_errors_do_not_stop_reading() -> None:
    dev = FakeDevice("Flipper", events=[("KEY_UP", 1), ("KEY_DOWN", 1)])
    got: list[str] = []

    async def handler(direction: str) -> None:
        if direction == "up":
            raise ValueError("bad action")
        got.append(direction)

    r = Remote("flipper", handler, evdev_module=fake_evdev([dev]), retry_seconds=10)
    assert await r.start()
    await wait_for(lambda: got == ["down"])
    await r.stop()


async def test_finds_the_device_again_after_it_drops() -> None:
    first = FakeDevice("Flipper", events=[("KEY_LEFT", 1)], drop=True)
    ev = fake_evdev([first])
    got: list[str] = []
    r = Remote("flipper", got.append, evdev_module=ev, retry_seconds=0.01)
    assert await r.start()
    await wait_for(lambda: got == ["left"])
    ev.devices[:] = [FakeDevice("Flipper", events=[("KEY_RIGHT", 1)])]
    await wait_for(lambda: got == ["left", "right"])
    await r.stop()


# ---- fake remote and the check tool ----------------------------------------------------------------


async def test_fake_remote() -> None:
    got: list[str] = []
    r = FakeRemote(got.append)
    await r.press("left")  # not started: ignored
    assert await r.start()
    await r.press("ok")
    with pytest.raises(ValueError):
        await r.press("sideways")
    await r.stop()
    await r.press("back")
    assert got == ["ok"]


def load_check_tool() -> Any:
    spec = importlib.util.spec_from_file_location("remote_check", REPO / "tools" / "remote_check.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["remote_check"] = module
    spec.loader.exec_module(module)
    return module


def test_terminal_keys_split_and_map() -> None:
    tool = load_check_tool()
    keys = tool.split_keys(b"\x1b[A\x1b[Dx \r\x7f\x1bOB")
    assert keys == [b"\x1b[A", b"\x1b[D", b"x", b" ", b"\r", b"\x7f", b"\x1bOB"]
    assert [tool.TERMINAL_NAV.get(k) for k in keys] == ["up", "left", None, "ok", "ok", "back", "down"]
    assert tool.TERMINAL_NAV[b"\x1b"] == "back"
    assert set(tool.TERMINAL_NAV.values()) == set(NAV_DIRS)


# ---- helpers ---------------------------------------------------------------------------------------

NAMES = sorted({*KEY_NAV, "KEY_A"})
CODES = {name: i + 1 for i, name in enumerate(NAMES)}


class FakeDevice:
    def __init__(
        self,
        name: str,
        *,
        keys: list[str] | None = None,
        events: list[tuple[str, int]] | None = None,
        denied: bool = False,
        drop: bool = False,
    ) -> None:
        self.name = name
        self.keys = list(KEY_NAV) if keys is None else keys
        self.events = events or []
        self.denied = denied
        self.drop = drop
        self.closed = False
        self.grabbed = False
        self.grabbed_once = False

    def capabilities(self) -> dict[int, list[int]]:
        return {1: [CODES[k] for k in self.keys]}

    def grab(self) -> None:
        self.grabbed = self.grabbed_once = True

    def ungrab(self) -> None:
        self.grabbed = False

    def close(self) -> None:
        self.closed = True

    async def async_read_loop(self) -> Any:
        for name, value in self.events:
            yield SimpleNamespace(type=1, code=CODES[name], value=value)
            yield SimpleNamespace(type=0, code=0, value=0)  # EV_SYN between events
        if self.drop:
            raise OSError(19, "No such device")
        await asyncio.Event().wait()  # stay connected until cancelled


def fake_evdev(devices: list[FakeDevice]) -> Any:
    ecodes = SimpleNamespace(EV_KEY=1, KEY={code: name for name, code in CODES.items()}, **CODES)

    def input_device(path: str) -> FakeDevice:
        dev = ev.devices[int(path)]
        if dev.denied:
            raise PermissionError(13, "Permission denied")
        return dev

    ev = SimpleNamespace(ecodes=ecodes, devices=devices, InputDevice=input_device)
    ev.list_devices = lambda: [str(i) for i in range(len(ev.devices))]
    return ev


async def wait_for(cond: Any, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)
