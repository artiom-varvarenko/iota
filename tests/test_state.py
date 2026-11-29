from __future__ import annotations

import json

import pytest
from conftest import make_suggestion

from oneletter import text
from oneletter.state import (
    PAD,
    PAD_GUARD,
    QUICK,
    QUICK_KEEP,
    Alternatives,
    Buttons,
    Focus,
    State,
    Stats,
    Suggestion,
    Turn,
    done_speaking,
    five_way,
    new_state,
    pad_slots,
    reduce,
    rows,
    set_alternatives,
    set_buttons,
    set_suggestions,
    spoken,
    to_json,
)


def act(state: State, now: float = 0.0, **action: object) -> list[tuple]:
    return reduce(state, action, now)


def open_alternatives(state: State, s: int = 0, w: int = 1, options: tuple[str, ...] = ("want", "will")):
    act(state, type="correct", suggestion=s, word=w)
    assert set_alternatives(state, state.version, list(options))
    return state


# ---------------------------------------------------------------- basics


def test_new_state_defaults() -> None:
    s = new_state()
    assert s.heard is None and s.buttons is None and s.alternatives is None and s.focus is None
    assert s.typed == [] and s.suggestions == [] and s.history == []
    assert not s.pending and not s.listening and s.speaking is None
    assert s.version == 0
    assert s.stats == Stats(0, 0, 0, 0)
    assert s.glasses == {"driver": "sim", "connected": False, "lines": [], "scene": []}
    assert set(s.services) == {"sentence_model", "buttons_model", "stt", "tts", "offline"}


def test_new_state_does_not_share_containers() -> None:
    a, b = new_state(), new_state()
    a.typed.append("x")
    a.glasses["lines"].append("y")
    assert b.typed == [] and b.glasses["lines"] == []


def test_quick_table() -> None:
    assert [q[0] for q in QUICK] == ["yes", "no", "thanks", "hold", "sorry", "again"]
    assert QUICK[3] == ("hold", "One moment", "One moment, please.")
    assert QUICK[4] == ("sorry", "Not that", "Sorry, that is not what I meant.")
    assert QUICK[5] == ("again", "Say again", "Could you say that again, please?")


def test_stats_saved() -> None:
    assert Stats(0, 0, 0, 0).saved is None
    assert Stats(keys=8, taps=2, chars_spoken=40, sentences=1).saved == pytest.approx(0.75)


def test_to_json_shape_and_serialisable(typed_state, with_buttons) -> None:
    s = with_buttons()
    typed_state()
    open_alternatives(s)
    spoken_state = new_state()
    spoken(spoken_state, "Hi.", None, 2.0)
    for st in (new_state(), s, spoken_state):
        data = to_json(st)
        assert json.loads(json.dumps(data)) == data
        assert set(data) == {
            "heard", "listening", "buttons", "typed", "suggestions", "pending", "alternatives", "focus",
            "speaking", "history", "stats", "version", "glasses", "services", "timing",
        }  # fmt: skip
        assert data["timing"] == dict.fromkeys(
            ("suggest_ms", "alternatives_ms", "buttons_ms", "speak_ms", "glasses_ms", "heard_ms")
        )
        assert data["glasses"]["scene"] == []
        assert set(data["stats"]) == {"keys", "taps", "chars_spoken", "sentences", "saved"}
    data = to_json(s)
    assert data["heard"]["text"] == "Tea or coffee?"
    assert data["buttons"] == {"kind": "choice", "options": ["tea", "coffee"], "pad": ["ok", "right"]}
    assert data["suggestions"][0] == {
        "words": "i would like a cup of tea please".split(),
        "text": "I would like a cup of tea please.",
        "source": "model",
    }
    assert data["alternatives"] == {"suggestion": 0, "word": 1, "options": ["want", "will"], "pending": False}
    assert data["focus"] == {"row": "alternatives", "index": 0}
    assert data["history"][0]["who"] == "other"
    assert to_json(spoken_state)["stats"]["saved"] == pytest.approx(1 - 0 / 3)


def test_to_json_is_a_copy(typed_state) -> None:
    s = typed_state()
    data = to_json(s)
    data["typed"].append("z")
    assert "z" not in s.typed


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize(
    "action",
    [
        "key",
        None,
        [],
        {},
        {"type": "nope"},
        {"type": 3},
        {"type": "key"},
        {"type": "key", "letter": ""},
        {"type": "key", "letter": "ab"},
        {"type": "key", "letter": "1"},
        {"type": "key", "letter": "é"},
        {"type": "key", "letter": 5},
        {"type": "word"},
        {"type": "word", "text": 7},
        {"type": "word", "text": ""},
        {"type": "word", "text": "   "},
        {"type": "word", "text": "!!!"},
        {"type": "word", "text": "two words"},
        {"type": "word", "text": "x" * 25},
        {"type": "word", "text": "x" * 101},
        {"type": "choose"},
        {"type": "choose", "index": 0},
        {"type": "choose", "index": "0"},
        {"type": "choose", "index": True},
        {"type": "button", "index": 0},
        {"type": "quick"},
        {"type": "quick", "id": "maybe"},
        {"type": "quick", "id": ["yes"]},
        {"type": "correct", "suggestion": 0, "word": 0},
        {"type": "alt", "index": 0},
        {"type": "nav"},
        {"type": "nav", "dir": "sideways"},
        {"type": "heard"},
        {"type": "heard", "text": ""},
        {"type": "heard", "text": "x" * 301},
        {"type": "heard", "text": None},
        {"type": "drop_heard", "at": "5.0"},
        {"type": "drop_heard", "at": True},
        {"type": "drop_heard", "at": [5.0]},
        {"type": "listen"},
        {"type": "listen", "on": 1},
        {"type": "listen", "on": "true"},
        {"type": "speak", "text": ""},
        {"type": "speak", "text": "x" * 301},
    ],
)
def test_malformed_actions_raise(state: State, action: object) -> None:
    before = to_json(state)
    with pytest.raises(ValueError):
        reduce(state, action, 0.0)  # type: ignore[arg-type]
    assert to_json(state) == before


