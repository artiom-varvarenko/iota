"""Type blind, look once: how often the user has to look at the suggestions per sentence (a simulation).

    uv run python eval/looks_count.py

No model and no network: it reads the rows already saved by the key-press simulation
(results/keypress_sim_4b-q6k-lora-vulkan_final.json) and by the word-completion baseline
(results/wordcomplete_baseline.json), for the same 198 test sentences.

- One Letter: the user types the letters without looking, then looks once at the three suggestions, plus
  once per correction (after tapping a wrong word: the alternatives and the re-formed sentence). A stricter
  count gives each correction two looks (the alternatives, then the re-formed sentences).
- Word completion: the user must look at the suggestion bar at least once per word, since only the bar says
  whether the wanted word is offered. That is a lower bound in the user's favour: a user who checks the bar
  before every key, as the simulation's own rule assumes, looks more often.

Writes results/looks_count.json and .md.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = Path(__file__).resolve().parent / "results"
KEYS = RESULTS / "keypress_sim_4b-q6k-lora-vulkan_final.json"
WORDS = RESULTS / "wordcomplete_baseline.json"
TEST = ROOT / "models/initials-expand/test.jsonl"


def heard_groups(path: Path = TEST) -> list[str]:
    """'other spoke first' or 'user starts' per test row, in file order."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            user = next(m["content"] for m in json.loads(line)["messages"] if m["role"] == "user")
            out.append("user starts" if user.startswith("Heard: (nothing)") else "other spoke first")
    return out


def one_letter_looks(row: dict, per_correction: int = 1) -> int:
    return 1 + per_correction * sum(1 for s in row["steps"] if s["action"] == "correct")


def word_completion_looks(row: dict) -> int:
    return row["tapped_words"] + row["typed_words"]


def summarise(keys: list[dict], words: list[dict]) -> dict:
    n = len(keys)
    ol = [one_letter_looks(r) for r in keys]
    ol2 = [one_letter_looks(r, 2) for r in keys]
    wc = [word_completion_looks(r) for r in words]
    return {
        "rows": n,
        "one_letter_looks_per_sentence": round(sum(ol) / n, 2),
        "one_letter_looks_strict_per_sentence": round(sum(ol2) / n, 2),
        "one_letter_looks_median": statistics.median(ol),
        "one_letter_one_look_share": round(sum(x == 1 for x in ol) / n, 3),
        "word_completion_looks_per_sentence": round(sum(wc) / n, 2),
        "word_completion_looks_median": statistics.median(wc),
        "one_letter_presses_per_sentence": round(sum(r["presses"] for r in keys) / n, 2),
        "word_completion_presses_per_sentence": round(sum(r["presses"] for r in words) / n, 2),
        "rows_where_one_letter_needs_fewer_looks": sum(a < b for a, b in zip(ol, wc, strict=True)),
        "rows_where_one_letter_needs_more_looks": sum(a > b for a, b in zip(ol, wc, strict=True)),
    }


def collect() -> dict:
    keys = json.loads(KEYS.read_text(encoding="utf-8"))["rows"]
    words = json.loads(WORDS.read_text(encoding="utf-8"))["rows"]
    keys = sorted(keys, key=lambda r: r["index"])
    words = sorted(words, key=lambda r: r["index"])
    if [r["reference"] for r in keys] != [r["reference"] for r in words]:
        raise ValueError("the two result files do not hold the same sentences in the same order")
    groups = heard_groups()
    out = {
        "sources": [str(KEYS.relative_to(ROOT)), str(WORDS.relative_to(ROOT))],
        "rule": {
            "one_letter": "1 look after typing blind + 1 per correction (strict: 2 per correction)",
            "word_completion": "at least 1 look per word (a lower bound)",
        },
        "overall": summarise(keys, words),
    }
    for g in ("other spoke first", "user starts"):
        idx = [i for i, x in enumerate(groups) if x == g]
        out[g] = summarise([keys[i] for i in idx], [words[i] for i in idx])
    return out


def markdown(d: dict) -> str:
    lines = [
        "# Type blind, look once: looks at the suggestions per sentence (simulation)",
        "",
        "| Group | Rows | One Letter looks | strict (2 per correction) | one look only | "
        "Word completion looks (at least) | One Letter presses | Word completion presses |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for g in ("overall", "other spoke first", "user starts"):
        s = d[g]
        lines.append(
            f"| {g} | {s['rows']} | {s['one_letter_looks_per_sentence']:.2f} | "
            f"{s['one_letter_looks_strict_per_sentence']:.2f} | {s['one_letter_one_look_share']:.1%} | "
            f"{s['word_completion_looks_per_sentence']:.2f} | {s['one_letter_presses_per_sentence']:.2f} | "
            f"{s['word_completion_presses_per_sentence']:.2f} |"
        )
    o = d["overall"]
    lines += [
        "",
        f"Rows where One Letter needs fewer looks: {o['rows_where_one_letter_needs_fewer_looks']} of "
        f"{o['rows']}; more looks: {o['rows_where_one_letter_needs_more_looks']}.",
        "",
        "One Letter: one look after typing the letters blind, plus one per correction. Word completion: at "
        "least one look per word (a lower bound). Sources: " + ", ".join(d["sources"]) + ". Command: "
        "python eval/looks_count.py",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    d = collect()
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "looks_count.json").write_text(json.dumps(d, indent=1) + "\n", encoding="utf-8")
    md = markdown(d)
    (RESULTS / "looks_count.md").write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
