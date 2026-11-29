"""The Glassly firmware encoder and parsers, against bytes worked out by hand from the protocol notes."""

from __future__ import annotations

import struct

import pytest

from oneletter.glasses import cfwproto as p


def h(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", ""))


def test_ping_and_info() -> None:
    assert p.ping() == h("f0 00")
    assert p.info() == h("f0 04")


def test_text() -> None:
    # font 0, flags 0, x0 16, y0 2, x1 620, y1 29, one line, "Hi"
    assert p.text(16, 2, 620, 29, b"Hi") == h("f0 06 00 00 1000 0200 6c02 1d00 01 4869")


def test_fill_and_flush() -> None:
    assert p.fill(0, 0, 640, 200, 0, push=True) == h("f0 02 02 0000 0000 8002 c800 00")
    assert p.fill(8, 4, 2, 10, 0x1F) == h("f0 02 00 0800 0400 0200 0a00 0f")
    assert p.flush() == h("f0 03 0000 0000 8002 c800")


def test_shapes_record() -> None:
    rec = p.shape_record(p.SHAPE_RECT, 15, 3, 8, 62, 56, 36, 8)
    assert rec == h("02 00 0f 03 0800 3e00 3800 2400 0800 0000 0000 0000")
    assert len(rec) == 20
    assert p.shapes([rec]) == h("f0 0d 00 01") + rec
    assert p.shape_record(p.SHAPE_RECT_FILL, 4, 0, -2000)[4:6] == struct.pack("<h", -1024)


def test_control_commands() -> None:
    assert p.input_control(0x03) == h("f0 30 03")
    assert p.input_control(0x01, (56, 53)) == h("f0 30 01 38 35")
    assert p.imu_control(50, 0xFFFF) == h("f0 33 32 ffff")
    assert p.imu_control(5, 0) == h("f0 33 0a 0000")
    assert p.panel(p.PANEL_FORCE_ON) == h("f0 05 02")
    assert p.obj_hide() == h("f0 22 02")


def test_bad_rect_is_refused() -> None:
    for args in ((1, 0, 2, 2), (0, 0, 3, 2), (0, 0, 642, 2), (0, 199, 2, 2), (0, 0, 0, 1)):
        with pytest.raises(p.ProtocolError):
            p.rect(*args)


def test_crc_check_value() -> None:
    assert p.crc16(b"123456789") == 0x29B1  # the published check value of CRC-16/CCITT-FALSE
    assert p.crc16(b"") == 0xFFFF


def test_record() -> None:
    assert p.record(p.FLUSH, p.flush_payload()) == h("03 0800 0000 0000 8002 c800")


def test_stream_single_packet() -> None:
    packets = p.stream_packets(b"123456789", 5)
    assert packets == [h("f0 10 05 03 0900 b129") + b"123456789"]


def test_stream_once_flag_on_last_packet() -> None:
    assert p.stream_packets(b"123456789", 0, once=True)[0][3] == 0x07


def test_stream_split_small_packets_and_wrap() -> None:
    packets = p.stream_packets(b"123456789", 254, packet_size=9)
    assert packets == [
        h("f0 10 fe 01 0900 b129") + b"1",
        h("f0 10 ff 00") + b"23456",
        h("f0 10 00 02") + b"789",
    ]
    assert all(len(x) <= 9 for x in packets)


def test_stream_never_above_255() -> None:
    message = bytes(range(256)) * 4
    packets = p.stream_packets(message, 0, packet_size=500)
    assert max(len(x) for x in packets) == 255
    joined = b"".join(x[4:] for x in packets)
    assert joined[4:] == message
    assert struct.unpack_from("<HH", joined) == (len(message), p.crc16(message))


def test_stream_limits() -> None:
    with pytest.raises(p.ProtocolError):
        p.stream_packets(b"", 0)
    with pytest.raises(p.ProtocolError):
        p.stream_packets(b"x" * 4097, 0)
    with pytest.raises(p.ProtocolError):
        p.stream_packets(b"x", 0, packet_size=8)


def test_parse_reply_and_ping() -> None:
    reply = p.parse_reply(h("f0 00 00") + b"G1CFW/54\x00" + h("01 06 03"))
    assert reply is not None and reply.ok and reply.sub == p.PING
    identity = p.parse_ping(reply.body)
    assert identity is not None and identity.revision == 54 and identity.base == (1, 6, 3)
    assert str(identity) == "G1CFW/54 on 1.6.3"
    assert p.parse_ping(b"#t reply") is None
    assert p.parse_ping(b"G1CFW/x\x00\x01\x02\x03") is None
    assert p.parse_reply(h("f0 ff")) is None
    assert p.parse_reply(h("f5 11 00")) is None


def test_parse_info_and_panel() -> None:
    body = struct.pack("<BBhhIBBH", 1, 255, 0, 210, 0x20017D30, 160, 200, 380)
    info = p.parse_info(body)
    assert info == {"powered": True, "max_packet": 255, "col_offset": 0, "row_offset": 210,
                    "frame_ptr": 0x20017D30, "width": 640, "height": 200, "canvas_height": 380}  # fmt: skip
    assert p.parse_info(body[:12])["width"] == 640
    assert p.parse_info(b"\x01") is None
    assert p.parse_panel(h("00 01")) == {"power_state": 0, "powered": True}


def test_parse_stream_ack() -> None:
    reply = p.parse_reply(h("f0 10 04 07 05"))
    assert p.parse_stream_ack(reply) == (p.PANEL_OFF, 7, 5)
    assert p.parse_stream_ack(p.parse_reply(h("f0 00 00"))) is None


def test_parse_input_event() -> None:
    event = p.parse_input_event(h("f0 32 00 00 01 0500"))
    assert event == p.InputEvent(p.CLASS_GESTURE, 1, 5)
    assert event.name == "single"
    worn = p.parse_input_event(h("f0 32 00 01 06 0100"))
    assert worn.kind == p.CLASS_EVENT and worn.name == "worn"
    assert p.parse_input_event(h("f0 32 00 00")) is None


def test_parse_imu_sample() -> None:
    data = h("f0 34 00") + struct.pack("<Hiii", 9, 9300, -1250, 3800)
    sample = p.parse_imu_sample(data)
    assert sample == p.ImuSample(9, (93.0, -12.5, 38.0))
    assert p.parse_imu_sample(data[:10]) is None


def test_ascii_text() -> None:
    assert p.ascii_text("I’m “fine” — café … 你") == 'I\'m "fine" - cafe ... ?'
    assert p.ascii_text("a\tb\x07c\nd") == "a bc\nd"


# ---------------------------------------------------------------- compile_scene


def records(message: bytes) -> list[tuple[int, bytes]]:
    out, i = [], 0
    while i < len(message):
        sub, n = message[i], struct.unpack_from("<H", message, i + 1)[0]
        out.append((sub, message[i + 3 : i + 3 + n]))
        i += 3 + n
    assert i == len(message)
    return out


def test_compile_empty_scene_clears_and_flushes() -> None:
    recs = records(p.compile_scene([]))
    assert recs == [(p.FILL, h("00 0000 0000 8002 c800 00")), (p.FLUSH, h("0000 0000 8002 c800"))]


def test_compile_scene_order_and_kinds() -> None:
    scene = [
        {"t": "fill", "x": 0, "y": 3, "w": 4, "h": 50, "level": 8},
        {"t": "text", "x": 16, "y": 2, "w": 616, "h": 54, "text": "Hello", "lines": 2},
        {"t": "rect", "x": 8, "y": 62, "w": 56, "h": 36, "r": 8, "stroke": 3},
    ]
    recs = records(p.compile_scene(scene))
    assert [r[0] for r in recs] == [p.FILL, p.FILL, p.TEXT, p.SHAPES, p.FLUSH]
    assert recs[2][1] == h("00 00 1000 0200 7802 3800 02") + b"Hello"
    assert recs[3][1] == h("00 01") + p.shape_record(p.SHAPE_RECT, 15, 3, 8, 62, 56, 36, 8)


def test_compile_scene_before_shapes_draws_outline_with_fills() -> None:
    scene = [{"t": "rect", "x": 8, "y": 62, "w": 56, "h": 36, "r": 8, "stroke": 3}]
    recs = records(p.compile_scene(scene, revision=37))
    assert [r[0] for r in recs] == [p.FILL] + [p.FILL] * 4 + [p.FLUSH]
    assert p.SHAPES not in [r[0] for r in records(p.compile_scene(scene, revision=37))]
    assert p.SHAPES in [r[0] for r in records(p.compile_scene(scene, revision=38))]


def test_compile_scene_clamps_to_firmware_rules() -> None:
    scene = [
        {"t": "text", "x": 15, "y": 190, "w": 9999, "h": 300, "text": "x" * 500, "lines": 9},
        {"t": "rect", "x": 631, "y": -5, "w": 33, "h": 400, "r": 99, "stroke": 2},
        {"t": "fill", "x": 3, "y": 10, "w": 5, "h": 5, "level": 99},
        {"t": "text", "x": 0, "y": 0, "w": 100, "h": 27, "text": "", "lines": 1},
        {"t": "bogus"},
        "not a dict",
        {"t": "text", "x": "a", "y": None, "w": 100, "h": 27, "text": "ok"},
    ]
    recs = records(p.compile_scene(scene))
    text_payload = recs[1][1]
    font, flags, x0, y0, x1, y1, lines = struct.unpack_from("<BBHHHHB", text_payload)
    assert (x0 % 2, x1 % 2) == (0, 0) and x1 <= 640
    assert y0 + p.FONT_CELL <= 200 and y1 <= 199 and lines == 1
    assert len(text_payload) - 11 == 240
    assert recs[2][1][:2] == h("00 01")
    shape = recs[2][1][2:]
    x, y, w, hh, r = struct.unpack_from("<5h", shape, 4)
    assert x % 2 == 0 and w % 2 == 0 and x + w <= 640 and y >= 0 and y + hh <= 200 and r <= min(w, hh) // 2
    fill = recs[3][1]
    fx, fy, fw, fh = struct.unpack_from("<HHHH", fill, 1)
    assert fx % 2 == 0 and fw % 2 == 0 and fill[-1] == 15
    kinds = [r[0] for r in recs]
    assert kinds == [p.FILL, p.TEXT, p.SHAPES, p.FILL, p.TEXT, p.FLUSH]


def test_compile_scene_stays_within_one_message() -> None:
    item = {"t": "text", "x": 0, "y": 0, "w": 640, "h": 27, "text": "y" * 240, "lines": 1}
    message = p.compile_scene([item] * 40)
    assert len(message) <= p.MAX_MESSAGE
    assert records(message)[-1][0] == p.FLUSH


# ---------------------------------------------------------------- the driver's link, with a fake client


class FakeChar:
    properties = ["write", "write-without-response"]
    max_write_without_response_size = 100


class FakeServices:
    def get_characteristic(self, uuid: str) -> FakeChar:
        return FakeChar()


class FakeClient:
    """Answers like an arm on G1CFW/54: PING with its identity, every stream message with `status`."""

    def __init__(self, status: int = p.OK) -> None:
        self.services = FakeServices()
        self.status = status
        self.written: list[tuple[bytes, bool]] = []
        self.notify = None

    async def start_notify(self, _uuid: str, callback) -> None:  # noqa: ANN001
        self.notify = callback

    async def write_gatt_char(self, _char: FakeChar, data: bytes, response: bool) -> None:
        self.written.append((bytes(data), response))
        if data[1] == p.PING:
            self.notify(None, bytearray(h("f0 00 00") + b"G1CFW/54\x00" + h("01 06 03")))
        elif data[1] == p.STREAM and data[3] & p.STREAM_LAST:
            self.notify(None, bytearray(h("f0 01 00")))  # an unrelated reply is skipped
            self.notify(None, bytearray(bytes([0xF0, 0x10, self.status, data[2], 3])))


async def test_link_ping_and_stream() -> None:
    from oneletter.glasses.g1cfw import CfwLink

    events: list[tuple[str, bytes]] = []
    client = FakeClient(status=p.PANEL_OFF)
    link = CfwLink(client, "R", lambda side, data: events.append((side, data)))
    await link.open()
    identity = await link.ping()
    assert identity.revision == 54 and client.written[0] == (h("f0 00"), True)
    message = p.compile_scene([{"t": "text", "x": 0, "y": 0, "w": 600, "h": 27, "text": "x" * 200}])
    assert await link.send_message(message) == p.PANEL_OFF
    stream = [d for d, resp in client.written if d[1] == p.STREAM]
    assert len(stream) == 3 and all(len(d) <= 100 for (d,) in [(x,) for x in stream])
    assert all(not resp for d, resp in client.written if d[1] == p.STREAM)
    client.notify(None, bytearray(h("f0 32 00 00 01 0100")))
    assert events and events[0][0] == "R"


def test_gesture_table() -> None:
    from oneletter.glasses.g1cfw import G1Cfw

    glasses = G1Cfw()
    got: list[str] = []
    glasses.on_tap(got.append)
    for side, code in (("R", 1), ("L", 1), ("L", 2), ("R", 2), ("L", 3), ("R", 3), ("R", 4)):
        glasses._on_unsolicited(side, bytes([0xF0, 0x32, 0, 0, code, 1, 0]))
    # Round 2 mapping: right single speaks, left single steps on, double backs, triple goes down a row.
    assert got == ["ok", "right", "back", "back", "down", "down"]


def test_gesture_table_matches_the_mapping() -> None:
    from oneletter.glasses.g1cfw import GESTURE_TABLE, nav_for

    assert [nav for _what, nav, _why in GESTURE_TABLE] == [nav_for("R", 1), nav_for("L", 1), nav_for("L", 2),
                                                           nav_for("R", 3)]  # fmt: skip
    assert nav_for("L", 4) is None


def test_make_glasses_takes_the_whole_config() -> None:
    from oneletter.config import from_dict
    from oneletter.glasses import make_glasses
    from oneletter.glasses.g1cfw import G1Cfw

    g = make_glasses(from_dict({"glasses": {"driver": "g1cfw", "channel": "47"}}))
    assert isinstance(g, G1Cfw) and g.channel == "47" and g.last_ms is None


# ---------------------------------------------------------------- partial redraw

BOXES = [
    {"t": "fill", "x": 0, "y": 3, "w": 4, "h": 23, "level": 8},
    {"t": "text", "x": 16, "y": 2, "w": 616, "h": 27, "text": "Tea or coffee?", "lines": 1},
]


def _buttons(focus: int) -> list[dict]:
    out = list(BOXES)
    for i, (x, label) in enumerate(((8, "Tea"), (100, "Coffee"))):
        out.append({"t": "rect", "x": x, "y": 40, "w": 80, "h": 36, "r": 8, "stroke": 3 if i == focus else 1})
        out.append({"t": "text", "x": x + 12, "y": 45, "w": 66, "h": 27, "text": label, "lines": 1})
    return out


def _records(message: bytes) -> list[tuple[int, bytes]]:
    out, i = [], 0
    while i < len(message):
        sub, n = message[i], int.from_bytes(message[i + 1 : i + 3], "little")
        out.append((sub, message[i + 3 : i + 3 + n]))
        i += 3 + n
    return out


def test_update_redraws_only_the_changed_boxes() -> None:
    a, b = _buttons(0), _buttons(1)
    assert p.compile_update(a, a) == b""
    boxes = p.dirty_boxes(a, b)
    assert len(boxes) == 2 and all(y0 >= 30 for _x0, y0, _x1, _y1 in boxes)  # the heard line is untouched
    msg = p.compile_update(a, b)
    full = p.compile_scene(b)
    assert len(msg) < len(full)
    recs = _records(msg)
    assert [s for s, _ in recs].count(p.FLUSH) == 2
    assert recs[0][0] == p.FILL and recs[0][1][9] == 0  # each box starts with a clear
    union = _records(p.compile_update(a, b, mode="union"))
    assert [s for s, _ in union].count(p.FLUSH) == 1
    assert p.compile_update(None, b) == full and p.compile_update(a, b, mode="full") == full


def test_update_grows_a_box_round_items_that_cross_it() -> None:
    old = [{"t": "rect", "x": 0, "y": 0, "w": 200, "h": 100, "r": 0, "stroke": 1},
           {"t": "text", "x": 150, "y": 40, "w": 100, "h": 27, "text": "a", "lines": 1}]  # fmt: skip
    new = [old[0], {**old[1], "text": "b"}]
    (box,) = p.dirty_boxes(old, new)
    assert box[0] <= 0 and box[2] >= 250  # the unchanged outline is inside, so redrawing it is exact


def test_update_falls_back_to_full_for_a_big_change() -> None:
    old = [{"t": "text", "x": 16, "y": 2, "w": 616, "h": 27, "text": "one", "lines": 1}]
    new = [{"t": "fill", "x": 0, "y": 0, "w": 640, "h": 200, "level": 3}]
    assert p.compile_update(old, new) == p.compile_scene(new)


def test_link_uses_the_negotiated_packet_size() -> None:
    from oneletter.glasses.g1cfw import CfwLink

    link = CfwLink(FakeClient(), "L")
    FakeChar.max_write_without_response_size = 20
    try:
        assert link.packet_size == 20
        link.write_size = 495
        assert link.packet_size == p.MAX_PACKET  # 495 from the MTU, capped at the firmware's 255
    finally:
        FakeChar.max_write_without_response_size = 100


async def test_acquire_packet_size_reads_the_mtu() -> None:
    from oneletter.glasses.g1cfw import acquire_packet_size, secure

    class Backend:
        mtu_size = 23

        async def _acquire_mtu(self) -> None:
            self.mtu_size = 498

    class Client:
        _backend = Backend()
        paired = 0

        async def pair(self) -> None:
            self.paired += 1

    client = Client()
    assert await acquire_packet_size(client) == 495
    assert await acquire_packet_size(object()) is None
    await secure(client)
    assert client.paired == 1


async def test_driver_sends_only_the_newest_scene_and_times_it() -> None:
    from oneletter.glasses.g1cfw import CfwLink, G1Cfw

    glasses = G1Cfw()
    client = FakeClient()
    link = CfwLink(client, "L")
    await link.open()
    await link.ping()
    arm = glasses._arms["L"]
    arm.link, arm.state = link, "ready"
    await glasses.show_scene(_buttons(0))
    await glasses.show_scene(_buttons(1))  # handed over before the first was sent: the first is skipped
    await glasses._push(arm, link)
    assert arm.last_scene == _buttons(1) and glasses.last_ms is not None and glasses.last_ms >= 0
    sent = len(client.written)
    await glasses._push(arm, link)
    assert len(client.written) == sent  # nothing changed: nothing sent
    await glasses.show_scene(_buttons(0))
    await glasses._push(arm, link)
    streams = [d for d, _r in client.written[sent:] if d[1] == p.STREAM]
    # a focus move is partial
    assert streams and sum(len(d) for d in streams) < len(p.compile_scene(_buttons(0)))


def test_choose_pair() -> None:
    from oneletter.glasses.g1cfw import choose_pair, parse_name

    assert parse_name("Even G1_7_L_A1B2C3") == ("7", "L")
    assert parse_name("Something else") is None
    seen = {
        "a": ("dL7", "Even G1_7_L_000001", -70),
        "b": ("dR7", "Even G1_7_R_000002", -72),
        "c": ("dL9", "Even G1_9_L_000003", -50),
        "d": ("dR9", "Even G1_9_R_000004", -90),
        "e": ("dL3", "Even G1_3_L_000005", -40),
    }
    assert choose_pair(seen, None) == {"L": "dL7", "R": "dR7", "channel": "7"}
    assert choose_pair(seen, "9")["R"] == "dR9"
    assert choose_pair(seen, "3") is None


def test_several_channels_refuses_a_crowded_room() -> None:
    from oneletter.glasses.g1cfw import several_channels

    one = {"a": (None, "Even G1_47_L_AAAAAA", -50), "b": (None, "Even G1_47_R_BBBBBB", -52)}
    assert several_channels(one) == []
    crowded = {**one, "c": (None, "Even G1_12_L_A0B1C2", -80)}
    assert several_channels(crowded) == ["12", "47"]
    assert several_channels({}) == []


def test_make_glasses_builds_the_glassly_driver() -> None:
    from oneletter.config import from_dict
    from oneletter.glasses import make_glasses
    from oneletter.glasses.g1cfw import G1Cfw

    cfg = from_dict({"glasses": {"driver": "g1cfw", "channel": "47", "force_panel": True}}).glasses
    g = make_glasses(cfg)
    assert isinstance(g, G1Cfw)
    assert g.channel == "47"


def test_outline_mode_moves_the_focus_without_a_clear() -> None:
    a, b = _buttons(0), _buttons(1)
    msg = p.compile_update(a, b, mode="outline")
    subs = [s for s, _ in _records(msg)]
    assert p.FILL not in subs and p.TEXT not in subs and subs.count(p.SHAPES) == 4
    assert _records(msg)[0][1][4] == 0  # the old thick outline is erased in black first
    assert len(msg) < len(p.compile_update(a, b, mode="boxes"))
    other = [*a[:-1], {**a[-1], "text": "Milk"}]  # a label changed too: falls back to boxes
    assert p.compile_update(a, other, mode="outline") == p.compile_update(a, other, mode="boxes")


def _rows(focus: int) -> list[dict]:
    """Three suggestion rows as scene.py lays them out: one outline, round the focused row only."""
    out: list[dict] = [{"t": "text", "x": 16, "y": 2, "w": 616, "h": 27, "text": "Would you like the bill?"}]
    for i, text in enumerate(("The check please.", "The coffee please.", "Thank you.")):
        y = 35 + 32 * i
        if i == focus:
            out.append({"t": "rect", "x": 8, "y": y, "w": 624, "h": 30, "r": 6, "stroke": 2})
        out.append({"t": "text", "x": 20, "y": y + 2, "w": 612, "h": 27, "text": text, "lines": 1})
    return out


def test_outline_mode_moves_the_focus_to_another_row_without_a_clear() -> None:
    a, b = _rows(0), _rows(1)
    msg = p.compile_update(a, b, mode="outline")
    recs = _records(msg)
    assert [s for s, _ in recs] == [p.SHAPES, p.SHAPES, p.FLUSH]  # no clear, no text redrawn
    assert recs[0][1][4] == 0 and recs[1][1][4] == 15  # the old row's outline in black, then the new one
    flush = struct.unpack("<HHHH", recs[2][1][:8])
    assert flush[1] <= 35 and flush[1] + flush[3] >= 67 + 30  # both rows' outlines are flushed
    assert len(msg) < len(p.compile_update(a, b, mode="boxes"))


def test_a_moved_outline_crossing_other_items_falls_back_to_boxes() -> None:
    a, b = _rows(0), _rows(1)
    bar = {"t": "fill", "x": 600, "y": 60, "w": 40, "h": 20, "level": 8}  # crosses the new outline's edge
    assert p.compile_update([*a, bar], [*b, bar], mode="outline") == p.compile_update(
        [*a, bar], [*b, bar], mode="boxes"
    )
    assert a[3]["text"] == b[3]["text"] == "The coffee please."
    wide_a = [*a[:3], {**a[3], "x": 4}, *a[4:]]  # the second row's label sticks out of its outline
    wide_b = [*b[:3], {**b[3], "x": 4}, *b[4:]]
    assert p.compile_update(wide_a, wide_b, mode="outline") == p.compile_update(wide_a, wide_b, mode="boxes")
