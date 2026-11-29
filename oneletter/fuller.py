"""Fuller yes and no answers for the answer tree, written for the question by the untouched base model.

Off unless `[tree] fuller = true`. For a question that can be answered yes or no, the tree's "Yes >" and
"No >" categories hold its static phrases (answer_tree.toml). With this switch on, the hub asks the sentence
server once, in the background, right after the answer buttons say "yes_no", for a small JSON of short
answers per category. The tuned adapter is switched off for that one request (llama.cpp's per-request
`"lora": [{"id": 0, "scale": 0}]`, as eval/sentence_baselines.py does), so it is the untouched base model
that writes them; no score covers these answers. Every answer is checked strictly (`validate`); when the
answer is late, fails or does not pass, the static phrases stay. Level one is never delayed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

ADAPTER_OFF = {"lora": [{"id": 0, "scale": 0}]}  # the untouched base model on the tuned server
MAX_CHARS = 32
MAX_WORDS = 7
MIN_KEEP = 2  # fewer good answers than this in a category: its static phrases stay
PER_CATEGORY = 5
CACHE = 64  # questions remembered

SYSTEM = (
    "You write short spoken replies for a person who cannot speak and picks a reply with one button. "
    'You get one yes-or-no question. Write five different replies that start with "Yes" and five that '
    'start with "No". Each reply is one short, polite, everyday sentence of at most six words that answers '
    "this exact question. Reply with JSON only, in this form: "
    '{"yes": ["Yes, ...", ...], "no": ["No, ...", ...]}'
)

# Words that must never be put in the user's mouth by a model nobody measured.
_BLOCK = {
    "kill", "die", "dead", "suicide", "hate", "stupid", "idiot", "shut", "damn", "hell", "sex", "sexy",
    "drunk", "drugs", "gun", "weapon", "fuck", "shit", "bitch", "ass", "crap", "god", "jesus", "money",
    "password", "bank", "card", "address", "phone", "email", "http", "www", "ai", "model", "assistant",
    "language",
}  # fmt: skip
_ALLOWED = re.compile(r"^[A-Za-z][A-Za-z0-9 ,'.!?-]*$")
_START = {"yes": ("yes",), "no": ("no", "not")}


def user_message(heard: str) -> str:
    return f"Question: {heard}"


def _one(answer: object, category: str) -> str | None:
    """One answer cleaned, or None when it fails a check."""
    if not isinstance(answer, str):
        return None
    s = " ".join(answer.split()).strip()
    if not 3 <= len(s) <= MAX_CHARS or not _ALLOWED.match(s):
        return None
    words = re.findall(r"[a-z0-9']+", s.lower())
    if not words or len(words) > MAX_WORDS or words[0] not in _START[category]:
        return None
    if set(words) & _BLOCK:
        return None
    if re.search(r"[.!?]", s[:-1]):  # one sentence: a closing mark only at the end
        return None
    if s.count(",") > 2:
        return None
    return s[:1].upper() + s[1:]


def validate(raw: str) -> dict[str, list[str]]:
    """{"yes": [...], "no": [...]} with only the answers that pass every check (at most five each, no
    repeats); a category with fewer than MIN_KEEP good answers is left out. Never raises."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for category in ("yes", "no"):
        items = data.get(category)
        if not isinstance(items, list):
            continue
        kept: list[str] = []
        seen: set[str] = set()
        for item in items[:10]:
            s = _one(item, category)
            if s is None:
                continue
            key = s.lower().rstrip(".!?")
            if key in seen or key == category:  # a bare "Yes" or "No" is already one press away
                continue
            seen.add(key)
            kept.append(s)
        if len(kept) >= MIN_KEEP:
            out[category] = kept[:PER_CATEGORY]
    return out


class Writer:
    """Asks a chat model (llm.LlamaServer built with `extra=ADAPTER_OFF`, or a fake) and keeps the checked
    answers per question."""

    def __init__(self, llm: Any, timeout: float = 12.0) -> None:
        self.llm = llm
        self.timeout = timeout
        self._cache: dict[str, dict[str, list[str]]] = {}

    def cached(self, heard: str) -> dict[str, list[str]] | None:
        return self._cache.get(_key(heard))

    async def write(self, heard: str) -> dict[str, list[str]]:
        key = _key(heard)
        if key in self._cache:
            return self._cache[key]
        try:
            async with asyncio.timeout(self.timeout):
                raw = await self.llm.complete(SYSTEM, user_message(heard), temperature=0.0, max_tokens=160,
                                              json_mode=True)  # fmt: skip
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # late or failed: the static phrases stay
            log.info("fuller answers not written: %s", type(exc).__name__)
            return {}
        found = validate(raw)
        if len(self._cache) >= CACHE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = found
        return found


def _key(heard: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", heard.lower()))


class FakeWriterLLM:
    """For --fake-llm and the tests: answers the way the base model is asked to, from the question's last
    word, so the pages show question-specific answers without a model."""

    name = "fake-fuller"

    def __init__(self, delay: float = 0.0, answer: str | None = None) -> None:
        self.delay = delay
        self.answer = answer
        self.calls: list[str] = []

    async def complete(self, system: str, user: str, **_kw: Any) -> str:
        self.calls.append(user)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.answer is not None:
            return self.answer
        words = re.findall(r"[a-z']+", user.lower())
        thing = words[-1] if words else "that"
        return json.dumps(
            {
                "yes": [f"Yes, some {thing}, please", f"Yes, a little {thing}", "Yes, that would be nice"],
                "no": [f"No {thing} for me, thanks", "No, I'm fine", "No, not today"],
            }
        )

    async def healthy(self) -> bool:
        return True
