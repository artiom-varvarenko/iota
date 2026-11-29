"""Client for the local model server, the grammar builder, and a fake model for tests and demos.

The model server is llama.cpp's `llama-server` (OpenAI-compatible). It runs on 127.0.0.1, so nothing leaves
the laptop.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

import aiohttp

log = logging.getLogger(__name__)

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_TYPED = re.compile(r"^Typed:(.*)$", re.MULTILINE)
_HEARD = re.compile(r"^Heard:(.*)$", re.MULTILINE)

# llama-server (cpp-httplib) closes a connection after 5 s without a request; aiohttp keeps idle connections
# for 15 s by default, so a request after a pause could go out on a connection the server was closing and
# fail with ServerDisconnectedError (seen once in ten heard questions on 29 Nov: the buttons fell back to the
# rules). Idle connections are therefore dropped sooner than the server does, and such a request is sent once
# more on a fresh connection.
KEEPALIVE_SECONDS = 2.0


@runtime_checkable
class LLM(Protocol):
    name: str

    async def complete(
        self,
        system: str,
        user: str,
        *,
        grammar: str | None = None,
        temperature: float = 0.0,
        seed: int | None = None,
        max_tokens: int = 40,
        json_mode: bool = False,
    ) -> str: ...

    async def healthy(self) -> bool: ...


@runtime_checkable
class MultiLLM(LLM, Protocol):
    """A model that can return several sampled answers from one request (llama.cpp's "n"): the prompt is
    processed once instead of once per sample."""

    async def complete_many(
        self,
        system: str,
        user: str,
        n: int,
        *,
        grammar: str | None = None,
        temperature: float = 0.8,
        seed: int | None = None,
        max_tokens: int = 40,
    ) -> list[str]: ...


def _gbnf_literal(word: str) -> str:
    """A GBNF string literal; quotes and backslashes are escaped so a word cannot break the grammar."""
    escaped = word.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_grammar(tokens: Sequence[str], avoid: dict[int, str] | None = None) -> str:
    """GBNF that forces one lower-case word per token: a lower-case letter token must start its word, a whole
    word is literal, and so is a locked one-letter word in upper case ("I", "A"; text.is_letter).
    Apostrophes are allowed inside a word ("don't", "o'clock") but not at its end.

    Example for ["i", "w", "coffee"]:
        root ::= w0 " " w1 " " w2
        w0 ::= "i" rest
        w1 ::= "w" rest
        w2 ::= "coffee"
        rest ::= [a-z]* ("'" [a-z]+)*
    """
    if not tokens:
        raise ValueError("no tokens")
    avoid = avoid or {}
    lines = ["root ::= " + ' " " '.join(f"w{i}" for i in range(len(tokens)))]
    for i, raw in enumerate(tokens):
        token = raw.lower()
        if not token:
            raise ValueError("empty token")
        word = avoid.get(i, "").lower()
        letter = len(raw) == 1 and raw.islower()
        if letter and len(word) > 1 and word[0] == token and _AVOIDABLE.fullmatch(word):
            lines.extend(_avoid_rules(i, word))
        elif letter:
            lines.append(f"w{i} ::= {_gbnf_literal(token)} rest")
        else:
            lines.append(f"w{i} ::= {_gbnf_literal(token)}")
    lines.append('rest ::= [a-z]* ("\'" [a-z]+)*')
    return "\n".join(lines) + "\n"


_AVOIDABLE = re.compile(r"[a-z]+('[a-z]+)*")
_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _avoid_rules(i: int, word: str) -> list[str]:
    """Rules for w{i}: a word with the first letter of `word` that is neither `word` nor a longer word
    starting with it (for word alternatives: sampling alone keeps returning the word already shown, and
    allowing longer words lets the model glue the next word on).
    A prefix of two or more letters is allowed."""
    rules = [f"w{i} ::= {_gbnf_literal(word[0])} a{i}x1"]
    for k in range(1, len(word)):
        ch = word[k]
        other = "".join(c for c in _LETTERS if c != ch)
        body = f"[{other}] rest"
        if k + 1 < len(word):
            body += f" | {_gbnf_literal(ch)} a{i}x{k + 1}"
        # Stopping here is allowed after two or more letters, never right after an apostrophe.
        can_stop = k >= 2 and word[k - 1] != "'"
        rules.append(f"a{i}x{k} ::= ({body})" + ("?" if can_stop else ""))
    return rules


class LlamaServer:
    """OpenAI-compatible chat completions against llama.cpp, with its extra fields.

    One aiohttp session is shared by all requests; each request has its own timeout."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout: float = 4.0,
        name: str | None = None,
        health_ttl: float = 2.0,
        extra: dict | None = None,
    ) -> None:
        # extra: fields added to every request, e.g. {"reasoning_effort": "none"} for Ollama, which ignores
        # chat_template_kwargs and would otherwise spend the token budget on thinking.
        self.extra = dict(extra or {})
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = name or model
        self.timeout = timeout
        self._health_ttl = health_ttl
        self._session: aiohttp.ClientSession | None = None
        self._health: tuple[float, bool] | None = None
        self._health_lock = asyncio.Lock()

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(keepalive_timeout=KEEPALIVE_SECONDS)
            self._session = aiohttp.ClientSession(connector=connector)
        return self._session

    async def _post(self, body: dict) -> object:
        """POST a chat request, return the decoded answer; again once if the server dropped the connection."""
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        for attempt in (1, 2):
            try:
                async with self._get_session().post(
                    f"{self.base_url}/chat/completions", json=body, timeout=timeout
                ) as r:
                    if r.status != 200:
                        detail = (await r.text())[:200]
                        raise RuntimeError(f"model server answered {r.status}: {detail}")
                    return await r.json(content_type=None)
            except aiohttp.ServerDisconnectedError:
                if attempt == 2:
                    raise
                log.debug("%s: connection dropped by the server; sending again", self.name)
        raise AssertionError("unreachable")

    def payload(
        self,
        system: str,
        user: str,
        *,
        grammar: str | None,
        temperature: float,
        seed: int | None,
        max_tokens: int,
        json_mode: bool,
    ) -> dict:
        body: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if grammar is not None:
            body["grammar"] = grammar
        elif json_mode:
            body["response_format"] = {"type": "json_object"}
        if seed is not None:
            body["seed"] = seed
        body.update(self.extra)
        return body

    async def complete(
        self,
        system: str,
        user: str,
        *,
        grammar: str | None = None,
        temperature: float = 0.0,
        seed: int | None = None,
        max_tokens: int = 40,
        json_mode: bool = False,
    ) -> str:
        body = self.payload(
            system, user, grammar=grammar, temperature=temperature, seed=seed, max_tokens=max_tokens,
            json_mode=json_mode,
        )  # fmt: skip
        data = await self._post(body)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError("model server answer has no message content") from e
        if not isinstance(content, str):
            raise RuntimeError("model server answer content is not text")
        return _THINK.sub("", content).strip()

    async def complete_many(
        self,
        system: str,
        user: str,
        n: int,
        *,
        grammar: str | None = None,
        temperature: float = 0.8,
        seed: int | None = None,
        max_tokens: int = 40,
    ) -> list[str]:
        """`n` sampled answers from ONE request: llama-server processes the prompt once and decodes the
        samples side by side. Answers with no text are left out, so the list can be shorter than `n`."""
        body = self.payload(
            system, user, grammar=grammar, temperature=temperature, seed=seed, max_tokens=max_tokens,
            json_mode=False,
        )  # fmt: skip
        body["n"] = max(1, int(n))
        data = await self._post(body)
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list):
            raise RuntimeError("model server answer has no choices")
        out: list[str] = []
        for choice in choices:
            content = choice.get("message", {}).get("content") if isinstance(choice, dict) else None
            if isinstance(content, str):
                out.append(_THINK.sub("", content).strip())
        return out

    async def healthy(self) -> bool:
        """Cheap: one short GET of /models, cached for a couple of seconds."""
        now = time.monotonic()
        if self._health and now - self._health[0] < self._health_ttl:
            return self._health[1]
        async with self._health_lock:
            if self._health and time.monotonic() - self._health[0] < self._health_ttl:
                return self._health[1]
            ok = False
            try:
                timeout = aiohttp.ClientTimeout(total=0.5)
                async with self._get_session().get(f"{self.base_url}/models", timeout=timeout) as r:
                    ok = r.status == 200
            except (aiohttp.ClientError, TimeoutError, OSError):
                ok = False
            self._health = (time.monotonic(), ok)
            return ok

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None


