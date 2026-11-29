"""Tests for the model client, the grammar builder and the fake model."""

from __future__ import annotations

import asyncio
import json
import re

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from oneletter import text
from oneletter.llm import LLM, WORDS, FakeLLM, LlamaServer, build_grammar

# ---------------------------------------------------------------- build_grammar


def test_grammar_matches_the_spec_example() -> None:
    g = build_grammar(["i", "w", "coffee"])
    lines = g.strip().split("\n")
    assert lines[0] == 'root ::= w0 " " w1 " " w2'
    assert lines[1] == 'w0 ::= "i" rest'
    assert lines[2] == 'w1 ::= "w" rest'
    assert lines[3] == 'w2 ::= "coffee"'
    assert lines[4].startswith("rest ::= [a-z]*")


def test_grammar_allows_apostrophes_inside_words() -> None:
    g = build_grammar(["d"])
    rest = g.strip().split("\n")[-1]
    assert "'" in rest
    # Turn the rule into a regex to check what it accepts: "don't" yes, "dont'" no.
    pattern = "d[a-z]*('[a-z]+)*"
    assert re.fullmatch(pattern, "don't")
    assert re.fullmatch(pattern, "d")
    assert not re.fullmatch(pattern, "dont'")
    assert rest == 'rest ::= [a-z]* ("\'" [a-z]+)*'


def test_grammar_keeps_whole_words_with_apostrophes_literal() -> None:
    g = build_grammar(["i'm", "t"])
    assert 'w0 ::= "i\'m"' in g


def test_grammar_escapes_quotes_and_backslashes() -> None:
    g = build_grammar(['a"b', "c\\d"])
    assert 'w0 ::= "a\\"b"' in g
    assert 'w1 ::= "c\\\\d"' in g


def test_grammar_lower_cases() -> None:
    assert 'w0 ::= "tea"' in build_grammar(["TEA"])


def test_grammar_single_token() -> None:
    g = build_grammar(["y"])
    assert g.startswith("root ::= w0\n")


@pytest.mark.parametrize("tokens", [[], [""]])
def test_grammar_rejects_empty(tokens: list[str]) -> None:
    with pytest.raises(ValueError):
        build_grammar(tokens)


# ---------------------------------------------------------------- FakeLLM


async def test_fake_fits_the_tokens() -> None:
    fake = FakeLLM()
    tokens = ["i", "w", "l", "a", "c", "o", "t", "p"]
    for seed in range(10):
        out = await fake.complete("sys", text.user_message("Tea?", tokens), temperature=0.8, seed=seed)
        assert text.matches(tokens, text.normalise(out)), out


async def test_fake_keeps_whole_words_and_covers_every_letter() -> None:
    fake = FakeLLM()
    tokens = [*"abcdefghijklmnopqrstuvwxyz", "coffee"]
    out = await fake.complete("sys", text.user_message(None, tokens))
    words = text.normalise(out)
    assert text.matches(tokens, words)
    assert words[-1] == "coffee"


async def test_fake_is_deterministic() -> None:
    a, b = FakeLLM(), FakeLLM()
    user = text.user_message(None, ["c", "y", "h", "m"])
    for seed in (None, 0, 1, 2, 7):
        assert await a.complete("s", user, temperature=0.8, seed=seed) == await b.complete(
            "s", user, temperature=0.8, seed=seed
        )


async def test_fake_greedy_uses_first_words() -> None:
    out = await FakeLLM().complete("s", text.user_message(None, ["c", "y"]), temperature=0.0, seed=3)
    assert out == f"{WORDS['c'][0]} {WORDS['y'][0]}"


async def test_fake_json_mode() -> None:
    fake = FakeLLM()
    assert json.loads(await fake.complete("s", "Heard: Tea?", json_mode=True))["kind"] == "yes_no"
    assert json.loads(await fake.complete("s", "Heard: Hello there.", json_mode=True))["kind"] == "open"
    how_many = await fake.complete("s", "Heard: How many sugars would you like?", json_mode=True)
    assert json.loads(how_many)["kind"] == "open"  # a question-word question, as the tuned model says
    assert await fake.healthy()
    assert isinstance(fake, LLM)


def test_word_list_is_lower_case_and_valid() -> None:
    for letter, words in WORDS.items():
        assert words and all(w[0] == letter and text.normalise(w) == [w] for w in words)


