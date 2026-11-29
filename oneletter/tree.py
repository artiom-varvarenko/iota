"""The answer tree: up to 21 answers within two presses of a five-key pad. Off unless `[tree] enabled`.

Level one holds five things on the pad (centre, left, right, up, down). A question's own answers (Yes / No,
the choices offered, the rules' options) keep the one-press positions they have without the tree; every
position left free opens a category instead of speaking. With nothing specific to answer (an open question,
nothing heard, or the last question already answered) level one is a phrase board: the centre holds the
most likely thing to say and the four directions are categories. Level two shows the five phrases of the
open category in the same layout; Back returns to level one, and so does anything said or newly heard.

A "how many" question gets a counter instead of fixed numbers: the centre shows the number, left and right
lower and raise it, and the centre says it ("Two, please.").

Everything here is pure except `load_phrases`, which the hub calls once at start-up. The reducer
(`state.py`) calls the `on_*` hooks and `press` / `back`; `state.buttons` always holds what is on screen,
so the pages, the glasses and the focus rules draw the tree like any other answers.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import state as st  # used at call time only (state imports this module)
from . import text

DEFAULT_FILE = Path(__file__).with_name("answer_tree.toml")
MAX_PHRASE = 40
CATEGORIES = 4
PER_CATEGORY = 5
# The order in which free positions take the categories: up and down first, so with two answers in the
# middle row the categories sit above and below them.
FREE = ("up", "down", "left", "right")
STEP_GUARD = 0.15  # seconds: a counter key that bounces must not step twice
COUNT_MAX = 20
NUMBERS = [
    "none", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
]  # fmt: skip
OFFER = {"like", "want", "take", "need", "fancy", "add", "put"}  # "How many would you like": "Two, please."
OPENS = " >"  # appended to a category's label: it opens, it does not speak


@dataclass
class Phrases:
    idle: str
    question: str
    yes: list[str]
    no: list[str]
    categories: list[tuple[str, list[str]]]


@dataclass
class Slot:
    kind: str  # "say" | "open" | "count" | "step"
    label: str
    say: str = ""  # "say": the spoken text
    title: str = ""  # "open": the category's name
    items: list[str] = field(default_factory=list)  # "open": its phrases
    step: int = 0  # "step": -1 or +1
    by_model: int = 0  # "open": how many of its phrases the untouched model wrote for this question


@dataclass
class Tree:
    phrases: Phrases
    level: dict[str, Slot] = field(default_factory=dict)  # level one by pad key; {} = not the tree's answers
    plain: st.Buttons | None = None  # more answers than five: shown as they are, the tree stays out
    kind: str = "phrases"  # the answers' kind on level one, "phrases" for the board
    open: str | None = None  # the pad key of the open category
    waiting: bool = False  # a question was heard and its answers are not in yet: show nothing
    count: int = 1
    count_min: int = 1
    please: bool = False
    changed_at: float = float("-inf")  # last level change, in the reducer's `now`
    stepped_at: float = float("-inf")


# ---------------------------------------------------------------- the phrase file


def _phrase(value: object, where: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= MAX_PHRASE or not value.isascii():
        raise ValueError(f"{where}: each phrase must be plain text of 1 to {MAX_PHRASE} characters")
    return " ".join(value.split())


def _phrase_list(value: object, where: str) -> list[str]:
    # Exactly five: the second level then always fills the pad, so it looks the same everywhere.
    if not isinstance(value, list) or len(value) != PER_CATEGORY:
        raise ValueError(f"{where}: give exactly {PER_CATEGORY} phrases")
    return [_phrase(v, where) for v in value]


def parse_phrases(data: dict) -> Phrases:
    """Check the phrase file's contents (see answer_tree.toml); ValueError with a short message if wrong."""
    board = data.get("board", {})
    if not isinstance(board, dict):
        raise ValueError("[board] must be a table")
    cats = data.get("category")
    if not isinstance(cats, list) or len(cats) != CATEGORIES:
        raise ValueError(f"give exactly {CATEGORIES} [[category]] tables")
    categories = []
    for i, c in enumerate(cats):
        if not isinstance(c, dict):
            raise ValueError("each [[category]] must be a table")
        name = _phrase(c.get("name"), f"category {i + 1} name")
        categories.append((name, _phrase_list(c.get("phrases"), f"category {i + 1}")))
    yes, no = data.get("yes", {}), data.get("no", {})
    if not isinstance(yes, dict) or not isinstance(no, dict):
        raise ValueError("[yes] and [no] must be tables")
    return Phrases(
        idle=_phrase(board.get("idle", "Okay"), "[board] idle"),
        question=_phrase(board.get("question", "Let me think"), "[board] question"),
        yes=_phrase_list(yes.get("phrases"), "[yes]"),
        no=_phrase_list(no.get("phrases"), "[no]"),
        categories=categories,
    )


