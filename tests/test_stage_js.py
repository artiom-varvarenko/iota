"""stage.js: the pairing QR code shows only on /stage?pair=1 (the plain stage page is projected and recorded).

The function under test is cut out of the module source and run in node with stand-in DOM objects.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STAGE_JS = Path(__file__).resolve().parents[1] / "oneletter" / "web" / "stage.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def function_source(name: str) -> str:
    src = STAGE_JS.read_text()
    match = re.search(rf"^function {name}\(\) \{{\n.*?^\}}\n", src, re.S | re.M)
    assert match, f"{name} not found in stage.js"
    return match.group(0)


def run_setup_qr(search: str, demo: bool = False) -> dict:
    script = f"""
const location = {{ search: {json.dumps(search)} }};
const DEMO = {json.dumps(demo)};
const img = {{
  hidden: false, src: "", listeners: {{}}, addEventListener(t, f) {{ this.listeners[t] = f; }},
}};
const note = {{ textContent: "Scan to open the keyboard on the phone" }};
const $ = (id) => ({{ "qr-img": img, "qr-note": note }})[id];
{function_source("setupQr")}
setupQr();
const before = {{ src: img.src, hidden: img.hidden, note: note.textContent }};
if (img.listeners.error) img.listeners.error();
console.log(JSON.stringify({{ ...before, hasError: !!img.listeners.error, afterError: note.textContent }}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True)  # noqa: S603
    return json.loads(out.stdout)


@pytest.mark.parametrize("search", ["", "?pair=0", "?t=abc", "?pair=yes"])
def test_plain_stage_does_not_load_the_qr_code(search: str) -> None:
    r = run_setup_qr(search)
    assert r["src"] == ""
    assert r["hidden"] is True
    assert "/stage?pair=1" in r["note"]


def test_pairing_stage_loads_the_qr_code_and_keeps_the_error_note() -> None:
    r = run_setup_qr("?pair=1")
    assert r["src"] == "/qr.svg"
    assert r["hidden"] is False
    assert r["note"] == "Scan to open the keyboard on the phone"
    assert r["hasError"] is True
    assert r["afterError"] == "No QR code: the hub did not serve /qr.svg."


def test_demo_never_loads_the_qr_code_even_when_pairing() -> None:
    r = run_setup_qr("?demo=1&pair=1", demo=True)
    assert r["src"] == ""
    assert r["hidden"] is True
    assert r["note"] == "The QR code for the phone appears when the hub runs."
