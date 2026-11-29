"""The draw list for the Glassly firmware: what the wearer sees, laid out on the 640 x 200 canvas.

`render_scene(state)` is pure and never raises. Items, drawn in order:
- {"t": "text", "x", "y", "w", "h", "text", "lines"}: left-aligned text, 20 px face, 27 px line pitch;
- {"t": "rect", "x", "y", "w", "h", "r", "stroke"}: a rounded outline;
- {"t": "fill", "x", "y", "w", "h", "level"}: a filled box, grey 0 to 15.
x and w are always even. Text widths are estimated at CHAR_W pixels per character (the face is proportional,
so the estimate errs on the wide side).
"""

from __future__ import annotations

import logging

from ..state import QUICK, State, five_way, pad_slots

log = logging.getLogger(__name__)

W, H = 640, 200
PITCH = 27  # line pitch of the 20 px face
CELL = 26
CHAR_W = 11
MARGIN = 8
TEXT_X = 16  # text start, leaving room for the "heard" bar
BOX_H = 36  # an answer box: text cell plus room for a thick outline
BOX_PAD = 12  # text inset inside a box
GAP = 10
ROW_H = 32  # one suggestion row with its outline
THICK, THIN = 3, 1
RADIUS = 8
BOTTOM_Y = H - CELL - 2  # the spoken sentence
# The five-way answers: a plus of boxes on a grid of three equal columns, the centre one emphasised.
PAD_COL_W = 204  # (640 - 2 * MARGIN - 2 * PAD_GAP) / 3, so 17 characters fit at the CHAR_W estimate
PAD_GAP = 6
PAD_INSET = 8  # text inset inside a five-way box
PAD_MIN_H = 28  # a box is squeezed down to this when the plus does not fit at BOX_H


def _even(v: float) -> int:
    v = int(v)
    return v - v % 2


def _even_up(v: float) -> int:
    v = int(v)
    return v + v % 2


def _fit(s: str, chars: int) -> str:
    """Cut to `chars` characters, ending with '...' when cut."""
    s = " ".join(str(s).split())
    if len(s) <= chars:
        return s
    if chars <= 3:
        return s[: max(chars, 0)]
    cut = s[: chars - 3].rstrip()
    space = cut.rfind(" ")
    if space > chars // 2:
        cut = cut[:space]
    return cut + "..."


def _wrap(s: str, chars: int, max_lines: int) -> list[str]:
    """Word-wrap into at most `max_lines` lines; the last line ends with '...' when text was left over."""
    words = " ".join(str(s).split()).split(" ")
    lines: list[str] = []
    cur = ""
    for i, word in enumerate(words):
        word = word if len(word) <= chars else word[:chars]
        cand = f"{cur} {word}" if cur else word
        if len(cand) <= chars:
            cur = cand
            continue
        lines.append(cur)
        cur = word
        if len(lines) == max_lines:
            rest = " ".join([lines[-1], *words[i:]])
            lines[-1] = _fit(rest, chars) if len(rest) > chars else rest
            return lines
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def _text(x: int, y: int, w: int, s: str, lines: int = 1) -> dict:
    x = _even(x)
    w = _even(min(w, W - x))
    return {"t": "text", "x": x, "y": y, "w": w, "h": lines * PITCH, "text": s, "lines": lines}


def _rect(x: int, y: int, w: int, h: int, stroke: int, r: int = RADIUS) -> dict:
    return {"t": "rect", "x": _even(x), "y": y, "w": _even(w), "h": h, "r": r, "stroke": stroke}


def _fill(x: int, y: int, w: int, h: int, level: int) -> dict:
    return {"t": "fill", "x": _even(x), "y": y, "w": _even(w), "h": h, "level": level}


def _label(option: object) -> str:
    s = " ".join(str(option).split())
    return s[:1].upper() + s[1:]


def _focus_index(state: State, row: str) -> int | None:
    f = state.focus
    if f is None or f.row != row:
        return None
    return f.index


# ---------------------------------------------------------------- pieces


