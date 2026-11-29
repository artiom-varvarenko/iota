"""Nothing the app runs or serves points at the internet: pages load no remote files, servers are local."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "oneletter" / "web"
URL = re.compile(r"https?://([^/\"'\s:)]+)")
LOCAL = {"127.0.0.1", "localhost", "{shown}", "{host}"}


def test_the_pages_load_nothing_from_another_host() -> None:
    remote = re.compile(
        r"""(?:src|href|action)\s*=\s*["']\s*(?:https?:)?//|url\(\s*["']?(?:https?:)?//|"""
        r"""(?:import|from)\s*\(?\s*["'](?:https?:)?//|fetch\(\s*["'](?:https?:)?//"""
    )
    for path in sorted(WEB.iterdir()):
        if path.suffix in {".html", ".js", ".css"}:
            assert not remote.search(path.read_text(encoding="utf-8")), path.name


def test_every_server_address_in_the_code_and_the_example_config_is_local() -> None:
    files = [*sorted((ROOT / "oneletter").rglob("*.py")), ROOT / "config.example.toml"]
    for path in files:
        source = path.read_text(encoding="utf-8")
        for host in URL.findall(source):
            # The only other URL is the credit to the glasses firmware project in a docstring.
            assert host in LOCAL or host == "github.com", (path.name, host)
