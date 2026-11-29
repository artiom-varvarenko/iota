"""Shared pieces of the two evaluation scripts: test rows, groups, the engine as the app builds it, output.

The scripts ask `oneletter.engine.SuggestionEngine` for suggestions exactly as the hub does, with an empty
phrase store (no user history), so the numbers measure the model and the engine, not a warmed-up store.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import sys
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # the scripts run as `python eval/<name>.py`
    sys.path.insert(0, str(REPO_ROOT))

from oneletter import config, text  # noqa: E402

log = logging.getLogger("oneletter.eval")

RESULTS_DIR = Path(__file__).resolve().parent / "results"
DEFAULT_TEST = "models/initials-expand/test.jsonl"
DEFAULT_TIMEOUT = 20.0  # seconds; the app uses less, but a batch run queues requests on one server

GROUP_ORDER: dict[str, list[str]] = {
    "heard": ["other spoke first", "user starts"],
    "typed": ["letters only", "with whole words"],
    "length": ["2-4 words", "5-6 words", "7-9 words", "other length"],
}


@dataclass(frozen=True)
class Row:
    index: int
    heard: str | None  # None when the Heard line is "(nothing)"
    tokens: list[str]
    target: list[str]  # the reference sentence, normalised to words

    @property
    def sentence(self) -> str:
        return " ".join(self.target)


def parse_row(index: int, obj: dict[str, Any]) -> Row:
    """One JSON line in the training format: messages = [user "Heard: ...\\nTyped: ...", assistant]."""
    messages = obj.get("messages")
    if not isinstance(messages, list):
        raise ValueError(f"row {index}: no messages list")
    user = next((m.get("content") for m in messages if m.get("role") == "user"), None)
    answer = next((m.get("content") for m in messages if m.get("role") == "assistant"), None)
    if not isinstance(user, str) or not isinstance(answer, str):
        raise ValueError(f"row {index}: needs one user and one assistant message")
    heard: str | None = None
    tokens: list[str] | None = None
    for line in user.splitlines():
        if line.startswith("Heard:"):
            said = line[len("Heard:") :].strip()
            heard = None if said == text.NOTHING else said
        elif line.startswith("Typed:"):
            tokens = line[len("Typed:") :].split()
    if not tokens:
        raise ValueError(f"row {index}: no Typed line")
    target = text.normalise(answer)
    if not text.matches(tokens, target):
        raise ValueError(f"row {index}: the answer does not fit its Typed line")
    return Row(index=index, heard=heard, tokens=tokens, target=target)


def load_rows(path: str | Path, limit: int | None = None) -> list[Row]:
    rows: list[Row] = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if not line.strip():
                continue
            rows.append(parse_row(i, json.loads(line)))
            if limit is not None and len(rows) >= limit:
                break
    return rows


def groups(row: Row) -> dict[str, str]:
    n = len(row.target)
    if 2 <= n <= 4:
        length = "2-4 words"
    elif 5 <= n <= 6:
        length = "5-6 words"
    elif 7 <= n <= 9:
        length = "7-9 words"
    else:
        length = "other length"
    return {
        "heard": "user starts" if row.heard is None else "other spoke first",
        "typed": "letters only" if all(text.is_letter(t) for t in row.tokens) else "with whole words",
        "length": length,
    }


def by_group(rows: Sequence[Row], results: Sequence[Any], summarise: Callable[[list[Any]], dict]) -> dict:
    """{"overall": summary, "heard": {"other spoke first": summary, ...}, ...}; empty groups are left out."""
    out: dict[str, Any] = {"overall": summarise(list(results))}
    for key, names in GROUP_ORDER.items():
        out[key] = {}
        for name in names:
            members = [r for row, r in zip(rows, results, strict=True) if groups(row)[key] == name]
            if members:
                out[key][name] = summarise(members)
    return out


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default=None, help="TOML config (default: built-in defaults)")
    parser.add_argument("--base-url", default=None, help="model server, e.g. http://127.0.0.1:8081/v1")
    parser.add_argument("--contract", default=None, help="job_description.json of the sentence model")
    parser.add_argument("--test", default=DEFAULT_TEST, help="test set, JSON lines in the training format")
    parser.add_argument("--limit", type=int, default=None, help="use only the first N rows")
    parser.add_argument("--concurrency", type=int, default=2, help="rows evaluated at the same time")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per model request")
    parser.add_argument("--samples", type=int, default=None, help="sampled completions per suggest call")
    parser.add_argument("--fake", action="store_true", help="dry run against the fake model")
    parser.add_argument("--sampling", choices=("greedy+n", "n", "separate"), default=None,
                        help="how the samples are asked for (default: the engine's)")  # fmt: skip
    parser.add_argument("--fill", action="store_true",
                        help="let the engine fill empty slots with one more request (`early`)")  # fmt: skip
    parser.add_argument("--app-budget", action="store_true",
                        help="keep the app's own time limits (config timeout, 1.5 s per suggestion round,"
                             " 2 s for alternatives) instead of raising them to --timeout")  # fmt: skip
    parser.add_argument("--label", default=None, help="name for the result files (default: from the model)")
    parser.add_argument("-v", "--verbose", action="store_true")


def check_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Fail with a clear message before any model work when a file is missing."""
    if not repo_path(args.test).is_file():
        parser.error(f"test set not found: {args.test} (pass --test)")
    if args.contract and not repo_path(args.contract).is_file():
        parser.error(f"contract not found: {args.contract}")
    if args.concurrency < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--concurrency and --limit must be at least 1")


