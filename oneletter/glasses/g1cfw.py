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
# The mapping agreed for round 2 (BUILD_SPEC section 13): one hand on the right temple speaks, the left one
# steps through the options.
GESTURES: dict[tuple[str | None, int], str] = {
    ("R", 1): "ok",  # say the highlighted answer
    ("L", 1): "right",  # next option
    (None, 2): "back",
    (None, 3): "down",  # next row
}
GESTURE_TABLE = (
    ("Right temple, single tap", "ok", "say the highlighted answer"),
    ("Left temple, single tap", "right", "next option"),
    ("Double tap, either temple", "back", "back"),
    ("Triple tap, either temple", "down", "next row"),
)


def nav_for(side: str, code: int) -> str | None:
    """The nav direction for a gesture code from one arm, or None."""
    return GESTURES.get((side, code)) or GESTURES.get((None, code))


UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
UART_WRITE = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
UART_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

NAME_RE = re.compile(r"Even G1(?:V\d+)?_(?P<channel>\d+)_(?P<side>[LR])_[0-9A-Fa-f]{6}$")

SCAN_SECONDS = 8.0
CONNECT_TIMEOUT = 15.0
REQUEST_TIMEOUT = 3.0
ACK_TIMEOUT = 3.0
MIN_INTERVAL = 0.0  # no rate limit: each arm sends the newest scene as soon as the last one is acknowledged
DRAW_MODE = "outline"  # cfwproto.compile_update mode: the fastest in the bench (docs/glasses-glassly.md)
PAIR_TIMEOUT = 8.0
BACKOFF_START, BACKOFF_MAX = 1.0, 30.0
IMU_PERIOD_MS = 50
STOP_TIMEOUT = 6.0
FORGET_AFTER = 4
RETRY_DELAY = 0.2
MAX_RETRIES = 3
# A stale bond: the laptop's record of one arm no longer matches the arm's, so the link comes up and is
# dropped at the security step (BlueZ: "le-connection-abort-by-local"). Seen once: one arm timed out on
# every connect while the other was fine, and worked again only after the record was removed and the
# driver paired afresh. The driver now does that itself, at most once per arm every REPAIR_EVERY seconds.
STALE_AFTER = 3  # failed connects in a row on a bonded arm, while the other arm is ready
REPAIR_EVERY = 300.0
UNPAIR_TIMEOUT = 10.0
STALE_TEXT = ("le-connection-abort-by-local",)
STALE_BY_TEXT = "BlueZ: le-connection-abort-by-local"
# Failed connects alone also happen when an arm is out of range, asleep or out of battery while the other
# works (seen 29 Nov: three timeouts in a row, then the arm stopped advertising). So before a bond is removed
# for that reason, a short scan must see the arm: a stale-bond arm in range advertises, an absent one
# does not.
PRESENT_SCAN_SECONDS = 4.0


def bonded(device: Any) -> bool | None:
    """Whether BlueZ holds a bond with this device (its Bonded or Paired property); None when unknown."""
    details = getattr(device, "details", None)
    props = details.get("props") if isinstance(details, dict) else None
    if not isinstance(props, dict) or not ("Bonded" in props or "Paired" in props):
        return None
    return bool(props.get("Bonded") or props.get("Paired"))


def says_stale(error: BaseException) -> bool:
    """True when the error text is BlueZ's sign of a bond the arm no longer accepts."""
    text = " ".join(str(part) for part in (error, getattr(error, "dbus_error_details", None) or "")).lower()
    return any(marker in text for marker in STALE_TEXT)


async def unpair(device: Any) -> None:
    """Remove the laptop's record of this arm (bleak's unpair: BlueZ RemoveDevice; no connection needed).
    The next connection then pairs afresh (`secure`). A record that is already gone counts as removed."""
    from bleak import BleakClient

    client = BleakClient(device)
    try:
        await asyncio.wait_for(client.unpair(), UNPAIR_TIMEOUT)
    except Exception as e:
        if type(e).__name__ == "BleakDeviceNotFoundError":
            return
        raise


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


def arm_on_channel(seen: dict[str, tuple[Any, str, int]], channel: str, side: str) -> Any | None:
    """The strongest arm of `side` seen on `channel`, or None. Lets one arm work while its partner is away."""
    best: tuple[Any, int] | None = None
    for device, name, rssi in seen.values():
        if parse_name(name) == (str(channel), side) and (best is None or rssi > best[1]):
            best = (device, rssi)
    return best[0] if best else None


