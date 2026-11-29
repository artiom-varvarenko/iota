"""Start the hub: `python -m oneletter [--config PATH] [--fake-llm] [--no-mic] [--no-voice] [--lan] ...`.

Each service is imported only when it is needed. When one is missing or fails to start, the hub logs one
line and uses a stand-in, so the pages always come up.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import shutil
import signal
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from . import APP_NAME, config, hub, net
from .config import Config
from .phrases import PhraseStore

log = logging.getLogger("oneletter")

HEALTH_EVERY = 10.0  # seconds between checks of the local model servers


class _Forward:
    """Lets services built before the hub call into it once it exists."""

    hub: hub.Hub | None = None

    def nav(self, direction: str) -> None:
        if self.hub is not None:
            self.hub.nav(direction)

    def pad(self, direction: str) -> None:
        # The remote's keys: a direct pick on the five-way answers, otherwise the same as nav.
        if self.hub is not None:
            self.hub.pad(direction)

    async def utterance(self, said: str, ended_at: float | None = None) -> None:
        # ended_at: time.monotonic() at the end of the utterance's audio, for timing.heard_ms.
        if self.hub is not None:
            await self.hub.heard(said, ended_at)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m oneletter", description=f"{APP_NAME}: the hub.")
    p.add_argument("--config", metavar="PATH", help="TOML file read over the built-in defaults")
    p.add_argument("--fake-llm", action="store_true", help="use the built-in fake model, no model server")
    p.add_argument("--no-mic", action="store_true", help="do not use the microphone")
    p.add_argument("--no-voice", action="store_true", help="do not speak (the text still appears)")
    p.add_argument("--lan", action="store_true", help="accept the phone on the local network (needs pairing)")
    p.add_argument("--port", type=int, help="port to listen on (overrides [hub] port)")
    p.add_argument("--new-pairing", action="store_true",
                   help="make a new pairing code (with --lan; otherwise the last one is reused, so a paired"
                        " phone keeps working; every phone must then scan the QR code again)")  # fmt: skip
    p.add_argument("--store", metavar="PATH",
                   help="phrase store file, or :memory: (overrides [store] path; with --fake-llm and no"
                        " path set, the store is kept in memory)")  # fmt: skip
    p.add_argument("--verbose", action="store_true", help="debug logging")
    return p.parse_args(argv)


def _attempt(what: str, build: Callable[[], Any], fallback: Callable[[], Any]) -> tuple[Any, bool]:
    """Build a service; on any failure log one line and return the stand-in. Second value: real or not."""
    try:
        return build(), True
    except Exception as exc:  # noqa: BLE001 - a missing piece must not stop the hub
        log.warning("%s: not available (%s: %s); using a stand-in", what, type(exc).__name__, exc)
        return fallback(), False


def _contract(path: str, what: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        log.warning("%s contract not readable at %s (%s)", what, path, exc)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("task_description"), str):
        log.warning("%s contract at %s has no task_description", what, path)
        return None
    return data


def choose_store(cfg: Config, args: argparse.Namespace) -> None:
    """--store wins. With --fake-llm and no store path set anywhere, keep the store in memory, so that the
    fake model's nonsense sentences never reach the user's real store (they would rank first later)."""
    if getattr(args, "store", None):
        cfg.store.path = config.expand_path(args.store)
    elif args.fake_llm and cfg.store.path == config.DEFAULT_STORE_PATH:
        cfg.store.path = ":memory:"
        log.info("--fake-llm: the phrase store is kept in memory for this run (--store PATH keeps a file)")


def build_store(cfg: Config) -> PhraseStore:
    try:
        return PhraseStore(cfg.store.path)
    except Exception as exc:  # noqa: BLE001
        log.warning("phrase store at %s not usable (%s); keeping phrases in memory only", cfg.store.path, exc)
        return PhraseStore(":memory:")


def build_models(cfg: Config, fake: bool) -> tuple[Any, Any, dict | None, dict | None]:
    """The sentence model, the answer-buttons model (None = built-in rules) and their contracts."""
    sentence_contract = _contract(cfg.sentence.contract, "sentence model")
    buttons_contract = _contract(cfg.buttons.contract, "answer buttons") if cfg.buttons.enabled else None
    if fake:
        from .llm import FakeLLM

        return FakeLLM(), None, sentence_contract or {"task_description": ""}, None
    from .llm import LlamaServer

    sentence = None
    if cfg.sentence.enabled and sentence_contract is not None:
        sentence = LlamaServer(cfg.sentence.base_url, cfg.sentence.model, timeout=cfg.sentence.timeout)
    elif cfg.sentence.enabled:
        log.warning("sentence model off: without its contract the prompt would be wrong")
    buttons = None
    if cfg.buttons.enabled and buttons_contract is not None:
        buttons = LlamaServer(cfg.buttons.base_url, cfg.buttons.model, timeout=cfg.buttons.timeout)
    return sentence, buttons, sentence_contract or {"task_description": ""}, buttons_contract


def build_fuller(cfg: Config, fake: bool) -> Any:
    """The writer of fuller yes and no answers for the answer tree, or None (the default: switched off)."""
    if not (cfg.tree.enabled and cfg.tree.fuller):
        return None
    from . import fuller

    if fake:
        return fuller.Writer(fuller.FakeWriterLLM(), cfg.tree.fuller_timeout)
    from .llm import LlamaServer

    base = LlamaServer(
        cfg.sentence.base_url, cfg.sentence.model, timeout=cfg.tree.fuller_timeout,
        name="untouched base model", extra=fuller.ADAPTER_OFF,
    )  # fmt: skip
    return fuller.Writer(base, cfg.tree.fuller_timeout)


def build_engine(cfg: Config, store: PhraseStore, fake: bool) -> tuple[Any, dict[str, Any]]:
    def real() -> tuple[Any, dict[str, Any]]:
        sentence, buttons, s_contract, b_contract = build_models(cfg, fake)
        from .engine import SuggestionEngine

        engine = SuggestionEngine(sentence, buttons, store, cfg, s_contract, b_contract)
        roles = {"sentence_model": sentence, "buttons_model": buttons}
        return engine, {k: m for k, m in roles.items() if m is not None}

    built, ok = _attempt("suggestion engine", real, lambda: (hub.PhraseOnlyEngine(store), {}))
    if not ok:
        log.warning("only the user's own sentences will be suggested")
    return built


def build_listener(cfg: Config, no_mic: bool, fwd: _Forward) -> tuple[Any, str | None]:
    if no_mic:
        return hub.NullListener(), None
    if not shutil.which(cfg.stt.capture[0]):
        log.warning("microphone: %s not found; listening is off", cfg.stt.capture[0])
        return hub.NullListener(), None
    if not (Path(cfg.stt.transcribe[0]).exists() or shutil.which(cfg.stt.transcribe[0])):
        log.warning("speech recognition: %s not found; listening is off", cfg.stt.transcribe[0])
        return hub.NullListener(), None

    def real() -> Any:
        from .stt import Listener

        if cfg.translate.other:
            # Live translation: the multilingual recogniser answers in English (docs/translation.md).
            from .stt import _is_local
            from .translate import listener_fields

            english, own = listener_fields(cfg.translate.other)
            url = cfg.translate.server.strip().rstrip("/")
            if not _is_local(url):
                log.warning("[translate] server %r is not on this laptop; not used", url)
                url = ""
            return Listener(cfg, fwd.utterance, server=url, fields=english, original=own)
        return Listener(cfg, fwd.utterance)

    listener, ok = _attempt("microphone", real, hub.NullListener)
    return listener, (getattr(listener, "name", "whisper") if ok else None)


def build_speaker(cfg: Config, no_voice: bool) -> tuple[Any, str | None]:
    if no_voice:
        return hub.SilentSpeaker(), None

    def real() -> Any:
        from .tts import Speaker

        return Speaker(cfg)

    speaker, ok = _attempt("voice", real, hub.SilentSpeaker)
    if not ok:
        return speaker, None
    name = getattr(speaker, "name", None) or f"{cfg.tts.backend} ({cfg.tts.voice})"
    return speaker, str(name)


def build_translation(cfg: Config, speaker: Any, no_voice: bool, fake: bool) -> tuple[Any, str | None]:
    """With `[translate] other` set: the speaker wrapped so it speaks the other language. Off: unchanged."""
    if not cfg.translate.other:
        return speaker, None

    def real() -> Any:
        from . import translate

        llm = translate.FakeTranslationLLM() if fake else translate.build_llm(cfg)
        translator = translate.Translator(llm, cfg.translate.other, timeout=cfg.translate.timeout)
        other = hub.SilentSpeaker() if no_voice else translate.make_voice(cfg)
        return translate.TranslatingSpeaker(translator, speaker, other, wait=cfg.translate.timeout)

    wrapped, ok = _attempt("translation", real, lambda: speaker)
    return wrapped, (wrapped.name if ok else None)


def build_glasses(cfg: Config) -> Any:
    def real() -> Any:
        from .glasses import make_glasses

        return make_glasses(cfg)  # the factory reads cfg.glasses and falls back to the simulator itself

    return _attempt("glasses", real, hub.NoGlasses)[0]


def build_remote(cfg: Config, fwd: _Forward) -> Any:
    if not cfg.remote.evdev_name:
        return None

    def real() -> Any:
        from .remote import make_remote

        return make_remote(cfg, fwd.pad)

    return _attempt("remote", real, lambda: None)[0]


def pairing_token(cfg: Config, args: argparse.Namespace, folder: Path | None = None) -> str:
    """In LAN mode the code kept in the user's state folder (a new one with --new-pairing), so a restart
    does not make the phone scan again. Without --lan only this laptop connects and the code is not kept."""
    if not cfg.hub.lan:
        return net.new_token()
    try:
        path = (folder or net.state_dir()) / net.TOKEN_FILE
    except (RuntimeError, KeyError) as exc:  # no home folder to keep it in
        log.warning("pairing code: no state folder (%s); a new code for this run only", exc)
        return net.new_token()
    fresh = bool(getattr(args, "new_pairing", False))
    token, reused = net.kept_token(path, fresh=fresh)
    if reused:
        log.info("pairing code: kept from the last run (%s); a paired phone needs no new scan", path)
    else:
        why = "asked for" if fresh else "none kept"
        log.info("pairing code: new (%s), kept in %s; phones must scan the QR code again", why, path)
    return token


def build_render() -> hub.Render:
    return hub.default_render()


async def _watch_models(app: web.Application, models: dict[str, Any]) -> None:
    """Keep services.* honest: a model counts as running only while its server answers."""
    h = app[hub.HUB]
    first = True
    while True:
        for key, model in models.items():
            try:
                ok = bool(await model.healthy())
            except Exception:  # noqa: BLE001
                ok = False
            name = getattr(model, "name", key) if ok else None
            if first and name is None:
                log.warning("%s: no server answering at %s yet", key, getattr(model, "base_url", "?"))
            if h.state.services.get(key) != name:
                if name is None:
                    log.warning("%s: server not answering", key)
                else:
                    log.info("%s: %s is answering", key, name)
                h.state.services[key] = name
                h.changed()
        first = False
        await asyncio.sleep(HEALTH_EVERY)


def make(cfg: Config, args: argparse.Namespace) -> tuple[web.Application, PhraseStore, str, str]:
    """Build every service and the app. Returns the app, the store and the two URLs to print."""
    fwd = _Forward()
    store = build_store(cfg)
    engine, models = build_engine(cfg, store, args.fake_llm)
    listener, stt_name = build_listener(cfg, args.no_mic, fwd)
    speaker, tts_name = build_speaker(cfg, args.no_voice)
    speaker, translated = build_translation(cfg, speaker, args.no_voice, args.fake_llm)
    if translated:
        tts_name = translated
    glasses = build_glasses(cfg)
    remote = build_remote(cfg, fwd)

    token = pairing_token(cfg, args)
    port = cfg.hub.port
    lan_ip = net.lan_address() if cfg.hub.lan else None
    if cfg.hub.lan and lan_ip is None:
        log.warning("no local network address found; the phone cannot reach this laptop yet")
    phone = net.phone_url(lan_ip, port, token) if lan_ip else f"http://127.0.0.1:{port}/"
    stage = f"http://127.0.0.1:{port}/stage"

    by_role = models
    urls = [cfg.sentence.base_url if cfg.sentence.enabled and not args.fake_llm else None]
    urls.append(cfg.buttons.base_url if cfg.buttons.enabled and not args.fake_llm else None)
    if translated:
        urls += [cfg.translate.base_url if not args.fake_llm else None, cfg.translate.server]
    services = {
        "sentence_model": None,
        "buttons_model": None if cfg.buttons.enabled else "rules",
        "stt": stt_name,
        "tts": tts_name,
        # From the config: every model endpoint is on this machine
        # (the speech and voice commands are not checked).
        "offline": net.all_local(urls),
    }
    if args.fake_llm:
        services["sentence_model"] = "fake"
    if isinstance(engine, hub.PhraseOnlyEngine):
        services["sentence_model"] = None
        services["buttons_model"] = None

    app = hub.create_app(
        cfg,
        engine=engine,
        listener=listener,
        speaker=speaker,
        glasses=glasses,
        remote=remote,
        store=store,
        token=token,
        services=services,
        render=build_render(),
        phone_url=phone,
        listen_on_start=cfg.stt.enabled and stt_name is not None,
        fuller=build_fuller(cfg, args.fake_llm),
    )
    fwd.hub = app[hub.HUB]
    if translated:
        from . import translate

        translate.attach(fwd.hub, speaker, listener, cfg.translate.other)

    watched = {k: m for k, m in by_role.items() if m is not None and not args.fake_llm}

    async def start_watch(app: web.Application) -> None:
        if watched:
            app[WATCH] = asyncio.ensure_future(_watch_models(app, watched))

    async def stop_watch(app: web.Application) -> None:
        task = app.get(WATCH)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for model in models.values():
            close = getattr(model, "close", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    await close()

    app.on_startup.append(start_watch)
    app.on_cleanup.append(stop_watch)
    if translated:

        async def stop_translation(app: web.Application) -> None:
            close = getattr(getattr(getattr(speaker, "translator", None), "llm", None), "close", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    await close()

        app.on_cleanup.append(stop_translation)
    return app, store, phone, stage


WATCH = web.AppKey("model_watch", asyncio.Task)


def startup_lines(port: int, phone: str, lan: bool) -> list[str]:
    """Every address a person needs, printed once the hub listens. `phone` carries the token in LAN mode."""
    local = f"http://127.0.0.1:{port}"
    lines = [f"{APP_NAME} is running."]
    if lan and not phone.startswith(local):
        lines += [
            f"  Pair the phone:  open {local}/stage?pair=1 on this laptop and scan its QR code",
            f"  Phone address:   {phone}",
            "                   (or type it on the phone; it holds the pairing token: keep it off the video)",
        ]
    else:
        lines += [
            f"  Phone page:      {local}/  (this laptop only; start with --lan to use a real phone)",
        ]
    lines += [
        f"  Stage:           {local}/stage  (the big screen; present and record from here)",
        f"  Stage demo:      {local}/stage?demo=1  (scripted, no models needed)",
        f"  QR code alone:   {local}/qr.svg",
        f"  Health check:    {local}/api/health",
    ]
    return lines


def announce(port: int, phone: str, lan: bool) -> None:
    """Print every address once the hub listens, and log the phone address (with the pairing code in LAN
    mode) with the time, so it can be found in the hub's log file after a restart."""
    for line in startup_lines(port, phone, lan):
        print(line, flush=True)  # noqa: T201 - the URLs are for the person starting it
    log.info("phone address: %s", phone)


async def serve(app: web.Application, host: str | None, port: int, phone: str, stage: str) -> None:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host=host, port=port)
    try:
        await site.start()
        announce(port, phone, lan=host is None)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        # SIGTERM (and SIGINT, which a background shell ignores) shut down cleanly, so the glasses are
        # blanked and their taps handed back by the cleanup below.
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, stop.set)
        await stop.wait()
    finally:
        await runner.cleanup()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        cfg = config.load(args.config)
    except (OSError, ValueError) as exc:
        log.error("config: %s", exc)
        return 2
    if args.lan:
        cfg.hub.lan = True
    if args.port is not None:
        cfg.hub.port = args.port
    choose_store(cfg, args)
    # LAN mode listens on every interface (host None); otherwise only where the config says, 127.0.0.1.
    host = None if cfg.hub.lan else cfg.hub.host
    app, store, phone, stage = make(cfg, args)
    try:
        asyncio.run(serve(app, host, cfg.hub.port, phone, stage))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        log.error("could not listen on port %s: %s", cfg.hub.port, exc)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
