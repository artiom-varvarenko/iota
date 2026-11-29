"""The user's own sentences, kept in SQLite, so the things they say often rank first."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from . import text

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS phrases (
    sentence  TEXT PRIMARY KEY,
    n_words   INTEGER NOT NULL,
    count     INTEGER NOT NULL DEFAULT 0,
    last_used REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS phrases_by_length ON phrases (n_words, count DESC, last_used DESC);
"""


class PhraseStore:
    def __init__(self, path: str | Path) -> None:
        """Open or create the store; ':memory:' keeps it in memory only."""
        target = str(path)
        if target != ":memory:":
            p = Path(target).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            target = str(p)
        self._db = sqlite3.connect(target)
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def record(self, words: Sequence[str], now: float) -> None:
        """count += 1, last_used = now. Empty sentences are ignored."""
        words = [w.lower() for w in words if w]  # a locked "I" from `typed` is stored as the word "i"
        if not words:
            return
        self._db.execute(
            "INSERT INTO phrases (sentence, n_words, count, last_used) VALUES (?, ?, 1, ?) "
            "ON CONFLICT(sentence) DO UPDATE SET count = count + 1, last_used = excluded.last_used",
            (" ".join(words), len(words), now),
        )
        self._db.commit()

    def match(self, tokens: Sequence[str], limit: int = 3) -> list[list[str]]:
        """Sentences said before that fit the tokens (text.matches), most used first, then most recent."""
        if not tokens or limit <= 0:
            return []
        rows = self._db.execute(
            "SELECT sentence FROM phrases WHERE n_words = ? ORDER BY count DESC, last_used DESC",
            (len(tokens),),
        )
        found: list[list[str]] = []
        for (sentence,) in rows:
            words = sentence.split(" ")
            if text.matches(tokens, words):
                found.append(words)
                if len(found) >= limit:
                    break
        return found

    def top(self, limit: int = 20) -> list[tuple[list[str], int]]:
        """The most used sentences with their counts."""
        rows = self._db.execute(
            "SELECT sentence, count FROM phrases ORDER BY count DESC, last_used DESC LIMIT ?",
            (max(0, limit),),
        )
        return [(sentence.split(" "), count) for sentence, count in rows]

    def close(self) -> None:
        self._db.close()
