"""The answer tree (oneletter/tree.py) through the reducer: levels, categories, the counter, the guards."""

from __future__ import annotations

import pytest

from oneletter import state, tree
from oneletter.state import Buttons, State


@pytest.fixture
def s() -> State:
    st = state.new_state()
    st.tree = tree.new_tree(tree.load_phrases())
    st.buttons = tree.view(st.tree)
    return st


def heard(st: State, said: str, buttons: Buttons | None, now: float = 1.0) -> None:
    state.reduce(st, {"type": "heard", "text": said}, now)
    assert st.buttons is None  # nothing on the pad until the answers are in
    assert state.set_buttons(st, st.version, buttons)


def pad(st: State, d: str, now: float) -> list:
    return state.reduce(st, {"type": "pad", "dir": d}, now)


def labels(st: State) -> list[str]:
    return list(st.buttons.options) if st.buttons else []


def test_off_by_default_changes_nothing() -> None:
    st = state.new_state()
    assert st.tree is None and st.buttons is None
    assert "tree" not in state.to_json(st)
    state.reduce(st, {"type": "heard", "text": "Tea or coffee?"}, 1.0)
    state.set_buttons(st, st.version, Buttons("choice", ["tea", "coffee"]))
    assert st.buttons.options == ["tea", "coffee"]
    assert pad(st, "right", 2.0) == [("speak", "Coffee", None)]


def test_built_in_file_has_four_categories_of_short_phrases() -> None:
    p = tree.load_phrases()
    assert len(p.categories) == 4
    for _name, items in p.categories:
        assert len(items) == 5
        assert all(len(i) <= 17 for i in items)  # one box on the glasses
    assert all(len(i) <= 17 for i in p.yes + p.no)


def test_phrase_board_at_start(s: State) -> None:
    assert labels(s) == ["Okay", "Polite >", "Chat >", "Answers >", "Needs >"]
    j = state.to_json(s)
    assert j["buttons"]["pad"] == ["ok", "left", "right", "up", "down"]
    assert j["tree"] == {
        "level": 1, "title": None, "by_model": 0, "slots": ["say", "open", "open", "open", "open"],
        "counter": False,
    }  # fmt: skip
    assert pad(s, "ok", 1.0) == [("speak", "Okay.", None)]


def test_open_category_never_speaks_then_two_presses_say(s: State) -> None:
    assert pad(s, "up", 1.0) == []  # Answers: opens, says nothing
    assert labels(s) == ["I don't know", "Maybe later", "I think so", "Not sure", "It doesn't matter"]
    assert s.focus == state.Focus("buttons", 0)
    assert state.to_json(s)["tree"]["level"] == 2 and state.to_json(s)["tree"]["title"] == "Answers"
    assert pad(s, "left", 2.0) == [("speak", "Maybe later.", None)]
    assert s.stats.taps == 2  # two presses for a second-level answer


def test_bounce_after_opening_does_not_say_the_centre(s: State) -> None:
    pad(s, "down", 1.0)
    assert pad(s, "ok", 1.2) == []  # a bounce or a held key: ignored
    assert state.reduce(s, {"type": "nav", "dir": "ok"}, 1.3) == []  # repeats come as nav
    assert state.reduce(s, {"type": "button", "index": 0}, 1.4) == []
    assert s.stats.taps == 1
    assert pad(s, "ok", 1.6) == [("speak", "I need help.", None)]


def test_back_returns_to_level_one(s: State) -> None:
    pad(s, "right", 1.0)
    assert labels(s)[0] == "How are you?"
    assert state.reduce(s, {"type": "nav", "dir": "back"}, 2.0) == []
    assert labels(s)[0] == "Okay" and s.focus == state.Focus("buttons", 0)
    # On level one back steps to the quick replies, as without the tree.
    state.reduce(s, {"type": "nav", "dir": "back"}, 3.0)
    assert s.focus.row == "quick"


def test_yes_no_keeps_one_press_answers_and_adds_yes_and_no_categories(s: State) -> None:
    heard(s, "Do you want sugar in your coffee?", Buttons("yes_no", ["yes", "no"]))
    assert labels(s) == ["Yes", "No >", "No", "Yes >", "Answers >"]
    assert pad(s, "right", 2.0) == [("speak", "No", None)]  # exactly as without the tree


