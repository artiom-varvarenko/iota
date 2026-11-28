"""The glasses: a display for what was heard and the reply options, and a touch bar to pick one.

`make_glasses(cfg)` returns the driver named in the config: `SimGlasses` (no hardware) or `G1Glasses`
(Even Realities G1 over Bluetooth). Both follow the `Glasses` protocol below.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from .layout import render
from .sim import SimGlasses

if TYPE_CHECKING:
    from ..config import GlassesConfig

__all__ = ["Glasses", "SimGlasses", "make_glasses", "render"]


class Glasses(Protocol):
    connected: bool

    async def start(self) -> None: ...
    async def show(self, lines: list[str]) -> None: ...  # replace what is on the display
    async def stop(self) -> None: ...
    def on_tap(self, handler: Callable[[str], None]) -> None: ...  # "left" | "right" | "ok" | "back"


def make_glasses(cfg: GlassesConfig | None = None) -> Glasses:
    """The driver the config asks for. Importing bleak is deferred so the simulator never needs it."""
    driver = getattr(cfg, "driver", "sim")
    if driver == "g1":
        from .g1 import G1Glasses

        # A crowded room can hold several G1 pairs; a channel (the number in G1_<channel>_L_...) pins one.
        return G1Glasses(channel=getattr(cfg, "channel", "") or None)
    return SimGlasses()