@pytest.mark.parametrize(
    "action",
    [
        {"type": "choose", "index": 3},
        {"type": "choose", "index": -1},
        {"type": "correct", "suggestion": 0, "word": 8},
        {"type": "correct", "suggestion": 3, "word": 0},
        {"type": "correct", "suggestion": 0},
        {"type": "button", "index": 0},
    ],
)
def test_out_of_range_raises(typed_state, action: dict) -> None:
    s = typed_state()
    with pytest.raises(ValueError):
        reduce(s, action, 0.0)


def test_alt_index_out_of_range(typed_state) -> None:
    s = open_alternatives(typed_state())
    with pytest.raises(ValueError):
        act(s, type="alt", index=2)


def test_alt_while_pending_has_no_options(typed_state) -> None:
    s = typed_state()
    act(s, type="correct", suggestion=0, word=1)
    with pytest.raises(ValueError):
        act(s, type="alt", index=0)


def test_heard_and_speak_accept_limits(state: State) -> None:
    act(state, type="heard", text="x" * 300)
    assert act(state, type="speak", text="y" * 300) == [("speak", "y" * 300, None)]


# ---------------------------------------------------------------- typing


def test_key(state: State) -> None:
    effects = act(state, type="key", letter="I")
    assert effects == [("suggest",)]
    assert state.typed == ["i"]
    assert state.stats.keys == 1
    assert state.pending
    assert state.version == 1


def test_key_closes_alternatives(typed_state) -> None:
    s = open_alternatives(typed_state())
    act(s, type="key", letter="x")
    assert s.alternatives is None
    assert s.focus is not None and s.focus.row != "alternatives"


def test_key_ignored_past_max_tokens(state: State) -> None:
    for _ in range(text.MAX_TOKENS):
        act(state, type="key", letter="a")
    version, keys = state.version, state.stats.keys
    assert act(state, type="key", letter="b") == []
    assert act(state, type="word", text="tea") == []
    assert len(state.typed) == text.MAX_TOKENS
    assert (state.version, state.stats.keys) == (version, keys)


def test_word(state: State) -> None:
    assert act(state, type="word", text=" Coffee! ") == [("suggest",)]
    assert state.typed == ["coffee"]
    assert state.stats.keys == 6
    assert state.pending and state.version == 1


def test_word_of_one_char_is_a_locked_word(state: State) -> None:
    # Decision 1: a one-letter word typed in full is the whole word, stored in upper case.
    act(state, type="word", text="a")
    assert state.typed == ["A"] and not text.is_letter(state.typed[0])
    assert state.stats.keys == 1
    act(state, type="key", letter="b")
    assert state.typed == ["A", "b"] and text.is_letter(state.typed[1])


def test_word_while_correcting_locks_one_letter_words(typed_state) -> None:
    s = typed_state("iwt", ("i want tea", "i would try", "i will take"))
    open_alternatives(s, 0, 1, ("would", "will"))
    act(s, type="word", text="i")  # odd, but the word typed replaces "want"
    assert s.typed == ["I", "I", "t"]


def test_timing_is_sent_as_ints_or_none() -> None:
    s = new_state()
    s.timing["suggest_ms"] = 412.7
    s.timing["heard_ms"] = 980
    s.timing["speak_ms"] = "x"  # never sent as anything but an int or None
    data = to_json(s)["timing"]
    assert data["suggest_ms"] == 412 and data["heard_ms"] == 980
    assert data["speak_ms"] is None and data["glasses_ms"] is None


def test_scene_is_sent_with_the_glasses() -> None:
    s = new_state()
    s.glasses["scene"] = [{"t": "fill", "x": 0, "y": 0, "w": 640, "h": 200, "level": 0}]
    assert to_json(s)["glasses"]["scene"] == s.glasses["scene"]
    del s.glasses["scene"]
    assert to_json(s)["glasses"]["scene"] == []


def test_correction_locks_i_and_a(typed_state) -> None:
    # "i w l a c o t p": correcting "cup" keeps "i" and "a" as the words shown, never as first letters,
    # so the re-formed sentence cannot turn "I" into "is" or "a" into "an".
    s = typed_state()
    open_alternatives(s, 0, 4, ("cake", "can"))
    act(s, type="alt", index=1)
    assert s.typed == ["I", "would", "like", "A", "can", "o", "t", "p"]
    assert text.matches(s.typed, "i would like a can of tea please".split())
    assert not text.matches(s.typed, "is would like an can of tea please".split())
    assert text.user_message(None, s.typed).endswith("Typed: i would like a can o t p")


def test_alt_to_a_one_letter_word_is_locked(typed_state) -> None:
    s = typed_state("iwlac", ("i would like an cake", "i will love all cats", "i was late at class"))
    open_alternatives(s, 0, 3, ("a", "any"))
    act(s, type="alt", index=0)
    assert s.typed == ["I", "would", "like", "A", "c"]


