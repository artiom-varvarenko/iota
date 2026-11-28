"""The glasses layout for every state shape, plus the pure parts of the G1 protocol and the simulator."""

from __future__ import annotations

import pytest

from oneletter.glasses import SimGlasses, g1, make_glasses, render
from oneletter.glasses.layout import ascii_text, cut, window
from oneletter.state import (
    Alternatives,
    Buttons,
    Focus,
    Heard,
    State,
    Suggestion,
    new_state,
    reduce,
    set_alternatives,
    set_buttons,
    spoken,
)
from tests.conftest import make_suggestion


def check(lines: list[str], width: int = 38, height: int = 5) -> list[str]:
    assert isinstance(lines, list)
    assert len(lines) <= height
    for line in lines:
        assert isinstance(line, str)
        assert len(line) <= width, line
        assert all(" " <= ch <= "~" for ch in line), line
    return lines


# ---------------------------------------------------------------- basic shapes


def test_empty_state_renders_nothing(state: State) -> None:
    assert check(render(state)) == []


def test_heard_line(state: State) -> None:
    reduce(state, {"type": "heard", "text": "Do you want something to drink?"}, 1.0)
    assert check(render(state)) == ["< Do you want something to drink?"]


def test_long_heard_is_cut_with_dots(state: State) -> None:
    reduce(state, {"type": "heard", "text": "word " * 60}, 1.0)
    lines = check(render(state))
    assert lines[0].startswith("< word")
    assert lines[0].endswith("...")
    assert len(lines[0]) == 38


def test_suggestions_with_focus(typed_state) -> None:
    st = typed_state()
    lines = check(render(st))
    assert lines[0] == "> I would like a cup of tea please."
    assert lines[1].startswith("  I want lots")
    assert lines[2].startswith("  I will leave")


def test_focus_moves_marker(typed_state) -> None:
    st = typed_state()
    reduce(st, {"type": "nav", "dir": "right"}, 0.0)
    lines = check(render(st))
    assert lines[0].startswith("  ")
    assert lines[1].startswith("> I want")


def test_no_focus_means_no_marker(typed_state) -> None:
    st = typed_state()
    st.focus = None
    lines = check(render(st))
    assert all(line.startswith("  ") for line in lines)


def test_only_three_suggestions(state: State) -> None:
    state.suggestions = [make_suggestion(f"sentence number {i}") for i in range(7)]
    state.focus = Focus("suggestions", 0)
    assert len(check(render(state))) == 3


def test_long_suggestion_is_cut(state: State) -> None:
    state.suggestions = [make_suggestion("supercalifragilistic " * 10)]
    state.focus = Focus("suggestions", 0)
    line = check(render(state))[0]
    assert line.startswith("> ") and line.endswith("...")


def test_typed_without_suggestions_shows_letters(state: State) -> None:
    for letter in "iwl":
        reduce(state, {"type": "key", "letter": letter}, 0.0)
    assert check(render(state)) == ["  i w l ..."]


# ---------------------------------------------------------------- answer buttons


def test_buttons_line_focused_in_brackets(with_buttons) -> None:
    st = with_buttons()
    assert check(render(st)) == ["< Tea or coffee?", "[Tea]  Coffee"]


def test_buttons_focus_second(with_buttons) -> None:
    st = with_buttons()
    reduce(st, {"type": "nav", "dir": "right"}, 0.0)
    assert check(render(st))[1] == "Tea  [Coffee]"


def test_open_buttons_are_not_shown(with_buttons) -> None:
    st = with_buttons(kind="open", options=())
    assert check(render(st)) == ["< Tea or coffee?"]


def test_many_buttons_keep_the_focused_one_visible(with_buttons) -> None:
    opts = tuple(f"option number {i}" for i in range(12))
    st = with_buttons(options=opts)
    st.focus = Focus("buttons", 10)
    line = check(render(st))[1]
    assert "[Option number 10]" in line


def test_buttons_and_suggestions_fit_five_lines(with_buttons) -> None:
    st = with_buttons()
    st.suggestions = [make_suggestion(s) for s in ("i want tea", "i will take tea", "i would try tea")]
    st.focus = Focus("suggestions", 2)
    lines = check(render(st))
    assert lines[0].startswith("< ")
    assert lines[1] == "Tea  Coffee"
    assert lines[4].startswith("> I would try tea")


# ---------------------------------------------------------------- alternatives


def _open_alternatives(st: State, options: list[str] | None) -> State:
    reduce(st, {"type": "correct", "suggestion": 0, "word": 1}, 0.0)
    if options is not None:
        assert set_alternatives(st, st.version, options)
    return st


