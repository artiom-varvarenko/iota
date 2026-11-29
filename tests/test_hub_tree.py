"""The answer tree through the hub and its WebSocket (oneletter/tree.py, oneletter/fuller.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer
from test_hub import TOKEN, FakeEngine, FakeGlasses, FakeListener, FakeSpeaker, Kit, connect, send, until

from oneletter import config
from oneletter.hub import create_app, plain_render
from oneletter.phrases import PhraseStore


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    (tmp_path / "phone.html").write_text("<!doctype html><title>phone</title>")
    (tmp_path / "stage.html").write_text("<!doctype html><title>stage</title>")
    (tmp_path / "shared.js").write_text("export const x = 1;")
    return tmp_path


@pytest.fixture
async def make_kit(web_dir: Path):
    kits: list[Kit] = []

    async def make(tree: bool = False, fuller: Any = None) -> Kit:
        cfg = config.load(None)
        cfg.tree.enabled = tree
        app = create_app(
            cfg,
            engine=FakeEngine(),
            listener=FakeListener(),
            speaker=FakeSpeaker(),
            glasses=FakeGlasses(),
            store=PhraseStore(":memory:"),
            token=TOKEN,
            render=plain_render,
            web_dir=web_dir,
            fuller=fuller,
        )
        client = TestClient(TestServer(app))
        await client.start_server()
        kit = Kit(client, app)
        kits.append(kit)
        return kit

    yield make
    for kit in kits:
        await kit.client.close()


async def test_answer_tree_two_presses_over_the_socket(make_kit) -> None:
    kit = await make_kit(tree=True)
    ws, _, first = await connect(kit)
    assert first["tree"]["level"] == 1 and first["buttons"]["options"][0] == "Okay"  # the phrase board
    await send(ws, {"type": "heard", "text": "Do you want sugar?"})
    s = await until(ws, lambda s: s["buttons"] is not None and s["buttons"]["options"][0] == "Yes")
    assert s["buttons"]["options"] == ["Yes", "No >", "No", "Yes >", "Answers >"]
    assert s["tree"]["slots"] == ["say", "open", "say", "open", "open"]
    await send(ws, {"type": "pad", "dir": "up"})  # opens "Yes >": nothing is said
    s = await until(ws, lambda s: s["tree"]["level"] == 2)
    assert s["tree"]["title"] == "Yes" and kit.hub.speaker.said == []
    await send(ws, {"type": "pad", "dir": "ok"})  # within the guard: ignored
    await asyncio.sleep(0.55)
    await send(ws, {"type": "pad", "dir": "right"})
    s = await until(ws, lambda s: s["stats"]["sentences"] == 1)
    assert kit.hub.speaker.said == ["Yes, a little."]
    assert s["stats"]["taps"] == 2
    assert s["tree"]["level"] == 1 and s["buttons"]["options"][0] == "Okay"  # back to the board
    await ws.close()


async def test_answer_tree_counter_over_the_socket(make_kit) -> None:
    kit = await make_kit(tree=True)
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "How many spoons of sugar would you like?"})
    s = await until(ws, lambda s: s["buttons"] is not None and s["tree"]["counter"])
    assert s["buttons"]["options"][:3] == ["1", "-1", "+1"]
    await send(ws, {"type": "pad", "dir": "right"})
    await until(ws, lambda s: s["buttons"]["options"][0] == "2")
    await asyncio.sleep(0.2)
    await send(ws, {"type": "pad", "dir": "right"})
    await until(ws, lambda s: s["buttons"]["options"][0] == "3")
    await send(ws, {"type": "pad", "dir": "ok"})
    await until(ws, lambda s: s["stats"]["sentences"] == 1)
    assert kit.hub.speaker.said == ["Three, please."]
    await ws.close()


async def test_answer_tree_off_sends_no_tree(make_kit) -> None:
    kit = await make_kit()
    ws, _, first = await connect(kit)
    assert "tree" not in first and first["buttons"] is None
    await ws.close()


async def test_answer_tree_fuller_answers_fill_yes_after_level_one(make_kit) -> None:
    from oneletter import fuller

    llm = fuller.FakeWriterLLM(delay=0.1)
    kit = await make_kit(tree=True, fuller=fuller.Writer(llm))
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Do you want milk?"})
    first = await until(ws, lambda s: s["buttons"] is not None and s["buttons"]["options"][0] == "Yes")
    assert llm.calls == [] or len(llm.calls) == 1  # level one came first; the request runs behind it
    await asyncio.sleep(0.3)  # the fake model answers
    await send(ws, {"type": "pad", "dir": "up"})
    s = await until(ws, lambda s: s["tree"]["level"] == 2)
    assert s["tree"]["by_model"] == 3 and s["buttons"]["options"][0] == "Yes, some milk, please"
    assert first["tree"]["by_model"] == 0
    await ws.close()


async def test_answer_tree_fuller_failing_keeps_the_static_phrases(make_kit) -> None:
    from oneletter import fuller

    kit = await make_kit(tree=True, fuller=fuller.Writer(fuller.FakeWriterLLM(answer="no json here")))
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Do you want milk?"})
    await until(ws, lambda s: s["buttons"] is not None and s["buttons"]["options"][0] == "Yes")
    await asyncio.sleep(0.1)
    await send(ws, {"type": "pad", "dir": "up"})
    s = await until(ws, lambda s: s["tree"]["level"] == 2)
    assert s["tree"]["by_model"] == 0 and s["buttons"]["options"][0] == "Yes, please"
    await ws.close()


async def test_answer_tree_fuller_answers_that_come_while_open_fill_after_back(make_kit) -> None:
    from oneletter import fuller

    kit = await make_kit(tree=True, fuller=fuller.Writer(fuller.FakeWriterLLM(delay=0.3)))
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Do you want milk?"})
    await until(ws, lambda s: s["buttons"] is not None and s["buttons"]["options"][0] == "Yes")
    await send(ws, {"type": "pad", "dir": "up"})  # open before the model answers
    s = await until(ws, lambda s: s["tree"]["level"] == 2)
    assert s["tree"]["by_model"] == 0
    await asyncio.sleep(0.5)  # the answers arrive while "Yes >" is open: nothing changes under the user
    await send(ws, {"type": "nav", "dir": "back"})
    await until(ws, lambda s: s["tree"]["level"] == 1)
    await asyncio.sleep(0.55)
    await send(ws, {"type": "pad", "dir": "up"})
    s = await until(ws, lambda s: s["tree"]["level"] == 2)
    assert s["tree"]["by_model"] == 3
    await ws.close()
