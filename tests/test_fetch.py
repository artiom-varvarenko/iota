"""models/runtime/fetch.sh, run against a fake curl: reruns, resumes, pinned revisions and checksums."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "models" / "runtime" / "fetch.sh"

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(
    not (BASH and shutil.which("tar") and shutil.which("sha256sum")), reason="needs bash, tar and sha256sum"
)

# Mimics curl for the flags fetch.sh uses. GitHub's generated source archives ignore byte ranges, so a
# resume of an existing file there fails with exit 33, as the real curl does. URLs that contain a part
# named in FAKE_NO_RANGE do the same.
FAKE_CURL = r"""
import json, os, sys
args = sys.argv[1:]
out = args[args.index("-o") + 1]
url = args[-1]
resume = "-C" in args
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"url": url, "out": out, "resume": resume}) + "\n")
name = url.rsplit("/", 1)[-1]
data = open(os.path.join(os.environ["FAKE_FILES"], name), "rb").read()
have = os.path.getsize(out) if os.path.exists(out) else 0
parts = [s for s in os.environ.get("FAKE_NO_RANGE", "").split(",") if s]
no_range = "/archive/refs/tags/" in url or any(s in url for s in parts)
if resume and have > 0:
    if no_range:
        sys.stderr.write("curl: (33) HTTP server does not seem to support byte ranges. Cannot resume.\n")
        sys.exit(33)
    with open(out, "ab") as f:
        f.write(data[have:])
    sys.exit(0)
with open(out, "wb") as f:
    f.write(data)
