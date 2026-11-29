"""Overlap between a training file and a test set, both in the platform's JSONL chat format.

    uv run python eval/leakage_check.py --train <training upload.jsonl> \
        --test models/initials-expand/test.jsonl --label initials-expand \
        --scores eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json \
        --scores eval/results/local_score_4b-q6k-lora-vulkan_final.json

Counts, for the test rows: answers that also occur as a training answer, inputs (the user message) that also
occur as a training input, and (input, answer) pairs that occur in both. Exact strings miss near copies
("could you help me get up" in test, "can you help me get up" in training), so it also counts near
duplicates: a test answer (or input) that is at most one word away from a training answer (or input), one
word replaced, added or dropped, after lower-casing and dropping punctuation. For answers it also counts the
near duplicates whose training row has the same Typed line, the closest kind of copy.

With --scores, the tuned model's scores in those saved result files are recounted on the test rows that have
no near-duplicate answer in training (and, separately, without the near duplicates under the same Typed
line), so the effect of the near copies on the score can be read off.

The training files are not in this repo; the result keeps their row count and SHA-256 so a published copy
can be matched to it, but not their path. Writes results/leakage_<label>.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

RESULTS_DIR = Path(__file__).resolve().parent / "results"
ROOT = Path(__file__).resolve().parent.parent


def read_pairs(path: Path) -> list[tuple[str, str]]:
    """(user message, assistant answer) of every non-empty line; the system message is ignored."""
    pairs: list[tuple[str, str]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        messages = json.loads(line).get("messages", [])
        user = next((m["content"] for m in messages if m.get("role") == "user"), None)
        answer = next((m["content"] for m in messages if m.get("role") == "assistant"), None)
        if not isinstance(user, str) or not isinstance(answer, str):
            raise ValueError(f"{path.name} line {number}: needs one user and one assistant message")
        pairs.append((user.strip(), answer.strip()))
    return pairs


def overlap(train: list[tuple[str, str]], test: list[tuple[str, str]], examples: int = 10) -> dict[str, Any]:
    train_inputs: dict[str, set[str]] = {}
    for user, answer in train:
        train_inputs.setdefault(user, set()).add(answer)
    train_answers = {answer for _, answer in train}
    train_pairs = set(train)
    shared_inputs = [(u, a) for u, a in test if u in train_inputs]
    return {
        "test_rows": len(test),
        "train_rows": len(train),
        "test_answers_in_train": sum(1 for _, a in test if a in train_answers),
        "test_inputs_in_train": len(shared_inputs),
        "test_pairs_in_train": sum(1 for p in test if p in train_pairs),
        "shared_input_examples": [
            {"input": u, "test_answer": a, "train_answers": sorted(train_inputs[u])}
            for u, a in shared_inputs[:examples]
        ],
    }


WORD = re.compile(r"[a-z0-9']+")


def words(text: str) -> tuple[str, ...]:
    return tuple(WORD.findall(text.lower().replace("’", "'")))


def within_one_word(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """True when b is a, or a with one word replaced, added or dropped."""
    if a == b:
        return True
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    if abs(len(a) - len(b)) != 1:
        return False
    short, long = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(short) and short[i] == long[i]:
        i += 1
    return short[i:] == long[i + 1 :]


def typed_line(user: str) -> str | None:
    for line in user.splitlines():
        if line.startswith("Typed:"):
            return " ".join(line[len("Typed:") :].split())
    return None


def near(texts: list[tuple[str, ...]], index: dict[int, list[int]], query: tuple[str, ...]) -> list[int]:
    """Positions in `texts` (bucketed by length in `index`) within one word of `query`."""
    out: list[int] = []
    for n in (len(query) - 1, len(query), len(query) + 1):
        out += [i for i in index.get(n, []) if within_one_word(query, texts[i])]
    return out


def near_duplicates(
    train: list[tuple[str, str]], test: list[tuple[str, str]], examples: int = 10
) -> dict[str, Any]:
    """Test rows whose answer, or input, is within one word of a training answer or input."""
    answers = [words(a) for _, a in train]
    inputs = [words(u) for u, _ in train]
    by_len_a: dict[int, list[int]] = defaultdict(list)
    by_len_u: dict[int, list[int]] = defaultdict(list)
    for i, (a, u) in enumerate(zip(answers, inputs, strict=True)):
        by_len_a[len(a)].append(i)
        by_len_u[len(u)].append(i)
    near_answer_rows: list[int] = []
    same_typed_rows: list[int] = []
    near_input_rows: list[int] = []
    shown: list[dict[str, Any]] = []
    for row, (user, answer) in enumerate(test):
        hits = near(answers, by_len_a, words(answer))
        if hits:
            near_answer_rows.append(row)
            typed = typed_line(user)
            same = [i for i in hits if typed is not None and typed_line(train[i][0]) == typed]
            if same:
                same_typed_rows.append(row)
            if len(shown) < examples:
                pick = (same or hits)[0]
                shown.append({"test_row": row, "input": user, "test_answer": answer,
                              "train_input": train[pick][0], "train_answer": train[pick][1]})  # fmt: skip
        if near(inputs, by_len_u, words(user)):
            near_input_rows.append(row)
    return {
        "near_answers_in_train": len(near_answer_rows),
        "near_answers_same_typed_in_train": len(same_typed_rows),
        "near_inputs_in_train": len(near_input_rows),
        "near_answer_rows": near_answer_rows,
        "near_answer_same_typed_rows": same_typed_rows,
        "near_input_rows": near_input_rows,
        "near_answer_examples": shown,
    }


def scores_without(path: Path, test: list[tuple[str, str]], drop: set[int]) -> dict[str, Any]:
    """Recount a saved result file on all test rows and on the rows not in `drop` (0-based test rows).

    Two formats: rows with "reference", "local" and "platform" (models/runtime/check.py, in test order),
    and rows with "index", "exact1" and "exact3" (eval/local_score.py)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["rows"]
    counts: dict[str, Any] = {}
    if rows and "local" in rows[0]:
        if [r["reference"] for r in rows] != [a for _, a in test]:
            raise ValueError(f"{path.name}: its rows are not the test set in order")
        hits = {
            "local_exact": [r["local"] == r["reference"] for r in rows],
            "platform_exact": [r.get("platform") == r["reference"] for r in rows],
        }
        positions = list(range(len(rows)))
    else:
        hits = {"exact1": [bool(r["exact1"]) for r in rows], "exact3": [bool(r["exact3"]) for r in rows]}
        positions = [int(r["index"]) for r in rows]
    keep = [i for i, p in enumerate(positions) if p not in drop]
    counts["rows"] = len(rows)
    counts["rows_without_near"] = len(keep)
    for name, flags in hits.items():
        counts[name] = sum(flags)
        counts[f"{name}_without_near"] = sum(flags[i] for i in keep)
    return counts


