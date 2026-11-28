# ruff: noqa: E501, S311  (copied unchanged from the training work; random is a seeded sampler, not crypto)
"""Rebuild the Typed line of generated rows from their answers, so every label is exact.

The teacher writes (Heard, Typed, answer) rows. Its Typed line is often wrong, so this script
keeps only Heard and the answer, normalises the answer, and computes Typed by rule:
  - "initials": the first letter of every word;
  - "mixed":    the same, with one or two content words typed in full.

Usage:
  python3 fix_rows.py test  <in.jsonl> <out.jsonl>
  python3 fix_rows.py train <in.jsonl> <out.jsonl> --exclude <test.jsonl>

test:  one row per (Heard, answer) pair; about a third of the rows with 4+ words are "mixed".
train: an "initials" row for every pair, plus a "mixed" row for pairs with 4+ words.
       Pairs whose answer also appears in the --exclude file are dropped.
Prints the counts it kept and dropped, and why.
"""
import argparse
import collections
import hashlib
import json
import random
import re

STOP = set(
    "a an the i you he she it we they me my your his her its our their to of in on at for and or "
    "but is are was were be been am do does did not no yes so if as with from by this that these "
    "those can could will would shall should may might must have has had there here up out off "
    "just very too also than then now please some any more much".split()
)
CONTRACTIONS = {
    "im": "i'm", "ive": "i've", "dont": "don't", "cant": "can't", "wont": "won't", "didnt": "didn't",
    "doesnt": "doesn't", "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't", "werent": "weren't",
    "couldnt": "couldn't", "wouldnt": "wouldn't", "shouldnt": "shouldn't", "havent": "haven't",
    "hasnt": "hasn't", "hadnt": "hadn't", "youre": "you're", "youve": "you've", "youll": "you'll",
    "theyre": "they're", "theyve": "they've", "theyll": "they'll", "weve": "we've", "thats": "that's",
    "whats": "what's", "lets": "let's", "theres": "there's", "hes": "he's", "shes": "she's",
    "itll": "it'll", "wheres": "where's", "whos": "who's", "heres": "here's", "aint": "ain't",
}
WORD = re.compile(r"^[a-z]+(?:'[a-z]+)*$")


def normalise(answer):
    text = answer.strip().lower().replace("’", "'").replace("‘", "'").replace("-", " ")
    text = re.sub(r"[^a-z' ]", " ", text)
    words = [w.strip("'") for w in text.split()]
    return [CONTRACTIONS.get(w, w) for w in words if w]


def heard_of(user):
    match = re.search(r"Heard:\s*(.*)", user)
    heard = (match.group(1) if match else "").strip()
    if not heard or heard.lower().strip("().") == "nothing":
        return "(nothing)"
    return heard


def typed(words, spelled):
    return " ".join(w if i in spelled else w[0] for i, w in enumerate(words))


def pick_spelled(words, rng):
    content = [i for i, w in enumerate(words) if len(w) >= 3 and w not in STOP]
    if not content:
        return set()
    count = 2 if len(words) >= 6 and len(content) >= 2 and rng.random() < 0.3 else 1
    return set(rng.sample(content, count))


def row(heard, words, spelled):
    user = f"Heard: {heard}\nTyped: {typed(words, spelled)}"
    return {"messages": [{"role": "user", "content": user}, {"role": "assistant", "content": " ".join(words)}]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["test", "train"])
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("--exclude")
    args = parser.parse_args()

    excluded = set()
    if args.exclude:
        for line in open(args.exclude):
            excluded.add(json.loads(line)["messages"][-1]["content"])

    dropped = collections.Counter()
    seen_pairs, out = set(), []
    for line in open(args.source):
        if not line.strip():
            continue
        messages = [m for m in json.loads(line)["messages"] if m["role"] != "system"]
        if len(messages) != 2:
            dropped["not two messages"] += 1
            continue
        raw_answer = messages[1]["content"]
        if re.search(r"\d", raw_answer):
            dropped["digit in answer"] += 1
            continue
        words = normalise(raw_answer)
        if not 2 <= len(words) <= 9:
            dropped["answer not 2 to 9 words"] += 1
            continue
        if not all(WORD.match(w) for w in words):
            dropped["odd characters"] += 1
            continue
        answer = " ".join(words)
        if answer in excluded:
            dropped["answer is in the held-out file"] += 1
            continue
        heard = heard_of(messages[0]["content"])
        if (heard.lower(), answer) in seen_pairs:
            dropped["repeated pair"] += 1
            continue
        seen_pairs.add((heard.lower(), answer))

        rng = random.Random(int(hashlib.sha256(f"{heard}|{answer}".encode()).hexdigest(), 16))
        spelled = pick_spelled(words, rng) if len(words) >= 4 else set()
        if args.split == "test":
            use_mixed = bool(spelled) and rng.random() < 0.35
            out.append(row(heard, words, spelled if use_mixed else set()))
        else:
            out.append(row(heard, words, set()))
            if spelled:
                out.append(row(heard, words, spelled))

    with open(args.target, "w") as handle:
        for item in out:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    lengths = collections.Counter(len(r["messages"][1]["content"].split()) for r in out)
    kinds = collections.Counter(
        "mixed" if any(len(t) > 1 for t in r["messages"][0]["content"].split("Typed: ")[1].split()) else "initials"
        for r in out
    )
    openers = collections.Counter(
        "user starts" if "Heard: (nothing)" in r["messages"][0]["content"] else "with context" for r in out
    )
    print(f"pairs kept: {len(seen_pairs)}  rows written: {len(out)}")
    print("dropped:", dict(dropped))
    print("words per answer:", dict(sorted(lengths.items())))
    print("typed form:", dict(kinds), "| opening:", dict(openers))


if __name__ == "__main__":
    main()