def repo_path(path: str) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else REPO_ROOT / p


def load_contract(path: str) -> dict:
    with open(repo_path(path), encoding="utf-8") as f:
        contract = json.load(f)
    if not isinstance(contract, dict) or not isinstance(contract.get("task_description"), str):
        raise ValueError(f"{path}: no task_description")
    return contract


def _construct(cls: type, values: dict[str, Any]) -> Any:
    """Build an LLM client with whichever of these keyword arguments its constructor takes."""
    params = inspect.signature(cls).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return cls(**values)
    return cls(**{k: v for k, v in values.items() if k in params})


async def server_model_id(base_url: str) -> str | None:
    """The model id the OpenAI-compatible server reports at GET {base_url}/models, or None."""
    import aiohttp

    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(base_url.rstrip("/") + "/models") as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        log.warning("model server at %s did not answer: %s", base_url, exc)
        return None
    items = data.get("data") if isinstance(data, dict) else None
    if isinstance(items, list) and items and isinstance(items[0], dict):
        model_id = items[0].get("id")
        return str(model_id) if model_id is not None else None
    return None


@dataclass
class Setup:
    engine: Any
    model: str  # which model answered, as far as we can tell
    settings: dict[str, Any]
    closers: list[Callable[[], Any]]

    async def close(self) -> None:
        for close in self.closers:
            result = close()
            if inspect.isawaitable(result):
                await result


