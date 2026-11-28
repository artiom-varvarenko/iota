"""Checks on docs/hardware.md.

The repo is public, so the doc may only use made-up G1 device names as examples, never the
advertised names of a real pair (the suffix identifies one physical device).
"""

import re
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "hardware.md"

# The only G1 device names the doc is allowed to show. They are invented.
EXAMPLE_NAMES = {"Even G1_12_L_ABCDEF", "Even G1_12_R_123456"}

G1_NAME = re.compile(r"Even G1_\d+_[LR]_[0-9A-Za-z]+")


def test_hardware_doc_uses_only_made_up_device_names():
    names = set(G1_NAME.findall(DOC.read_text(encoding="utf-8")))
    assert names, "the doc should still show an example arm name"
    assert names <= EXAMPLE_NAMES, f"real-looking device names in docs/hardware.md: {names - EXAMPLE_NAMES}"