def load_phrases(path: str | Path | None = None) -> Phrases:
    """Read the phrase file (the built-in one when `path` is empty)."""
    p = Path(path).expanduser() if path else DEFAULT_FILE
    with p.open("rb") as fh:
        return parse_phrases(tomllib.load(fh))


def new_tree(phrases: Phrases) -> Tree:
    t = Tree(phrases)
    _build(t, None, None, [])
    return t


# ---------------------------------------------------------------- building level one


def spoken_form(phrase: str) -> str:
    """A phrase as the voice says it: first letter upper case, a full stop when it has no closing mark."""
    s = " ".join(phrase.split())
    s = s[:1].upper() + s[1:]
    return s if s[-1:] in ".?!" else s + "."


def _norm(said: str) -> str:
    return " ".join(text.normalise(said))


def said_before(heard: str | None, history: list) -> str | None:
    """What the user said the last time the other person said the same words (this session's history),
    or None. The newest "other" turn is the one being answered, so it is left out."""
    if not heard:
        return None
    want = _norm(heard)
    turns = list(history)
    last_other = max((i for i, t in enumerate(turns) if t.who == "other"), default=-1)
    found = None
    for i in range(last_other - 1):
        if turns[i].who == "other" and turns[i + 1].who == "me" and _norm(turns[i].text) == want:
            found = turns[i + 1].text
    return found


def _how_many(buttons: st.Buttons, heard: str | None) -> bool:
    words = text.normalise(heard or "")
    joined = " ".join(words)
    return buttons.kind == st.SCALE and "how many" in joined and {"one", "two"} <= set(buttons.options)


def _category(name: str, items: list[str]) -> Slot:
    return Slot("open", name + OPENS, title=name, items=list(items))


def _build(t: Tree, buttons: st.Buttons | None, heard: str | None, history: list) -> None:
    t.open = None
    t.plain = None
    t.level = {}
    keys: dict[str, Slot] = {}
    if buttons is not None and buttons.kind != "open" and buttons.options:
        options = list(buttons.options)
        if len(options) > len(st.PAD):
            t.plain = buttons  # does not fit the pad: as without the tree
            return
        t.kind = buttons.kind
        if _how_many(buttons, heard):
            t.count_min = 0 if "none" in options else 1
            t.count = max(1, t.count_min)
            t.please = bool(set(text.normalise(heard or "")) & OFFER)
            keys["ok"] = Slot("count", "")
            keys["left"] = Slot("step", "-1", step=-1)
            keys["right"] = Slot("step", "+1", step=1)
        else:
            for key, option in zip(st.pad_slots(len(options)), options, strict=True):
                label = option[:1].upper() + option[1:]  # spoken exactly as state.reduce speaks a button
                keys[key] = Slot("say", label, say=label)
            if buttons.kind == "yes_no" and "up" not in keys and "left" not in keys:
                keys["up"] = _category("Yes", t.phrases.yes)
                keys["left"] = _category("No", t.phrases.no)
    else:
        t.kind = "phrases"
        centre = said_before(heard, history) or (t.phrases.question if heard else t.phrases.idle)
        keys["ok"] = Slot("say", centre, say=spoken_form(centre))
    cats = iter(t.phrases.categories)
    for key in FREE:
        if key not in keys:
            name, items = next(cats)
            keys[key] = _category(name, items)
    t.level = keys


# ---------------------------------------------------------------- what is on screen


def _count_say(t: Tree) -> str:
    word = NUMBERS[t.count] if 0 <= t.count < len(NUMBERS) else str(t.count)
    if t.count == 0:
        return "None, thank you." if t.please else "None."
    return word.capitalize() + (", please." if t.please else ".")


def slots(t: Tree) -> list[Slot]:
    """The slots on screen now, in the order of state.pad_slots(len(...)); [] when the tree is not shown."""
    if t.waiting or t.plain is not None or not t.level:
        return []
    if t.open is not None and t.open in t.level:
        return [Slot("say", p, say=spoken_form(p)) for p in t.level[t.open].items]
    out = []
    for key in st.PAD:
        s = t.level[key]
        if s.kind == "count":
            s = Slot("count", str(t.count), say=_count_say(t))
        out.append(s)
    return out


def view(t: Tree) -> st.Buttons | None:
    """What `state.buttons` holds while the tree is on."""
    if t.waiting:
        return None
    if t.plain is not None:
        return t.plain
    shown = slots(t)
    if not shown:
        return None
    return st.Buttons("phrases" if t.open else t.kind, [s.label for s in shown])