def test_alternatives_pending(typed_state) -> None:
    st = _open_alternatives(typed_state(), None)
    lines = check(render(st))
    assert lines[0] == "I [would] like a cup of tea please."
    assert lines[1] == "  finding words..."


def test_alternatives_with_options(typed_state) -> None:
    st = _open_alternatives(typed_state(), ["want", "will", "wish"])
    lines = check(render(st))
    assert lines[0] == "I [would] like a cup of tea please."
    assert lines[1] == "> want   will   wish"
    reduce(st, {"type": "nav", "dir": "right"}, 0.0)
    assert check(render(st))[1] == "  want > will   wish"


def test_alternatives_with_heard(typed_state) -> None:
    st = typed_state()
    reduce(st, {"type": "heard", "text": "Anything to drink?"}, 1.0)
    st.suggestions = [make_suggestion("i would like a cup of tea please")]
    st.alternatives = Alternatives(0, 6, ["toast", "tonic", "tomato juice"], False)
    st.focus = Focus("alternatives", 2)
    lines = check(render(st))
    assert lines[0] == "< Anything to drink?"
    assert "[tea]" in lines[1]
    assert "> tomato juice" in "\n".join(lines[2:])


def test_many_alternatives_use_two_lines_and_keep_focus(typed_state) -> None:
    st = typed_state()
    opts = [f"wordy{i:02d}" for i in range(30)]
    st.alternatives = Alternatives(0, 1, opts, False)
    st.focus = Focus("alternatives", 29)
    lines = check(render(st))
    assert len(lines) == 3  # sentence + two option lines
    assert "> wordy29" in lines[2]


def test_bracket_stays_visible_in_long_sentence(state: State) -> None:
    words = ["very"] * 20 + ["important"] + ["indeed"] * 10
    state.suggestions = [Suggestion(words, " ".join(words), "model")]
    state.alternatives = Alternatives(0, 20, [], True)
    line = check(render(state))[0]
    assert "[important]" in line
    assert line.startswith("...") and line.endswith("...")


def test_alternatives_pointing_nowhere_do_not_raise(state: State) -> None:
    state.alternatives = Alternatives(5, 9, ["x"], False)
    state.focus = Focus("alternatives", 7)
    check(render(state))


# ---------------------------------------------------------------- speaking and quick replies


def test_speaking_is_last_line(typed_state) -> None:
    st = typed_state()
    st.speaking = "I would like a cup of tea please."
    lines = check(render(st))
    assert lines[-1] == ">> I would like a cup of tea please."
    assert len(lines) == 4


def test_speaking_after_spoken(typed_state) -> None:
    st = typed_state()
    reduce(st, {"type": "heard", "text": "Hello"}, 1.0)
    spoken(st, "Hi there.", ["hi", "there"], 2.0)
    assert check(render(st)) == ["< Hello", ">> Hi there."]


def test_speaking_wins_when_full(with_buttons) -> None:
    st = with_buttons()
    st.suggestions = [make_suggestion(s) for s in ("a b c", "d e f", "go home now")]
    st.focus = Focus("suggestions", 0)
    st.speaking = "Tea."
    lines = check(render(st))
    assert len(lines) == 5
    assert lines[0].startswith("< ")
    assert lines[-1] == ">> Tea."


def test_quick_row_shown_only_when_focused(state: State) -> None:
    assert render(state) == []
    reduce(state, {"type": "nav", "dir": "ok"}, 0.0)  # first press only shows the focus
    lines = check(render(state))
    assert lines and lines[0].startswith("[Yes]  No")


def test_focused_line_survives_when_lines_are_few(with_buttons) -> None:
    st = with_buttons()
    st.suggestions = [make_suggestion(s) for s in ("a b c", "d e f", "go home now")]
    st.focus = Focus("suggestions", 2)
    lines = check(render(st, lines=2), height=2)
    assert lines[0].startswith("< ")
    assert lines[1].startswith("> Go home now")


# ---------------------------------------------------------------- limits and odd input


@pytest.mark.parametrize("width", [1, 2, 3, 4, 5, 10, 20, 38, 80])
@pytest.mark.parametrize("height", [1, 2, 3, 5, 8])
def test_limits_hold_for_every_size(typed_state, width: int, height: int) -> None:
    st = typed_state()
    reduce(st, {"type": "heard", "text": "Would you like tea or coffee or juice?"}, 1.0)
    set_buttons(st, st.version, Buttons("choice", ["tea", "coffee", "orange juice"]))
    st.speaking = "I would like tea."
    check(render(st, width=width, lines=height), width, height)
    _open_alternatives(st, ["want", "will", "wish", "wonder", "wander", "wait"])
    check(render(st, width=width, lines=height), width, height)


def test_zero_or_negative_sizes(typed_state) -> None:
    st = typed_state()
    assert render(st, width=0) == []
    assert render(st, lines=0) == []
    assert render(st, width=-5, lines=-1) == []


