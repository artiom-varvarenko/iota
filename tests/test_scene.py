"""The Glassly draw list for every shape of state."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from oneletter.glasses import cfwproto
from oneletter.glasses.scene import H, W, render_scene
from oneletter.state import Alternatives, Buttons, Focus, Heard, State, new_state, reduce, set_suggestions


def texts(scene: list[dict]) -> list[str]:
    return [i["text"] for i in scene if i["t"] == "text"]


def rects(scene: list[dict]) -> list[dict]:
    return [i for i in scene if i["t"] == "rect"]


def check_rules(scene: list[dict]) -> None:
    assert scene, "the scene is never empty"
    for item in scene:
        assert item["t"] in ("text", "rect", "fill")
        assert item["x"] % 2 == 0 and item["w"] % 2 == 0
        assert 0 <= item["x"] and item["x"] + item["w"] <= W
        assert 0 <= item["y"] and item["y"] + item["h"] <= H + 1
        if item["t"] == "text":
            assert 1 <= len(item["text"].encode()) <= 240
            assert item["y"] + 26 + 27 * (item["lines"] - 1) <= H
    message = cfwproto.compile_scene(scene)
    assert len(message) <= cfwproto.MAX_MESSAGE


def test_nothing_shows_the_idle_mark(state: State) -> None:
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene) == [] and len(rects(scene)) == 1


def test_heard_only(state: State) -> None:
    reduce(state, {"type": "heard", "text": "Hello there"}, 1.0)
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene) == ["Hello there"]
    assert scene[1]["y"] < 10


def test_long_heard_is_two_lines_and_cut(state: State) -> None:
    reduce(state, {"type": "heard", "text": "word " * 60}, 1.0)
    scene = render_scene(state)
    check_rules(scene)
    heard = texts(scene)[0]
    assert heard.count("\n") == 1 and heard.endswith("...")


def test_two_buttons_in_one_row_focus_on_first(with_buttons: Callable[..., State]) -> None:
    state = with_buttons()
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene)[1:] == ["Tea", "Coffee"]
    boxes = rects(scene)
    assert len(boxes) == 2 and boxes[0]["y"] == boxes[1]["y"]
    assert boxes[0]["stroke"] > boxes[1]["stroke"]


def test_five_buttons_take_two_rows(with_buttons: Callable[..., State]) -> None:
    state = with_buttons(options=("tea", "coffee", "juice", "water", "milk"))
    state.focus = Focus("buttons", 4)
    scene = render_scene(state)
    check_rules(scene)
    boxes = rects(scene)
    assert len(boxes) == 5 and len({b["y"] for b in boxes}) == 2
    assert [b["stroke"] for b in boxes].index(max(b["stroke"] for b in boxes)) == 4
    assert texts(scene)[1:] == ["Tea", "Coffee", "Juice", "Water", "Milk"]


def test_long_options_are_cut_to_fit(with_buttons: Callable[..., State]) -> None:
    long = ("the blue shirt with the long sleeves and buttons", "the red jumper from the cupboard upstairs")
    state = with_buttons(options=long)
    scene = render_scene(state)
    check_rules(scene)
    assert all(len(t) * 11 <= W for t in texts(scene))
    assert len(rects(scene)) == 2


def test_open_buttons_are_not_shown(with_buttons: Callable[..., State]) -> None:
    state = with_buttons(kind="open", options=())
    scene = render_scene(state)
    check_rules(scene)
    assert rects(scene) == []


@pytest.mark.parametrize("focus", [0, 1, 2])
def test_suggestions_with_each_focus(typed_state: Callable[..., State], focus: int) -> None:
    state = typed_state()
    state.focus = Focus("suggestions", focus)
    scene = render_scene(state)
    check_rules(scene)
    lines = texts(scene)
    assert lines == ["I would like a cup of tea please.", "I want lots and cups of tea please.",
                     "I will leave a can of tuna perhaps."]  # fmt: skip
    (outline,) = rects(scene)
    row = [i for i in scene if i["t"] == "text"][focus]
    assert outline["y"] <= row["y"] and row["y"] + 26 <= outline["y"] + outline["h"]


def test_buttons_focus_wins_over_suggestions(with_buttons: Callable[..., State]) -> None:
    state = with_buttons()
    reduce(state, {"type": "key", "letter": "t"}, 2.0)
    from tests.conftest import make_suggestion

    assert set_suggestions(state, state.version, [make_suggestion("tea")])
    state.focus = Focus("buttons", 1)
    assert "Coffee" in texts(render_scene(state))
    state.focus = Focus("suggestions", 0)
    assert "Tea." in texts(render_scene(state))


def test_alternatives_open_and_pending(typed_state: Callable[..., State]) -> None:
    state = typed_state()
    reduce(state, {"type": "correct", "suggestion": 0, "word": 5}, 2.0)
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene) == ["i would like a cup [of] tea please", "..."]
    state.alternatives = Alternatives(0, 5, ["off", "on", "or"], False)
    state.focus = Focus("alternatives", 2)
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene)[1:] == ["off", "on", "or"]
    strokes = [b["stroke"] for b in rects(scene)]
    assert strokes.index(max(strokes)) == 2


def test_typed_letters_while_pending(state: State) -> None:
    for letter in "iwl":
        reduce(state, {"type": "key", "letter": letter}, 0.0)
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene) == ["i w l ..."]


def test_quick_row_when_focused(state: State) -> None:
    reduce(state, {"type": "nav", "dir": "down"}, 0.0)
    assert state.focus is not None and state.focus.row == "quick"
    scene = render_scene(state)
    check_rules(scene)
    assert "Yes" in texts(scene) and "Say again" in texts(scene)


def test_speaking_on_the_bottom_row(state: State) -> None:
    reduce(state, {"type": "heard", "text": "How are you?"}, 1.0)
    state.speaking = "I am fine, thank you."
    scene = render_scene(state)
    check_rules(scene)
    spoken = [i for i in scene if i["t"] == "text" and i["text"].startswith(">> ")]
    assert spoken and spoken[0]["y"] + 26 <= H and spoken[0]["y"] > 150


def test_never_raises_on_broken_state() -> None:
    state = new_state()
    state.heard = Heard(text=None, at=0.0)  # type: ignore[arg-type]
    state.buttons = Buttons("choice", [None, 3])  # type: ignore[list-item]
    state.focus = Focus("buttons", 99)
    check_rules(render_scene(state))
    state = new_state()
    state.alternatives = Alternatives(7, 9, ["x"], False)
    check_rules(render_scene(state))
    state = new_state()
    state.suggestions = None  # type: ignore[assignment]
    state.typed = ["a"]
    check_rules(render_scene(state))


def test_deterministic(with_buttons: Callable[..., State]) -> None:
    state = with_buttons()
    assert render_scene(state) == render_scene(state)
