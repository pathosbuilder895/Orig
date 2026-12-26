"""PELIC writing-class texts as real classes: loader, near-copy filter, trials.

PELIC (Juffs, Han and Naismith, University of Pittsburgh English Language
Institute, CC BY-NC-ND 4.0) is never copied into the repository: the loader reads
the four CSV files from a folder given on the command line, and texts stay in
memory. Rules are in ``README_pelic.md`` and were written before any result.
"""

from __future__ import annotations

import collections
import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from original.near_copies import SAME_PAPER, shared_share, word_runs

SALT = "pelic-v1"
MIN_WORDS, MAX_WORDS = 300, 1500
MIN_TEXTS = 4  # in one section, for a student to take part
N_PAST = 3
MATE_MIN, MATE_MAX = 2, 5
RARE = 50  # a three-word run in at most this many texts proposes a near-copy pair
_CUT = re.compile(rf"\s*(?:\S+\s*){{0,{MAX_WORDS}}}")


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def half_of(section: str) -> int:
    return int(_h(f"{SALT}:{section}"), 16) % 2


@dataclass(frozen=True)
class Text:
    answer_id: str
    student: str
    question: str
    section: str
    level: str
    date: str
    words: int  # whole text, before the cut
    text: str  # cut to MAX_WORDS words

    @property
    def order(self) -> tuple[str, str]:
        return (self.date, _h(f"{SALT}:{self.answer_id}"))


@dataclass(frozen=True)
class PTrial:
    claimed: str
    true_writer: str
    kind: str  # "own" or "other"
    past: tuple[str, ...]  # answer ids of the claimed student
    new: str  # answer id of the true writer
    section: str
    level: str
    same_question: bool  # the other text answers the new paper's question
    mates: tuple[tuple[str, ...], ...]  # answer ids per classmate