def test_word_while_correcting_replaces_the_corrected_word(typed_state) -> None:
    s = typed_state("amolp", ("add milk or lunch please", "a man on long pay", "ask me or leave please"))
    open_alternatives(s, 0, 3, ("less", "lime", "later"))
    keys, taps, version = s.stats.keys, s.stats.taps, s.version
    assert act(s, type="word", text="lemon") == [("suggest",)]
    assert s.typed == ["add", "milk", "or", "lemon", "p"]
    assert len(s.typed) == 5
    assert s.alternatives is None and s.pending and s.focus is None
    assert s.stats.keys == keys + 5 and s.stats.taps == taps
    assert s.version == version + 1


def test_word_while_alternatives_pending_replaces_too(typed_state) -> None:
    s = typed_state("amolp", ("add milk or lunch please", "a man on long pay", "ask me or leave please"))
    act(s, type="correct", suggestion=0, word=3)
    act(s, type="word", text="lemon")
    assert s.typed == ["add", "milk", "or", "lemon", "p"] and s.alternatives is None


def test_key_while_correcting_still_appends(typed_state) -> None:
    s = open_alternatives(typed_state("iwl", ("i would like", "i want lemonade", "i will leave")))
    act(s, type="key", letter="t")
    assert s.typed == ["i", "w", "l", "t"] and s.alternatives is None


@pytest.mark.parametrize("letter", ["\u0130", "\u212a", "\u00e9", "1"])
def test_key_rejects_letters_outside_a_to_z(state: State, letter: str) -> None:
    with pytest.raises(ValueError):
        act(state, type="key", letter=letter)
    assert state.typed == [] and state.stats.keys == 0


def test_key_accepts_upper_case(state: State) -> None:
    act(state, type="key", letter="Q")
    assert state.typed == ["q"]


def test_word_restores_contraction(state: State) -> None:
    act(state, type="word", text="dont")
    assert state.typed == ["don't"]


def test_backspace_with_tokens_left(typed_state) -> None:
    s = typed_state("iw")
    version = s.version
    assert act(s, type="backspace") == [("suggest",)]
    assert s.typed == ["i"] and s.pending and s.version == version + 1


def test_backspace_last_token_clears_suggestions(typed_state) -> None:
    s = typed_state("i", ("i",))
    assert act(s, type="backspace") == []
    assert s.typed == [] and s.suggestions == [] and not s.pending
    assert s.focus is None


def test_backspace_when_empty(state: State) -> None:
    assert act(state, type="backspace") == []
    assert state.version == 0


def test_backspace_does_not_count_keys(typed_state) -> None:
    s = typed_state("iw")
    act(s, type="backspace")
    assert s.stats.keys == 2


def test_clear(typed_state) -> None:
    s = open_alternatives(typed_state())
    version = s.version
    assert act(s, type="clear") == []
    assert s.typed == [] and s.suggestions == [] and s.alternatives is None and not s.pending
    assert s.version == version + 1
    assert s.focus is None


# ---------------------------------------------------------------- choosing


def test_choose(typed_state) -> None:
    s = typed_state()
    taps = s.stats.taps
    effects = act(s, type="choose", index=1)
    words = "i want lots and cups of tea please".split()
    assert effects == [("speak", "I want lots and cups of tea please.", words)]
    assert s.stats.taps == taps + 1
    assert s.typed  # nothing changes until the voice starts


def test_button_label_upper_cases_first_letter(with_buttons) -> None:
    s = with_buttons("choice", ("tea", "blue shirt"))
    assert act(s, type="button", index=1) == [("speak", "Blue shirt", None)]
    assert s.stats.taps == 1


def test_button_yes_no(with_buttons) -> None:
    s = with_buttons("yes_no", ("yes", "no"), "Do you want tea?")
    assert act(s, type="button", index=0) == [("speak", "Yes", None)]


@pytest.mark.parametrize(("qid", "label", "said"), QUICK)
def test_quick(state: State, qid: str, label: str, said: str) -> None:
    assert act(state, type="quick", id=qid) == [("speak", said, None, qid in QUICK_KEEP)]
    assert state.stats.taps == 1


def test_quick_keep_set() -> None:
    assert QUICK_KEEP == {"hold", "again"}


@pytest.mark.parametrize("qid", ["hold", "again"])
def test_holding_the_turn_keeps_what_is_composed(typed_state, with_buttons, qid: str) -> None:
    s = with_buttons()
    typed_state("iwl", ("i would like", "i want lemonade", "i will leave"))
    s.focus = Focus("buttons", 1)
    s.pending = True  # a re-rank still running must still be able to land
    before = to_json(s)
    heard_version = s.heard_version
    (effect,) = act(s, type="quick", id=qid)
    assert effect[3] is True
    spoken(s, effect[1], effect[2], 5.0, keep=effect[3])
    after = to_json(s)
    for key in ("typed", "suggestions", "buttons", "alternatives", "focus", "pending", "version"):
        assert after[key] == before[key], key
    assert s.heard_version == heard_version
    assert s.history[-1] == Turn("me", effect[1], 5.0)
    assert s.speaking == effect[1]
    assert s.stats.sentences == 1 and s.stats.chars_spoken == len(effect[1])
    assert set_suggestions(s, s.version, [make_suggestion("i would love")])
    assert set_buttons(s, s.version, Buttons("choice", ["tea", "coffee"]))


@pytest.mark.parametrize("qid", ["yes", "no", "thanks", "sorry"])
def test_answering_quick_replies_still_clear(typed_state, with_buttons, qid: str) -> None:
    s = with_buttons()
    typed_state("iwl", ("i would like", "i want lemonade", "i will leave"))
    version = s.version
    (effect,) = act(s, type="quick", id=qid)
    assert effect[3] is False
    spoken(s, effect[1], effect[2], 5.0, keep=effect[3])
    assert s.typed == [] and s.suggestions == [] and s.buttons is None and s.focus is None
    assert s.version == version + 1


