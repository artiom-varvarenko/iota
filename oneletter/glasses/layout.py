"""What the glasses show: the conversation state as a few short lines of plain ASCII.

Pure and total: `render` never raises, whatever state it is given, because a bad frame on the glasses must
never take the hub down. The glasses font has no reliable glyphs outside ASCII, so everything is folded to it.
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Sequence

from ..state import QUICK, State

log = logging.getLogger(__name__)

ELLIPSIS = "..."
HEARD_MARK = "< "
SPEAK_MARK = ">> "
FOCUS_MARK = "> "
PLAIN_MARK = "  "

# Characters NFKD does not fold into ASCII by itself.
_FOLD = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "–": "-", "—": "-", "−": "-", "…": "...", " ": " ",
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O",
})  # fmt: skip


def ascii_text(value: object) -> str:
    """Fold any text to printable ASCII on one line; unknown characters become '?'."""
    s = value if isinstance(value, str) else ("" if value is None else str(value))
    s = unicodedata.normalize("NFKD", s.translate(_FOLD))
    out = []
    for ch in s:
        if unicodedata.combining(ch):
            continue
        if ch in "\t\r\n\v\f":
            out.append(" ")
        elif " " <= ch <= "~":
            out.append(ch)
        elif ord(ch) >= 0x80 or ord(ch) < 0x20:
            out.append("?" if ord(ch) >= 0x80 else " ")
    return " ".join("".join(out).split())


def cut(s: str, width: int) -> str:
    """Shorten to `width` characters, ending with '...' when something was cut."""
    if width <= 0:
        return ""
    if len(s) <= width:
        return s
    if width <= len(ELLIPSIS):
        return s[:width]
    return s[: width - len(ELLIPSIS)].rstrip() + ELLIPSIS


def window(s: str, start: int, end: int, width: int) -> str:
    """Fit `s` into `width` so that s[start:end] stays visible, with '...' where text was dropped."""
    if width <= 0:
        return ""
    if len(s) <= width:
        return s
    e = len(ELLIPSIS)
    if end - start + 2 * e > width:
        return cut(s[start:], width)
    if end <= width - e:
        return cut(s, width)
    if len(s) - start <= width - e:
        return ELLIPSIS + s[len(s) - (width - e) :]
    room = width - 2 * e
    left = max(0, start - (room - (end - start)) // 2)
    return ELLIPSIS + s[left : left + room] + ELLIPSIS


def _row(items: Sequence[str], focused: int | None, width: int) -> str:
    """Items on one line, the focused one in [brackets], kept visible when the line is too long."""
    parts = []
    start = end = 0
    pos = 0
    for i, item in enumerate(items):
        if i:
            pos += 2
        part = f"[{item}]" if i == focused else item
        if i == focused:
            start, end = pos, pos + len(part)
        parts.append(part)
        pos += len(part)
    line = "  ".join(parts)
    if focused is None:
        return cut(line, width)
    return window(line, start, end, width)


def _wrap_options(options: Sequence[str], focused: int | None, width: int, max_lines: int) -> list[str]:
    """Options packed onto lines, the focused one marked '>'; at most `max_lines`, always with the focus."""
    if max_lines <= 0:
        return []
    cells = [
        (FOCUS_MARK if i == focused else PLAIN_MARK) + cut(o, max(1, width - 2))
        for i, o in enumerate(options)
    ]
    lines: list[str] = []
    focus_line = 0
    current = ""
    for i, cell in enumerate(cells):
        candidate = cell if not current else current + " " + cell
        if current and len(candidate) > width:
            lines.append(current)
            current = cell
        else:
            current = candidate
        if i == focused:
            focus_line = len(lines)
    if current:
        lines.append(current)
    lines = [cut(x, width) for x in lines]
    if len(lines) <= max_lines:
        return lines
    first = min(max(0, focus_line - max_lines + 1), len(lines) - max_lines)
    return lines[first : first + max_lines]


def _capital(s: str) -> str:
    return s[:1].upper() + s[1:]


def _focus(state: State, row: str, size: int) -> int | None:
    f = getattr(state, "focus", None)
    if f is None or getattr(f, "row", None) != row:
        return None
    index = getattr(f, "index", None)
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < size:
        return None
    return index


def _alternatives(state: State, width: int, budget: int) -> list[str]:
    alt = state.alternatives
    out: list[str] = []
    suggestions = state.suggestions or []
    if 0 <= alt.suggestion < len(suggestions):
        sugg = suggestions[alt.suggestion]
        shown = [ascii_text(w) for w in (ascii_text(sugg.text).split() or sugg.words)]
        if len(shown) != len(sugg.words):
            shown = [ascii_text(w) for w in sugg.words]
        if 0 <= alt.word < len(shown):
            before = " ".join(shown[: alt.word])
            start = len(before) + (1 if before else 0)
            shown[alt.word] = f"[{shown[alt.word]}]"
            line = " ".join(shown)
            out.append(window(line, start, start + len(shown[alt.word]), width))
        else:
            out.append(cut(" ".join(shown), width))
    options = [ascii_text(o) for o in (alt.options or [])]
    room = min(2, budget - len(out))
    if options:
        out += _wrap_options(options, _focus(state, "alternatives", len(options)), width, room)
    elif room > 0:
        out.append(cut(PLAIN_MARK + ("finding words" + ELLIPSIS if alt.pending else "no other words"), width))
    return out[:budget]


def _main_rows(state: State, width: int) -> tuple[list[str], int | None]:
    """The lines between 'heard' and 'speaking', and the index of the line that holds the focus."""
    out: list[str] = []
    focus_line: int | None = None
    b = state.buttons
    if b is not None and b.kind != "open" and b.options:
        labels = [_capital(ascii_text(o)) for o in b.options]
        fi = _focus(state, "buttons", len(labels))
        if fi is not None:
            focus_line = len(out)
        out.append(_row(labels, fi, width))

    suggestions = list(state.suggestions or [])[:3]
    fi = _focus(state, "suggestions", len(state.suggestions or []))
    for i, s in enumerate(suggestions):
        mark = FOCUS_MARK if i == fi else PLAIN_MARK
        if i == fi:
            focus_line = len(out)
        out.append(cut(mark + ascii_text(s.text or " ".join(s.words)), width))
    if not suggestions and state.typed:
        typed = " ".join(ascii_text(t) for t in state.typed)
        out.append(cut(PLAIN_MARK + typed + (" " + ELLIPSIS if state.pending else ""), width))

    fi = _focus(state, "quick", len(QUICK))
    if fi is not None:
        focus_line = len(out)
        out.append(_row([label for _id, label, _spoken in QUICK], fi, width))
    return out, focus_line


def _render(state: State, width: int, lines: int) -> list[str]:
    head: list[str] = []
    if state.heard is not None and ascii_text(state.heard.text):
        head.append(cut(HEARD_MARK + ascii_text(state.heard.text), width))
    tail: list[str] = []
    if state.speaking:
        tail.append(cut(SPEAK_MARK + ascii_text(state.speaking), width))

    # The speaking line is the most important, then what was heard, then the options.
    tail = tail[:lines]
    head = head[: max(0, lines - len(tail))]
    budget = lines - len(head) - len(tail)
    if budget <= 0:
        return head + tail

    if state.alternatives is not None:
        middle = _alternatives(state, width, budget)
    else:
        middle, focus_line = _main_rows(state, width)
        if len(middle) > budget:
            first = 0 if focus_line is None else max(0, focus_line - budget + 1)
            middle = middle[first : first + budget]
    return head + middle + tail


def render(state: State, width: int = 38, lines: int = 5) -> list[str]:
    """At most `lines` lines of at most `width` printable ASCII characters. Never raises."""
    try:
        width = int(width)
        lines = int(lines)
    except (TypeError, ValueError):
        width, lines = 38, 5
    if width <= 0 or lines <= 0:
        return []
    try:
        out = _render(state, width, lines)
    except Exception:  # a malformed state must not break the display loop
        log.exception("could not lay out the glasses screen")
        out = []
    # Belt and braces: whatever happened above, only printable ASCII within the width leaves this function.
    safe = ["".join(ch if " " <= ch <= "~" else "?" for ch in str(line)).rstrip() for line in out]
    return [line[:width] for line in safe][:lines]