async def build(args: argparse.Namespace) -> Setup:
    """The engine as the hub builds it: the config's sentence model, the contract's prompt, an empty store."""
    from oneletter import engine as engine_mod
    from oneletter import llm as llm_mod
    from oneletter.phrases import PhraseStore

    cfg = config.load(args.config)
    app_budget = bool(getattr(args, "app_budget", False))
    if args.base_url:
        cfg.sentence.base_url = args.base_url
    if not app_budget:
        cfg.sentence.timeout = args.timeout
    if args.samples is not None:
        cfg.sentence.samples = args.samples
    contract = load_contract(args.contract or cfg.sentence.contract)
    if args.fake:
        sentence = _construct(llm_mod.FakeLLM, {})
        model = "fake"
    else:
        sentence = _construct(
            llm_mod.LlamaServer,
            {"base_url": cfg.sentence.base_url, "model": cfg.sentence.model, "timeout": cfg.sentence.timeout},
        )
        model = await server_model_id(cfg.sentence.base_url) or f"unknown model at {cfg.sentence.base_url}"
    store = PhraseStore(":memory:")
    engine = engine_mod.SuggestionEngine(sentence, None, store, cfg, contract, None)
    if getattr(args, "sampling", None):
        engine.sampling = args.sampling
    # A batch run queues requests on one server, so the app's per-round limits would cut rows short; the
    # default raises them to --timeout. With --app-budget they stay as the app has them, so the numbers say
    # what a user sees within the app's time limits (run it with --concurrency 1).
    if hasattr(engine, "suggest_budget") and not app_budget:
        engine.suggest_budget = cfg.sentence.timeout
        engine.alt_budget = cfg.sentence.timeout
    closers: list[Callable[[], Any]] = [store.close]
    if hasattr(sentence, "close"):
        closers.insert(0, sentence.close)
    settings = {
        "base_url": None if args.fake else cfg.sentence.base_url,
        "samples": cfg.sentence.samples,
        "temperature": cfg.sentence.temperature,
        "timeout": cfg.sentence.timeout,
        "concurrency": args.concurrency,
        "sampling": getattr(engine, "sampling", None),
        "fill": bool(getattr(args, "fill", False)),
        "phrase_store": "empty",
        "app_budget": app_budget,
        "suggest_budget": getattr(engine, "suggest_budget", None),
        "alt_budget": getattr(engine, "alt_budget", None),
    }
    return Setup(engine=engine, model=model, settings=settings, closers=closers)


async def run_all(items: Iterable[Any], work: Callable[[Any], Awaitable[Any]], concurrency: int) -> list[Any]:
    """Run `work` on every item with at most `concurrency` at a time; results keep the input order."""
    gate = asyncio.Semaphore(max(1, concurrency))

    async def one(item: Any) -> Any:
        async with gate:
            return await work(item)

    return list(await asyncio.gather(*(one(i) for i in items)))


def pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def safe_label(raw: str) -> str:
    keep = "".join(c if c.isalnum() or c in "-_." else "-" for c in Path(raw).name)
    return keep.strip("-.") or "model"


def write_results(name: str, label: str, payload: dict, markdown: str, out_dir: Path = RESULTS_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{name}_{safe_label(label)}"
    (out_dir / f"{stem}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    (out_dir / f"{stem}.md").write_text(markdown, encoding="utf-8")
    return out_dir / stem


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M %Z")


def saved_run_at(md: Path) -> str | None:
    """The "Run at" line of a saved report, so that recomputing a summary keeps the time of the run."""
    if not md.is_file():
        return None
    for line in md.read_text(encoding="utf-8").splitlines():
        if line.startswith("- Run at: "):
            return line[len("- Run at: ") :].strip()
    return None


def write_saved(path: Path, payload: dict, markdown: str) -> Path:
    """Rewrite a saved result (.json and its .md) in place, after its summary was recomputed."""
    stem = harness_stem(repo_path(str(path)))
    stem.with_suffix(".json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown, encoding="utf-8")
    return stem


def harness_stem(path: Path) -> Path:
    return path.with_suffix("") if path.suffix == ".json" else path


def header(title: str, setup: Setup, test: str, n_rows: int, run_at: str | None = None) -> list[str]:
    return [
        f"# {title}",
        "",
        f"- Model: `{setup.model}`",
        f"- Test set: `{Path(test).name}`, {n_rows} rows",
        f"- Settings: {', '.join(f'{k} {v}' for k, v in setup.settings.items())}",
        f"- Run at: {run_at or now()}",
        "",
    ]


def table(columns: list[str], grouped: dict, cells: Callable[[dict], list[str]]) -> list[str]:
    """Markdown table: one line for overall, then one per group value."""
    lines = ["| Group | " + " | ".join(columns) + " |", "|---" * (len(columns) + 1) + "|"]
    lines.append("| **overall** | " + " | ".join(cells(grouped["overall"])) + " |")
    for key in GROUP_ORDER:
        for name, summary in grouped.get(key, {}).items():
            lines.append(f"| {name} | " + " | ".join(cells(summary)) + " |")
    return lines


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(levelname)s %(message)s")
