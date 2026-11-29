"""Conversation state, the reducer, focus rules and statistics.

Everything here is pure: no I/O, no clock, no randomness. The hub owns the one State, feeds actions from the
pages through `reduce`, runs the effects it returns, and applies their results with the `set_*` helpers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import text, tree

QUICK: list[tuple[str, str, str]] = [
    ("yes", "Yes", "Yes."),
    ("no", "No", "No."),
    ("thanks", "Thanks", "Thank you."),
    ("hold", "One moment", "One moment, please."),
    ("sorry", "Not that", "Sorry, that is not what I meant."),
    ("again", "Say again", "Could you say that again, please?"),
]
QUICK_SPOKEN = {qid: spoken for qid, _label, spoken in QUICK}
# Quick replies that hold the turn rather than answer it: speaking them keeps what is being composed.
QUICK_KEEP = frozenset({"hold", "again"})

MAX_HISTORY = 40
MAX_TEXT = 300
BUTTON_KINDS = ("yes_no", "choice", "open")  # the tuned answer-buttons model's three kinds (its contract)
# Options the built-in rules add to an "open" question about an amount, a time or a feeling ("How many spoons
# of sugar?"): never written by the tuned model, so the pages can label them as rules.
SCALE = "scale"
ROWS = ("alternatives", "buttons", "suggestions", "quick")
DIRS = ("left", "right", "up", "down", "ok", "back")
ACTIONS = (
    "key", "word", "backspace", "clear", "choose", "button", "quick", "correct", "alt", "nav", "heard",
    "drop_heard", "listen", "speak",
)  # fmt: skip

Effect = tuple

# A direct pick from a five-button remote (the Flipper Zero's up, down, left, right and OK): its own action,
# so the glasses' temple taps stay `nav`. The answer options take the keys in this order: the first, most
# likely, in the centre (OK), then left, right, up, down. See `pad_slots`.
PAD = ("ok", "left", "right", "up", "down")
PAD_GUARD = 0.5  # seconds: a press this soon after a direct pick is a repeat or a bounce, and is ignored
ACTIONS = (*ACTIONS, "pad")


@dataclass
class Heard:
    text: str
    at: float


@dataclass
class Buttons:
    kind: str  # "yes_no" | "choice" | "open" from the model or the rules; "scale" from the rules only
    options: list[str]


@dataclass
class Suggestion:
    words: list[str]
    text: str  # text.display(words)
    source: str  # "phrase" | "model"


@dataclass
class Alternatives:
    suggestion: int
    word: int
    options: list[str]
    pending: bool


@dataclass
class Focus:
    row: str  # "buttons" | "suggestions" | "alternatives" | "quick"
    index: int


@dataclass
class Turn:
    who: str  # "other" | "me"
    text: str
    at: float


@dataclass
class Stats:
    keys: int = 0
    taps: int = 0
    chars_spoken: int = 0
    sentences: int = 0

    @property
    def saved(self) -> float | None:
        """Share of the spoken characters the user did not have to press; None until something was spoken."""
        if self.chars_spoken == 0:
            return None
        return 1 - (self.keys + self.taps) / self.chars_spoken


def _glasses_default() -> dict:
    return {"driver": "sim", "connected": False, "lines": [], "scene": []}


TIMING_KEYS = ("suggest_ms", "alternatives_ms", "buttons_ms", "speak_ms", "glasses_ms", "heard_ms")


def _timing_default() -> dict:
    return dict.fromkeys(TIMING_KEYS)


def _ms(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _locked_words(words: list[str]) -> list[str]:
    """Words shown in a suggestion as tokens for `typed`: whole words, one-letter ones locked (upper case)."""
    return [text.locked(w) for w in words]


def _services_default() -> dict:
    return {"sentence_model": None, "buttons_model": None, "stt": None, "tts": None, "offline": False}


@dataclass
class State:
    heard: Heard | None = None
    listening: bool = False
    buttons: Buttons | None = None
    typed: list[str] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    pending: bool = False  # suggestions are being computed
    alternatives: Alternatives | None = None
    focus: Focus | None = None
    speaking: str | None = None
    history: list[Turn] = field(default_factory=list)  # the last MAX_HISTORY turns
    stats: Stats = field(default_factory=Stats)
    version: int = 0  # +1 whenever typed or heard changes
    glasses: dict = field(default_factory=_glasses_default)
    services: dict = field(default_factory=_services_default)
    # Measured delays of the last round of each kind, in milliseconds (int or None); the hub writes them.
    timing: dict = field(default_factory=_timing_default)
    # Live translation (oneletter/translate.py), None when it is off. When on: {"lang": "de", "name":
    # "German", "heard": {English text: the other person's own words}, "said": {English text: what was
    # spoken}}. The English text is what every other field holds; these maps add the other language.
    translation: dict | None = None
    # The version at which `heard` last changed. Answer buttons belong to what was heard, so typing must not
    # make them stale; only a newer `heard` does. Not sent to the pages.
    heard_version: int = 0
    # When the last direct pick (`pad`) was made, in the reducer's `now`; guards against repeats. Not sent.
    pad_at: float = float("-inf")
    # The answer tree ([tree] enabled; oneletter/tree.py), or None: then everything is as without it.
    tree: tree.Tree | None = None


def new_state() -> State:
    return State()


def to_json(state: State) -> dict:
    """Plain JSON, the exact shape sent to the pages."""
    out = _to_json(state)
    if state.tree is not None:
        out["tree"] = tree.to_json(state.tree)  # only with the tree on, so the shape is unchanged without
    return out


def _to_json(state: State) -> dict:
    s = state
    return {
        "heard": None if s.heard is None else {"text": s.heard.text, "at": s.heard.at},
        "listening": s.listening,
        "buttons": None
        if s.buttons is None
        else {
            "kind": s.buttons.kind,
            "options": list(s.buttons.options),
            "pad": pad_slots(len(s.buttons.options)),
        },
        "typed": list(s.typed),
        "suggestions": [{"words": list(g.words), "text": g.text, "source": g.source} for g in s.suggestions],
        "pending": s.pending,
        "alternatives": None
        if s.alternatives is None
        else {
            "suggestion": s.alternatives.suggestion,
            "word": s.alternatives.word,
            "options": list(s.alternatives.options),
            "pending": s.alternatives.pending,
        },
        "focus": None if s.focus is None else {"row": s.focus.row, "index": s.focus.index},
        "speaking": s.speaking,
        "history": [{"who": t.who, "text": t.text, "at": t.at} for t in s.history],
        "stats": {
            "keys": s.stats.keys,
            "taps": s.stats.taps,
            "chars_spoken": s.stats.chars_spoken,
            "sentences": s.stats.sentences,
            "saved": s.stats.saved,
        },
        "version": s.version,
        "glasses": {
            "driver": s.glasses.get("driver"),
            "connected": bool(s.glasses.get("connected")),
            "lines": list(s.glasses.get("lines") or []),
            "scene": list(s.glasses.get("scene") or []),
        },
        "services": dict(s.services),
        "timing": {k: _ms(s.timing.get(k)) for k in TIMING_KEYS},
        **({} if s.translation is None else {"translation": _translation_json(s.translation)}),
    }


def _translation_json(t: dict) -> dict:
    return {
        "lang": t.get("lang"),
        "name": t.get("name"),
        "heard": dict(t.get("heard") or {}),
        "said": dict(t.get("said") or {}),
    }


# ---------------------------------------------------------------- validation


def _int(action: dict, key: str) -> int:
    value = action.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key} must be a whole number")
    return value


def _str(action: dict, key: str, lo: int, hi: int) -> str:
    value = action.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    value = value.strip()
    if not lo <= len(value) <= hi:
        raise ValueError(f"{key} must be {lo} to {hi} characters")
    return value


def _in_range(index: int, size: int, what: str) -> None:
    if not 0 <= index < size:
        raise ValueError(f"no {what} {index}")


# ---------------------------------------------------------------- focus


def rows(state: State) -> list[str]:
    """The rows that exist now, top to bottom."""
    if state.alternatives is not None:
        return ["alternatives"]
    out = []
    b = state.buttons
    if b is not None and b.kind != "open" and b.options:
        out.append("buttons")
    if state.suggestions:
        out.append("suggestions")
    out.append("quick")
    return out


def row_size(state: State, row: str) -> int:
    if row == "alternatives":
        return len(state.alternatives.options) if state.alternatives else 0
    if row == "buttons":
        return len(state.buttons.options) if state.buttons else 0
    if row == "suggestions":
        return len(state.suggestions)
    return len(QUICK)


def fix_focus(state: State) -> None:
    """Keep the focus on a row that exists and an index in range; drop it when its row is gone."""
    f = state.focus
    if f is None:
        return
    if f.row not in rows(state):
        state.focus = None
        return
    f.index = max(0, min(f.index, row_size(state, f.row) - 1))


def pad_slots(n: int) -> list[str]:
    """The pad key of each of `n` answer options (PAD order), or [] when they do not fit on five keys.

    One option sits in the centre. Two take the centre and the right, so they still read in order ("Yes No")
    and OK is the most likely answer, as with every other count. Three to five fill left, right, up, down."""
    if not 0 < n <= len(PAD):
        return []
    if n == 2:
        return ["ok", "right"]
    return list(PAD[:n])


def five_way(state: State) -> bool:
    """The answer options are on screen as a direction pad and a pad key picks one directly: they fit on the
    five keys, nothing is typed, no word is being corrected, and the focus is on them (not moved away to the
    quick replies)."""
    b = state.buttons
    if b is None or b.kind == "open" or not pad_slots(len(b.options)):
        return False
    if state.typed or state.alternatives is not None:
        return False
    return state.focus is None or state.focus.row == "buttons"


def _pad(state: State, direction: str, now: float) -> list[Effect]:
    """A key of a five-button remote. On the five-way answers it says the option in that position at once
    (it is the user's choice, so rule 3 holds); OK says the focused one, which is the centre unless taps moved
    the focus; an empty position does nothing. Anywhere else it is `nav`."""
    if now - state.pad_at < PAD_GUARD:
        return []  # the same press again: a key that repeats or bounces must not answer twice
    if not five_way(state):
        return _nav(state, direction, now)
    slots = pad_slots(len(state.buttons.options))  # type: ignore[union-attr]
    if direction not in slots:
        return []
    index = slots.index(direction)
    f = state.focus
    if direction == "ok" and f is not None and f.row == "buttons":
        # OK says what the outline shows: the centre, unless temple taps (nav) moved the focus to another box.
        index = f.index
    effects = reduce(state, {"type": "button", "index": index}, now)
    if state.tree is None or effects:
        state.focus = Focus("buttons", index)  # the pages show which one was said
        state.pad_at = now
    # The tree opened a category or stepped its counter: it set the focus, and its own guard holds.
    return effects


def _close_alternatives(state: State) -> None:
    alt = state.alternatives
    if alt is None:
        return
    state.alternatives = None
    if state.focus is not None and state.focus.row == "alternatives":
        state.focus = Focus("suggestions", alt.suggestion)
    fix_focus(state)


def _nav(state: State, direction: str, now: float = 0.0) -> list[Effect]:
    if direction == "back":
        if state.alternatives is not None:
            _close_alternatives(state)
            return []
        if state.typed:
            return _backspace(state)
        if tree.back(state, now):
            return []
        if state.focus is not None and state.focus.row == "buttons":
            # Nothing to undo: step off the answers to the quick replies ("One moment", "Say again"), which
            # a five-button remote could not reach otherwise; up comes back.
            state.focus = Focus("quick", 0)
        return []

    present = rows(state)
    f = state.focus
    if f is None or f.row not in present:
        # The first press only shows where the focus is; it never speaks.
        state.focus = Focus(present[0], 0)
        fix_focus(state)
        return []

    size = row_size(state, f.row)
    if direction in ("left", "right"):
        if size:
            step = -1 if direction == "left" else 1
            f.index = (f.index + step) % size
        return []
    if direction in ("up", "down"):
        at = present.index(f.row)
        at = max(0, at - 1) if direction == "up" else min(len(present) - 1, at + 1)
        state.focus = Focus(present[at], f.index)
        fix_focus(state)
        return []

    # ok: activate the focused item exactly as a tap would.
    if size == 0:
        return []
    if f.row == "alternatives":
        return reduce(state, {"type": "alt", "index": f.index}, 0.0)
    if f.row == "buttons":
        return reduce(state, {"type": "button", "index": f.index}, now)
    if f.row == "suggestions":
        return reduce(state, {"type": "choose", "index": f.index}, 0.0)
    return reduce(state, {"type": "quick", "id": QUICK[f.index][0]}, 0.0)


# ---------------------------------------------------------------- typing


def _typed_changed(state: State) -> None:
    state.version += 1
    _close_alternatives(state)
    tree.on_typed(state)  # the answer tree's phrase board steps aside while letters are typed


def _append(state: State, token: str) -> list[Effect]:
    if len(state.typed) >= text.MAX_TOKENS:
        return []
    state.typed.append(token)
    state.stats.keys += len(token)
    state.pending = True
    _typed_changed(state)
    return [("suggest",)]


def _backspace(state: State) -> list[Effect]:
    if not state.typed:
        return []
    state.typed.pop()
    _typed_changed(state)
    if state.typed:
        state.pending = True
        return [("suggest",)]
    state.suggestions = []
    state.pending = False
    fix_focus(state)
    return []


def _add_turn(state: State, who: str, said: str, now: float) -> None:
    state.history.append(Turn(who, said, now))
    del state.history[:-MAX_HISTORY]


def _drop_heard(state: State, action: dict) -> list[Effect]:
    """Forget what was heard (the microphone caught chatter or misheard): the line, its turn in the history
    and its answer buttons go; letters already typed are suggested again from the letters alone. Never
    speaks. `at`, when given, is the heard line's own `at` as the page saw it: a newer line is kept."""
    at = action.get("at")
    if at is not None and (isinstance(at, bool) or not isinstance(at, int | float)):
        raise ValueError("at must be a number")
    dropped = state.heard
    if dropped is None:
        return []  # nothing to drop: a second tap does nothing
    if at is not None and at != dropped.at:
        raise ValueError("something newer was heard; it was kept")
    state.heard = None
    state.buttons = None
    tree.on_reset(state)
    for i in range(len(state.history) - 1, -1, -1):
        t = state.history[i]
        if t.who == "other" and t.text == dropped.text and t.at == dropped.at:
            del state.history[i]
            break
    state.version += 1
    state.heard_version = state.version  # buttons still being made for the dropped line become stale
    _close_alternatives(state)
    fix_focus(state)
    if state.typed:
        state.pending = True
        return [("suggest",)]
    return []


# ---------------------------------------------------------------- the reducer


def reduce(state: State, action: dict, now: float) -> list[Effect]:
    """Validate the action (raise ValueError with a short message when it is malformed), change the state in
    place, and return the work the hub must do. Pure: no I/O, no clock, no randomness."""
    if not isinstance(action, dict):
        raise ValueError("an action must be an object")
    kind = action.get("type")
    if kind not in ACTIONS:
        raise ValueError("unknown action type")

    if kind == "key":
        letter = action.get("letter")
        if not isinstance(letter, str) or len(letter) != 1 or not letter.isascii() or not letter.isalpha():
            raise ValueError("letter must be one of a-z")
        return _append(state, letter.lower())

    if kind == "word":
        raw = _str(action, "text", 1, 100)
        token = text.clean_token(raw)
        if token is None:
            raise ValueError(f"word must be one word of 1 to {text.MAX_WORD} letters")
        # Typed in full, a one-letter word ("I", "a") is locked: upper case, never a first letter.
        token = text.locked(token)
        alt = state.alternatives
        if alt is not None and alt.suggestion < len(state.suggestions):
            # A word typed while correcting replaces the word being corrected, as `alt` does.
            words = state.suggestions[alt.suggestion].words
            state.typed = (_locked_words(words[: alt.word]) + [token] + state.typed[alt.word + 1 :])[
                : text.MAX_TOKENS
            ]
            state.stats.keys += len(token)
            state.pending = True
            state.alternatives = None
            state.focus = None  # set_suggestions focuses the re-formed list when it arrives
            state.version += 1
            return [("suggest",)]
        return _append(state, token)

    if kind == "backspace":
        return _backspace(state)

    if kind == "clear":
        state.typed = []
        state.suggestions = []
        state.pending = False
        _typed_changed(state)
        fix_focus(state)
        return []

    if kind == "choose":
        # The suggestions on show belong to older typing until the new ones arrive; never speak one of those.
        if state.pending:
            raise ValueError("suggestions are still being written")
        index = _int(action, "index")
        _in_range(index, len(state.suggestions), "suggestion")
        chosen = state.suggestions[index]
        if not text.matches(state.typed, chosen.words):
            raise ValueError("suggestions are being updated")
        state.stats.taps += 1
        return [("speak", chosen.text, list(chosen.words))]

    if kind == "button":
        index = _int(action, "index")
        options = state.buttons.options if state.buttons else []
        _in_range(index, len(options), "button")
        pressed = tree.press(state, index, now)
        if pressed is not None:
            return pressed  # the tree's answers: a category opens, the counter steps, an answer is said
        state.stats.taps += 1
        option = options[index]
        return [("speak", option[:1].upper() + option[1:], None)]

    if kind == "quick":
        qid = action.get("id")
        if not isinstance(qid, str) or qid not in QUICK_SPOKEN:
            raise ValueError("unknown quick reply")
        state.stats.taps += 1
        # The fourth element is `keep`: the hub passes it on to `spoken`.
        return [("speak", QUICK_SPOKEN[qid], None, qid in QUICK_KEEP)]

    if kind == "correct":
        s = _int(action, "suggestion")
        w = _int(action, "word")
        _in_range(s, len(state.suggestions), "suggestion")
        _in_range(w, len(state.suggestions[s].words), "word")
        state.alternatives = Alternatives(s, w, [], True)
        state.focus = Focus("alternatives", 0)
        state.stats.taps += 1
        return [("alternatives", s, w)]

    if kind == "alt":
        index = _int(action, "index")
        alt = state.alternatives
        if alt is None:
            raise ValueError("no word is being corrected")
        _in_range(index, len(alt.options), "alternative")
        words = state.suggestions[alt.suggestion].words
        chosen = _locked_words(list(words[: alt.word]) + [alt.options[index]])
        state.typed = (chosen + state.typed[alt.word + 1 :])[: text.MAX_TOKENS]
        state.stats.taps += 1
        state.pending = True
        state.alternatives = None
        state.focus = None  # not on the uncorrected sentence; set_suggestions focuses the re-formed list
        state.version += 1
        return [("suggest",)]

    if kind == "nav":
        direction = action.get("dir")
        if direction not in DIRS:
            raise ValueError("dir must be one of " + ", ".join(DIRS))
        return _nav(state, direction, now)

    if kind == "pad":
        direction = action.get("dir")
        if direction not in PAD:
            raise ValueError("dir must be one of " + ", ".join(PAD))
        return _pad(state, direction, now)

    if kind == "heard":
        said = _str(action, "text", 1, MAX_TEXT)
        state.heard = Heard(said, now)
        _add_turn(state, "other", said, now)
        state.buttons = None
        tree.on_heard(state)
        state.version += 1
        state.heard_version = state.version
        _close_alternatives(state)
        fix_focus(state)
        effects: list[Effect] = [("buttons", said)]
        if state.typed:
            state.pending = True
            effects.append(("suggest",))
        return effects

    if kind == "drop_heard":
        return _drop_heard(state, action)

    if kind == "listen":
        on = action.get("on")
        if not isinstance(on, bool):
            raise ValueError("on must be true or false")
        state.listening = on
        return [("listen", on)]

    # speak: free text typed in full
    said = _str(action, "text", 1, MAX_TEXT)
    state.stats.keys += len(said)
    return [("speak", said, None)]


# ---------------------------------------------------------------- results of asynchronous work


def set_suggestions(state: State, version: int, suggestions: list[Suggestion]) -> bool:
    """Apply suggestions computed for `version`; False (and no change) if the typing has moved on."""
    if version != state.version:
        return False
    state.suggestions = list(suggestions)
    state.pending = False
    # Indexes in open alternatives would point into the old list.
    state.alternatives = None
    if state.suggestions:
        state.focus = Focus("suggestions", 0)
    fix_focus(state)
    return True


def add_suggestions(state: State, version: int, more: list[Suggestion], k: int = 3) -> bool:
    """Add sentences below the ones already shown for `version` (the fill after an early list), up to `k`.

    What is shown keeps its place, and the focus and an open correction stay as they are, because the
    user may already be acting on them. False (and no change) if the typing has moved on."""
    if version != state.version:
        return False
    shown = {tuple(g.words) for g in state.suggestions}
    for g in more:
        if len(state.suggestions) >= k:
            break
        if tuple(g.words) not in shown:
            shown.add(tuple(g.words))
            state.suggestions.append(g)
    state.pending = False
    fix_focus(state)
    return True


def set_buttons(state: State, version: int, buttons: Buttons | None) -> bool:
    """Apply answer buttons computed at `version`; False if something newer was heard since."""
    if version < state.heard_version or version > state.version:
        return False
    state.buttons = buttons
    tree.on_buttons(state, buttons)  # with the tree on, state.buttons becomes its level one
    if state.buttons is not None and "buttons" in rows(state) and not state.typed:
        state.focus = Focus("buttons", 0)
    fix_focus(state)
    return True


def set_alternatives(state: State, version: int, options: list[str]) -> bool:
    """Fill the open alternatives; False if they were closed or the typing changed."""
    if version != state.version or state.alternatives is None:
        return False
    state.alternatives.options = list(options)
    state.alternatives.pending = False
    state.focus = Focus("alternatives", 0)
    fix_focus(state)
    return True


def spoken(  # noqa: ARG001
    state: State, text: str, words: list[str] | None, now: float, *, keep: bool = False
) -> None:
    """Called when the voice starts: add a Turn for "me", stats.chars_spoken += len(text),
    stats.sentences += 1, then empty typed, suggestions, alternatives and buttons, and reset focus.

    Also sets `speaking`; the hub calls `done_speaking` when the audio ends. Answer buttons still being
    computed for the question just answered become stale.

    With `keep` (a quick reply that holds the turn, see QUICK_KEEP) nothing being composed is touched:
    typed, suggestions, alternatives, buttons, pending, focus and the versions stay, so work still being
    computed can land."""
    _add_turn(state, "me", text, now)
    state.speaking = text
    state.stats.chars_spoken += len(text)
    state.stats.sentences += 1
    if keep:
        return
    state.typed = []
    state.suggestions = []
    state.alternatives = None
    state.buttons = None
    tree.on_reset(state)
    state.pending = False
    state.focus = None
    state.version += 1
    state.heard_version = state.version


def done_speaking(state: State) -> None:
    """Called when the voice has finished."""
    state.speaking = None


TRANSLATION_KEEP = MAX_HISTORY  # entries kept in each translation map


def _remember(table: dict, key: str, value: str | None) -> None:
    table.pop(key, None)
    table[key] = value
    while len(table) > TRANSLATION_KEEP:
        del table[next(iter(table))]


def set_heard_original(state: State, english: str, original: str) -> bool:
    """With translation on: the other person's own words for the English line `english`. False when off."""
    if state.translation is None or not english or not original:
        return False
    _remember(state.translation.setdefault("heard", {}), english, original)
    return True


def set_said(state: State, english: str, spoken: str | None) -> bool:
    """With translation on: what was spoken for the chosen English sentence (None: the translation failed,
    so the English was spoken). False when off."""
    if state.translation is None or not english:
        return False
    _remember(state.translation.setdefault("said", {}), english, spoken)
    return True
