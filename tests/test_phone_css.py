"""The phone page's style sheet: answer buttons show what will be spoken, word chips are large enough to tap.

The static tests read phone.css. The layout tests draw the real style sheet in headless Chromium at two phone
sizes and measure it; they are skipped when no Chromium is installed.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "oneletter/web/phone.css"
BUTTONS_TEST = ROOT / "models/quick-replies/test.jsonl"
SENTENCES_TEST = ROOT / "models/initials-expand/test.jsonl"

PHONES = [(360, 740), (412, 823)]  # a small Android phone (short screen rules apply) and a common one


def css_text() -> str:
    return re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)


def rule(selector: str) -> str:
    """The declarations of the first top-level rule whose selector list is exactly `selector`."""
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_text()):
        if m.group(1).strip() == selector:
            return m.group(2)
    raise AssertionError(f"no rule for {selector!r} in phone.css")


# ---------------------------------------------------------------- static checks


def test_answer_labels_wrap_instead_of_ellipsis() -> None:
    body = rule(".answer-btn")
    assert "nowrap" not in body
    assert "ellipsis" not in body
    assert "line-clamp: 2" in body


def test_many_answers_wrap_instead_of_scrolling_sideways() -> None:
    body = rule(".answers-many")
    assert "flex-wrap: wrap" in body
    assert "overflow-x" not in body


def test_chips_have_a_minimum_width_and_a_48px_hit_area() -> None:
    body = rule(".chip")
    assert re.search(r"min-width:\s*40px", body)
    assert "position: relative" in body
    after = rule(".chip:not(.chip-alt):not(.chip-ghost)::after")
    assert "var(--tap)" in after and "var(--chip)" in after


# ---------------------------------------------------------------- layout in a real browser


def chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome"):
        path = shutil.which(name)
        if path:
            return path
    return None


needs_chromium = pytest.mark.skipif(chromium() is None, reason="no Chromium for the layout tests")


def choice_rows() -> list[list[str]]:
    rows = []
    for line in BUTTONS_TEST.read_text().splitlines():
        if not line.strip():
            continue
        answer = json.loads(json.loads(line)["messages"][-1]["content"])
        if answer["kind"] == "choice":
            rows.append(answer["options"])
    return rows


def sentences() -> list[str]:
    out = []
    for line in SENTENCES_TEST.read_text().splitlines():
        if line.strip():
            out.append(json.loads(line)["messages"][-1]["content"])
    return out


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{css}"></head>
<body><main class="app">
<section id="answer" class="answer"></section>
<section id="cards" class="cards"></section>
</main>
<script>
const DATA = {data};
const up = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const box = document.getElementById('answer');
const cards = document.getElementById('cards');
const out = {{ width: innerWidth, buttons: [], chips: [], cards: [] }};
for (const options of DATA.choices) {{
  const row = document.createElement('div');
  row.className = 'answers' + (options.length > 3 ? ' answers-many' : '');
  for (const o of options) {{
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'answer-btn'; b.textContent = up(o);
    row.appendChild(b);
  }}
  box.replaceChildren(row);
  for (const b of row.children) {{
    const r = b.getBoundingClientRect();
    out.buttons.push({{ label: b.textContent, n: options.length, left: r.left, right: r.right, h: r.height,
      clipped: b.scrollHeight > b.clientHeight + 1 || b.scrollWidth > b.clientWidth + 1 }});
  }}
}}
for (const s of DATA.sentences) {{
  const card = document.createElement('div'); card.className = 'card';
  const main = document.createElement('div'); main.className = 'card-main';
  const words = document.createElement('div'); words.className = 'words';
  for (const w of s.split(' ')) {{
    const c = document.createElement('button'); c.type = 'button'; c.className = 'chip'; c.textContent = w;
    words.appendChild(c);
  }}
  const say = document.createElement('button'); say.className = 'say'; say.textContent = 'Say';
  main.append(words, say); card.appendChild(main); cards.replaceChildren(card);
  const tops = new Set();
  for (const c of words.children) {{
    const r = c.getBoundingClientRect();
    const a = getComputedStyle(c, '::after');
    const hit = a.content === 'none' ? r.height : r.height - parseFloat(a.top) - parseFloat(a.bottom);
    tops.add(Math.round(r.top));
    out.chips.push({{ word: c.textContent, w: r.width, h: r.height, hit }});
  }}
  out.cards.push({{ sentence: s, rows: tops.size }});
}}
parent.document.getElementById('out').textContent = JSON.stringify(out);
</script></body></html>
"""

