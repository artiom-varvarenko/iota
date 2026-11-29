"""The answer tree on the pages: the phone's renderPad and the stage's drawButtons, cut out of their sources
and run in node with a small stand-in DOM. What a tap sends, which answers are drawn as categories, Back on
the second level, and the note on answers written by the untouched model."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "oneletter" / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

DOM = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.text = t; } get textContent() { return this.text; } }
class Element extends Node {
  constructor(tag) {
    super(); this.tag = tag; this.children = []; this.className = ''; this.listeners = {}; this.attrs = {};
    this.dataset = {}; this.style = {}; this.type = '';
    const self = this;
    this.classList = {
      add(c) { self.className = (self.className + ' ' + c).trim(); },
      contains(c) { return self.className.split(/\s+/).includes(c); },
    };
  }
  appendChild(c) { this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.children.push(typeof c === 'string' ? new Text(c) : c)); }
  prepend(c) { this.children.unshift(c); }
  replaceChildren(...cs) { this.children = cs; }
  addEventListener(t, f) { this.listeners[t] = f; }
  setAttribute(k, v) { this.attrs[k] = v; }
  click() { this.listeners.click && this.listeners.click({ stopPropagation() {} }); }
  get textContent() { return this.children.map((c) => c.textContent).join(''); }
}
globalThis.Node = Node;
globalThis.document = { createElement: (t) => new Element(t), createTextNode: (t) => new Text(t) };
const sent = [];
const send = (a) => { sent.push(a); return true; };
const sendSpeaking = (a) => { sent.push({ ...a, speaking: true }); };
const describe = (node) => node.children.map((c) => ({
  cls: c.className || '', text: c.textContent, click: () => c.click(),
}));
"""


def cut(src: str, name: str) -> str:
    match = re.search(rf"^(?:export )?function {name}\(.*?^\}}\n", src, re.S | re.M)
    assert match, f"{name} not found"
    return match.group(0).removeprefix("export ")


def shared() -> str:
    src = (WEB / "shared.js").read_text()
    keep = [cut(src, "el"), cut(src, "padSlots"), cut(src, "fiveWay")]
    consts = re.search(r"^const NO_PROPS = .*?;\n", src, re.M | re.S).group(0)
    pad = re.search(r"^export const PAD = .*?;\n", src, re.M).group(0).replace("export ", "")
    return consts + pad + "\n".join(keep)


def run(script: str) -> dict:
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30, check=True)  # noqa: S603
    return json.loads(out.stdout)


def phone(buttons: dict, tree: dict | None, click: int | None = None) -> dict:
    src = (WEB / "phone.js").read_text()
    pad_key = re.search(r"^const PAD_KEY = .*?;\n", src, re.M).group(0)
    script = (
        DOM
        + shared()
        + pad_key
        + f"""
const upperFirst = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const arr = (x) => (Array.isArray(x) ? x : []);
const str = (x) => (typeof x === 'string' ? x : '');
{cut(src, "tidyTree")}
let state = {{ focus: {{ row: 'buttons', index: 0 }} }};
const focused = (row, index) => !!state.focus && state.focus.row === row && state.focus.index === index;
{cut(src, "renderPad")}
const node = renderPad({json.dumps(buttons)}, tidyTree({json.dumps(tree)}));
const items = describe(node);
const click = {json.dumps(click)};
if (click !== null) items[click].click();
const shown = items.map(({{ cls, text }}) => ({{ cls, text }}));
console.log(JSON.stringify({{ cls: node.className, items: shown, sent }}));
"""
    )
    return run(script)


def stage(st: dict, click: int | None = None) -> dict:
    src = (WEB / "stage.js").read_text()
    pad_key = re.search(r"^const PAD_KEY = .*?;\n", src, re.M).group(0)
    helpers = "".join(cut(src, n) for n in ("h", "tap", "replace", "upperFirst", "isFocused", "arr", "str"))
    script = (
        DOM
        + shared()
        + pad_key
        + helpers
        + f"""
const box = new Element('div');
const $ = (id) => box;
{cut(src, "drawButtons")}
drawButtons({json.dumps(st)});
const items = describe(box);
const click = {json.dumps(click)};
if (click !== null) items[click].click();
const shown = items.map(({{ cls, text }}) => ({{ cls, text }}));
console.log(JSON.stringify({{ cls: box.className, items: shown, sent }}));
"""
    )
    return run(script)


