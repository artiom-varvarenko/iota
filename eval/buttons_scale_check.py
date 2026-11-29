"""What the answer buttons on the screen are, now that the app adds "scale" options to some open questions.

    uv run python eval/buttons_scale_check.py        # from the saved tuned 0.8B answers, no model
    uv run python eval/buttons_scale_check.py --run eval/results/buttons_<label>.json --label <label>

The tuned 0.8B is scored on its contract: the kind (yes_no, choice, open) and the options, exactly. Its
contract has no "scale" kind. Since this morning the app (`oneletter/engine.py`, `SuggestionEngine.buttons`)
adds options from rules (`scale_buttons`, kind "scale") when the model, or the rules standing in for it,
says "open" to a question about an amount, a time or a feeling. This script keeps the two apart:

1. it recounts the model's own score from the saved raw answers with the app's parser (model alone, and
   with the rules where its answer is unusable), which the scale rules cannot change;
2. it applies the app's whole path to every row (model, rules where unusable, then the scale rules on an
   "open" result) and lists every row where the scale rules add options, with the test set's label;
3. it does the same for the rules alone (the app with no button model);
4. it attaches a judgement of each listed row (helpful, harmless or wrong for that question) from
   `eval/buttons_scale_judgements.json`. Those judgements were written by an AI agent who read each
   question; they are not measured, and the script fails when a listed row has none.

No model and no network. Writes results/buttons_scale_<label>.json and .md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oneletter.engine import load_rows, parse_buttons, rule_buttons, scale_buttons  # noqa: E402
from oneletter.state import Buttons  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "results"
DEFAULT_RUN = RESULTS / "buttons_qr-0.8b-tuned-vulkan.json"
DEFAULT_TEST = ROOT / "models/quick-replies/test.jsonl"
JUDGEMENTS = Path(__file__).resolve().parent / "buttons_scale_judgements.json"
VERDICTS = ("helpful", "harmless", "wrong")


def saved_answers(run: dict) -> list[dict]:
    """The per-row raw answers of a saved buttons run, in either of the two saved layouts."""
    if "rows_detail" in run:
        return run["rows_detail"]
    return run["model"]["rows"]


def same(got: Buttons | None, want: Buttons) -> bool:
    return got is not None and got.kind == want.kind and got.options == want.options


def app_path(heard: str, model: Buttons | None) -> tuple[Buttons, Buttons | None]:
    """(what the model or the rules said, the scale options the app shows instead, or None)."""
    found = model or rule_buttons(heard)
    scale = scale_buttons(heard) if found.kind == "open" else None
    return found, scale


def check(test: Path, run_path: Path, judgements: dict) -> dict:
    rows = load_rows(str(test))
    answers = saved_answers(json.loads(run_path.read_text(encoding="utf-8")))
    if [a["heard"] for a in answers] != [h for h, _ in rows]:
        raise ValueError(f"{run_path} does not hold the rows of {test} in order")
    verdicts = judgements["rows"]
    model_alone = with_rules = app_equal = 0
    listed: list[dict] = []
    rules_only: list[int] = []
    for i, ((heard, want), answer) in enumerate(zip(rows, answers, strict=True)):
        model = parse_buttons(answer["raw"])
        model_alone += same(model, want)
        found, scale = app_path(heard, model)
        with_rules += same(found, want)
        app_equal += scale is None and same(found, want)
        if scale is not None:
            if heard not in verdicts:
                raise ValueError(f"row {i} gets scale options but has no judgement: {heard!r}")
            listed.append(
                {
                    "index": i,
                    "heard": heard,
                    "label": want.__dict__,
                    "model_said": found.kind,
                    "options_added": scale.options,
                    "verdict": verdicts[heard]["verdict"],
                    "why": verdicts[heard]["why"],
                }
            )
        _rules, rule_scale = app_path(heard, None)
        if rule_scale is not None:
            rules_only.append(i)
    open_rows = sum(w.kind == "open" for _, w in rows)
    on_open = [r for r in listed if r["label"]["kind"] == "open"]
    stale = sorted(set(verdicts) - {r["heard"] for r in listed})
    return {
        "test": str(test.relative_to(ROOT)) if test.is_relative_to(ROOT) else str(test),
        "run": str(run_path.relative_to(ROOT)) if run_path.is_relative_to(ROOT) else str(run_path),
        "rows": len(rows),
        "open_rows": open_rows,
        "model_alone_exact": model_alone,
        "with_rules_exact": with_rules,
        "app_equal_to_label": app_equal,
        "scale_rows": len(listed),
        "scale_rows_on_open_labels": len(on_open),
        "scale_rows_on_other_labels": len(listed) - len(on_open),
        "verdicts": {v: sum(r["verdict"] == v for r in listed) for v in VERDICTS},
        "judged_by": judgements["judged_by"],
        "verdict_scale": judgements["scale"],
        "listed": listed,
        "rules_only_scale_rows": len(rules_only),
        "rules_only_same_rows": rules_only == [r["index"] for r in listed],
        "judgements_not_used": stale,
        "missed_by_the_rules": judgements.get("missed", {}),
    }


def markdown(r: dict, command: str) -> str:
    n = r["rows"]
    v = r["verdicts"]
    lines = [
        "# Answer buttons: the model's score and the scale options the app adds",
        "",
        f"- Test set: `{r['test']}`, {n} rows ({r['open_rows']} labelled open)",
        f"- Model answers: `{r['run']}` (the saved raw answers, parsed by `oneletter.engine.parse_buttons`)",
        f"- Command: `{command}`",
        "",
        "| | Rows |",
        "|---|---|",
        f"| Tuned 0.8B alone, exact on its contract (kind and options) | {r['model_alone_exact']} of {n} |",
        f"| The same with the rules where its answer is unusable | {r['with_rules_exact']} of {n} |",
        f'| Rows where the app adds scale options to an "open" answer | {r["scale_rows"]} of {n} |',
        f"| ... of those, labelled open in the test set | {r['scale_rows_on_open_labels']} of "
        f"{r['open_rows']} |",
        f"| ... labelled yes_no or choice | {r['scale_rows_on_other_labels']} |",
        f"| Rows where the app's buttons equal the label exactly | {r['app_equal_to_label']} of {n} |",
        f"| Rules alone (no model): rows with scale options added | {r['rules_only_scale_rows']} "
        f"(the same rows: {'yes' if r['rules_only_same_rows'] else 'no'}) |",
        "",
        f"Judgement of the {r['scale_rows']} rows: **{v['helpful']} helpful, {v['harmless']} harmless, "
        f"{v['wrong']} wrong**. Judged by {r['judged_by']}.",
        "",
    ]
    lines += [f"- {k}: {d}" for k, d in r["verdict_scale"].items()]
    lines += ["", "| Row | Heard | Options added | Judgement | Why |", "|---|---|---|---|---|"]
    for x in r["listed"]:
        lines.append(
            f"| {x['index']} | {x['heard']} | {', '.join(x['options_added'])} | {x['verdict']} | {x['why']} |"
        )
    if r["missed_by_the_rules"]:
        lines += [
            "",
            "Open questions the rules leave without options although their lists would fit (same judge):",
        ]
        lines += [f'- "{h}": {why}' for h, why in r["missed_by_the_rules"].items()]
    lines += [
        "",
        'The model\'s own score cannot change: the scale rules run after it, only on an "open" answer. The '
        "test set labels every open question with no options, so a row with scale options no longer equals "
        "its label. That is a change in what the app shows, not a model error, so it is judged above.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--test", default=str(DEFAULT_TEST))
    p.add_argument("--run", default=str(DEFAULT_RUN), help="a saved eval/buttons_score.py run of the model")
    p.add_argument("--judgements", default=str(JUDGEMENTS))
    p.add_argument("--label", default="qr-0.8b-tuned-vulkan")
    args = p.parse_args(argv)
    judgements = json.loads(Path(args.judgements).read_text(encoding="utf-8"))
    result = check(Path(args.test).resolve(), Path(args.run).resolve(), judgements)
    command = (
        "python eval/buttons_scale_check.py " + " ".join(argv if argv is not None else sys.argv[1:])
    ).strip()
    result["command"] = command
    RESULTS.mkdir(exist_ok=True)
    stem = f"buttons_scale_{args.label}"  # no with_suffix: labels hold dots ("qr-0.8b-...")
    (RESULTS / f"{stem}.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    md = markdown(result, command)
    (RESULTS / f"{stem}.md").write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