# Headless Chromium will not make a window narrower than 500 px, so the probe runs in a frame of the phone's
# size; a frame has its own viewport, so the media queries see the phone's width and height.
FRAME = """<!doctype html>
<html><head><meta charset="utf-8"></head><body style="margin:0">
<iframe width="{width}" height="{height}" style="border:0;display:block" srcdoc="{doc}"></iframe>
<pre id="out"></pre>
</body></html>
"""


def measure(tmp_path: Path, width: int, height: int, choices: list[list[str]], said: list[str]) -> dict:
    page = tmp_path / f"probe-{width}.html"
    data = json.dumps({"choices": choices, "sentences": said}).replace("</", "<\\/")
    doc = PAGE.format(css=CSS.as_uri(), data=data)
    page.write_text(FRAME.format(width=width, height=height, doc=html.escape(doc, quote=True)))
    dom = subprocess.run(  # noqa: S603
        [chromium(), "--headless", "--no-sandbox", "--disable-gpu", "--allow-file-access-from-files",
         f"--user-data-dir={tmp_path / 'profile'}", "--window-size=1000,1000", "--dump-dom", page.as_uri()],
        capture_output=True, text=True, timeout=90, check=True,
    ).stdout
    m = re.search(r'<pre id="out">(.*?)</pre>', dom, flags=re.S)
    assert m and m.group(1), "the probe page wrote no measurements"
    result = json.loads(html.unescape(m.group(1)))
    assert result["width"] == width
    return result


@needs_chromium
@pytest.mark.parametrize(("width", "height"), PHONES)
def test_every_answer_button_is_on_screen_and_readable(tmp_path: Path, width: int, height: int) -> None:
    named = [
        ["tuesday morning", "wednesday afternoon"],
        ["tea", "coffee", "juice", "water"],
        ["the early train on saturday", "the later one on sunday"],
        ["red", "green", "blue", "yellow", "white"],
    ]
    test_set = choice_rows()
    got = measure(tmp_path, width, height, named + test_set, [])
    buttons = got["buttons"]
    assert len(buttons) == sum(len(c) for c in named + test_set)
    off = [b for b in buttons if b["left"] < 0 or b["right"] > width + 0.5]
    short = [b["label"] for b in buttons if b["h"] < 48]
    assert not off, off[:5]
    assert not short, short[:10]
    # The examples from the defect report are read in full.
    first = buttons[: sum(len(c) for c in named)]
    assert not [b["label"] for b in first if b["clipped"]]
    # Two lines hold nearly every label of the test set; a very long one (over 30 letters, or three options
    # of 18 letters side by side) can still be cut after two lines.
    clipped = [b["label"] for b in buttons[len(first):] if b["clipped"]]
    assert len(clipped) <= 0.04 * (len(buttons) - len(first)), clipped


@needs_chromium
@pytest.mark.parametrize(("width", "height"), PHONES)
def test_word_chips_are_large_enough_and_sentences_fit(tmp_path: Path, width: int, height: int) -> None:
    said = sentences() + ["i would like a can of the please"]
    got = measure(tmp_path, width, height, [], said)
    narrow = sorted({c["word"] for c in got["chips"] if c["w"] < 40})
    low = sorted({c["word"] for c in got["chips"] if c["hit"] < 48})
    assert not narrow, narrow[:10]
    assert not low, low[:10]
    # Wider short words cost room: before the fix 3 of 198 test sentences took a third row of chips at 360 px
    # and 1 at 412 px; with it 9 and 1. Keep it at most one in twenty.
    too_long = [c["sentence"] for c in got["cards"] if c["rows"] > 2]
    assert len(too_long) <= 0.05 * len(said), too_long