def test_yes_category(s: State) -> None:
    heard(s, "Do you want sugar?", Buttons("yes_no", ["yes", "no"]))
    assert pad(s, "up", 2.0) == []
    assert labels(s)[0] == "Yes, please"
    assert state.to_json(s)["tree"]["title"] == "Yes"
    assert pad(s, "right", 3.0) == [("speak", "Yes, a little.", None)]


def test_answer_said_returns_to_the_board(s: State) -> None:
    heard(s, "Do you want sugar?", Buttons("yes_no", ["yes", "no"]))
    pad(s, "up", 2.0)
    effects = pad(s, "ok", 3.0)
    state.spoken(s, effects[0][1], None, 3.1)
    assert labels(s)[0] == "Okay" and state.to_json(s)["tree"]["level"] == 1


def test_new_question_closes_level_two(s: State) -> None:
    pad(s, "up", 1.0)
    heard(s, "Tea or coffee?", Buttons("choice", ["tea", "coffee"]), now=2.0)
    assert labels(s) == ["Tea", "Polite >", "Coffee", "Answers >", "Needs >"]
    assert state.to_json(s)["tree"]["level"] == 1


def test_open_question_gets_the_board_with_a_question_centre(s: State) -> None:
    heard(s, "What did you do today?", Buttons("open", []))
    assert labels(s)[0] == "Let me think"
    heard(s, "Hmm", None, now=2.0)  # no answers at all (failed): still the board
    assert labels(s)[0] == "Let me think"


def test_centre_is_what_was_said_last_time_to_the_same_words(s: State) -> None:
    heard(s, "What would you like?", Buttons("open", []))
    state.spoken(s, "A cup of tea, please.", None, 2.0)
    heard(s, "What would you like?", Buttons("open", []), now=3.0)
    assert labels(s)[0] == "A cup of tea, please."
    assert pad(s, "ok", 4.0) == [("speak", "A cup of tea, please.", None)]


def test_three_and_four_answers_keep_their_positions(s: State) -> None:
    heard(s, "Red, green or blue?", Buttons("choice", ["red", "green", "blue"]))
    assert labels(s) == ["Red", "Green", "Blue", "Answers >", "Needs >"]
    heard(s, "Which one?", Buttons("choice", ["a", "b", "c", "d"]), now=2.0)
    assert labels(s) == ["A", "B", "C", "D", "Answers >"]


def test_more_than_five_answers_stay_a_plain_row(s: State) -> None:
    six = ["a", "b", "c", "d", "e", "f"]
    heard(s, "Which one?", Buttons("choice", six))
    assert labels(s) == six and "slots" in state.to_json(s)["tree"]
    assert state.to_json(s)["tree"]["slots"] == []
    assert state.reduce(s, {"type": "button", "index": 5}, 2.0) == [("speak", "F", None)]


def test_counter_for_how_many(s: State) -> None:
    sugar = Buttons("scale", ["one", "none", "two", "three", "four"])
    heard(s, "How many spoons of sugar would you like?", sugar)
    assert labels(s) == ["1", "-1", "+1", "Answers >", "Needs >"]
    assert state.to_json(s)["tree"]["counter"] is True
    assert pad(s, "right", 2.0) == []  # raises, never speaks
    assert labels(s)[0] == "2"
    assert pad(s, "right", 2.05) == []  # a bounce: no second step
    assert labels(s)[0] == "2"
    assert pad(s, "ok", 2.3) == [("speak", "Two, please.", None)]
    assert s.stats.taps == 2


def test_counter_floor_and_none(s: State) -> None:
    heard(s, "How many sugars would you like?", Buttons("scale", ["one", "none", "two", "three", "four"]))
    pad(s, "left", 2.0)
    pad(s, "left", 3.0)
    assert labels(s)[0] == "0"
    assert pad(s, "ok", 4.0) == [("speak", "None, thank you.", None)]


def test_counter_without_an_offer_has_no_please(s: State) -> None:
    heard(s, "How many nights will you stay?", Buttons("scale", ["two", "one", "three", "four"]))
    pad(s, "left", 2.0)
    pad(s, "left", 3.0)
    assert labels(s)[0] == "1"  # the floor is one when none is not offered
    assert pad(s, "ok", 4.0) == [("speak", "One.", None)]


