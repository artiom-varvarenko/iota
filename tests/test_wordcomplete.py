"""eval/wordcomplete_baseline.py: the word-completion keyboard and its key-press count."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import wordcomplete_baseline as wc  # noqa: E402


def model() -> wc.Completion:
    return wc.Completion.from_sentences(
        [["i", "want", "tea"], ["i", "want", "tea"], ["i", "want", "coffee"], ["i", "need", "help"]]
    )


def test_suggestions_follow_the_previous_word_then_the_overall_counts() -> None:
    m = model()
    assert m.suggest(wc.START, "") == ["i", "want", "tea"]  # "i" after the start, then by overall count
    assert m.suggest("want", "") == ["tea", "coffee", "i"]
    assert m.suggest("want", "c") == ["coffee"]
    assert m.suggest("i", "h") == ["help"]  # not seen after "i": the overall counts fill in


def test_press_count() -> None:
    m = model()
    # "i" and "want" are offered before any letter: one tap each; "help" only after typing "h": 1 + 1.
    r = wc.simulate(m, 0, ["i", "want", "help"])
    assert r.presses == 1 + 1 + 2 and r.tapped_words == 3 and r.typed_words == 0
    # A word the keyboard never offers costs its letters, plus a space unless it is the last word.
    r = wc.simulate(m, 1, ["i", "want", "juice", "now"])
    assert r.presses == 1 + 1 + (5 + 1) + 3 and r.typed_words == 2
    assert r.full_chars == len("i want juice now")
    assert r.saved == pytest.approx(1 - 11 / 16)


def test_training_answers_are_counted_once_per_heard_line(tmp_path: Path) -> None:
    def line(heard: str, typed: str, answer: str) -> str:
        return json.dumps({"messages": [{"role": "user", "content": f"Heard: {heard}\nTyped: {typed}"},
                                        {"role": "assistant", "content": answer}]})  # fmt: skip

    train = tmp_path / "train.jsonl"
    train.write_text("\n".join([
        line("Tea?", "y p", "yes please"),
        line("Tea?", "yes p", "yes please"),  # the same pair with a whole word typed
        line("Coffee?", "y p", "yes please"),
    ]) + "\n")  # fmt: skip
    assert wc.read_answers(train) == [["yes", "please"], ["yes", "please"]]
