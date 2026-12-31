"""Test the class reading (original/class_reading.py) the way a teacher uses it.

Each writer has 5 approved past papers. A new paper is read against them and
against 24 classmates, once for papers the writer wrote and once for papers by
other writers of the same group. The product module itself is run.

    python -m validation.class_reading.run BLOGS_DIR --part build --writers 100
    python -m validation.class_reading.run BLOGS_DIR --part check --skip 150 --writers 200

BLOGS_DIR holds the Blog Authorship Corpus XML files (Schler et al. 2006), free
for non-commercial research. Nothing learned from it is shipped with Original:
the module learns only from the class in front of it, and the corpus was used
only to set two lines (``LINES``) and to test. No text is stored in this
repository. Writers are split once by a hash of their name (25% check, 15%
build), so the parts never mix. See README.md for the results and the limits.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import html
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

PAST, CLASSMATES, PER_WRITER, WORDS = 5, 24, 8, 500
COMMON = set(
    "the of and to a in that is was it for with as his on be at by i this had not are but from or "
    "have an they which one you were her all she there would their we him been has when who will "
    "more no if out so said what up its about into than them can only other new some could time "
    "these two may then do first any my now such like our over man me even most made after also "
    "did many".split()
)


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def part_of(writer: str) -> str:
    b = int(_h("realtest-v1:" + writer), 16) % 100
    return "check" if b < 25 else "build" if b < 40 else "unused"


def _clean(t: str) -> str:
    t = html.unescape(html.unescape(t)).replace("\xa0", " ")
    t = re.sub(r"urlLink|https?://\S+|www\.\S+", "", t)
    t = t.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2026: "..."})
    t = re.sub("[\u2013\u2014]", " - ", t)
    t = re.sub(r" ?\n ?", "\n", re.sub(r"[ \t\r\f\v]+", " ", t))
    return re.sub(r"\n{2,}", "\n\n", t).strip()


def _runs(t: str) -> set:
    w = re.findall(r"[a-z]+", t.lower())
    return {tuple(w[i : i + 5]) for i in range(len(w) - 4)}


def usable_posts(path: Path) -> list[tuple[str, str]]:
    """(id, cleaned text) of each usable post: 300 words or more, prose, no near copies."""
    name = path.name.split(".")[0]
    kept, seen = [], []
    text = path.read_text(encoding="latin-1")
    for k, raw in enumerate(re.findall(r"<post>(.*?)</post>", text, re.S)):
        t = _clean(raw)
        low = [x.lower().strip('.,!?;:"') for x in t.split()]
        if len(low) < 300 or sum(x in COMMON for x in low) < 0.30 * len(low):
            continue
        if len(set(low)) < 0.25 * len(low):
            continue
        runs = _runs(t)
        if any(len(runs & o) > 0.10 * min(len(runs), len(o)) for o in seen):
            continue
        seen.append(runs)
        kept.append((f"{name}_{k}", t))
    return kept


def writer_papers(path: Path) -> list[dict]:
    """One blogger's usable posts, if there are enough, hash-ordered and cut."""
    name, _, age = path.name.split(".")[:3]
    kept = usable_posts(path)
    if len(kept) < PAST + 1:
        return []
    kept.sort(key=lambda x: _h(x[0]))
    group = "teen" if int(age) < 18 else "adult"
    cut = [(i, re.match(r"\s*(?:\S+\s*){1,%d}" % WORDS, t).group(0)) for i, t in kept[:PER_WRITER]]
    return [dict(writer="b" + name, group=group, id=i, text=t) for i, t in cut]


def measure(text: str):
    from original import class_reading as cr
    from original.features.pipeline import feature_vector
    from original.rule_d.textprofile import vectorizers

    v = vectorizers()
    return cr.Paper(
        cr.pack(v["char"].profile(text)), cr.pack(v["masked"].profile(text)), feature_vector(text)
    )


_P: list = []
_BY: dict = {}
_GROUP: dict = {}


def _start(papers, by, group):
    _P[:], _ = papers, _BY.update(by)
    _GROUP.update(group)


def _trial(t) -> float:
    """t: (claimed writer, true writer, past papers, new paper)."""
    from original import class_reading as cr

    claimed, true, past, new = t
    pool = [w for w, g in _GROUP.items() if g == _GROUP[claimed] and w not in (claimed, true)]
    mates = [
        [_P[i] for i in sorted(_BY[w], key=lambda i: _h(f"c{w}{i}"))[:PAST]]
        for w in sorted(pool, key=lambda w: _h(claimed + "k" + w))[:CLASSMATES]
    ]
    return cr.read(_P[new], [_P[i] for i in past], mates).total


def trials(docs, by, group) -> list[tuple]:
    out = []
    for w, ix in by.items():
        ix = sorted(ix, key=lambda i: _h("o" + docs[i]["id"]))
        n_new = min(3, len(ix) - PAST)
        past = tuple(ix[n_new : n_new + PAST])
        out += [(w, w, past, i) for i in ix[:n_new]]
        others = sorted((o for o in by if o != w and group[o] == group[w]), key=lambda o: _h(w + o))
        for o in others[:5]:
            out.append((w, o, past, min(by[o], key=lambda i: _h(w + docs[i]["id"]))))
    return out


def report(tr, s, group) -> None:
    from original.class_reading import lines_for

    low, high = lines_for(CLASSMATES)
    for g in ("all", "teen", "adult"):
        ix = [i for i, t in enumerate(tr) if g in ("all", group[t[0]])]
        for who in ("own papers", "others' papers"):
            v = np.array([s[i] for i in ix if (tr[i][0] == tr[i][1]) == (who == "own papers")])
            if len(v):
                print(
                    f"{g:5s} {who:14s} n={len(v):4d}  reads like {np.mean(v >= high):.1%}  "
                    f"can't tell {np.mean((v >= low) & (v < high)):.1%}  "
                    f"reads less like {np.mean(v < low):.1%}"
                )


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("blogs", type=Path)
    a.add_argument("--part", choices=("build", "check"), default="build")
    a.add_argument("--writers", type=int, default=100, help="per age group")
    a.add_argument("--skip", type=int, default=0, help="writers per age group already used")
    a.add_argument("--jobs", type=int, default=4)
    o = a.parse_args()
    files = [f for f in o.blogs.glob("*.xml") if part_of("b" + f.name.split(".")[0]) == o.part]
    with ProcessPoolExecutor(o.jobs) as ex:
        found = [p for p in ex.map(writer_papers, sorted(files), chunksize=50) if p]
        docs = []
        for g in ("teen", "adult"):
            rank = sorted(
                (p for p in found if p[0]["group"] == g), key=lambda p: _h("pick" + p[0]["writer"])
            )
            docs += [d for p in rank[o.skip : o.skip + o.writers] for d in p]
        papers = list(ex.map(measure, [d["text"] for d in docs], chunksize=8))
    by = collections.defaultdict(list)
    for i, d in enumerate(docs):
        by[d["writer"]].append(i)
    group = {d["writer"]: d["group"] for d in docs}
    tr = trials(docs, by, group)
    with ProcessPoolExecutor(o.jobs, initializer=_start, initargs=(papers, dict(by), group)) as ex:
        scores = list(ex.map(_trial, tr, chunksize=10))
    print(f"{o.part}: {len(by)} writers, {len(tr)} readings")
    report(tr, scores, group)


if __name__ == "__main__":
    main()
