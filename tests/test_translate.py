"""Live translation (oneletter/translate.py), with fakes only: off changes nothing; on, the heard line comes
back in English with the speaker's own words beside it, the shown options are translated ahead, the chosen
sentence is spoken in the other language, and every failure speaks the English."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from oneletter import __main__ as main_module
from oneletter import config, hub, state, translate
from oneletter.hub import HUB, create_app, plain_render
from oneletter.phrases import PhraseStore
from oneletter.state import Buttons
from oneletter.stt import Listener, Segmenter
from oneletter.tts import FakeSpeaker
from tests.test_hub import TOKEN, FakeEngine, FakeGlasses, FakeListener, connect, send, until
from tests.test_stt import _cfg, _script, silence, tone

WEB = Path(__file__).resolve().parents[1] / "oneletter" / "web"
NODE = shutil.which("node")


def on_cfg(**extra: Any) -> config.Config:
    return config.from_dict({"translate": {"other": "de", **extra}})


# ---------------------------------------------------------------- config


def test_off_by_default_and_on_with_a_language() -> None:
    assert config.load(None).translate.other == ""
    cfg = on_cfg()
    assert cfg.translate.other == "de" and cfg.translate.user == "en"
    assert cfg.translate.server == "http://127.0.0.1:8086"


@pytest.mark.parametrize(
    "section",
    [{"other": "xx"}, {"other": "de", "user": "de"}, {"other": "de", "voice": "piper"}, {"user": "fr"}],
)
def test_bad_translate_settings_are_refused(section: dict) -> None:
    with pytest.raises(ValueError, match=r"\[translate\]"):
        config.from_dict({"translate": section})


# ---------------------------------------------------------------- state


def test_state_json_is_unchanged_when_off() -> None:
    st = state.new_state()
    out = state.to_json(st)
    assert "translation" not in out
    assert not state.set_said(st, "Yes.", "Ja.")
    assert not state.set_heard_original(st, "Are you cold?", "Ist dir kalt?")
    assert state.to_json(st) == out


def test_state_keeps_both_languages_when_on() -> None:
    st = state.new_state()
    st.translation = translate.initial_state("de")
    assert state.set_heard_original(st, "Are you cold?", "Ist dir kalt?")
    assert state.set_said(st, "Yes.", "Ja.")
    assert state.set_said(st, "One moment, please.", None)
    out = state.to_json(st)["translation"]
    assert out == {
        "lang": "de",
        "name": "German",
        "heard": {"Are you cold?": "Ist dir kalt?"},
        "said": {"Yes.": "Ja.", "One moment, please.": None},
    }
    json.dumps(out)
    for i in range(state.TRANSLATION_KEEP + 5):
        state.set_said(st, f"Line {i}.", f"Zeile {i}.")
    assert len(st.translation["said"]) == state.TRANSLATION_KEEP


# ---------------------------------------------------------------- the checks on a translation


@pytest.mark.parametrize(
    ("english", "answer", "want"),
    [
        ("Yes.", "Ja.", "Ja."),
        ("Two spoons, please.", '"Zwei Löffel, bitte."', "Zwei Löffel, bitte."),
        ("Two spoons, please.", "German: Zwei Löffel, bitte.", "Zwei Löffel, bitte."),
        ("I would like a cup of tea.", "Ich hätte gern eine Tasse Tee.", "Ich hätte gern eine Tasse Tee."),
        ("OK.", "OK.", "OK."),
        ("Yes.", "", None),
        ("Yes.", "Ja.\nNote: informal.", None),
        ("Yes.", "Ja. Gerne. Sehr gerne, danke schön.", None),
        ("Yes.", "Да.", None),  # Cyrillic is not German
        ("I would like tea.", "I would like tea.", None),  # came back untranslated
        ("Yes.", "Ja " * 40, None),  # far too long
    ],
)
def test_check(english: str, answer: str, want: str | None) -> None:
    assert translate.check(english, answer, "de") == want


def test_check_wants_cyrillic_for_russian() -> None:
    assert translate.check("Yes.", "Да.", "ru") == "Да."
    assert translate.check("Yes.", "Ja.", "ru") is None


def test_prompt_is_short_and_strict() -> None:
    p = translate.system_prompt("de")
    assert "German" in p and "only" in p and len(p) < 300


# ---------------------------------------------------------------- translator


class ScriptedLLM:
    def __init__(self, answers: dict[str, str], delay: float = 0.0, fail: bool = False) -> None:
        self.answers = answers
        self.delay = delay
        self.fail = fail
        self.asked: list[str] = []
        self.kwargs: list[dict] = []

    async def complete(self, system: str, user: str, **kw: Any) -> str:
        self.asked.append(user)
        self.kwargs.append(kw)
        await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("model server answered 503")
        return self.answers.get(user, "")


async def test_translator_caches_and_asks_once_for_the_same_text() -> None:
    llm = ScriptedLLM({"Yes.": "Ja."}, delay=0.05)
    tr = translate.Translator(llm, "de")
    got = await asyncio.gather(tr.translate("Yes."), tr.translate("Yes."))
    assert got == ["Ja.", "Ja."]
    assert await tr.translate("Yes.") == "Ja."
    assert llm.asked == ["Yes."]
    assert llm.kwargs[0]["temperature"] == 0.0 and llm.kwargs[0]["max_tokens"] <= 100


async def test_a_translation_nobody_waits_for_is_cancelled() -> None:
    llm = ScriptedLLM({"Yes.": "Ja."}, delay=0.5)
    tr = translate.Translator(llm, "de")
    alone = asyncio.ensure_future(tr.translate("Yes."))
    await asyncio.sleep(0.05)
    running = tr._running["Yes."]  # noqa: SLF001
    alone.cancel()
    await asyncio.sleep(0.01)
    assert running.cancelled()  # the options it was prepared for are gone: the model server is freed

    first = asyncio.ensure_future(tr.translate("Yes."))
    second = asyncio.ensure_future(tr.translate("Yes."))
    await asyncio.sleep(0.05)
    first.cancel()
    assert await second == "Ja."  # someone still waits: it goes on


async def test_translator_failure_is_none_and_not_kept() -> None:
    llm = ScriptedLLM({}, fail=True)
    tr = translate.Translator(llm, "de")
    assert await tr.translate("Yes.") is None
    assert tr.cached("Yes.") == (False, None)
    assert await tr.translate("Yes.") is None
    assert llm.asked == ["Yes.", "Yes."]  # a server that was down is asked again


async def test_a_failed_check_is_kept_as_none() -> None:
    tr = translate.Translator(ScriptedLLM({"Yes.": "Да."}), "de")
    assert await tr.translate("Yes.") is None
    assert tr.cached("Yes.") == (True, None)


def test_the_real_client_switches_the_adapter_off() -> None:
    llm = translate.build_llm(on_cfg())
    body = llm.payload("s", "u", grammar=None, temperature=0.0, seed=None, max_tokens=80, json_mode=False)
    assert body["lora"] == [{"id": 0, "scale": 0.0}]
    assert body["chat_template_kwargs"] == {"enable_thinking": False} and body["temperature"] == 0.0
    assert "grammar" not in body and llm.base_url == "http://127.0.0.1:8083/v1"


# ---------------------------------------------------------------- the speaker


def make_speaker(llm: Any, wait: float = 1.0) -> tuple[Any, FakeSpeaker, FakeSpeaker]:
    own, other = FakeSpeaker(), FakeSpeaker()
    sp = translate.TranslatingSpeaker(translate.Translator(llm, "de"), own, other, wait=wait)
    return sp, own, other


async def test_say_speaks_the_translation_with_the_other_voice() -> None:
    sp, own, other = make_speaker(ScriptedLLM({"Yes.": "Ja."}))
    said: list[tuple[str, str | None]] = []
    sp.on_said = lambda en, de: said.append((en, de))
    starts: list[float] = []
    length = await sp.say("Yes.", on_start=starts.append)
    assert other.said == ["Ja."] and own.said == []
    assert said == [("Yes.", "Ja.")] and starts == [length]


async def test_say_falls_back_to_the_english() -> None:
    slow = ScriptedLLM({"Yes.": "Ja."}, delay=1)
    for llm in (ScriptedLLM({}, fail=True), ScriptedLLM({"Yes.": "Да."}), slow):
        sp, own, other = make_speaker(llm, wait=0.1)
        said: list[tuple[str, str | None]] = []
        sp.on_said = lambda en, de, said=said: said.append((en, de))
        await sp.say("Yes.")
        assert own.said == ["Yes."] and other.said == []
        assert said == [("Yes.", None)]


async def test_a_broken_other_voice_speaks_the_english() -> None:
    sp, own, _ = make_speaker(ScriptedLLM({"Yes.": "Ja."}))

    class Broken:
        name = "broken"

        async def say(self, text: str, on_start: Any = None) -> float:
            raise RuntimeError("espeak-ng exited with 1")

    sp.other = Broken()
    said: list[tuple[str, str | None]] = []
    sp.on_said = lambda en, de: said.append((en, de))
    await sp.say("Yes.")
    assert own.said == ["Yes."] and said == [("Yes.", "Ja."), ("Yes.", None)]


async def test_prepare_translates_ahead_so_the_choice_needs_no_model() -> None:
    llm = ScriptedLLM({"Yes.": "Ja.", "No.": "Nein."})
    sp, own, other = make_speaker(llm)
    assert await sp.prepare(["Yes.", "No.", "Maybe."]) == 3
    assert other.prepared == ["Ja.", "Nein."] and own.prepared == ["Maybe."]  # no translation: English
    llm.fail = True
    await sp.say("No.")
    assert other.said == ["Nein."] and llm.asked == ["Yes.", "No.", "Maybe."]


# ---------------------------------------------------------------- through the hub


@pytest.fixture
async def hub_kit(web_dir: Path):
    from aiohttp.test_utils import TestClient, TestServer

    clients: list[TestClient] = []

    async def make(speaker: Any, *, on: bool) -> Any:
        app = create_app(
            on_cfg() if on else config.load(None),
            engine=FakeEngine(),
            listener=FakeListener(),
            speaker=speaker,
            glasses=FakeGlasses(),
            store=PhraseStore(":memory:"),
            token=TOKEN,
            render=plain_render,
            web_dir=web_dir,
        )
        if on:
            translate.attach(app[HUB], speaker, app[HUB].listener, "de")
        client = TestClient(TestServer(app))
        await client.start_server()
        clients.append(client)
        return client, app[HUB]

    yield make
    for c in clients:
        await c.close()


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    (tmp_path / "phone.html").write_text("<!doctype html><title>phone</title>")
    (tmp_path / "stage.html").write_text("<!doctype html><title>stage</title>")
    return tmp_path


async def test_off_the_hub_sends_no_translation(hub_kit) -> None:
    speaker = FakeSpeaker()
    client, h = await hub_kit(speaker, on=False)
    ws, _, first = await connect(type("K", (), {"client": client})())
    assert "translation" not in first
    await send(ws, {"type": "heard", "text": "Do you want milk?"})
    st = await until(ws, lambda s: s["buttons"] is not None)
    assert "translation" not in st
    await send(ws, {"type": "button", "index": 0})
    await until(ws, lambda s: any(t["who"] == "me" for t in s["history"]))
    assert speaker.said == ["Yes"]
    await ws.close()


async def test_on_options_are_translated_ahead_and_the_choice_speaks_german(hub_kit, monkeypatch) -> None:
    monkeypatch.setattr(hub, "PREPARE_DELAY", 0.0)
    llm = ScriptedLLM({"Yes": "Ja", "No": "Nein", "Yes.": "Ja.", "No.": "Nein."})
    sp, own, other = make_speaker(llm)
    client, h = await hub_kit(sp, on=True)
    ws, _, first = await connect(type("K", (), {"client": client})())
    assert first["translation"]["name"] == "German"
    await h.heard("Do you want milk?")
    state.set_heard_original(h.state, "Do you want milk?", "Willst du Milch?")
    st = await until(ws, lambda s: s["buttons"] is not None)
    for _ in range(50):  # the hub prepares the options in the background
        if "Nein" in other.prepared:
            break
        await asyncio.sleep(0.02)
    assert {"Ja", "Nein"} <= set(other.prepared)  # after the quick replies, prepared at start-up
    assert {"Yes", "No"} <= set(llm.asked)
    asked = len(llm.asked)
    await send(ws, {"type": "button", "index": 1})
    st = await until(ws, lambda s: s["translation"]["said"].get("No") == "Nein")
    assert other.said == ["Nein"] and own.said == []
    assert "No" not in llm.asked[asked:]  # the choice used the translation prepared ahead
    assert st["translation"]["heard"] == {"Do you want milk?": "Willst du Milch?"}
    assert [t["text"] for t in st["history"]] == ["Do you want milk?", "No"]  # English, as always
    await ws.close()


async def test_on_glasses_lines_stay_english(hub_kit) -> None:
    sp, _, _ = make_speaker(ScriptedLLM({}))
    _, h = await hub_kit(sp, on=True)
    await h.heard("Are you cold?")
    h.state.buttons = Buttons("yes_no", ["yes", "no"])
    state.set_heard_original(h.state, "Are you cold?", "Ist dir kalt?")
    lines = plain_render(h.state)
    assert any("Are you cold?" in line for line in lines)
    assert not any("kalt" in line for line in lines)


# ---------------------------------------------------------------- hearing


async def _whisper(answers: dict[str, str]):
    """A fake whisper-server: the answer depends on the `translate` field; records every form."""
    from aiohttp import web

    forms: list[dict] = []

    async def inference(request: web.Request) -> web.Response:
        form = await request.post()
        forms.append({k: v for k, v in form.items() if k != "file"})
        return web.json_response({"text": answers[str(form.get("translate", "none"))]})

    app = web.Application()
    app.router.add_post("/inference", inference)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001
    return runner, f"http://127.0.0.1:{port}", forms


def _utterance():
    s = Segmenter(min_seconds=0.5, max_seconds=12.0, silence_seconds=0.7)
    return s.feed(silence(1.0) + tone(1.0) + silence(1.5))[0]


async def test_listener_on_gives_english_then_the_own_words(tmp_path: Path) -> None:
    runner, url, forms = await _whisper({"true": " Are you cold?\n", "false": " Ist dir kalt?\n"})
    never = _script(tmp_path, "never.py", "raise SystemExit('the command must not run')")
    heard: list[str] = []
    own: list[tuple[str, str]] = []

    async def on_utterance(text: str, ended_at: float) -> None:
        heard.append(text)

    english, original = translate.listener_fields("de")
    listener = Listener(
        _cfg(["true"], [never, "{wav}"]), on_utterance, server=url, fields=english, original=original,
        on_original=lambda en, de: own.append((en, de)),
    )  # fmt: skip
    try:
        r = await listener.handle(_utterance(), 0.0)
        assert r.via == "server"
        assert heard == ["Are you cold?"] and own == [("Are you cold?", "Ist dir kalt?")]
        assert forms[0]["translate"] == "true" and forms[0]["language"] == "de"
        assert forms[1]["translate"] == "false" and forms[1]["language"] == "de"
    finally:
        await listener.stop()
        await runner.cleanup()


async def test_listener_off_sends_the_same_form_as_before(tmp_path: Path) -> None:
    runner, url, forms = await _whisper({"none": " Are you cold?\n"})
    heard: list[str] = []

    async def on_utterance(text: str, ended_at: float) -> None:
        heard.append(text)

    listener = Listener(_cfg(["true"], ["true", "{wav}"]), on_utterance, server=url)
    try:
        await listener.handle(_utterance(), 0.0)
        assert heard == ["Are you cold?"] and len(forms) == 1
        assert set(forms[0]) == {"temperature", "response_format"}
        assert listener.original is None
    finally:
        await listener.stop()
        await runner.cleanup()


# ---------------------------------------------------------------- the app's start-up


def args(**kw: Any) -> argparse.Namespace:
    base = {"fake_llm": True, "no_mic": True, "no_voice": True, "lan": False, "port": None, "store": None}
    return argparse.Namespace(**{**base, **kw})


def test_main_off_builds_nothing_extra() -> None:
    sp = hub.SilentSpeaker()
    assert main_module.build_translation(config.load(None), sp, True, True) == (sp, None)
    cfg = config.load(None)
    cfg.store.path = ":memory:"
    app, store, _, _ = main_module.make(cfg, args())
    h = app[HUB]
    assert h.state.translation is None and not isinstance(h.speaker, translate.TranslatingSpeaker)
    assert "translation" not in state.to_json(h.state)
    store.close()


def test_main_on_wraps_the_speaker_and_marks_the_state() -> None:
    cfg = on_cfg()
    cfg.store.path = ":memory:"
    app, store, _, _ = main_module.make(cfg, args())
    h = app[HUB]
    assert isinstance(h.speaker, translate.TranslatingSpeaker)
    assert isinstance(h.speaker.translator.llm, translate.FakeTranslationLLM)
    assert h.state.translation == translate.initial_state("de")
    assert h.speaker.on_said is not None
    store.close()


def test_main_on_listens_on_the_translating_recogniser() -> None:
    cfg = on_cfg()
    cfg.stt.capture = ["true"]
    cfg.stt.transcribe = ["true"]
    listener, name = main_module.build_listener(cfg, False, main_module._Forward())  # noqa: SLF001
    assert name is not None
    assert listener.server.url == "http://127.0.0.1:8086"
    assert listener.server.fields == {"language": "de", "translate": "true"}
    assert listener.original.fields == {"language": "de", "translate": "false"}


def test_voice_is_espeak_for_the_language_unless_phonon_is_installed(monkeypatch, tmp_path: Path) -> None:
    v = translate.make_voice(on_cfg())
    assert v.backend.name == "espeak" and v.cfg.voice == "de"
    monkeypatch.setattr(translate, "PHONON_DIR", tmp_path)
    assert translate.make_voice(on_cfg(voice="phonon")).backend.name == "espeak"  # not installed
    (tmp_path / "oneletter-phonon-de").write_text("#!/bin/sh\n")
    v = translate.make_voice(on_cfg(voice="phonon"))
    assert v.backend.name == "phonon-de" and "phonon-40m-de" in v.backend.label


# ---------------------------------------------------------------- the pages


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_page_helpers(tmp_path: Path) -> None:
    (tmp_path / "translate.mjs").write_text((WEB / "translate.js").read_text())
    (tmp_path / "t.mjs").write_text(
        """import { translationLabel, otherText } from "./translate.mjs";
const on = { translation: { lang: "de", name: "German", heard: { "Are you cold?": "Ist dir kalt?" },
  said: { "Yes.": "Ja.", "No.": null } } };
console.log(JSON.stringify([translationLabel(on), translationLabel({}),
  otherText(on, "other", "Are you cold?"), otherText(on, "me", "Yes."), otherText(on, "me", "No."),
  otherText({}, "me", "Yes.")]));
"""
    )
    done = subprocess.run([NODE, str(tmp_path / "t.mjs")], capture_output=True, text=True, timeout=30)  # noqa: S603
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["translation on: German", "", "Ist dir kalt?", "Ja.", None, None]


def test_pages_load_the_module() -> None:
    assert 'from "./translate.js"' in (WEB / "stage.js").read_text()
    assert "from './translate.js'" in (WEB / "phone.js").read_text()