def shown_path(path: Path) -> str:
    """A repo-relative path, or only the file name for a file outside the repo (no private paths)."""
    full = path.resolve()
    return str(full.relative_to(ROOT)) if full.is_relative_to(ROOT) else full.name


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--scores", type=Path, action="append", default=[],
                        help="a saved result file to recount without the near-duplicate rows")  # fmt: skip
    args = parser.parse_args(argv)
    train, test_pairs = read_pairs(args.train), read_pairs(args.test)
    result = overlap(train, test_pairs)
    result.update(near_duplicates(train, test_pairs))
    if args.scores:
        drop = set(result["near_answer_rows"])
        result["scores_without_near_answers"] = {
            shown_path(p): scores_without(p, test_pairs, drop) for p in args.scores
        }
        drop = set(result["near_answer_same_typed_rows"])
        result["scores_without_same_typed_near_answers"] = {
            shown_path(p): scores_without(p, test_pairs, drop) for p in args.scores
        }
    result["test"] = shown_path(args.test)
    result["test_sha256"] = sha256(args.test)
    result["train_sha256"] = sha256(args.train)
    out = RESULTS_DIR / f"leakage_{args.label}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    keys = (
        "test_rows",
        "train_rows",
        "test_answers_in_train",
        "test_inputs_in_train",
        "test_pairs_in_train",
        "near_answers_in_train",
        "near_answers_same_typed_in_train",
        "near_inputs_in_train",
    )
    sys.stdout.write(" ".join(f"{k}={result[k]}" for k in keys) + f"\nwrote {out.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