def test_speak_free_text(state: State) -> None:
    assert act(state, type="speak", text="  My name is Sam  ") == [("speak", "My name is Sam", None)]
    assert state.stats.keys == len("My name is Sam")


# ---------------------------------------------------------------- correcting a word


def test_correct_opens_pending_alternatives(typed_state) -> None:
    s = typed_state()
    taps, version = s.stats.taps, s.version
    assert act(s, type="correct", suggestion=0, word=1) == [("alternatives", 0, 1)]
    assert s.alternatives == Alternatives(0, 1, [], True)
    assert s.focus == Focus("alternatives", 0)
    assert s.stats.taps == taps + 1
    assert s.version == version
    assert rows(s) == ["alternatives"]


def test_set_alternatives_fills_options(typed_state) -> None:
    s = typed_state()
    act(s, type="correct", suggestion=0, word=1)
    assert set_alternatives(s, s.version, ["want", "will", "wish"])
    assert s.alternatives == Alternatives(0, 1, ["want", "will", "wish"], False)
    assert s.focus == Focus("alternatives", 0)


def test_set_alternatives_stale(typed_state) -> None:
    s = typed_state()
    act(s, type="correct", suggestion=0, word=1)
    old = s.version
    act(s, type="key", letter="x")
    assert not set_alternatives(s, old, ["want"])
    assert s.alternatives is None


def test_set_alternatives_when_closed(typed_state) -> None:
    s = typed_state()
    assert not set_alternatives(s, s.version, ["want"])
    assert s.alternatives is None


def test_alt_replaces_tokens(typed_state) -> None:
    s = typed_state()
    s.typed[6] = "tea"  # a whole word typed after the corrected position stays as typed
    open_alternatives(s, 0, 2, ("love", "loathe"))
    version, taps = s.version, s.stats.taps
    assert act(s, type="alt", index=0) == [("suggest",)]
    assert s.typed == ["I", "would", "love", "a", "c", "o", "tea", "p"]
    assert s.alternatives is None
    assert s.pending
    assert s.version == version + 1
    assert s.stats.taps == taps + 1


def test_alt_on_first_word(typed_state) -> None:
    s = typed_state("wt", ("what time", "where to"))
    open_alternatives(s, 1, 0, ("why", "who"))
    act(s, type="alt", index=1)
    assert s.typed == ["who", "t"]


def test_alt_on_last_word_uses_other_suggestion(typed_state) -> None:
    s = typed_state()
    open_alternatives(s, 2, 7, ("please", "probably"))
    act(s, type="alt", index=1)
    assert s.typed == "I will leave A can of tuna probably".split()


def test_alt_result_is_stale_after_new_suggestions(typed_state) -> None:
    s = open_alternatives(typed_state())
    old = s.version
    act(s, type="alt", index=0)
    assert not set_suggestions(s, old, [make_suggestion("i would")])
    assert set_suggestions(s, s.version, [make_suggestion("i want like a cup of tea please")])


# ---------------------------------------------------------------- heard, listen


def test_heard(typed_state) -> None:
    s = typed_state("iw")
    s.buttons = Buttons("yes_no", ["yes", "no"])
    version = s.version
    effects = act(s, 5.0, type="heard", text="  Tea or coffee?  ")
    assert effects == [("buttons", "Tea or coffee?"), ("suggest",)]
    assert s.heard is not None and (s.heard.text, s.heard.at) == ("Tea or coffee?", 5.0)
    assert s.history[-1].who == "other" and s.history[-1].text == "Tea or coffee?"
    assert s.buttons is None
    assert s.version == version + 1
    assert s.pending


def test_heard_with_nothing_typed(state: State) -> None:
    assert act(state, type="heard", text="Hello") == [("buttons", "Hello")]
    assert not state.pending


def test_heard_closes_alternatives(typed_state) -> None:
    s = open_alternatives(typed_state())
    act(s, type="heard", text="Sorry?")
    assert s.alternatives is None


def test_drop_heard_forgets_the_line_and_resuggests_from_the_letters(typed_state) -> None:
    s = typed_state("tcp")
    act(s, 5.0, type="heard", text="Would you like the bill?")
    assert set_buttons(s, s.version, Buttons("yes_no", ["yes", "no"]))
    assert set_suggestions(s, s.version, [make_suggestion("the check please")])
    version, stats = s.version, Stats(**vars(s.stats))
    effects = act(s, 6.0, type="drop_heard", at=5.0)
    assert effects == [("suggest",)]  # from the letters alone; never a speak effect
    assert s.heard is None and s.buttons is None
    assert all(t.text != "Would you like the bill?" for t in s.history)
    assert s.typed == ["t", "c", "p"] and s.pending
    assert s.version == version + 1 and s.heard_version == s.version
    assert s.stats == stats  # not counted as a key or a tap of the user's sentence
    with pytest.raises(ValueError):
        act(s, type="choose", index=0)  # the old list belongs to the dropped line until the new one lands


def test_drop_heard_with_nothing_typed_takes_down_the_buttons(state: State) -> None:
    act(state, 2.0, type="heard", text="Tea or coffee?")
    assert set_buttons(state, state.version, Buttons("choice", ["tea", "coffee"]))
    assert state.focus == Focus("buttons", 0)
    assert act(state, type="drop_heard") == []  # `at` is optional
    assert state.heard is None and state.buttons is None and not state.pending
    assert state.focus is None and rows(state) == ["quick"]
    assert to_json(state)["heard"] is None


def test_buttons_for_a_dropped_line_never_land(state: State) -> None:
    act(state, 2.0, type="heard", text="Tea or coffee?")
    asked = state.version
    act(state, type="drop_heard", at=2.0)
    assert not set_buttons(state, asked, Buttons("choice", ["tea", "coffee"]))
    assert state.buttons is None


