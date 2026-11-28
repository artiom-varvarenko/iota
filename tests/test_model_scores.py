"""The sentence model's score file must match the scores published in BUILD_SPEC.md section 10."""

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
