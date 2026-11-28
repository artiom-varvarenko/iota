"""Driver for the Even Realities G1 glasses over Bluetooth Low Energy, written on `bleak`.

Sources for the protocol (read for facts; no code was copied):
- the maker's demo app and its protocol notes, github.com/even-realities/EvenDemoApp (BSD 2-Clause);
- the community Python package even-glasses, github.com/emingenc/even_glasses (GPL-3.0). Because of the
  GPL it is neither a dependency nor a source of code here; only the published protocol facts are used.

What the protocol says, in short:
- Each arm is its own BLE device, advertised as `G1_<channel>_L_<id>` and `G1_<channel>_R_<id>`; the two arms
  of one pair share the channel. Both expose a Nordic UART service: write to TX, notifications on RX.
- Data goes to the left arm first, then to the right arm once the left one has acknowledged it.
- Text is command 0x4E: [0x4E, seq, packets, packet index, 0x71 (new content | text show), pos hi, pos lo,
  page, pages] followed by up to 191 bytes of text. Lines are separated by newlines; 5 lines fit a screen.
  Each packet is answered with [0x4E, 0xC9, ...]: 0xC9 success, 0xCA failure (the demo accepts 0xCB too).
- Heartbeat is [0x25, 6, 0, seq, 0x04, seq] every 8 seconds; the answer echoes 0x25 with 0x04 at byte 4.
- Touch bar events arrive as [0xF5, event] from the arm that was touched: 0x01 single tap, 0x00 double tap,
  0x04/0x05 triple tap (the glasses toggle silent mode themselves), 0x17 long press on the left (start of
  Even AI), 0x18 its release.

All Bluetooth work runs in one background task. `show()` only stores the newest lines and wakes that task,
so the hub never waits on the radio.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

log = logging.getLogger(__name__)

UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
UART_TX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # we write here
UART_RX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # the glasses notify here

CMD_TEXT = 0x4E
CMD_HEARTBEAT = 0x25
CMD_TOUCH = 0xF5
ACK_OK = frozenset({0xC9, 0xCB})
TEXT_SHOW_NEW = 0x71  # lower nibble 0x01 "new content", upper nibble 0x70 "text show"
TEXT_CHUNK = 191  # text bytes per packet, as in the maker's demo
TEXT_HEADER = 9

HEARTBEAT_EVERY = 8.0
REQUEST_TIMEOUT = 2.0
SCAN_SECONDS = 10.0
CONNECT_TIMEOUT = 15.0
RETRY_MAX = 30.0
SAME_TOUCH_WINDOW = 0.15  # the same event from both arms this close together counts once

# Touch bar event -> nav direction. Keyed by (arm, event byte); arm None matches either arm.
# Edit this table to change the gestures. Not yet tried on the real glasses: see docs/hardware.md.
TOUCH_MAP: dict[tuple[str | None, int], str] = {
    ("L", 0x01): "left",  # single tap, left arm
    ("R", 0x01): "right",  # single tap, right arm
    (None, 0x00): "ok",  # double tap, either arm
    ("L", 0x17): "back",  # long press, left arm
}

NAME_RE = re.compile(r"G\d+_(?P<channel>[A-Za-z0-9]+)_(?P<side>[LR])_")


# ---------------------------------------------------------------- pure protocol helpers


def parse_name(name: str | None) -> tuple[str, str] | None:
    """('45', 'L') for 'G1_45_L_92333'; None for anything that is not a G1 arm."""
    if not name:
        return None
    m = NAME_RE.search(name)
    return (m.group("channel"), m.group("side")) if m else None


@dataclass
class Found:
    name: str
    address: str
    rssi: int | None = None


def pick_pair(devices: Iterable[Found], channel: str | None = None) -> tuple[Found, Found] | None:
    """The first channel with both a left and a right arm (or the given channel).

    Pure helper: with several pairs in range it does not choose safely; `G1Glasses._session` refuses
    that case when no channel is set."""
    arms: dict[str, dict[str, Found]] = {}
    for d in devices:
        parsed = parse_name(d.name)
        if parsed is None:
            continue
        ch, side = parsed
        if channel is not None and ch != channel:
            continue
        arms.setdefault(ch, {}).setdefault(side, d)
        if len(arms[ch]) == 2:
            return arms[ch]["L"], arms[ch]["R"]
    return None


def screen_text(lines: Sequence[str]) -> bytes:
    """One screen as the bytes the glasses expect: lines joined by newlines, ASCII only, never empty."""
    body = "\n".join(str(x) for x in lines)
    data = body.encode("ascii", errors="replace")
    return data or b" "


def text_packets(
    data: bytes, seq: int, chunk: int = TEXT_CHUNK, page: int = 1, pages: int = 1
) -> list[bytes]:
    """Split one screen into 0x4E packets with the shared sequence number."""
    chunk = max(1, min(chunk, TEXT_CHUNK))
    parts = [data[i : i + chunk] for i in range(0, len(data), chunk)] or [b" "]
    total = len(parts)
    if total > 255:
        raise ValueError("screen too large for one transfer")
    return [
        bytes([CMD_TEXT, seq & 0xFF, total, i, TEXT_SHOW_NEW, 0, 0, page & 0xFF, pages & 0xFF]) + part
        for i, part in enumerate(parts)
    ]


def heartbeat_packet(seq: int) -> bytes:
    s = seq % 0xFF  # the maker's demo uses % 0xff, not & 0xff
    return bytes([CMD_HEARTBEAT, 6, 0, s, 0x04, s])


def is_ack(sent: bytes, reply: bytes) -> bool:
    if not reply or reply[0] != sent[0]:
        return False
    if sent[0] == CMD_HEARTBEAT:
        return len(reply) > 4 and reply[4] == 0x04
    return len(reply) > 1 and reply[1] in ACK_OK


def touch_dir(side: str, data: bytes, table: dict[tuple[str | None, int], str] = TOUCH_MAP) -> str | None:
    """The nav direction for a touch bar notification, or None if it is not one we use."""
    if len(data) < 2 or data[0] != CMD_TOUCH:
        return None
    return table.get((side, data[1])) or table.get((None, data[1]))


# ---------------------------------------------------------------- scanning


async def scan(
    seconds: float = SCAN_SECONDS, channel: str | None = None, stop_on_pair: bool = True
) -> list[Found]:
    """Every BLE device seen, G1 arms first. Returns early once a full pair is seen (if stop_on_pair)."""
    from bleak import BleakScanner

    seen: dict[str, Found] = {}
    done = asyncio.Event()

    def detected(device, adv) -> None:  # noqa: ANN001 - bleak's types
        name = adv.local_name or device.name or ""
        old = seen.get(device.address)
        if old is None or (name and not old.name):
            seen[device.address] = Found(name, device.address, adv.rssi)
        elif old is not None:
            old.rssi = adv.rssi
        if stop_on_pair and pick_pair(seen.values(), channel):
            done.set()

    async with BleakScanner(detection_callback=detected):
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(done.wait(), timeout=seconds)
    return sorted(seen.values(), key=lambda f: (parse_name(f.name) is None, f.name or "~", f.address))


# ---------------------------------------------------------------- one arm


class _Arm:
    def __init__(self, side: str, found: Found, on_notify: Callable[[str, bytes], None],
                 on_lost: Callable[[str], None]) -> None:  # fmt: skip
        self.side = side
        self.found = found
        self._on_notify = on_notify
        self._on_lost = on_lost
        self._client = None
        self._waiting: tuple[int, asyncio.Future[bytes]] | None = None
        self._lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return bool(self._client is not None and self._client.is_connected)

    @property
    def mtu(self) -> int | None:
        try:
            return int(self._client.mtu_size) if self._client is not None else None
        except Exception:  # some bleak back ends cannot tell before an exchange
            return None

    async def connect(self, timeout: float = CONNECT_TIMEOUT) -> None:
        from bleak import BleakClient

        self._client = BleakClient(
            self.found.address, disconnected_callback=lambda _c: self._on_lost(self.side)
        )
        await self._client.connect(timeout=timeout)
        await self._client.start_notify(UART_RX, self._notified)

    def _notified(self, _char: object, data: bytearray) -> None:
        packet = bytes(data)
        if self._waiting is not None and packet and packet[0] == self._waiting[0] and packet[0] != CMD_TOUCH:
            fut = self._waiting[1]
            if not fut.done():
                fut.set_result(packet)
        self._on_notify(self.side, packet)

    async def request(self, packet: bytes, timeout: float = REQUEST_TIMEOUT) -> bytes | None:
        """Write one packet and wait for the reply to the same command; None on timeout or error."""
        if not self.connected:
            return None
        async with self._lock:
            fut: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            self._waiting = (packet[0], fut)
            try:
                await self._client.write_gatt_char(UART_TX, packet, response=True)
                return await asyncio.wait_for(fut, timeout=timeout)
            except TimeoutError:
                log.debug("%s arm: no reply to 0x%02X", self.side, packet[0])
                return None
            except Exception as exc:  # bleak raises several types for a dropped link
                log.debug("%s arm: write failed: %s", self.side, exc)
                return None
            finally:
                self._waiting = None

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        with contextlib.suppress(Exception):
            if client.is_connected:
                await client.disconnect()


# ---------------------------------------------------------------- the driver


class G1Glasses:
    """The Glasses protocol for a pair of G1. Connects in the background and reconnects after a drop."""

    name = "g1"

    def __init__(self, channel: str | None = None, *, heartbeat_every: float = HEARTBEAT_EVERY,
                 scan_seconds: float = SCAN_SECONDS) -> None:  # fmt: skip
        self.channel = channel
        self.heartbeat_every = heartbeat_every
        self.scan_seconds = scan_seconds
        self.status = "not started"
        self.screens_sent = 0
        self._arms: dict[str, _Arm] = {}
        self._wanted: list[str] = []
        self._sent: list[str] | None = None
        self._wake = asyncio.Event()
        self._lost = False
        self._stopping = False
        self._task: asyncio.Task | None = None
        self._tap_handlers: list[Callable[[str], None]] = []
        self._raw_handlers: list[Callable[[str, bytes], None]] = []
        self._last_touch: tuple[str, int, float] | None = None
        self._text_seq = 0
        self._beat_seq = 0

    # -- the Glasses protocol

    @property
    def connected(self) -> bool:
        return len(self._arms) == 2 and all(a.connected for a in self._arms.values()) and not self._lost

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stopping = False
            self._task = asyncio.create_task(self._run(), name="g1-glasses")

    async def show(self, lines: list[str]) -> None:
        self._wanted = list(lines)
        self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        await self._close_arms()
        self.status = "stopped"

    def on_tap(self, handler: Callable[[str], None]) -> None:
        self._tap_handlers.append(handler)

    # -- extras for tools/glasses_check.py

    def on_raw(self, handler: Callable[[str, bytes], None]) -> None:
        """Every notification from either arm, as (arm, bytes)."""
        self._raw_handlers.append(handler)

    async def wait_connected(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.connected:
                return True
            await asyncio.sleep(0.2)
        return self.connected

    async def wait_sent(self, lines: list[str], timeout: float) -> bool:
        """True once exactly these lines were acknowledged by both arms."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._sent == list(lines):
                return True
            await asyncio.sleep(0.1)
        return self._sent == list(lines)

    # -- the background task

    async def _run(self) -> None:
        delay = 1.0
        while not self._stopping:
            try:
                await self._session()
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # any radio failure: log, wait, try again
                self.status = f"not connected: {exc}"
                log.warning("glasses: %s", exc)
            finally:
                await self._close_arms()
            if self._stopping:
                break
            self.status += f" (retrying in {delay:.0f} s)"
            await asyncio.sleep(delay)
            delay = min(delay * 2, RETRY_MAX)

    async def _session(self) -> None:
        self.status = "scanning"
        if self.channel is None:
            # No channel set: scan the full time and refuse when several pairs are in range, since the
            # link has no pairing and a stranger's glasses would otherwise get our screens and taps.
            found = await scan(self.scan_seconds, None, stop_on_pair=False)
            channels = {p[0] for p in (parse_name(f.name) for f in found) if p is not None}
            if len(channels) > 1:
                raise ConnectionError(
                    f"several G1 pairs in range (channels {sorted(channels)}): "
                    "set [glasses] channel in config.toml"
                )
        else:
            found = await scan(self.scan_seconds, self.channel)
        pair = pick_pair(found, self.channel)
        if pair is None:
            raise ConnectionError("no G1 pair found (asleep, in the case, or connected to the phone app?)")
        self._lost = False
        for side, found in zip(("L", "R"), pair, strict=True):
            self.status = f"connecting to {found.name}"
            arm = _Arm(side, found, self._notified, self._arm_lost)
            self._arms[side] = arm
            await arm.connect()
        self.status = "connected"
        log.info("glasses connected: %s + %s", pair[0].name, pair[1].name)
        self._sent = None  # whatever the glasses show now is not ours
        self._wake.set()

        loop = asyncio.get_running_loop()
        next_beat = loop.time() + self.heartbeat_every
        missed = 0
        while not self._stopping:
            if not self.connected:
                raise ConnectionError("an arm disconnected")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=max(0.05, next_beat - loop.time()))
            self._wake.clear()
            if not self.connected:
                raise ConnectionError("an arm disconnected")
            wanted = list(self._wanted)
            if wanted != self._sent:
                if await self._send_screen(wanted):
                    self._sent = wanted
                else:
                    await asyncio.sleep(0.3)
                    self._wake.set()  # try again with whatever is newest by then
            if loop.time() >= next_beat:
                next_beat = loop.time() + self.heartbeat_every
                if await self._heartbeat():
                    missed = 0
                else:
                    missed += 1
                    if missed >= 3:
                        raise ConnectionError("no heartbeat answer")

    async def _send_screen(self, lines: list[str]) -> bool:
        mtus = [m for m in (a.mtu for a in self._arms.values()) if m and m > 23]
        chunk = min([TEXT_CHUNK] + [m - 3 - TEXT_HEADER for m in mtus])
        packets = text_packets(screen_text(lines), self._text_seq, chunk)
        self._text_seq = (self._text_seq + 1) & 0xFF
        for side in ("L", "R"):  # left first; the right only after the left acknowledged every packet
            arm = self._arms.get(side)
            if arm is None:
                return False
            for packet in packets:
                reply = await arm.request(packet)
                if reply is None or not is_ack(packet, reply):
                    log.debug(
                        "glasses: %s arm refused a text packet: %s", side, reply.hex() if reply else None
                    )
                    return False
        self.screens_sent += 1
        return True

    async def _heartbeat(self) -> bool:
        packet = heartbeat_packet(self._beat_seq)
        self._beat_seq += 1
        for side in ("L", "R"):
            arm = self._arms.get(side)
            reply = await arm.request(packet, timeout=1.5) if arm else None
            if reply is None or not is_ack(packet, reply):
                return False
        return True

    async def _close_arms(self) -> None:
        arms, self._arms = list(self._arms.values()), {}
        for arm in arms:
            await arm.close()

    # -- callbacks from bleak (they run on the event loop)

    def _arm_lost(self, side: str) -> None:
        log.info("glasses: %s arm disconnected", side)
        self._lost = True
        self._wake.set()

    def _notified(self, side: str, data: bytes) -> None:
        for handler in list(self._raw_handlers):
            try:
                handler(side, data)
            except Exception:
                log.exception("raw glasses handler failed")
        if not data or data[0] != CMD_TOUCH or len(data) < 2:
            return
        now = time.monotonic()
        last = self._last_touch
        self._last_touch = (side, data[1], now)
        if last and last[0] != side and last[1] == data[1] and now - last[2] < SAME_TOUCH_WINDOW:
            return
        # A double tap may close our screen on the glasses' side, so send the current one again.
        self._sent = None
        self._wake.set()
        direction = touch_dir(side, data)
        if direction is None:
            return
        for handler in list(self._tap_handlers):
            try:
                handler(direction)
            except Exception:
                log.exception("tap handler failed")