# ---------------------------------------------------------------- LlamaServer against a local stub server


class Stub:
    def __init__(self) -> None:
        self.bodies: list[dict] = []
        self.status = 200
        self.content: object = "i would like tea"
        self.delay = 0.0
        self.drop = 0  # close the connection without an answer this many times

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self.chat)
        app.router.add_get("/v1/models", self.models)
        return app

    async def chat(self, request: web.Request) -> web.Response:
        self.bodies.append(await request.json())
        if self.drop:
            self.drop -= 1
            assert request.transport is not None
            request.transport.close()  # what llama-server does to a connection idle for 5 s
            return web.Response()
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.status != 200:
            return web.Response(status=self.status, text="broken")
        return web.json_response({"choices": [{"message": {"role": "assistant", "content": self.content}}]})

    async def models(self, request: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": "x"}]})


@pytest.fixture
async def stub():
    s = Stub()
    server = TestServer(s.app(), host="127.0.0.1")
    await server.start_server()
    s.url = str(server.make_url("/v1"))
    yield s
    await server.close()


async def test_server_sends_the_extra_fields(stub: Stub) -> None:
    llm = LlamaServer(stub.url, "initials-expand", timeout=2.0)
    try:
        out = await llm.complete(
            "SYS", "USER", grammar='root ::= "x"', temperature=0.8, seed=5, max_tokens=30
        )
    finally:
        await llm.close()
    assert out == "i would like tea"
    body = stub.bodies[0]
    assert body["model"] == "initials-expand"
    assert body["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}]
    assert body["grammar"] == 'root ::= "x"'
    assert body["seed"] == 5
    assert body["temperature"] == 0.8
    assert body["max_tokens"] == 30
    assert body["cache_prompt"] is True
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stream"] is False


async def test_server_json_mode_and_no_seed(stub: Stub) -> None:
    llm = LlamaServer(stub.url, "quick-replies")
    try:
        await llm.complete("S", "Heard: Tea?", json_mode=True)
    finally:
        await llm.close()
    body = stub.bodies[0]
    assert body["response_format"] == {"type": "json_object"}
    assert "seed" not in body and "grammar" not in body


async def test_server_strips_thinking(stub: Stub) -> None:
    stub.content = "<think>hmm</think>\n can you help "
    llm = LlamaServer(stub.url, "m")
    try:
        assert await llm.complete("S", "U") == "can you help"
    finally:
        await llm.close()


async def test_server_error_status_raises(stub: Stub) -> None:
    stub.status = 500
    llm = LlamaServer(stub.url, "m")
    try:
        with pytest.raises(RuntimeError):
            await llm.complete("S", "U")
    finally:
        await llm.close()


async def test_server_bad_content_raises(stub: Stub) -> None:
    stub.content = None
    llm = LlamaServer(stub.url, "m")
    try:
        with pytest.raises(RuntimeError):
            await llm.complete("S", "U")
    finally:
        await llm.close()


async def test_server_timeout(stub: Stub) -> None:
    stub.delay = 1.0
    llm = LlamaServer(stub.url, "m", timeout=0.1)
    try:
        with pytest.raises(TimeoutError):
            await llm.complete("S", "U")
    finally:
        await llm.close()


async def test_one_shared_session(stub: Stub) -> None:
    llm = LlamaServer(stub.url, "m")
    try:
        await asyncio.gather(*(llm.complete("S", "U", seed=i) for i in range(5)))
        first = llm._session
        await llm.complete("S", "U")
        assert llm._session is first
    finally:
        await llm.close()
    assert len(stub.bodies) == 6


async def test_healthy(stub: Stub) -> None:
    llm = LlamaServer(stub.url, "m")
    try:
        assert await llm.healthy()
    finally:
        await llm.close()


async def test_unhealthy_when_nothing_listens() -> None:
    # Port 9 (discard) on loopback: nothing listens there in the test environment.
    llm = LlamaServer("http://127.0.0.1:9/v1", "m", health_ttl=0.0)
    try:
        assert not await llm.healthy()
    finally:
        await llm.close()


def test_build_grammar_can_exclude_the_shown_word() -> None:
    from oneletter.llm import build_grammar

    g = build_grammar(["add", "milk", "o", "l"], {2: "or", 3: "lemon"})
    assert 'w2 ::= "o" a2x1' in g
    assert "a2x1 ::= ([abcdefghijklmnopqstuvwxyz] rest)" in g  # "or" and "or..." cannot be produced
    assert "a3x4 ::= ([abcdefghijklmopqrstuvwxyz] rest)?" in g  # "lemo" may stop, "lemon" may not follow
    assert 'w0 ::= "add"' in g
    # A whole-word token, or an avoided word that does not start with the letter, is left alone.
    assert build_grammar(["i", "w"], {1: "x"}) == build_grammar(["i", "w"])


# ---------------------------------------------------------------- decision 1 and decision 2


def test_grammar_treats_upper_case_letter_as_a_locked_word() -> None:
    g = build_grammar(["I", "w", "A", "c"])
    assert 'w0 ::= "i"\n' in g  # the whole word "i", not "i" followed by more letters
    assert 'w1 ::= "w" rest' in g
    assert 'w2 ::= "a"\n' in g
    assert 'w3 ::= "c" rest' in g


def test_grammar_locked_word_is_never_avoided() -> None:
    # An avoid entry only applies to a first-letter token; a locked word stays literal.
    assert 'w0 ::= "i"\n' in build_grammar(["I", "t"], {0: "is"})


class ManyStub(Stub):
    async def chat(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.bodies.append(body)
        choices = [{"index": i, "message": {"role": "assistant", "content": f"<think></think>s{i}"}}
                   for i in range(body.get("n", 1))]  # fmt: skip
        choices.append({"index": 99, "message": {"content": None}})  # an answer with no text is skipped
        return web.json_response({"choices": choices})


async def test_complete_many_sends_n_in_one_request() -> None:
    s = ManyStub()
    server = TestServer(s.app(), host="127.0.0.1")
    await server.start_server()
    llm = LlamaServer(str(server.make_url("/v1")), "initials-expand", timeout=2.0)
    try:
        out = await llm.complete_many("SYS", "USER", 6, grammar='root ::= "x"', temperature=0.8, seed=1)
    finally:
        await llm.close()
        await server.close()
    assert out == [f"s{i}" for i in range(6)]
    assert len(s.bodies) == 1
    body = s.bodies[0]
    assert body["n"] == 6 and body["temperature"] == 0.8 and body["seed"] == 1
    assert body["grammar"] == 'root ::= "x"' and body["cache_prompt"] is True


async def test_complete_many_error_status_raises(stub: Stub) -> None:
    stub.status = 500
    llm = LlamaServer(stub.url, "m", timeout=2.0)
    try:
        with pytest.raises(RuntimeError):
            await llm.complete_many("S", "U", 3)
    finally:
        await llm.close()


async def test_fake_complete_many_is_one_call_like_n_seeds() -> None:
    fake = FakeLLM()
    user = text.user_message(None, ["i", "w", "l", "t"])
    many = await fake.complete_many("S", user, 4, temperature=0.8, seed=1)
    one_by_one = [await FakeLLM().complete("S", user, temperature=0.8, seed=s) for s in range(1, 5)]
    assert many == one_by_one
    assert len(fake.calls) == 1 and fake.calls[0]["n"] == 4


async def test_a_dropped_connection_is_tried_once_more(stub: Stub) -> None:
    stub.drop = 1
    llm = LlamaServer(stub.url, "m", timeout=2.0)
    try:
        assert await llm.complete("SYS", "USER") == "i would like tea"
        stub.drop = 1
        assert await llm.complete_many("SYS", "USER", 3) == ["i would like tea"]
    finally:
        await llm.close()
    assert len(stub.bodies) == 4


async def test_a_connection_dropped_twice_is_an_error(stub: Stub) -> None:
    stub.drop = 2
    llm = LlamaServer(stub.url, "m", timeout=2.0)
    try:
        with pytest.raises(aiohttp.ServerDisconnectedError):
            await llm.complete("SYS", "USER")
    finally:
        await llm.close()


async def test_idle_connections_are_dropped_before_the_server_does() -> None:
    from oneletter import llm as llm_module

    llm = LlamaServer("http://127.0.0.1:9/v1", "m")
    try:
        connector = llm._get_session().connector
        assert connector is not None
        assert llm_module.KEEPALIVE_SECONDS < 5.0  # llama-server and whisper-server close after 5 s idle
        assert connector._keepalive_timeout == llm_module.KEEPALIVE_SECONDS
    finally:
        await llm.close()
