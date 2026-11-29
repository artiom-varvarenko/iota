from __future__ import annotations

import pytest

from oneletter import config
from oneletter.llm import LlamaServer


def test_example_config_loads() -> None:
    cfg = config.load(str(config.REPO_ROOT / "config.example.toml"))
    assert cfg.tts.backend == "phonon"
    assert cfg.buttons.enabled is True
    # The tuned 0.8B answer-buttons model on llama.cpp (spec section 10), not Ollama's untouched 4B.
    assert cfg.buttons.base_url == "http://127.0.0.1:8082/v1"
    assert cfg.buttons.model == "quick-replies"
    assert cfg.sentence.base_url == "http://127.0.0.1:8083/v1"
    assert cfg.glasses.driver == "sim"
    assert cfg.glasses.channel == "" and cfg.glasses.force_panel is False and cfg.glasses.head is False


def test_defaults_are_this_laptops_servers_and_espeak() -> None:
    cfg = config.load(None)
    # Round 2, decision 6: the 4B sentence model on :8083, the 0.8B answer buttons on :8082, switched on.
    assert cfg.sentence.base_url == "http://127.0.0.1:8083/v1"
    assert cfg.buttons.base_url == "http://127.0.0.1:8082/v1"
    assert cfg.buttons.model == "quick-replies"
    assert cfg.buttons.enabled is True
    assert cfg.tts.backend == "espeak"


def test_stt_server_key_loads_and_reaches_the_listener(monkeypatch: pytest.MonkeyPatch) -> None:
    from oneletter import stt

    monkeypatch.delenv(stt.SERVER_ENV, raising=False)

    cfg = config.load(str(config.REPO_ROOT / "config.example.toml"))
    assert cfg.stt.server == "http://127.0.0.1:8085"
    off = config.from_dict({"stt": {"server": ""}})
    assert off.stt.server == ""
    assert stt.server_url(off.stt) == ""
    assert stt.server_url(cfg.stt) == "http://127.0.0.1:8085"


def test_no_ollama_settings_are_left() -> None:
    with pytest.raises(ValueError):
        config.from_dict({"buttons": {"reasoning_effort": "none"}})
    example = (config.REPO_ROOT / "config.example.toml").read_text(encoding="utf-8").lower()
    assert "ollama" not in example and "11434" not in example and "reasoning_effort" not in example


def test_llama_server_extra_fields_go_into_every_request() -> None:
    m = LlamaServer("http://127.0.0.1:1/v1", "x", extra={"reasoning_effort": "none"})
    body = m.payload("s", "u", grammar=None, temperature=0.0, seed=None, max_tokens=8, json_mode=True)
    assert body["reasoning_effort"] == "none"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    plain = LlamaServer("http://127.0.0.1:1/v1", "x").payload(
        "s", "u", grammar=None, temperature=0.0, seed=None, max_tokens=8, json_mode=False
    )
    assert "reasoning_effort" not in plain


def test_glasses_channel_reaches_the_g1_driver() -> None:
    pytest.importorskip("bleak")
    from oneletter.glasses import make_glasses

    cfg = config.from_dict({"glasses": {"driver": "g1", "channel": "47"}})
    assert cfg.glasses.channel == "47"
    # The factory takes the whole config (round-2 contract) and reads cfg.glasses.
    assert make_glasses(config.load(None)).__class__.__name__ == "SimGlasses"


def test_glassly_driver_and_its_keys_load() -> None:
    cfg = config.from_dict({"glasses": {"driver": "g1cfw", "force_panel": True, "head": True}})
    assert cfg.glasses.driver == "g1cfw"
    assert cfg.glasses.force_panel is True
    assert cfg.glasses.head is True
    defaults = config.load(None).glasses
    assert defaults.force_panel is False and defaults.head is False
    with pytest.raises(ValueError):
        config.from_dict({"glasses": {"driver": "g2"}})
    with pytest.raises(ValueError):
        config.from_dict({"glasses": {"head": "yes"}})


def test_answer_tree_is_off_by_default_and_can_be_switched_on() -> None:
    cfg = config.load(None)
    assert cfg.tree.enabled is False and cfg.tree.fuller is False and cfg.tree.phrases == ""
    cfg = config.from_dict({"tree": {"enabled": True, "fuller": True, "fuller_timeout": 2}})
    assert cfg.tree.enabled and cfg.tree.fuller and cfg.tree.fuller_timeout == 2.0
    with pytest.raises(ValueError):
        config.from_dict({"tree": {"enabled": "yes"}})


def test_fuller_writer_is_built_only_when_asked() -> None:
    from oneletter import __main__ as main
    from oneletter import fuller

    assert main.build_fuller(config.load(None), fake=True) is None
    cfg = config.from_dict({"tree": {"enabled": True, "fuller": True}})
    assert isinstance(main.build_fuller(cfg, fake=True).llm, fuller.FakeWriterLLM)
    real = main.build_fuller(cfg, fake=False).llm
    assert isinstance(real, LlamaServer) and real.extra == fuller.ADAPTER_OFF
    assert real.base_url == cfg.sentence.base_url.rstrip("/")  # the sentence server, adapter off