def test_drop_heard_keeps_a_newer_line(state: State) -> None:
    act(state, 2.0, type="heard", text="Tea?")
    act(state, 3.0, type="heard", text="Or coffee?")
    before = to_json(state)
    with pytest.raises(ValueError, match="newer"):
        act(state, type="drop_heard", at=2.0)  # the page saw the older line
    assert to_json(state) == before


def test_drop_heard_twice_or_with_nothing_heard_does_nothing(state: State) -> None:
    before = to_json(state)
    assert act(state, type="drop_heard") == []
    assert to_json(state) == before
    act(state, 2.0, type="heard", text="Hello")
    act(state, type="drop_heard", at=2.0)
    after = to_json(state)
    assert act(state, type="drop_heard", at=2.0) == []
    assert to_json(state) == after


def test_drop_heard_removes_only_its_own_turn(state: State) -> None:
    act(state, 1.0, type="heard", text="Hello")
    spoken(state, "Hi.", None, 1.5)
    done_speaking(state)
    act(state, 2.0, type="heard", text="Hello")
    act(state, type="drop_heard", at=2.0)
    assert [(t.who, t.text, t.at) for t in state.history] == [("other", "Hello", 1.0), ("me", "Hi.", 1.5)]


def test_drop_heard_closes_alternatives(typed_state) -> None:
    s = typed_state()
    act(s, 4.0, type="heard", text="Sorry?")
    assert set_suggestions(s, s.version, [make_suggestion("i would like a cup of tea please")])
    open_alternatives(s)
    act(s, type="drop_heard", at=4.0)
    assert s.alternatives is None


def test_history_keeps_last_40(state: State) -> None:
    for i in range(45):
        act(state, float(i), type="heard", text=f"line {i}")
    assert len(state.history) == 40
    assert state.history[0].text == "line 5" and state.history[-1].text == "line 44"


@pytest.mark.parametrize("on", [True, False])
def test_listen(state: State, on: bool) -> None:
    assert act(state, type="listen", on=on) == [("listen", on)]
    assert state.listening is on


# ---------------------------------------------------------------- set_* helpers


def test_set_suggestions_current(state: State) -> None:
    act(state, type="key", letter="h")
    assert set_suggestions(state, state.version, [make_suggestion("hello"), make_suggestion("hi", "phrase")])
    assert [g.text for g in state.suggestions] == ["Hello.", "Hi."]
    assert not state.pending
    assert state.focus == Focus("suggestions", 0)


def test_set_suggestions_stale(state: State) -> None:
    act(state, type="key", letter="h")
    old = state.version
    act(state, type="key", letter="t")
    assert not set_suggestions(state, old, [make_suggestion("hello")])
    assert state.suggestions == [] and state.pending


def test_set_suggestions_empty_keeps_focus_valid(typed_state) -> None:
    s = typed_state()
    act(s, type="key", letter="x")
    assert set_suggestions(s, s.version, [])
    assert s.suggestions == [] and not s.pending
    assert s.focus is None


def test_set_suggestions_closes_alternatives(typed_state) -> None:
    s = typed_state()
    act(s, type="correct", suggestion=2, word=1)
    assert set_suggestions(s, s.version, [make_suggestion("i would like a cup of tea please")])
    assert s.alternatives is None
    assert s.focus == Focus("suggestions", 0)


def test_set_buttons_focuses_first_button_when_nothing_typed(state: State) -> None:
    act(state, type="heard", text="Tea or coffee?")
    assert set_buttons(state, state.version, Buttons("choice", ["tea", "coffee"]))
    assert state.focus == Focus("buttons", 0)


def test_set_buttons_does_not_steal_focus_while_typing(typed_state) -> None:
    s = typed_state()
    act(s, type="heard", text="Tea or coffee?")
    s.focus = Focus("suggestions", 1)
    assert set_buttons(s, s.version, Buttons("choice", ["tea", "coffee"]))
    assert s.focus == Focus("suggestions", 1)


def test_set_buttons_survives_typing_but_not_new_heard(state: State) -> None:
    act(state, type="heard", text="Tea or coffee?")
    asked = state.version
    act(state, type="key", letter="t")
    assert set_buttons(state, asked, Buttons("choice", ["tea", "coffee"]))
    act(state, type="heard", text="Milk?")
    assert not set_buttons(state, asked, Buttons("choice", ["tea", "coffee"]))
    assert state.buttons is None


def test_set_buttons_stale_after_spoken(state: State) -> None:
    act(state, type="heard", text="Tea?")
    asked = state.version
    spoken(state, "Yes.", None, 2.0)
    assert not set_buttons(state, asked, Buttons("yes_no", ["yes", "no"]))


def test_set_buttons_future_version_rejected(state: State) -> None:
    assert not set_buttons(state, state.version + 1, Buttons("yes_no", ["yes", "no"]))


def test_set_buttons_open_or_none(state: State) -> None:
    act(state, type="heard", text="Tell me about your day")
    assert set_buttons(state, state.version, Buttons("open", []))
    assert state.focus is None
    assert set_buttons(state, state.version, None)
    assert state.buttons is None


# ---------------------------------------------------------------- spoken


