"""Driver for Even Realities G1 glasses running Glassly's custom firmware ("G1CFW"), on `bleak`.

The firmware and its protocol are the work of the Glassly G1 custom firmware project,
https://github.com/tetramo-labs/glassly-g1-cfw. This driver is our own implementation of the documented
behaviour (see `cfwproto.py` and docs/glasses-glassly.md).

How it works: `show_scene()` only stores the newest draw list. One background task per arm does all Bluetooth
work: find the pair, connect, PING (asleep in a closed case = no answer), switch on tap reports, then send the
newest scene as one stream message whenever it changed. Both arms get the same scene; each arm draws its own
lens. Taps from either arm become nav directions through GESTURES below.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import cfwproto as p
from .head import HeadGestures

log = logging.getLogger(__name__)

# (arm, gesture code) -> nav direction; arm None matches either arm. Codes: 1 single, 2 double, 3 triple tap.
# A single tap only moves the focus: a brush of the arm or pushing the glasses up reads as one tap, so the one
# action that speaks ("ok") needs a deliberate double tap.
GESTURES: dict[tuple[str | None, int], str] = {
    ("R", 1): "right",  # next option
    ("L", 1): "left",  # previous option
    ("R", 2): "ok",  # say / pick the focused item
    ("L", 2): "back",
    (None, 3): "down",  # next row
}

UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
UART_WRITE = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
UART_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

NAME_RE = re.compile(r"Even G1(?:V\d+)?_(?P<channel>\d+)_(?P<side>[LR])_[0-9A-Fa-f]{6}$")

SCAN_SECONDS = 8.0
CONNECT_TIMEOUT = 15.0
REQUEST_TIMEOUT = 3.0
ACK_TIMEOUT = 3.0
MIN_INTERVAL = 0.25  # at most four scenes a second
BACKOFF_START, BACKOFF_MAX = 1.0, 30.0
IMU_PERIOD_MS = 50
STOP_TIMEOUT = 6.0


class Asleep(ConnectionError):
    """Connected, but the command channel does not answer: the glasses sleep in the closed case."""


def parse_name(name: str | None) -> tuple[str, str] | None:
    """(channel, side) for a G1 arm's advertised name, else None."""
    m = NAME_RE.match(name or "")
    return (m.group("channel"), m.group("side")) if m else None


def choose_pair(seen: dict[str, tuple[Any, str, int]], channel: str | None) -> dict[str, Any] | None:
    """From {address: (device, name, rssi)} pick one L and one R with the same channel; the named channel if
    given, else the pair with the strongest weaker arm. Returns {"L": device, "R": device, "channel": ch}."""
    arms: dict[str, dict[str, tuple[Any, int]]] = {}
    for device, name, rssi in seen.values():
        parsed = parse_name(name)
        if parsed is None:
            continue
        ch, side = parsed
        best = arms.setdefault(ch, {}).get(side)
        if best is None or rssi > best[1]:
            arms[ch][side] = (device, rssi)
    pairs = {ch: a for ch, a in arms.items() if "L" in a and "R" in a}
    if channel:
        pairs = {ch: a for ch, a in pairs.items() if ch == str(channel)}
    if not pairs:
        return None
    ch = max(pairs, key=lambda c: min(pairs[c]["L"][1], pairs[c]["R"][1]))
    return {"L": pairs[ch]["L"][0], "R": pairs[ch]["R"][0], "channel": ch}


def several_channels(seen: dict[str, tuple[Any, str, int]]) -> list[str]:
    """The channels of every arm seen (a lone arm counts), sorted, when there is more than one; else []."""
    channels = sorted({p[0] for _d, n, _r in seen.values() if (p := parse_name(n))})
    return channels if len(channels) > 1 else []


async def scan(seconds: float = SCAN_SECONDS) -> dict[str, tuple[Any, str, int]]:
    """Every G1 arm seen: {address: (device, name, rssi)}."""
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    out = {}
    for address, (device, adv) in found.items():
        name = adv.local_name or device.name or ""
        if parse_name(name):
            out[address] = (device, name, adv.rssi)
    return out


