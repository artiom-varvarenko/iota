"""The pairing code kept between runs, and how the hub's start uses it. Files only under tmp_path."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from oneletter import config, net
from oneletter.__main__ import announce, pairing_token, parse_args


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_state_folder_follows_xdg_state_home(tmp_path: Path) -> None:
    assert net.state_dir({"XDG_STATE_HOME": str(tmp_path)}) == tmp_path / "oneletter"
    home = Path.home() / ".local" / "state" / "oneletter"
    assert net.state_dir({}) == home
    assert net.state_dir({"XDG_STATE_HOME": "relative/dir"}) == home  # the spec says ignore relative paths


def test_a_code_is_made_once_and_reused(tmp_path: Path) -> None:
    path = tmp_path / "state" / "oneletter" / net.TOKEN_FILE
    first, reused = net.kept_token(path)
    assert not reused and len(first) >= 16
    assert path.read_text().strip() == first
    assert _mode(path) == 0o600 and _mode(path.parent) == 0o700  # for this user only

    again, reused = net.kept_token(path)
    assert reused and again == first  # a restart keeps the code, so the phone needs no new scan


def test_fresh_makes_a_new_code_and_keeps_it(tmp_path: Path) -> None:
    path = tmp_path / net.TOKEN_FILE
    first, _ = net.kept_token(path)
    second, reused = net.kept_token(path, fresh=True)
    assert not reused and second != first
    assert net.kept_token(path) == (second, True)
    assert _mode(path) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == [net.TOKEN_FILE]  # no temporary file left behind


@pytest.mark.parametrize("content", ["", "short", "has spaces in it, not a code!!", "x" * 200, "é" * 20])
def test_a_malformed_file_is_replaced(tmp_path: Path, content: str) -> None:
    path = tmp_path / net.TOKEN_FILE
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)
    token, reused = net.kept_token(path)
    assert not reused and token != content.strip()
    assert net.kept_token(path) == (token, True)


def test_a_file_others_can_read_is_not_trusted(tmp_path: Path) -> None:
    path = tmp_path / net.TOKEN_FILE
    old = net.new_token()
    path.write_text(old + "\n")
    path.chmod(0o644)
    token, reused = net.kept_token(path)
    assert not reused and token != old
    assert _mode(path) == 0o600


def test_a_symlink_is_not_followed(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.write_text(net.new_token())
    target.chmod(0o600)
    path = tmp_path / net.TOKEN_FILE
    path.symlink_to(target)
    token, reused = net.kept_token(path)
    assert not reused
    # The link itself was replaced, not written through.
    assert not path.is_symlink() and path.read_text().strip() == token
    assert target.read_text().strip() != token


def test_an_unwritable_folder_still_gives_a_code(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    with caplog.at_level(logging.WARNING, logger="oneletter.net"):
        token, reused = net.kept_token(blocker / "oneletter" / net.TOKEN_FILE)
    assert token and not reused
    assert "this run only" in caplog.text


def test_lan_mode_reuses_the_kept_code_and_new_pairing_replaces_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = config.load(None)
    cfg.hub.lan = True
    with caplog.at_level(logging.INFO, logger="oneletter"):
        first = pairing_token(cfg, parse_args(["--lan"]), tmp_path)
        second = pairing_token(cfg, parse_args(["--lan"]), tmp_path)
        third = pairing_token(cfg, parse_args(["--lan", "--new-pairing"]), tmp_path)
    assert first == second != third
    assert (tmp_path / net.TOKEN_FILE).read_text().strip() == third
    assert "kept from the last run" in caplog.text and "new (asked for)" in caplog.text


def test_without_lan_nothing_is_kept(tmp_path: Path) -> None:
    cfg = config.load(None)
    assert not cfg.hub.lan
    a = pairing_token(cfg, parse_args([]), tmp_path)
    b = pairing_token(cfg, parse_args([]), tmp_path)
    assert a != b and not os.listdir(tmp_path)


def test_the_phone_address_is_printed_and_logged(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    phone = "http://192.168.1.5:8765/?t=abc"
    with caplog.at_level(logging.INFO, logger="oneletter"):
        announce(8765, phone, lan=True)
    assert phone in capsys.readouterr().out
    assert f"phone address: {phone}" in caplog.text  # with a time stamp in the log file


def test_an_existing_folder_open_to_others_is_closed(tmp_path: Path) -> None:
    folder = tmp_path / "oneletter"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    token, reused = net.kept_token(folder / net.TOKEN_FILE)
    assert not reused and (folder / net.TOKEN_FILE).read_text().strip() == token
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
