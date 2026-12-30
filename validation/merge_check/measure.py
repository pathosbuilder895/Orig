"""Measure one copy of the code against the answer keys and the saved papers.

    python -m validation.merge_check.measure out.json [--essays FOLDER]

``run.py`` calls this twice, once for main and once for the change, and
compares the two files. Three things are measured (README.md):

* ``mistakes``: for every habit, the places a reader marked that the program
  missed, and the places it marked wrongly.
* ``agreement``: for every whole-paper habit, how closely it ranks papers the
  way an independent count does.
* ``writers``: how far each paper reads from three past papers by its own
  writer and by other writers.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

VALIDATION = Path(__file__).resolve().parents[1]
#: Starts the line for a paper the program could not read.
STOPPED = "stopped with an error on"
#: Papers per author for the whole-paper habits: enough to rank, about a minute.
WHOLE_PAPERS_PER_AUTHOR = 3
#: Hand-checked places read again for each habit.
PLACES_PER_HABIT = 40
CITED = ("cited_blind", "cited_blind2", "cited_blind3")
CITED_LABELS = ("missed", "added", "verbs_missed", "verbs_added")
#: Essay marks with no counter behind them (school-papers/study/GUIDE2.md).
NOT_COUNTED = frozenset({"run_on", "comma_list", "sentence_ends", "adjectives", "adverbs"})

Mistakes = list[tuple[str, str]]  # (habit, "missed|wrong paper: words")


def _as_on_the_pilot() -> None:
    """The pilot runs without sentence-transformers; measure with the same fallback.

    Called in the program's own processes, never on import, so a test that
    imports this file does not lose the library.
    """
    sys.modules.setdefault("sentence_transformers", None)


def _places(text: str, code: str) -> list[tuple[int, int]] | None:
    """Where the program marks the habit; None when it stops with an error."""
    from original import evidence

    try:
        reading = evidence.read_paper(text, code)
    except Exception:  # noqa: BLE001 - any error means a teacher gets no reading
        return None
    return [(p.start, p.end) for p in (reading.places if reading else None) or ()]


# ── Places a reader marked ───────────────────────────────────────────────────


def _key_file(path: str, folder: str, measurement: str) -> Mistakes:
    """Papers keyed as {paper: {habit: expected, arguable}}: the unread sets
    and the student essays."""
    from original.features import feature_flags as ff
    from validation.answer_key.unread.run import _overlap, _span

    out: Mistakes = []
    with ff.measuring(measurement):
        for paper, habits in json.loads(Path(path).read_text(encoding="utf-8")).items():
            text = (Path(folder) / f"{paper}.txt").read_text(encoding="utf-8")
            for code, marks in habits.items():
                if code in NOT_COUNTED:
                    continue
                free = _places(text, code)
                if free is None:
                    out.append((code, f"{STOPPED} {paper}"))
                    continue
                for quote, nth, _why in marks["expected"]:
                    want = _span(text, quote, nth)
                    hit = next((p for p in free if _overlap(p, want)), None)
                    if hit is None:
                        out.append((code, f"missed {paper}: {quote}"))
                    else:
                        free.remove(hit)
                either_way = [_span(text, q, n) for q, n, _why in marks["arguable"]]
                out += [
                    (code, f"wrong {paper}: {text[a:b]}")
                    for a, b in free
                    if not any(_overlap((a, b), other) for other in either_way)
                ]
    return out


def _school_paper(paper: str) -> Mistakes:
    from original import evidence
    from original.features import feature_flags as ff
    from validation.habit_answer_key import run as hk

    habits = json.loads((hk.HERE / "answer_key.json").read_text(encoding="utf-8"))["papers"][paper]
    text = (hk.HERE / "papers" / f"{paper}.txt").read_text(encoding="utf-8")
    out: Mistakes = []
    with ff.measuring("fs3"):
        for code in evidence.LOCATABLE:
            r = hk.check_habit(text, code, habits.get(code, {}))
            out += [(code, f"missed {paper}: {m['text']}") for m in r.missed]
            out += [(code, f"wrong {paper}: {words}") for words in r.extra]
            out += [(code, f"wrong {paper}: length of {d['sentence']}") for d in r.word_count_diffs]
    return out


def _source_sentences(name: str, file: str) -> Mistakes:
    from validation.source_sentences import run as ss

    marked = json.loads((ss.HERE / f"{name}.json").read_text(encoding="utf-8"))[file]
    path = ss._path(name, file)
    got = ss.compare(path.read_text(encoding="utf-8"), marked, ss.places(path))
    return [
        ("source_integration_style", f"{kind} {file}: {s}")
        for kind in ("missed", "wrong")
        for s in got[kind]
    ]


def _cited_paper(folder: str, name: str) -> Mistakes:
    from validation.habit_answer_key.cited_blind import run as cb

    where = cb.HERE.parent / folder
    keys = json.loads((where / "key.json").read_text(encoding="utf-8"))
    out: Mistakes = []
    diff = cb.differences(name, where, keys)
    for label in CITED_LABELS:
        kind = "missed" if "missed" in label else "wrong"
        habit = "citing verbs" if "verbs" in label else "citations"
        out += [(habit, f"{kind} {name}: {what}") for what in diff[label]]
    values = cb.measure(name, where)["values"]
    for code in cb.CODES:
        want, got = keys[name]["values"][code], values[code]
        right = got is None if want is None else got is not None and abs(got - want) < cb.TOLERANCE
        if not right:
            out.append((code, f"wrong {name}: the reading"))
    return out


def _labelled_paper(name: str, items: list[tuple[str, int, int, str]]) -> Mistakes:
    """Places people judged right ("yes") or wrong ("no") in published writing."""
    from original.features import feature_flags as ff
    from validation.habit_accuracy.sample import paper_path

    text = paper_path(name).read_text(encoding="utf-8")
    out: Mistakes = []
    places: dict[str, list[tuple[int, int]]] = {}  # none where it stopped
    with ff.measuring("fs3"):
        for code, a, b, label in items:
            if code not in places:
                found = _places(text, code)
                if found is None:
                    out.append((code, f"{STOPPED} {name}"))
                places[code] = found or []
            marked = any(x < b and a < y for x, y in places[code])
            if marked != (label == "yes"):
                kind = "missed" if label == "yes" else "wrong"
                out.append((code, f"{kind} {name}: {' '.join(text[a:b].split())}"))
    return out


def _labelled_jobs() -> list[tuple]:
    from validation.habit_accuracy.sample import paper_path
    from validation.habit_accuracy.score import load_key

    folder = VALIDATION / "habit_accuracy"
    key = load_key(str(folder / "key.jsonl"))
    by_paper: dict[str, dict[str, tuple]] = defaultdict(dict)
    for file in sorted((folder / "results").glob("items_fs3_*.jsonl")):
        for line in file.read_text(encoding="utf-8").splitlines():
            i = json.loads(line)
            if key.get(i["id"]) in ("yes", "no"):
                by_paper[i["paper"]][i["id"]] = (i["code"], i["start"], i["end"], key[i["id"]])
    chosen = _enough(
        {
            name: (len(paper_path(name).read_text(encoding="utf-8").split()), list(items.values()))
            for name, items in by_paper.items()
        }
    )
    return [(_labelled_paper, name, list(by_paper[name].values())) for name in chosen]


def _enough(papers: dict[str, tuple[int, list[tuple]]]) -> list[str]:
    """The fewest words that still give every habit PLACES_PER_HABIT places.

    All 1,390 papers hold over two million words, too slow for a pull request.
    The choice depends on the committed marks alone, so it is the same papers
    each time."""
    need = {i[0]: PLACES_PER_HABIT for _, items in papers.values() for i in items}
    left, chosen = dict(papers), []

    def worth(name: str) -> float:
        words, items = left[name]
        got = Counter(i[0] for i in items)
        return sum(min(n, need[c]) for c, n in got.items()) / words

    while left:
        best = max(sorted(left), key=worth)
        if worth(best) == 0:
            break
        chosen.append(best)
        for code, *_ in left.pop(best)[1]:
            need[code] = max(0, need[code] - 1)
    return chosen


def place_jobs(essays: Path | None) -> dict[str, list[tuple]]:
    """{group: [(function, arguments...)]}. A group is compared as one body."""
    from validation.answer_key.unread import run as unread
    from validation.source_sentences import run as ss

    hk = VALIDATION / "habit_answer_key"
    school = json.loads((hk / "answer_key.json").read_text(encoding="utf-8"))["papers"]
    sets = [(str(unread.HERE / s / "answer_key.json"), str(unread.HERE / s)) for s in unread.SETS]
    jobs = {
        "answer key": [(_key_file, *s, "fs3") for s in sets]
        + [(_school_paper, p) for p in school]
        + [
            (_source_sentences, name, file)
            for name in ss.SETS
            for file in json.loads((ss.HERE / f"{name}.json").read_text(encoding="utf-8"))
        ]
        + [
            (_cited_paper, folder, name)
            for folder in CITED
            for name in json.loads((hk / folder / "key.json").read_text(encoding="utf-8"))
        ],
        "answer key, standard counting": [(_key_file, *s, "v1") for s in sets],
        "hand-checked places": _labelled_jobs(),
    }
    if essays is not None:
        jobs["student essays"] = [
            (_key_file, str(f), str(essays / f.name.split("_")[0]), "fs3")
            for f in sorted((essays / "out").glob("r[0-9]_[A-Z]_[0-9].json"))
        ]
        if not jobs["student essays"]:
            raise FileNotFoundError(f"no marked essays in {essays}/out")
    return jobs


# ── Whole-paper habits ───────────────────────────────────────────────────────


def agreement() -> dict[str, float]:
    from validation.habit_accuracy import whole_paper

    rows = whole_paper.run("fs3", per_author=WHOLE_PAPERS_PER_AUTHOR)
    return {r["code"]: r["rho_vs_reference"] for r in rows if r["rho_vs_reference"] is not None}


# ── Telling writers apart ────────────────────────────────────────────────────


def writer_trials() -> tuple[dict[str, list[str]], list[tuple[str, str, str]]]:
    """({writer: past papers}, [(writer, own|other|ai, paper)]).

    Only the ``derivation`` writers of the proxy set: its hold-out stays shut.
    Every new paper of a pool is read against every writer of that pool."""
    book = json.loads((VALIDATION / "proxy_bands" / "manifest.json").read_text(encoding="utf-8"))
    who = {w: d for w, d in book["writers"].items() if d["split"] == "derivation"}
    new = {(t["by"], t["paper"]) for t in book["trials"] if t["kind"] == "own" and t["by"] in who}
    trials = [
        (w, "own" if by == w else "other", paper)
        for w, d in who.items()
        for by, paper in sorted(new)
        if who[by]["pool"] == d["pool"]
    ]
    trials += [
        (t["writer"], "ai", t["paper"])
        for t in book["trials"]
        if t["kind"] == "ai" and t["writer"] in who
    ]
    return {w: d["past"] for w, d in who.items()}, trials


def _extract(text: str):
    from validation.fs3_thresholds import run as study

    return study._extract((study.MEASUREMENT, text))


def writers(pool: ProcessPoolExecutor) -> list[dict]:
    """One row per trial, scored with the repaired counting the pilot uses."""
    from validation.fs3_thresholds import run as study

    # Each paper is scored against every writer; count its places once.
    study.opportunity_counts = functools.lru_cache(maxsize=None)(study.opportunity_counts)
    past, trials = writer_trials()
    names = sorted({p for ps in past.values() for p in ps} | {p for _, _, p in trials})
    text = {n: (VALIDATION.parent / n).read_text(encoding="utf-8") for n in names}
    for key, vector, features, unmeasured in pool.map(_extract, text.values(), chunksize=4):
        study._CACHE[key] = (vector, features, unmeasured)
        # The study's states hold the standard vector too; no fs3 score reads it.
        study._CACHE["v1", key[1]] = (vector, features, [])
    states = {w: study._fs3_state(w, [text[p] for p in ps]) for w, ps in past.items()}
    rows = []
    for w, kind, paper in trials:
        words = len(text[paper].split())
        distance, action = study._score_fs3(states[w], text[paper], words)
        rows.append(
            {
                "writer": w,
                "kind": kind,
                "paper": Path(paper).name,
                "distance": distance,
                "flagged": action in study.FLAG_ACTIONS,
            }
        )
    return rows


def _run(job: tuple) -> Mistakes:
    return job[0](*job[1:])


def _names() -> dict[str, str]:
    """The habits' names as teachers see them."""
    from original.explainer import plain_names
    from original.features import feature_flags as ff

    with ff.measuring("fs3"):
        return plain_names()


def measure(essays: Path | None = None, jobs: int | None = None) -> dict:
    groups = place_jobs(essays)
    with ProcessPoolExecutor(jobs or os.cpu_count(), initializer=_as_on_the_pilot) as pool:
        whole = pool.submit(agreement)
        running = {g: [pool.submit(_run, j) for j in js] for g, js in groups.items()}
        rows = writers(pool)
        mistakes: dict[str, dict[str, list[str]]] = {}
        for group, results in running.items():
            habits: dict[str, list[str]] = defaultdict(list)
            for r in results:
                for habit, what in r.result():
                    habits[habit].append(what)
            mistakes[group] = {h: sorted(w) for h, w in sorted(habits.items())}
        return {
            "names": _names(),
            "mistakes": mistakes,
            "agreement": whole.result(),
            "writers": rows,
        }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--essays", type=Path)
    ap.add_argument("--jobs", type=int)
    args = ap.parse_args(argv)
    _as_on_the_pilot()
    result = measure(args.essays, args.jobs)
    args.out.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
