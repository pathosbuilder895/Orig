"""Action cut points for the FEATURE_SET=3 measurement ("fs3"), set on one
group of authors and tested once on another.

    .venv/bin/python -m validation.fs3_thresholds.run derive --jobs 3
    .venv/bin/python -m validation.fs3_thresholds.run holdout --jobs 3   # once

Under fs3, papers by the same writer read a higher deviation_score than under
v1, so the product's ACTION_THRESHOLDS (set on v1 scores) flag more honest
papers when a score uses fs3. This study carries the false-alarm level v1
gives with ACTION_THRESHOLDS over to fs3, on the same trials. The design and
criteria are in README.md and fixed in the constants below; they were written
before the first run, and ``_criteria_hash`` fingerprints them so a derived
file made under other rules cannot be carried into the hold-out.

Corpus: validation/corpus/ (validation/scholarly/ texts are not restored in
this checkout). calibration = the ``dev`` authors of
validation/habit_accuracy/sample.py, hold-out = its HOLDOUT_AUTHORS.
validation/adversarial/corpus/riddell_juola is never read.

Published prose and synthetic seminary papers, not student writing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

# The pilot's lockfile leaves sentence-transformers out; scoring must use the
# same fallbacks. Set before anything imports the feature pipeline, and in
# every spawned worker (they import this module).
sys.modules.setdefault("sentence_transformers", None)

import numpy as np  # noqa: E402

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original import measurement as _measurement  # noqa: E402
from original.constants import ACTION_THRESHOLDS  # noqa: E402
from original.features import feature_flags as ff  # noqa: E402
from original.features import rules_stamp  # noqa: E402
from original.features.opportunity import (  # noqa: E402
    below_floor,
    mask_from_counts,
    opportunity_counts,
)
from original.features.pipeline import extract_features, feature_vector  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from original.quantum.state import BaselineSample, StudentState  # noqa: E402
from validation.habit_accuracy.sample import HOLDOUT_AUTHORS  # noqa: E402
from validation.power import wilson_interval  # noqa: E402
from validation.short_regime.stats import auc  # noqa: E402

HERE = Path(__file__).resolve().parent
CORPUS = _ROOT / "validation" / "corpus"
DERIVED = HERE / "derived_cut_points.json"
OPENINGS = HERE / "OPENINGS.tsv"
#: 2026-12-10: a second study under the same criteria, after the habit-audit
#: counting fixes changed fs3 (README.md, "Re-run 2026-12-10"). The first
#: study's id was "fs3-thresholds-2026-12-08" (report_2026-12-08.json).
#: Later on 2026-12-10: a third study, after fs3 began counting the
#: sentence-length family once (quantum/families_fs3.py; README.md, "Re-run
#: 2026-12-10, family weighting"). The second study's id was
#: "fs3-thresholds-2026-12-10" (report_2026-12-10.json).
#: Later still on 2026-12-10: a fourth derivation, after the fs3 bounds were
#: re-run for "quotes and cites sources" and the ZERO_HEAVY rule
#: (scripts/calibrate_fs3_bounds.py; README.md, "Re-derived 2026-12-10, new
#: bounds"). Calibration only: the hold-out was NOT run for this study (it had
#: been opened three times already). The third study's id was
#: "fs3-thresholds-2026-12-10-families" (report_2026-12-10-families.json).
#: 2026-12-23: a fifth derivation, after counting rules 3 to 5 and new bounds
#: (README.md, "Re-derived 2026-12-23"). Calibration only again. The fourth
#: study's id was "fs3-thresholds-2026-12-10-bounds".
#: Later on 2026-12-23: a sixth derivation, after six more habits stopped being
#: compared and counting rules 6 (README.md, "Re-derived 2026-12-23, six habits
#: dropped"). Calibration only again. The fifth study's id was
#: "fs3-thresholds-2026-12-23-rules5".
#: 2026-12-24: a seventh, after counting rules 7 (README.md, "Re-derived
#: 2026-12-24"). Calibration only again. The sixth study's id was
#: "fs3-thresholds-2026-12-23-rules6".
#: Later on 2026-12-24: an eighth, after counting rules 8 and four more habits
#: set aside (README.md, "Re-derived 2026-12-24, counting rules 8").
#: Calibration only again. The seventh study's id was
#: "fs3-thresholds-2026-12-24-rules7".
#: A ninth the same day, after counting rules 9 (README.md, "Re-derived
#: 2026-12-24, counting rules 9"). Calibration only again.
#: 2026-12-25: a tenth, after counting rules 10 (README.md, "Re-derived
#: 2026-12-25"). Calibration only again. The ninth study's id was
#: "fs3-thresholds-2026-12-24-rules9".
#: An eleventh the same day, after counting rules 11 (README.md, "Re-derived
#: 2026-12-25, counting rules 11"). Calibration only again. The tenth study's
#: id was "fs3-thresholds-2026-12-25-rules10".
STUDY_ID = "fs3-thresholds-2026-12-25-rules11"
MEASUREMENT = "fs3"

# Authors, keyed by the file-name prefix in validation/corpus/ (sample.py's
# author names are "hamilton", "madison", "jay" for the fed_ files).
CALIBRATION = [
    "burke",
    "douglass",
    "paine",
    "fed_hamilton",
    "fed_jay",
    *[f"seminary_{i:02d}" for i in (1, 2, 4, 5, 6, 8, 9, 11)],
]
HOLDOUT = ["lincoln", "fed_madison", "seminary_03", "seminary_07", "seminary_10"]

SAME_CELLS = [(300, 300), (600, 600)]
MISMATCH_CELL = (1200, 300)
CELLS = [*SAME_CELLS, MISMATCH_CELL]
N_PAST = 4
MAX_NEW = 10
N_PROBES = 5
MIN_NEW = 2

LEVELS = ("monitor", "schedule_conversation", "escalate")
FLAG_ACTIONS = ("schedule_conversation", "escalate")
MIN_EVENTS = 10

MIN_AUTHORS = 5
MIN_HONEST = 80
MIN_OTHER = 200
MIN_AGREEMENT = 0.99
H1_MARGIN = 0.10
H2_MARGIN = 0.05
C_MARGIN = 0.05
D_MARGIN = 0.05

_CACHE: dict[tuple[str, str], tuple[np.ndarray, dict, list[str]]] = {}


def _check_partitions() -> None:
    """The partitions must be sample.py's split, author-disjoint."""
    names = {"fed_madison": "madison", "fed_hamilton": "hamilton", "fed_jay": "jay"}
    hold = {names.get(a, a) for a in HOLDOUT}
    cal = {names.get(a, a) for a in CALIBRATION}
    assert hold == set(HOLDOUT_AUTHORS), (hold, HOLDOUT_AUTHORS)
    assert not hold & cal