def test_non_ascii_is_folded(state: State) -> None:
    state.heard = Heard("Café’s “crème brûlée” — 日本 \U0001f600\nnew line", 1.0)
    line = check(render(state))[0]
    assert line.startswith('< Cafe\'s "creme brulee" - ?? ? new')


def test_very_long_everything(state: State) -> None:
    state.heard = Heard("x" * 300, 0.0)
    state.buttons = Buttons("choice", ["y" * 200] * 50)
    state.suggestions = [Suggestion(["z" * 24] * 12, "Z" * 400, "model")] * 3
    state.speaking = "w" * 300
    state.focus = Focus("buttons", 49)
    check(render(state))


def test_broken_state_never_raises() -> None:
    st = new_state()
    st.heard = Heard(None, 0.0)  # type: ignore[arg-type]
    st.suggestions = [Suggestion([], None, "model")]  # type: ignore[arg-type]
    st.focus = Focus("suggestions", "x")  # type: ignore[arg-type]
    check(render(st))
    check(render(None))  # type: ignore[arg-type]
    check(render(st, width="wide"))  # type: ignore[arg-type]


def test_render_is_pure(typed_state) -> None:
    st = typed_state()
    before = (st.version, list(st.typed), st.focus)
    assert render(st) == render(st)
    assert (st.version, list(st.typed), st.focus) == before


def test_helpers() -> None:
    assert cut("abcdef", 4) == "a..."
    assert cut("abc", 2) == "ab"
    assert cut("abc", 3) == "abc"
    assert window("0123456789abcdef", 12, 14, 10)[-1] != "."
    assert ascii_text("a\tb\n\nc") == "a b c"


# ---------------------------------------------------------------- G1 protocol helpers


def test_parse_name() -> None:
    assert g1.parse_name("G1_45_L_92333") == ("45", "L")
    assert g1.parse_name("Even G1_12_R_ABCDEF") == ("12", "R")
    assert g1.parse_name("Phone") is None
    assert g1.parse_name(None) is None


def test_pick_pair_matches_channel() -> None:
    seen = [
        g1.Found("Even G1_12_L_AA", "1"),
        g1.Found("Even G1_47_R_BB", "2"),
        g1.Found("Speaker", "3"),
        g1.Found("Even G1_47_L_CC", "4"),
    ]
    left, right = g1.pick_pair(seen)
    assert (left.address, right.address) == ("4", "2")
    assert g1.pick_pair(seen, channel="12") is None


def test_text_packets_header_and_split() -> None:
    data = b"a" * 400
    packets = g1.text_packets(data, seq=300)
    assert len(packets) == 3
    for i, p in enumerate(packets):
        assert p[:9] == bytes([0x4E, 300 & 0xFF, 3, i, 0x71, 0, 0, 1, 1])
    assert b"".join(p[9:] for p in packets) == data
    assert all(len(p) <= 9 + 191 for p in packets)


def test_text_packets_small_mtu() -> None:
    assert len(g1.text_packets(b"x" * 100, 0, chunk=20)) == 5


def test_screen_text_is_ascii_and_never_empty() -> None:
    assert g1.screen_text([]) == b" "
    assert g1.screen_text(["a", "b"]) == b"a\nb"
    assert g1.screen_text(["é"]) == b"?"


def test_one_full_screen_fits_two_packets() -> None:
    data = g1.screen_text(["x" * 38] * 5)
    assert len(data) == 5 * 38 + 4
    assert len(g1.text_packets(data, 0)) == 2


def test_heartbeat_and_acks() -> None:
    hb = g1.heartbeat_packet(3)
    assert hb == bytes([0x25, 6, 0, 3, 4, 3])
    assert g1.heartbeat_packet(255)[3] == 0
    assert g1.is_ack(hb, bytes([0x25, 6, 0, 3, 4, 3]))
    assert not g1.is_ack(hb, bytes([0x25, 6, 0]))
    text = g1.text_packets(b"hi", 0)[0]
    assert g1.is_ack(text, bytes([0x4E, 0xC9]))
    assert g1.is_ack(text, bytes([0x4E, 0xCB]))
    assert not g1.is_ack(text, bytes([0x4E, 0xCA]))
    assert not g1.is_ack(text, bytes([0x25, 0xC9]))


def test_touch_map() -> None:
    assert g1.touch_dir("L", bytes([0xF5, 0x01])) == "left"
    assert g1.touch_dir("R", bytes([0xF5, 0x01])) == "right"
    assert g1.touch_dir("R", bytes([0xF5, 0x00])) == "ok"
    assert g1.touch_dir("L", bytes([0xF5, 0x17])) == "back"
    assert g1.touch_dir("L", bytes([0xF5, 0x04])) is None
    assert g1.touch_dir("L", bytes([0x4E, 0x01])) is None
    assert g1.touch_dir("L", b"\xf5") is None
    assert set(g1.TOUCH_MAP.values()) <= {"left", "right", "ok", "back"}


