"""Overlap between a training file and a test set, both in the platform's JSONL chat format.

    uv run python eval/leakage_check.py --train <training upload.jsonl> \
        --test models/initials-expand/test.jsonl --label initials-expand

Counts, for the test rows: answers that also occur as a training answer, inputs (the user message) that also
occur as a training input, and (input, answer) pairs that occur in both. The training files are not in this
repo; the result keeps their row count and SHA-256 so a published copy can be matched to it, but not their
path. Writes results/leakage_<label>.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--label", required=True)
    args = parser.parse_args(argv)
    result = overlap(read_pairs(args.train), read_pairs(args.test))
    test = args.test.resolve()
    result["test"] = str(test.relative_to(ROOT)) if test.is_relative_to(ROOT) else test.name
    result["test_sha256"] = sha256(args.test)
    result["train_sha256"] = sha256(args.train)
    out = RESULTS_DIR / f"leakage_{args.label}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    keys = ("test_rows", "train_rows", "test_answers_in_train", "test_inputs_in_train", "test_pairs_in_train")
    sys.stdout.write(" ".join(f"{k}={result[k]}" for k in keys) + f"\nwrote {out.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
