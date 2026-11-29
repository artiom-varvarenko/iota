from __future__ import annotations

from pathlib import Path

from oneletter.phrases import PhraseStore


def w(sentence: str) -> list[str]:
    return sentence.split()


def test_empty_store(store: PhraseStore) -> None:
    assert store.match(["i"]) == []
    assert store.top() == []


def test_record_and_match_letters(store: PhraseStore) -> None:
    store.record(w("i would like tea"), 1.0)
    assert store.match(["i", "w", "l", "t"]) == [w("i would like tea")]
    assert store.match(["i", "w", "l", "c"]) == []


def test_match_needs_same_length(store: PhraseStore) -> None:
    store.record(w("i would like tea"), 1.0)
    assert store.match(["i", "w", "l"]) == []
    assert store.match(["i", "w", "l", "t", "p"]) == []


def test_match_whole_words(store: PhraseStore) -> None:
    store.record(w("i would like tea"), 1.0)
    store.record(w("i would like toast"), 2.0)
    assert store.match(["i", "w", "l", "tea"]) == [w("i would like tea")]
    assert store.match(["i", "would", "l", "t"]) == [w("i would like toast"), w("i would like tea")]
    assert store.match(["i", "will", "l", "t"]) == []


def test_match_orders_by_count_then_recency(store: PhraseStore) -> None:
    store.record(w("yes please"), 1.0)
    store.record(w("yes probably"), 2.0)
    store.record(w("yes perhaps"), 3.0)
    store.record(w("yes please"), 4.0)
    # "yes please" said twice; of the others the most recent comes first
    assert store.match(["y", "p"]) == [w("yes please"), w("yes perhaps"), w("yes probably")]


def test_match_limit(store: PhraseStore) -> None:
    for i, word in enumerate(["please", "probably", "perhaps", "possibly"]):
        store.record(["yes", word], float(i))
    assert len(store.match(["y", "p"])) == 3
    assert len(store.match(["y", "p"], limit=1)) == 1
    assert store.match(["y", "p"], limit=0) == []


def test_match_skips_non_matching_rows_before_limit(store: PhraseStore) -> None:
    for i in range(5):
        store.record(["no", f"x{i}"], float(i))
    store.record(w("yes please"), 0.0)
    assert store.match(["y", "p"], limit=1) == [w("yes please")]


def test_match_no_tokens(store: PhraseStore) -> None:
    store.record(w("hi"), 1.0)
    assert store.match([]) == []


def test_record_counts_and_updates_last_used(store: PhraseStore) -> None:
    store.record(w("thank you"), 1.0)
    store.record(w("thank you"), 5.0)
    store.record(w("hello there"), 3.0)
    assert store.top() == [(w("thank you"), 2), (w("hello there"), 1)]
    store.record(w("hello there"), 6.0)
    # equal counts: the most recent first
    assert store.top() == [(w("hello there"), 2), (w("thank you"), 2)]


def test_record_ignores_empty(store: PhraseStore) -> None:
    store.record([], 1.0)
    store.record(["", ""], 1.0)
    assert store.top() == []


def test_record_accepts_tuples(store: PhraseStore) -> None:
    store.record(("good", "morning"), 1.0)
    assert store.match(("g", "m")) == [w("good morning")]


def test_apostrophes_round_trip(store: PhraseStore) -> None:
    store.record(w("i'm fine thanks"), 1.0)
    assert store.match(["i", "f", "t"]) == [w("i'm fine thanks")]
    assert store.match(["i'm", "f", "t"]) == [w("i'm fine thanks")]


def test_top_limit(store: PhraseStore) -> None:
    for i in range(30):
        store.record([f"word{i}"], float(i))
    assert len(store.top()) == 20
    assert len(store.top(5)) == 5
    assert store.top(1) == [(["word29"], 1)]


def test_persists_on_disk(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "phrases.sqlite"
    first = PhraseStore(path)
    first.record(w("see you later"), 1.0)
    first.close()
    second = PhraseStore(str(path))
    try:
        assert second.match(["s", "y", "l"]) == [w("see you later")]
        assert second.top() == [(w("see you later"), 1)]
    finally:
        second.close()


def test_locked_one_letter_words() -> None:
    store = PhraseStore(":memory:")
    store.record(["I", "want", "A", "cup"], 1.0)
    assert store.match(["I", "w", "A", "c"]) == [["i", "want", "a", "cup"]]
    assert store.match(["i", "w", "a", "c"]) == [["i", "want", "a", "cup"]]
    store.record(["is", "want", "an", "cup"], 2.0)
    assert store.match(["I", "w", "A", "c"]) == [["i", "want", "a", "cup"]]  # never "is ... an"
    store.close()
