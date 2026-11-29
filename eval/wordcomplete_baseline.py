"""A second baseline for the key-press count: a phone keyboard's word completion, with no model.

The simulated user types each word letter by letter on a keyboard that shows three word suggestions, as
phone keyboards and many communication aids do. Before the first letter of a word and after every letter,
the keyboard offers the three most likely words that start with what has been typed: by how often they
followed the previous word in the training answers (a bigram count), then by how often they occur at all (a
unigram count). When the right word is among the three, one tap enters it with its space; otherwise the user
types the next letter. A word that is never offered costs its letters and a space. The last word needs no
space. The heard sentence is not used: phone keyboards do not hear the other person.

The counts come from the answers of the training file, the same sentences the tuned model learned from, so
the keyboard knows this domain as well as the model does; it never sees a test answer (no test answer occurs
in training, see leakage_check.py). Like "typed in full" in keypress_sim.py, the count has no final press to
speak the sentence, while keypress_sim.py counts one, so the comparison slightly favours this baseline.

    uv run python eval/wordcomplete_baseline.py --train <training upload.jsonl> \
        --test models/initials-expand/test.jsonl

Writes results/wordcomplete_baseline.json and .md. The training file is not in this repo; the result keeps
its row count and SHA-256, not its path. No model and no network are used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402

from oneletter import text  # noqa: E402

SHOWN = 3
START = "<s>"


@dataclass
class Completion:
    unigrams: Counter[str]
    bigrams: dict[str, Counter[str]]

    @classmethod
    def from_sentences(cls, sentences: list[list[str]]) -> Completion:
        uni: Counter[str] = Counter()
        bi: dict[str, Counter[str]] = defaultdict(Counter)
        for words in sentences:
            uni.update(words)
            for prev, word in zip([START, *words], words, strict=False):
                bi[prev][word] += 1
        return cls(uni, dict(bi))

    def suggest(self, prev: str, prefix: str, k: int = SHOWN) -> list[str]:
        """The k words shown after `prev` once `prefix` has been typed: bigram first, then unigram."""
        out: list[str] = []
        for counts in (self.bigrams.get(prev, Counter()), self.unigrams):
            for word, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                if len(out) >= k:
                    return out
                if word.startswith(prefix) and word not in out:
                    out.append(word)
        return out


@dataclass
class RowResult:
    index: int
    reference: str
    presses: int
    full_chars: int
    tapped_words: int
    typed_words: int

    @property
    def saved(self) -> float:
        return 1 - self.presses / self.full_chars


def simulate(model: Completion, index: int, words: list[str]) -> RowResult:
    presses = tapped = typed = 0
    prev = START
    for i, word in enumerate(words):
        space = 0 if i == len(words) - 1 else 1
        for n in range(len(word) + 1):
            if word in model.suggest(prev, word[:n]):
                presses += n + 1  # the letters typed so far, then one tap (the word and its space)
                tapped += 1
                break
        else:
            presses += len(word) + space
            typed += 1
        prev = word
    return RowResult(index, " ".join(words), presses, len(" ".join(words)), tapped, typed)


def summarise(results: list[RowResult]) -> dict:
    n = len(results)
    presses = sum(r.presses for r in results)
    full = sum(r.full_chars for r in results)
    words = sum(r.tapped_words + r.typed_words for r in results)
    return {
        "rows": n,
        "presses_per_sentence": presses / n,
        "full_chars_per_sentence": full / n,
        "saved": 1 - presses / full,
        "saved_mean": sum(r.saved for r in results) / n,
        "words_tapped": sum(r.tapped_words for r in results) / words,
    }


def read_answers(path: Path) -> list[list[str]]:
    """The training answers, each (Heard line, answer) pair once: the upload holds most sentences twice,
    once as letters only and once with whole words typed."""
    out: list[list[str]] = []
    seen: set[tuple[str, str]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            messages = json.loads(line)["messages"]
            user = next(m["content"] for m in messages if m.get("role") == "user")
            answer = next(m["content"] for m in messages if m.get("role") == "assistant")
            heard = user.splitlines()[0] if user else ""
            if (heard, answer) not in seen:
                seen.add((heard, answer))
                out.append(text.normalise(answer))
    return out


def markdown(grouped: dict, train_rows: int, vocabulary: int, test: str) -> str:
    lines = [
        "# Key presses with word completion (no model)",
        "",
        f"- Test set: `{Path(test).name}`, {grouped['overall']['rows']} rows",
        f"- Keyboard: {SHOWN} word suggestions, bigram then unigram counts from {train_rows} training"
        f" answers (each heard line and answer once; {vocabulary} different words); the heard sentence is"
        " not used",
        "",
    ]
    lines += harness.table(
        ["Rows", "Presses", "Full typing", "Saved", "Words entered by a tap"],
        grouped,
        lambda s: [
            str(s["rows"]),
            f"{s['presses_per_sentence']:.1f}",
            f"{s['full_chars_per_sentence']:.1f}",
            harness.pct(s["saved"]),
            harness.pct(s["words_tapped"]),
        ],
    )
    lines += [
        "",
        "Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in"
        " full (spaces included). No press to speak the sentence is counted here; keypress_sim.py counts"
        " one.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--train", type=Path, required=True, help="training upload, JSONL chat format")
    parser.add_argument("--test", default=harness.DEFAULT_TEST)
    args = parser.parse_args(argv)
    train = read_answers(args.train)
    model = Completion.from_sentences(train)
    rows = harness.load_rows(harness.repo_path(args.test))
    results = [simulate(model, r.index, r.target) for r in rows]
    grouped = harness.by_group(rows, results, summarise)
    payload = {
        "baseline": "word completion, three suggestions; bigram, then unigram counts of the training answers",
        "test": Path(args.test).name,
        "train_sentences": len(train),
        "train_sha256": hashlib.sha256(args.train.read_bytes()).hexdigest(),
        "vocabulary": len(model.unigrams),
        "summary": grouped,
        "rows": [asdict(r) | {"saved": round(r.saved, 4)} for r in results],
    }
    report = markdown(grouped, len(train), len(model.unigrams), args.test)
    stem = harness.RESULTS_DIR / "wordcomplete_baseline"
    stem.with_suffix(".json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    stem.with_suffix(".md").write_text(report, encoding="utf-8")
    sys.stdout.write(report + f"\nWritten: {stem}.json and {stem}.md\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