# ── features ────────────────────────────────────────────────────────────────


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _extract(job: tuple[str, str]) -> tuple[tuple[str, str], np.ndarray, dict, list[str]]:
    measurement, text = job
    with ff.measuring(measurement):
        vec = feature_vector(text)
        fd = extract_features(text)
        unmeasured = (
            sorted(below_floor(opportunity_counts(text))) if ff.is_text_v3(measurement) else []
        )
    return (measurement, _key(text)), vec, fd, unmeasured


def _features(measurement: str, text: str) -> tuple[np.ndarray, dict, list[str]]:
    k = (measurement, _key(text))
    if k not in _CACHE:
        _, vec, fd, un = _extract((measurement, text))
        _CACHE[k] = (vec, fd, un)
    return _CACHE[k]


def warm_cache(texts: list[str], jobs: int) -> None:
    todo = {}
    for m in ("v1", MEASUREMENT):
        for t in texts:
            if (m, _key(t)) not in _CACHE:
                todo[(m, _key(t))] = (m, t)
    work = list(todo.values())
    if not work:
        return
    if jobs <= 1:
        results = map(_extract, work)
    else:
        with mp.get_context("spawn").Pool(jobs) as pool:
            results = pool.map(_extract, work, chunksize=4)
    for k, vec, fd, un in results:
        _CACHE[k] = (vec, fd, un)


# ── trials ──────────────────────────────────────────────────────────────────


def _words(author: str) -> list[str]:
    files = sorted(CORPUS.glob(f"{author}_*.txt"))
    return "\n".join(f.read_text(encoding="utf-8") for f in files).split()