def test_spoken_resets(typed_state, with_buttons) -> None:
    s = with_buttons()
    typed_state()
    open_alternatives(s)
    keys, taps = s.stats.keys, s.stats.taps
    version = s.version
    spoken(s, "I would like a cup of tea please.", "i would like a cup of tea please".split(), 9.0)
    assert s.history[-1] == Turn("me", "I would like a cup of tea please.", 9.0)
    assert s.stats.chars_spoken == len("I would like a cup of tea please.")
    assert s.stats.sentences == 1
    assert (s.stats.keys, s.stats.taps) == (keys, taps)
    assert s.typed == [] and s.suggestions == [] and s.alternatives is None and s.buttons is None
    assert s.focus is None and not s.pending
    assert s.speaking == "I would like a cup of tea please."
    assert s.version == version + 1
    assert s.heard is not None  # what was heard stays on show
    done_speaking(s)
    assert s.speaking is None


def test_spoken_makes_pending_suggestions_stale(typed_state) -> None:
    s = typed_state()
    old = s.version
    spoken(s, "Yes.", None, 1.0)
    assert not set_suggestions(s, old, [make_suggestion("i would like a cup of tea please")])
    assert s.suggestions == []


def test_saved_after_a_sentence(typed_state) -> None:
    s = typed_state()
    act(s, type="choose", index=0)
    said = s.suggestions[0].text
    spoken(s, said, s.suggestions[0].words, 1.0)
    assert to_json(s)["stats"]["saved"] == pytest.approx(1 - 9 / len(said))


# ---------------------------------------------------------------- focus rules


def test_rows_order(typed_state, with_buttons) -> None:
    s = new_state()
    assert rows(s) == ["quick"]
    s = with_buttons()
    assert rows(s) == ["buttons", "quick"]
    typed_state()
    assert rows(s) == ["buttons", "suggestions", "quick"]
    s.buttons = Buttons("open", ["x"])
    assert rows(s) == ["suggestions", "quick"]
    s.buttons = Buttons("yes_no", [])
    assert rows(s) == ["suggestions", "quick"]
    act(s, type="correct", suggestion=0, word=0)
    assert rows(s) == ["alternatives"]


def test_first_nav_only_shows_focus(state: State) -> None:
    assert act(state, type="nav", dir="ok") == []
    assert state.focus == Focus("quick", 0)
    assert state.stats.taps == 0


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
def test_first_move_focuses_top_row(typed_state, with_buttons, direction: str) -> None:
    s = with_buttons()
    typed_state()
    s.focus = None
    act(s, type="nav", dir=direction)
    assert s.focus == Focus("buttons", 0)


def test_left_right_wrap_in_quick(state: State) -> None:
    act(state, type="nav", dir="right")  # shows the focus
    act(state, type="nav", dir="left")
    assert state.focus == Focus("quick", len(QUICK) - 1)
    act(state, type="nav", dir="right")
    assert state.focus == Focus("quick", 0)
    act(state, type="nav", dir="right")
    assert state.focus == Focus("quick", 1)


def test_left_right_wrap_in_suggestions(typed_state) -> None:
    s = typed_state()
    assert s.focus == Focus("suggestions", 0)
    act(s, type="nav", dir="left")
    assert s.focus == Focus("suggestions", 2)
    act(s, type="nav", dir="right")
    assert s.focus == Focus("suggestions", 0)


def test_left_right_wrap_in_buttons(with_buttons) -> None:
    s = with_buttons()
    act(s, type="nav", dir="right")
    assert s.focus == Focus("buttons", 1)
    act(s, type="nav", dir="right")
    assert s.focus == Focus("buttons", 0)


def test_left_right_wrap_in_alternatives(typed_state) -> None:
    s = open_alternatives(typed_state(), options=("want", "will", "wish"))
    act(s, type="nav", dir="left")
    assert s.focus == Focus("alternatives", 2)
    act(s, type="nav", dir="right")
    assert s.focus == Focus("alternatives", 0)


def test_left_right_while_alternatives_pending(typed_state) -> None:
    s = typed_state()
    act(s, type="correct", suggestion=0, word=1)
    act(s, type="nav", dir="right")
    assert s.focus == Focus("alternatives", 0)
    assert act(s, type="nav", dir="ok") == []


def test_up_down_with_all_rows(typed_state, with_buttons) -> None:
    s = with_buttons()
    typed_state()
    s.focus = Focus("quick", 5)
    act(s, type="nav", dir="up")
    assert s.focus == Focus("suggestions", 2)  # index kept in range
    act(s, type="nav", dir="up")
    assert s.focus == Focus("buttons", 1)
    act(s, type="nav", dir="up")
    assert s.focus == Focus("buttons", 1)  # top row: stays
    act(s, type="nav", dir="down")
    assert s.focus == Focus("suggestions", 1)
    act(s, type="nav", dir="down")
    assert s.focus == Focus("quick", 1)
    act(s, type="nav", dir="down")
    assert s.focus == Focus("quick", 1)  # bottom row: stays


def test_up_down_without_buttons(typed_state) -> None:
    s = typed_state()
    act(s, type="nav", dir="up")
    assert s.focus == Focus("suggestions", 0)
    act(s, type="nav", dir="down")
    assert s.focus == Focus("quick", 0)
    act(s, type="nav", dir="up")
    assert s.focus == Focus("suggestions", 0)


def test_up_down_without_suggestions(with_buttons) -> None:
    s = with_buttons()
    act(s, type="nav", dir="right")
    act(s, type="nav", dir="down")
    assert s.focus == Focus("quick", 1)
    act(s, type="nav", dir="up")
    assert s.focus == Focus("buttons", 1)


def test_up_down_with_only_quick(state: State) -> None:
    state.focus = Focus("quick", 3)
    act(state, type="nav", dir="up")
    assert state.focus == Focus("quick", 3)
    act(state, type="nav", dir="down")
    assert state.focus == Focus("quick", 3)


