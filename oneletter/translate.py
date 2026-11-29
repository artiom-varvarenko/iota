"""Live translation: the other person speaks another language, the user reads and answers in English.

Off unless `[translate] other` names a language; then nothing in this module is even imported.
- Hearing: a second, multilingual Whisper recogniser translates the speech into English itself (Whisper's
  own translate task); a second request to it keeps the speaker's own words for the stage page.
- Answering: the user answers in English as always. The chosen sentence is translated by the UNTOUCHED base
  model: the same sentence server, with the tuned adapter switched off for that one request. The options on
  screen are translated ahead, in the background, the way their audio is prepared ahead (`prepare`).
- Speaking: a voice for the other language (espeak-ng, or Gradium Phonon when installed). When a translation
  fails or does not pass the checks, the English sentence is spoken with the user's voice: never nothing.
None of this is the tuned model, and no score in the repo covers it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# The languages Whisper can translate from and espeak-ng can speak, with the script their text must be in.
LANGUAGES: dict[str, tuple[str, str]] = {
    "de": ("German", "latin"),
    "fr": ("French", "latin"),
    "es": ("Spanish", "latin"),
    "it": ("Italian", "latin"),
    "nl": ("Dutch", "latin"),
    "pt": ("Portuguese", "latin"),
    "pl": ("Polish", "latin"),
    "tr": ("Turkish", "latin"),
    "ru": ("Russian", "cyrillic"),
    "uk": ("Ukrainian", "cyrillic"),
}
MAX_TOKENS = 80  # a translated reply is one short sentence
CACHE = 256  # translations kept (the options shown, the quick replies, recent choices)
# llama.cpp's per-request adapter field: scale 0 switches the tuned adapter off for this request only
# (eval/sentence_baselines.py measures the untouched model the same way).
ADAPTER_OFF = {"lora": [{"id": 0, "scale": 0.0}]}


def name(lang: str) -> str:
    return LANGUAGES[lang][0]


def system_prompt(lang: str) -> str:
    return (
        f"Translate the user's English sentence into {name(lang)}. It is said aloud to a person in a "
        f"conversation. Reply with the {name(lang)} sentence only: no quotes, no notes, no English."
    )


_LABEL = re.compile(r"^\s*(?:translation|\w+ translation|german|french|spanish|italian|dutch|portuguese|"
                    r"polish|turkish|russian|ukrainian)\s*:\s*", re.IGNORECASE)  # fmt: skip
_QUOTES = "\"'“”„«»‘’"
_ENDS = re.compile(r"[.!?]+")


def _script_ok(textv: str, script: str) -> bool:
    for ch in textv:
        if not ch.isalpha():
            continue
        uname = unicodedata.name(ch, "")
        if script == "latin" and not uname.startswith("LATIN"):
            return False
        if script == "cyrillic" and not uname.startswith("CYRILLIC"):
            return False
    return True


def _sentences(textv: str) -> int:
    return len([p for p in _ENDS.split(textv) if p.strip()])


def check(english: str, answer: str, lang: str) -> str | None:
    """The answer cleaned, or None when it is not one plain sentence in the right script."""
    out = _LABEL.sub("", answer.strip()).strip().strip(_QUOTES).strip()
    if not out or "\n" in out or len(out) > 3 * len(english) + 30:
        return None
    if _sentences(out) > max(1, _sentences(english)):
        return None
    if not _script_ok(out, LANGUAGES[lang][1]):
        return None
    if out.casefold() == english.strip().casefold() and len(english.split()) > 1:
        return None  # the English came back untranslated
    return out


class Translator:
    """English to the other language with the untouched base model; None on any failure. Results are cached
    and a text being translated is not asked for twice."""

    def __init__(self, llm: Any, lang: str, *, timeout: float = 2.0) -> None:
        self.llm = llm
        self.lang = lang
        self.timeout = timeout
        self._done: OrderedDict[str, str | None] = OrderedDict()
        self._running: dict[str, asyncio.Future] = {}
        self._waiting: dict[str, int] = {}  # callers awaiting each running translation

    def cached(self, english: str) -> tuple[bool, str | None]:
        if english in self._done:
            self._done.move_to_end(english)
            return True, self._done[english]
        return False, None

    async def translate(self, english: str) -> str | None:
        found, value = self.cached(english)
        if found:
            return value
        running = self._running.get(english)
        if running is None:
            running = asyncio.ensure_future(self._ask(english))
            self._running[english] = running
            self._waiting[english] = 0
            running.add_done_callback(lambda _f, e=english: self._forget(e))
        self._waiting[english] = self._waiting.get(english, 0) + 1
        try:
            return await asyncio.shield(running)
        except asyncio.CancelledError:
            # Nobody else wants it (the options it was prepared for are gone): free the model server.
            if self._waiting.get(english, 0) <= 1 and not running.done():
                running.cancel()
            raise
        finally:
            if english in self._waiting:
                self._waiting[english] -= 1

    def _forget(self, english: str) -> None:
        self._running.pop(english, None)
        self._waiting.pop(english, None)

    async def _ask(self, english: str) -> str | None:
        try:
            answer = await self.llm.complete(
                system_prompt(self.lang), english, temperature=0.0, max_tokens=MAX_TOKENS
            )
            out = check(english, answer, self.lang)
            if out is None:
                log.warning("translation of a sentence of %d characters failed the checks", len(english))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - a failed translation means the English is spoken
            log.warning("translation failed (%s: %s)", type(e).__name__, e)
            return None  # not cached: a server that was down may answer next time
        self._done[english] = out
        while len(self._done) > CACHE:
            self._done.popitem(last=False)
        return out


OnSaid = Callable[[str, "str | None"], None]


class TranslatingSpeaker:
    """The hub's speaker when translation is on. `say` speaks the translation with the other language's voice
    (the English with the user's voice when there is none), `prepare` translates and synthesises ahead."""

    def __init__(self, translator: Translator, own: Any, other: Any, *, wait: float = 2.0) -> None:
        self.translator = translator
        self.own = own
        self.other = other
        self.wait = wait
        self.on_said: OnSaid | None = None

    @property
    def name(self) -> str:
        return f"{getattr(self.other, 'name', 'voice')}, English: {getattr(self.own, 'name', 'voice')}"

    async def _foreign(self, english: str, wait: float | None) -> str | None:
        found, value = self.translator.cached(english)
        if found:
            return value
        try:
            return await asyncio.wait_for(self.translator.translate(english), wait)
        except TimeoutError:
            log.warning("translation not ready in %.1f s; speaking the English", wait)
            return None

    async def say(self, text: str, on_start: Callable[[float], None] | None = None) -> float:
        foreign = await self._foreign(text, self.wait)
        if self.on_said is not None:
            self.on_said(text, foreign)
        if foreign is not None:
            try:
                return await _say(self.other, foreign, on_start)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("the %s voice failed; speaking the English", self.translator.lang)
                if self.on_said is not None:
                    self.on_said(text, None)
        return await _say(self.own, text, on_start)

    async def prepare(self, texts: Iterable[str]) -> int:
        ready = 0
        for english in texts:
            foreign = await self.translator.translate(english)
            target, said = (self.other, foreign) if foreign is not None else (self.own, english)
            prep = getattr(target, "prepare", None)
            if prep is not None:
                ready += int(await prep([said]) or 0)
        return ready


async def _say(speaker: Any, text: str, on_start: Callable[[float], None] | None) -> float:
    import inspect

    try:
        takes = "on_start" in inspect.signature(speaker.say).parameters
    except (TypeError, ValueError):
        takes = False
    result = await (speaker.say(text, on_start=on_start) if takes else speaker.say(text))
    return float(result or 0.0)


class FakeTranslationLLM:
    """For --fake-llm and the tests: marks the English as "translated" ("(de) Yes."). Not a translation."""

    name = "fake translation"

    def __init__(self, lang: str = "de") -> None:
        self.lang = lang
        self.asked: list[str] = []

    async def complete(self, system: str, user: str, **_: Any) -> str:
        self.asked.append(user)
        return f"({self.lang}) {user}"

    async def healthy(self) -> bool:
        return True


PHONON_DIR = Path(__file__).resolve().parent.parent.parent / "runtime" / "tts" / "bin"


def phonon_launcher(lang: str) -> Path | None:
    """tools/setup_phonon_lang.sh puts runtime/tts/bin/oneletter-phonon-<lang> next to the repo."""
    path = PHONON_DIR / f"oneletter-phonon-{lang}"
    return path if path.is_file() else None


def make_voice(cfg: Any) -> Any:
    """A Speaker for the other language: Phonon when chosen and installed, else espeak-ng's voice for it."""
    from dataclasses import replace

    from .tts import CommandBackend, EspeakBackend, Speaker

    lang = cfg.translate.other
    tts_cfg = replace(cfg.tts, voice=lang)
    backend: Any = EspeakBackend(label=f"espeak-ng ({lang})")
    if cfg.translate.voice == "phonon":
        launcher = phonon_launcher(lang)
        if launcher is None:
            log.warning("no Phonon voice for %s (tools/setup_phonon_lang.sh); using espeak-ng", lang)
        else:
            backend = CommandBackend(
                [str(launcher), "--out", "{wav}", "--text={text}"],
                name=f"phonon-{lang}",
                label=f"Gradium Phonon (phonon-40m-{lang})",
            )
    return Speaker(tts_cfg, backend=backend)


def build_llm(cfg: Any) -> Any:
    from .llm import LlamaServer

    t = cfg.translate
    timeout = max(t.timeout, 4.0)  # a translation prepared ahead may wait behind the suggestions
    return LlamaServer(t.base_url, t.model, timeout=timeout, name="translation", extra=ADAPTER_OFF)


def listener_fields(lang: str) -> tuple[dict, dict]:
    """The recogniser's form fields: English text, then the speaker's own words."""
    return {"language": lang, "translate": "true"}, {"language": lang, "translate": "false"}


def initial_state(lang: str) -> dict:
    return {"lang": lang, "name": name(lang), "heard": {}, "said": {}}


def attach(hub_obj: Any, speaker: Any, listener: Any, lang: str) -> None:
    """Wire translation into a built hub: the state gets its translation maps, the speaker and the listener
    report the other language's text into them."""
    from . import state

    hub_obj.state.translation = initial_state(lang)

    def said(english: str, spoken: str | None) -> None:
        if state.set_said(hub_obj.state, english, spoken):
            hub_obj.changed()

    def heard(english: str, original: str) -> None:
        key = " ".join(english.split())[: state.MAX_TEXT]  # as Hub.heard stores it
        if state.set_heard_original(hub_obj.state, key, original):
            hub_obj.changed()

    if isinstance(speaker, TranslatingSpeaker):
        speaker.on_said = said
    if hasattr(listener, "on_original"):
        listener.on_original = heard
