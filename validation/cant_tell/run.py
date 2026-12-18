"""How often the teacher's reading says "Can't tell", before and after the
Can't-tell triggers (original/evidence.py ``cant_tell_triggers``).

    .venv/bin/python -m validation.cant_tell.run cells --jobs 4 --out validation/cant_tell/cells_2026-12-12.json
    .venv/bin/python -m validation.cant_tell.run g9p --out validation/cant_tell/g9p_2026-12-12.json

NOT STUDENT WRITING. Published prose, synthetic seminary papers and adult
study participants. Nothing here is a rate a teacher may be shown.

cells
    The pseudo-students of validation/length_match/ (validation/corpus/, the
    first 3 x B words of an author are 3 past papers of B words, the rest cut
    into new papers of L words; no word on both sides, no randomness), scored
    by ``score()`` with ScoringConfig() defaults (no peer model, typicality
    off: the pilot's deviation bands). Each trial's reading is computed twice
    from the same numbers: "before" without word counts (the reading as it was
    on 2026-12-10) and "after" with them. Writers are split as in
    validation/fs3_thresholds/: hold-out lincoln, fed_madison, seminary_07,
    seminary_10; every other author is derivation. The short-paper floor
    was chosen on derivation rows only; hold-out rows only report.

g9p
    The recorded G9P trials (validation/proxy_band_rates.json, the pilot's own
    scoring path; 3 past papers of about 400-600 words). The triggers depend
    only on word counts, so "after" is computed from each record's verdict
    and the files' body word counts. A trigger can only turn a reading into
    Can't tell, never into consistent or different.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original import evidence as ev  # noqa: E402
from original.quantum.length_match import body_word_count  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from validation.length_match import run as lm  # noqa: E402
from validation.opportunity_mask.run import AUTHORS, IMPOSTOR_PER_PAIR, _words  # noqa: E402

N_PAST = 3
MAX_NEW = 8
HOLDOUT = {"lincoln", "fed_madison", "seminary_07", "seminary_10"}
EQUAL_CELLS = [(150, 150), (200, 200), (250, 250), (300, 300), (350, 350), (400, 400), (600, 600), (1200, 1200)]
MISMATCH_CELLS = [(1200, 300), (1200, 600), (600, 300), (1200, 900), (1200, 400)]
CELLS = EQUAL_CELLS + MISMATCH_CELLS
CORPUS = _ROOT / "validation" / "corpus"


def _split(words: list[str], base: int, new: int) -> tuple[list[str], list[str]]:
    cut = N_PAST * base
    past = [" ".join(words[i : i + base]) for i in range(0, cut, base)]
    rest = words[cut:]
    probes = [" ".join(rest[i : i + new]) for i in range(0, len(rest) - new + 1, new)]
    if len(probes) > MAX_NEW:
        step = len(probes) / MAX_NEW
        probes = [probes[int(k * step)] for k in range(MAX_NEW)]
    return past, probes


def _material(base: int, new: int) -> dict:
    out = {}
    for author in AUTHORS:
        words = _words(CORPUS, author)
        if len(words) < N_PAST * base + IMPOSTOR_PER_PAIR * new:
            continue
        out[author] = _split(words, base, new)
    return out


def _reading(res, past_vecs, paper_words, past_words, with_words: bool) -> dict:
    detail = ev.range_detail(res.feature_vector, past_vecs)
    return ev.reading(
        res.recommendation.action,
        detail,
        thin_baseline=False,
        deviation=float(res.authorship.deviation_score),
        approved=N_PAST,
        paper_words=paper_words if with_words else None,
        past_words=past_words if with_words else None,
    )


def run_cell(base: int, new: int) -> list[dict]:
    material = _material(base, new)
    rows = []
    for author, (past, probes) in material.items():
        state = lm._state(author, past)
        past_vecs = [lm._vectorise(t) for t in past]
        past_words = [body_word_count(t) for t in past]
        trials = [("own", author, t) for t in probes]
        for other, (_p, other_probes) in material.items():
            if other != author:
                trials += [("other", other, t) for t in other_probes[:IMPOSTOR_PER_PAIR]]
        for kind, writer, text in trials:
            vec, fd = lm._features(text)
            res = quantum_score(
                state=state,
                submission_vector=vec,
                feature_dict=fd,
                n_tokens=len(text.split()),
                scoring_config=ScoringConfig(),
            )
            res.feature_vector = vec
            pw = body_word_count(text)
            before = _reading(res, past_vecs, pw, past_words, False)
            after = _reading(res, past_vecs, pw, past_words, True)
            rows.append(
                {
                    "cell": f"{base}/{new}",
                    "split": "holdout" if author in HOLDOUT else "derivation",
                    "claimed": author,
                    "writer": writer,
                    "kind": kind,
                    "action": res.recommendation.action,
                    "deviation": round(float(res.authorship.deviation_score), 4),
                    "paper_words": pw,
                    "past_words": past_words,
                    "before": before["verdict"],
                    "after": after["verdict"],
                    "triggers": [c["code"] for c in after["cant_tell"] if c["code"] != "middle_zone"],
                }
            )
    return rows


def _share(k: int, n: int) -> float | None:
    return round(k / n, 4) if n else None


def summarise(rows: list[dict]) -> dict:
    """Per kind: n; Can't tell share; and among the rest, consistent and
    different shares. For own papers "different" among the rest is the
    honest false flag; for other writers "consistent" is the miss."""
    out: dict = {}
    for kind in ("own", "other", "ai"):
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        cell = {"n": len(rs)}
        for when in ("before", "after"):
            ct = sum(r[when] == "inconclusive" for r in rs)
            rest = [r for r in rs if r[when] != "inconclusive"]
            cell[when] = {
                "cant_tell": _share(ct, len(rs)),
                "consistent": sum(r[when] == "consistent" for r in rs),
                "different": sum(r[when] == "different" for r in rs),
                "answered": len(rest),
                "different_among_answered": _share(
                    sum(r[when] == "different" for r in rest), len(rest)
                ),
                "consistent_among_answered": _share(
                    sum(r[when] == "consistent" for r in rest), len(rest)
                ),
                "different_of_all": _share(sum(r[when] == "different" for r in rs), len(rs)),
            }
        out[kind] = cell
    return out


def by_group(rows: list[dict], *keys: str) -> dict:
    groups = defaultdict(list)
    for r in rows:
        groups[" ".join(str(r[k]) for k in keys)].append(r)
    return {g: summarise(v) for g, v in sorted(groups.items())}


def cells(jobs: int, out: Path) -> int:
    rows: list[dict] = []
    for base, new in CELLS:
        material = _material(base, new)
        texts = [t for p, q in material.values() for t in p + q]
        lm.warm_cache(texts, jobs)
        rows += run_cell(base, new)
        print(f"cell {base}/{new}: {len(rows)} rows so far", flush=True)
    report = {
        "student_writing": False,
        "corpus": "validation/corpus (published prose and synthetic seminary papers)",
        "past_papers": N_PAST,
        "short_floor": ev.CANT_TELL_MIN_WORDS,
        "length_ratio": ev.CANT_TELL_LENGTH_RATIO,
        "by_split_cell": by_group(rows, "split", "cell"),
        "by_split": by_group(rows, "split"),
        "rows": rows,
    }
    out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report["by_split"], indent=1))
    return 0


def g9p(out: Path) -> int:
    rec = json.loads((_ROOT / "validation" / "proxy_band_rates.json").read_text(encoding="utf-8"))
    man = json.loads((_ROOT / "validation" / "proxy_bands" / "manifest.json").read_text("utf-8"))
    words: dict[str, int] = {}

    def wc(rel: str) -> int:
        if rel not in words:
            words[rel] = body_word_count((_ROOT / rel).read_text(encoding="utf-8"))
        return words[rel]

    rows = []
    for r in rec["records"]:
        past = [wc(p) for p in man["writers"][r["writer"]]["past"]]
        trig = ev.cant_tell_triggers(
            thin_baseline=False, approved=N_PAST, floor=N_PAST, paper_words=wc(r["paper"]),
            past_words=past,
        )
        before = r["verdict"]
        rows.append(
            {
                **{k: r[k] for k in ("split", "kind", "writer", "pool", "action")},
                "paper_words": wc(r["paper"]),
                "past_words": past,
                "before": before,
                "after": "inconclusive" if trig else before,
                "triggers": [t["code"] for t in trig],
            }
        )
    report = {
        "student_writing": False,
        "source": "validation/proxy_band_rates.json (date " + str(rec.get("date")) + ")",
        "short_floor": ev.CANT_TELL_MIN_WORDS,
        "length_ratio": ev.CANT_TELL_LENGTH_RATIO,
        "by_split": by_group(rows, "split"),
        "triggers_holdout": {
            k: sum(k in r["triggers"] for r in rows if r["split"] == "holdout")
            for k in ("short_paper", "much_shorter")
        },
        "rows": rows,
    }
    out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("by_split", "triggers_holdout")}, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("cells", "g9p"))
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    return cells(a.jobs, a.out) if a.what == "cells" else g9p(a.out)


if __name__ == "__main__":
    raise SystemExit(main())
