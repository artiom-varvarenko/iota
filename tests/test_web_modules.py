"""Every page script parses as an ES module (a module refuses things a plain script allows, such as two
functions with the same name), and the stage page has the canvas that mirrors the glasses."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "oneletter" / "web"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("name", ["phone.js", "stage.js", "shared.js"])
def test_page_script_parses_as_a_module(name: str, tmp_path: Path) -> None:
    copy = tmp_path / (name.removesuffix(".js") + ".mjs")
    copy.write_text((WEB / name).read_text())
    done = subprocess.run([NODE, "--check", str(copy)], capture_output=True, text=True, timeout=30)  # noqa: S603
    assert done.returncode == 0, done.stderr


def test_stage_has_the_glasses_canvas() -> None:
    html = (WEB / "stage.html").read_text()
    assert 'id="glasses-canvas"' in html and 'width="640"' in html and 'height="200"' in html
    js = (WEB / "stage.js").read_text()
    assert "drawScene" in js and "g1cfw" in js


def test_phone_has_the_x_that_drops_what_was_heard() -> None:
    html = (WEB / "phone.html").read_text()
    assert 'id="heard-drop"' in html and 'aria-label="Drop what was heard"' in html
    js = (WEB / "phone.js").read_text()
    wiring = js[js.index("$('heard-drop').addEventListener") :]
    wiring = wiring[: wiring.index("});") + 3]
    assert "type: 'drop_heard'" in wiring and "action.at = state.heard.at" in wiring
    assert "sendSpeaking" not in wiring  # dropping never speaks
    assert "case 'drop_heard':" in js  # the phone's own demo does it too
    assert "$('heard-drop').hidden = !state.heard;" in js


def test_stage_drops_what_was_heard_on_the_delete_key_and_the_x() -> None:
    js = (WEB / "stage.js").read_text()
    body = js[js.index("function dropHeard()") : js.index("function navAllowed")]
    assert 'type: "drop_heard"' in body and "latest.heard.at" in body
    assert 'e.key !== "Delete"' in body and '"INPUT"' in body  # not while typing into the heard field
    assert "bindDropKey();" in js
    assert '"heard-drop"' in js and "dropHeard();" in js[js.index("function drawHeardNow") :]
