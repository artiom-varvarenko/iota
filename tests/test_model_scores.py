"""The sentence model's score file must match the scores measured on the distil labs platform."""

import json
from pathlib import Path

SCORES = Path(__file__).resolve().parent.parent / "models" / "initials-expand" / "scores.json"

GROUPS = [
    "other person spoke first",
    "user starts, nothing heard",
    "letters only",
    "one or two whole words typed",
    "2 to 4 words",
    "5 to 6 words",
    "7 to 9 words",
]


def load():
    return json.loads(SCORES.read_text())


def student(data, name):
    return next(s for s in data["students"] if s["model"] == name)


def test_every_student_has_the_same_fields():
    data = load()
    for s in data["students"]:
        assert set(s) == {"model", "untouched", "tuned", "epochs", "training_rows", "platform_id"}, s["model"]


def test_tuned_4b_is_the_finished_full_data_run():
    s = student(load(), "Qwen3.5-4B")
    assert s["tuned"] == 51.5
    assert s["untouched"] == 6.6
    assert s["epochs"] == 5
    assert s["training_rows"] == 19907
    assert s["platform_id"] == "6c3bc265-bcce-4a2b-8a2d-05ba49f9de49"


def test_other_students_unchanged():
    data = load()
    assert student(data, "Qwen3.5-0.8B")["tuned"] == 38.9
    assert student(data, "Qwen3.5-2B")["tuned"] == 44.4


def test_by_situation_has_all_seven_groups():
    data = load()
    assert list(data["tuned_4b_by_situation"]) == GROUPS
    assert list(data["tuned_2b_by_situation"]) == GROUPS
    assert list(data["tuned_4b_by_situation"].values()) == [60.6, 31.1, 48.3, 61.2, 55.6, 57.6, 41.2]
    assert list(data["tuned_2b_by_situation"].values()) == [50.4, 31.1, 38.9, 61.2, 51.1, 51.8, 30.9]


# The hand-written score files against the platform's own exports and per-row predictions.

MODELS = SCORES.parent.parent
ROWS = {"initials-expand": 198, "quick-replies": 346}


def export(task):
    return json.loads((MODELS / task / "platform" / "metrics.json").read_text())


def predictions(task, name):
    path = next((MODELS / task / "platform").glob(f"predictions_{name}_*.jsonl"))
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_scores_files_match_the_platform_exports():
    for task in ROWS:
        scores = json.loads((MODELS / task / "scores.json").read_text())
        exported = {s["platform_id"]: s for s in export(task)["students"]}
        for s in scores["students"]:
            e = exported[s["platform_id"]]
            assert s["untouched"] == round(100 * e["base_model_performance"]["binary"], 1), s
            assert s["tuned"] == round(100 * e["tuned_model_performance"]["binary"], 1), s
            fields = ("model", "epochs", "training_rows")
            assert [s[f] for f in fields] == [e[f] for f in fields], s
    teachers = [e for e in export("initials-expand")["evaluations"] if "teacher" in e["note"]]
    runs = load()["references"][0]["runs"]
    assert [round(100 * e["teacher_performance"]["binary"], 1) for e in teachers] == runs


def test_tuned_scores_recount_from_the_platform_predictions():
    test = {
        task: [json.loads(line) for line in (MODELS / task / "test.jsonl").read_text().splitlines()]
        for task in ROWS
    }
    for task, name, score in (
        ("initials-expand", "tuned-qwen3.5-4b", 51.5),
        ("initials-expand", "tuned-qwen3.5-2b", 44.4),
        ("initials-expand", "teacher-run1", 44.9),
        ("initials-expand", "teacher-run2", 42.9),
        ("initials-expand", "gemini-3.8-flash", 52.0),
        ("quick-replies", "tuned-qwen3.5-0.8b-e3", 94.8),
    ):
        rows = predictions(task, name)
        assert len(rows) == ROWS[task]
        refs = [next(m["content"] for m in r["messages"] if m["role"] == "assistant") for r in test[task]]
        assert [r["reference"] for r in rows] == refs, name  # the published test set, in order
        exact = sum(r["prediction"].strip() == r["reference"] for r in rows)
        assert exact == sum(r["binary"] for r in rows), name  # the platform's own score per row
        assert round(100 * exact / ROWS[task], 1) == score, name


def test_by_situation_recounts_from_the_platform_predictions():
    import sys  # noqa: PLC0415

    sys.path.insert(0, str(MODELS.parent / "eval"))
    import harness  # noqa: PLC0415

    rows = harness.load_rows(MODELS / "initials-expand" / "test.jsonl")
    keys = [("heard", "other spoke first"), ("heard", "user starts"), ("typed", "letters only"),
            ("typed", "with whole words"), ("length", "2-4 words"), ("length", "5-6 words"),
            ("length", "7-9 words")]  # fmt: skip
    for name, field in (
        ("tuned-qwen3.5-4b", "tuned_4b_by_situation"),
        ("tuned-qwen3.5-2b", "tuned_2b_by_situation"),
    ):
        preds = predictions("initials-expand", name)
        got = []
        for key, value in keys:
            member = [p for row, p in zip(rows, preds, strict=True) if harness.groups(row)[key] == value]
            got.append(round(100 * sum(p["binary"] for p in member) / len(member), 1))
        assert got == list(load()[field].values()), name


# Tried after round 1 (29 Nov), none of it in the app: models/initials-expand/platform/later_runs.json.


def later():
    return json.loads((MODELS / "initials-expand" / "platform" / "later_runs.json").read_text())


def test_later_runs_have_the_same_fields_and_are_not_the_app_model():
    data = later()
    fields = {"label", "round", "platform_id", "model", "epochs", "training_rows", "dataset_id", "test_set",
              "change", "base_model_performance", "tuned_model_performance"}  # fmt: skip
    app = student(load(), "Qwen3.5-4B")["platform_id"]
    for s in data["students"]:
        assert set(s) == fields, s["label"]
        assert s["platform_id"] != app, s["label"]
        rows = 255 if "test_short_v1" in s["test_set"] else 198
        for which in ("base_model_performance", "tuned_model_performance"):
            n = s[which]["binary"] * rows
            assert abs(n - round(n)) < 1e-6, (s["label"], which)  # a whole number of rows


def test_later_deployed_scores_recount_from_their_answers():
    folder = MODELS / "initials-expand"
    tests = {"short": "test_short_v1.jsonl", "v1": "test.jsonl"}
    for d in later()["deployments"]:
        for split, name in tests.items():
            test = [json.loads(line) for line in (folder / name).read_text().splitlines() if line.strip()]
            path = folder / "platform" / d[f"{split}_file"]
            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
            refs = [next(m["content"] for m in r["messages"] if m["role"] == "assistant") for r in test]
            assert [r["reference"] for r in rows] == refs, (d["label"], split)
            assert len(rows) == d[f"{split}_rows"]
            assert sum(r["prediction"].strip() == r["reference"] for r in rows) == d[f"{split}_exact"]
