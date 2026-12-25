"""Does the class reading still give the results it was checked at?

    python -m validation.class_reading.guard            # check
    python -m validation.class_reading.guard --write    # after a rerun of check F

26 people from a public writing study (``validation/adversarial/corpus/
riddell_juola/``, already in this repository), 6 texts each, first 500 words. Every
text is read as its own writer's (156 readings) and as 5 other people's (130),
against 24 classmates, through the real measuring code and the real module.

This is an alarm, not evidence: these writers were used to build the reading. The
evidence is check F (README.md). When it goes off, something that counts words or
compares papers changed. Rerun check F (``validation.class_reading.authors``)
first, and only then ``--write``.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

import numpy as np

from validation.class_reading import authors
from validation.class_reading.run import _clean, _h, trials

HERE = Path(__file__).resolve().parent
WRITERS = HERE.parents[0] / "adversarial" / "corpus" / "riddell_juola" / "baselines"
SAVED = HERE / "guard_totals.json"
PEOPLE, TEXTS, WORDS = 26, 6, 500
# How far the readings may drift from the saved ones, on average. The gap between the
# "less like" and "like" lines is 1.78, and between own and others' papers about 6.
DRIFT = 0.10


def documents() -> list[dict]:
    found = {}
    for folder in sorted(p for p in WRITERS.iterdir() if p.is_dir()):
        texts = [(f.stem, _clean(f.read_text("utf-8"))) for f in sorted(folder.glob("*.txt"))]
        texts = [(i, t) for i, t in texts if len(t.split()) >= WORDS]
        if len(texts) >= TEXTS:
            found[folder.name] = sorted(texts, key=lambda x: _h(x[0]))[:TEXTS]
    people = sorted(found, key=lambda w: _h("pick" + w))[:PEOPLE]
    return [
        dict(writer=w, group="study", id=i, text=authors.cut(t, WORDS))
        for w in people
        for i, t in found[w]
    ]


def readings(docs: list[dict], papers: list) -> list[tuple[int, float, float]]:
    """(own paper?, words, total) for every reading, in a fixed order."""
    by = collections.defaultdict(list)
    for i, d in enumerate(docs):
        by[d["writer"]].append(i)
    authors.start(docs, papers)
    own = [(w, w, tuple(j for j in ix if j != i), i) for w, ix in by.items() for i in ix]
    others = [t for t in trials(docs, by, dict.fromkeys(by, "study")) if t[0] != t[1]]
    out = []
    for t in own + others:
        total, words = authors.one(t)
        out.append((int(t[0] == t[1]), words, total))
    return out


def problems(rows, saved: list[float]) -> list[str]:
    """What is wrong, in plain words; empty when the reading still holds."""
    r = authors.rates(rows)
    out = [
        f"{name} is {r[name]:.1f}%, {side} {limit}%"
        for name, side, limit in (
            ("own_cleared", "below", 90),
            ("others_caught", "below", 82),
            ("own_less_like", "above", 5),
            ("others_like", "above", 8),
        )
        if (r[name] < limit if side == "below" else r[name] > limit)
    ]
    moved = float(np.mean(np.abs(np.array([x[2] for x in rows]) - np.array(saved))))
    if moved > DRIFT:
        out.append(f"the readings moved by {moved:.2f} on average, above {DRIFT}")
    return out


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--write", action="store_true", help="save today's readings as the reference")
    o = a.parse_args()
    docs = documents()
    rows = readings(docs, [authors.measured(d["text"]) for d in docs])
    if o.write:
        SAVED.write_text(json.dumps([round(x[2], 3) for x in rows]) + "\n")
    print(authors.rates(rows))
    found = problems(rows, json.loads(SAVED.read_text()))
    print("\n".join(found) or "The class reading still holds.")
    raise SystemExit(bool(found))


if __name__ == "__main__":
    main()
