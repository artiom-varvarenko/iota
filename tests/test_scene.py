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


def outer(scene: list[dict]) -> list[dict]:
    """The outline of each answer box (the centre one also has an inner outline, 4 px in)."""
    boxes = rects(scene)
    corners = {(o["x"] + 4, o["y"] + 4) for o in boxes}
    inner = [b for b in boxes if (b["x"], b["y"]) in corners]
    return [b for b in boxes if b not in inner]


def centre(box: dict) -> tuple[float, float]:
    return box["x"] + box["w"] / 2, box["y"] + box["h"] / 2


def test_two_buttons_sit_centre_and_right_focus_on_first(with_buttons: Callable[..., State]) -> None:
    state = with_buttons()
    scene = render_scene(state)
    check_rules(scene)
    assert texts(scene)[1:] == ["Tea", "Coffee"]
    tea, coffee = outer(scene)
    assert tea["y"] == coffee["y"] and tea["x"] < coffee["x"]  # one row, read in order
    assert abs(centre(tea)[0] - W / 2) <= 2  # the first, most likely answer in the middle
    assert tea["stroke"] > coffee["stroke"]
    assert len(rects(scene)) == 3  # the centre box is emphasised with a second outline


def test_five_buttons_make_a_plus(with_buttons: Callable[..., State]) -> None:
    state = with_buttons(options=("one", "none", "two", "three", "four"))
    state.focus = Focus("buttons", 4)
    scene = render_scene(state)
    check_rules(scene)
    mid, left, right, up, down = outer(scene)
    assert texts(scene)[1:] == ["One", "None", "Two", "Three", "Four"]
    assert left["y"] == mid["y"] == right["y"] and left["x"] < mid["x"] < right["x"]
    assert up["x"] == mid["x"] == down["x"] and up["y"] < mid["y"] < down["y"]
    assert abs(centre(mid)[0] - W / 2) <= 2
    assert down["stroke"] == max(b["stroke"] for b in rects(scene))  # the focus
    assert all(b["y"] + b["h"] <= H for b in rects(scene))
    # Each label sits inside its own box.
    labels = [i for i in scene if i["t"] == "text"][1:]
    for label, box in zip(labels, (mid, left, right, up, down), strict=True):
        assert box["x"] <= label["x"] and label["x"] + label["w"] <= box["x"] + box["w"]
        assert box["y"] <= label["y"] and label["y"] + 26 <= box["y"] + box["h"]


def test_plus_fits_under_two_lines_heard_while_holding_the_turn(with_buttons: Callable[..., State]) -> None:
    state = with_buttons(options=("one", "none", "two", "three", "four"))
    state.heard = Heard("So tell me, now that the kettle has boiled and the cups are on the table, " * 3, 1)
    state.speaking = "One moment, please."
    scene = render_scene(state)
    check_rules(scene)
    boxes = outer(scene)
    assert len(boxes) == 5
    speaking = [i for i in scene if i["t"] == "text" and i["text"].startswith(">> ")]
    assert speaking and all(b["y"] + b["h"] <= speaking[0]["y"] for b in boxes)


def test_three_and_four_options(with_buttons: Callable[..., State]) -> None:
    three = outer(render_scene(with_buttons(options=("medium", "small", "large"))))
    assert len({b["y"] for b in three}) == 1 and three[1]["x"] < three[0]["x"] < three[2]["x"]
    four = outer(render_scene(with_buttons(options=("some", "a little", "a lot", "none"))))
    assert four[3]["y"] < four[0]["y"] and four[3]["x"] == four[0]["x"]


def test_long_options_are_cut_to_fit(with_buttons: Callable[..., State]) -> None:
    long = ("the blue shirt with the long sleeves and buttons", "the red jumper from the cupboard upstairs")
    state = with_buttons(options=long)
    scene = render_scene(state)
    check_rules(scene)
    assert all(len(t) * 11 <= 204 for t in texts(scene)[1:])
    assert "A couple of hours" in texts(render_scene(with_buttons(options=("an hour", "a couple of hours"))))
    assert len(outer(scene)) == 2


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


# ---------------------------------------------------------------- the answer tree (oneletter/tree.py)


def tree_state(heard: str | None = None, buttons: Buttons | None = None) -> State:
    from oneletter import state as st
    from oneletter import tree

    s = new_state()
    s.tree = tree.new_tree(tree.load_phrases())
    s.buttons = tree.view(s.tree)
    if heard is not None:
        reduce(s, {"type": "heard", "text": heard}, 1.0)
        st.set_buttons(s, s.version, buttons)
    return s


def no_overlap(boxes: list[dict]) -> None:
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            apart = (
                a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
                or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"]
            )  # fmt: skip
            assert apart, (a, b)


def test_tree_board_marks_categories() -> None:
    s = tree_state()
    scene = render_scene(s)
    check_rules(scene)
    assert {"Okay", "Polite >", "Chat >", "Answers >", "Needs >"} <= set(texts(scene))
    no_overlap(outer(scene))


@pytest.mark.parametrize("speaking", [False, True])
def test_tree_level_two_has_title_and_back(speaking: bool) -> None:
    s = tree_state(
        "Do you want sugar in your coffee? I can bring some milk too if you like.",
        Buttons("yes_no", ["yes", "no"]),
    )
    assert "Yes >" in texts(render_scene(s))
    reduce(s, {"type": "pad", "dir": "up"}, 2.0)
    if speaking:
        s.speaking = "One moment, please."
    scene = render_scene(s)
    check_rules(scene)
    shown = texts(scene)
    # The title says yes, so the boxes leave out "Yes, " to fit; the voice still says "Yes, please."
    assert "Yes:" in shown and "< back" in shown and "Please" in shown and "Yes, please" not in shown
    no_overlap(outer(scene))
    # The title and the back hint sit in the free corners, clear of every box.
    boxes = outer(scene)
    for item in scene:
        if item["t"] == "text" and item["text"] in ("Yes:", "< back"):
            for b in boxes:
                assert (
                    item["x"] + item["w"] <= b["x"]
                    or item["y"] + 26 <= b["y"]
                    or b["y"] + b["h"] <= item["y"]
                )


def test_tree_counter_shows_the_number() -> None:
    s = tree_state(
        "How many spoons of sugar would you like?", Buttons("scale", ["one", "none", "two", "three", "four"])
    )
    reduce(s, {"type": "pad", "dir": "right"}, 2.0)
    scene = render_scene(s)
    check_rules(scene)
    assert {"2", "-1", "+1"} <= set(texts(scene))