def _heard(state: State) -> tuple[list[dict], int]:
    """What was heard, at most two lines at the top; returns the items and the first free row."""
    heard = state.heard
    said = (heard.text if heard is not None else "") or ""
    if not said.strip():
        return [], 4
    lines = _wrap(said, (W - TEXT_X - MARGIN) // CHAR_W, 2)
    n = max(1, len(lines))
    items = [_fill(0, 3, 4, n * PITCH - 4, 8), _text(TEXT_X, 2, W - TEXT_X - MARGIN, "\n".join(lines), n)]
    return items, 2 + n * PITCH + 6


def _boxes(labels: list[str], focus: int | None, top: int, bottom: int) -> list[dict]:
    """Labels as boxes, one row (two when there are more than three or they do not fit); thick outline on
    the focused one."""
    if not labels:
        return []
    usable = W - 2 * MARGIN
    widths = [len(s) * CHAR_W + 2 * BOX_PAD for s in labels]
    one_row = len(labels) <= 3 and sum(widths) + GAP * (len(labels) - 1) <= usable
    rows = [labels] if one_row else [labels[: (len(labels) + 1) // 2], labels[(len(labels) + 1) // 2 :]]
    if len(rows) == 2 and top + 2 * BOX_H + GAP > bottom:
        rows = [labels]  # no room for two rows: squeeze into one
    items: list[dict] = []
    start = 0
    for r, row in enumerate(rows):
        y = top + r * (BOX_H + GAP // 2)
        want = [len(s) * CHAR_W + 2 * BOX_PAD for s in row]
        total = sum(want) + GAP * (len(row) - 1)
        if total > usable:  # equal shares, labels cut to fit
            share = _even((usable - GAP * (len(row) - 1)) / len(row))
            want = [share] * len(row)
        x = MARGIN
        for i, label in enumerate(row):
            bw = max(_even_up(want[i]), 2 * BOX_PAD + 2 * CHAR_W)
            chars = max(1, (bw - 2 * BOX_PAD) // CHAR_W)
            focused = focus == start + i
            items.append(_rect(x, y, bw, BOX_H, THICK if focused else THIN))
            items.append(_text(x + BOX_PAD, y + 5, bw - 2 * BOX_PAD + CHAR_W, _fit(label, chars)))
            x += bw + GAP
        start += len(row)
    return items


def _pad_boxes(labels: list[str], focus: int | None, top: int, bottom: int) -> list[dict]:
    """Up to five answers laid out like the keys of a direction pad (state.pad_slots): the first in the
    centre with a double outline, the next left, right, up and down. A thick outline marks the focus."""
    slots = pad_slots(len(labels))
    col = {"left": 0, "ok": 1, "right": 2, "up": 1, "down": 1}
    rows = [r for r in ("up", "mid", "down") if r == "mid" or r in slots]
    room = max(0, bottom - top)
    box_h = max(PAD_MIN_H, min(BOX_H, (room - PAD_GAP * (len(rows) - 1)) // len(rows)))
    row_y = {r: top + i * (box_h + PAD_GAP) for i, r in enumerate(rows)}
    chars = (PAD_COL_W - 2 * PAD_INSET) // CHAR_W
    items: list[dict] = []
    for i, (label, slot) in enumerate(zip(labels, slots, strict=False)):
        x = MARGIN + col[slot] * (PAD_COL_W + PAD_GAP)
        y = row_y[slot if slot in ("up", "down") else "mid"]
        shown = _fit(label, chars)
        roomy = box_h >= BOX_H - 2
        stroke = THICK if focus == i else (2 if slot == "ok" and not roomy else THIN)
        items.append(_rect(x, y, PAD_COL_W, box_h, stroke))
        if slot == "ok" and roomy:  # squeezed, the inner outline would cross the text: a firmer one instead
            items.append(_rect(x + 4, y + 4, PAD_COL_W - 8, box_h - 8, THIN, RADIUS - 3))
        # Centred by the (wide) estimate; never closer to the edge than the inset.
        tx = max(x + PAD_INSET, x + (PAD_COL_W - len(shown) * CHAR_W) // 2)
        tw = x + PAD_COL_W - 4 - _even(tx)  # up to just inside the outline, for the proportional face
        items.append(_text(tx, y + (box_h - CELL) // 2, tw, shown))
    return items


def _tree_labels(state: State, labels: list[str]) -> list[str]:
    """Inside "Yes >" or "No >" the title already says yes or no, so the boxes leave out the leading "Yes, "
    and "No, " to fit the 17 characters of a box ("Yes, two spoons" shows "Two spoons")."""
    t = getattr(state, "tree", None)
    if t is None or t.open is None or t.open not in t.level or t.level[t.open].title not in ("Yes", "No"):
        return labels
    out = []
    for label in labels:
        head, _, rest = label.partition(" ")
        rest = rest.strip()
        short = head.rstrip(",.!").lower() in ("yes", "no") and head[-1:] in ",.!" and rest
        out.append(rest[:1].upper() + rest[1:] if short else label)
    return out


def _tree_title(state: State, top: int, bottom: int) -> list[dict]:
    """On the answer tree's second level: the open category's name in the empty corner above left, and how
    to go back in the one below left (oneletter/tree.py). Nothing on level one or without the tree."""
    t = getattr(state, "tree", None)
    if t is None or t.open is None or t.open not in t.level or t.waiting:
        return []
    chars = (PAD_COL_W - 2 * PAD_INSET) // CHAR_W
    slots = pad_slots(len(state.buttons.options)) if state.buttons else []
    rows = [r for r in ("up", "mid", "down") if r == "mid" or r in slots]
    room = max(0, bottom - top)
    box_h = max(PAD_MIN_H, min(BOX_H, (room - PAD_GAP * (len(rows) - 1)) // len(rows)))
    items: list[dict] = []
    x, w = MARGIN + PAD_INSET, PAD_COL_W - PAD_INSET
    if "up" in rows:  # the corner above left is free only when the plus has an upper row
        items.append(_text(x, top + (box_h - CELL) // 2, w, _fit(t.level[t.open].title + ":", chars)))
    if "down" in rows:
        items.append(_text(x, top + 2 * (box_h + PAD_GAP) + (box_h - CELL) // 2, w, "< back"))
    return items


def _suggestions(state: State, top: int, bottom: int) -> list[dict]:
    focus = _focus_index(state, "suggestions")
    room = max(1, (bottom - top) // ROW_H)
    chars = (W - 2 * MARGIN - 2 * BOX_PAD) // CHAR_W
    items: list[dict] = []
    for i, sug in enumerate(state.suggestions[: min(3, room)]):
        y = top + i * ROW_H
        if focus == i:
            items.append(_rect(MARGIN, y, W - 2 * MARGIN, ROW_H - 2, 2, 6))
        items.append(_text(MARGIN + BOX_PAD, y + 2, W - 2 * MARGIN - BOX_PAD, _fit(sug.text, chars)))
    return items


def _alternatives(state: State, top: int, bottom: int) -> list[dict]:
    alt = state.alternatives
    chars = (W - TEXT_X - MARGIN) // CHAR_W
    items: list[dict] = []
    words: list[str] = []
    if alt is not None and 0 <= alt.suggestion < len(state.suggestions):
        words = list(state.suggestions[alt.suggestion].words)
    if alt is not None and 0 <= alt.word < len(words):
        shown = words[: alt.word] + [f"[{words[alt.word]}]"] + words[alt.word + 1 :]
        items.append(_text(TEXT_X, top, W - TEXT_X - MARGIN, _fit(" ".join(shown), chars)))
    top += PITCH + 6
    if alt is None or (alt.pending and not alt.options):
        items.append(_text(TEXT_X, top + 5, W - TEXT_X - MARGIN, "..."))
        return items
    if not alt.options:
        items.append(_text(TEXT_X, top + 5, W - TEXT_X - MARGIN, "no other words"))
        return items
    return items + _boxes(list(alt.options[:6]), _focus_index(state, "alternatives"), top, bottom)


def _typed(state: State, top: int) -> list[dict]:
    letters = " ".join(state.typed)
    if state.pending:
        letters += "  ..."
    chars = (W - TEXT_X - MARGIN) // CHAR_W
    return [_text(TEXT_X, top, W - TEXT_X - MARGIN, _fit(letters, chars))]


def _speaking(state: State) -> list[dict]:
    chars = (W - TEXT_X - MARGIN) // CHAR_W - 3
    return [
        _fill(0, BOTTOM_Y + 1, 4, CELL - 2, 15),
        _text(TEXT_X, BOTTOM_Y, W - TEXT_X - MARGIN, ">> " + _fit(state.speaking or "", chars)),
    ]


def _idle() -> list[dict]:
    # A small rounded square in the lower right: the glasses are on and the app is running.
    return [_rect(W - 40, H - 30, 20, 20, 2, 5)]


# ---------------------------------------------------------------- the scene


def _scene(state: State) -> list[dict]:
    items, top = _heard(state)
    speaking = bool(state.speaking)
    bottom = BOTTOM_Y - 4 if speaking else H - 2
    row = state.focus.row if state.focus is not None else None
    buttons = state.buttons
    button_labels = (
        [_label(o) for o in buttons.options] if buttons is not None and buttons.kind != "open" else []
    )

    if state.alternatives is not None:
        items += _alternatives(state, top, bottom)
    elif row == "quick":
        items += _boxes([label for _id, label, _spoken in QUICK], _focus_index(state, "quick"), top, bottom)
    elif button_labels and (row == "buttons" or not state.suggestions):
        focus = _focus_index(state, "buttons")
        if five_way(state):  # as the pages: a plus only while a pad key picks; typing keeps the plain row
            items += _pad_boxes(_tree_labels(state, button_labels), focus, top, bottom)
            items += _tree_title(state, top, bottom)
        else:
            items += _boxes(button_labels, focus, top, bottom)
    elif state.suggestions:
        items += _suggestions(state, top, bottom)
    elif state.typed:
        items += _typed(state, top)

    if speaking:
        items += _speaking(state)
    if not items:
        items = _idle()
    return items


def render_scene(state: State) -> list[dict]:
    """The draw list for `state` on the 640 x 200 canvas. Pure, deterministic, never raises."""
    try:
        return _scene(state)
    except Exception:  # a malformed state must never take the display down
        log.exception("could not lay out the glasses scene")
        return _idle()
