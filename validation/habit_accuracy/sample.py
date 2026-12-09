"""Draw marked places for people (or two independent labellers) to check.

For every habit whose counted places are quoted to teachers
(``original.evidence.LOCATABLE``), this picks places the engine counted in
papers from ``validation/corpus/`` and writes one line per place: the habit,
what one place is meant to be, the marked words and the passage around them
with the marked words in [[double brackets]].

Each item's id is built from the paper, the habit and the stored-text offsets,
which do not depend on the measurement version. So a label given once is
reused when the same place is marked again after a fix, and only new places
need labels.

Authors are split once, by name, into ``dev`` (used while fixing rules) and
``holdout`` (looked at only for the final before/after report), so a rule is
never tuned on the papers it is judged on. ``fresh`` and ``fresh3`` are later
sources of writers no rule was developed on (see FRESH_AUTHORS and
FRESH3_CORPUS).

    .venv/bin/python -m validation.habit_accuracy.sample --measurement v1 \\
        --split dev --per-habit 40 --out /tmp/items_v1_dev.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from original import evidence as ev
from original.features import feature_flags as ff

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "validation" / "corpus"

# Author of a corpus file, from its name. Files whose author is unknown or
# mixed (ai_, ghost_, fed_disputed_, fed_joint_) are left out.
_AUTHORS = {
    "burke": "burke",
    "douglass": "douglass",
    "paine": "paine",
    "lincoln": "lincoln",
    "fed_hamilton": "hamilton",
    "fed_madison": "madison",
    "fed_jay": "jay",
}
HOLDOUT_AUTHORS = frozenset({"lincoln", "madison", "seminary_03", "seminary_07", "seminary_10"})
# Writers never looked at while the rules were written (split ``fresh``): the
# public-domain authors of validation/public_authors/ who are not also in
# validation/corpus/. The holdout above was used once for the 2026-12-07
# report, so fixes made after it are judged on these instead. Their file
# names are "<author>/<file>", read from FRESH_CORPUS.
FRESH_CORPUS = ROOT / "validation" / "public_authors" / "corpus"
FRESH_AUTHORS = frozenset(
    {
        "augustine",
        "boethius",
        "chesterton",
        "edwards",
        "emerson",
        "james",
        "kempis",
        "mill",
        "newman",
        "thoreau",
    }
)
# Writers for split ``fresh3``: the ``fresh`` split was used up (rules were
# developed on items_fs3_fresh.jsonl and items_fs3_fresh2.jsonl), so the next
# check reads the Riddell-Juola participants' own earlier writing (CC0 1.0,
# validation/adversarial/corpus/riddell_juola/PROVENANCE.md): 65 present-day
# writers, many of them course essays that quote and cite sources, never read
# while the habit rules were written. Paper names are
# "riddell_juola/<participant>/<file>" and the author is "rj_<participant>".
FRESH3_CORPUS = ROOT / "validation" / "adversarial" / "corpus" / "riddell_juola" / "baselines"
FRESH3_PREFIX = "riddell_juola/"
# Split ``fresh5``: once fresh3's writers were used up for the strict
# confidence-word and source rules, the next check reads the eight
# public-domain authors fetched for the 2026-08 genre work
# (validation/genre_2026-08/corpus/: austen, cellini, doyle, franklin, grant,
# keller, twain, washington), never read while the habit rules were written.
# Paper names are "genre/<author>/<file>".
FRESH5_CORPUS = ROOT / "validation" / "genre_2026-08" / "corpus"
FRESH5_PREFIX = "genre/"
# Split ``fresh7``: the PAN 2020 cross-fandom fan fiction committed for the
# rebind study (validation/pan20_cross_fandom/corpus/: 12 present-day
# writers, 6 texts of 2,500 words each), never read while the habit rules
# were written. Casual modern prose, so it has the comma splices and "and
# ... and" runs the other unread sources lacked. Paper names are
# "pan20/<writer>/<file>" and the author is "p_<writer>".
FRESH7_CORPUS = ROOT / "validation" / "pan20_cross_fandom" / "corpus"
FRESH7_PREFIX = "pan20/"
# Split ``fresh8``: public-domain books fetched 2026-12-09 for this check
# (validation/habit_accuracy/corpus_fresh8/, PROVENANCE.md there), never read
# while the habit rules were written. "plain" is 9 novelists (comma splices,
# polysyndeton); "cites" is 10 essayists who quote and name sources, split by
# writer into a development half (rules may be fixed on it) and a judging
# half (read once, after the fixes). Paper names are
# "fresh8/<group>/<author>/<file>" and the author is "f8_<author>".
FRESH8_CORPUS = Path(__file__).resolve().parent / "corpus_fresh8"
FRESH8_PREFIX = "fresh8/"
FRESH8_CITES_DEV = frozenset({"arnold", "dewey", "macaulay", "russell", "stephen"})
# Split ``fresh9``: a second batch fetched the same way (corpus_fresh9/,
# PROVENANCE.md there), read once to judge the rules fixed on fresh8.
FRESH9_CORPUS = Path(__file__).resolve().parent / "corpus_fresh9"
FRESH9_PREFIX = "fresh9/"
# Split ``fresh10``: a third batch (corpus_fresh10/), read once to judge the
# rules fixed after fresh9.
FRESH10_CORPUS = Path(__file__).resolve().parent / "corpus_fresh10"
FRESH10_PREFIX = "fresh10/"
FRESH11_CORPUS = Path(__file__).resolve().parent / "corpus_fresh11"
FRESH11_PREFIX = "fresh11/"
# Split ``fresh12_plain``: twelve more novels (corpus_fresh12/), read once to
# judge the comma-splice rules fixed after fresh11.
FRESH12_CORPUS = Path(__file__).resolve().parent / "corpus_fresh12"
FRESH12_PREFIX = "fresh12/"
PAPERS_PER_AUTHOR = 8  # so one prolific author cannot dominate a habit
CONTEXT_CHARS = 220  # passage shown either side when the sentence is long


def author_of(name: str) -> str | None:
    if name.startswith(FRESH3_PREFIX):
        return "rj_" + name.split("/")[1]
    if name.startswith(FRESH5_PREFIX):
        return "g_" + name.split("/")[1]
    if name.startswith(FRESH7_PREFIX):
        return "p_" + name.split("/")[1]
    if name.startswith(FRESH8_PREFIX):
        return "f8_" + name.split("/")[2]
    if name.startswith(FRESH9_PREFIX):
        return "f9_" + name.split("/")[2]
    if name.startswith(FRESH10_PREFIX):
        return "f10_" + name.split("/")[2]
    if name.startswith(FRESH11_PREFIX):
        return "f11_" + name.split("/")[2]
    if name.startswith(FRESH12_PREFIX):
        return "f12_" + name.split("/")[2]
    if "/" in name:
        return name.split("/", 1)[0]
    if name.startswith("seminary_"):
        return "_".join(name.split("_")[:2])
    for prefix, author in _AUTHORS.items():
        if name.startswith(prefix + "_"):
            return author
    return None


def paper_path(name: str) -> Path:
    """Where a paper named in an item lives."""
    if name.startswith(FRESH3_PREFIX):
        return FRESH3_CORPUS / name[len(FRESH3_PREFIX) :]
    if name.startswith(FRESH5_PREFIX):
        return FRESH5_CORPUS / name[len(FRESH5_PREFIX) :]
    if name.startswith(FRESH7_PREFIX):
        return FRESH7_CORPUS / name[len(FRESH7_PREFIX) :]
    if name.startswith(FRESH8_PREFIX):
        return FRESH8_CORPUS / name[len(FRESH8_PREFIX) :]
    if name.startswith(FRESH9_PREFIX):
        return FRESH9_CORPUS / name[len(FRESH9_PREFIX) :]
    if name.startswith(FRESH10_PREFIX):
        return FRESH10_CORPUS / name[len(FRESH10_PREFIX) :]
    if name.startswith(FRESH11_PREFIX):
        return FRESH11_CORPUS / name[len(FRESH11_PREFIX) :]
    if name.startswith(FRESH12_PREFIX):
        return FRESH12_CORPUS / name[len(FRESH12_PREFIX) :]
    return (FRESH_CORPUS if "/" in name else CORPUS) / name


def papers(split: str) -> list[Path]:
    if split == "fresh3":
        return sorted(FRESH3_CORPUS.glob("*/*.txt"))
    if split == "fresh5":
        return sorted(FRESH5_CORPUS.glob("*/*.txt"))
    if split == "fresh7":
        return sorted(FRESH7_CORPUS.glob("pan20_*/*.txt"))
    if split == "fresh12_plain":
        return sorted(FRESH12_CORPUS.glob("plain/*/*.txt"))
    if split in ("fresh11_plain", "fresh11_cites"):
        return sorted(FRESH11_CORPUS.glob(split.split("_")[1] + "/*/*.txt"))
    if split in ("fresh10_plain", "fresh10_cites"):
        return sorted(FRESH10_CORPUS.glob(split.split("_")[1] + "/*/*.txt"))
    if split in ("fresh9_plain", "fresh9_cites"):
        return sorted(FRESH9_CORPUS.glob(split.split("_")[1] + "/*/*.txt"))
    if split == "fresh8_plain":
        return sorted(FRESH8_CORPUS.glob("plain/*/*.txt"))
    if split in ("fresh8_cites_dev", "fresh8_cites_judge"):
        dev = split == "fresh8_cites_dev"
        return [
            p
            for p in sorted(FRESH8_CORPUS.glob("cites/*/*.txt"))
            if (p.parent.name in FRESH8_CITES_DEV) == dev
        ]
    if split == "fresh":
        return [
            path
            for author in sorted(FRESH_AUTHORS)
            for path in sorted((FRESH_CORPUS / author).glob("*.txt"))
            if not path.name.startswith("_")
        ]
    out = []
    for path in sorted(CORPUS.glob("*.txt")):
        author = author_of(path.name)
        if author is None:
            continue
        if (author in HOLDOUT_AUTHORS) == (split == "holdout"):
            out.append(path)
    return out


def paper_name(path: Path) -> str:
    """A paper's name in items: the file name, or "<author>/<file>" for fresh writers."""
    if path.parent.parent == FRESH3_CORPUS:
        return f"{FRESH3_PREFIX}{path.parent.name}/{path.name}"
    if path.parent.parent == FRESH5_CORPUS:
        return f"{FRESH5_PREFIX}{path.parent.name}/{path.name}"
    if path.parent.parent.parent == FRESH12_CORPUS:
        return f"{FRESH12_PREFIX}{path.parent.parent.name}/{path.parent.name}/{path.name}"
    if path.parent.parent.parent == FRESH11_CORPUS:
        return f"{FRESH11_PREFIX}{path.parent.parent.name}/{path.parent.name}/{path.name}"
    if path.parent.parent.parent == FRESH10_CORPUS:
        return f"{FRESH10_PREFIX}{path.parent.parent.name}/{path.parent.name}/{path.name}"
    if path.parent.parent.parent == FRESH9_CORPUS:
        return f"{FRESH9_PREFIX}{path.parent.parent.name}/{path.parent.name}/{path.name}"
    if path.parent.parent.parent == FRESH8_CORPUS:
        return f"{FRESH8_PREFIX}{path.parent.parent.name}/{path.parent.name}/{path.name}"
    if path.parent.parent == FRESH7_CORPUS:
        return f"{FRESH7_PREFIX}{path.parent.name}/{path.name}"
    if path.parent.parent == FRESH_CORPUS:
        return f"{path.parent.name}/{path.name}"
    return path.name


