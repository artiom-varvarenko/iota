"""Letters, matching and the display form of a sentence.

The model is trained on lower-case sentences without punctuation; these rules must stay the same as the
ones that built the training data, or the model sees inputs it was never trained on.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

NOTHING = "(nothing)"
MAX_TOKENS = 12  # tokens in one typed line
MAX_WORD = 24  # characters in a whole-word token

# Same table as the training data: a contraction typed without its apostrophe gets it back.
CONTRACTIONS = {
    "im": "i'm", "ive": "i've", "dont": "don't", "cant": "can't", "wont": "won't", "didnt": "didn't",
    "doesnt": "doesn't", "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't", "werent": "weren't",
    "couldnt": "couldn't", "wouldnt": "wouldn't", "shouldnt": "shouldn't", "havent": "haven't",
    "hasnt": "hasn't", "hadnt": "hadn't", "youre": "you're", "youve": "you've", "youll": "you'll",
    "theyre": "they're", "theyve": "they've", "theyll": "they'll", "weve": "we've", "thats": "that's",
    "whats": "what's", "lets": "let's", "theres": "there's", "hes": "he's", "shes": "she's",
    "itll": "it'll", "wheres": "where's", "whos": "who's", "heres": "here's", "aint": "ain't",
}  # fmt: skip

_NOT_ALLOWED = re.compile(r"[^a-z' ]")
_SPACES = re.compile(r"\s+")

_CAPITALISED = {"i": "I", "i'm": "I'm", "i'll": "I'll", "i'd": "I'd", "i've": "I've"}

QUESTION_STARTS = frozenset(
    "what what's where where's when who who's whom whose why which how how's "
    "can could do does did is are was were will would shall should may might must have has had am "
    "can't couldn't don't doesn't didn't isn't aren't wasn't weren't won't wouldn't shouldn't "
    "haven't hasn't hadn't".split()
)


def normalise(sentence: str) -> list[str]:
    """Lower case; curly apostrophes to straight; hyphens to spaces; drop everything except a-z,
    apostrophes and spaces; strip apostrophes at word edges. Same rules as the training data
    (tools/fix_rows.py), including its table of contractions typed without the apostrophe."""
    text = sentence.strip().lower().replace("’", "'").replace("‘", "'").replace("-", " ")
    # Like the training data, a dropped character becomes a space, so "3pm" -> "pm" and "a/b" -> "a b".
    text = _NOT_ALLOWED.sub(" ", text)
    words = [w.strip("'") for w in text.split()]
    return [CONTRACTIONS.get(w, w) for w in words if w]


def clean_token(raw: str) -> str | None:
    """One token from user input, or None if nothing usable is left.

    None also when the input holds more than one word or a word longer than MAX_WORD."""
    words = normalise(raw)
    if len(words) != 1 or len(words[0]) > MAX_WORD:
        return None
    return words[0]


def is_letter(token: str) -> bool:
    """A lower-case single letter: the first letter of a word. An upper-case single letter ("I", "A") is a
    locked one-letter word, so a correction cannot turn "I" into "is"."""
    return len(token) == 1 and token.islower()


def locked(word: str) -> str:
    """The form a whole word takes in `typed`: one-letter words in upper case, longer words as they are."""
    return word.upper() if len(word) == 1 else word


def matches(tokens: Sequence[str], words: Sequence[str]) -> bool:
    """Same length; a lower-case one-letter token must be the first letter of its word; any other token
    (a longer one, or a locked one-letter word in upper case) must equal the word, ignoring case."""
    if len(tokens) != len(words):
        return False
    for token, word in zip(tokens, words, strict=True):
        if not word:
            return False
        if is_letter(token):
            if word[0] != token:
                return False
        elif word.lower() != token.lower():
            return False
    return True


def initials(words: Sequence[str]) -> list[str]:
    return [w[0] for w in words if w]


def user_message(heard: str | None, tokens: Sequence[str]) -> str:
    """Exactly 'Heard: <heard or (nothing)>\nTyped: <tokens joined by single spaces>'.

    This is the trained format. Whitespace runs in `heard` become one space, so it stays on one line. Tokens
    are lower-cased: the trained format has no capitals, so a locked "I" goes to the model as "i"."""
    said = _SPACES.sub(" ", heard or "").strip() or NOTHING
    return f"Heard: {said}\nTyped: {' '.join(t.lower() for t in tokens)}"


def display(words: Sequence[str]) -> str:
    """For the screen and the voice: first letter upper case; 'i', "i'm", "i'll", "i'd", "i've"
    capitalised; final '?' when the sentence starts with a question word or auxiliary (QUESTION_STARTS),
    else '.'."""
    if not words:
        return ""
    words = [w.lower() for w in words]  # a locked "A" from `typed` is "a" in the middle of a sentence
    shown = [_CAPITALISED.get(w, w) for w in words]
    shown[0] = shown[0][:1].upper() + shown[0][1:]
    end = "?" if words[0] in QUESTION_STARTS else "."
    return " ".join(shown) + end


def keys_cost(tokens: Sequence[str]) -> int:
    """Key presses to type the tokens: sum of their lengths (a locked one-letter word counts as one)."""
    return sum(len(t) for t in tokens)