def test_other_scales_keep_their_options(s: State) -> None:
    stay = Buttons("scale", ["an hour", "a few minutes", "a couple of hours", "all day"])
    heard(s, "How long would you like to stay?", stay)
    assert labels(s) == ["An hour", "A few minutes", "A couple of hours", "All day", "Answers >"]


def test_temple_taps_walk_and_activate(s: State) -> None:
    # Left temple = nav right (next), right temple = nav ok, double = nav back.
    state.reduce(s, {"type": "nav", "dir": "right"}, 1.0)  # first press shows the focus only
    assert s.focus == state.Focus("buttons", 0)
    state.reduce(s, {"type": "nav", "dir": "right"}, 1.1)
    assert s.focus.index == 1
    assert state.reduce(s, {"type": "nav", "dir": "ok"}, 1.2) == []  # opens Polite
    assert labels(s)[0] == "Thank you"
    assert state.reduce(s, {"type": "nav", "dir": "ok"}, 1.9) == [("speak", "Thank you.", None)]
    state.reduce(s, {"type": "nav", "dir": "back"}, 2.0)  # still on level two until spoken; back closes it
    assert labels(s)[0] == "Okay"


def test_typing_takes_the_keys_as_before(s: State) -> None:
    state.reduce(s, {"type": "key", "letter": "h"}, 1.0)
    assert not state.five_way(s)
    assert pad(s, "up", 2.0) == []  # nav: focus moves, nothing opens
    assert state.to_json(s)["tree"]["level"] == 1


def test_drop_heard_returns_to_the_board(s: State) -> None:
    heard(s, "Tea or coffee?", Buttons("choice", ["tea", "coffee"]))
    state.reduce(s, {"type": "drop_heard"}, 2.0)
    assert labels(s)[0] == "Okay"


YN = {"yes": {"phrases": ["y"] * 5}, "no": {"phrases": ["n"] * 5}}


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"category": [{"name": "A", "phrases": ["x"] * 5}] * 3, **YN},
        {"category": [{"name": "A", "phrases": ["x"] * 4}] * 4, **YN},
        {"category": [{"name": "A", "phrases": ["x"] * 6}] * 4, **YN},
        {"category": [{"name": "A", "phrases": ["x"] * 4 + [""]}] * 4, **YN},
        {"category": [{"name": "A", "phrases": ["x"] * 4 + ["x" * 41]}] * 4, **YN},
        {"category": [{"name": "A", "phrases": ["x"] * 5}] * 4, "no": {"phrases": ["n"] * 5}},
    ],
)
def test_bad_phrase_files_are_refused(data: dict) -> None:
    with pytest.raises(ValueError):
        tree.parse_phrases(data)


def test_a_new_question_lifts_the_guard_of_an_earlier_back(s: State) -> None:
    pad(s, "up", 1.0)
    state.reduce(s, {"type": "nav", "dir": "back"}, 2.0)
    sugar = Buttons("scale", ["one", "none", "two", "three", "four"])
    heard(s, "How many sugars would you like?", sugar, 2.1)
    assert pad(s, "right", 2.2) == [] and labels(s)[0] == "2"


def test_a_good_file_parses() -> None:
    p = tree.parse_phrases({"category": [{"name": "A", "phrases": ["x"] * 5}] * 4, **YN})
    assert p.idle == "Okay" and len(p.categories) == 4


def test_typing_hides_the_phrase_board_and_backspace_brings_it_back(s: State) -> None:
    pad(s, "up", 1.0)  # a board category open
    state.reduce(s, {"type": "key", "letter": "i"}, 2.0)
    assert s.buttons is None and "buttons" not in state.rows(s)
    state.reduce(s, {"type": "backspace"}, 3.0)
    assert labels(s)[0] == "Okay" and state.to_json(s)["tree"]["level"] == 1


def test_typing_keeps_a_questions_own_answers(s: State) -> None:
    heard(s, "Tea or coffee?", Buttons("choice", ["tea", "coffee"]))
    state.reduce(s, {"type": "key", "letter": "t"}, 2.0)
    assert labels(s)[0] == "Tea"  # as without the tree: the answers stay above the suggestions