def split_author(words: list[str], past: int, new: int) -> tuple[list[str], list[str]] | None:
    cut = N_PAST * past
    rest = words[cut:]
    papers = [" ".join(rest[i : i + new]) for i in range(0, len(rest) - new + 1, new)]
    if len(papers) < MIN_NEW:
        return None
    if len(papers) > MAX_NEW:
        step = len(papers) / MAX_NEW
        papers = [papers[int(k * step)] for k in range(MAX_NEW)]
    baseline = [" ".join(words[i : i + past]) for i in range(0, cut, past)]
    return baseline, papers


def _v1_state(author: str, baseline: list[str]) -> StudentState:
    return StudentState(
        student_id=f"fs3t:{author}",
        samples=[
            BaselineSample(
                text=t,
                vector=_features("v1", t)[0],
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
            for i, t in enumerate(baseline)
        ],
    )


def _fs3_state(author: str, baseline: list[str]) -> StudentState:
    """The state a score reads under fs3: past papers carry the fs3
    measurement, its unmeasured habits and today's rules stamp, served through
    measurement._view (the plan_for view), as the route does."""
    samples = []
    for i, t in enumerate(baseline):
        vec_v1 = _features("v1", t)[0]
        vec, _fd, un = _features(MEASUREMENT, t)
        samples.append(
            BaselineSample(
                text=t,
                vector=vec_v1,
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
                extra_vectors={MEASUREMENT: vec},
                extra_vector_rules={MEASUREMENT: rules_stamp.stamp(MEASUREMENT)},
                extra_unmeasured={MEASUREMENT: list(un)},
            )
        )
    stored = StudentState(student_id=f"fs3t:{author}", samples=samples)
    for s in samples:
        assert _measurement.vector_for(s, MEASUREMENT) is not None
    return _measurement._view(stored, MEASUREMENT)


def _score_v1(state, text: str, n_words: int):
    vec, fd, _ = _features("v1", text)
    with ff.measuring("v1"):
        res = quantum_score(
            state=state,
            submission_vector=vec,
            feature_dict=fd,
            n_tokens=n_words,
            scoring_config=ScoringConfig(),
        )
    return float(res.authorship.deviation_score), res.recommendation.action


def _score_fs3(state, text: str, n_words: int):
    vec, fd, _ = _features(MEASUREMENT, text)
    with ff.measuring(MEASUREMENT):
        mask = mask_from_counts(opportunity_counts(text))
        res = quantum_score(
            state=state,
            submission_vector=vec,
            feature_dict=fd,
            n_tokens=n_words,
            scoring_config=ScoringConfig(opportunity_mask="on", measurement=MEASUREMENT),
            unmeasured_mask=mask,
        )
    return float(res.authorship.deviation_score), res.recommendation.action


def product_cut_points() -> dict[str, float]:
    return {a: ACTION_THRESHOLDS[a][0] for a in LEVELS}


def live_fs3_cut_points() -> dict[str, float] | None:
    """The cut points the code reads fs3 against (None before they exist)."""
    try:
        from original.quantum import fs3_thresholds

        m = fs3_thresholds.FS3_ACTION_THRESHOLDS
    except (ImportError, AttributeError):
        return None
    return {
        "monitor": m["no_action"],
        "schedule_conversation": m["monitor"],
        "escalate": m["escalate"],
    }


def band(d: float, cuts: dict[str, float]) -> str:
    """Deviation-only action, ``lo <= d < hi`` as in scoring._recommend."""
    if d >= cuts["escalate"] or d >= 1.0:
        return "escalate"
    if d >= cuts["schedule_conversation"]:
        return "schedule_conversation"
    if d >= cuts["monitor"]:
        return "monitor"
    return "no_action"


def run_cell(authors: list[str], past: int, new: int, jobs: int) -> tuple[list[dict], list[str]]:
    material, skipped = {}, []
    for a in authors:
        split = split_author(_words(a), past, new)
        if split is None:
            skipped.append(a)
        else:
            material[a] = split
    texts = [t for b, p in material.values() for t in b + p]
    warm_cache(texts, jobs)
    product = product_cut_points()
    live = live_fs3_cut_points()
    rows = []
    cell = f"{past}/{new}"
    for a, (baseline, papers) in material.items():
        s_v1, s_fs3 = _v1_state(a, baseline), _fs3_state(a, baseline)
        cases = [("genuine", a, t) for t in papers]
        for other, (_b, other_papers) in material.items():
            if other != a:
                cases += [("impostor", other, t) for t in other_papers[:N_PROBES]]
        for kind, writer, text in cases:
            v1_d, v1_a = _score_v1(s_v1, text, new)
            f_d, f_a = _score_fs3(s_fs3, text, new)
            rows.append(
                {
                    "kind": kind,
                    "claimed": a,
                    "writer": writer,
                    "cell": cell,
                    "same_length": (past, new) in SAME_CELLS,
                    "v1": v1_d,
                    "fs3": f_d,
                    "v1_action": v1_a,
                    "fs3_action": f_a,
                    "agree_v1": band(v1_d, product) == v1_a,
                    "agree_fs3": None if live is None else band(f_d, live) == f_a,
                }
            )
    return rows, skipped


def collect(authors: list[str], jobs: int) -> tuple[list[dict], dict]:
    rows, skipped = [], {}
    for past, new in CELLS:
        t0 = time.perf_counter()
        cell_rows, sk = run_cell(authors, past, new, jobs)
        rows += cell_rows
        skipped[f"{past}/{new}"] = sk
        print(
            f"past {past}w / new {new}w: {len(cell_rows)} trials, skipped {sk} "
            f"[{time.perf_counter() - t0:.0f}s]",
            file=sys.stderr,
        )
    return rows, skipped


# ── statistics ──────────────────────────────────────────────────────────────


def _split(rows):
    return [r for r in rows if r["kind"] == "genuine"], [r for r in rows if r["kind"] == "impostor"]


def _smallest_matching(scores: np.ndarray, target: float) -> float | None:
    for t in np.round(np.arange(0.0, 1.0005, 0.001), 3):
        if float(np.mean(scores >= t)) <= target:
            return float(t)
    return None


def derive_cut_points(rows: list[dict]) -> tuple[dict[str, float | None], dict]:
    same = [r for r in rows if r["same_length"]]
    gen, imp = _split(same)
    gv1, gfs = np.array([r["v1"] for r in gen]), np.array([r["fs3"] for r in gen])
    iv1, ifs = np.array([r["v1"] for r in imp]), np.array([r["fs3"] for r in imp])
    product = product_cut_points()
    cuts: dict[str, float | None] = {}
    how: dict[str, dict] = {}
    prev_shift = 0.0
    for level in LEVELS:
        c = product[level]
        k_h, k_o = int((gv1 >= c).sum()), int((iv1 >= c).sum())
        if k_h >= MIN_EVENTS:
            target = k_h / len(gv1)
            t = _smallest_matching(gfs, target)
            how[level] = {"rule": "honest", "v1_rate": round(target, 4), "v1_events": k_h}
        elif k_o >= MIN_EVENTS:
            target = k_o / len(iv1)
            t = _smallest_matching(ifs, target)
            how[level] = {"rule": "other_writer", "v1_rate": round(target, 4), "v1_events": k_o}
        else:
            t = round(c + prev_shift, 3)
            how[level] = {"rule": "shift", "shift": round(prev_shift, 3)}
        cuts[level] = t
        if t is not None:
            prev_shift = t - c
            how[level]["fs3_honest_rate"] = round(float(np.mean(gfs >= t)), 4)
            how[level]["fs3_other_rate"] = round(float(np.mean(ifs >= t)), 4)
    return cuts, how


def _rate(rows, arm: str, cuts, actions) -> tuple[int, int]:
    return sum(band(r[arm], cuts) in actions for r in rows), len(rows)


def _ci(k: int, n: int) -> dict:
    lo, hi = wilson_interval(k, n) if n else (float("nan"), float("nan"))
    return {
        "k": k,
        "n": n,
        "rate": round(k / n, 4) if n else None,
        "wilson95": [round(lo, 4), round(hi, 4)],
    }


def table(rows: list[dict], cuts: dict[str, float]) -> dict:
    """Rates at each level: v1 with product cut points, fs3 with product cut
    points, fs3 with the new cut points; honest and other-writer."""
    gen, imp = _split(rows)
    product = product_cut_points()
    levels = {
        "monitor_or_higher": ("monitor", *FLAG_ACTIONS),
        "schedule_conversation_or_higher": FLAG_ACTIONS,
        "escalate": ("escalate",),
    }
    out = {}
    for name, acts in levels.items():
        out[name] = {
            who: {
                "v1_product": _ci(*_rate(rs, "v1", product, acts)),
                "fs3_product": _ci(*_rate(rs, "fs3", product, acts)),
                "fs3_new": _ci(*_rate(rs, "fs3", cuts, acts)),
            }
            for who, rs in (("honest", gen), ("other_writer", imp))
        }
    return out


def _auc(rows, arm):
    gen, imp = _split(rows)
    if not gen or not imp:
        return None
    return round(float(auc(np.array([r[arm] for r in gen]), np.array([r[arm] for r in imp]))), 4)


def summarise(rows: list[dict], cuts: dict[str, float]) -> dict:
    same = [r for r in rows if r["same_length"]]
    mis = [r for r in rows if not r["same_length"]]
    gen, imp = _split(same)
    agree = [r["agree_v1"] for r in rows] + [
        r["agree_fs3"] for r in rows if r["agree_fs3"] is not None
    ]
    per_author = {}
    for a in sorted({r["claimed"] for r in gen}):
        g = [r for r in gen if r["claimed"] == a]
        per_author[a] = {
            "honest": len(g),
            "v1_product_flagged": _rate(g, "v1", product_cut_points(), FLAG_ACTIONS)[0],
            "fs3_new_flagged": _rate(g, "fs3", cuts, FLAG_ACTIONS)[0],
            "mean_v1": round(float(np.mean([r["v1"] for r in g])), 4),
            "mean_fs3": round(float(np.mean([r["fs3"] for r in g])), 4),
        }
    return {
        "n_authors": len({r["claimed"] for r in gen}),
        "n_honest_same": len(gen),
        "n_other_same": len(imp),
        "action_agreement": round(float(np.mean(agree)), 4) if agree else None,
        "fs3_agreement_checked": any(r["agree_fs3"] is not None for r in rows),
        "same_length": table(same, cuts),
        "mismatched": table(mis, cuts),
        "by_cell": {
            c: table([r for r in rows if r["cell"] == c], cuts)
            for c in sorted({r["cell"] for r in rows})
        },
        "auc": {
            "same_v1": _auc(same, "v1"),
            "same_fs3": _auc(same, "fs3"),
            "mismatched_v1": _auc(mis, "v1"),
            "mismatched_fs3": _auc(mis, "fs3"),
        },
        "mean_deviation_honest_same": {
            "v1": round(float(np.mean([r["v1"] for r in gen])), 4) if gen else None,
            "fs3": round(float(np.mean([r["fs3"] for r in gen])), 4) if gen else None,
        },
        "per_author_same_length": per_author,
    }


def _upper_bound_criterion(fs3: dict, v1_rate: float, margin: float) -> str:
    """pass / fail / unreachable, as README.md fixes it."""
    bar = v1_rate + margin
    if fs3["wilson95"][1] <= bar:
        return "pass"
    if fs3["rate"] > bar:
        return "fail"
    n = fs3["n"]
    k_equal = int(round(v1_rate * n))
    if wilson_interval(k_equal, n)[1] > bar:
        return "unreachable"
    return "fail"


def verdict(s: dict) -> dict:
    engaged = (
        s["n_authors"] >= MIN_AUTHORS
        and s["n_honest_same"] >= MIN_HONEST
        and s["n_other_same"] >= MIN_OTHER
        and s["fs3_agreement_checked"]
        and (s["action_agreement"] or 0.0) >= MIN_AGREEMENT
    )
    flag = s["same_length"]["schedule_conversation_or_higher"]
    esc = s["same_length"]["escalate"]
    h1 = _upper_bound_criterion(
        flag["honest"]["fs3_new"], flag["honest"]["v1_product"]["rate"], H1_MARGIN
    )
    h2 = _upper_bound_criterion(
        esc["honest"]["fs3_new"], esc["honest"]["v1_product"]["rate"], H2_MARGIN
    )
    c = (
        "pass"
        if flag["other_writer"]["fs3_new"]["rate"]
        >= flag["other_writer"]["v1_product"]["rate"] - C_MARGIN
        else "fail"
    )
    mf = s["mismatched"]["schedule_conversation_or_higher"]["honest"]
    d = "pass" if mf["fs3_new"]["rate"] <= mf["v1_product"]["rate"] + D_MARGIN else "fail"
    if "fail" in (h1, h2, c, d):
        result = "fail"
    elif not engaged or "unreachable" in (h1, h2):
        result = "uninformative"
    else:
        result = "pass"
    return {"verdict": result, "E": engaged, "H1": h1, "H2": h2, "C": c, "D": d}


def _criteria_hash() -> str:
    spec = [
        CALIBRATION,
        HOLDOUT,
        CELLS,
        SAME_CELLS,
        N_PAST,
        MAX_NEW,
        N_PROBES,
        MIN_NEW,
        LEVELS,
        MIN_EVENTS,
        MIN_AUTHORS,
        MIN_HONEST,
        MIN_OTHER,
        MIN_AGREEMENT,
        H1_MARGIN,
        H2_MARGIN,
        C_MARGIN,
        D_MARGIN,
        MEASUREMENT,
        STUDY_ID,
    ]
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _git_sha() -> str | None:
    import subprocess

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


# ── phases ──────────────────────────────────────────────────────────────────


def derive(jobs: int) -> int:
    _check_partitions()
    rows, skipped = collect(CALIBRATION, jobs)
    cuts, how = derive_cut_points(rows)
    ordered = (
        all(v is not None for v in cuts.values())
        and cuts["monitor"] < cuts["schedule_conversation"] < cuts["escalate"] < 1.0
    )
    out = {
        "study_id": STUDY_ID,
        "criteria_hash": _criteria_hash(),
        "partition": "calibration (validation/corpus dev authors)",
        "cut_points": cuts,
        "how": how,
        "derivation": "pass" if ordered else "fail",
        "summary": summarise(rows, cuts) if ordered else None,
        "skipped": skipped,
    }
    DERIVED.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("cut_points", "how", "derivation")}, indent=1))
    return 0 if ordered else 1


