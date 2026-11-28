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
    assert cfg.buttons.reasoning_effort == ""


def test_defaults_keep_rules_and_espeak() -> None:
    cfg = config.load(None)
    assert cfg.buttons.enabled is False
    assert cfg.buttons.reasoning_effort == ""
    assert cfg.tts.backend == "espeak"


def test_reasoning_effort_choice_is_checked() -> None:
    with pytest.raises(ValueError):
        config.from_dict({"buttons": {"reasoning_effort": "lots"}})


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
    assert make_glasses(cfg.glasses).channel == "47"
    assert make_glasses(config.load(None).glasses).__class__.__name__ == "SimGlasses"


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
