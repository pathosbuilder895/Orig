"""Test the class reading on papers by real authors, the way a teacher uses it.

Each author has 5 past papers. Up to 3 more of their papers, and one paper by each
of 5 other authors of the same field, are read against those and against 24
classmates from the field, once each. The product module itself is run.

    python -m validation.class_reading.authors PAPERS.jsonl.gz --words 1000

PAPERS has one JSON object per line with ``writer``, ``id``, ``field``, ``year``
and ``text``. This is the rule of check F (README.md): on its 222 authors it gives
95.1% and 90.6%. The papers are not in this repository. Those authors are used up
now: rerun them to see that a change did no harm, never to choose a setting.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import gzip
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from validation.class_reading.run import CLASSMATES, PAST, _h, measure, trials

ONE_LINE = 0.80  # the single line sits this far above the lower line (2.70 at 500 words)


def cut(text: str, words: int) -> str:
    ends = [m.end() for m in re.finditer(r"\S+", text)]
    return text if len(ends) <= words else text[: ends[words - 1]]


def _runs(text: str) -> set:
    w = re.findall(r"\w+", text.lower())
    return {tuple(w[i : i + 5]) for i in range(len(w) - 4)}


def load(path: Path, words: int) -> list[dict]:
    """Papers long enough, near copies left out, authors with 6 papers or more."""
    raw = collections.defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            raw[p["writer"]].append(p)
    out = []
    for w, papers in raw.items():
        seen: list[set] = []
        for p in sorted(papers, key=lambda p: (str(p.get("year")), p["id"])):
            runs = _runs(p["text"])
            if any(len(runs & o) > 0.1 * max(1, min(len(runs), len(o))) for o in seen):
                continue
            seen.append(runs)
            if len(p["text"].split()) >= min(words, 1000 if words == 4000 else words):
                text = cut(p["text"], words)
                out.append(dict(writer="n" + w, group=p["field"], id=p["id"], text=text))
    count = collections.Counter(p["writer"] for p in out)
    return [p for p in out if count[p["writer"]] > PAST]


def measured(text: str):
    return dataclasses.replace(measure(text), words=len(text.split()))


_D: list = []
_P: list = []
_POOL: dict = {}


def start(docs: list[dict], papers: list) -> None:
    """``_POOL``: each group's writers with their first five papers by hash."""
    _D[:], _P[:] = docs, papers
    _POOL.clear()
    by = collections.defaultdict(list)
    for i, d in enumerate(docs):
        by[d["writer"]].append(i)
    for w, ix in by.items():
        first = sorted(ix, key=lambda i: _h("c" + docs[i]["id"]))[:PAST]
        _POOL.setdefault(docs[ix[0]]["group"], {})[w] = first


def one(t) -> tuple[float, float]:
    """(total, words) for (claimed writer, true writer, past papers, new paper)."""
    from original import class_reading as cr

    claimed, true, past, new = t
    pool = _POOL[_D[new]["group"]]
    mates = sorted(
        (w for w in pool if w not in (claimed, true)), key=lambda w: _h(claimed + "k" + w)
    )
    r = cr.read(
        _P[new], [_P[i] for i in past], [[_P[i] for i in pool[w]] for w in mates[:CLASSMATES]]
    )
    return r.total, r.words


def rates(rows) -> dict[str, float]:
    """rows: (is it the writer's own paper, words, total). Percentages by the
    module's own lines, and with one line in place of three answers."""
    from original import class_reading as cr

    said = {True: [], False: []}
    clear = {True: [], False: []}
    for own, words, total in rows:
        said[bool(own)].append(cr.verdict(total, CLASSMATES, words))
        clear[bool(own)].append(total >= cr.lines_for(CLASSMATES, words)[0] + ONE_LINE)
    share = lambda who, what: 100 * float(np.mean([s == what for s in said[who]]))  # noqa: E731
    return {
        "own_cleared": 100 * float(np.mean(clear[True])),
        "others_caught": 100 * float(1 - np.mean(clear[False])),
        "own_less_like": share(True, "less_like"),
        "others_like": share(False, "like"),
    }


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("papers", type=Path)
    a.add_argument("--words", type=int, default=1000, choices=(500, 1000, 2000, 4000))
    a.add_argument("--jobs", type=int, default=4)
    a.add_argument("--save", type=Path, help="write the numbers (no text, no names) here")
    o = a.parse_args()
    docs = load(o.papers, o.words)
    by, group = collections.defaultdict(list), {}
    for i, d in enumerate(docs):
        by[d["writer"]].append(i)
        group[d["writer"]] = d["group"]
    size = collections.Counter(group.values())
    tr = [t for t in trials(docs, by, group) if size[group[t[0]]] >= CLASSMATES + 2]
    with ProcessPoolExecutor(o.jobs) as ex:
        papers = list(ex.map(measured, [d["text"] for d in docs], chunksize=8))
    with ProcessPoolExecutor(o.jobs, initializer=start, initargs=(docs, papers)) as ex:
        got = list(ex.map(one, tr, chunksize=10))
    rows = [(int(t[0] == t[1]), int(w), round(s, 3)) for t, (s, w) in zip(tr, got, strict=True)]
    own = sum(r[0] for r in rows)
    print(f"{len({t[0] for t in tr})} authors, {own} own papers, {len(rows) - own} by others")
    for name, value in rates(rows).items():
        print(f"{name:14s} {value:.1f}%")
    if o.save:
        body = "\n".join(f"{a},{b},{c}" for a, b, c in rows)
        o.save.write_text("own,words,total\n" + body + "\n")


if __name__ == "__main__":
    main()
