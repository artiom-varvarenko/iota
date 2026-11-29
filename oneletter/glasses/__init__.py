"""The glasses: a display for what was heard and the reply options, and a touch bar to pick one.

`make_glasses(cfg)` returns the driver named in the config: `SimGlasses` (no hardware), `G1Glasses`
(Even Realities G1 on the stock firmware) or `G1Cfw` (the G1 on Glassly's firmware, drawing scenes). All
follow the `Glasses` protocol below.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from .layout import render
from .sim import SimGlasses

if TYPE_CHECKING:
    from ..config import Config, GlassesConfig

__all__ = ["Glasses", "SimGlasses", "make_glasses", "render"]

log = logging.getLogger(__name__)


class Glasses(Protocol):
    connected: bool

    async def start(self) -> None: ...
    async def show(self, lines: list[str]) -> None: ...  # replace what is on the display
    async def stop(self) -> None: ...
    def on_tap(self, handler: Callable[[str], None]) -> None: ...  # "left" | "right" | "ok" | "back"


def make_glasses(cfg: Config | GlassesConfig | None = None) -> Glasses:
    """The driver `cfg.glasses.driver` asks for ("sim", "g1", "g1cfw"); the `[glasses]` section alone works
    too. Importing bleak is deferred so the simulator never needs it. A driver may expose `last_ms`."""
    cfg = getattr(cfg, "glasses", cfg)
    driver = getattr(cfg, "driver", "sim")
    if driver == "g1":
        from .g1 import G1Glasses

        # A crowded room can hold several G1 pairs; a channel (the number in G1_<channel>_L_...) pins one.
        return G1Glasses(channel=getattr(cfg, "channel", "") or None)
    if driver == "g1cfw":
        try:
            from .g1cfw import G1Cfw

            return G1Cfw.from_config(cfg)
        except Exception as exc:  # noqa: BLE001 - any failure here means: run on the simulator
            log.warning("glasses driver 'g1cfw' not available (%s); using the simulator", exc)
    return SimGlasses()
