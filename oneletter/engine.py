"""Suggestions, word alternatives and answer buttons.

Every public method returns something usable and never raises (except asyncio.CancelledError, which the hub
uses to drop work that went stale): a model that is missing, slow or wrong gives fewer suggestions, not an
error on the user's screen.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence

from . import text
from .config import Config
from .llm import LLM, WORDS, MultiLLM, build_grammar
from .phrases import PhraseStore
from .state import BUTTON_KINDS, SCALE, Buttons, Suggestion

log = logging.getLogger(__name__)

TWO_LETTER_WORDS = frozenset(
    "am an as at be by do go he hi if in is it me my no of oh ok on or ox so to tv up us we ya yo".split()
)
ALT_SAMPLES = 8  # one wave on the 8-slot llama-server; 12 needed two waves
ALT_TEMPERATURE = 1.0
ALT_TIMEOUT = 2.0  # seconds; the user is waiting with the chips open, and a normal sample takes 1.3-1.6 s
ALT_ENOUGH = 5  # return once this many samples are in; the rest are cancelled
ALT_MIN_COUNT = 2  # a model word not in a word list must come back this often ("oalted" came once)
# Suggestions. Measured on the tuned 4B (GPU, eval/results/speed_bench_*.json): six sampled requests
# beside the greedy one took 1.21 s a round (median); the same samples as ONE request with "n" 0.61 s.
SAMPLING = ("greedy+n", "n", "separate")
SUGGEST_BUDGET = 1.5  # seconds a round may take at most; on the limit, what has arrived is used
FILL_TEMPERATURE = 1.2  # when every sample said the same sentence, one hotter request fills the empty slots
FILL_SAMPLES = 4
FILL_MIN_SECONDS = 0.25  # do not start the fill request with less time than this left
ONE_LETTER_WORDS = ("a", "i")  # can be offered as alternatives: `alt` stores them locked ("A", "I")
MAX_OPTION_CHARS = 60
MAX_OPTION_WORDS = 7
MAX_OPTIONS = 5


class SuggestionEngine:
    def __init__(
        self,
        sentence: LLM | None,
        buttons: LLM | None,
        phrases: PhraseStore,
        cfg: Config,
        sentence_contract: dict,
        buttons_contract: dict | None,
    ) -> None:
        system = sentence_contract.get("task_description") if isinstance(sentence_contract, dict) else None
        if not isinstance(system, str) or not system.strip():
            raise ValueError("sentence contract has no task_description")
        self._system = system
        bsys = buttons_contract.get("task_description") if isinstance(buttons_contract, dict) else None
        self._buttons_system = bsys if isinstance(bsys, str) and bsys.strip() else None
        # The config switches win over what the hub passes, so "enabled = false" always means rules only.
        self._sentence = sentence if cfg.sentence.enabled else None
        self._buttons = buttons if cfg.buttons.enabled and self._buttons_system else None
        self._phrases = phrases
        self._cfg = cfg
        # How the samples are asked for (see SAMPLING): "greedy+n" = a greedy request and one request with
        # "n" samples in parallel; "n" = one request with samples + 1 and no greedy one; "separate" = one
        # request per sample (the old way, for comparison).
        self.sampling = "greedy+n"
        self.suggest_budget = SUGGEST_BUDGET
        self.alt_budget = ALT_TIMEOUT

    # ---------------------------------------------------------------- suggestions

    async def suggest(
        self,
        heard: str | None,
        tokens: Sequence[str],
        k: int = 3,
        *,
        early: Callable[[list[Suggestion]], None] | None = None,
    ) -> list[Suggestion]:
        """Up to `k` suggestions, within `suggest_budget` seconds.

        With `early`, the engine may answer twice: when the first round gave fewer than `k` sentences it
        calls `early(first list)` at once, then asks once more at a higher temperature for the empty slots
        and returns the filled list. Without `early` it never spends that extra time."""
        tokens = list(tokens)
        if not tokens or k <= 0:
            return []
        deadline = time.monotonic() + self.suggest_budget
        try:
            found = self._phrases.match(tokens, limit=k)
        except Exception:
            log.exception("phrase store failed")
            found = []
        ranked = await self._model_sentences(heard, tokens, self.suggest_budget)
        out = self._compose(found, ranked, k, heard)
        left = deadline - time.monotonic()
        if early is None or len(out) >= k or self._sentence is None or left < FILL_MIN_SECONDS:
            return out
        early(list(out))
        extra = await self._fill(heard, tokens, left)
        filled = self._compose(found, ranked + [w for w in extra if w not in ranked], k + len(out), heard)
        # What is on screen keeps its place (a tap may already point at it); new sentences go below.
        shown = {tuple(s.words) for s in out}
        return (out + [s for s in filled if tuple(s.words) not in shown])[:k]

    @staticmethod
    def _compose(
        found: list[list[str]], ranked: list[list[str]], k: int, heard: str | None = None
    ) -> list[Suggestion]:
        out: list[Suggestion] = []
        seen: set[tuple[str, ...]] = set()

        def add(words: list[str], source: str) -> None:
            key = tuple(words)
            if key not in seen and len(out) < k:
                seen.add(key)
                out.append(Suggestion(words=list(words), text=text.display(words), source=source))

        if found:
            # After something was heard, a sentence said before leads only if the model also wrote it for
            # this line; otherwise the model's best guess leads and the said-before one is second.
            if heard and heard.strip() and ranked and found[0] not in ranked:
                add(ranked[0], "model")
            add(found[0], "phrase")
        for words in ranked:
            add(words, "model")
        for words in found[1:]:
            add(words, "phrase")
        return out

    async def _model_sentences(self, heard: str | None, tokens: list[str], budget: float) -> list[list[str]]:
        """Greedy plus sampled completions; valid ones ranked by how often they came back."""
        if self._sentence is None:
            return []
        sc = self._cfg.sentence
        try:
            grammar = build_grammar(tokens)
        except ValueError:
            return []
        user = text.user_message(heard, tokens)
        n = max(0, sc.samples)
        batched = isinstance(self._sentence, MultiLLM) and self.sampling != "separate"
        calls: list[Awaitable[str | list[str]]]
        if batched and self.sampling == "n":
            calls = [self._many(user, grammar, n + 1, sc.temperature, 1)]
        elif batched:
            calls = [self._complete(user, grammar, 0.0, 0)]
            if n:
                calls.append(self._many(user, grammar, n, sc.temperature, 1))
        else:
            calls = [self._complete(user, grammar, 0.0, 0)]
            calls += [self._complete(user, grammar, sc.temperature, seed) for seed in range(1, n + 1)]
        answers = await _gather_answers(calls, min(sc.timeout, budget))
        return _rank(answers, tokens)

    async def _fill(self, heard: str | None, tokens: list[str], budget: float) -> list[list[str]]:
        """One more sampled round at a higher temperature, for slots the first round left empty."""
        if self._sentence is None:
            return []
        try:
            grammar = build_grammar(tokens)
        except ValueError:
            return []
        user = text.user_message(heard, tokens)
        if isinstance(self._sentence, MultiLLM) and self.sampling != "separate":
            calls: list[Awaitable[str | list[str]]] = [
                self._many(user, grammar, FILL_SAMPLES, FILL_TEMPERATURE, 50)
            ]
        else:
            calls = [self._complete(user, grammar, FILL_TEMPERATURE, 50 + i) for i in range(FILL_SAMPLES)]
        answers = await _gather_answers(calls, min(self._cfg.sentence.timeout, budget))
        return _rank(answers, tokens)

    def _complete(self, user: str, grammar: str, temperature: float, seed: int) -> Awaitable[str]:
        assert self._sentence is not None
        return self._sentence.complete(
            self._system, user, grammar=grammar, temperature=temperature, seed=seed,
            max_tokens=12 + 6 * text.MAX_TOKENS,
        )  # fmt: skip

    def _many(self, user: str, grammar: str, n: int, temperature: float, seed: int) -> Awaitable[list[str]]:
        assert isinstance(self._sentence, MultiLLM)
        return self._sentence.complete_many(
            self._system, user, n, grammar=grammar, temperature=temperature, seed=seed,
            max_tokens=12 + 6 * text.MAX_TOKENS,
        )  # fmt: skip

    # ---------------------------------------------------------------- alternatives

    async def alternatives(
        self, heard: str | None, tokens: Sequence[str], words: Sequence[str], index: int, k: int = 6
    ) -> list[str]:
        """Other words for position `index` with the same first letter, most likely first."""
        tokens, words = list(tokens), list(words)
        if k <= 0 or len(tokens) != len(words) or not 0 <= index < len(words) or not words[index]:
            return []
        current = words[index]
        # Words before the position are fixed as shown; the position itself is open to any word with the
        # same first letter, even when the user typed it in full.
        # Words before it are locked whole words, so a shown "i" or "a" stays "I" / "A" (text.locked).
        asked = [text.locked(w) for w in words[:index]] + [current[0]] + tokens[index + 1 :]
        counts: Counter[str] = Counter()
        if self._sentence is not None:
            try:
                # The shown word is excluded by the grammar: the tuned model is so sure of it that sampling
                # alone returned it every time (measured on the tuned 2B), leaving only filler words.
                grammar = build_grammar(asked, {index: current})
            except ValueError:
                grammar = None
            if grammar is not None:
                user = text.user_message(heard, asked)
                # About 4 tokens a word: a sample pushed off its favourite word can run on without a space
                # ("amultigrainowl..."); this ends it early instead of at the time limit.
                max_tokens = 4 + 4 * len(asked)
                timeout = min(self._cfg.sentence.timeout, self.alt_budget)
                if isinstance(self._sentence, MultiLLM) and self.sampling != "separate":
                    # One request with "n": measured 0.66 s against 1.32 s for eight requests (tuned 4B).
                    answers = await _gather_answers(
                        [self._sentence.complete_many(self._system, user, ALT_SAMPLES, grammar=grammar,
                                                      temperature=ALT_TEMPERATURE, seed=100,
                                                      max_tokens=max_tokens)],
                        timeout,
                    )  # fmt: skip
                else:
                    answers = await self._alt_separate(user, grammar, max_tokens, timeout)
                for answer in answers:
                    got = text.normalise(answer)
                    if len(got) == len(asked) and got[:index] == words[:index] and text.matches(asked, got):
                        w = got[index]
                        # The grammar pushes the model off its favourite word; a two-letter result is then
                        # often a fragment ("ou"), so keep only real two-letter words.
                        if len(w) > 2 or w in TWO_LETTER_WORDS:
                            counts[w] += 1
        # A word the model gave only once is often a non-word ("oalted", "amlaki"); keep it only when it is
        # a known word: in the common-word list or in a sentence this user has said before.
        known = self._known_words() if counts else set()
        ranked = [w for w, n in counts.most_common() if w != current and (n >= ALT_MIN_COUNT or w in known)]
        if len(ranked) < k:
            # Fill from the user's own sentences and then common words, so the row is never empty.
            for extra in self._phrase_words(asked, index) + WORDS.get(current[0], []):
                # One-letter words other than "a" and "i" are left out ("x"); `alt` locks those two.
                fits = (len(extra) > 1 or extra in ONE_LETTER_WORDS) and extra.startswith(current[0])
                if fits and extra != current and extra not in ranked:
                    ranked.append(extra)
        return ranked[:k]

    async def _alt_separate(self, user: str, grammar: str, max_tokens: int, timeout: float) -> list[str]:
        assert self._sentence is not None
        calls = [
            self._sentence.complete(
                self._system,
                user,
                grammar=grammar,
                temperature=ALT_TEMPERATURE,
                seed=100 + i,
                max_tokens=max_tokens,
            )  # fmt: skip
            for i in range(ALT_SAMPLES)
        ]
        return await _gather_within(calls, timeout, enough=ALT_ENOUGH)

    def _known_words(self) -> set[str]:
        known = {w for ws in WORDS.values() for w in ws}
        try:
            for words, _ in self._phrases.top(limit=500):
                known.update(words)
        except Exception:
            log.exception("phrase store failed")
        return known

    def _phrase_words(self, tokens: list[str], index: int) -> list[str]:
        try:
            return [m[index] for m in self._phrases.match(tokens, limit=10)]
        except Exception:
            log.exception("phrase store failed")
            return []

    # ---------------------------------------------------------------- answer buttons

    async def buttons(self, heard: str) -> Buttons | None:
        """Answer buttons for what was heard: the tuned model's (or the rules') yes_no / choice / open, and
        for an open question about an amount, a time or a feeling the rules' options of kind "scale"."""
        if not isinstance(heard, str) or not heard.strip():
            return None
        heard = " ".join(heard.split())
        found = await self._kind_buttons(heard)
        if found is not None and found.kind == "open":
            return scale_buttons(heard) or found
        return found

    async def _kind_buttons(self, heard: str) -> Buttons:
        if self._buttons is not None and self._buttons_system is not None:
            try:
                answer = await asyncio.wait_for(
                    self._buttons.complete(
                        self._buttons_system,
                        f"Heard: {heard}",
                        temperature=0.0,
                        max_tokens=80,
                        json_mode=True,
                    ),
                    timeout=self._cfg.buttons.timeout,
                )
                parsed = parse_buttons(answer)
                if parsed is not None:
                    return parsed
                log.info("answer-buttons model gave an unusable answer; using the rules")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("answer-buttons model failed (%s); using the rules", type(e).__name__)
        return rule_buttons(heard)