def test_up_down_with_alternatives_open(typed_state, with_buttons) -> None:
    s = with_buttons()
    typed_state()
    open_alternatives(s)
    act(s, type="nav", dir="right")
    act(s, type="nav", dir="down")
    assert s.focus == Focus("alternatives", 1)
    act(s, type="nav", dir="up")
    assert s.focus == Focus("alternatives", 1)


def test_focus_on_vanished_row_resets(typed_state) -> None:
    s = typed_state()
    s.focus = Focus("buttons", 0)
    act(s, type="nav", dir="right")
    assert s.focus == Focus("suggestions", 0)


def test_ok_on_suggestion(typed_state) -> None:
    s = typed_state()
    act(s, type="nav", dir="right")
    effects = act(s, type="nav", dir="ok")
    assert effects == [("speak", s.suggestions[1].text, s.suggestions[1].words)]
    assert s.stats.taps == 1


def test_ok_on_button(with_buttons) -> None:
    s = with_buttons()
    act(s, type="nav", dir="right")
    assert act(s, type="nav", dir="ok") == [("speak", "Coffee", None)]
    assert s.stats.taps == 1


def test_ok_on_quick(state: State) -> None:
    state.focus = Focus("quick", 3)
    assert act(state, type="nav", dir="ok") == [("speak", "One moment, please.", None, True)]
    assert state.stats.taps == 1


def test_ok_on_alternative(typed_state) -> None:
    s = open_alternatives(typed_state())
    act(s, type="nav", dir="right")
    assert act(s, type="nav", dir="ok") == [("suggest",)]
    assert s.typed[:2] == ["I", "will"]
    assert s.alternatives is None
    assert s.focus is None  # not on the uncorrected sentence; the re-formed list takes it when it arrives
    assert set_suggestions(s, s.version, [make_suggestion("i will like a cup of tea please")])
    assert s.focus == Focus("suggestions", 0)


def test_ok_after_a_key_does_not_speak_the_old_suggestion(typed_state) -> None:
    s = typed_state("iaf", ("i am fine", "i am free", "i ask for"))
    assert s.focus == Focus("suggestions", 0)
    act(s, type="key", letter="t")
    with pytest.raises(ValueError):
        act(s, type="nav", dir="ok")
    assert s.typed == ["i", "a", "f", "t"] and s.stats.taps == 0


def test_ok_after_alt_before_new_suggestions_does_not_speak(typed_state) -> None:
    s = typed_state("iwc", ("i want coffee", "i would come", "i was cold"))
    open_alternatives(s, 0, 2, ("cup", "cake"))
    act(s, type="nav", dir="ok")  # takes "cup"
    assert s.typed == ["I", "want", "cup"] and s.pending
    taps = s.stats.taps
    assert act(s, type="nav", dir="ok") == []  # the focus was dropped: this press only shows it
    with pytest.raises(ValueError):  # the next one lands on the old "I want coffee." and must not speak it
        act(s, type="nav", dir="ok")
    with pytest.raises(ValueError):
        act(s, type="choose", index=0)
    assert s.typed == ["I", "want", "cup"] and s.stats.taps == taps


def test_ok_while_pending_does_not_speak(typed_state) -> None:
    s = typed_state("iwl", ("i would like", "i want lemonade", "i will leave"))
    act(s, type="key", letter="a")
    assert s.pending and s.focus == Focus("suggestions", 0)
    with pytest.raises(ValueError):
        act(s, type="nav", dir="ok")
    assert s.typed == ["i", "w", "l", "a"]


def test_choose_while_rerank_after_heard_is_refused_until_it_lands(typed_state) -> None:
    s = typed_state("iwl", ("i would like", "i want lemonade", "i will leave"))
    act(s, type="heard", text="Anything else?")
    assert s.pending
    with pytest.raises(ValueError):
        act(s, type="choose", index=0)
    assert set_suggestions(s, s.version, [make_suggestion("i would like")])
    assert act(s, type="choose", index=0) == [("speak", "I would like.", ["i", "would", "like"])]


def test_choose_refuses_a_suggestion_that_does_not_fit(typed_state) -> None:
    s = typed_state("iwl", ("i would like", "i want lemonade", "i will leave"))
    s.typed.append("a")  # typing moved on without `pending` (defensive)
    with pytest.raises(ValueError):
        act(s, type="choose", index=0)
    assert s.stats.taps == 0


def test_back_closes_alternatives_and_returns_to_suggestion(typed_state) -> None:
    s = open_alternatives(typed_state(), s=2, w=1)
    typed = list(s.typed)
    assert act(s, type="nav", dir="back") == []
    assert s.alternatives is None
    assert s.typed == typed
    assert s.focus == Focus("suggestions", 2)


def test_back_removes_last_token(typed_state) -> None:
    s = typed_state()
    assert act(s, type="nav", dir="back") == [("suggest",)]
    assert s.typed == list("iwlacot")


def test_back_removes_only_token(typed_state) -> None:
    s = typed_state("y", ("yes",))
    assert act(s, type="nav", dir="back") == []
    assert s.typed == [] and s.suggestions == []


def test_back_does_nothing_when_empty(state: State) -> None:
    before = to_json(state)
    assert act(state, type="nav", dir="back") == []
    assert to_json(state) == before


def test_focus_index_clamped_when_row_shrinks(typed_state) -> None:
    s = typed_state()
    s.focus = Focus("suggestions", 2)
    act(s, type="key", letter="x")
    assert set_suggestions(s, s.version, [make_suggestion("i would like a cup of tea please xx")])
    assert s.focus == Focus("suggestions", 0)


def test_suggestion_dataclass_fields() -> None:
    g = Suggestion(["hi"], "Hi.", "phrase")
    assert (g.words, g.text, g.source) == (["hi"], "Hi.", "phrase")


