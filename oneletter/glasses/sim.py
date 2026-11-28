"""Simulated glasses: keeps the last screen so the stage page can mirror it, and reports connected."""

from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

TAP_DIRS = ("left", "right", "ok", "back")


class SimGlasses:
    name = "sim"

    def __init__(self) -> None:
        self.connected = True
        self.lines: list[str] = []
        self._handlers: list[Callable[[str], None]] = []

    async def start(self) -> None:
        self.connected = True

    async def show(self, lines: list[str]) -> None:
        self.lines = list(lines)

    async def stop(self) -> None:
        return None

    def on_tap(self, handler: Callable[[str], None]) -> None:
        self._handlers.append(handler)

    def tap(self, direction: str) -> None:
        """Pretend the touch bar was used; for tests and demos."""
        if direction not in TAP_DIRS:
            raise ValueError("dir must be one of " + ", ".join(TAP_DIRS))
        for handler in list(self._handlers):
            try:
                handler(direction)
            except Exception:  # one bad handler must not stop the others
                log.exception("tap handler failed")