def _rows(folder: Path, name: str):
    csv.field_size_limit(10**9)
    with open(folder / f"{name}.csv", newline="", encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


def load_texts(folder: Path) -> tuple[list[Text], dict]:
    """Writing-class first versions of 300+ words, one per question per student
    (the earliest), cut to the first 1,500 words."""
    folder = Path(folder)
    course = {r["course_id"]: r for r in _rows(folder, "course")}
    counts = collections.Counter()
    best: dict[tuple[str, str], Text] = {}
    for r in _rows(folder, "answer"):
        counts["answers"] += 1
        c = course.get(r["course_id"])
        if c is None or c["class_id"] != "w":
            continue
        counts["writing_class"] += 1
        if r["version"] != "1":
            continue
        counts["first_version"] += 1
        n = len(r["text"].split())
        if n < MIN_WORDS:
            continue
        counts["300_words"] += 1
        t = Text(
            r["answer_id"],
            r["anon_id"],
            r["question_id"],
            r["course_id"],
            c["level_id"],
            r["created_date"],
            n,
            _CUT.match(r["text"]).group(0).strip(),
        )
        key = (t.student, t.question)
        if key not in best or t.order < best[key].order:
            best[key] = t
    texts = sorted(best.values(), key=lambda t: t.order)
    counts["one_per_question"] = len(texts)
    counts["cut_to_1500"] = sum(t.words > MAX_WORDS for t in texts)
    return texts, dict(counts)


def drop_near_copies(texts: list[Text]) -> tuple[list[Text], dict]:
    """65% or more of the shorter text's three-word runs shared: within a student
    the later one goes; shared between students both go."""
    runs = [word_runs(t.text) for t in texts]
    seen: dict[int, list[int]] = collections.defaultdict(list)
    for i, r in enumerate(runs):
        for x in r:
            seen[x].append(i)
    pairs = set()
    for i, r in enumerate(runs):
        cand = collections.Counter(j for x in r if len(seen[x]) <= RARE for j in seen[x] if j > i)
        for j in cand:
            if shared_share(runs[i], runs[j]) >= SAME_PAPER:
                pairs.add((i, j))
    drop, within, across = set(), 0, 0
    for i, j in sorted(pairs):  # texts are in date order, so i is the earlier
        if texts[i].student == texts[j].student:
            within += 1
            drop.add(j)
        else:
            across += 1
            drop.update((i, j))
    kept = [t for k, t in enumerate(texts) if k not in drop]
    return kept, {"pairs_same_student": within, "pairs_two_students": across, "dropped": len(drop)}


def _by_section(texts: list[Text]) -> dict[str, dict[str, list[Text]]]:
    out: dict = collections.defaultdict(lambda: collections.defaultdict(list))
    for t in texts:
        out[t.section][t.student].append(t)
    for sec in out.values():
        for ts in sec.values():
            ts.sort(key=lambda t: t.order)
    return out


def build_trials(
    texts: list[Text], n_past: int = N_PAST, half: int = 0
) -> tuple[list[PTrial], dict]:
    """One own and one other trial per taking-part student per section of ``half``
    (0, the open half, unless the closed half is run on purpose). A student seen in
    half 0 is left out of half 1 entirely: as writer, other writer and classmate."""
    secs = _by_section(texts)
    half0 = sorted(s for s in secs if half_of(s) == 0)
    half1 = sorted(s for s in secs if half_of(s) == 1)
    seen0 = {w for s in half0 for w in secs[s]}
    trials: list[PTrial] = []
    for s in half0 if half == 0 else half1:
        sec = secs[s] if half == 0 else {w: ts for w, ts in secs[s].items() if w not in seen0}
        if not sec:
            continue
        level = next(iter(sec.values()))[0].level
        mates_of = {w: ts for w, ts in sec.items() if len(ts) >= MATE_MIN}
        for w in sorted(sec):
            ts = sec[w]
            if len(ts) < max(MIN_TEXTS, n_past + 1):
                continue
            past, new = ts[:n_past], ts[-1]
            pool = sorted((o for o in mates_of if o != w), key=lambda o: _h(f"{SALT}:o:{w}:{o}"))
            if not pool:
                continue
            on_q = [o for o in pool if any(t.question == new.question for t in mates_of[o])]
            other = (on_q or pool)[0]
            o_text = (
                next(t for t in mates_of[other] if t.question == new.question)
                if on_q
                else mates_of[other][-1]
            )
            for kind, true, nt in (("own", w, new), ("other", other, o_text)):
                mates = tuple(
                    tuple(t.answer_id for t in mates_of[o][:MATE_MAX])
                    for o in sorted(mates_of)
                    if o not in (w, true)
                )
                trials.append(
                    PTrial(
                        w,
                        true,
                        kind,
                        tuple(t.answer_id for t in past),
                        nt.answer_id,
                        s,
                        level,
                        bool(on_q),
                        mates,
                    )
                )

    def taking_part(sections, skip=frozenset()):
        return {
            w
            for s in sections
            for w, ts in secs[s].items()
            if len(ts) >= MIN_TEXTS and w not in skip
        }

    p0, p1 = taking_part(half0), taking_part(half1, seen0)
    counts = {
        "sections_half0": len(half0),
        "sections_half1": len(half1),
        "students_half0": len(p0),
        "students_half1_closed": len(p1),
        "sections_half0_with_students": sum(
            any(len(ts) >= MIN_TEXTS for ts in secs[s].values()) for s in half0
        ),
        "sections_half1_with_students": sum(
            any(len(ts) >= MIN_TEXTS and w not in seen0 for w, ts in secs[s].items()) for s in half1
        ),
        "trials": len(trials),
    }
    return trials, counts


def cross_section_students(texts: list[Text]) -> int:
    """Students with 4+ texts overall but no section holding 4 of them."""
    per = collections.defaultdict(list)
    for t in texts:
        per[t.student].append(t)
    secs = _by_section(texts)
    inside = {w for sec in secs.values() for w, ts in sec.items() if len(ts) >= MIN_TEXTS}
    return sum(len(ts) >= MIN_TEXTS and w not in inside for w, ts in per.items())
