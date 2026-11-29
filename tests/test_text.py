from __future__ import annotations

import pytest

from oneletter import text


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        ("I would like a cup of tea, please.", ["i", "would", "like", "a", "cup", "of", "tea", "please"]),
        ("  Hello   WORLD  ", ["hello", "world"]),
        ("I’m fine", ["i'm", "fine"]),
        ("‘quoted’ word", ["quoted", "word"]),
        ("well-known ice-cream", ["well", "known", "ice", "cream"]),
        ("it's 3pm", ["it's", "pm"]),
        ("a/b", ["a", "b"]),
        ("'edge' ''double''", ["edge", "double"]),
        ("dont cant im", ["don't", "can't", "i'm"]),
        ("café", ["caf"]),
        ("", []),
        ("123 !!! ...", []),
        ("'", []),
        ("rock'n'roll", ["rock'n'roll"]),
        ("line\nbreak\ttab", ["line", "break", "tab"]),
    ],
)
def test_normalise(raw: str, words: list[str]) -> None:
    assert text.normalise(raw) == words


@pytest.mark.parametrize(
    ("raw", "token"),
    [
        ("Coffee", "coffee"),
        ("  tea!  ", "tea"),
        ("a", "a"),
        ("dont", "don't"),
        ("I’ll", "i'll"),
        ("", None),
        ("   ", None),
        ("42", None),
        ("two words", None),
        ("ice-cream", None),
        ("x" * text.MAX_WORD, "x" * text.MAX_WORD),
        ("x" * (text.MAX_WORD + 1), None),
    ],
)
def test_clean_token(raw: str, token: str | None) -> None:
    assert text.clean_token(raw) == token


def test_is_letter() -> None:
    assert text.is_letter("a")
    assert not text.is_letter("ab")
    assert not text.is_letter("")


@pytest.mark.parametrize(
    ("tokens", "words", "ok"),
    [
        (["i", "w", "l"], ["i", "would", "like"], True),
        (["i", "w", "tea"], ["i", "want", "tea"], True),
        (["i", "w", "tea"], ["i", "want", "toast"], False),
        (["i", "w"], ["i", "would", "like"], False),
        (["i", "w", "l"], ["i", "would"], False),
        (["i", "w"], ["you", "would"], False),
        (["tea"], ["t"], False),
        ([], [], True),
        (["a"], [""], False),
        (["don't"], ["don't"], True),
    ],
)
def test_matches(tokens: list[str], words: list[str], ok: bool) -> None:
    assert text.matches(tokens, words) is ok


def test_matches_accepts_tuples() -> None:
    assert text.matches(("y", "p"), ("yes", "please"))


def test_initials() -> None:
    assert text.initials(["i", "would", "like", "tea"]) == ["i", "w", "l", "t"]
    assert text.initials([]) == []
    assert text.initials(["", "ok"]) == ["o"]


def test_user_message_exact_format() -> None:
    msg = text.user_message("Do you want something to drink?", ["i", "w", "l", "tea"])
    assert msg == "Heard: Do you want something to drink?\nTyped: i w l tea"


@pytest.mark.parametrize("heard", [None, "", "   "])
def test_user_message_nothing_heard(heard: str | None) -> None:
    assert text.user_message(heard, ["y", "p"]) == "Heard: (nothing)\nTyped: y p"


def test_user_message_keeps_heard_on_one_line() -> None:
    assert text.user_message("  Tea\nor   coffee? ", ["t"]) == "Heard: Tea or coffee?\nTyped: t"


def test_user_message_no_tokens() -> None:
    assert text.user_message("Hi", []) == "Heard: Hi\nTyped: "


@pytest.mark.parametrize(
    ("words", "shown"),
    [
        (["i", "would", "like", "a", "cup", "of", "tea", "please"], "I would like a cup of tea please."),
        (["yes", "i'm", "fine", "and", "i'll", "come"], "Yes I'm fine and I'll come."),
        (["i'd", "say", "i've", "seen", "it"], "I'd say I've seen it."),
        (["what", "time", "is", "it"], "What time is it?"),
        (["where", "is", "the", "station"], "Where is the station?"),
        (["can", "you", "help", "me"], "Can you help me?"),
        (["could", "i", "have", "water"], "Could I have water?"),
        (["do", "you", "like", "it"], "Do you like it?"),
        (["is", "it", "late"], "Is it late?"),
        (["are", "you", "ok"], "Are you ok?"),
        (["how", "are", "you"], "How are you?"),
        (["why", "not"], "Why not?"),
        (["don't", "you", "think", "so"], "Don't you think so?"),
        (["the", "train", "is", "late"], "The train is late."),
        (["tea"], "Tea."),
        (["i"], "I."),
        (["it's", "fine"], "It's fine."),
        (["this", "item"], "This item."),
    ],
)
def test_display(words: list[str], shown: str) -> None:
    assert text.display(words) == shown


def test_display_empty() -> None:
    assert text.display([]) == ""


def test_keys_cost() -> None:
    assert text.keys_cost(["i", "w", "coffee"]) == 8
    assert text.keys_cost([]) == 0


def test_constants() -> None:
    assert text.NOTHING == "(nothing)"
    assert text.MAX_TOKENS == 12
    assert text.MAX_WORD == 24


# ---------------------------------------------------------------- decision 1: locked one-letter words


def test_upper_case_letter_is_not_a_letter() -> None:
    assert text.is_letter("i") and text.is_letter("a")
    assert not text.is_letter("I") and not text.is_letter("A")


def test_locked() -> None:
    assert text.locked("i") == "I" and text.locked("a") == "A"
    assert text.locked("is") == "is" and text.locked("I") == "I"


@pytest.mark.parametrize(
    ("tokens", "words", "ok"),
    [
        (["I", "w"], ["i", "want"], True),
        (["I", "w"], ["is", "want"], False),  # a locked "I" never becomes "is"
        (["i", "w"], ["is", "want"], True),  # a lower-case letter still may
        (["l", "A", "c"], ["like", "a", "cup"], True),
        (["l", "A", "c"], ["like", "an", "cup"], False),
        (["Coffee"], ["coffee"], True),
    ],
)
def test_matches_locked(tokens: list[str], words: list[str], ok: bool) -> None:
    assert text.matches(tokens, words) is ok


def test_user_message_lower_cases_locked_words() -> None:
    assert text.user_message("Hi", ["I", "w", "A", "c"]) == "Heard: Hi\nTyped: i w a c"


def test_display_of_locked_words() -> None:
    assert text.display(["A", "cup", "for", "I"]) == "A cup for I."
    assert text.display(["i", "want", "A", "cup"]) == "I want a cup."


def test_keys_cost_locked_word_is_one_press() -> None:
    assert text.keys_cost(["I", "w", "coffee"]) == 8
