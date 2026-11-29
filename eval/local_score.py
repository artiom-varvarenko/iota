"""Exact sentence within the first one and the first three suggestions, as the app shows them.

For every test row the script asks the engine for three suggestions exactly as the hub does, and checks
whether the reference sentence is the first one (exact@1) or any of the three (exact@3).

    uv run python eval/local_score.py --test models/initials-expand/test.jsonl --limit 30
    uv run python eval/local_score.py --fake --limit 10      # dry run, no model server needed
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402
from harness import Row  # noqa: E402

log = logging.getLogger("oneletter.eval.score")


@dataclass
class ScoreResult:
    index: int
    reference: str
    suggestions: list[str]
    exact1: bool
    exact3: bool
    seconds: float
    first_seconds: float = 0.0  # until the first list (the `early` call when the engine filled slots)
    error: str | None = None


async def score_row(engine, row: Row, k: int = 3, fill: bool = False) -> ScoreResult:
    start = time.perf_counter()
    first: list[float] = []
    try:
        if fill:

            def mark(_: object) -> None:
                first.append(time.perf_counter() - start)

            found = await engine.suggest(row.heard, row.tokens, k, early=mark)
        else:
            found = await engine.suggest(row.heard, row.tokens, k)
        error = None
    except Exception as exc:  # one bad row must not stop the run; it counts as a miss
        log.warning("row %d: %s", row.index, exc)
        found, error = [], f"{type(exc).__name__}: {exc}"
    seconds = time.perf_counter() - start
    shown = [list(s.words) for s in found[:k]]
    return ScoreResult(
        index=row.index,
        reference=row.sentence,
        suggestions=[" ".join(w) for w in shown],
        exact1=bool(shown) and shown[0] == row.target,
        exact3=row.target in shown,
        seconds=round(seconds, 3),
        first_seconds=round(first[0] if first else seconds, 3),
        error=error,
    )


def summarise(results: list[ScoreResult]) -> dict:
    n = len(results)
    return {
        "rows": n,
        "exact1": sum(r.exact1 for r in results) / n,
        "exact3": sum(r.exact3 for r in results) / n,
        "no_suggestion": sum(not r.suggestions for r in results),
        "median_seconds": statistics.median(r.seconds for r in results),
        "median_first_seconds": statistics.median(r.first_seconds for r in results),
        "filled_rows": sum(r.first_seconds < r.seconds for r in results),
    }


def markdown(setup: harness.Setup, test: str, grouped: dict) -> str:
    lines = harness.header("Exact sentence in the suggestions", setup, test, grouped["overall"]["rows"])
    lines += harness.table(
        [
            "Rows",
            "Exact@1",
            "Exact@3",
            "No suggestion",
            "Median s per row",
            "Median s to first list",
            "Rows filled later",
        ],
        grouped,
        lambda s: [
            str(s["rows"]),
            harness.pct(s["exact1"]),
            harness.pct(s["exact3"]),
            str(s["no_suggestion"]),
            f"{s['median_seconds']:.2f}",
            f"{s['median_first_seconds']:.2f}",
            str(s["filled_rows"]),
        ],
    )
    lines += [
        "",
        "Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the three shown.",
        "Seconds per row are measured with the concurrency above, so they include waiting for the server.",
        "",
    ]
    return "\n".join(lines)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    harness.add_common_args(parser)
    args = parser.parse_args(argv)
    harness.check_args(parser, args)
    harness.setup_logging(args.verbose)
    rows = harness.load_rows(harness.repo_path(args.test), args.limit)
    setup = await harness.build(args)
    try:
        log.info("scoring %d rows against %s", len(rows), setup.model)
        results = await harness.run_all(
            rows, lambda r: score_row(setup.engine, r, fill=args.fill), args.concurrency
        )
    finally:
        await setup.close()
    grouped = harness.by_group(rows, results, summarise)
    payload = {
        "model": setup.model,
        "test": Path(args.test).name,
        "settings": setup.settings,
        "summary": grouped,
        "rows": [asdict(r) for r in results],
    }
    report = markdown(setup, args.test, grouped)
    stem = harness.write_results("local_score", args.label or setup.model, payload, report)
    sys.stdout.write(report)
    sys.stdout.write(f"\nWritten: {stem}.json and {stem}.md\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
