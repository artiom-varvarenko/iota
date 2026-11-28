"""The README states the measured results and points at setup steps that exist."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_answer_buttons_results_are_in_the_readme():
    assert "no tuned student yet" not in README.lower()
    assert "no tuned answer-buttons model" not in README.lower()
    for score in ("21.4%", "94.8%", "22.0%", "94.5%", "35.0%", "94.2%", "92.5%", "90.2%"):
        assert score in README, score
    for adapter in (
        "fae7eb3c-3846-40b2-8643-3ab4e49533c5",
        "c1a7cc4d-3257-4651-8373-ad8e30515181",
        "749187d2-3b99-4c63-a579-3fa8dabd374f",
    ):
        assert adapter in README, adapter
    assert "4,000" in README


def test_answer_buttons_laptop_result_file_exists():
    assert "eval/results/buttons_qr-0.8b-tuned-vulkan.md" in README
    assert (ROOT / "eval/results/buttons_qr-0.8b-tuned-vulkan.md").is_file()
    assert (ROOT / "models/runtime/serve_gpu.sh").is_file()


def test_glassly_driver_is_documented():
    assert 'driver = "g1cfw"' in README
    assert "tools/glasses_cfw_check.py" in README
    assert "(docs/glasses-glassly.md)" in README
    assert "https://github.com/tetramo-labs/glassly-g1-cfw" in README
    assert "glasses driver follows the\n  published protocol" not in README


def test_paths_named_in_the_readme_exist():
    for rel in sorted(set(re.findall(r"`((?:tools|docs|eval|models)/[\w./-]+\.(?:py|md|sh))`", README))):
        assert (ROOT / rel).exists(), rel
    for rel in re.findall(r"\]\(((?:docs/)?[\w.-]+\.md)\)", README):
        assert (ROOT / rel).exists(), rel


def test_glasses_drivers_named_in_the_readme_are_accepted_by_the_config():
    from oneletter.config import _CHOICES  # noqa: PLC0415

    drivers = set(re.findall(r'\[glasses\] driver = "(\w+)"', README))
    assert drivers >= {"g1", "g1cfw"}
    assert drivers <= set(_CHOICES[("glasses", "driver")])