def item_id(paper: str, code: str, start: int, end: int) -> str:
    key = f"{paper}|{code}|{start}|{end}".encode()
    return hashlib.sha256(key).hexdigest()[:16]


def passage(text: str, place: ev.Place) -> str:
    a = max(place.sentence_start, place.start - CONTEXT_CHARS)
    b = min(place.sentence_end, place.end + CONTEXT_CHARS)
    marked = text[place.start : place.end]
    shown = text[a : place.start] + "[[" + marked + "]]" + text[place.end : b]
    return (
        ("..." if a > place.sentence_start else "")
        + " ".join(shown.split())
        + ("..." if b < place.sentence_end else "")
    )


def draw(
    measurement: str,
    split: str,
    per_habit: int,
    seed: int,
    codes=None,
    per_author=None,
    exclude_papers=frozenset(),
) -> list[dict]:
    rng = random.Random(seed)
    by_author: dict[str, list[Path]] = {}
    for path in papers(split):
        if paper_name(path) in exclude_papers:
            continue
        by_author.setdefault(author_of(paper_name(path)), []).append(path)
    chosen = []
    for author in sorted(by_author):  # the same number of papers from every author
        rng.shuffle(by_author[author])
        chosen.extend(by_author[author][: per_author or PAPERS_PER_AUTHOR])
    pool: dict[str, list[dict]] = {}
    with ff.measuring(measurement):
        for path in chosen:
            text = path.read_text()
            name = paper_name(path)
            for code, spec in ev.LOCATABLE.items():
                if codes and code not in codes:
                    continue
                reading = ev.read_paper(text, code)
                if reading is None or not reading.places:
                    continue
                for place in reading.places:
                    pool.setdefault(code, []).append(
                        {
                            "id": item_id(name, code, place.start, place.end),
                            "code": code,
                            "what": spec.what,
                            "paper": name,
                            "author": author_of(name),
                            "start": place.start,
                            "end": place.end,
                            "marked": text[place.start : place.end],
                            "passage": passage(text, place),
                        }
                    )
    items = []
    for code in sorted(pool):
        places = pool[code]
        # Order by a hash of the item id, not a shuffle: a place marked under
        # two measurements gets the same rank in both, so a sample drawn after
        # a fix reuses as many labelled places as it can.
        places.sort(key=lambda p: hashlib.sha256(f"{seed}|{p['id']}".encode()).hexdigest())
        # Round-robin over authors so the sample is not one prolific author.
        by_author: dict[str, list[dict]] = {}
        for p in places:
            by_author.setdefault(p["author"], []).append(p)
        picked: list[dict] = []
        while len(picked) < per_habit and any(by_author.values()):
            for author in sorted(by_author):
                if by_author[author] and len(picked) < per_habit:
                    picked.append(by_author[author].pop())
        for p in picked:
            p["measurement"] = measurement
            p["marked_in_sample"] = len(places)
        items.extend(picked)
    return items


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--measurement", default="v1", choices=sorted(ff.MEASUREMENTS))
    ap.add_argument(
        "--split",
        default="dev",
        choices=[
            "dev",
            "holdout",
            "fresh",
            "fresh3",
            "fresh5",
            "fresh7",
            "fresh8_plain",
            "fresh8_cites_dev",
            "fresh8_cites_judge",
            "fresh9_plain",
            "fresh9_cites",
            "fresh10_plain",
            "fresh10_cites",
            "fresh11_plain",
            "fresh11_cites",
            "fresh12_plain",
        ],
    )
    ap.add_argument("--per-habit", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--code", action="append", help="only these habits (repeatable)")
    ap.add_argument("--papers-per-author", type=int, default=PAPERS_PER_AUTHOR)
    ap.add_argument(
        "--exclude-papers-in",
        action="append",
        default=[],
        help="items file whose papers are left out, so a re-check reads unseen papers",
    )
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    seen = set()
    for path in args.exclude_papers_in:
        with open(path) as fh:
            seen.update(json.loads(line)["paper"] for line in fh if line.strip())
    items = draw(
        args.measurement,
        args.split,
        args.per_habit,
        args.seed,
        args.code,
        args.papers_per_author,
        frozenset(seen),
    )
    with open(args.out, "w") as fh:
        for item in items:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    print(f"{len(items)} places for {len({i['code'] for i in items})} habits -> {args.out}")


if __name__ == "__main__":
    main()
