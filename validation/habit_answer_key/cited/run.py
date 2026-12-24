"""Compare the source and list counters with ``key.json``.

    .venv/bin/python -m validation.habit_answer_key.cited.run            # nine papers
    .venv/bin/python -m validation.habit_answer_key.cited.run heldout    # three more

A citation matches when its paragraph, source and citing verb are the key's.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from math import comb
from pathlib import Path

from original.features import feature_flags as ff
from original.features import tier6, tier16
from original.features.opportunity import OPPORTUNITY_FEATURES, counts_for
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

HERE = Path(__file__).parent
KEY = json.loads((HERE / "key.json").read_text())
CODES = (
    "signal_verb_entropy", "signal_verb_assertiveness", "source_loyalty_index",
    "citation_position_pref", "paraphrase_density", "citation_style_consistency",
    "ibid_usage_rate", "citation_density_cv", "list_marker_preference",
)  # fmt: skip


def measure(name: str, folder: Path = HERE) -> dict:
    """What the repaired counters read on one paper; None = not measured."""
    text = (folder / f"{name}.txt").read_text()
    with ff.measuring("fs3"):
        prose, cd = preprocess(text)
        doc = TextDoc.for_paper(prose, cd)
        counts = counts_for(doc, cd)
        raw = {**tier16.extract_tier16(cd), **tier6.extract_tier6(doc, cd)}
        found = tier16.citations_v3(cd.body, cd.full_text)
        lists = tier6.list_item_counts(doc)
        values = {c: raw[c] if counts[c] >= OPPORTUNITY_FEATURES[c].floor else None for c in CODES}
    return {
        "values": values,
        "verbs": sorted(zip(found.signal_verbs, found.verb_levels, strict=True)),
        "citations": Counter(
            (c.paragraph, c.author and c.author.split()[-1], c.verb) for c in found.citations
        ),
        "block_quote_words": found.block_quote_words,
        "notes": (found.notes, found.ibid_notes),
        "list_items": lists,
    }


def expected_value(code: str, name: str, key: dict = KEY) -> float | None:
    """The key's reading in the units of today; None = nothing to measure.

    Two definitions changed on 2026-12-24, after the key was committed, so its
    marks stay as made and are read the new way here:
    * naming sources in the sentence was the share in brackets only: 1 - key;
    * verb variety was entropy in bits: now the different verbs expected in 5
      drawn at random, / 5, worked out from the verbs marked in the key."""
    value = key[name]["values"].get(code, [None])[0]
    if name in CALLS and code.startswith("signal_verb"):
        strengths = [strength for _, strength in expected_verbs(name, key)]
        value = sum(strengths) / len(strengths) if len(strengths) >= 5 else None
    if value is None:
        return None
    if code == "citation_position_pref":
        return 1 - value
    if code == "signal_verb_entropy":
        verbs = [verb for verb, _ in expected_verbs(name, key)]
        n, used = len(verbs), Counter(verbs).values()
        return sum(1 - comb(n - c, 5) / comb(n, 5) for c in used) / 5
    return value


#: "Keane calls this a trap": "call" was no reporting verb for this key. Two
#: later keys, marked blind by someone else, both count it (as stated, 0.5), and
#: it was settled that way on 2026-12-24. The places it touches here, read again
#: by hand; the key's own marks stay as made. {paper: (paragraph, source)}
CALLS = {"notes_canal": (2, "thorley"), "g11_play": (2, "renner")}


def _marked(name: str, key: dict) -> list[dict]:
    """The key's citations, with the verb of ``CALLS`` filled in."""
    out = [dict(c) for c in key[name]["citations"]]
    for c in out:
        if "calls" in c["find"] and (c["paragraph"], c["source"]) == CALLS.get(name):
            c.update(verb="call", strength=0.5)
    return out


def expected_verbs(name: str, key: dict = KEY) -> list[tuple[str, float]]:
    """(verb, strength) of every citing verb marked, those of a pronoun that
    stands for a source included."""
    marked = [*_marked(name, key), *key[name].get("pronoun_verbs", [])]
    return sorted((c["verb"], float(c["strength"])) for c in marked if c["verb"])


def expected_citations(name: str, key: dict = KEY) -> Counter:
    return Counter(
        (c["paragraph"] - 1, c["source"] and c["source"].split()[-1], c["verb"])
        for c in _marked(name, key)
    )


def main(folder: Path = HERE) -> None:
    keys = json.loads((folder / "key.json").read_text())
    right = total = missed = extra = marked = 0
    for name, key in keys.items():
        got = measure(name, folder)
        want = expected_citations(name, keys)
        miss, more = want - got["citations"], got["citations"] - want
        marked += sum(want.values())
        missed += sum(miss.values())
        extra += sum(more.values())
        print(f"\n{name}: missed {sorted(miss.elements(), key=str)}")
        print(f"    extra {sorted(more.elements(), key=str)}")
        if got["verbs"] != expected_verbs(name, keys):
            print(f"    citing verbs {got['verbs']}\n        key {expected_verbs(name, keys)}")
        print(
            f"    block-quote words {got['block_quote_words']} (key {key['block_quote_words']}),"
            f" notes {got['notes']} (key {(key['notes'], key['ibid'])}),"
            f" list items {got['list_items']} (key {tuple(key['list_items'])})"
        )
        for code in CODES:
            w = expected_value(code, name, keys)
            g = got["values"][code]
            ok = g is None if w is None else g is not None and abs(g - w) < 6e-4
            right += ok
            total += 1
            shown = "-" if g is None else f"{g:.4f}"
            print(f"    {'ok   ' if ok else 'WRONG'} {code:28} {shown:>8}  key {w}")
    print(f"\n{marked} citations marked: {missed} missed, {extra} extra")
    print(f"{right} of {total} readings right")


if __name__ == "__main__":
    main(HERE.joinpath(*sys.argv[1:2]))