def several_channels(seen: dict[str, tuple[Any, str, int]]) -> list[str]:
    """The channels of every arm seen (a lone arm counts), sorted, when there is more than one; else []."""
    channels = sorted({p[0] for _d, n, _r in seen.values() if (p := parse_name(n))})
    return channels if len(channels) > 1 else []


async def connected_arms() -> dict[str, tuple[Any, str, int]]:
    """G1 arms the system's Bluetooth stack already holds a link to: {address: (device, name, 0)}.

    A bonded arm that woke up in an open case reconnects to this laptop by itself; while that link is up it
    stops advertising, so a scan never sees it. bleak can use such a link directly. RSSI is unknown, so 0
    (stronger than any advertisement). Empty when the stack cannot be asked (older bleak, other systems)."""
    try:
        from bleak import BleakAdapter

        adapter = await BleakAdapter.get()
        devices = await adapter.get_connected_devices([UART_SERVICE])
    except Exception as e:  # never let this stop the scan that follows
        log.debug("glasses: could not list connected devices (%s)", e)
        return {}
    out: dict[str, tuple[Any, str, int]] = {}
    for device in devices:
        name = device.name or ""
        if parse_name(name):
            out[device.address] = (device, name, 0)
    return out


async def scan(seconds: float = SCAN_SECONDS, channel: str | None = None) -> dict[str, tuple[Any, str, int]]:
    """Every G1 arm seen: {address: (device, name, rssi)}, including arms already connected to this laptop
    (`connected_arms`). With a channel the scan ends as soon as both arms of that pair were seen, so a named
    pair is found in about a second instead of `seconds`, and at once when both are already connected."""
    from bleak import BleakScanner

    out: dict[str, tuple[Any, str, int]] = await connected_arms()
    if channel and choose_pair(out, channel) is not None:
        return out
    both = asyncio.Event()

    def seen(device: Any, adv: Any) -> None:
        name = adv.local_name or device.name or ""
        parsed = parse_name(name)
        if not parsed:
            return
        out[device.address] = (device, name, adv.rssi)
        if channel and choose_pair(out, channel) is not None:
            both.set()

    async with BleakScanner(detection_callback=seen):
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(both.wait(), seconds)
    return out


async def secure(client: Any, timeout: float = PAIR_TIMEOUT) -> float:
    """Pair (bond) with the arm; returns the seconds it took. A no-op when BlueZ already holds the bond.

    The firmware asks for security level 2 about five seconds after connecting and hangs up when pairing
    does not complete, and answers nothing before it. Pairing the laptop removes the phone's bond."""
    started = time.monotonic()
    pair = getattr(client, "pair", None)
    if pair is not None:
        await asyncio.wait_for(pair(), timeout)
    return time.monotonic() - started


