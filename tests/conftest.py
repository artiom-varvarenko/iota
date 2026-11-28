"""Shared fixtures for the One Letter tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from oneletter import text
from oneletter.phrases import PhraseStore
from oneletter.state import Buttons, State, Suggestion, new_state, reduce, set_buttons, set_suggestions


def make_suggestion(sentence: str, source: str = "model") -> Suggestion:
    words = sentence.split()
    return Suggestion(words=words, text=text.display(words), source=source)


@pytest.fixture
def state() -> State:
    return new_state()


@pytest.fixture
def store() -> Iterator[PhraseStore]:
    s = PhraseStore(":memory:")
    yield s
    s.close()


@pytest.fixture
def suggestion() -> Callable[..., Suggestion]:
    return make_suggestion


@pytest.fixture
def typed_state(state: State) -> Callable[..., State]:
    """A state with letters typed and suggestions shown, as after the hub applied a suggest result."""

    def build(
        letters: str = "iwlacotp",
        sentences: tuple[str, ...] = (
            "i would like a cup of tea please",
            "i want lots and cups of tea please",
            "i will leave a can of tuna perhaps",
        ),
    ) -> State:
        for letter in letters:
            reduce(state, {"type": "key", "letter": letter}, 0.0)
        assert set_suggestions(state, state.version, [make_suggestion(s) for s in sentences])
        return state

    return build


@pytest.fixture
def with_buttons(state: State) -> Callable[..., State]:
    """A state where the other person asked something and answer buttons arrived."""

    def build(
        kind: str = "choice", options: tuple[str, ...] = ("tea", "coffee"), said: str = "Tea or coffee?"
    ) -> State:
        reduce(state, {"type": "heard", "text": said}, 1.0)
        assert set_buttons(state, state.version, Buttons(kind, list(options)))
        return state

    return build
