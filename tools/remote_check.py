"""Check a Bluetooth remote: print the nav direction for every key it sends.

    uv run python tools/remote_check.py                 # keys typed in this terminal only
    uv run python tools/remote_check.py --name Flipper  # also read devices whose name contains "Flipper"
    uv run python tools/remote_check.py --list          # list the input devices evdev can see

The terminal part uses only the standard library (raw mode), so it shows what a remote paired to this
laptop sends to the focused window, which is what the stage page receives. Press q or Ctrl-C to quit.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import select
import sys
import termios
import time
import tty
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter import remote  # noqa: E402

# Terminal byte sequences -> nav direction (the keys the pages also map, see shared.js bindKeys).
TERMINAL_NAV: dict[bytes, str] = {
    b"\x1b[A": "up",
    b"\x1b[B": "down",
    b"\x1b[C": "right",
    b"\x1b[D": "left",
    b"\x1bOA": "up",
    b"\x1bOB": "down",
    b"\x1bOC": "right",
    b"\x1bOD": "left",
    b"\r": "ok",
    b"\n": "ok",
    b" ": "ok",
    b"\x1bOM": "ok",
    b"\x7f": "back",
    b"\x08": "back",
    b"\x1b": "back",
}
QUIT = {b"q", b"Q", b"\x03", b"\x04"}
ESC_WAIT = 0.05  # seconds to wait after ESC for the rest of an escape sequence


def split_keys(data: bytes) -> list[bytes]:
    """Split a burst of terminal input into single keys (escape sequences stay whole)."""
    keys: list[bytes] = []
    i = 0
    while i < len(data):
        if data[i] == 0x1B and i + 1 < len(data) and data[i + 1] in (0x5B, 0x4F):  # ESC [ or ESC O
            j = i + 2
            while j < len(data) and not (0x40 <= data[j] <= 0x7E):
                j += 1
            keys.append(data[i : j + 1])
            i = j + 1
        else:
            keys.append(data[i : i + 1])
            i += 1
    return keys


def describe(key: bytes) -> str:
    return " ".join(f"{b:02x}" for b in key)


def out(line: str) -> None:
    # In raw mode a newline does not return the carriage.
    sys.stdout.write(line + "\r\n")
    sys.stdout.flush()


def read_terminal(fd: int) -> bytes:
    data = os.read(fd, 64)
    if data == b"\x1b":
        ready, _, _ = select.select([fd], [], [], ESC_WAIT)
        if ready:
            data += os.read(fd, 64)
    return data


def list_devices() -> int:
    if remote._evdev is None:
        print("python evdev is not installed (uv sync --extra remote)")
        return 1
    ev = remote._evdev
    paths = ev.list_devices()
    if not paths:
        print("evdev sees no input devices you can read. See docs/remote.md (group 'input' or a udev rule).")
    for path in paths:
        try:
            dev = ev.InputDevice(path)
        except OSError as exc:
            print(f"{path}: cannot open ({exc.strerror})")
            continue
        keys = set(dev.capabilities().get(ev.ecodes.EV_KEY, []))
        names = [n for c in keys for n in _names(ev.ecodes.KEY.get(c, ""))]
        navs = sorted({d for d in map(remote.nav_for_key, names) if d})
        print(f"{path}: {dev.name!r}  nav keys: {', '.join(navs) or 'none'}")
        dev.close()
    return 0


def _names(value: object) -> list[str]:
    return [value] if isinstance(value, str) else list(value)  # type: ignore[arg-type]


async def run(name: str) -> int:
    loop = asyncio.get_running_loop()
    done = asyncio.Event()
    fd = sys.stdin.fileno()
    t0 = time.monotonic()

    def on_terminal() -> None:
        for key in split_keys(read_terminal(fd)):
            if key in QUIT:
                done.set()
                return
            direction = TERMINAL_NAV.get(key)
            shown = direction or "(not a nav key)"
            out(f"{time.monotonic() - t0:7.2f}s  terminal  {describe(key):<12} -> {shown}")

    def on_device(direction: str) -> None:
        out(f"{time.monotonic() - t0:7.2f}s  device    {'':<12} -> {direction}")

    reader: remote.Remote | None = None
    if name:
        reader = remote.Remote(name, on_device)
        started = await reader.start()
        status = "on, " + ", ".join(reader.devices) if started else "off (see the log line above)"
        out(f"device reader: {status}")
        if started:
            out("the device is grabbed: its keys come only here while this runs")
    out("press keys (arrows, Enter, Space, Backspace, Esc); q or Ctrl-C quits")

    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        loop.add_reader(fd, on_terminal)
        await done.wait()
    finally:
        loop.remove_reader(fd)
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        if reader is not None:
            await reader.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--name", default="", help="also read input devices whose name contains this text")
    parser.add_argument("--list", action="store_true", help="list the input devices evdev can see and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.list:
        return list_devices()
    if not sys.stdin.isatty():
        print("run this in a terminal: it reads keys in raw mode")
        return 2
    with contextlib.suppress(KeyboardInterrupt):
        return asyncio.run(run(args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