"""

CONFIGS = [
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "chat_template.jinja",
]
GGUFS = ["Qwen3.5-2B-Q8_0.gguf", "Qwen3.5-0.8B-Q8_0.gguf", "Qwen3.5-4B-Q6_K.gguf"]
TAG = "b1"
BIN = f"llama-{TAG}-bin-ubuntu-x64.tar.gz"
VULKAN = f"llama-{TAG}-bin-ubuntu-vulkan-x64.tar.gz"
SRC = f"llama-{TAG}-src.tar.gz"


def targz(member: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        body = f"content of {member}\n".encode()
        info = tarfile.TarInfo(member)
        info.size = len(body)
        tf.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def env(tmp_path: Path) -> dict:
    files = tmp_path / "files"
    files.mkdir()
    served = {
        BIN: targz("build/bin/llama-server"),
        VULKAN: targz(f"llama-{TAG}/llama-server"),
        f"{TAG}.tar.gz": targz(f"llama.cpp-{TAG}/README.md"),
    }
    for name in CONFIGS:
        served[name] = f'{{"file": "{name}"}}\n'.encode()
    for name in GGUFS:
        served[name] = (f"GGUF {name} ".encode()) * 5000
    for name, data in served.items():
        (files / name).write_bytes(data)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text(f"#!{sys.executable}\n{FAKE_CURL}")
    curl.chmod(0o755)
    return {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "FAKE_LOG": str(tmp_path / "curl.log"),
        "FAKE_FILES": str(files),
        "SKIP_ADAPTERS": "1",
        "LLAMA_TAG": TAG,
        "LLAMA_BIN_SHA256": sha(served[BIN]),
        "LLAMA_SRC_SHA256": sha(served[f"{TAG}.tar.gz"]),
        "LLAMA_VULKAN_SHA256": sha(served[VULKAN]),
        "QWEN_2B_GGUF_SHA256": sha(served[GGUFS[0]]),
        "QWEN_08B_GGUF_SHA256": sha(served[GGUFS[1]]),
        "QWEN_4B_GGUF_SHA256": sha(served[GGUFS[2]]),
        "_served": served,
        "_runtime": tmp_path / "runtime",
    }


def run(env: dict, **extra: str) -> subprocess.CompletedProcess:
    e = {k: v for k, v in env.items() if not k.startswith("_")}
    e.update(extra)
    cmd = [BASH, str(SCRIPT), str(env["_runtime"])]
    return subprocess.run(cmd, env=e, capture_output=True, text=True, timeout=60)  # noqa: S603


def calls(env: dict) -> list[dict]:
    log = Path(env["FAKE_LOG"])
    if not log.exists():
        return []
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    log.unlink()
    return rows


def test_fresh_run_fetches_everything_from_pinned_revisions(env: dict) -> None:
    r = run(env)
    assert r.returncode == 0, r.stderr
    rt = env["_runtime"]
    assert (rt / "dl/llama-bin/build/bin/llama-server").exists()
    assert (rt / f"dl/vulkan/llama-{TAG}/llama-server").exists()  # where serve_gpu.sh looks
    assert (rt / f"dl/llama-src/llama.cpp-{TAG}/README.md").exists()
    for name in GGUFS:
        assert (rt / "base" / name).read_bytes() == env["_served"][name]
    urls = [c["url"] for c in calls(env)]
    assert not [u for u in urls if "/resolve/main/" in u]
    hf = [u for u in urls if "huggingface.co" in u]
    assert len(hf) == 3 * len(CONFIGS) + len(GGUFS)
    revs = {u.split("/resolve/")[1].split("/")[0] for u in hf}
    assert all(len(rev) == 40 for rev in revs), revs


def test_second_run_resumes_the_gguf_and_keeps_the_source_archive(env: dict) -> None:
    assert run(env).returncode == 0
    calls(env)
    gguf = env["_runtime"] / "base" / GGUFS[0]
    gguf.write_bytes(env["_served"][GGUFS[0]][:1000])  # a network drop during the big download

    r = run(env)
    assert r.returncode == 0, r.stderr
    assert "retry" not in r.stderr
    assert gguf.read_bytes() == env["_served"][GGUFS[0]]
    log = calls(env)
    assert not [c for c in log if "/archive/refs/tags/" in c["url"]]  # complete archive is kept
    assert [c["resume"] for c in log if c["url"].endswith(GGUFS[0])] == [True]


def test_partial_source_archive_is_downloaded_whole(env: dict) -> None:
    assert run(env).returncode == 0
    calls(env)
    src = env["_runtime"] / "dl" / SRC
    src.write_bytes(env["_served"][f"{TAG}.tar.gz"][:50])

    r = run(env)
    assert r.returncode == 0, r.stderr
    assert src.read_bytes() == env["_served"][f"{TAG}.tar.gz"]
    assert not (env["_runtime"] / "dl" / f"{SRC}.part").exists()
    src_calls = [c for c in calls(env) if "/archive/refs/tags/" in c["url"]]
    assert len(src_calls) == 1 and not src_calls[0]["resume"]


def test_host_without_byte_ranges_restarts_the_file_instead_of_looping(env: dict) -> None:
    cfg = env["_runtime"] / "base" / "Qwen3.5-2B" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_bytes(b'{"fi')  # a partial file on a host that cannot resume
    r = run(env, FAKE_NO_RANGE="Qwen3.5-2B/resolve/")
    assert r.returncode == 0, r.stderr
    assert "cannot resume" in r.stderr and "retry" not in r.stderr
    assert cfg.read_bytes() == env["_served"]["config.json"]


def test_wrong_binary_archive_stops_before_extraction(env: dict) -> None:
    r = run(env, LLAMA_BIN_SHA256="0" * 64)
    assert r.returncode != 0
    assert "checksum mismatch" in r.stderr and BIN in r.stderr
    assert not list((env["_runtime"] / "dl" / "llama-bin").glob("**/llama-server"))
    assert not any("huggingface.co" in c["url"] for c in calls(env))


def test_wrong_gguf_fails(env: dict) -> None:
    r = run(env, QWEN_08B_GGUF_SHA256="0" * 64)
    assert r.returncode != 0
    assert "checksum mismatch" in r.stderr and GGUFS[1] in r.stderr
    assert "fetch done" not in r.stdout


def test_other_llama_tag_without_hashes_fails_before_downloading(env: dict) -> None:
    e = dict(env)
    del e["LLAMA_BIN_SHA256"], e["LLAMA_SRC_SHA256"]
    r = run(e)
    assert r.returncode != 0
    assert "LLAMA_BIN_SHA256" in r.stderr
    assert calls(env) == []


def test_wrong_vulkan_archive_stops_before_extraction(env: dict) -> None:
    r = run(env, LLAMA_VULKAN_SHA256="0" * 64)
    assert r.returncode != 0
    assert "checksum mismatch" in r.stderr and VULKAN in r.stderr
    assert not (env["_runtime"] / "dl" / "vulkan" / f"llama-{TAG}").exists()


def test_the_app_models_are_fetched_and_converted() -> None:
    """The two models the app serves (serve_gpu.sh 4b / buttons) are in both scripts, under the names
    serve_gpu.sh reads."""
    fetch = SCRIPT.read_text()
    convert = (SCRIPT.parent / "convert.sh").read_text()
    serve = (SCRIPT.parent / "serve_gpu.sh").read_text()
    for name, platform_id in (
        ("initials-expand-4b", "6c3bc265-bcce-4a2b-8a2d-05ba49f9de49"),
        ("quick-replies-0.8b", "fae7eb3c-3846-40b2-8643-3ab4e49533c5"),
    ):
        assert platform_id in fetch and f'"{name}:$' in fetch
        assert f'"{name}:Qwen3.5-' in convert
        assert f"name={name};" in serve
    assert "Qwen3.5-4B-Q6_K.gguf" in fetch and "QWEN_4B_GGUF_SHA256" in fetch


def test_default_tag_has_built_in_hashes() -> None:
    text = SCRIPT.read_text()
    assert 'LLAMA_TAG="${LLAMA_TAG:-b12842}"' in text
    assert "/resolve/main/" not in text