def to_json(t: Tree) -> dict:
    shown = slots(t)
    title = t.level[t.open].title if t.open in t.level else None
    by_model = t.level[t.open].by_model if t.open in t.level else 0
    return {
        "level": 2 if t.open else 1,
        "title": title,
        "by_model": by_model,
        "slots": [s.kind for s in shown],
        "counter": any(s.kind == "count" for s in shown),
    }


def spoken_texts(t: Tree) -> list[str]:
    """What one press could say now (for the voice to prepare ahead)."""
    return [s.say for s in slots(t) if s.kind in ("say", "count")]


def _show(state: st.State) -> None:
    t = state.tree
    if t is None:
        return
    if state.typed and t.kind == "phrases" and not t.waiting and t.plain is None:
        # Typing: the phrase board steps aside for the suggestions (a question's own answers stay, as
        # without the tree), and comes back at level one when the letters are gone.
        t.open = None
        state.buttons = None
        return
    state.buttons = view(t)


def on_typed(state: st.State) -> None:
    """The typed letters changed."""
    if state.tree is not None:
        _show(state)
        st.fix_focus(state)


# ---------------------------------------------------------------- hooks called by the reducer


def on_heard(state: st.State) -> None:
    """Something new was heard: level one again, and nothing on the pad until its answers are in."""
    t = state.tree
    if t is None:
        return
    t.open = None
    t.waiting = True
    t.level = {}
    t.plain = None
    t.changed_at = float("-inf")  # a new question: the guard of an earlier level change no longer applies
    _show(state)


def on_buttons(state: st.State, buttons: st.Buttons | None) -> None:
    """The answers for what was heard arrived (None: there are none, or they failed)."""
    t = state.tree
    if t is None:
        return
    t.waiting = False
    heard = state.heard.text if state.heard is not None else None
    _build(t, buttons, heard, state.history)
    _show(state)


def on_reset(state: st.State) -> None:
    """Something was said or what was heard was dropped: the phrase board, level one."""
    t = state.tree
    if t is None:
        return
    t.waiting = False
    _build(t, None, None, state.history)
    _show(state)


def wants_fuller(state: st.State) -> str | None:
    """The question whose fuller yes and no answers are worth asking for now (the tree shows "Yes >" and
    "No >" for it), or None."""
    t = state.tree
    if t is None or t.kind != "yes_no" or state.heard is None:
        return None
    if any(s.kind == "open" and s.title in ("Yes", "No") for s in t.level.values()):
        return state.heard.text
    return None


def set_fuller(state: st.State, heard: str, answers: dict[str, list[str]]) -> bool:
    """Put checked model answers into "Yes >" and "No >" for `heard`; False (no change) when something newer
    was heard, the tree moved on, or a category is open right now (it must not change under the user)."""
    if wants_fuller(state) != heard or state.tree is None or state.tree.open is not None:
        return False
    changed = False
    for slot in state.tree.level.values():
        found = answers.get(slot.title.lower()) if slot.kind == "open" else None
        if found and slot.title in ("Yes", "No"):
            # The model's answers first (its first in the centre), then the static ones: the pad stays full.
            own = list(found)[:PER_CATEGORY]
            seen = {a.lower().rstrip(".!?") for a in own}
            rest = [p for p in slot.items if p.lower().rstrip(".!?") not in seen]
            slot.items = (own + rest)[:PER_CATEGORY]
            slot.by_model = len(own)
            changed = True
    return changed


def press(state: st.State, index: int, now: float) -> list | None:
    """A tap, a nav OK or a pad key on answer `index`; None when the tree is not what is shown."""
    t = state.tree
    if t is None:
        return None
    shown = slots(t)
    if not shown:
        return None
    if not 0 <= index < len(shown):
        raise ValueError(f"no button {index}")
    if now - t.changed_at < st.PAD_GUARD:
        return []  # a held or bounced key must not open a category and say its centre in one go
    slot = shown[index]
    if slot.kind in ("say", "count"):
        state.stats.taps += 1
        return [("speak", slot.say, None)]
    if slot.kind == "step":
        if now - t.stepped_at < STEP_GUARD:
            return []
        t.stepped_at = now
        state.stats.taps += 1
        t.count = max(t.count_min, min(COUNT_MAX, t.count + slot.step))
        _show(state)
        return []
    # open: never speaks
    state.stats.taps += 1
    t.open = st.pad_slots(len(shown))[index]
    t.changed_at = now
    _show(state)
    state.focus = st.Focus("buttons", 0)
    return []


def back(state: st.State, now: float) -> bool:
    """Back on level two returns to level one (focus on the centre); False when there is nothing to close."""
    t = state.tree
    if t is None or t.open is None or t.waiting:
        return False
    t.open = None
    t.changed_at = now
    _show(state)
    state.focus = st.Focus("buttons", 0)
    return True