async def acquire_packet_size(client: Any) -> int | None:
    """The real write size of the link, or None when the backend cannot say.

    On BlueZ the characteristic's own `max_write_without_response_size` keeps the default 20 (measured: it
    never changed, even 1.5 s after connecting), because bleak only learns the negotiated MTU through
    AcquireWrite; `_acquire_mtu()` does that (measured: MTU 498, so 495 bytes per write)."""
    backend = getattr(client, "_backend", None)
    acquire = getattr(backend, "_acquire_mtu", None)
    if acquire is None:
        return None
    try:
        await acquire()
        mtu = int(backend.mtu_size)
    except Exception as e:  # noqa: BLE001 - fall back to the characteristic's value
        log.debug("could not read the MTU: %s", e)
        return None
    return mtu - 3 if mtu > 23 else None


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
        self.write_size: int | None = None  # from the MTU, see acquire_packet_size

    @property
    def revision(self) -> int | None:
        return self.identity.revision if self.identity else None

    @property
    def packet_size(self) -> int:
        size = getattr(self.char, "max_write_without_response_size", 20) or 20
        size = max(int(size), self.write_size or 0)
        return max(20, min(size, p.MAX_PACKET))

    async def prepare(self) -> float:
        """Pair, learn the packet size and switch notifications on; returns the pairing seconds."""
        took = await secure(self.client)
        self.write_size = await acquire_packet_size(self.client)
        await self.open()
        return took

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
    last_scene: list[dict] | None = None  # what the frame holds; None = unknown, redraw it all
    shown_gen: int = 0  # the newest scene generation this arm acknowledged
    panel_off: bool = False
    last_send_at: float = 0.0
    streaming_imu: bool = False
    state: str = "idle"
    failures: int = 0  # failed sessions in a row; after FORGET_AFTER this arm's address is scanned again
    connect_failures: int = 0  # sessions in a row that failed before the arm answered PING
    answered: bool = False  # this session's PING was answered (a later failure is not a pairing problem)
    repaired_at: float | None = None  # when this arm's stale bond was last removed (time.monotonic)
    refused: int = 0  # refused scenes in a row; each is retried once after RETRY_DELAY, up to MAX_RETRIES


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
        self._gen = 0  # scene generation, one per show_scene that changed something
        self._handed: dict[int, float] = {}  # generation -> when it was handed over
        self._timed = 0
        self.last_ms: float | None = None  # seconds: scene handed over until every connected arm acknowledged
        self.draw_mode = DRAW_MODE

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
        self._gen += 1
        self._handed[self._gen] = time.monotonic()
        for old in [g for g in self._handed if g < self._gen - 16]:
            del self._handed[old]
        for arm in self._arms.values():
            arm.wake.set()

    def _acknowledged(self, arm: _Arm, gen: int) -> None:
        """Record that `arm` shows generation `gen`; set last_ms once every connected arm shows it."""
        arm.shown_gen = max(arm.shown_gen, gen)
        live = [a for a in self._arms.values() if a.link is not None and a.state == "ready"] or [arm]
        done = min(a.shown_gen for a in live)
        if done > self._timed and done in self._handed:
            self.last_ms = time.monotonic() - self._handed[done]
            self._timed = done

    def on_tap(self, handler: Callable[[str], None]) -> None:
        self._handler = handler

    async def stop(self) -> None:
        """Each connected arm restores the tap setting, blanks its lens and disconnects."""
        self._stopping = True
        for arm in self._arms.values():
            arm.wake.set()
            if arm.task is not None and arm.state in ("searching", "disconnected", "asleep"):
                arm.task.cancel()  # not connected: nothing to blank, so do not wait out an 8 s scan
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
        """This arm's device: the cached address, else a scan. Addresses are kept per arm."""
        async with self._scan_lock:
            if self._pair is not None and side in self._pair:
                return self._pair[side]
            seen = await scan(self.scan_seconds, self.channel)
            if not self.channel:
                channels = several_channels(seen)
                if channels:
                    # Never pick someone else's glasses at a crowded venue: ask for the channel.
                    raise ConnectionError(
                        f"several G1 pairs in range (channels {channels}): "
                        "set [glasses] channel in config.toml"
                    )
            pair = choose_pair(seen, self.channel)
            if pair is not None:
                self._pair = pair
                log.info("glasses: found the pair on channel %s", pair["channel"])
                return pair[side]
            lone = arm_on_channel(seen, self.channel, side) if self.channel else None
            if lone is not None:
                # Only with a named channel is a lone arm surely ours: use it while its partner is away.
                self._pair = {**(self._pair or {}), side: lone, "channel": self.channel}
                log.info("glasses %s: found on channel %s without its partner", side, self.channel)
                return lone
            sides = {parse_name(n)[1] for _d, n, _r in seen.values() if parse_name(n)}
            what = "only one arm" if sides else "no G1 arm"
            where = f" on channel {self.channel}" if self.channel else ""
            raise ConnectionError(f"{what} found{where}")

    def _forget_address(self, side: str) -> None:
        """Scan again for this arm only; the other arm keeps its own address."""
        if self._pair is None:
            return
        self._pair.pop(side, None)
        if not any(k in self._pair for k in ("L", "R")):
            self._pair = None

    def _stale_reason(self, arm: _Arm, device: Any, error: BaseException) -> str | None:
        """Why this arm's bond looks stale after a failed connect, or None. At most once per REPAIR_EVERY."""
        now = time.monotonic()
        if arm.repaired_at is not None and now - arm.repaired_at < REPAIR_EVERY:
            return None
        if says_stale(error):
            return STALE_BY_TEXT
        other = self._arms["R" if arm.side == "L" else "L"]
        if (
            arm.connect_failures >= STALE_AFTER
            and other.state == "ready"
            and other.link is not None
            and bonded(device) is True
        ):
            return f"{arm.connect_failures} failed connects in a row while {other.side} is fine"
        return None

    async def _present(self, arm: _Arm, device: Any) -> bool:
        """Whether a short scan sees this arm now (advertising, or linked to the laptop). An arm that is
        asleep, out of range or out of battery is not seen, and its good bond must not be removed."""
        try:
            async with self._scan_lock:
                seen = await scan(PRESENT_SCAN_SECONDS, self.channel)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - no scan, no removal
            log.debug("glasses %s: presence scan failed (%s)", arm.side, e)
            return False
        address = getattr(device, "address", None)
        if address is not None and address in seen:
            return True
        return bool(self.channel) and arm_on_channel(seen, str(self.channel), arm.side) is not None

    async def _repair(self, arm: _Arm, device: Any, reason: str) -> bool:
        """Remove the laptop's record of this arm so the next connect pairs afresh. One log line."""
        arm.repaired_at = time.monotonic()
        arm.connect_failures = 0
        arm.failures = 0
        self._forget_address(arm.side)  # the record and its address are gone: find the arm by a new scan
        try:
            await unpair(device)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - log and go on retrying as before
            log.warning("glasses %s: pairing looks stale (%s) but the laptop's record could not be removed"
                        " (%s: %s)", arm.side, reason, type(e).__name__, e)  # fmt: skip
            return False
        log.warning("glasses %s: pairing looked stale (%s); removed the laptop's record for this arm, pairing"
                    " afresh", arm.side, reason)  # fmt: skip
        return True

    async def _run_arm(self, arm: _Arm) -> None:
        backoff = BACKOFF_START
        while not self._stopping:
            started = time.monotonic()
            device: Any = None
            stale: str | None = None
            arm.answered = False
            try:
                self._set_state(arm, "searching")
                device = await self._locate(arm.side)
                await self._session(arm, device)
            except asyncio.CancelledError:
                raise
            except Asleep:
                arm.connect_failures = 0  # the link and the pairing held; only the command channel is silent
                self._set_state(arm, "asleep", "no reply: take the glasses out of the case or open the lid")
            except Exception as e:  # the radio in a crowded hall: log, back off, try again
                # before PING answered (pairing included); a failure after it is not a pairing problem
                failed_connecting = arm.state == "connecting" and not arm.answered
                self._set_state(arm, "disconnected", type(e).__name__ + (f": {e}" if str(e) else ""))
                arm.failures += 1
                if failed_connecting:
                    arm.connect_failures += 1
                    stale = self._stale_reason(arm, device, e)
                if arm.failures >= FORGET_AFTER and self._pair is not None:
                    # Rescan for this arm only: its address may be stale. The other arm keeps its own.
                    self._forget_address(arm.side)
                    arm.failures = 0
            finally:
                arm.link = None
                arm.streaming_imu = False
            if self._stopping:
                break
            if stale is not None and device is not None and stale != STALE_BY_TEXT:
                if not await self._present(arm, device):
                    log.info("glasses %s: %s, but the arm is not in range now; its pairing is kept", arm.side,
                             stale)  # fmt: skip
                    stale = None
            if stale is not None and device is not None and await self._repair(arm, device, stale):
                backoff = BACKOFF_START  # pair afresh at once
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
            paired = await link.prepare()
            identity = await link.ping()
            arm.answered = True
            arm.failures = 0
            arm.connect_failures = 0
            info = await link.request(p.info())
            details = p.parse_info(info.body) if info.ok else None
            log.info("glasses %s: %s, pairing %.2f s, packet %d bytes, panel %s", arm.side, identity, paired,
                     link.packet_size, "on" if details and details["powered"] else "off")  # fmt: skip
            await self._configure(arm, link)
            arm.link = link
            arm.last_scene = None  # a new connection gets the whole scene again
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
        # The newest scene only: scenes handed over while the last one was in flight are skipped.
        scene, gen = list(self._scene), self._gen
        message = p.compile_update(arm.last_scene, scene, link.revision, self.draw_mode)
        if not message:
            self._acknowledged(arm, gen)
            return
        arm.last_send_at = time.monotonic()
        arm.last_scene = None  # unknown until acknowledged
        try:
            status = await link.send_message(message)
        except TimeoutError:
            # Resend once; from revision 41 the glasses answer a repeat without running it twice.
            status = await link.send_message(message, once=(link.revision or 0) >= p.REV_ONCE)
        if status in (p.OK, p.PANEL_OFF):  # panel off: every record ran, the frame holds the scene
            arm.last_scene = scene
            arm.refused = 0
            self._acknowledged(arm, gen)
        if self._gen != gen:
            arm.wake.set()  # a newer scene arrived meanwhile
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
            arm.refused += 1
            if arm.refused <= MAX_RETRIES:
                # last_scene is None, so the retry sends the whole scene again.
                asyncio.get_running_loop().call_later(RETRY_DELAY, arm.wake.set)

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
        direction = nav_for(side, code)
        if direction is not None:
            self._emit(direction)

    def _emit(self, direction: str) -> None:
        if self._handler is None:
            return
        try:
            self._handler(direction)
        except Exception:
            log.exception("glasses: tap handler failed")
