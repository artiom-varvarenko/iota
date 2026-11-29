"""Exact sentence within the first one and the first three suggestions, as the app shows them.

For every test row the script asks the engine for three suggestions exactly as the hub does, and checks
whether the reference sentence is the first one (exact@1) or any of the three (exact@3).

    uv run python eval/local_score.py --test models/initials-expand/test.jsonl --limit 30
    uv run python eval/local_score.py --fake --limit 10      # dry run, no model server needed
    uv run python eval/local_score.py --from-saved eval/results/local_score_<label>.json   # no model

The summary also counts how many suggestions were shown (the engine returns up to three, fewer when the
samples agree), and, against the app's own limit of SUGGEST_BUDGET seconds per round, how many rows took
longer and how many hits in the second or third place came from those rows. A run with the default raised
time limits is therefore an upper bound for what the app shows in time; `--app-budget` keeps the app's limits.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402
from harness import Row  # noqa: E402

from oneletter.engine import SUGGEST_BUDGET  # noqa: E402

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
    slow = [r for r in results if r.seconds > SUGGEST_BUDGET]
    return {
        "rows": n,
        "exact1": sum(r.exact1 for r in results) / n,
        "exact3": sum(r.exact3 for r in results) / n,
        "no_suggestion": sum(not r.suggestions for r in results),
        "median_seconds": statistics.median(r.seconds for r in results),
        "median_first_seconds": statistics.median(r.first_seconds for r in results),
        "filled_rows": sum(r.first_seconds < r.seconds for r in results),
        # How many suggestions were shown: up to three, fewer when the samples agreed.
        "shown": {str(k): sum(len(r.suggestions) == k for r in results) for k in range(4)},
        "mean_shown": sum(len(r.suggestions) for r in results) / n,
        # Against the app's own time limit per round (the run may have raised it).
        "app_budget_seconds": SUGGEST_BUDGET,
        "rows_over_app_budget": len(slow),
        "first_list_over_app_budget": sum(r.first_seconds > SUGGEST_BUDGET for r in results),
        "exact3_hits_below_first_in_rows_over_app_budget": sum(r.exact3 and not r.exact1 for r in slow),
    }


def markdown(setup: harness.Setup, test: str, grouped: dict, run_at: str | None = None) -> str:
    n_rows = grouped["overall"]["rows"]
    lines = harness.header("Exact sentence in the suggestions", setup, test, n_rows, run_at)
    lines += harness.table(
        [
            "Rows",
            "Exact@1",
            "Exact@3",
            "No suggestion",
            "Median s per row",
            "Median s to first list",
            "Rows filled later",
            "Shown 1 / 2 / 3",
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
            f"{s['shown']['1']} / {s['shown']['2']} / {s['shown']['3']}",
        ],
    )
    o = grouped["overall"]
    lines += [
        "",
        "Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown"
        " (up to three; \"Shown 1 / 2 / 3\" counts the rows by how many were shown).",
        "Seconds per row are measured with the concurrency above, so they include waiting for the server.",
        f"Against the app's limit of {o['app_budget_seconds']} s per round:"
        f" {o['rows_over_app_budget']} rows took longer ({o['first_list_over_app_budget']} of them"
        " before the first list), and"
        f" {o['exact3_hits_below_first_in_rows_over_app_budget']} of the exact@3 hits were in the second or"
        " third place of such a row.",
        "",
    ]
    return "\n".join(lines)


def resummarise(path: Path, test: str) -> tuple[dict, str]:
    """Recompute the summary and the report of a saved run from its rows; no model is asked."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    # Rows saved before the engine could fill slots have no first_seconds: their first list was the only one.
    results = [ScoreResult(**{"first_seconds": d["seconds"], **d}) for d in payload["rows"]]
    by_index = {r.index: r for r in harness.load_rows(harness.repo_path(test))}
    rows = [by_index[r.index] for r in results]
    grouped = harness.by_group(rows, results, summarise)
    payload["summary"] = grouped
    run_at = payload.get("run_at") or harness.saved_run_at(path.with_suffix(".md"))
    payload["run_at"] = run_at
    setup = harness.Setup(engine=None, model=payload["model"], settings=payload["settings"], closers=[])
    return payload, markdown(setup, payload.get("test", test), grouped, run_at)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    harness.add_common_args(parser)
    parser.add_argument("--from-saved", type=Path, default=None,
                        help="recompute the summary of a saved .json from its rows (no model)")  # fmt: skip
    args = parser.parse_args(argv)
    harness.check_args(parser, args)
    harness.setup_logging(args.verbose)
    if args.from_saved:
        payload, report = resummarise(harness.repo_path(str(args.from_saved)), args.test)
        stem = harness.write_saved(args.from_saved, payload, report)
        sys.stdout.write(report + f"\nRewritten: {stem}.json and {stem}.md\n")
        return 0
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
    run_at = harness.now()
    payload = {
        "model": setup.model,
        "test": Path(args.test).name,
        "settings": setup.settings,
        "run_at": run_at,
        "summary": grouped,
        "rows": [asdict(r) for r in results],
    }
    report = markdown(setup, args.test, grouped, run_at)
    stem = harness.write_results("local_score", args.label or setup.model, payload, report)
    sys.stdout.write(report)
    sys.stdout.write(f"\nWritten: {stem}.json and {stem}.md\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