YES_NO = {
    "kind": "yes_no",
    "options": ["Yes", "No >", "No", "Yes >", "Answers >"],
    "pad": ["ok", "left", "right", "up", "down"],
}
LEVEL1 = {
    "level": 1,
    "title": None,
    "by_model": 0,
    "slots": ["say", "open", "say", "open", "open"],
    "counter": False,
}
LEVEL2_BUTTONS = {
    "kind": "phrases",
    "options": ["Yes, one spoon", "Yes, two", "Yes, please", "Yes, thank you", "Yes, a little"],
    "pad": ["ok", "left", "right", "up", "down"],
}
LEVEL2 = {"level": 2, "title": "Yes", "by_model": 2, "slots": ["say"] * 5, "counter": False}


def test_phone_marks_categories_and_a_category_tap_is_not_held_back() -> None:
    r = phone({**YES_NO}, LEVEL1, click=1)
    assert "tree" in r["cls"] and "has-up" in r["cls"] and "has-down" in r["cls"]
    assert ["tree-open" in i["cls"] for i in r["items"]] == [False, True, False, True, True]
    assert "answer-yes" in r["items"][0]["cls"] and "answer-no" in r["items"][2]["cls"]
    assert "answer-no" not in r["items"][1]["cls"]
    assert r["sent"] == [{"type": "button", "index": 1}]  # opens: plain send, no speak lock


def test_phone_answer_tap_goes_through_the_speak_lock() -> None:
    r = phone({**YES_NO}, LEVEL1, click=0)
    assert r["sent"] == [{"type": "button", "index": 0, "speaking": True}]


def test_phone_level_two_has_back_and_the_model_note() -> None:
    r = phone({**LEVEL2_BUTTONS}, LEVEL2, click=6)
    texts = [i["text"] for i in r["items"]]
    assert "level2" in r["cls"]
    assert texts[5].startswith("Yes:") and "2 of 5 written by the untouched model, not measured" in texts[5]
    assert "Back" in texts[6]
    assert r["sent"] == [{"type": "nav", "dir": "back"}]


def test_phone_without_tree_is_unchanged() -> None:
    r = phone({"kind": "choice", "options": ["tea", "coffee"], "pad": ["ok", "right"]}, None, click=1)
    assert r["cls"] == "pad"
    assert r["sent"] == [{"type": "button", "index": 1, "speaking": True}]


def test_stage_draws_the_tree_and_back() -> None:
    st = {"buttons": LEVEL2_BUTTONS, "tree": LEVEL2, "typed": [], "alternatives": None, "focus": None}
    r = stage(st, click=6)
    assert "tree" in r["cls"] and "has-up" in r["cls"] and "has-down" in r["cls"]
    texts = [i["text"] for i in r["items"]]
    assert "2 of 5 written for this question by the untouched model, not measured" in texts[5]
    assert r["sent"] == [{"type": "nav", "dir": "back"}]


def test_stage_category_is_marked() -> None:
    st = {"buttons": YES_NO, "tree": LEVEL1, "typed": [], "alternatives": None, "focus": None}
    r = stage(st)
    assert ["tree-open" in i["cls"] for i in r["items"][:5]] == [False, True, False, True, True]


def test_stage_without_tree_is_unchanged() -> None:
    st = {
        "buttons": {"kind": "choice", "options": ["tea", "coffee"], "pad": ["ok", "right"]},
        "typed": [],
        "alternatives": None,
        "focus": None,
    }
    r = stage(st)
    assert r["cls"] == "buttons pad"
    assert all("tree" not in i["cls"] for i in r["items"])