def _already_reported(out: Path) -> bool:
    for f in [*HERE.glob("report_*.json"), out]:
        try:
            if f.exists() and json.loads(f.read_text()).get("study_id") == STUDY_ID:
                return True
        except (OSError, ValueError):
            continue
    return False


def holdout(jobs: int, out: Path) -> int:
    _check_partitions()
    if not DERIVED.exists():
        raise SystemExit("run `derive` first: no derived_cut_points.json")
    derived = json.loads(DERIVED.read_text())
    if derived.get("criteria_hash") != _criteria_hash():
        raise SystemExit("derived_cut_points.json was made under different criteria")
    if derived.get("derivation") != "pass":
        raise SystemExit("the derivation failed; nothing to test")
    if _already_reported(out):
        raise SystemExit(f"the hold-out for {STUDY_ID} has a report already; it is run once")
    cuts = derived["cut_points"]
    live = live_fs3_cut_points()
    if live is None or any(abs(live[k] - cuts[k]) > 1e-9 for k in LEVELS):
        raise SystemExit(
            "FS3_ACTION_THRESHOLDS must equal the derived cut points before the hold-out"
        )
    with OPENINGS.open("a") as fh:
        fh.write(f"{datetime.now(UTC).isoformat(timespec='seconds')}\t{STUDY_ID}\n")
    rows, skipped = collect(HOLDOUT, jobs)
    s = summarise(rows, cuts)
    v = verdict(s)
    report = {
        "study_id": STUDY_ID,
        "git_sha": _git_sha(),
        "criteria_hash": _criteria_hash(),
        "writing": "validation/corpus: published 18th-19th century prose and synthetic "
        "seminary papers; not student writing",
        "cut_points": cuts,
        "product_cut_points": product_cut_points(),
        "derivation_summary": derived["summary"],
        "holdout": s,
        "skipped": skipped,
        "verdict": v,
    }
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(s["same_length"], indent=1))
    print(f"VERDICT: {v['verdict'].upper()}  {v}")
    return 0 if v["verdict"] == "pass" else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("derive", "holdout"))
    ap.add_argument("--jobs", type=int, default=max(1, (mp.cpu_count() or 2) - 2))
    ap.add_argument("--out", type=Path, default=HERE / "report_2026-12-25-rules11.json")
    args = ap.parse_args(argv)
    if args.phase == "derive":
        return derive(args.jobs)
    return holdout(args.jobs, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
