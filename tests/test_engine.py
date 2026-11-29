"""Tests for suggestions, word alternatives and answer buttons."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from oneletter import config, engine, text
from oneletter.engine import (
    SuggestionEngine,
    load_rows,
    parse_buttons,
    rule_buttons,
    scale_buttons,
    score_rules,
)
from oneletter.llm import WORDS, FakeLLM
from oneletter.phrases import PhraseStore
from oneletter.state import Buttons

CONTRACT = {"task_description": "SYSTEM PROMPT, VERBATIM"}
BUTTONS_CONTRACT = {"task_description": "BUTTONS PROMPT"}
TOKENS = ["i", "w", "l", "t"]
CH = "choice"
SMALL = "Would you, um, would you like a small coffee or a large one?"


class Scripted:
    """A model whose answer depends on the seed (None for the buttons calls)."""

    def __init__(self, by_seed: dict | None = None, default: str = "", delay: float = 0.0,
                 fail: set | None = None, slow: set | None = None) -> None:  # fmt: skip
        self.name = "scripted"
        self.by_seed = by_seed or {}
        self.default = default
        self.delay = delay
        self.fail = fail or set()
        self.slow = slow or set()
        self.calls: list[dict] = []

    async def complete(self, system, user, *, grammar=None, temperature=0.0, seed=None, max_tokens=40,
                       json_mode=False) -> str:  # fmt: skip
        self.calls.append(dict(system=system, user=user, grammar=grammar, temperature=temperature, seed=seed,
                               json_mode=json_mode, max_tokens=max_tokens))  # fmt: skip
        if seed in self.slow:
            await asyncio.sleep(10)
        if self.delay:
            await asyncio.sleep(self.delay)
        if seed in self.fail:
            raise RuntimeError("boom")
        return self.by_seed.get(seed, self.default)

    async def healthy(self) -> bool:
        return True


def make(sentence=None, buttons=None, store=None, samples=6, timeout=2.0, buttons_enabled=True):
    cfg = config.load(None)
    cfg.sentence.samples = samples
    cfg.sentence.timeout = timeout
    cfg.buttons.enabled = buttons_enabled
    cfg.buttons.timeout = timeout
    return SuggestionEngine(
        sentence, buttons, store or PhraseStore(":memory:"), cfg, CONTRACT, BUTTONS_CONTRACT
    )


# ---------------------------------------------------------------- suggest


async def test_suggest_calls_greedy_plus_samples_with_contract_and_grammar() -> None:
    m = Scripted(default="i want lots tea")
    eng = make(m, samples=6)
    await eng.suggest("Tea?", TOKENS)
    assert len(m.calls) == 7
    assert m.calls[0]["temperature"] == 0.0
    assert all(c["temperature"] == 0.8 for c in m.calls[1:])
    assert len({c["seed"] for c in m.calls}) == 7
    for c in m.calls:
        assert c["system"] == CONTRACT["task_description"]
        assert c["user"] == text.user_message("Tea?", TOKENS)
        assert c["grammar"] == eng_grammar(TOKENS)


def eng_grammar(tokens):
    from oneletter.llm import build_grammar

    return build_grammar(tokens)


async def test_suggest_ranks_by_count_and_removes_duplicates() -> None:
    m = Scripted(
        by_seed={
            0: "i would like tea",
            1: "i want lots tea",
            2: "I want lots, tea!",  # same as seed 1 after normalising
            3: "i want lots tea",
            4: "i would like tea",
            5: "i will leave tomorrow",
            6: "this does not fit",
        }
    )
    got = await make(m).suggest(None, TOKENS)
    assert [s.words for s in got] == [
        ["i", "want", "lots", "tea"],
        ["i", "would", "like", "tea"],
        ["i", "will", "leave", "tomorrow"],
    ]
    assert all(s.source == "model" for s in got)
    assert got[0].text == "I want lots tea."


async def test_suggest_greedy_wins_ties() -> None:
    by_seed = {0: "i would like tea", 1: "i want lots tea", 2: "i want lots tea", 3: "i would like tea"}
    m = Scripted(by_seed=by_seed, default="")
    got = await make(m).suggest(None, TOKENS)
    assert got[0].words == ["i", "would", "like", "tea"]


async def test_suggest_drops_answers_that_do_not_fit() -> None:
    m = Scripted(by_seed={0: "you would like tea", 1: "i would like", 2: "i would like tea"})
    got = await make(m).suggest(None, TOKENS)
    assert [s.words for s in got] == [["i", "would", "like", "tea"]]


async def test_suggest_phrase_first() -> None:
    store = PhraseStore(":memory:")
    store.record(["i", "want", "lukewarm", "tea"], 1.0)
    store.record(["i", "want", "lukewarm", "tea"], 2.0)
    store.record(["i", "wish", "less", "talk"], 3.0)
    m = Scripted(default="i would like tea", by_seed={1: "i want lukewarm tea"})
    got = await make(m, store=store).suggest(None, TOKENS)
    assert got[0].words == ["i", "want", "lukewarm", "tea"] and got[0].source == "phrase"
    # The model's copy of the phrase is not shown twice; the second phrase fills the last place.
    assert [s.words for s in got[1:]] == [["i", "would", "like", "tea"], ["i", "wish", "less", "talk"]]
    assert [s.source for s in got] == ["phrase", "model", "phrase"]


async def test_said_before_is_second_when_the_model_did_not_write_it_for_the_heard_line() -> None:
    store = PhraseStore(":memory:")
    store.record(["the", "coffee", "please"], 1.0)
    m = Scripted(default="the check please")
    got = await make(m, store=store).suggest("Would you like the bill?", ["t", "c", "p"])
    assert [g.text for g in got[:2]] == ["The check please.", "The coffee please."]
    assert [g.source for g in got[:2]] == ["model", "phrase"]


async def test_said_before_leads_when_the_model_also_wrote_it_for_the_heard_line() -> None:
    store = PhraseStore(":memory:")
    store.record(["the", "coffee", "please"], 1.0)
    m = Scripted(default="the check please", by_seed={1: "the coffee please"})
    got = await make(m, store=store).suggest("What would you like?", ["t", "c", "p"])
    assert got[0].words == ["the", "coffee", "please"] and got[0].source == "phrase"
    assert got[1].words == ["the", "check", "please"]


async def test_said_before_leads_when_nothing_was_heard() -> None:
    store = PhraseStore(":memory:")
    store.record(["the", "coffee", "please"], 1.0)
    m = Scripted(default="the check please")
    got = await make(m, store=store).suggest(None, ["t", "c", "p"])
    assert [g.source for g in got[:2]] == ["phrase", "model"]


async def test_the_fill_keeps_the_early_list_in_place() -> None:
    store = PhraseStore(":memory:")
    store.record(["i", "want", "lukewarm", "tea"], 1.0)
    store.record(["i", "wish", "less", "talk"], 2.0)
    m = Many("", [], hot=["i want lemon tea"])  # the first round writes nothing; the fill writes one
    seen: list[list[str]] = []
    got = await make(m, store=store).suggest(None, TOKENS, early=lambda s: seen.append([x.text for x in s]))
    assert seen == [["I wish less talk.", "I want lukewarm tea."]]
    assert [g.text for g in got] == ["I wish less talk.", "I want lukewarm tea.", "I want lemon tea."]


async def test_suggest_without_model_gives_phrases_only() -> None:
    store = PhraseStore(":memory:")
    store.record(["i", "want", "lukewarm", "tea"], 1.0)
    store.record(["i", "wish", "less", "talk"], 2.0)
    got = await make(None, store=store).suggest(None, TOKENS)
    assert [s.source for s in got] == ["phrase", "phrase"]
    assert await make(None).suggest(None, TOKENS) == []


async def test_suggest_disabled_in_config_ignores_model() -> None:
    m = Scripted(default="i would like tea")
    cfg = config.load(None)
    cfg.sentence.enabled = False
    eng = SuggestionEngine(m, None, PhraseStore(":memory:"), cfg, CONTRACT, None)
    assert await eng.suggest(None, TOKENS) == []
    assert m.calls == []


async def test_suggest_timeout_keeps_finished_answers() -> None:
    m = Scripted(default="i would like tea", slow={1, 2, 3, 4, 5, 6})
    loop = asyncio.get_running_loop()
    start = loop.time()
    got = await make(m, timeout=0.2).suggest(None, TOKENS)
    assert loop.time() - start < 1.0
    assert [s.words for s in got] == [["i", "would", "like", "tea"]]


async def test_suggest_total_timeout_gives_phrases() -> None:
    store = PhraseStore(":memory:")
    store.record(["i", "want", "lukewarm", "tea"], 1.0)
    m = Scripted(default="i would like tea", delay=5.0)
    got = await make(m, store=store, timeout=0.1).suggest(None, TOKENS)
    assert [s.source for s in got] == ["phrase"]


async def test_suggest_never_raises_on_model_errors() -> None:
    m = Scripted(default="i would like tea", fail={0, 1, 2, 3})
    got = await make(m).suggest(None, TOKENS)
    assert [s.words for s in got] == [["i", "would", "like", "tea"]]
    m2 = Scripted(fail=set(range(7)))
    assert await make(m2).suggest(None, TOKENS) == []


async def test_suggest_empty_tokens() -> None:
    m = Scripted(default="x")
    assert await make(m).suggest(None, []) == []
    assert m.calls == []


async def test_suggest_with_fake_llm_fills_three() -> None:
    tokens = ["c", "y", "o", "t", "w"]
    got = await make(FakeLLM()).suggest(None, tokens)
    assert len(got) == 3
    assert len({tuple(s.words) for s in got}) == 3
    assert all(text.matches(tokens, s.words) for s in got)


async def test_suggest_can_be_cancelled() -> None:
    m = Scripted(default="i would like tea", delay=5.0)
    task = asyncio.ensure_future(make(m, timeout=10).suggest(None, TOKENS))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# ---------------------------------------------------------------- alternatives


async def test_alternatives_fix_the_words_before_and_rank_by_count() -> None:
    words = ["i", "would", "like", "tea"]
    answers = {100 + i: s for i, s in enumerate([
        "i wish like tea", "i want lots tea", "i want less tea", "i would like tea", "i will love tea",
        "i want lots tea", "you want lots tea", "i wish like tea", "i want lots tea",
    ])}  # fmt: skip
    m = Scripted(by_seed=answers)
    got = await make(m).alternatives("Tea?", ["i", "w", "l", "t"], words, 1, k=6)
    assert got[:3] == ["want", "wish", "will"]
    assert "would" not in got
    assert all(w.startswith("w") for w in got)
    assert len(got) == 6  # filled from common words
    assert len(m.calls) == 8
    assert all(c["temperature"] == 1.0 for c in m.calls)
    assert all('w1 ::= "w" a1x1' in c["grammar"] for c in m.calls)  # "would" is excluded by the grammar
    assert m.calls[0]["user"] == text.user_message("Tea?", ["i", "w", "l", "t"])


async def test_alternatives_later_word_fixes_the_prefix() -> None:
    m = Scripted(default="i would love tea")
    words = ["i", "would", "like", "tea"]
    got = await make(m).alternatives(None, ["i", "w", "l", "t"], words, 2, k=3)
    assert m.calls[0]["user"].endswith("Typed: i would l t")
    assert got[0] == "love"


async def test_alternatives_for_a_whole_word_use_its_first_letter() -> None:
    m = Scripted(default="i would like coconut")
    got = await make(m).alternatives(None, ["i", "w", "l", "coffee"], ["i", "would", "like", "coffee"], 3)
    assert m.calls[0]["user"].endswith("Typed: i would like c")
    assert got[0] == "coconut"


async def test_alternatives_without_model_use_phrases_then_common_words() -> None:
    store = PhraseStore(":memory:")
    store.record(["i", "wish", "like", "tea"], 1.0)
    got = await make(None, store=store).alternatives(None, TOKENS, ["i", "would", "like", "tea"], 1, k=4)
    assert got[0] == "wish"
    assert got[1:] == [w for w in WORDS["w"] if w not in ("would", "wish")][:3]


async def test_alternatives_short_token_budget() -> None:
    m = Scripted(default="i would love tea")
    await make(m).alternatives(None, TOKENS, ["i", "would", "like", "tea"], 2)
    # About four tokens a word, so a sample that never emits a space ends early.
    assert all(c["max_tokens"] == 4 + 4 * len(TOKENS) for c in m.calls)


async def test_alternatives_do_not_wait_for_the_last_samples() -> None:
    m = Scripted(default="i would love tea", slow={106, 107})
    loop = asyncio.get_running_loop()
    start = loop.time()
    got = await make(m, timeout=5.0).alternatives(None, TOKENS, ["i", "would", "like", "tea"], 2)
    assert loop.time() - start < 1.0
    assert got[0] == "love"


async def test_alternatives_have_their_own_shorter_timeout(monkeypatch) -> None:
    monkeypatch.setattr(engine, "ALT_TIMEOUT", 0.2)
    m = Scripted(default="i would love tea", slow={102, 103, 104, 105, 106, 107})
    loop = asyncio.get_running_loop()
    start = loop.time()
    got = await make(m, timeout=5.0).alternatives(None, TOKENS, ["i", "would", "like", "tea"], 2)
    assert loop.time() - start < 1.0
    assert got[0] == "love"  # the two finished samples


async def test_alternatives_drop_non_words_seen_once() -> None:
    words = ["add", "milk", "or", "lemon", "please"]
    tokens = ["a", "m", "o", "l", "p"]
    answers = {100: "add milk oalted lemon please", 101: "add milk on lemon please",
               102: "add milk orz lemon please", 103: "add milk orz lemon please",
               104: "add milk of lemon please"}  # fmt: skip
    got = await make(Scripted(by_seed=answers)).alternatives(None, tokens, words, 2)
    assert "oalted" not in got
    assert got[:3] == ["orz", "on", "of"]  # twice, or once but a known word


async def test_alternatives_keep_a_word_seen_once_from_the_users_phrases() -> None:
    store = PhraseStore(":memory:")
    store.record(["we", "love", "amla", "juice"], 1.0)
    answers = {100: "add amla", 101: "add amlaki"}
    eng = make(Scripted(by_seed=answers), store=store)
    got = await eng.alternatives(None, ["a", "a"], ["add", "apple"], 1)
    assert "amla" in got
    assert "amlaki" not in got


async def test_alternatives_offer_only_a_and_i_as_one_letter_words() -> None:
    # Decision 1: `alt` locks "a" and "i" in upper case, so they are real choices now; "x" is not a word.
    for letter in ("a", "i", "x"):
        current = next(w for w in WORDS[letter] if len(w) > 1)
        got = await make(None).alternatives(None, [letter], [current], 0, k=10)
        assert got and all(len(w) > 1 or w in ("a", "i") for w in got)
        assert (letter in got) is (letter in ("a", "i"))


async def test_gather_within_collects_cancelled_calls() -> None:
    finished: list[str] = []

    async def slow() -> str:
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            finished.append("cancelled")
            raise
        return "late"

    async def fast() -> str:
        return "ok"

    got = await engine._gather_within([fast(), slow(), slow()], 5.0, enough=1)
    assert got == ["ok", "", ""]
    assert finished == ["cancelled", "cancelled"]  # already collected when _gather_within returns
    got = await engine._gather_within([fast(), slow()], 0.05)
    assert got == ["ok", ""]
    assert len(finished) == 3


@pytest.mark.parametrize("index", [-1, 4])
async def test_alternatives_bad_index(index: int) -> None:
    assert await make(FakeLLM()).alternatives(None, TOKENS, ["i", "would", "like", "tea"], index) == []


async def test_alternatives_mismatched_lengths() -> None:
    assert await make(FakeLLM()).alternatives(None, TOKENS, ["i", "would"], 0) == []


# ---------------------------------------------------------------- buttons


async def test_buttons_with_model() -> None:
    m = Scripted(default='{"kind": "choice", "options": ["The blue shirt", "green one"]}')
    got = await make(buttons=m).buttons("Do you want the blue shirt or the green one?")
    assert got == Buttons("choice", ["blue shirt", "green one"])
    call = m.calls[0]
    assert call["system"] == "BUTTONS PROMPT"
    assert call["user"] == "Heard: Do you want the blue shirt or the green one?"
    assert call["json_mode"] is True


async def test_buttons_model_garbage_falls_back_to_rules() -> None:
    m = Scripted(default="I think tea")
    assert await make(buttons=m).buttons("Tea or coffee?") == Buttons("choice", ["tea", "coffee"])


async def test_buttons_model_error_or_timeout_falls_back() -> None:
    m = Scripted(fail={None})
    assert await make(buttons=m).buttons("Are you cold?") == Buttons("yes_no", ["yes", "no"])
    slow = Scripted(default='{"kind": "open", "options": []}', delay=5.0)
    assert await make(buttons=slow, timeout=0.1).buttons("Are you cold?") == Buttons("yes_no", ["yes", "no"])


async def test_buttons_disabled_uses_rules() -> None:
    m = Scripted(default='{"kind": "open", "options": []}')
    assert await make(buttons=m, buttons_enabled=False).buttons("Are you cold?") == Buttons(
        "yes_no", ["yes", "no"]
    )
    assert m.calls == []


async def test_buttons_empty_heard() -> None:
    assert await make().buttons("   ") is None


# ---------------------------------------------------------------- options for open questions (kind "scale")

SCALE_TABLE = [
    ("How many spoons of sugar would you like?", ["one", "none", "two", "three", "four"]),
    ("How many sugars?", ["one", "none", "two", "three", "four"]),
    ("How many children do you have?", ["one", "none", "two", "three", "four"]),
    ("How many nights will you stay?", ["two", "one", "three", "four"]),
    ("How much milk would you like?", ["some", "a little", "a lot", "none"]),
    ("How much time do you have?", ["an hour", "a few minutes", "a couple of hours", "all day"]),
    ("How long would you like to stay?", ["an hour", "a few minutes", "a couple of hours", "all day"]),
    ("How long have you been waiting?", ["an hour", "a few minutes", "a couple of hours", "all day"]),
    ("How long have you lived here?", ["a few years", "a year", "many years", "a few months"]),
    ("When do you want to eat?", ["in an hour", "now", "later", "tomorrow"]),
    ("When are you free?", ["in an hour", "now", "later", "tomorrow"]),
    ("How soon can you come?", ["in an hour", "now", "later", "tomorrow"]),
    (
        "What time should I pick you up tomorrow?",
        ["at noon", "in the morning", "in the afternoon", "in the evening"],
    ),
    ("How often do you go there?", ["sometimes", "never", "often", "every day"]),
    ("How are you?", ["good", "okay", "great", "tired", "not great"]),
    ("Hi! How are you feeling today?", ["good", "okay", "great", "tired", "not great"]),
    ("How do you feel?", ["good", "okay", "great", "tired", "not great"]),
    ("How's it going?", ["good", "okay", "great", "tired", "not great"]),
    ("How was your day?", ["good", "okay", "great", "not great"]),
    ("How did you sleep?", ["well", "okay", "very well", "badly"]),
    ("How much does it hurt?", ["a little", "not at all", "a lot", "very much"]),
    ("What size would you like?", ["medium", "small", "large"]),
    ("How spicy do you want it?", ["medium", "mild", "hot"]),
    ("I'm making tea. How many sugars?", ["one", "none", "two", "three", "four"]),
    ("How many sugars? Milk too.", ["one", "none", "two", "three", "four"]),
    ("How long is the wait?", ["an hour", "a few minutes", "a couple of hours", "all day"]),
    ("How do you like Berlin?", ["good", "okay", "great", "not great"]),
]
STAY_OPEN = [
    "What is your name?",
    "Where are you from?",
    "How old are you?",
    "How much is it?",
    "How much does it cost?",
    "How much do I owe you?",
    "How are you getting home?",
    "When did you arrive?",
    "When is your birthday?",
    "What time is it?",
    "Who is coming tonight?",
    "Why did you leave?",
    "What would you like to eat?",
    "Tell me about your weekend.",
    "How are you? What did you do today?",  # the last question is the one being answered
    "How long is the table?",
    "How long ago did it happen?",
    "How much do you weigh?",
    "How hot is it outside?",
    "How do you like your eggs?",
    "",
]


@pytest.mark.parametrize(("heard", "options"), SCALE_TABLE)
def test_scale_options(heard: str, options: list[str]) -> None:
    got = scale_buttons(heard)
    assert got == Buttons("scale", options)
    assert len(got.options) <= 5 and len(set(got.options)) == len(got.options)


@pytest.mark.parametrize("heard", STAY_OPEN)
def test_questions_that_stay_open(heard: str) -> None:
    assert scale_buttons(heard) is None


async def test_scale_is_added_only_where_the_model_says_open() -> None:
    m = Scripted(default='{"kind": "open", "options": []}')
    eng = make(buttons=m)
    got = await eng.buttons("How many spoons of sugar would you like?")
    assert got == Buttons("scale", ["one", "none", "two", "three", "four"])
    assert await eng.buttons("What is your name?") == Buttons("open", [])
    # The model's own kinds are never replaced: its yes_no stays, even on a "how" question.
    yes = Scripted(default='{"kind": "yes_no", "options": []}')
    assert await make(buttons=yes).buttons("How about a walk?") == Buttons("yes_no", ["yes", "no"])


async def test_scale_also_follows_the_rules_fallback() -> None:
    eng = make(buttons=Scripted(fail={None}))
    assert await eng.buttons("How long would you like to stay?") == Buttons(
        "scale", ["an hour", "a few minutes", "a couple of hours", "all day"]
    )


def test_scale_leaves_the_measured_rules_and_parser_alone() -> None:
    # The scores in eval/results come from rule_buttons and parse_buttons; neither ever says "scale".
    assert rule_buttons("How many spoons of sugar would you like?") == Buttons("open", [])
    assert parse_buttons('{"kind": "scale", "options": ["one", "two"]}') is None


@pytest.mark.parametrize(
    "answer, want",
    [
        ('{"kind": "yes_no", "options": ["yes", "no"]}', Buttons("yes_no", ["yes", "no"])),
        ('{"kind": "yes_no", "options": []}', Buttons("yes_no", ["yes", "no"])),
        ('{"kind": "open", "options": []}', Buttons("open", [])),
        (
            '```json\n{"kind": "choice", "options": ["tea", "coffee"]}\n```',
            Buttons("choice", ["tea", "coffee"]),
        ),
        ('{"kind": "choice", "options": ["Tea!", "tea", "a coffee"]}', Buttons("choice", ["tea", "coffee"])),
        ('{"kind": "choice", "options": ["tea"]}', None),
        ('{"kind": "choice", "options": ["tea", 3]}', None),
        ('{"kind": "choice", "options": "tea, coffee"}', None),
        ('{"kind": "choice", "options": ["tea", "' + "x" * 80 + '"]}', None),
        ('{"kind": "maybe", "options": []}', None),
        ('["yes_no"]', None),
        ("not json", None),
        ('{"kind": "open"', None),
    ],
)
def test_parse_buttons(answer: str, want: Buttons | None) -> None:
    assert parse_buttons(answer) == want


@pytest.mark.parametrize(
    "heard, want",
    [
        ("Tea or coffee?", Buttons("choice", ["tea", "coffee"])),
        ("Do you want the blue shirt or the green one today?", Buttons(CH, ["blue shirt", "green one"])),
        ("Should I open the window or turn on the fan?", Buttons(CH, ["open the window", "turn on the fan"])),
        ("Would you like tea, coffee or juice?", Buttons("choice", ["tea", "coffee", "juice"])),
        (SMALL, Buttons(CH, ["small coffee", "large one"])),
        ("Would you like some soup?", Buttons("yes_no", ["yes", "no"])),
        ("Can you join the meeting in an hour or so?", Buttons("yes_no", ["yes", "no"])),
        ("Is it ready, more or less?", Buttons("yes_no", ["yes", "no"])),
        ("The table by the window is free, isn't it?", Buttons("yes_no", ["yes", "no"])),
        ("You liked it, right?", Buttons("yes_no", ["yes", "no"])),
        ("Do you want one or two?", Buttons(CH, ["one", "two"])),
        ("Is it one or two?", Buttons(CH, ["one", "two"])),
        ("Left or right?", Buttons(CH, ["left", "right"])),
        ("Now or in ten minutes?", Buttons(CH, ["now", "in ten minutes"])),
        ("Do you want to go now or later?", Buttons(CH, ["now", "later"])),
        ("Can you wait an hour or two?", Buttons("yes_no", ["yes", "no"])),
        ("How did you sleep last night?", Buttons("open", [])),
        ("Good morning!", Buttons("open", [])),
    ],
)  # fmt: skip
def test_rule_buttons(heard: str, want: Buttons) -> None:
    assert rule_buttons(heard) == want


def test_rule_buttons_never_fail_on_odd_input() -> None:
    for heard in ["or", "or or or", "?", ",,,", "a or", "or b", "x" * 300, "Or what?", "tea, or, coffee"]:
        assert rule_buttons(heard).kind in ("yes_no", "choice", "open")


def test_score_rules_counts() -> None:
    rows = [
        ("Tea or coffee?", Buttons("choice", ["tea", "coffee"])),
        ("Tea or coffee?", Buttons("choice", ["green tea", "coffee"])),
        ("Are you cold?", Buttons("open", [])),
    ]
    result = score_rules(rows)
    assert (result["rows"], result["kind_right"], result["exact"]) == (3, 2, 1)


# The answer-buttons test set lives in the private working folder (or models/ once the models worker has
# copied it). The test is skipped where neither exists.
_TEST_SETS = [
    Path(__file__).resolve().parent.parent / "models" / "quick-replies" / "test.jsonl",
    Path(__file__).resolve().parents[2] / "distil" / "quick-replies" / "work" / "test_v1.jsonl",
]


@pytest.mark.skipif(not any(p.exists() for p in _TEST_SETS), reason="answer-buttons test set not present")
def test_rules_on_the_answer_buttons_test_set() -> None:
    path = next(p for p in _TEST_SETS if p.exists())
    rows = load_rows(str(path))
    assert len(rows) == 346
    result = score_rules(rows)
    # A guard against regressions, set below what was measured (see the engine worker's report).
    assert result["kind_right"] / result["rows"] > 0.9
    assert result["exact"] / result["rows"] > 0.75
    json.dumps(result)


# ---------------------------------------------------------------- decision 2: samples as one request


class Many:
    """A model with complete_many: answers by temperature; optional delays for the greedy and the batch."""

    def __init__(self, greedy: str, sampled: list[str], hot: list[str] | None = None,
                 greedy_delay: float = 0.0, many_delay: float = 0.0) -> None:  # fmt: skip
        self.name = "many"
        self.greedy, self.sampled, self.hot = greedy, sampled, hot or []
        self.greedy_delay, self.many_delay = greedy_delay, many_delay
        self.calls: list[dict] = []

    async def complete(self, system, user, *, grammar=None, temperature=0.0, seed=None, max_tokens=40,
                       json_mode=False) -> str:  # fmt: skip
        self.calls.append(dict(kind="one", user=user, grammar=grammar, temperature=temperature))
        await asyncio.sleep(self.greedy_delay)
        return self.greedy

    async def complete_many(self, system, user, n, *, grammar=None, temperature=0.8, seed=None,
                            max_tokens=40) -> list[str]:  # fmt: skip
        self.calls.append(dict(kind="many", n=n, user=user, grammar=grammar, temperature=temperature))
        await asyncio.sleep(self.many_delay)
        pool = self.hot if temperature > 1.0 else self.sampled
        return [pool[i % len(pool)] for i in range(n)] if pool else []

    async def healthy(self) -> bool:
        return True


async def test_suggest_sends_greedy_plus_one_request_with_n() -> None:
    fake = FakeLLM()
    got = await make(fake).suggest(None, TOKENS)
    assert len(fake.calls) == 2
    assert fake.calls[0]["temperature"] == 0.0 and "n" not in fake.calls[0]
    assert fake.calls[1]["n"] == 6 and fake.calls[1]["temperature"] == 0.8
    assert got and all(text.matches(TOKENS, g.words) for g in got)


async def test_suggest_sampling_variants() -> None:
    fake = FakeLLM()
    e = make(fake)
    e.sampling = "n"
    await e.suggest(None, TOKENS)
    assert len(fake.calls) == 1 and fake.calls[0]["n"] == 7
    fake.calls.clear()
    e.sampling = "separate"
    await e.suggest(None, TOKENS)
    assert len(fake.calls) == 7 and all("n" not in c for c in fake.calls)


async def test_duplicates_from_one_request_are_merged_and_counted() -> None:
    m = Many("i want lots tea", ["i would like tea"] * 4 + ["i want lots tea", "i will leave tomorrow"])
    got = await make(m).suggest(None, TOKENS)
    assert [g.text for g in got] == ["I would like tea.", "I want lots tea.", "I will leave tomorrow."]


async def test_empty_slots_are_filled_after_the_early_answer() -> None:
    m = Many("i would like tea", ["i would like tea"], hot=["i want lemon tea", "i will love tea"])
    seen: list[list[str]] = []
    got = await make(m).suggest(None, TOKENS, early=lambda s: seen.append([x.text for x in s]))
    assert seen == [["I would like tea."]]
    assert [g.text for g in got] == ["I would like tea.", "I want lemon tea.", "I will love tea."]
    assert m.calls[-1]["kind"] == "many" and m.calls[-1]["temperature"] > 1.0


async def test_no_fill_without_early() -> None:
    m = Many("i would like tea", ["i would like tea"], hot=["i want lemon tea"])
    got = await make(m).suggest(None, TOKENS)
    assert [g.text for g in got] == ["I would like tea."]
    assert all(c["temperature"] <= 1.0 for c in m.calls)


async def test_no_fill_when_the_list_is_full() -> None:
    m = Many("i would like tea", ["i want lemon tea", "i will love tea"], hot=["i want lots tea"])
    called: list[int] = []
    got = await make(m).suggest(None, TOKENS, early=lambda s: called.append(1))
    assert len(got) == 3 and called == []


async def test_suggest_never_blocks_past_its_budget() -> None:
    # The batch is stuck: the greedy answer that arrived is shown, within the 1.5 s limit.
    m = Many("i would like tea", ["i want lemon tea"], greedy_delay=0.05, many_delay=10.0)
    e = make(m, timeout=4.0)
    assert e.suggest_budget == engine.SUGGEST_BUDGET == 1.5
    e.suggest_budget = 0.3
    start = asyncio.get_running_loop().time()
    got = await e.suggest(None, TOKENS, early=lambda s: None)
    assert asyncio.get_running_loop().time() - start < 0.6
    assert [g.text for g in got] == ["I would like tea."]


async def test_alternatives_one_request_and_locked_words() -> None:
    m = Many("", ["i would tea", "i would tea", "i wish tea", "i wish tea"])
    got = await make(m).alternatives(None, ["i", "w", "t"], ["i", "want", "tea"], 1, k=6)
    assert got[:2] == ["would", "wish"]
    assert len(m.calls) == 1 and m.calls[0]["n"] == engine.ALT_SAMPLES
    assert m.calls[0]["user"].endswith("Typed: i w t")
    assert 'w0 ::= "i"\n' in m.calls[0]["grammar"]  # the shown "i" is locked, it cannot become "is"


async def test_alternatives_budget_is_two_seconds() -> None:
    e = make(Many("", []), timeout=4.0)
    assert e.alt_budget == engine.ALT_TIMEOUT == 2.0
    e.alt_budget = 0.2
    m = Many("", ["i would tea"], many_delay=10.0)
    e._sentence = m
    start = asyncio.get_running_loop().time()
    got = await e.alternatives(None, ["i", "w", "t"], ["i", "want", "tea"], 1, k=3)
    assert asyncio.get_running_loop().time() - start < 0.5
    assert got and all(w.startswith("w") and w != "want" for w in got)  # filled from the word list


async def test_suggest_with_locked_tokens() -> None:
    fake = FakeLLM()
    got = await make(fake).suggest(None, ["I", "w", "A", "c"])
    assert got and all(g.words[0] == "i" and g.words[2] == "a" for g in got)
    assert fake.calls[0]["user"].endswith("Typed: i w a c")