async def _gather_answers(calls: list[Awaitable[str | list[str]]], timeout: float) -> list[str]:
    """Like _gather_within, with requests that return one answer or a list of them; flattened in call order.
    On the time limit, the requests that have answered are used and the rest are dropped."""
    out: list[str] = []
    for got in await _gather_within(calls, timeout):  # type: ignore[arg-type]
        if isinstance(got, list):
            out.extend(a for a in got if isinstance(a, str))
        else:
            out.append(got)
    return out


async def _gather_within(calls: list[Awaitable[str]], timeout: float, enough: int | None = None) -> list[str]:
    """Run all calls at once under one total timeout. Returns the answers in call order, with "" for a call
    that failed or did not finish; never raises except on cancellation. With `enough`, returns as soon as that
    many calls have finished and cancels the rest."""
    tasks = [asyncio.ensure_future(c) for c in calls]
    try:
        if enough is None or enough >= len(tasks):
            await asyncio.wait(tasks, timeout=timeout)
        else:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            pending = set(tasks)
            while pending and len(tasks) - len(pending) < enough:
                left = deadline - loop.time()
                if left <= 0:
                    break
                _, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()
        # Collect the cancelled calls, so none is left with an exception nobody retrieved.
        await asyncio.gather(*tasks, return_exceptions=True)
    answers: list[str] = []
    late = 0
    for t in tasks:
        if t.cancelled() or not t.done():
            late += 1
            answers.append("")
        elif t.exception() is not None:
            log.warning("model call failed: %s: %s", type(t.exception()).__name__, t.exception())
            answers.append("")
        else:
            result = t.result()
            answers.append(result if isinstance(result, (str, list)) else "")
    if late:
        why = f"within {timeout:.1f} s" + ("" if enough is None else f" or before {enough} did")
        log.info("%d of %d model calls did not finish %s", late, len(tasks), why)
    return answers