async def test_g1_show_never_blocks_and_keeps_newest() -> None:
    glasses = g1.G1Glasses()
    await glasses.show(["one"])
    await glasses.show(["two"])
    assert glasses._wanted == ["two"]
    assert glasses.connected is False


def test_g1_touch_dedupe_and_handler() -> None:
    glasses = g1.G1Glasses()
    got: list[str] = []
    glasses.on_tap(got.append)
    glasses.on_tap(lambda _d: (_ for _ in ()).throw(RuntimeError("bad handler")))
    glasses._notified("R", bytes([0xF5, 0x00]))
    glasses._notified("L", bytes([0xF5, 0x00]))  # the same double tap seen by the other arm
    glasses._notified("L", bytes([0xF5, 0x01]))
    assert got == ["ok", "left"]


# ---------------------------------------------------------------- simulator and factory


async def test_sim_glasses() -> None:
    sim = SimGlasses()
    await sim.start()
    assert sim.connected
    await sim.show(["a", "b"])
    assert sim.lines == ["a", "b"]
    got: list[str] = []
    sim.on_tap(got.append)
    sim.tap("ok")
    assert got == ["ok"]
    with pytest.raises(ValueError):
        sim.tap("sideways")
    await sim.stop()


def test_make_glasses() -> None:
    from oneletter.config import GlassesConfig

    assert isinstance(make_glasses(None), SimGlasses)
    assert isinstance(make_glasses(GlassesConfig(driver="sim")), SimGlasses)
    assert isinstance(make_glasses(GlassesConfig(driver="g1")), g1.G1Glasses)


# ---------------------------------------------------------------- the G1 loop against fake arms


class FakeArm:
    log: list[tuple[str, bytes]] = []

    def __init__(self, side, found, on_notify, on_lost) -> None:  # noqa: ANN001
        self.side, self.found, self.on_notify, self.on_lost = side, found, on_notify, on_lost
        self.connected = False
        self.mtu = None

    async def connect(self, timeout: float = 0) -> None:
        self.connected = True

    async def request(self, packet: bytes, timeout: float = 0) -> bytes | None:
        FakeArm.log.append((self.side, packet))
        if packet[0] == g1.CMD_HEARTBEAT:
            return bytes([0x25, 6, 0, packet[3], 4, packet[5]])
        return bytes([packet[0], 0xC9])

    async def close(self) -> None:
        self.connected = False


async def test_g1_loop_sends_left_then_right_and_heartbeats(monkeypatch) -> None:
    import asyncio

    async def fake_scan(*_a, **_k):  # noqa: ANN002, ANN003
        return [g1.Found("Even G1_47_L_X", "a"), g1.Found("Even G1_47_R_Y", "b")]

    monkeypatch.setattr(g1, "scan", fake_scan)
    monkeypatch.setattr(g1, "_Arm", FakeArm)
    FakeArm.log = []
    glasses = g1.G1Glasses(heartbeat_every=0.2)
    await glasses.start()
    assert await glasses.wait_connected(2.0)
    lines = ["x" * 38] * 5
    await glasses.show(lines)
    assert await glasses.wait_sent(lines, 2.0)
    await asyncio.sleep(0.5)
    await glasses.stop()
    text = [(side, p) for side, p in FakeArm.log if p[0] == g1.CMD_TEXT and p[9:10] == b"x"]
    assert [side for side, _p in text[:4]] == ["L", "L", "R", "R"]
    assert any(p[0] == g1.CMD_HEARTBEAT for _s, p in FakeArm.log)
    assert not glasses.connected


async def test_g1_reconnects_after_a_drop(monkeypatch) -> None:
    import asyncio

    scans = 0

    async def fake_scan(*_a, **_k):  # noqa: ANN002, ANN003
        nonlocal scans
        scans += 1
        return [g1.Found("Even G1_47_L_X", "a"), g1.Found("Even G1_47_R_Y", "b")]

    monkeypatch.setattr(g1, "scan", fake_scan)
    monkeypatch.setattr(g1, "_Arm", FakeArm)
    glasses = g1.G1Glasses(heartbeat_every=5)
    await glasses.start()
    assert await glasses.wait_connected(2.0)
    glasses._arms["R"].connected = False
    glasses._arm_lost("R")
    await asyncio.sleep(0.1)
    assert not glasses.connected
    assert await glasses.wait_connected(3.0)  # first retry after 1 s
    assert scans == 2
    await glasses.stop()