class CfwLink:
    """Requests and stream messages over one arm's Nordic UART connection."""

    def __init__(self, client: Any, side: str, on_unsolicited: Callable[[str, bytes], None] | None = None):
        self.client = client
        self.side = side
        self.on_unsolicited = on_unsolicited
        self.replies: asyncio.Queue[p.Reply] = asyncio.Queue()
        self.lock = asyncio.Lock()
        self.seq = 0
        self.char = client.services.get_characteristic(UART_WRITE)
        if self.char is None or client.services.get_characteristic(UART_NOTIFY) is None:
            raise ConnectionError("no Nordic UART service on this arm")
        self.identity: p.Identity | None = None

    @property
    def revision(self) -> int | None:
        return self.identity.revision if self.identity else None

    @property
    def packet_size(self) -> int:
        size = getattr(self.char, "max_write_without_response_size", 20) or 20
        return max(20, min(int(size), p.MAX_PACKET))

    def _on_notify(self, _sender: Any, data: bytearray) -> None:
        data = bytes(data)
        if len(data) >= 2 and data[0] == p.SID and data[1] in p.UNSOLICITED:
            if self.on_unsolicited:
                try:
                    self.on_unsolicited(self.side, data)
                except Exception:
                    log.exception("glasses %s: event handler failed", self.side)
            return
        reply = p.parse_reply(data)
        if reply is not None:
            self.replies.put_nowait(reply)

    async def open(self) -> None:
        await self.client.start_notify(UART_NOTIFY, self._on_notify)

    def _drain(self) -> None:
        while not self.replies.empty():
            self.replies.get_nowait()

    async def request(self, packet: bytes, timeout: float = REQUEST_TIMEOUT) -> p.Reply:
        """One command, answered by one reply with the same sub-command."""
        sub = packet[1] if len(packet) > 1 else 0xFF
        async with self.lock:
            self._drain()
            with_response = "write" in (self.char.properties or [])
            await self.client.write_gatt_char(self.char, packet, response=with_response)
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"no reply to {sub:#04x}")
                reply = await asyncio.wait_for(self.replies.get(), left)
                if reply.sub == sub:
                    return reply

    async def ping(self, timeout: float = REQUEST_TIMEOUT) -> p.Identity:
        try:
            reply = await self.request(p.ping(), timeout)
        except TimeoutError as e:
            raise Asleep("connected but no reply to PING") from e
        identity = p.parse_ping(reply.body) if reply.ok else None
        if identity is None:
            raise ConnectionError("this arm does not run the Glassly firmware (no G1CFW identity)")
        self.identity = identity
        return identity

    async def send_message(self, message: bytes, once: bool = False, timeout: float = ACK_TIMEOUT) -> int:
        """Send one stream message and wait for its acknowledgement; returns the status."""
        async with self.lock:
            self._drain()
            packets = p.stream_packets(message, self.seq, self.packet_size, once=once)
            first = self.seq
            last = (first + len(packets) - 1) & 0xFF
            self.seq = (first + len(packets)) & 0xFF
            for packet in packets:
                await self.client.write_gatt_char(self.char, packet, response=False)
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("no stream acknowledgement")
                reply = await asyncio.wait_for(self.replies.get(), left)
                ack = p.parse_stream_ack(reply)
                if ack is None:
                    continue
                status, seq, _done = ack
                if (seq - first) & 0xFF >= len(packets):
                    continue  # a stale reply for an older message
                if status in (p.OK, p.PANEL_OFF) and seq != last:
                    continue
                return status


@dataclass
class _Arm:
    side: str
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    link: CfwLink | None = None
    task: asyncio.Task | None = None
    last_sent: bytes | None = None
    panel_off: bool = False
    last_send_at: float = 0.0
    streaming_imu: bool = False
    state: str = "idle"


