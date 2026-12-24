"""Whole-paper habits: does each number measure what its name says?

Habits with no quoted examples (average word length, sentence-opening
variety, ...) cannot be checked place by place. Each is checked three ways
on the dev papers instead:

1. Against a reference: an independent implementation of the habit's plain
   definition (``reference_*.py``, written from the definition alone, without
   reading the engine's code). The engine's raw value must rank papers the
   same way (Spearman rho >= 0.90) and, where the units are the same, agree
   closely (median relative difference reported).
2. Not stuck: the engine's raw value may sit on one constant (its "nothing to
   measure" value) on at most 10% of papers long enough to measure it.
3. Not just length: |Spearman rho| with the paper's word count is reported, so
   a habit that only restates paper length is visible.

    .venv/bin/python -m validation.habit_accuracy.whole_paper --measurement fs3
"""

from __future__ import annotations

import argparse
import importlib
import json
import pkgutil
from collections import Counter
from pathlib import Path

import numpy as np

from original.features import feature_flags as ff
from original.features.opportunity import OPPORTUNITY_FEATURES, opportunity_counts
from original.features.pipeline import extract_raw_features
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

from .sample import author_of, papers

RHO_BAR = 0.90
STUCK_BAR = 0.10
MIN_WORDS = 250
#: Fewer measured papers than this and a habit is reported, not judged.
MIN_MEASURED = 10


def references() -> dict[str, dict]:
    """``{code: {"fn": text -> float | None, "same_units": bool}}`` from every
    ``validation/habit_accuracy/reference_*.py`` module's ``REFERENCES``."""
    out: dict[str, dict] = {}
    here = Path(__file__).parent
    for info in pkgutil.iter_modules([str(here)]):
        if info.name.startswith("reference_"):
            mod = importlib.import_module(f"{__package__}.{info.name}")
            out.update(mod.REFERENCES)
    return out


def _spearman(a, b) -> float | None:
    """Rank correlation; tied values share the average of their ranks."""

    def ranks(x):
        _, group, count = np.unique(x, return_inverse=True, return_counts=True)
        return (np.cumsum(count) - (count - 1) / 2)[group]

    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 5 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return None
    return float(np.corrcoef(ranks(a), ranks(b))[0, 1])


def dev_papers(per_author: int = 10, seed: int = 20261207) -> list[Path]:
    import random

    rng = random.Random(seed)
    by: dict[str, list[Path]] = {}
    for p in papers("dev"):
        by.setdefault(author_of(p.name), []).append(p)
    out = []
    for a in sorted(by):
        rng.shuffle(by[a])
        out.extend(by[a][:per_author])
    return out


def run(measurement: str, codes=None, per_author: int = 10) -> list[dict]:
    refs = references()
    chosen = dev_papers(per_author)
    rows: dict[str, dict[str, list]] = {}
    with ff.measuring(measurement):
        for path in chosen:
            text = path.read_text()
            prose, _ = preprocess(text)
            words = TextDoc(prose).word_count
            if words < MIN_WORDS:
                continue
            raw = extract_raw_features(text)
            # A paper with nothing to measure for a habit (no citations, too few
            # paragraphs...) returns a placeholder the opportunity mask leaves
            # out of a score; leave it out of this check too, and report how
            # often it happens instead of counting it as "stuck".
            opp = opportunity_counts(text)
            for code in codes or refs:
                if code not in raw:
                    continue
                spec = OPPORTUNITY_FEATURES.get(code)
                row = rows.setdefault(
                    code, {"engine": [], "ref": [], "length": [], "unmeasured": 0, "seen": 0}
                )
                row["seen"] += 1
                if spec is not None and opp[code] < spec.floor:
                    row["unmeasured"] += 1
                    continue
                ref = refs.get(code)
                r = ref["fn"](text) if ref else None
                row["engine"].append(float(raw[code]))
                row["ref"].append(None if r is None else float(r))
                row["length"].append(words)
    out = []
    for code, v in sorted(rows.items()):
        eng = v["engine"]
        unmeasured = v["unmeasured"] / v["seen"]
        if len(eng) < MIN_MEASURED:
            out.append(
                {
                    "code": code,
                    "papers": len(eng),
                    "unmeasured_share": unmeasured,
                    "rho_vs_reference": None,
                    "median_rel_diff": None,
                    "stuck_share": None,
                    "stuck_value": None,
                    "rho_vs_length": None,
                    "verdict": "too few papers to check",
                }
            )
            continue
        common = Counter(round(x, 9) for x in eng).most_common(1)[0]
        stuck = common[1] / len(eng)
        pairs = [(e, r) for e, r in zip(eng, v["ref"], strict=True) if r is not None]
        rho = _spearman([p[0] for p in pairs], [p[1] for p in pairs]) if pairs else None
        rel = None
        if pairs and refs.get(code, {}).get("same_units"):
            rel = float(np.median([abs(e - r) / max(abs(r), 1e-9) for e, r in pairs]))
        len_rho = _spearman(eng, v["length"])
        ok = rho is not None and rho >= RHO_BAR and stuck <= STUCK_BAR
        out.append(
            {
                "code": code,
                "papers": len(eng),
                "unmeasured_share": unmeasured,
                "rho_vs_reference": rho,
                "median_rel_diff": rel,
                "stuck_share": stuck,
                "stuck_value": common[0],
                "rho_vs_length": len_rho,
                "verdict": "no reference" if code not in refs else ("pass" if ok else "fail"),
            }
        )
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--measurement", default="fs3", choices=sorted(ff.MEASUREMENTS))
    ap.add_argument("--code", action="append")
    ap.add_argument("--per-author", type=int, default=10)
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    rows = run(args.measurement, args.code, args.per_author)

    def f(x, fmt):
        return "-" if x is None else format(x, fmt)

    print(
        f"{'habit':34} {'n':>4} {'no opp':>6} {'rho ref':>8} {'rel diff':>8} {'stuck':>6}"
        f" {'rho len':>8}  verdict"
    )
    for r in rows:
        print(
            f"{r['code']:34} {r['papers']:>4} {r['unmeasured_share']:>6.0%}"
            f" {f(r['rho_vs_reference'], '.2f'):>8}"
            f" {f(r['median_rel_diff'], '.0%'):>8} {f(r['stuck_share'], '.0%'):>6}"
            f" {f(r['rho_vs_length'], '.2f'):>8}  {r['verdict']}"
        )
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