def _rank(answers: list[str], tokens: list[str]) -> list[list[str]]:
    """Normalise, keep those that fit the tokens, order by count; ties go to the earliest (answers[0] is the
    greedy one)."""
    counts: Counter[tuple[str, ...]] = Counter()
    first: dict[tuple[str, ...], int] = {}
    for i, answer in enumerate(answers):
        words = text.normalise(answer) if answer else []
        if not words or not text.matches(tokens, words):
            continue
        key = tuple(words)
        counts[key] += 1
        first.setdefault(key, i)
    return [list(key) for key in sorted(counts, key=lambda s: (-counts[s], first[s]))]


# -------------------------------------------------------------------- answer buttons: parsing

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_buttons(answer: str) -> Buttons | None:
    """Parse and validate the model's JSON. None when it is not a usable answer."""
    if not isinstance(answer, str):
        return None
    m = _JSON_OBJECT.search(answer)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except (json.JSONDecodeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    kind, options = data.get("kind"), data.get("options")
    if kind not in BUTTON_KINDS or not isinstance(options, list):
        return None
    if kind == "open":
        return Buttons("open", [])
    if kind == "yes_no":
        return Buttons("yes_no", ["yes", "no"])
    clean: list[str] = []
    for option in options:
        if not isinstance(option, str):
            return None
        words = text.normalise(option)
        if words and words[0] in _DETERMINERS:
            words = words[1:]
        phrase = " ".join(words)
        if not phrase or len(phrase) > MAX_OPTION_CHARS or len(words) > MAX_OPTION_WORDS:
            return None
        if phrase not in clean:
            clean.append(phrase)
    if len(clean) < 2:
        return None
    return Buttons("choice", clean[:MAX_OPTIONS])


# -------------------------------------------------------------------- answer buttons: rules

_DETERMINERS = {"the", "a", "an", "some", "your", "my"}
_NP_BOUNDARY = _DETERMINERS | {"this", "that", "these", "those", "his", "her", "our", "their"}
_FILLERS = {"um", "uh", "er", "erm", "uhm", "hmm", "ah", "mm", "eh"}
_SOFT_FILLERS = ({"like"}, {"you", "know"})  # fillers only when they stand between commas
_DISCOURSE = {
    "so", "well", "right", "okay", "ok", "oh", "hi", "hey", "hello", "and", "but", "now", "sorry", "look",
    "listen", "alright", "then", "darling", "love", "dear", "mum", "dad", "gran", "grandma", "grandpa",
}  # fmt: skip
_AUX = {
    "do", "does", "did", "is", "are", "was", "were", "will", "would", "can", "could", "shall", "should",
    "may", "might", "have", "has", "had", "am", "want", "wanna", "fancy", "need", "any", "anything", "ready",
} | {w for w in text.QUESTION_STARTS if w.endswith("n't")}  # fmt: skip
_WH = {"what", "what's", "where", "where's", "when", "who", "who's", "whom", "whose", "why", "which", "how",
       "how's"}  # fmt: skip
_AUX_PROPER = {"do", "does", "did", "is", "are", "was", "were", "can", "could", "shall", "should", "would",
               "will", "may"}  # fmt: skip
_SUBJECTS = {"you", "i", "we", "it", "this", "that", "there", "he", "she", "they"}
_PRONOUNS = {"you", "i", "we", "it", "he", "she", "they", "that", "there", "this"}
_TAGS = {"right", "okay", "ok", "yeah", "eh", "yes"}
# Phrases where "or" does not offer a choice.
_NOT_CHOICE = [
    ("or", "so"), ("more", "or", "less"), ("or", "two"), ("or", "three"), ("give", "or", "take"),
    ("or", "anything"), ("or", "something"), ("or", "not"), ("or", "whatever"), ("or", "what"),
]  # fmt: skip
# Words that end the question stem before the first alternative.
_STEM_END = {
    "you", "i", "we", "to", "have", "like", "want", "prefer", "fancy", "need", "get", "bring", "at", "be",
    "either", "rather", "could", "can", "shall", "should", "me", "will", "is", "it's", "on", "for", "just",
    "maybe", "wanna", "let's", "us", "go",
}  # fmt: skip
# Words a verb-phrase alternative usually starts with.
_VERBS = {
    "take", "walk", "sit", "stay", "go", "come", "watch", "cook", "grab", "push", "wait", "visit", "send",
    "bring", "call", "play", "read", "eat", "have", "make", "get", "keep", "turn", "open", "close", "put",
    "leave", "fry", "scramble", "boil", "water", "binge", "catch", "chill", "hold", "press", "give", "use",
    "do", "see", "try", "book", "move", "help", "drink", "order", "pay", "ring", "phone", "write", "listen",
    "sleep", "rest", "lie", "stand", "drive", "ride", "fly", "start", "finish", "stop", "join", "meet",
    "buy", "pick", "change", "wear", "wash", "clean", "tidy", "share", "skip", "save", "show", "tell", "ask",
    "check", "fix", "set", "switch", "carry", "head", "pop", "nip", "run", "dance", "sing", "swim", "bake",
    "heat", "warm", "cut", "pour", "fetch", "lay", "text", "email", "message", "pack", "post", "return",
}  # fmt: skip
# Where the second alternative ends.
_RIGHT_STOP = {
    "whichever", "whatever", "while", "when", "because", "since", "if", "so", "unless",
    "which", "it's", "or",
}  # fmt: skip
_TRAILING = [
    ("for", "you"), ("for", "me"), ("instead",), ("today",), ("tonight",), ("then",), ("really",),
    ("please",), ("first",), ("now",), ("right", "now"), ("again",), ("this", "time"), ("for", "now"),
    ("for", "breakfast"), ("for", "lunch"), ("for", "dinner"), ("for", "tea"), ("for", "dessert"),
    ("to", "your", "place"), ("to", "drink"), ("to", "eat"), ("love",), ("dear",), ("darling",),
    ("this", "morning"), ("this", "afternoon"), ("this", "evening"), ("this", "week"), ("with", "that"),
]  # fmt: skip
# A right alternative ends before these, unless that would leave nothing.
_RIGHT_CUT = [("with", "your"), ("with", "my"), ("for", "the", "pain")]
_RIGHT_LEAD = [
    ("would", "you", "prefer"), ("would", "you", "rather"), ("would", "you", "like"), ("do", "you", "want"),
    ("do", "you", "want", "to"), ("you", "want", "to"), ("should", "i"), ("shall", "i"), ("should", "we"),
    ("shall", "we"), ("we", "could"), ("i", "could"), ("you", "could"), ("we", "can"), ("i", "can"),
    ("you", "can"), ("maybe",), ("just",), ("perhaps",), ("rather",), ("even",), ("else",),
    ("would", "you", "prefer", "to"), ("would", "you", "rather", "i"), ("prefer", "to"), ("to",),
]  # fmt: skip
_TOKEN = re.compile(r"[a-z0-9']+|[,.?!;:]")
_OR_NUMBER = {("or", "two"), ("or", "three")}
_NUMBER_WORDS = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"}


def _tokenise(heard: str) -> list[str]:
    raw = heard.lower().replace("’", "'").replace("‘", "'").replace("-", " ")
    toks = [t.strip("'") or t for t in _TOKEN.findall(raw)]
    out = [t for t in toks if t not in _FILLERS]
    # "like" / "you know" between commas (", like, walk") is a filler.
    for filler in _SOFT_FILLERS:
        n = len(filler)
        i = 0
        while i + n <= len(out):
            if set(out[i : i + n]) == filler and i > 0 and out[i - 1] in {",", "or"}:
                del out[i : i + n]
            else:
                i += 1
    return _dedupe(_squash_commas(out))


def _squash_commas(toks: list[str]) -> list[str]:
    out: list[str] = []
    for t in toks:
        if t == "," and (not out or out[-1] in {",", "or"}):
            continue
        out.append(t)
    while out and out[-1] == ",":
        out.pop()
    return out


def _dedupe(toks: list[str]) -> list[str]:
    """Remove stutters: "the the", "we could, we could"."""
    changed = True
    while changed:
        changed = False
        for n in (4, 3, 2, 1):
            i = 0
            while i + 2 * n <= len(toks):
                a = toks[i : i + n]
                gap = 1 if i + n < len(toks) and toks[i + n] == "," else 0
                b = toks[i + n + gap : i + 2 * n + gap]
                if a == b and all(t not in ",.?!;:" for t in a):
                    del toks[i : i + n + gap]
                    changed = True
                else:
                    i += 1
    return toks


def _strip_lead(words: list[str], leads: list[tuple[str, ...]]) -> list[str]:
    changed = True
    while changed and words:
        changed = False
        for lead in sorted(leads, key=len, reverse=True):
            if len(words) > len(lead) and tuple(words[: len(lead)]) == lead:
                words = words[len(lead) :]
                changed = True
                break
    return words


def _strip_trailing(words: list[str]) -> list[str]:
    changed = True
    while changed and words:
        changed = False
        for tail in sorted(_TRAILING, key=len, reverse=True):
            if len(words) > len(tail) and tuple(words[-len(tail) :]) == tail:
                words = words[: -len(tail)]
                changed = True
                break
    return words


def _drop_det(words: list[str]) -> list[str]:
    return words[1:] if len(words) > 1 and words[0] in _DETERMINERS else words


def _or_positions(toks: list[str]) -> list[int]:
    masked: set[int] = set()
    for phrase in _NOT_CHOICE:
        n = len(phrase)
        for i in range(len(toks) - n + 1):
            if tuple(toks[i : i + n]) == phrase:
                # "an hour or two" is not a choice, "one or two" is.
                if phrase in _OR_NUMBER and i > 0 and (toks[i - 1] in _NUMBER_WORDS or toks[i - 1].isdigit()):
                    continue
                masked.update(range(i, i + n))
    return [i for i, t in enumerate(toks) if t == "or" and i not in masked]


def _right_option(toks: list[str]) -> list[str]:
    words: list[str] = []
    for t in toks:
        if t in ",.?!;:" or t in _RIGHT_STOP:
            break
        words.append(t)
    for cut in _RIGHT_CUT:
        n = len(cut)
        for i in range(1, len(words) - n + 1):
            if tuple(words[i : i + n]) == cut:
                words = words[:i]
                break
    return _strip_trailing(_strip_lead(words, _RIGHT_LEAD))


def _left_option(toks: list[str], right: list[str], verb_mode: bool) -> list[str]:
    # The left alternative is in the same clause as the "or".
    clause: list[str] = []
    for t in reversed(toks):
        if t in ".?!;:":
            break
        clause.insert(0, t)
    words = [t for t in clause if t != ","]
    if "either" in words:
        words = words[len(words) - words[::-1].index("either") :]
    if not words:
        return []
    if verb_mode:
        for i in range(len(words) - 1, -1, -1):
            if words[i] in _VERBS and (i == 0 or words[i - 1] in _STEM_END | {","}):
                return _strip_trailing(words[i:])
        for i in range(len(words) - 1, -1, -1):
            if words[i] in _STEM_END:
                return _strip_trailing(words[i + 1 :]) or words[-1:]
        return _strip_trailing(words)
    full = words
    words = _strip_trailing(words)
    left = _noun_phrase(words, right)
    # "go now or later": stripping "now" left only the stem, so the stripped words are the alternative.
    if (not left or set(left) <= _STEM_END) and len(words) < len(full):
        return full[len(words) :]
    return left


def _noun_phrase(words: list[str], right: list[str]) -> list[str]:
    # A noun phrase: back to the nearest determiner or stem word, if it is close; else as long as the right.
    limit = max(1, len(right)) + 1
    for back in range(1, min(len(words), limit) + 1):
        w = words[-back]
        if w in _NP_BOUNDARY or w in _STEM_END:
            return words[len(words) - back + 1 :] if w not in _DETERMINERS else words[-back:]
    return words[-max(1, len(right)) :]


# Discourse words that are also real one-word options ("left or right", "now or later").
_NOT_AN_OPTION = _STEM_END | _DISCOURSE | _AUX | _PRONOUNS | _WH | {"are", "please"}
_NOT_AN_OPTION -= {"right", "now", "then"}


def _choice(toks: list[str], at: int) -> list[str] | None:
    right = _right_option(toks[at + 1 :])
    if not right:
        return None
    # A single word after "or" is a thing ("water"), not an action ("water the plants").
    verb_mode = right[0] in _VERBS and len(right) > 1
    before = toks[:at]
    while before and before[-1] == ",":
        before = before[:-1]
    # A list before the "or": "tea, coffee or juice".
    middle: list[list[str]] = []
    while True:
        if "," not in before:
            break
        cut = len(before) - 1 - before[::-1].index(",")
        seg = [t for t in before[cut + 1 :] if t not in ".?!;:"]
        if 1 <= len(seg) <= 3 and not (set(seg) & (_STEM_END - {"go"})) and cut > 0:
            middle.insert(0, seg)
            before = before[:cut]
        else:
            break
    left = _left_option(before, right, verb_mode)
    if not left:
        return None
    options = [" ".join(_drop_det(o)) for o in [left, *middle, right] if not set(o) <= _NOT_AN_OPTION]
    out: list[str] = []
    for o in options:
        if o and o not in out and len(o) <= MAX_OPTION_CHARS:
            out.append(o)
    return out[:MAX_OPTIONS] if len(out) >= 2 else None


def _clauses(toks: list[str]) -> list[list[str]]:
    out: list[list[str]] = [[]]
    for t in toks:
        if t in ",.?!;:":
            if out[-1]:
                out.append([])
        else:
            out[-1].append(t)
    return [c for c in out if c]


def _is_yes_no(toks: list[str]) -> bool:
    clauses = _clauses(toks)
    if not clauses:
        return False
    # A tag at the end: ", isn't it?", "have you", ", right?".
    last = clauses[-1]
    if len(clauses) > 1 and len(last) == 1 and last[0] in _TAGS:
        return True
    words = [t for t in toks if t not in ",.?!;:"]
    if len(words) >= 3 and words[-2] in _AUX | {"isn't", "aren't"} and words[-1] in _PRONOUNS:
        return True
    for clause in clauses:
        i = 0
        while i < len(clause) and clause[i] in _DISCOURSE:
            i += 1
        if i < len(clause) and clause[i] in _WH:
            return False
        if i < len(clause) and clause[i] in _AUX:
            return True
        for j in range(i, len(clause) - 1):
            if clause[j] in _WH:
                break
            if (
                clause[j] in _AUX_PROPER
                and clause[j + 1] in _SUBJECTS
                and j > 0
                and clause[j - 1] not in _PRONOUNS
            ):
                return True
    return False


def rule_buttons(heard: str) -> Buttons:
    """The built-in rules used when no answer-buttons model is running."""
    toks = _tokenise(heard)
    for at in _or_positions(toks):
        options = _choice(toks, at)
        if options:
            return Buttons("choice", options)
    if _is_yes_no(toks):
        return Buttons("yes_no", ["yes", "no"])
    return Buttons("open", [])


# -------------------------------------------------------------------- options for open questions: rules

# Options for an "open" question that still has a short list of likely answers ("How many spoons of sugar
# would you like?"). The tuned model's contract has no such kind, so these come from rules, as kind SCALE.
# Each list is in pad order (state.PAD: centre, left, right, up, down): the middle of the scale goes in the
# centre, where OK says it, with its neighbours left and right, so the middle row reads as the scale.
_HOW_MANY_NONE = ["one", "none", "two", "three", "four"]  # "None  One  Two", three above, four below
_HOW_MANY = ["two", "one", "three", "four"]
_AMOUNT = ["some", "a little", "a lot", "none"]
_DURATION = ["an hour", "a few minutes", "a couple of hours", "all day"]
_YEARS = ["a few years", "a year", "many years", "a few months"]
_WHEN = ["in an hour", "now", "later", "tomorrow"]
_DAYPART = ["at noon", "in the morning", "in the afternoon", "in the evening"]
_OFTEN = ["sometimes", "never", "often", "every day"]
_FEELING = ["good", "okay", "great", "tired", "not great"]
_VERDICT = ["good", "okay", "great", "not great"]
_SLEPT = ["well", "okay", "very well", "badly"]
_PAIN = ["a little", "not at all", "a lot", "very much"]
_SIZE = ["medium", "small", "large"]
_HEAT = ["medium", "mild", "hot"]

# "How many ... would you like / do you have": none is a fair answer. "How many nights will you stay": not.
_NONE_FITS = {"like", "want", "take", "need", "have", "put", "add", "get", "fancy"}
_PRICE = {
    "cost", "costs", "price", "owe", "pay", "charge", "money", "worth", "euros", "dollars", "pounds", "bill",
}  # fmt: skip
_PAIN_WORDS = {"hurt", "hurts", "hurting", "pain", "ache", "aches", "sore"}
_WEIGHT = {"weigh", "weighs", "weight", "tall", "far"}  # "How much do you weigh?": a measure, not an amount
# "How long is the table?" asks a length: "how long is" stays open unless it is clearly a stretch of time.
_TIMED = {
    "wait", "waiting", "flight", "film", "movie", "trip", "drive", "journey", "meeting", "show", "break",
    "visit", "stay", "it", "that", "this", "lunch", "dinner", "class", "lesson", "shift",
}  # fmt: skip
_LONG_TERM = {"lived", "living", "known", "worked", "working", "married", "together", "studied", "had"}
_DAYS = {
    "tomorrow", "today", "tonight", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "weekend",
}  # fmt: skip
_BE = {"is", "are", "was", "were"}
_PAST = {"did", "was", "were", "have", "has", "had", "is"}
_FUTURE = {"will", "would", "can", "could", "shall", "should", "do", "does", "are", "want", "you'd", "you'll"}
_HOW_ARE_TAIL = {"feeling", "doing", "keeping", "today", "now", "this", "morning", "tonight", "there"}
_VERDICT_OF = {
    "it", "that", "your", "the", "everything", "work", "school", "today", "things", "lunch", "dinner",
    "breakfast",
}  # fmt: skip


def _scale(words: list[str]) -> list[str] | None:
    """The options for one sentence (punctuation removed), or None when it is not such a question."""
    for i, w in enumerate(words):
        rest = words[i + 1 :]
        nxt = rest[0] if rest else ""
        after = rest[1] if len(rest) > 1 else ""
        if w == "how's":
            w, nxt, after, rest = "how", "is", nxt, ["is", *rest]
        if w == "how":
            if nxt == "many":
                # A bare "How many sugars?" offers none too; "How many nights will you stay?" does not.
                none = set(rest) & _NONE_FITS or len(rest) <= 2
                return list(_HOW_MANY_NONE if none else _HOW_MANY)
            if nxt == "much":
                if set(words) & _PRICE or after in _BE:
                    return None  # "How much is it?", "How much does it cost?": a price, not an amount
                if set(rest) & _PAIN_WORDS:
                    return list(_PAIN)
                if set(rest) & _WEIGHT:
                    return None
                if after in {"time", "longer"}:
                    return list(_DURATION)
                return list(_AMOUNT)
            if nxt == "long":
                if after == "ago" or (after in _BE and not set(rest[2:]) & _TIMED):
                    return None  # "How long ago...?" wants a date; "How long is the table?" a length
                return list(_YEARS if set(rest) & _LONG_TERM else _DURATION)
            if nxt == "often":
                return list(_OFTEN)
            if nxt == "soon":
                return list(_WHEN)
            if nxt in {"bad", "badly"} and set(rest) & _PAIN_WORDS:
                return list(_PAIN)
            if nxt in {"big", "large"}:
                return list(_SIZE)
            if nxt == "spicy" or (nxt == "hot" and set(rest) & {"like", "want", "you'd"}):
                return list(_HEAT)  # not "How hot is it outside?"
            if nxt == "did" and after == "you" and rest[2:3] == ["sleep"]:
                return list(_SLEPT)
            if nxt == "are" and after == "you" and set(rest[2:]) <= _HOW_ARE_TAIL:
                return list(_FEELING)
            if nxt == "do" and after == "you" and rest[2:3] == ["feel"]:
                return list(_FEELING)
            if nxt == "is" and after == "it" and rest[2:3] in ([], ["going"]):
                return list(_FEELING if rest[2:3] else _VERDICT)
            if nxt in {"was", "is"} and after in _VERDICT_OF:
                return list(_VERDICT)
            if nxt == "do" and after == "you" and rest[2:3] == ["like"] and "your" not in rest[3:4]:
                return list(_VERDICT)  # "How do you like Berlin?", not "How do you like your eggs?"
            return None
        if w == "what" and nxt == "time":
            if rest[1:3] == ["is", "it"]:
                return None  # they ask the time
            return list(_DAYPART if set(rest) & _DAYS else _WHEN)
        if w == "what" and nxt == "size":
            return list(_SIZE)
        if w == "when":
            if nxt in _PAST and not (nxt == "is" and after == "good"):
                return None  # "When did you arrive?", "When is your birthday?": a date, not a choice
            if set(rest) & _DAYS:
                return list(_DAYPART)
            if set(rest) & _FUTURE or nxt == "is":
                return list(_WHEN)
            return None
    return None


def scale_buttons(heard: str) -> Buttons | None:
    """Options for an open question about an amount, a duration, a time or a feeling (kind SCALE, at most
    five, in pad order), or None. Applied only where the model or the rules said "open"."""
    if not isinstance(heard, str):
        return None
    sentences: list[tuple[list[str], bool]] = []  # (words, ends with "?")
    sentence: list[str] = []
    for t in [*_tokenise(heard), "."]:
        if t in ".?!;:":
            if sentence:
                sentences.append((sentence, t == "?"))
            sentence = []
        elif t != ",":
            sentence.append(t)
    # The last question in what was heard is the one being answered ("How are you? What did you do today?"
    # gets no feeling options); without a question mark, the last sentence.
    asked = [words for words, question in sentences if question] or [words for words, _q in sentences[-1:]]
    found = _scale(asked[-1]) if asked else None
    return Buttons(SCALE, found[:MAX_OPTIONS]) if found else None


# -------------------------------------------------------------------- measuring the rules


def score_rules(rows: Sequence[tuple[str, Buttons]]) -> dict:
    """How often the rules get the kind right, and kind plus options exactly, on (heard, expected) rows."""
    n = kind_ok = exact = 0
    per_kind: dict[str, list[int]] = {k: [0, 0, 0] for k in BUTTON_KINDS}  # rows, kind right, exact
    for heard, want in rows:
        got = rule_buttons(heard)
        n += 1
        per_kind[want.kind][0] += 1
        if got.kind == want.kind:
            kind_ok += 1
            per_kind[want.kind][1] += 1
            if got.options == want.options:
                exact += 1
                per_kind[want.kind][2] += 1
    return {"rows": n, "kind_right": kind_ok, "exact": exact, "per_kind": per_kind}


def load_rows(path: str) -> list[tuple[str, Buttons]]:
    """Rows of the answer-buttons test set: chat messages with 'Heard: ...' and the JSON answer."""
    rows: list[tuple[str, Buttons]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            msgs = json.loads(line)["messages"]
            user = next(m["content"] for m in msgs if m["role"] == "user")
            answer = json.loads(next(m["content"] for m in msgs if m["role"] == "assistant"))
            heard = user.split("Heard:", 1)[1].strip()
            rows.append((heard, Buttons(answer["kind"], list(answer["options"]))))
    return rows


def _main(argv: Sequence[str]) -> int:
    import sys

    if len(argv) != 1:
        sys.stderr.write("usage: python -m oneletter.engine <answer-buttons test set .jsonl>\n")
        return 2
    rows = load_rows(argv[0])
    result = score_rules(rows)
    n = result["rows"]
    lines = [
        f"rows: {n}",
        f"kind right: {result['kind_right']} ({result['kind_right'] / n:.1%})",
        f"kind and options exact: {result['exact']} ({result['exact'] / n:.1%})",
    ]
    for kind, (rows_k, kind_k, exact_k) in result["per_kind"].items():
        if rows_k:
            lines.append(
                f"  {kind}: {rows_k} rows, kind right {kind_k / rows_k:.1%}, exact {exact_k / rows_k:.1%}"
            )
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
