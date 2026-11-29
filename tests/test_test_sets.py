"""The two published test sets: their size, and every typed line computed from its sentence by rule."""

from __future__ import annotations

import json
from pathlib import Path

from oneletter import text
from oneletter.engine import BUTTON_KINDS, load_rows

ROOT = Path(__file__).resolve().parents[1]


def sentence_rows() -> list[tuple[str, str]]:
    rows = []
    for line in (ROOT / "models/initials-expand/test.jsonl").read_text(encoding="utf-8").splitlines():
        messages = json.loads(line)["messages"]
        user = next(m["content"] for m in messages if m["role"] == "user")
        answer = next(m["content"] for m in messages if m["role"] == "assistant")
        rows.append((user, answer))
    return rows


def test_sentence_test_set_has_198_rows_and_buttons_346() -> None:
    assert len(sentence_rows()) == 198
    assert len(load_rows(str(ROOT / "models/quick-replies/test.jsonl"))) == 346


def test_every_typed_line_is_the_first_letters_or_whole_words_of_its_sentence() -> None:
    for user, answer in sentence_rows():
        heard_line, typed_line = user.split("\n")
        tokens = typed_line.removeprefix("Typed: ").split()
        words = answer.split()
        assert text.normalise(answer) == words, answer  # lower case, no punctuation but apostrophes
        assert text.matches(tokens, words), (tokens, words)
        heard = heard_line.removeprefix("Heard: ")
        # The app builds the model's input with the same function, so it sees the trained format.
        assert text.user_message(None if heard == text.NOTHING else heard, tokens) == user


def test_every_button_answer_has_a_known_kind() -> None:
    for heard, want in load_rows(str(ROOT / "models/quick-replies/test.jsonl")):
        assert heard and want.kind in BUTTON_KINDS
        assert (want.kind == "open") == (want.options == [])
