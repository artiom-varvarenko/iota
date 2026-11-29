"""Configuration: TOML read over built-in defaults."""

from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class HubConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    lan: bool = False


@dataclass
class StoreConfig:
    path: str = "~/.local/share/oneletter/phrases.sqlite"


@dataclass
class SentenceConfig:
    base_url: str = "http://127.0.0.1:8083/v1"  # the tuned 4B on the GPU; 8081 is the 2B on the CPU
    model: str = "initials-expand"
    contract: str = "models/initials-expand/job_description.json"
    samples: int = 6
    temperature: float = 0.8
    timeout: float = 4.0
    enabled: bool = True


@dataclass
class ButtonsConfig:
    base_url: str = "http://127.0.0.1:8082/v1"
    model: str = "quick-replies"
    contract: str = "models/quick-replies/job_description.json"
    timeout: float = 3.0
    enabled: bool = True  # the built-in rules answer when the server does not


@dataclass
class SttConfig:
    enabled: bool = False
    capture: list[str] = field(
        default_factory=lambda: ["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", "-"]
    )
    transcribe: list[str] = field(
        default_factory=lambda: ["/usr/lib/voxtype/voxtype-vulkan", "transcribe", "{wav}"]
    )
    min_seconds: float = 0.5
    max_seconds: float = 12.0
    silence_seconds: float = 0.7
    # The loaded recogniser (models/runtime/serve_stt.sh); "" = always use the per-utterance command.
    server: str = "http://127.0.0.1:8085"


@dataclass
class TtsConfig:
    backend: str = "espeak"
    voice: str = "en"
    play: list[str] = field(default_factory=lambda: ["pw-play", "{wav}"])
    cache: str = "~/.cache/oneletter/tts"


@dataclass
class TranslateConfig:
    """Live translation (docs/translation.md). Off unless `other` names the other person's language."""

    other: str = ""  # the other person's language, e.g. "de"; "" = off, and nothing else changes
    user: str = "en"  # the user's language; Whisper translates speech only into English
    # A second, multilingual recogniser that turns the other person's speech into English text
    # (models/runtime/serve_stt.sh with MODEL=ggml-small-q5_1.bin LANGUAGE=de TRANSLATE=1 PORT=8086).
    server: str = "http://127.0.0.1:8086"
    # The reply is translated by the untouched base model: the sentence server with its adapter off.
    base_url: str = "http://127.0.0.1:8083/v1"
    model: str = "initials-expand"
    timeout: float = 2.0  # seconds to wait for a translation that was not prepared ahead; then English
    voice: str = "espeak"  # the other language's voice: "espeak" (espeak-ng) or "phonon" (if installed)


@dataclass
class GlassesConfig:
    driver: str = "sim"
    width: int = 38
    lines: int = 5
    channel: str = ""  # G1 pair to use: the number in G1_<channel>_L_...; empty = the only pair in range
    force_panel: bool = False  # g1cfw: draw even when the glasses are not worn
    head: bool = False  # g1cfw: head gestures as nav directions


@dataclass
class RemoteConfig:
    evdev_name: str = ""


@dataclass
class TreeConfig:
    enabled: bool = False  # the answer tree (oneletter/tree.py); off = the pad as without it
    phrases: str = ""  # the phrase file; empty = oneletter/answer_tree.toml
    # Fuller "Yes ..." / "No ..." answers written for the question by the untouched base model (the sentence
    # server with its adapter switched off for that request; oneletter/fuller.py). Not measured.
    fuller: bool = False
    fuller_timeout: float = 12.0  # background only: level one never waits for it


@dataclass
class Config:
    hub: HubConfig = field(default_factory=HubConfig)
    store: StoreConfig = field(default_factory=StoreConfig)
    sentence: SentenceConfig = field(default_factory=SentenceConfig)
    buttons: ButtonsConfig = field(default_factory=ButtonsConfig)
    stt: SttConfig = field(default_factory=SttConfig)
    tts: TtsConfig = field(default_factory=TtsConfig)
    translate: TranslateConfig = field(default_factory=TranslateConfig)
    glasses: GlassesConfig = field(default_factory=GlassesConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    tree: TreeConfig = field(default_factory=TreeConfig)


_CHOICES: dict[tuple[str, str], tuple[str, ...]] = {
    ("tts", "backend"): ("phonon", "piper", "espeak"),
    ("glasses", "driver"): ("sim", "g1", "g1cfw"),
    ("translate", "user"): ("en",),
    ("translate", "voice"): ("espeak", "phonon"),
}


def _coerce(section: str, key: str, value: Any, default: Any) -> Any:
    where = f"[{section}] {key}"
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{where} must be true or false")
        return value
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{where} must be a whole number")
        return value
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{where} must be a number")
        return float(value)
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError(f"{where} must be a string")
        choices = _CHOICES.get((section, key))
        if choices and value not in choices:
            raise ValueError(f"{where} must be one of {', '.join(choices)}")
        return value
    if isinstance(default, list):
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{where} must be a non-empty list of strings")
        return list(value)
    raise ValueError(f"{where} has an unsupported type")


def _expand(path: str) -> str:
    """Expand ~ in a local path; ':memory:' and the like stay as they are."""
    return path if path.startswith(":") else str(Path(path).expanduser())


def expand_path(path: str) -> str:
    """A path as the config stores it (~ expanded, ':memory:' kept)."""
    return _expand(path)


DEFAULT_STORE_PATH = _expand(StoreConfig().path)


def _contract_path(path: str) -> str:
    """Relative contract paths are relative to the repo, so the hub can start from any folder."""
    p = Path(path).expanduser()
    return str(p if p.is_absolute() else REPO_ROOT / p)


def from_dict(data: dict[str, Any]) -> Config:
    cfg = Config()
    for section, values in data.items():
        if section not in {f.name for f in dataclasses.fields(Config)}:
            raise ValueError(f"unknown section [{section}]")
        if not isinstance(values, dict):
            raise ValueError(f"[{section}] must be a table")
        target = getattr(cfg, section)
        known = {f.name for f in dataclasses.fields(target)}
        for key, value in values.items():
            if key not in known:
                raise ValueError(f"unknown key [{section}] {key}")
            setattr(target, key, _coerce(section, key, value, getattr(target, key)))
    cfg.store.path = _expand(cfg.store.path)
    cfg.tts.cache = _expand(cfg.tts.cache)
    cfg.sentence.contract = _contract_path(cfg.sentence.contract)
    cfg.buttons.contract = _contract_path(cfg.buttons.contract)
    if cfg.translate.other:
        from .translate import LANGUAGES  # only when it is switched on

        if cfg.translate.other not in LANGUAGES:
            raise ValueError("[translate] other must be one of " + ", ".join(sorted(LANGUAGES)))
        if cfg.translate.other == cfg.translate.user:
            raise ValueError("[translate] other must differ from user")
    return cfg


def load(path: str | None) -> Config:
    """Read the TOML file at `path` over the defaults; None gives the defaults."""
    if path is None:
        return from_dict({})
    with open(Path(path).expanduser(), "rb") as f:
        return from_dict(tomllib.load(f))
