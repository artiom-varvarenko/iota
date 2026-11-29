"""Encoding and decoding for the private protocol of Glassly's G1 custom firmware ("G1CFW").

Pure: no I/O, no clock. The protocol facts come from the documentation of the Glassly G1 custom firmware
project, https://github.com/tetramo-labs/glassly-g1-cfw (read for facts; this is our own implementation).

In short: every request is one write of at most 255 bytes, `F0 <sub> <payload>`, answered by one
notification `F0 <sub> <status> <body>`. Larger work goes through STREAM: a message of records
`[sub][len:u16][payload]`, split into packets `F0 10 <seq> <flags> <data>`; the first packet's data starts
with the message length and its CRC-16/CCITT-FALSE, and only the last packet is answered.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

SID = 0xF0

# Sub-commands.
PING = 0x00
BLIT = 0x01
FILL = 0x02
FLUSH = 0x03
INFO = 0x04
PANEL = 0x05
TEXT = 0x06
SHAPES = 0x0D
STREAM = 0x10
STATS = 0x11
VIEW = 0x14
OBJ_HIDE = 0x22
INPUT_CONTROL = 0x30
INPUT_STATE = 0x31
INPUT_EVENT = 0x32
IMU_CONTROL = 0x33
IMU_SAMPLE = 0x34
UNSOLICITED = frozenset({INPUT_EVENT, IMU_SAMPLE})  # never a reply to a request

# Status codes.
OK = 0x00
BAD_LENGTH = 0x01
UNKNOWN_SUB = 0x02
BAD_RECT = 0x03
PANEL_OFF = 0x04
BAD_SEQUENCE = 0x05
BAD_CRC = 0x06
TOO_BIG = 0x07
BAD_RECORD = 0x08
BAD_RLE = 0x09
BAD_FONT = 0x0A
NO_MEMORY = 0x0B
NO_ASSET = 0x0C
BAD_ASSET = 0x0D
NO_OBJECT = 0x0E
STATUS_NAMES = {
    OK: "ok", BAD_LENGTH: "bad length", UNKNOWN_SUB: "unknown sub-command", BAD_RECT: "bad rectangle",
    PANEL_OFF: "panel off", BAD_SEQUENCE: "bad sequence", BAD_CRC: "bad CRC", TOO_BIG: "too big",
    BAD_RECORD: "bad record", BAD_RLE: "bad RLE", BAD_FONT: "bad font", NO_MEMORY: "no memory",
    NO_ASSET: "no asset", BAD_ASSET: "bad asset", NO_OBJECT: "no object",
}  # fmt: skip

# PANEL modes.
PANEL_SUSPEND = 0
PANEL_RESUME = 1
PANEL_FORCE_ON = 2  # the panel's own on callback: ignores the wear and dock rule
PANEL_FORCE_OFF = 3

# INPUT_CONTROL flags.
IN_REPORT_GESTURES = 0x01
IN_KEEP_GESTURES = 0x02  # keep taps from the stock handler (no dashboard, no mic)
IN_REPORT_EVENTS = 0x04
IN_KEEP_EVENTS = 0x08
IN_HOST_PANEL = 0x10  # the host owns panel power; the wear rule stands down

# Gesture codes (INPUT_EVENT class 0) and the stock events we care about (class 1).
GESTURE_NAMES = {1: "single", 2: "double", 3: "triple", 4: "long start", 5: "long end", 6: "long timeout"}
EVENT_NAMES = {
    2: "head up", 3: "head down", 6: "worn", 7: "taken off", 8: "in open case", 9: "charging",
    0x0A: "battery", 0x0B: "case closed", 0x0E: "case charging", 0x0F: "case battery", 0x11: "bind done",
}  # fmt: skip
EVENT_WORN = 6
CLASS_GESTURE = 0
CLASS_EVENT = 1

# The revision each feature first appears in.
REV_SHAPES = 38  # 20-byte SHAPES records
REV_GESTURES = 21
REV_EVENTS = 22
REV_IMU_STREAM = 23
REV_ONCE = 41

CANVAS_W = 640
CANVAS_H = 200  # the window the direct draws use
MAX_PACKET = 255  # bytes in one write; the receive buffer holds 256
MAX_MESSAGE = 4096
MAX_TEXT = 240
FONT_CELL = 26  # rows of one glyph cell of font 0
LINE_PITCH = 27

SHAPE_RECT = 2  # stroked rounded rectangle
SHAPE_RECT_FILL = 3

STREAM_FIRST = 0x01
STREAM_LAST = 0x02
STREAM_ONCE = 0x04  # on the last packet: a repeat of the message that ran last is acknowledged, not re-run


class ProtocolError(ValueError):
    pass


# ---------------------------------------------------------------- requests


def request(sub: int, payload: bytes = b"") -> bytes:
    packet = bytes([SID, sub & 0xFF]) + payload
    if len(packet) > MAX_PACKET:
        raise ProtocolError(f"request of {len(packet)} bytes is over {MAX_PACKET}")
    return packet


def rect(x: int, y: int, w: int, h: int) -> bytes:
    if x % 2 or w % 2 or w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > CANVAS_W or y + h > CANVAS_H:
        raise ProtocolError(f"bad rectangle {x},{y},{w},{h}")
    return struct.pack("<HHHH", x, y, w, h)


def ping() -> bytes:
    return request(PING)


def info() -> bytes:
    return request(INFO)


def panel(mode: int) -> bytes:
    return request(PANEL, bytes([mode]))


def fill_payload(x: int, y: int, w: int, h: int, level: int, push: bool = False) -> bytes:
    return bytes([0x02 if push else 0x00]) + rect(x, y, w, h) + bytes([level & 0x0F])


def fill(x: int, y: int, w: int, h: int, level: int, push: bool = False) -> bytes:
    return request(FILL, fill_payload(x, y, w, h, level, push))


def flush_payload(x: int = 0, y: int = 0, w: int = CANVAS_W, h: int = CANVAS_H) -> bytes:
    return rect(x, y, w, h)


def flush(x: int = 0, y: int = 0, w: int = CANVAS_W, h: int = CANVAS_H) -> bytes:
    return request(FLUSH, flush_payload(x, y, w, h))


def text_payload(
    x0: int, y0: int, x1: int, y1: int, data: bytes, lines: int = 1, font: int = 0, flags: int = 0
) -> bytes:
    if x0 % 2 or x1 % 2 or x1 <= x0 or y1 <= y0:
        raise ProtocolError("text box needs even x0 < x1 and y0 < y1")
    if not 1 <= len(data) <= MAX_TEXT:
        raise ProtocolError(f"text must be 1 to {MAX_TEXT} bytes")
    return bytes([font, flags]) + struct.pack("<HHHH", x0, y0, x1, y1) + bytes([lines & 0xFF]) + data


def text(x0: int, y0: int, x1: int, y1: int, data: bytes, lines: int = 1, flags: int = 0) -> bytes:
    return request(TEXT, text_payload(x0, y0, x1, y1, data, lines, 0, flags))


def shape_record(kind: int, color: int, width: int, *params: int) -> bytes:
    """One 20-byte SHAPES record: [type][flags][color][width][p0..p7 as int16 LE], unused parameters zero."""
    if len(params) > 8:
        raise ProtocolError("a shape has at most 8 parameters")
    values = [max(-1024, min(1024, int(p))) for p in params] + [0] * (8 - len(params))
    return bytes([kind & 0xFF, 0, color & 0x0F, width & 0xFF]) + struct.pack("<8h", *values)


def shapes_payload(records: Sequence[bytes], push: bool = False) -> bytes:
    if not 1 <= len(records) <= 255:
        raise ProtocolError("SHAPES takes 1 to 255 records")
    return bytes([0x02 if push else 0x00, len(records)]) + b"".join(records)


def shapes(records: Sequence[bytes], push: bool = False) -> bytes:
    return request(SHAPES, shapes_payload(records, push))


def input_control(flags: int, wear: tuple[int, int] | None = None) -> bytes:
    payload = bytes([flags & 0xFF])
    if wear is not None:
        on, off = wear
        if not 0 <= off < on <= 255:
            raise ProtocolError("wear_on must be above wear_off")
        payload += bytes([on, off])
    return request(INPUT_CONTROL, payload)


def imu_control(period_ms: int, count: int) -> bytes:
    """Stream `count` attitude samples every `period_ms` (10-250); 0xFFFF = until stopped, 0 = stop."""
    period = max(10, min(250, int(period_ms)))
    return request(IMU_CONTROL, bytes([period]) + struct.pack("<H", max(0, min(0xFFFF, int(count)))))


def obj_hide(push: bool = True) -> bytes:
    return request(OBJ_HIDE, bytes([0x02 if push else 0x00]))


# ---------------------------------------------------------------- stream


def record(sub: int, payload: bytes) -> bytes:
    return bytes([sub & 0xFF]) + struct.pack("<H", len(payload)) + payload


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: polynomial 0x1021, initial 0xFFFF, no reflection, no final xor."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def stream_packets(
    message: bytes, seq: int, packet_size: int = MAX_PACKET, once: bool = False
) -> list[bytes]:
    """Split one message into STREAM packets of at most `packet_size` bytes, numbered from `seq`."""
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise ProtocolError(f"a stream message is 1 to {MAX_MESSAGE} bytes")
    size = min(int(packet_size), MAX_PACKET)
    if size < 9:
        raise ProtocolError("packet size must leave room for the stream header")
    body = struct.pack("<HH", len(message), crc16(message)) + message
    room = size - 4
    chunks = [body[i : i + room] for i in range(0, len(body), room)]
    packets = []
    for i, chunk in enumerate(chunks):
        flags = (STREAM_FIRST if i == 0 else 0) | (STREAM_LAST if i == len(chunks) - 1 else 0)
        if once and i == len(chunks) - 1:
            flags |= STREAM_ONCE
        packets.append(bytes([SID, STREAM, (seq + i) & 0xFF, flags]) + chunk)
    return packets


# ---------------------------------------------------------------- replies


@dataclass(frozen=True)
class Reply:
    sub: int
    status: int
    body: bytes

    @property
    def ok(self) -> bool:
        return self.status == OK


@dataclass(frozen=True)
class Identity:
    revision: int
    base: tuple[int, int, int]

    def __str__(self) -> str:
        return f"G1CFW/{self.revision} on {'.'.join(map(str, self.base))}"


@dataclass(frozen=True)
class InputEvent:
    kind: int  # CLASS_GESTURE or CLASS_EVENT
    code: int
    count: int

    @property
    def name(self) -> str:
        names = GESTURE_NAMES if self.kind == CLASS_GESTURE else EVENT_NAMES
        return names.get(self.code, f"code {self.code}")


@dataclass(frozen=True)
class ImuSample:
    seq: int
    words: tuple[float, float, float]  # degrees: roll-like, drifting yaw, pitch (as documented)


def status_name(status: int) -> str:
    return STATUS_NAMES.get(status, f"status {status:#04x}")


def parse_reply(data: bytes | bytearray) -> Reply | None:
    """`F0 <sub> <status> <body>`; None for anything else."""
    data = bytes(data)
    if len(data) < 3 or data[0] != SID:
        return None
    return Reply(data[1], data[2], data[3:])


def parse_ping(body: bytes) -> Identity | None:
    marker, sep, version = bytes(body).partition(b"\x00")
    if not sep or len(version) < 3 or not marker.startswith(b"G1CFW/"):
        return None
    digits = marker[6:]
    if not digits.isdigit():
        return None
    return Identity(int(digits), (version[0], version[1], version[2]))


def parse_info(body: bytes) -> dict | None:
    if len(body) < 12:
        return None
    powered, max_packet, col, row, frame, w4, height = struct.unpack_from("<BBhhIBB", body, 0)
    out = {"powered": bool(powered), "max_packet": max_packet, "col_offset": col, "row_offset": row,
           "frame_ptr": frame, "width": w4 * 4, "height": height}  # fmt: skip
    if len(body) >= 14:
        out["canvas_height"] = struct.unpack_from("<H", body, 12)[0]
    return out


def parse_panel(body: bytes) -> dict | None:
    if len(body) < 2:
        return None
    return {"power_state": body[0], "powered": bool(body[1])}


def parse_stream_ack(reply: Reply) -> tuple[int, int, int] | None:
    """(status, seq, records done) of a STREAM reply."""
    if reply.sub != STREAM or len(reply.body) < 2:
        return None
    return reply.status, reply.body[0], reply.body[1]


def parse_input_event(data: bytes | bytearray) -> InputEvent | None:
    data = bytes(data)
    if len(data) < 7 or data[0] != SID or data[1] != INPUT_EVENT:
        return None
    return InputEvent(data[3], data[4], struct.unpack_from("<H", data, 5)[0])


def parse_imu_sample(data: bytes | bytearray) -> ImuSample | None:
    data = bytes(data)
    if len(data) < 17 or data[0] != SID or data[1] != IMU_SAMPLE:
        return None
    seq, a, b, c = struct.unpack_from("<Hiii", data, 3)
    return ImuSample(seq, (a / 100, b / 100, c / 100))


# ---------------------------------------------------------------- scenes

_TRANSLIT = {
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
    "…": "...", " ": " ", "ä": "a", "ö": "o", "ü": "u", "ß": "ss",
    "é": "e", "è": "e", "à": "a", "ç": "c",
}  # fmt: skip


def ascii_text(value: object) -> str:
    """Printable ASCII and newlines only: common look-alikes are mapped, anything else becomes '?'."""
    out = []
    for ch in str(value):
        if ch == "\n" or " " <= ch <= "~":
            out.append(ch)
        elif ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ch in "\t\r":
            out.append(" ")
        elif ord(ch) >= 0x80:
            out.append("?")
    return "".join(out)


def _num(item: dict, key: str, default: int = 0) -> int:
    value = item.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    try:
        return int(round(value))
    except (OverflowError, ValueError):
        return default


def _even_box(item: dict) -> tuple[int, int, int, int] | None:
    """The item's box clamped to the window, with even x and width; None when nothing is left."""
    x, y, w, h = _num(item, "x"), _num(item, "y"), _num(item, "w"), _num(item, "h")
    x0, y0 = max(0, min(x, CANVAS_W)), max(0, min(y, CANVAS_H))
    x1, y1 = max(0, min(x + w, CANVAS_W)), max(0, min(y + h, CANVAS_H))
    x0 -= x0 % 2
    x1 += x1 % 2
    x1 = min(x1, CANVAS_W)
    if x1 - x0 < 2 or y1 - y0 < 1:
        return None
    return x0, y0, x1 - x0, y1 - y0


