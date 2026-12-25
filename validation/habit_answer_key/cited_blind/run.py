"""Compare the source and list counters with the blind-marked ``key.json``.

    PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_blind.run

Prints, per paper: the citations and reporting verbs missed and added, the
block-quotation words, the list items and each reading. A citation matches
when its paragraph and source are the key's. A reading is right within 0.011
(the key rounds to four places). Nothing here changes the papers or the key.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from original.features import feature_flags as ff
from original.features import tier16
from original.features.preprocess import preprocess
from validation.habit_answer_key.cited.run import CODES, measure

HERE = Path(__file__).parent
KEY = json.loads((HERE / "key.json").read_text())
TOLERANCE = 0.011


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+(?:\.[a-z]+)?", text.lower()))


def _names(source: str, key: dict) -> set[str]:
    """Words that may stand for a source of the key: its own name and those of
    its entry in the list of sources ("Macbeth" is listed under Shakespeare)."""
    head = source.split()[0].lower()
    entries = [
        e
        for e in key["works_cited"]
        if head in e.lower() or head == "".join(re.findall(r"\b[A-Z]", e.split(".")[0])).lower()
    ]
    capitals = "".join(re.findall(r"\b[A-Z]", source)).lower()
    return _words(source) | {capitals} | {w for e in entries[-1:] for w in _words(e)}


def _is_one_of(author: str | None, names: set[str]) -> bool:
    """The last word of a name ("Smith-Hale": either half), or an address."""
    last = (author or "?").split(" v. ")[0].split()[-1]
    return bool((_words(last) | {last.split(".")[0]}) & names)


def key_citations(key: dict) -> list[tuple[int, str, str]]:
    """(paragraph from 0, source, text), in text order."""
    where = [p for p, n in enumerate(key["citations_per_paragraph"]) for _ in range(n)]
    return [(p, c["source"], c["text"]) for p, c in zip(where, key["citations"], strict=True)]


def differences(name: str, folder: Path = HERE, keys: dict = KEY) -> dict:
    key = keys[name]
    with ff.measuring("fs3"):
        cd = preprocess((folder / f"{name}.txt").read_text())[1]
        found = tier16.citations_v3(cd.body, cd.full_text)
    left = list(found.citations)
    # A paste with no blank lines (08) is one paragraph to the counter.
    one_block = found.paragraphs_counted == 1
    missed = []
    for paragraph, source, text in key_citations(key):
        names = _names(source, key)
        hit = next(
            (
                c
                for c in left
                if (one_block or c.paragraph == paragraph) and _is_one_of(c.author, names)
            ),
            None,
        )
        if hit is None:
            missed.append(f"p{paragraph + 1} {source}: {text}")
        else:
            left.remove(hit)
    want = Counter(v["verb"].split()[0] for v in key["reporting_verbs"])
    got = Counter(found.signal_verbs)
    return {
        "missed": missed,
        "added": [f"p{(c.paragraph or 0) + 1} {c.author} {c.verb or ''}".strip() for c in left],
        "verbs_missed": sorted((want - got).elements()),
        "verbs_added": sorted((got - want).elements()),
        "found": len(found.citations),
    }


def main(folder: Path = HERE) -> None:
    keys = json.loads((folder / "key.json").read_text())
    per: dict[str, list[tuple[bool, bool]]] = {code: [] for code in CODES}
    marked = found = missed = added = 0
    for name, key in keys.items():
        got, diff = measure(name, folder), differences(name, folder, keys)
        marked += len(key["citations"])
        found += diff["found"]
        missed += len(diff["missed"])
        added += len(diff["added"])
        print(f"\n{name}: {len(key['citations'])} citations marked, {diff['found']} found")
        for label in ("missed", "added", "verbs_missed", "verbs_added"):
            print(f"    {label.replace('_', ' ')}: {diff[label]}")
        items = Counter(i["kind"] for i in key["list_items"])
        print(
            f"    block-quote words {got['block_quote_words']}"
            f" (key {sum(q['words'] for q in key['block_quotations'])}),"
            f" list items {got['list_items']} (key {(items['set_out'], items['inline'])})"
        )
        for code in CODES:
            want, value = key["values"][code], got["values"][code]
            ok = value is None if want is None else value is not None
            ok = ok and (want is None or abs(value - want) < TOLERANCE)
            per[code].append((ok, want is not None))
            shown = "-" if value is None else f"{value:.4f}"
            print(f"    {'ok   ' if ok else 'WRONG'} {code:28} {shown:>8}  key {want}")
    print(f"\n{marked} citations marked, {found} found: {missed} missed, {added} added")
    for code, marks in per.items():
        valued = [ok for ok, has_value in marks if has_value]
        print(
            f"{code:28} right {sum(ok for ok, _ in marks)} of {len(marks)};"
            f" where the key has a value {sum(valued)} of {len(valued)}"
        )


if __name__ == "__main__":
    main()
