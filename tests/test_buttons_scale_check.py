"""The saved scale-options check must match the rules in the code and the saved model answers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import buttons_scale_check  # noqa: E402

SAVED = ROOT / "eval/results/buttons_scale_qr-0.8b-tuned-vulkan.json"


def test_the_saved_scale_check_matches_the_code() -> None:
    saved = json.loads(SAVED.read_text(encoding="utf-8"))
    judgements = json.loads(buttons_scale_check.JUDGEMENTS.read_text(encoding="utf-8"))
    fresh = buttons_scale_check.check(
        buttons_scale_check.DEFAULT_TEST, buttons_scale_check.DEFAULT_RUN, judgements
    )
    fresh["command"] = saved["command"]
    assert fresh == saved, "run: uv run python eval/buttons_scale_check.py"


def test_the_scale_rules_leave_the_model_score_alone() -> None:
    saved = json.loads(SAVED.read_text(encoding="utf-8"))
    assert (saved["model_alone_exact"], saved["with_rules_exact"]) == (327, 328)
    assert saved["scale_rows_on_other_labels"] == 0
    assert saved["app_equal_to_label"] + saved["scale_rows"] == saved["with_rules_exact"]
    assert sum(saved["verdicts"].values()) == saved["scale_rows"]
    assert saved["judgements_not_used"] == []


def test_a_row_with_scale_options_and_no_judgement_fails() -> None:
    judgements = json.loads(buttons_scale_check.JUDGEMENTS.read_text(encoding="utf-8"))
    judgements["rows"].pop("how was your weekend")
    try:
        buttons_scale_check.check(
            buttons_scale_check.DEFAULT_TEST, buttons_scale_check.DEFAULT_RUN, judgements
        )
    except ValueError as exc:
        assert "no judgement" in str(exc)
    else:
        raise AssertionError("a row without a judgement must fail")