# ---------------------------------------------------------------- the five-way pad (a five-button remote)


def asked(state: State, options: list[str], kind: str = "scale", now: float = 1.0) -> State:
    act(state, now, type="heard", text="How many spoons of sugar would you like?")
    assert set_buttons(state, state.version, Buttons(kind, list(options)))
    return state


SUGAR = ["one", "none", "two", "three", "four"]


def test_pad_slots_centre_first() -> None:
    assert PAD == ("ok", "left", "right", "up", "down")
    assert pad_slots(0) == [] and pad_slots(6) == []
    assert pad_slots(1) == ["ok"]
    assert pad_slots(2) == ["ok", "right"]  # "Yes" in the centre, "No" to its right: still reads in order
    assert pad_slots(3) == ["ok", "left", "right"]
    assert pad_slots(5) == list(PAD)


@pytest.mark.parametrize(
    ("key", "said"), [("ok", "One"), ("left", "None"), ("right", "Two"), ("up", "Three"), ("down", "Four")]
)
def test_pad_key_says_the_option_in_that_position(state: State, key: str, said: str) -> None:
    asked(state, SUGAR)
    assert five_way(state)
    assert act(state, 2.0, type="pad", dir=key) == [("speak", said, None)]
    assert state.stats.taps == 1  # one press, one answer
    assert state.focus == Focus("buttons", SUGAR.index(said.lower()))


def test_pad_on_an_empty_position_does_nothing(state: State) -> None:
    asked(state, ["yes", "no"], kind="yes_no")
    before = to_json(state)
    for key in ("left", "up", "down"):
        assert act(state, 2.0, type="pad", dir=key) == []
    assert to_json(state) == before
    assert act(state, 2.0, type="pad", dir="right") == [("speak", "No", None)]


def test_a_second_pick_within_the_guard_is_ignored(state: State) -> None:
    asked(state, SUGAR)
    assert act(state, 2.0, type="pad", dir="ok") == [("speak", "One", None)]
    # The key repeats or bounces before the voice has started (the buttons are still there): no second answer.
    assert act(state, 2.0 + PAD_GUARD / 2, type="pad", dir="ok") == []
    assert act(state, 2.0 + PAD_GUARD / 2, type="pad", dir="left") == []
    assert state.stats.taps == 1
    assert act(state, 2.0 + PAD_GUARD, type="pad", dir="left") == [("speak", "None", None)]


def test_pad_is_nav_while_typing(typed_state) -> None:
    s = typed_state()
    s.buttons = Buttons("scale", list(SUGAR))
    assert not five_way(s)
    assert act(s, type="pad", dir="right") == []  # moves the focus like nav
    assert s.focus == Focus("suggestions", 1)
    assert act(s, type="pad", dir="ok") == [("speak", s.suggestions[1].text, list(s.suggestions[1].words))]


def test_pad_without_answers_is_nav(state: State) -> None:
    assert act(state, type="pad", dir="ok") == []  # the first press only shows the focus
    assert state.focus == Focus("quick", 0)
    assert act(state, type="pad", dir="right") == []
    assert state.focus == Focus("quick", 1)


def test_open_question_has_no_pad(state: State) -> None:
    asked(state, [], kind="open")
    assert not five_way(state)
    assert to_json(state)["buttons"]["pad"] == []


def test_back_steps_off_the_answers_to_the_quick_replies_and_up_returns(state: State) -> None:
    asked(state, SUGAR)
    assert act(state, type="nav", dir="back") == []
    assert state.focus == Focus("quick", 0) and not five_way(state)
    assert act(state, type="pad", dir="right") == []  # now the keys move along the quick replies
    assert act(state, type="pad", dir="ok") == [("speak", "No.", None, False)]


def test_pad_up_from_quick_returns_to_the_answers(state: State) -> None:
    asked(state, SUGAR)
    act(state, type="nav", dir="back")
    assert act(state, type="pad", dir="up") == []
    assert state.focus == Focus("buttons", 0) and five_way(state)
    assert act(state, 2.0, type="pad", dir="down") == [("speak", "Four", None)]


def test_taps_still_walk_the_five_way_answers_in_order(state: State) -> None:
    # Temple taps stay nav: left tap = "right" = next, in the order of the options (centre, left, right, ...).
    asked(state, SUGAR)
    seen = []
    for _ in range(5):
        seen.append(state.focus.index)
        act(state, type="nav", dir="right")
    assert seen == [0, 1, 2, 3, 4] and state.focus.index == 0
    act(state, type="nav", dir="right")
    assert act(state, type="nav", dir="ok") == [("speak", "None", None)]


@pytest.mark.parametrize("bad", [{"type": "pad"}, {"type": "pad", "dir": "back"}, {"type": "pad", "dir": 3}])
def test_pad_validation(state: State, bad: dict) -> None:
    with pytest.raises(ValueError):
        reduce(state, bad, 0.0)


def test_pad_ok_says_the_focused_answer_after_taps_moved_it(state: State) -> None:
    # Temple taps (nav) and the remote together: OK says what the thick outline shows, not always the centre.
    asked(state, SUGAR)
    act(state, type="nav", dir="right")
    act(state, type="nav", dir="right")
    assert state.focus == Focus("buttons", 2) and five_way(state)
    assert act(state, 2.0, type="pad", dir="ok") == [("speak", "Two", None)]
    # The arrows still say their own position whatever the focus.
    asked(state, SUGAR, now=3.0)
    act(state, type="nav", dir="right")
    assert act(state, 4.0, type="pad", dir="down") == [("speak", "Four", None)]