# Common words by first letter, for the fake model and for fallback alternatives.
WORDS: dict[str, list[str]] = {
    "a": ["a", "and", "are", "about", "after", "again", "all", "always", "am", "any"],
    "b": ["be", "but", "bed", "bring", "back", "better", "book", "bit", "bus", "before"],
    "c": ["can", "coffee", "come", "could", "cup", "call", "cold", "car", "chair", "clean"],
    "d": ["do", "don't", "drink", "day", "door", "down", "doctor", "did", "dinner", "done"],
    "e": ["eat", "every", "evening", "enough", "early", "else", "even", "easy", "end", "egg"],
    "f": ["for", "feel", "fine", "food", "from", "friend", "first", "fast", "fresh", "family"],
    "g": ["go", "good", "get", "give", "glass", "great", "going", "game", "garden", "glad"],
    "h": ["have", "help", "home", "how", "here", "hot", "hungry", "hear", "hold", "happy"],
    "i": ["i", "it", "is", "in", "i'm", "if", "into", "idea", "inside", "it's"],
    "j": ["just", "juice", "job", "join", "jacket", "joke", "jam", "jump", "january", "journey"],
    "k": ["know", "keep", "kind", "kitchen", "key", "kids", "kettle", "knee", "kiss", "keen"],
    "l": ["like", "let", "later", "little", "look", "love", "lunch", "light", "leave", "long"],
    "m": ["me", "my", "more", "much", "make", "maybe", "minute", "morning", "milk", "medicine"],
    "n": ["no", "not", "now", "need", "nice", "next", "night", "news", "never", "name"],
    "o": ["of", "on", "one", "okay", "out", "open", "or", "our", "over", "only"],
    "p": ["please", "put", "pain", "people", "phone", "pick", "plan", "park", "place", "pillow"],
    "q": ["quite", "quiet", "quick", "question", "queue", "quarter", "quit", "queen", "quiz", "quote"],
    "r": ["right", "really", "rest", "room", "read", "ready", "radio", "rain", "run", "remember"],
    "s": ["some", "so", "see", "soon", "sorry", "sleep", "stay", "sit", "soup", "sugar"],
    "t": ["the", "to", "tea", "thank", "that", "this", "time", "today", "too", "tired"],
    "u": ["up", "us", "use", "until", "under", "usual", "upset", "understand", "upstairs", "umbrella"],
    "v": ["very", "visit", "voice", "view", "village", "video", "volume", "visitor", "van", "value"],
    "w": ["would", "want", "with", "water", "what", "we", "will", "warm", "window", "walk"],
    "x": ["x", "xmas", "xray", "xylophone", "xbox", "xl", "xs", "xenon", "xerox", "xi"],
    "y": ["you", "yes", "your", "yet", "yesterday", "year", "young", "yellow", "yourself", "yoghurt"],
    "z": ["zero", "zoo", "zip", "zone", "zebra", "zinc", "zest", "zoom", "zany", "zeal"],
}