def _text_record(item: dict) -> bytes | None:
    box = _even_box(item)
    if box is None:
        return None
    x, y, w, h = box
    y = min(y, CANVAS_H - FONT_CELL)  # the first line must fit the window
    fit = (CANVAS_H - FONT_CELL - y) // LINE_PITCH + 1
    lines = max(1, min(_num(item, "lines", 1), fit, max(1, (h + 1) // LINE_PITCH), 255))
    data = ascii_text(item.get("text", "")).encode("ascii")[:MAX_TEXT]
    if not data.strip():
        return None
    y1 = min(y + lines * LINE_PITCH, CANVAS_H - 1)
    return record(TEXT, text_payload(x, y, x + w, y1, data, lines))


def _rect_records(item: dict, revision: int | None) -> list[bytes]:
    box = _even_box(item)
    if box is None:
        return []
    x, y, w, h = box
    stroke = max(1, min(_num(item, "stroke", 1), 16))
    color = max(0, min(_num(item, "level", 15), 15))
    if revision is None or revision >= REV_SHAPES:
        radius = max(0, min(_num(item, "r", 0), min(w, h) // 2))
        return [record(SHAPES, shapes_payload([shape_record(SHAPE_RECT, color, stroke, x, y, w, h, radius)]))]
    # Older builds have no 20-byte shapes: four filled bars make a square outline instead.
    side = min(stroke + stroke % 2, w)
    top = min(stroke, h)
    bars = [(x, y, w, top), (x, y + h - top, w, top), (x, y, side, h), (x + w - side, y, side, h)]
    return [record(FILL, fill_payload(bx, by, bw, bh, color)) for bx, by, bw, bh in bars if bw > 0 and bh > 0]


def _fill_record(item: dict) -> bytes | None:
    box = _even_box(item)
    if box is None:
        return None
    level = max(0, min(_num(item, "level", 15), 15))
    return record(FILL, fill_payload(*box, level))


def compile_records(item: object, revision: int | None = None) -> list[bytes]:
    """The stream records for one draw-list item; [] for anything malformed."""
    if not isinstance(item, dict):
        return []
    kind = item.get("t")
    if kind == "text":
        rec = _text_record(item)
        return [rec] if rec else []
    if kind == "rect":
        return _rect_records(item, revision)
    if kind == "fill":
        rec = _fill_record(item)
        return [rec] if rec else []
    return []


def compile_scene(scene: Iterable[object], revision: int | None = None) -> bytes:
    """One stream message for a draw list: clear the frame without pushing, draw every item in order, then
    one flush of the whole frame. Items that would not fit the 4096-byte message are left out."""
    return _compile_box(list(scene or []), (0, 0, CANVAS_W, CANVAS_H), revision)


def _compile_box(scene: list[object], box: Box, revision: int | None, flush: bool = True) -> bytes:
    """Clear `box`, draw every item that touches it (in order), flush the box."""
    x0, y0, x1, y1 = box
    out = bytearray(record(FILL, fill_payload(x0, y0, x1 - x0, y1 - y0, 0)))
    end = record(FLUSH, flush_payload(x0, y0, x1 - x0, y1 - y0)) if flush else b""
    for item in scene:
        ib = item_box(item)
        if ib is None or not _touch(ib, box):
            continue
        for rec in compile_records(item, revision):
            if len(out) + len(rec) + len(end) > MAX_MESSAGE:
                break
            out += rec
    out += end
    return bytes(out)


# ---------------------------------------------------------------- partial redraw

Box = tuple[int, int, int, int]  # x0, y0, x1, y1 (exclusive), x even
PAD = 2  # pixels round a changed item: anti-aliased edges and stroke rounding
FULL_RATIO = 0.6  # above this share of the canvas a full redraw is simpler and no slower


def item_box(item: object) -> Box | None:
    """The pixels an item can touch, as an even-aligned box padded by PAD; None for malformed items."""
    if not isinstance(item, dict) or item.get("t") not in ("text", "rect", "fill"):
        return None
    box = _even_box(item)
    if box is None:
        return None
    x, y, w, h = box
    if item["t"] == "text":
        y = min(y, CANVAS_H - FONT_CELL)
        h = max(h, FONT_CELL)
    x0, y0 = max(0, x - PAD), max(0, y - PAD)
    x1, y1 = min(CANVAS_W, x + w + PAD), min(CANVAS_H, y + h + PAD)
    return x0 - x0 % 2, y0, min(CANVAS_W, x1 + x1 % 2), y1


def _touch(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _union(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _area(b: Box) -> int:
    return (b[2] - b[0]) * (b[3] - b[1])


def _key(item: object) -> object:
    if isinstance(item, dict):
        return tuple(sorted((str(k), repr(v)) for k, v in item.items()))
    return repr(item)


def _merge(boxes: list[Box]) -> list[Box]:
    boxes = list(boxes)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if _touch(boxes[i], boxes[j]):
                    boxes[i] = _union(boxes[i], boxes.pop(j))
                    merged = True
                    break
            if merged:
                break
    return sorted(boxes)


def dirty_boxes(old: Sequence[object], new: Sequence[object]) -> list[Box]:
    """The boxes that must be redrawn to turn `old` into `new`: every item that was removed or added, grown
    until no unchanged item crosses a box edge (so redrawing whole items in order is exact), merged."""
    count: dict[object, int] = {}
    for item in old:
        count[_key(item)] = count.get(_key(item), 0) + 1
    changed: list[Box] = []
    for item in new:
        k = _key(item)
        if count.get(k, 0) > 0:
            count[k] -= 1
        elif (b := item_box(item)) is not None:
            changed.append(b)
    left = {k for k, n in count.items() if n > 0}
    changed += [b for item in old if _key(item) in left and (b := item_box(item)) is not None]
    boxes = _merge(changed)
    others = [b for item in list(old) + list(new) if (b := item_box(item)) is not None]
    grown = True
    while grown:
        grown = False
        for i, box in enumerate(boxes):
            for ob in others:
                if _touch(ob, box) and _union(ob, box) != box:
                    boxes[i] = _union(ob, box)
                    grown = True
        boxes = _merge(boxes)
    return boxes


def _outlines_alone(changed: list[dict], new: list[object]) -> bool:
    """True when an outline that moved to another place (the focus going to the next suggestion row) can be
    erased and drawn without a clear: nothing that stays crosses any changed outline, except text lying
    wholly inside it (a label in its box, as when the outline stays in place)."""
    keys = {_key(i) for i in changed}
    for rect in changed:
        outer, padded = _even_box(rect), item_box(rect)
        if outer is None or padded is None:
            return False
        ox, oy, ow, oh = outer
        for item in new:
            if _key(item) in keys or item_box(item) is None:
                continue
            x, y, w, h = _even_box(item)  # type: ignore[arg-type, misc]  # not None: item_box was not
            if not _touch((x, y, x + w, y + h), padded):
                continue
            if item.get("t") != "text":  # type: ignore[union-attr]
                return False
            if not (ox <= x and oy <= y and x + w <= ox + ow and y + h <= oy + oh):
                return False
    return True


def _outline_update(old: list[object], new: list[object], revision: int | None) -> bytes | None:
    """When only rounded outlines changed at the same places (a focus move): erase each old outline by
    drawing it in black, draw the new one, flush their boxes. No clear, so the text inside is not redrawn.
    None when anything else changed."""
    count: dict[object, int] = {}
    for item in old:
        count[_key(item)] = count.get(_key(item), 0) + 1
    added = []
    for item in new:
        k = _key(item)
        if count.get(k, 0) > 0:
            count[k] -= 1
        else:
            added.append(item)
    removed = []
    for item in old:
        k = _key(item)
        if count.get(k, 0) > 0:
            count[k] -= 1
            removed.append(item)
    if not added and not removed:
        return b""
    if revision is not None and revision < REV_SHAPES:
        return None
    if any(not isinstance(i, dict) or i.get("t") != "rect" for i in added + removed):
        return None
    geometry = {tuple(i.get(k) for k in "xywh") for i in removed}
    if {tuple(i.get(k) for k in "xywh") for i in added} != geometry and not _outlines_alone(
        added + removed, new
    ):
        return None
    out = bytearray()
    for item in removed:
        out += b"".join(_rect_records({**item, "level": 0}, revision))
    for item in added:
        out += b"".join(_rect_records(item, revision))
    boxes = _merge([b for i in added + removed if (b := item_box(i)) is not None])
    for x0, y0, x1, y1 in boxes:
        out += record(FLUSH, flush_payload(x0, y0, x1 - x0, y1 - y0))
    return bytes(out)


def compile_update(
    old: Sequence[object] | None, new: Sequence[object], revision: int | None = None, mode: str = "boxes"
) -> bytes:
    """The smallest stream message that turns the frame showing `old` into `new`; b"" when nothing changed.

    mode "boxes": clear, redraw and flush each changed box; "union": one box round all of them; "full":
    always the whole frame. A first scene (`old` None) or a change over FULL_RATIO of the canvas is full."""
    new = list(new or [])
    if old is None or mode == "full":
        return compile_scene(new, revision)
    if mode == "outline" and (quick := _outline_update(list(old), new, revision)) is not None:
        return quick
    boxes = dirty_boxes(list(old), new)
    if not boxes:
        return b""
    if mode == "union":
        u = boxes[0]
        for b in boxes[1:]:
            u = _union(u, b)
        boxes = [u]
    if sum(_area(b) for b in boxes) > FULL_RATIO * CANVAS_W * CANVAS_H:
        return compile_scene(new, revision)
    message = b"".join(_compile_box(new, b, revision) for b in boxes)
    return message if len(message) <= MAX_MESSAGE else compile_scene(new, revision)
