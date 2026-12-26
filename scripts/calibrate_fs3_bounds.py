#!/usr/bin/env python3
"""calibrate_fs3_bounds.py: the 0-1 bounds for measurement version fs3.

Each habit's raw value is mapped onto 0-1 with per-habit bounds
(``constants.NORM_BOUNDS``). Under ``FEATURE_SET=3`` many habits count
something different or on another scale, so the old bounds clip or squeeze
them. This script measures every paper of the calibration corpus under both
``v1`` and ``fs3``, decides which habits changed and fit their old bounds
badly, and writes new bounds for those only to
``original/data/norm_bounds_fs3.json``, which ``original/features/norm_v3.py``
reads (under fs3 only; ``NORM_BOUNDS`` is never touched).

Method, the one ``NORM_BOUNDS`` was set with (docs/calibration/
norm_bounds_calibration_2026-03-17.md, scripts/calibrate_bounds.py):
lo = P05 x (1 - margin), floored at 0 for non-negative P05; hi = P95 x
(1 + margin); margin 5%. A negative percentile moves outwards instead.

Corpus: the ``dev`` authors of ``validation/corpus/``
(``validation/habit_accuracy/sample.py:papers('dev')``). The holdout authors
and ``validation/public_authors/`` (the ``fresh`` split) are never read, so
they stay available for checking the result.

Placeholders: a paper below a habit's opportunity floor
(``original/features/opportunity.py`` under fs3) returns a "nothing to
measure" placeholder, not a measurement, so it is left out of that habit's
percentiles and clipped shares.

Which habits get fs3 bounds (rules fixed here before the first run):
  changed  - the fs3 value is not the v1 value on the same papers: Spearman
             rank correlation below 0.95, or the median moved by more than 5%
             of the old bound width, or the spread between P05 and P95 grew or
             shrank by more than half;
  misfit   - the old bounds fit the fs3 values badly, by
             ``scripts/calibrate_bounds.py``'s own flags: P05 below lo, P95
             above hi, P95 under 40% of hi, or P05 above 3 x lo.
A habit gets fs3 bounds when it is both. Anything else keeps NORM_BOUNDS.

Two rules were added after the first full run (2026-12-08), and are reported
as such: SPREAD_TOO_NARROW (P05..P95 covers under 40% of the old width; the
40%-of-hi flag only sees this when lo is 0, and missed e.g.
char_trigram_entropy at 8.8..9.2 of 6..12), and NO_WORSE (a habit whose old
bounds were only too tight keeps them when the new ones would clip at least
as many papers; thematic_progression_score and subordination_ratio did).

A third rule was added on 2026-12-08, after the second run: MIN_PAPERS. A
habit measured on fewer than 100 papers (the rest had nothing to measure)
gets no fs3 bounds and keeps NORM_BOUNDS, because at that size each of P05
and P95 rests on fewer than 5 papers. It was 20, which let
citation_style_consistency in on 25 papers with hi = 1.05, above that
share's natural maximum of 1. paraphrase_density (115 papers) still passes.

A fourth rule was added on 2026-12-10, after the habit-audit run: SET_ASIDE.
A habit fs3 never compares (``opportunity.SET_ASIDE_V3``, then only
sentence_length_variance) carries its bounds midpoint on every paper, so its
"percentiles" are that one constant; it gets no fs3 bounds and keeps
NORM_BOUNDS. The habit-audit run had given it (644.3, 712.1) around its old
midpoint.

A fifth rule was added on 2026-12-10, after a score-integrity review: ZERO_HEAVY.
For a habit that reads exactly 0 on most papers, P95 can land in the zeros
or between 0 and the smallest non-zero value: appeal_to_authority_density
read 0 on 588 of 619 papers, P95 came out 0.0033 against a smallest non-zero
value near 0.033, so hi was 0.0034 and any paper with one appeal read 1.0
(a yes/no flag, and a huge z against a past-paper spread of 0). MIN_PAPERS
counts measured papers, zeros included, so it did not catch this. A
non-negative habit is zero-heavy when P95 is below its smallest non-zero
value, or when fewer than 20% of its measured papers are non-zero
(ZERO_HEAVY_SHARE); its upper percentile is then taken over the non-zero
papers only (P95 of those), for the misfit flags and for hi alike, and lo
stays from P05 of all papers (0). With fewer than 20 non-zero papers
(MIN_NONZERO) that P95 would rest on one paper, so the habit gets no fs3
bounds and keeps NORM_BOUNDS (decision too_few_nonzero).

A sixth rule was added on 2026-12-24: SHARES_BY_DEFINITION
(``original/features/norm_v3.py`` holds the list, so there is one). Nine habits
are shares whose ends the definition gives: 0 when no source is named in its
sentence, 1 when every one is. For them the "old" bounds of every rule above are
0 and 1, not NORM_BOUNDS, which was set for what v1 counted under the same name
(paraphrase_density was a rate per 100 words, signal_verb_entropy bits). So when
too few papers can calibrate one (MIN_PAPERS, MIN_NONZERO), or its percentiles
fit 0 to 1 already, it gets no entry in the JSON and norm_v3 reads it on 0 to 1.
The corpus cites almost nothing, so for the citation habits that is the rule,
not the exception.

A seventh rule was added on 2026-12-24: SET_BY_HAND (list and reason in
norm_v3.py). "Quotes and cites sources" is scaled from marked school papers,
because this corpus hardly cites; it never gets an entry here.

Deterministic: papers are read in sorted order, raw values are cached on disk
keyed by the text, the measurement and a digest of the feature code, so a
re-run after a code change re-measures and a re-run without one is quick.

    .venv/bin/python scripts/calibrate_fs3_bounds.py              # report only
    .venv/bin/python scripts/calibrate_fs3_bounds.py --write      # also write JSON
    .venv/bin/python scripts/calibrate_fs3_bounds.py --jobs 4 --report /tmp/fs3.md
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from original.constants import (  # noqa: E402
    BASE_FEATURE_CODES,
    NORM_BOUNDS,
    TIER17_CODES,
    TIER18_CODES,
)
from original.features.norm_v3 import (  # noqa: E402
    SET_BY_HAND,
    SHARE_BOUNDS,
    SHARES_BY_DEFINITION,
)

OUT_JSON = ROOT / "original" / "data" / "norm_bounds_fs3.json"
DEFAULT_CACHE = Path(tempfile.gettempdir()) / "original_fs3_bounds_cache"

P_LO, P_HI = 5, 95
MARGIN = 0.05
# "changed" thresholds
MIN_SPEARMAN = 0.95
MAX_MEDIAN_SHIFT = 0.05  # share of the old bound width
SPREAD_RATIO = (2 / 3, 3 / 2)
# "misfit" thresholds (scripts/calibrate_bounds.py's flags)
LOOSE_HI = 0.40
LOOSE_LO = 3.0
NARROW_SPREAD = 0.40  # SPREAD_TOO_NARROW: P05..P95 under this share of hi - lo
#: Fewer measured papers than this: report only, no bounds (rule 3 below).
#: At 100 papers P05 and P95 each rest on the 5 most extreme papers of their
#: side; at the earlier 20 they rested on one or two.
MIN_PAPERS = 100
#: ZERO_HEAVY (rule 5 below): non-zero on fewer than this share of measured
#: papers, or P95 below the smallest non-zero value.
#: 0.10 until 2026-12-25. Counting rules 11 find outside sources in 12% of the
#: papers and comma splices in 11%, just past it, so their P95 fell back among
#: the lowest non-zero papers and halved a scale a school paper already fills.
#: Any share from 0.13 to 0.20 gives the same bounds.
ZERO_HEAVY_SHARE = 0.20
#: A zero-heavy habit needs this many non-zero papers for fs3 bounds.
MIN_NONZERO = 20

#: Never calibrated here: keystroke habits (no text) and the disabled
#: uniformity tier (its values are the bound midpoints when disabled).
SKIP = frozenset(TIER17_CODES) | frozenset(TIER18_CODES)
CODES = [c for c in BASE_FEATURE_CODES if c not in SKIP]


# ── Corpus and measurement ──────────────────────────────────────────────────


def corpus() -> list[Path]:
    from validation.habit_accuracy.sample import papers

    return sorted(papers("dev"))


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def source_digest() -> str:
    """Digest of everything a raw value depends on, for the cache key: the
    calibration battery's own (validation/vector_cache.py) without norm_v3.py.

    That file is bounds only. Under fs3 a habit with nothing to measure holds
    its bounds midpoint in the raw values (pipeline.extract_raw_features), but
    such a value is left out of every statistic here."""
    from validation.vector_cache import source_digest as shared

    return shared(exclude=("norm_v3.py",))


def _measure(args: tuple[str, str, str]) -> dict:
    """(raw values, opportunity counts) of one paper under one measurement."""
    path, measurement, cache_dir = args
    text = Path(path).read_text()
    key = hashlib.sha256(
        "\0".join([measurement, os.environ["_FS3_SOURCE_DIGEST"], text]).encode()
    ).hexdigest()
    cache = Path(cache_dir) / f"{key}.json" if cache_dir else None
    if cache is not None and cache.exists():
        return json.loads(cache.read_text())

    from original.features import feature_flags as ff
    from original.features.opportunity import OPPORTUNITY_FEATURES, opportunity_counts
    from original.features.pipeline import extract_raw_features

    with ff.measuring(measurement):
        raw = extract_raw_features(text)
        counts = opportunity_counts(text)
        floors = {c: spec.floor for c, spec in OPPORTUNITY_FEATURES.items()}
    out = {
        "raw": {c: float(raw[c]) for c in CODES},
        "unmeasured": sorted(c for c, n in counts.items() if n < max(1, floors[c])),
    }
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out, sort_keys=True))
        tmp.replace(cache)
    return out


def measure_all(paths: list[Path], measurement: str, jobs: int, cache_dir: str) -> list[dict]:
    tasks = [(str(p), measurement, cache_dir) for p in paths]
    if jobs <= 1:
        return [_measure(t) for t in tasks]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(_measure, tasks, chunksize=4))


# ── Statistics ──────────────────────────────────────────────────────────────


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 3 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return float("nan")

    def ranks(x: np.ndarray) -> np.ndarray:
        order = np.argsort(x, kind="mergesort")
        r = np.empty(len(x))
        r[order] = np.arange(len(x))
        # average ties
        _, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
        sums = np.bincount(inv, weights=r)
        return sums[inv] / counts[inv]

    return float(np.corrcoef(ranks(a), ranks(b))[0, 1])


def _round(v: float) -> float:
    return 0.0 if v == 0 else float(f"{v:.4g}")


def proposed_bounds(p_lo: float, p_hi: float) -> tuple[float, float]:
    lo = max(0.0, p_lo * (1 - MARGIN)) if p_lo >= 0 else p_lo * (1 + MARGIN)
    hi = p_hi * (1 + MARGIN) if p_hi >= 0 else p_hi * (1 - MARGIN)
    return _round(lo), _round(hi)


def clipped_share(values: np.ndarray, lo: float, hi: float) -> float:
    if len(values) == 0:
        return float("nan")
    return float(np.mean((values < lo) | (values > hi)))


def zero_heavy_upper(values: np.ndarray) -> tuple[str | None, float | None]:
    """ZERO_HEAVY: ``(rule, upper percentile)`` for a habit that reads 0 on
    most papers, ``(None, None)`` otherwise.

    Applies only to non-negative values with at least one non-zero paper.
    Zero-heavy when P95 of all values is below the smallest non-zero value,
    or when under ``ZERO_HEAVY_SHARE`` of the papers are non-zero. Then
    ``("zero_heavy", P95 of the non-zero values)``, or
    ``("too_few_nonzero", None)`` when fewer than ``MIN_NONZERO`` are.
    """
    if len(values) == 0 or values.min() < 0:
        return None, None
    nonzero = values[values > 0]
    if len(nonzero) == 0:
        return None, None
    p_hi = float(np.percentile(values, P_HI))
    if p_hi >= nonzero.min() and len(nonzero) >= ZERO_HEAVY_SHARE * len(values):
        return None, None
    if len(nonzero) < MIN_NONZERO:
        return "too_few_nonzero", None
    return "zero_heavy", float(np.percentile(nonzero, P_HI))


def misfit_flags(p05: float, p95: float, lo: float, hi: float) -> list[str]:
    flags = []
    if p05 < lo:
        flags.append("LO_TOO_TIGHT")
    if p95 > hi:
        flags.append("HI_TOO_TIGHT")
    if hi > 0 and p95 / hi < LOOSE_HI:
        flags.append("HI_TOO_LOOSE")
    if lo > 0 and p05 > lo * LOOSE_LO:
        flags.append("LO_TOO_LOOSE")
    if hi > lo and (p95 - p05) / (hi - lo) < NARROW_SPREAD:
        flags.append("SPREAD_TOO_NARROW")
    return flags


_TIGHT = frozenset({"LO_TOO_TIGHT", "HI_TOO_TIGHT"})


def old_bounds(code: str) -> tuple[float, float]:
    """What fs3 reads the habit on when the table has no entry for it (rule
    SHARES_BY_DEFINITION or SET_BY_HAND)."""
    if code in SHARES_BY_DEFINITION:
        return SHARE_BOUNDS
    return SET_BY_HAND.get(code) or NORM_BOUNDS[code]


def analyse(v1: list[dict], v3: list[dict]) -> list[dict]:
    from original.features import feature_flags as ff
    from original.features.opportunity import OPPORTUNITY_FEATURES, SET_ASIDE_V3

    with ff.measuring("fs3"):
        placeholders = {c: spec.placeholder for c, spec in OPPORTUNITY_FEATURES.items()}
    rows = []
    for code in CODES:
        if code in SET_ASIDE_V3:
            lo, hi = old_bounds(code)
            rows.append(
                {
                    "code": code,
                    "n": 0,
                    "n_placeholder": len(v3),
                    "old": [lo, hi],
                    "placeholder": None,
                    "decision": "set_aside",
                    "flags": [],
                    "changed": False,
                }
            )
            continue
        keep = [
            i
            for i in range(len(v3))
            if code not in v3[i]["unmeasured"]
            and math.isfinite(v3[i]["raw"][code])
            and math.isfinite(v1[i]["raw"][code])
        ]
        a = np.array([v1[i]["raw"][code] for i in keep])
        b = np.array([v3[i]["raw"][code] for i in keep])
        lo, hi = old_bounds(code)
        row: dict = {
            "code": code,
            "n": len(keep),
            "n_placeholder": len(v3) - len(keep),
            "old": [lo, hi],
            "placeholder": placeholders.get(code),
        }
        if len(keep) < MIN_PAPERS:
            row.update(decision="too_few_papers", flags=[], changed=False)
            rows.append(row)
            continue
        p05, p95 = (float(x) for x in np.percentile(b, [P_LO, P_HI]))
        zero_rule, p95_nonzero = zero_heavy_upper(b)
        if zero_rule is not None:
            nonzero = b[b > 0]
            row.update(
                zero_rule=zero_rule,
                n_nonzero=len(nonzero),
                min_nonzero=float(nonzero.min()),
                p95_all=p95,
            )
        if zero_rule == "zero_heavy":
            p95 = p95_nonzero  # the upper percentile, from the non-zero papers
        v1_p05, v1_p95 = (float(x) for x in np.percentile(a, [P_LO, P_HI]))
        width = hi - lo
        rho = _spearman(a, b)
        shift = abs(float(np.median(b) - np.median(a))) / width if width > 0 else 0.0
        s1, s3 = v1_p95 - v1_p05, p95 - p05
        spread = s3 / s1 if s1 > 0 else (1.0 if s3 == 0 else float("inf"))
        identical = bool(np.array_equal(a, b))
        changed = not identical and (
            (not math.isnan(rho) and rho < MIN_SPEARMAN)
            or (math.isnan(rho) and not identical)
            or shift > MAX_MEDIAN_SHIFT
            or not SPREAD_RATIO[0] <= spread <= SPREAD_RATIO[1]
        )
        flags = misfit_flags(p05, p95, lo, hi)
        new = proposed_bounds(p05, p95)
        row.update(
            p05=p05,
            p50=float(np.median(b)),
            p95=p95,
            min=float(b.min()),
            max=float(b.max()),
            spearman_v1=rho,
            median_shift=shift,
            spread_ratio=spread,
            changed=changed,
            flags=flags,
            proposed=list(new),
            clipped_old=clipped_share(b, lo, hi),
            clipped_v1_old=clipped_share(a, lo, hi),
        )
        if code in SET_BY_HAND:
            row["decision"] = "set_by_hand"
        elif zero_rule == "too_few_nonzero":
            row["decision"] = "too_few_nonzero"
        elif new[1] <= new[0]:
            row["decision"] = "degenerate"
        elif not (changed and flags):
            row["decision"] = "keep"
        elif set(flags) <= _TIGHT and clipped_share(b, *new) >= row["clipped_old"]:
            row["decision"] = "keep_no_worse"
        else:
            row["decision"] = "fs3_bounds"
        bounds = new if row["decision"] == "fs3_bounds" else (lo, hi)
        row["new"] = list(bounds)
        row["clipped_new"] = clipped_share(b, *bounds)
        ph = row["placeholder"]
        if ph is not None:
            row["placeholder_norm_old"] = _norm(ph, lo, hi)
            row["placeholder_norm_new"] = _norm(ph, *bounds)
            row["placeholder_outside_new"] = not bounds[0] <= ph <= bounds[1]
        rows.append(row)
    return rows


def _norm(raw: float, lo: float, hi: float) -> float:
    return float(np.clip((raw - lo) / (hi - lo), 0.0, 1.0)) if hi > lo else 0.0


# ── Output ──────────────────────────────────────────────────────────────────


def _f(x: float | None, nd: int = 4) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    return f"{x:.{nd}g}"


def report(rows: list[dict], n_papers: int) -> str:
    lines = [
        f"fs3 bounds calibration: {n_papers} dev papers, P{P_LO:02d}/P{P_HI:02d}, "
        f"margin {MARGIN:.0%}",
        "",
        "| habit | n | old | fs3 P05..P95 | new | clipped old | clipped new | "
        "rho v1 | changed | flags | decision |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "p05" not in r:
            lines.append(
                f"| {r['code']} | {r['n']} | {r['old']} | - | - | - | - | - | - | - | "
                f"{r['decision']} |"
            )
            continue
        lines.append(
            f"| {r['code']} | {r['n']} | ({_f(r['old'][0])}, {_f(r['old'][1])}) | "
            f"{_f(r['p05'])}..{_f(r['p95'])} | ({_f(r['new'][0])}, {_f(r['new'][1])}) | "
            f"{r['clipped_old']:.1%} | {r['clipped_new']:.1%} | {_f(r['spearman_v1'], 3)} | "
            f"{'yes' if r['changed'] else 'no'} | {' '.join(r['flags']) or '-'} | "
            f"{r['decision']} |"
        )
    heavy = [r for r in rows if r.get("zero_rule")]
    lines += [
        "",
        f"Zero-heavy habits (rule ZERO_HEAVY: P{P_HI:02d} below the smallest non-zero "
        f"value, or under {ZERO_HEAVY_SHARE:.0%} of papers non-zero; P{P_HI:02d} then "
        f"taken over the non-zero papers, none below {MIN_NONZERO} of them):",
    ]
    if not heavy:
        lines.append("  none")
    for r in heavy:
        lines.append(
            f"  {r['code']}: {r['n_nonzero']} of {r['n']} papers non-zero, smallest "
            f"{_f(r['min_nonzero'])}; P{P_HI:02d} of all {_f(r['p95_all'])}, "
            + (
                f"of the non-zero {_f(r['p95'])}"
                if r["zero_rule"] == "zero_heavy"
                else "too few non-zero papers"
            )
            + f"; decision {r['decision']}"
        )
    bad = [r for r in rows if r.get("placeholder_outside_new")]
    lines += ["", "Placeholders outside their new fs3 bounds:"]
    if not bad:
        lines.append("  none")
    for r in bad:
        lines.append(
            f"  {r['code']}: placeholder {r['placeholder']} vs new ({_f(r['new'][0])}, "
            f"{_f(r['new'][1])}); 0-1 value {r['placeholder_norm_old']:.3f} under old "
            f"bounds, {r['placeholder_norm_new']:.3f} under new; fs3 median {_f(r['p50'])} "
            f"(0-1 {_norm(r['p50'], *r['new']):.3f}); "
            f"{r['n_placeholder']} of {r['n'] + r['n_placeholder']} papers had nothing to measure"
            f"; bounds midpoint {_f((r['new'][0] + r['new'][1]) / 2)}"
        )
    return "\n".join(lines) + "\n"


def table_json(rows: list[dict], n_papers: int, date: str) -> dict:
    sha = _git("rev-parse", "HEAD")
    dirty = bool(_git("status", "--porcelain", "--", "original/features"))
    try:
        import en_core_web_sm

        spacy_model = f"en_core_web_sm {en_core_web_sm.__version__}"
    except ImportError:
        spacy_model = "none"
    from original.features import text_rules

    return {
        "schema": 1,
        "measurement": "fs3",
        "provenance": {
            "corpus": "validation/corpus/ dev authors "
            "(validation/habit_accuracy/sample.py papers('dev'))",
            "papers": n_papers,
            "date": date,
            "method": f"lo = P{P_LO:02d} x (1 - {MARGIN}), floored at 0; "
            f"hi = P{P_HI:02d} x (1 + {MARGIN}); papers below a habit's opportunity "
            "floor left out; a habit that reads 0 on most papers takes its "
            f"P{P_HI:02d} over its non-zero papers (ZERO_HEAVY); only habits whose fs3 "
            "value changed from v1 and whose old bounds misfit; a share by definition "
            "without an entry is read on 0 to 1 (norm_v3.SHARES_BY_DEFINITION) "
            "(scripts/calibrate_fs3_bounds.py)",
            "script": "scripts/calibrate_fs3_bounds.py",
            "git_sha": sha,
            "features_tree_dirty": dirty,
            "source_digest": os.environ["_FS3_SOURCE_DIGEST"],
            "spacy_model": spacy_model,
            "rules_version": text_rules.RULES_VERSION,
        },
        "bounds": {
            r["code"]: {
                "lo": r["new"][0],
                "hi": r["new"][1],
                "p05": round(r["p05"], 6),
                "p95": round(r["p95"], 6),
                "n": r["n"],
                # ZERO_HEAVY: p95 is over the non-zero papers only.
                **(
                    {"p95_over": "nonzero", "n_nonzero": r["n_nonzero"]}
                    if r.get("zero_rule") == "zero_heavy"
                    else {}
                ),
            }
            for r in rows
            if r["decision"] == "fs3_bounds"
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help=f"write {OUT_JSON.relative_to(ROOT)}")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--cache-dir", default=str(DEFAULT_CACHE), help="'' turns the cache off")
    ap.add_argument("--limit", type=int, default=0, help="first N papers only (smoke test)")
    ap.add_argument("--date", default=_dt.date.today().isoformat())
    ap.add_argument("--report", help="also write the table (markdown) here")
    ap.add_argument("--rows-json", help="also write every row's numbers here")
    args = ap.parse_args(argv)

    os.environ["_FS3_SOURCE_DIGEST"] = source_digest()
    paths = corpus()
    if args.limit:
        paths = paths[: args.limit]
    v1 = measure_all(paths, "v1", args.jobs, args.cache_dir)
    v3 = measure_all(paths, "fs3", args.jobs, args.cache_dir)
    rows = analyse(v1, v3)
    text = report(rows, len(paths))
    print(text)
    if args.report:
        Path(args.report).write_text(text)
    if args.rows_json:
        Path(args.rows_json).write_text(json.dumps(rows, indent=1, sort_keys=True) + "\n")
    if args.write:
        OUT_JSON.write_text(
            json.dumps(table_json(rows, len(paths), args.date), indent=2, sort_keys=True) + "\n"
        )
        print(f"wrote {OUT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
