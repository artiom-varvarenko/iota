"""oneletter/fuller.py: the strict check of model-written yes and no answers, the writer and its cache."""

from __future__ import annotations

import asyncio
import json

from oneletter import fuller, state, tree
from oneletter.state import Buttons


def good(yes: list[str], no: list[str]) -> str:
    return json.dumps({"yes": yes, "no": no})


def test_keeps_short_answers_that_start_right() -> None:
    out = fuller.validate(
        good(["Yes, one spoon", "yes, two spoons please", "Yes"], ["No, I don't take sugar", "Not today"])
    )
    assert out == {
        "yes": ["Yes, one spoon", "Yes, two spoons please"],
        "no": ["No, I don't take sugar", "Not today"],
    }


def test_refuses_what_is_odd_or_unsafe() -> None:
    bad = [
        "No, thanks",  # wrong category
        "Sure, one spoon",  # does not start with yes
        "Yes. I want two. Thanks.",  # more than one sentence
        "Yes, I would like a very large amount of sugar",  # too long
        "Yes, damn right",  # blocked word
        "Yes, see http://x",  # odd characters
        "Yes, <b>one</b>",
        12,
    ]
    assert fuller.validate(good(bad, ["No"])) == {}


def test_too_few_good_answers_keep_the_static_phrases() -> None:
    assert fuller.validate(good(["Yes, one spoon"], ["No, thanks", "No, I'm fine"])) == {
        "no": ["No, thanks", "No, I'm fine"]
    }


def test_not_json_is_nothing() -> None:
    assert fuller.validate("Yes, one spoon") == {}
    assert fuller.validate("[1, 2]") == {}


def test_repeats_are_dropped_and_five_at_most() -> None:
    yes = ["Yes, one", "Yes, one.", "Yes, two", "Yes, three", "Yes, four", "Yes, five", "Yes, six"]
    assert fuller.validate(good(yes, []))["yes"] == [
        "Yes, one",
        "Yes, two",
        "Yes, three",
        "Yes, four",
        "Yes, five",
    ]


async def test_writer_asks_once_per_question_and_caches() -> None:
    llm = fuller.FakeWriterLLM()
    w = fuller.Writer(llm)
    first = await w.write("Do you want sugar?")
    assert first["yes"][0] == "Yes, some sugar, please"
    assert await w.write("do you want SUGAR") == first
    assert len(llm.calls) == 1 and w.cached("Do you want sugar?") == first


async def test_writer_gives_nothing_when_late_or_failing() -> None:
    w = fuller.Writer(fuller.FakeWriterLLM(delay=0.2), timeout=0.05)
    assert await w.write("Do you want milk?") == {}

    class Broken:
        async def complete(self, *a, **k):
            raise RuntimeError("server down")

    assert await fuller.Writer(Broken()).write("Do you want milk?") == {}


def test_request_switches_the_adapter_off() -> None:
    from oneletter.llm import LlamaServer

    body = LlamaServer("http://127.0.0.1:1/v1", "m", extra=fuller.ADAPTER_OFF).payload(
        fuller.SYSTEM, fuller.user_message("Tea?"), grammar=None, temperature=0.0, seed=None, max_tokens=160,
        json_mode=True,
    )  # fmt: skip
    assert body["lora"] == [{"id": 0, "scale": 0}]


def test_set_fuller_fills_yes_and_no_only_while_closed() -> None:
    s = state.new_state()
    s.tree = tree.new_tree(tree.load_phrases())
    state.reduce(s, {"type": "heard", "text": "Do you want sugar?"}, 1.0)
    state.set_buttons(s, s.version, Buttons("yes_no", ["yes", "no"]))
    assert tree.wants_fuller(s) == "Do you want sugar?"
    answers = {"yes": ["Yes, one spoon", "Yes, two spoons"], "no": ["No, I don't eat sugar", "No, not today"]}
    assert tree.set_fuller(s, "Do you want something else?", answers) is False  # an older question
    assert tree.set_fuller(s, "Do you want sugar?", answers) is True
    assert s.buttons.options == ["Yes", "No >", "No", "Yes >", "Answers >"]  # level one is unchanged
    state.reduce(s, {"type": "pad", "dir": "up"}, 2.0)
    # The model's two first, then the static ones: the pad stays full.
    assert s.buttons.options == [
        "Yes, one spoon",
        "Yes, two spoons",
        "Yes, please",
        "Yes, thank you",
        "Yes, a little",
    ]
    assert state.to_json(s)["tree"]["by_model"] == 2
    assert tree.set_fuller(s, "Do you want sugar?", answers) is False  # open: never changes under the user
    assert state.reduce(s, {"type": "pad", "dir": "left"}, 3.0) == [("speak", "Yes, two spoons.", None)]


def test_no_fuller_for_other_questions() -> None:
    s = state.new_state()
    s.tree = tree.new_tree(tree.load_phrases())
    state.reduce(s, {"type": "heard", "text": "Tea or coffee?"}, 1.0)
    state.set_buttons(s, s.version, Buttons("choice", ["tea", "coffee"]))
    assert tree.wants_fuller(s) is None


def test_fake_answers_pass_the_check() -> None:
    raw = asyncio.run(fuller.FakeWriterLLM().complete("", "Question: Do you want milk?"))
    assert set(fuller.validate(raw)) == {"yes", "no"}
