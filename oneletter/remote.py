"""Optional reader for a Bluetooth remote (such as a Flipper Zero) through Linux evdev.

The pages already turn arrow keys, Enter/Space and Backspace/Escape into `nav` actions, so a remote paired
to the phone or the laptop works with no extra software. This module is for the other case: the remote is
paired to the laptop and the hub reads it directly, whatever window has the focus. It needs the optional
`evdev` package and read access to /dev/input; when either is missing it logs one line and stays off.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from oneletter.config import Config, RemoteConfig

log = logging.getLogger(__name__)

try:  # optional: `uv sync --extra remote`
    import evdev as _evdev
except ImportError:  # pragma: no cover - depends on the machine
    _evdev = None

NAV_DIRS = ("left", "right", "up", "down", "ok", "back")

# evdev key names -> nav direction. The Flipper Zero "Remote" app in Keynote mode sends the arrows,
# Space for OK, and Backspace followed by the consumer key AC Back (KEY_BACK on Linux) for Back.
KEY_NAV: dict[str, str] = {
    "KEY_LEFT": "left",
    "KEY_RIGHT": "right",
    "KEY_UP": "up",
    "KEY_DOWN": "down",
    "KEY_ENTER": "ok",
    "KEY_KPENTER": "ok",
    "KEY_SPACE": "ok",
    "KEY_SELECT": "ok",
    "KEY_OK": "ok",
    "KEY_BACKSPACE": "back",
    "KEY_ESC": "back",
    "KEY_BACK": "back",
}

# One Flipper Back press sends two keys (Backspace, then AC Back); a second "back" from a different key
# this soon after the first is the same press and is dropped.
BACK_PAIR_SECONDS = 0.25
RETRY_SECONDS = 2.0

KEY_DOWN, KEY_UP_EVENT, KEY_REPEAT = 1, 0, 2

NavHandler = Callable[[str], Any]


def nav_for_key(name: str) -> str | None:
    """The nav direction for an evdev key name such as 'KEY_LEFT', or None for any other key."""
    return KEY_NAV.get(name)


@dataclass
class KeyMapper:
    """Turns key events into nav directions. Pure apart from the clock passed in."""

    back_pair_seconds: float = BACK_PAIR_SECONDS
    _last_back_key: str | None = field(default=None, init=False)
    _last_back_at: float = field(default=float("-inf"), init=False)

    def feed(self, names: str | Iterable[str], value: int, now: float) -> str | None:
        """`names`: the key name, or all names of one key code (evdev gives aliases as a list).
        `value`: 1 press, 0 release, 2 auto-repeat. Only presses count, so holding a key moves once."""
        if value != KEY_DOWN:
            return None
        name, direction = _first_nav(names)
        if direction is None or name is None:
            return None
        if direction == "back":
            paired = (
                self._last_back_key is not None
                and name != self._last_back_key
                and now - self._last_back_at < self.back_pair_seconds
            )
            self._last_back_key, self._last_back_at = name, now
            if paired:
                return None
        return direction


def _first_nav(names: str | Iterable[str]) -> tuple[str | None, str | None]:
    for name in [names] if isinstance(names, str) else names:
        direction = KEY_NAV.get(name)
        if direction is not None:
            return name, direction
    return None, None


async def _deliver(handler: NavHandler, direction: str) -> None:
    try:
        result = handler(direction)
        if inspect.isawaitable(result):
            await result
    except Exception:  # a bad action must not kill the reader
        log.exception("remote: nav handler failed for %s", direction)


class Remote:
    """Reads every input device whose name contains `name` and calls `on_nav(dir)` for each nav key.

    It grabs the devices it reads, so a remote paired to the laptop does not also move the focus in the
    browser (which would apply every press twice). When the remote disconnects it looks for it again.
    """

    def __init__(
        self,
        name: str,
        on_nav: NavHandler,
        *,
        evdev_module: Any = None,
        grab: bool = True,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        self.name = name.strip()
        self.on_nav = on_nav
        self.grab = grab
        self.retry_seconds = retry_seconds
        self._evdev = evdev_module if evdev_module is not None else _evdev
        self._mapper = KeyMapper()
        self._task: asyncio.Task[None] | None = None
        self.active = False  # True while at least one device is being read
        self.devices: list[str] = []  # names of the devices being read

    @property
    def enabled(self) -> bool:
        return self._task is not None

    async def start(self) -> bool:
        """Start reading. Returns False (after one log line) when the remote cannot be used."""
        if not self.name:
            log.info("remote: off (no [remote] evdev_name set)")
            return False
        if self._evdev is None:
            log.info("remote: off (python evdev is not installed; uv sync --extra remote)")
            return False
        found, denied = self._find()
        if not found:
            if denied:
                log.warning("remote: off (no permission to read /dev/input; see docs/remote.md)")
            else:
                hidden = _unreadable_inputs()
                log.warning(
                    "remote: off (no readable input device named %r; is the remote paired and on?%s)",
                    self.name,
                    f" {hidden} other input devices need group 'input', see docs/remote.md" if hidden else "",
                )
            return False
        self.active, self.devices = True, [d.name for d in found]
        self._task = asyncio.create_task(self._run(found), name="remote")
        return True

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self.active = False
        self.devices = []

    def _find(self) -> tuple[list[Any], bool]:
        """Open the matching devices that send at least one nav key. Also says whether any open was denied."""
        ev = self._evdev
        wanted = self.name.lower()
        nav_codes = {getattr(ev.ecodes, n) for n in KEY_NAV if hasattr(ev.ecodes, n)}
        found: list[Any] = []
        denied = False
        for path in ev.list_devices():
            try:
                dev = ev.InputDevice(path)
            except PermissionError:
                denied = True
                continue
            except OSError:
                continue
            keys = set(dev.capabilities().get(ev.ecodes.EV_KEY, []))
            if wanted in (dev.name or "").lower() and keys & nav_codes:
                found.append(dev)
            else:
                dev.close()
        # list_devices() skips nodes it cannot open, so none readable at all means no permission.
        if not found and not denied:
            denied = not ev.list_devices() and _unreadable_inputs() > 0
        return found, denied

    async def _run(self, devices: list[Any]) -> None:
        lost_logged = False
        while True:
            if devices:
                self.active = True
                self.devices = [d.name for d in devices]
                log.info("remote: reading %s", ", ".join(self.devices))
                lost_logged = False
                await asyncio.gather(*(self._read(d) for d in devices))
                self.active = False
                self.devices = []
                if not lost_logged:
                    log.warning("remote: lost the device; looking for it again")
                    lost_logged = True
            await asyncio.sleep(self.retry_seconds)
            devices, _ = await asyncio.to_thread(self._find)

    async def _read(self, dev: Any) -> None:
        ev = self._evdev
        grabbed = False
        try:
            if self.grab:
                try:
                    dev.grab()
                    grabbed = True
                except OSError:
                    log.info("remote: could not grab %s; the focused window will see its keys too", dev.name)
            async for event in dev.async_read_loop():
                if event.type != ev.ecodes.EV_KEY:
                    continue
                names = ev.ecodes.KEY.get(event.code, "")
                direction = self._mapper.feed(names, event.value, time.monotonic())
                if direction is not None:
                    await _deliver(self.on_nav, direction)
        except OSError:
            pass  # the device went away (Bluetooth dropped); _run looks for it again
        finally:
            if grabbed:
                with contextlib.suppress(OSError):
                    dev.ungrab()
            with contextlib.suppress(OSError):
                dev.close()


def _unreadable_inputs() -> int:
    """How many /dev/input event nodes this user cannot open (a remote may be one of them)."""
    count = 0
    for node in Path("/dev/input").glob("event*"):
        try:
            with open(node, "rb"):
                pass
        except OSError:
            count += 1
    return count


class FakeRemote:
    """Same interface as Remote, for tests and runs without a device: `press(dir)` plays a nav."""

    def __init__(self, on_nav: NavHandler) -> None:
        self.on_nav = on_nav
        self.active = False
        self.devices: list[str] = []
        self.name = "fake"

    @property
    def enabled(self) -> bool:
        return self.active

    async def start(self) -> bool:
        self.active = True
        self.devices = ["fake remote"]
        return True

    async def stop(self) -> None:
        self.active = False
        self.devices = []

    async def press(self, direction: str) -> None:
        if direction not in NAV_DIRS:
            raise ValueError(f"unknown nav direction {direction!r}")
        if self.active:
            await _deliver(self.on_nav, direction)


def make_remote(cfg: Config | RemoteConfig, on_nav: NavHandler) -> Remote:
    """The remote the hub should start. With no evdev_name it is a Remote whose start() returns False."""
    rc = cfg.remote if isinstance(cfg, Config) else cfg
    return Remote(rc.evdev_name, on_nav)