_FAKE_WH = {"how", "how's", "what", "what's", "when", "where", "who", "why", "which"}


class FakeLLM:
    """Deterministic stand-in: builds a sentence that fits the typed tokens from WORDS.

    The greedy call (temperature 0) always gives the first word of each letter. A sampled call picks among
    the first few words by seed, so repeated seeds give repeated sentences and ranking by count is testable.
    In JSON mode it answers like the answer-buttons model: yes/no for a question, else open."""

    def __init__(self, name: str = "fake", variants: int = 5, delay: float = 0.0) -> None:
        self.name = name
        self.variants = max(1, variants)
        self.delay = delay
        self.calls: list[dict] = []

    async def complete(
        self,
        system: str,
        user: str,
        *,
        grammar: str | None = None,
        temperature: float = 0.0,
        seed: int | None = None,
        max_tokens: int = 40,
        json_mode: bool = False,
    ) -> str:
        self.calls.append({"user": user, "grammar": grammar, "temperature": temperature, "seed": seed,
                           "json_mode": json_mode})  # fmt: skip
        if self.delay:
            await asyncio.sleep(self.delay)
        return self._answer(user, temperature, seed, json_mode)

    def _answer(self, user: str, temperature: float, seed: int | None, json_mode: bool) -> str:
        if json_mode:
            m = _HEARD.search(user)
            heard = m.group(1).strip() if m else ""
            # A question that starts with a question word ("How many ...?") is open, as the tuned model says.
            if heard.endswith("?") and heard.split()[0].lower() not in _FAKE_WH:
                return json.dumps({"kind": "yes_no", "options": ["yes", "no"]})
            return json.dumps({"kind": "open", "options": []})
        m = _TYPED.search(user)
        tokens = m.group(1).split() if m else []
        variant = 0 if temperature <= 0 or seed is None else seed % self.variants
        words: list[str] = []
        for pos, token in enumerate(tokens):
            token = token.lower()
            if len(token) > 1:
                words.append(token)
                continue
            choices = WORDS.get(token) or [token]
            words.append(choices[(variant * (pos + 1)) % len(choices)] if variant else choices[0])
        return " ".join(words)

    async def complete_many(
        self,
        system: str,
        user: str,
        n: int,
        *,
        grammar: str | None = None,
        temperature: float = 0.8,
        seed: int | None = None,
        max_tokens: int = 40,
    ) -> list[str]:
        """Like `n` calls of `complete` with seeds seed, seed+1, ...; recorded as one call, waits once."""
        n = max(1, n)
        base = 1 if seed is None else seed
        self.calls.append({"user": user, "grammar": grammar, "temperature": temperature, "seed": base,
                           "json_mode": False, "n": n})  # fmt: skip
        if self.delay:
            await asyncio.sleep(self.delay)
        return [self._answer(user, temperature, base + i, False) for i in range(n)]

    async def healthy(self) -> bool:
        return True

    async def close(self) -> None:
        return None