class G1Cfw:
    """The Glasses protocol for the Glassly firmware, plus `show_scene`."""

    def __init__(
        self,
        channel: str | None = None,
        force_panel: bool = False,
        head: bool = False,
        head_options: dict | None = None,
        scan_seconds: float = SCAN_SECONDS,
    ) -> None:
        self.channel = str(channel) if channel else None
        self.force_panel = force_panel
        self.head = HeadGestures(**(head_options or {})) if head else None
        self.scan_seconds = scan_seconds
        self._arms = {"L": _Arm("L"), "R": _Arm("R")}
        self._scene: list[dict] = []
        self._handler: Callable[[str], None] | None = None
        self._stopping = False
        self._pair: dict[str, Any] | None = None
        self._scan_lock = asyncio.Lock()
        self._failures = 0

    @classmethod
    def from_config(cls, cfg: Any) -> G1Cfw:
        head_options = {}
        for key in ("tilt_axis", "tilt_sign", "nod_axis", "nod_sign", "tilt_threshold", "nod_threshold"):
            value = getattr(cfg, f"head_{key}", None)
            if value is not None:
                head_options[key] = value
        return cls(
            channel=getattr(cfg, "channel", "") or None,
            force_panel=bool(getattr(cfg, "force_panel", False)),
            head=bool(getattr(cfg, "head", False)),
            head_options=head_options,
        )

    # ------------------------------------------------------------ the Glasses protocol

    @property
    def connected(self) -> bool:
        return any(a.link is not None and a.state == "ready" for a in self._arms.values())

    async def start(self) -> None:
        self._stopping = False
        for arm in self._arms.values():
            if arm.task is None or arm.task.done():
                arm.task = asyncio.create_task(self._run_arm(arm), name=f"g1cfw-{arm.side}")

    async def show(self, lines: list[str]) -> None:
        """The Glassly firmware draws scenes only; see show_scene."""
        return None

    async def show_scene(self, scene: list[dict]) -> None:
        if scene == self._scene:
            return
        self._scene = list(scene)
        for arm in self._arms.values():
            arm.wake.set()

    def on_tap(self, handler: Callable[[str], None]) -> None:
        self._handler = handler

    async def stop(self) -> None:
        """Each connected arm restores the tap setting, blanks its lens and disconnects."""
        self._stopping = True
        for arm in self._arms.values():
            arm.wake.set()
        tasks = [a.task for a in self._arms.values() if a.task is not None]
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=STOP_TIMEOUT)
            for task in pending:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        for arm in self._arms.values():
            arm.task = None

    # ------------------------------------------------------------ per-arm work

    def _set_state(self, arm: _Arm, new: str, detail: str = "") -> None:
        if arm.state != new:
            arm.state = new
            log.info("glasses %s: %s%s", arm.side, new, f" ({detail})" if detail else "")

    async def _locate(self, side: str) -> Any:
        async with self._scan_lock:
            if self._pair is None:
                seen = await scan(self.scan_seconds)
                if not self.channel:
                    channels = several_channels(seen)
                    if channels:
                        # Never pick someone else's glasses at a crowded venue: ask for the channel.
                        raise ConnectionError(
                            f"several G1 pairs in range (channels {channels}): "
                            "set [glasses] channel in config.toml"
                        )
                pair = choose_pair(seen, self.channel)
                if pair is None:
                    sides = {parse_name(n)[1] for _d, n, _r in seen.values() if parse_name(n)}
                    what = "only one arm" if sides else "no G1 arm"
                    where = f" on channel {self.channel}" if self.channel else ""
                    raise ConnectionError(f"{what} found{where}")
                self._pair = pair
                log.info("glasses: found the pair on channel %s", pair["channel"])
            return self._pair[side]

    async def _run_arm(self, arm: _Arm) -> None:
        backoff = BACKOFF_START
        while not self._stopping:
            started = time.monotonic()
            try:
                self._set_state(arm, "searching")
                device = await self._locate(arm.side)
                await self._session(arm, device)
            except asyncio.CancelledError:
                raise
            except Asleep:
                self._set_state(arm, "asleep", "no reply: take the glasses out of the case or open the lid")
            except Exception as e:  # the radio in a crowded hall: log, back off, try again
                self._set_state(arm, "disconnected", type(e).__name__ + (f": {e}" if str(e) else ""))
                self._failures += 1
                if self._failures >= 4:
                    self._pair = None  # rescan: the addresses may be stale
                    self._failures = 0
            finally:
                arm.link = None
                arm.streaming_imu = False
            if self._stopping:
                break
            if time.monotonic() - started > 30:
                backoff = BACKOFF_START
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_MAX)

    async def _session(self, arm: _Arm, device: Any) -> None:
        from bleak import BleakClient

        lost = asyncio.Event()

        def on_disconnect(_client: Any) -> None:
            lost.set()
            arm.wake.set()

        self._set_state(arm, "connecting")
        client_cm = BleakClient(device, timeout=CONNECT_TIMEOUT, disconnected_callback=on_disconnect)
        async with client_cm as client:
            link = CfwLink(client, arm.side, self._on_unsolicited)
            await link.open()
            identity = await link.ping()
            self._failures = 0
            info = await link.request(p.info())
            details = p.parse_info(info.body) if info.ok else None
            log.info("glasses %s: %s, packet %d bytes, panel %s", arm.side, identity, link.packet_size,
                     "on" if details and details["powered"] else "off")  # fmt: skip
            await self._configure(arm, link)
            arm.link = link
            arm.last_sent = None  # a new connection gets the scene again
            self._set_state(arm, "ready")
            arm.wake.set()
            while not self._stopping and not lost.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(arm.wake.wait(), 1.0)
                arm.wake.clear()
                if self._stopping or lost.is_set():
                    break
                await self._push(arm, link)
            if self._stopping and not lost.is_set():
                await self._release(arm, link)
                return
            if lost.is_set():
                raise ConnectionError("connection lost")

    async def _configure(self, arm: _Arm, link: CfwLink) -> None:
        rev = link.revision or 0
        if rev >= p.REV_GESTURES:
            flags = p.IN_REPORT_GESTURES | p.IN_KEEP_GESTURES
            if rev >= p.REV_EVENTS:
                flags |= p.IN_REPORT_EVENTS
            if self.force_panel:
                flags |= p.IN_HOST_PANEL
            reply = await link.request(p.input_control(flags))
            if not reply.ok:
                log.warning("glasses %s: gesture setting refused (%s)", arm.side, p.status_name(reply.status))
        if self.force_panel:
            reply = await link.request(p.panel(p.PANEL_FORCE_ON))
            log.info("glasses %s: panel forced on (%s)", arm.side, p.status_name(reply.status))
        if self.head is not None and arm.side == "R" and rev >= p.REV_IMU_STREAM:
            reply = await link.request(p.imu_control(IMU_PERIOD_MS, 0xFFFF))
            arm.streaming_imu = reply.ok
            log.info("glasses R: head motion %s", "streaming" if reply.ok else "refused")

    async def _push(self, arm: _Arm, link: CfwLink) -> None:
        wait = arm.last_send_at + MIN_INTERVAL - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        message = p.compile_scene(self._scene, link.revision)
        if message == arm.last_sent and not arm.panel_off:
            return
        arm.last_send_at = time.monotonic()
        try:
            status = await link.send_message(message)
        except TimeoutError:
            # Resend once; from revision 41 the glasses answer a repeat without running it twice.
            status = await link.send_message(message, once=(link.revision or 0) >= p.REV_ONCE)
        arm.last_sent = message
        if status == p.PANEL_OFF:
            if not arm.panel_off:
                log.info("glasses %s: panel off (not worn?); the scene waits in the frame", arm.side)
            arm.panel_off = True
        elif status == p.OK:
            if arm.panel_off:
                log.info("glasses %s: panel on, scene shown", arm.side)
            arm.panel_off = False
        else:
            log.warning("glasses %s: scene refused (%s)", arm.side, p.status_name(status))
            arm.panel_off = False

    async def _release(self, arm: _Arm, link: CfwLink) -> None:
        """Give the taps back to the stock handler, blank the lens, stop motion, disconnect."""
        with contextlib.suppress(Exception):
            if (link.revision or 0) >= p.REV_GESTURES:
                await link.request(p.input_control(0), 1.5)
            await link.request(p.fill(0, 0, p.CANVAS_W, p.CANVAS_H, 0, push=True), 1.5)
            if arm.streaming_imu:
                await link.request(p.imu_control(IMU_PERIOD_MS, 0), 1.5)
        with contextlib.suppress(Exception):
            await link.client.disconnect()
        self._set_state(arm, "stopped")

    # ------------------------------------------------------------ events

    def _on_unsolicited(self, side: str, data: bytes) -> None:
        event = p.parse_input_event(data)
        if event is not None:
            if event.kind == p.CLASS_GESTURE:
                self._gesture(side, event.code)
            elif event.kind == p.CLASS_EVENT and event.code == p.EVENT_WORN:
                for arm in self._arms.values():
                    if arm.panel_off:
                        arm.wake.set()
            return
        sample = p.parse_imu_sample(data)
        if sample is not None and self.head is not None:
            direction = self.head.feed(time.monotonic(), sample.words)
            if direction:
                self._emit(direction)

    def _gesture(self, side: str, code: int) -> None:
        direction = GESTURES.get((side, code)) or GESTURES.get((None, code))
        if direction is not None:
            self._emit(direction)

    def _emit(self, direction: str) -> None:
        if self._handler is None:
            return
        try:
            self._handler(direction)
        except Exception:
            log.exception("glasses: tap handler failed")
