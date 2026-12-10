"""Before/after study for LENGTH_MATCHED_SUBMISSION on the committed corpus.

Question: when a new paper is much LONGER than the student's past papers and
it is compared through the mean of its own pieces (each about a past paper's
length), are honest writers flagged less often, and can other writers still
be told apart?

    python -m validation.length_match_long.run --out validation/length_match_long/report.json

Every trial is scored two ways on identical inputs:

  off   today's behaviour: the new paper measured whole.
  on    LENGTH_MATCHED_SUBMISSION=on, through score() itself, with the
        piece mean built by length_match.build_length_matched_submission
        (the route's own builder, real opportunity counts per piece).

Design, fixed before the first run
----------------------------------
* The dev authors of validation/opportunity_mask/ (AUTHORS: 7 published
  authors and seminary_06..11). The first 4 x B words of an author are 4
  past papers of B words; the rest is cut into new papers of L words,
  spread evenly through it, at most MAX_GENUINE per author. No word is on
  both sides, and no random number decides a split. An author with no new
  paper left at that length contributes no genuine trial and is not a
  claimed author in that cell.
* Engaged cells: (1200, 3600) and (1200, 6000): new papers 3 and 5 times
  the past papers. Reference cell (1200, 1200): nothing to cut, so "on"
  must equal "off" on every trial (asserted).
* Other-writer trials: each claimed author against the first
  IMPOSTOR_PER_PAIR new papers of every other author in the cell.
* Flagged = recommendation.action at schedule_conversation or escalate
  under ScoringConfig() defaults (the product's cut points: this flag does
  not change them).

Criteria, fixed before the first run (pooled over the two engaged cells)
-------------------------------------------------------------------------
  E   engagement  the piece mean was applied on at least 90% of genuine
                  trials, there are at least 150 of them, and off flags at
                  least 10% of honest papers (otherwise there is no fault to
                  repair at these lengths). Failing E is UNINFORMATIVE,
                  never a pass.
  H   honest      the genuine flag rate under "on" is at least 5 points
                  below off, and the 95% interval of that difference,
                  resampled by claimed author, excludes zero.
  C1  separation  AUC (deviation_score) under "on" is no more than 0.01
                  below off.
  C2  catch       move off's bar until it flags honest papers at the rate
                  "on" does; "on" must catch no more than 5 points fewer
                  other writers than off does at that bar.

PASS needs E, H, C1 and C2. A pass licenses a shadow soak only. It is not
evidence about students: published authors and synthetic seminary papers,
pieces of one continuous text standing in for separate papers, one corpus,
no held-out lock.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing as mp
import sys
import time
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original.constants import FEATURE_DIM  # noqa: E402
from original.features.opportunity import unmeasured_mask  # noqa: E402
from original.features.pipeline import extract_features, feature_vector  # noqa: E402
from original.quantum.length_match import build_length_matched_submission  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from original.quantum.state import BaselineSample, StudentState  # noqa: E402
from validation.opportunity_mask.run import (  # noqa: E402
    AUTHORS,
    IMPOSTOR_PER_PAIR,
    N_BASELINE,
    _words,
)
from validation.short_regime.stats import auc  # noqa: E402

ENGAGED_CELLS = [(1200, 3600), (1200, 6000)]
REFERENCE_CELLS = [(1200, 1200)]
ARMS = ("off", "on")
FLAGGED = {"schedule_conversation", "escalate"}
MAX_GENUINE = 20

MIN_ENGAGEMENT = 0.90
MIN_GENUINE = 150
MIN_OFF_FLAG_RATE = 0.10
MIN_FLAG_DROP = 0.05
MAX_AUC_DROP = 0.01
MAX_CATCH_DROP = 0.05

_CACHE: dict[str, tuple[np.ndarray, dict, np.ndarray]] = {}


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _extract(text: str) -> tuple[str, np.ndarray, dict, np.ndarray]:
    return _key(text), feature_vector(text), extract_features(text), unmeasured_mask(text)


def _features(text: str) -> tuple[np.ndarray, dict, np.ndarray]:
    k = _key(text)
    if k not in _CACHE:
        _, vec, fd, mask = _extract(text)
        _CACHE[k] = (vec, fd, mask)
    return _CACHE[k]


def _vectorise(text: str) -> np.ndarray:
    return _features(text)[0]


def _unmeasured(text: str) -> np.ndarray:
    return _features(text)[2]


def split_author(words: list[str], base_len: int, probe_len: int) -> tuple[list[str], list[str]]:
    """(past papers, new papers): disjoint, in reading order, no randomness."""
    cut = N_BASELINE * base_len
    baseline = [" ".join(words[i : i + base_len]) for i in range(0, cut, base_len)]
    rest = words[cut:]
    probes = [
        " ".join(rest[i : i + probe_len]) for i in range(0, len(rest) - probe_len + 1, probe_len)
    ]
    if len(probes) > MAX_GENUINE:
        step = len(probes) / MAX_GENUINE
        probes = [probes[int(k * step)] for k in range(MAX_GENUINE)]
    return baseline, probes


def _material(corpus_dir: Path, base_len: int, probe_len: int) -> dict:
    out = {}
    for author in AUTHORS:
        baseline, probes = split_author(_words(corpus_dir, author), base_len, probe_len)
        if len(baseline) == N_BASELINE and probes:
            out[author] = (baseline, probes)
    return out


def _state(author: str, baseline: list[str]) -> StudentState:
    state = StudentState(student_id=f"lenlong:{author}")
    for i, text in enumerate(baseline):
        state.add_sample(
            BaselineSample(
                text=text,
                vector=_vectorise(text),
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{i}",
            )
        )
    return state


def _pieces_of(state: StudentState, text: str) -> list[str]:
    """The piece texts the builder will measure (a dry run that records)."""
    seen: list[str] = []

    def record(t: str) -> np.ndarray:
        seen.append(t)
        return np.zeros(FEATURE_DIM)

    build_length_matched_submission(
        state,
        text,
        np.zeros(FEATURE_DIM),
        record,
        unmeasured=lambda _t: np.zeros(FEATURE_DIM, bool),
    )
    return seen


def _all_texts(material: dict) -> list[str]:
    """Every text the cell will measure: past papers, new papers, and the
    pieces of every new paper (one dry state: all past papers share a
    length, so the pieces do not depend on the claimed author)."""
    texts = []
    dry = StudentState(student_id="dry")
    for baseline, probes in material.values():
        texts += baseline + probes
    for t in next(iter(material.values()))[0]:
        dry.add_sample(
            BaselineSample(
                text=t, vector=np.full(FEATURE_DIM, 0.5), provenance="verified", auth_weight=1.0
            )
        )
    for _baseline, probes in material.values():
        for p in probes:
            texts += _pieces_of(dry, p)
    return texts


def warm_cache(texts: list[str], jobs: int) -> None:
    todo = list({_key(t): t for t in texts if _key(t) not in _CACHE}.values())
    if not todo:
        return
    if jobs <= 1:
        results = map(_extract, todo)
    else:
        with mp.get_context("spawn").Pool(jobs) as pool:
            results = pool.map(_extract, todo, chunksize=2)
    for k, vec, fd, mask in results:
        _CACHE[k] = (vec, fd, mask)


def _score(state: StudentState, text: str, mode: str = "off"):
    vec, fd, _mask = _features(text)
    matched = None
    if mode != "off":
        matched = build_length_matched_submission(
            state, text, vec, _vectorise, unmeasured=_unmeasured
        )
    res = quantum_score(
        state=state,
        submission_vector=vec,
        feature_dict=fd,
        n_tokens=len(text.split()),
        scoring_config=ScoringConfig(length_matched_submission=mode),
        length_matched_submission=matched,
    )
    return float(res.authorship.deviation_score), res.recommendation.action in FLAGGED, res


def run_cell(material: dict, base_len: int, probe_len: int, engaged: bool) -> list[dict]:
    rows = []
    for author, (baseline, probes) in material.items():
        state = _state(author, baseline)
        trials = [("genuine", author, t) for t in probes]
        for other, (_b, other_probes) in material.items():
            if other != author:
                trials += [("impostor", other, t) for t in other_probes[:IMPOSTOR_PER_PAIR]]
        for kind, writer, text in trials:
            off_d, off_f, _ = _score(state, text)
            on_d, on_f, on_res = _score(state, text, "on")
            if not engaged and (on_d, on_f) != (off_d, off_f):
                raise AssertionError(f"{author}: nothing to cut, yet the score moved")
            rows.append(
                {
                    "kind": kind,
                    "claimed": author,
                    "writer": writer,
                    "cell": f"{base_len}/{probe_len}",
                    "applied": bool(on_res.length_match_submission_applied),
                    "off": off_d,
                    "on": on_d,
                    "off_flag": off_f,
                    "on_flag": on_f,
                }
            )
    return rows


def _split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    return [r for r in rows if r["kind"] == "genuine"], [r for r in rows if r["kind"] == "impostor"]


def _rate(rows: list[dict], key: str) -> float:
    return float(np.mean([r[key] for r in rows])) if rows else float("nan")


def _auc(rows: list[dict], key: str) -> float:
    gen, imp = _split(rows)
    if not gen or not imp:
        return float("nan")
    return auc(np.array([r[key] for r in gen]), np.array([r[key] for r in imp]))


def catch_at_matched_bar(rows: list[dict], arm: str, target_flag_rate: float) -> float:
    """Catch rate of ``arm`` when its bar (on deviation_score) is moved until
    it flags honest papers at ``target_flag_rate``."""
    gen, imp = _split(rows)
    scores = np.sort(np.array([r[arm] for r in gen]))[::-1]
    k = int(math.floor(target_flag_rate * len(scores)))
    bar = scores[k - 1] if k > 0 else float("inf")
    return float(np.mean([r[arm] >= bar for r in imp]))


def _by_author_ci(rows: list[dict], stat, n_boot: int = 1000, seed: int = 0) -> list[float]:
    by_author: dict[str, list[dict]] = {}
    for r in rows:
        by_author.setdefault(r["claimed"], []).append(r)
    names = sorted(by_author)
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        sample = [r for n in rng.choice(names, size=len(names)) for r in by_author[n]]
        v = stat(sample)
        if np.isfinite(v):
            vals.append(v)
    return [round(float(np.percentile(vals, 2.5)), 4), round(float(np.percentile(vals, 97.5)), 4)]


def _flag_drop(rows: list[dict]) -> float:
    gen, _ = _split(rows)
    return _rate(gen, "off_flag") - _rate(gen, "on_flag")


def summarise(rows: list[dict]) -> dict:
    gen, imp = _split(rows)
    out = {
        "n_genuine": len(gen),
        "n_impostor": len(imp),
        "n_claimed_authors": len({r["claimed"] for r in gen}),
        "genuine_engagement": round(_rate(gen, "applied"), 4),
    }
    for arm in ARMS:
        out[arm] = {
            "genuine_flag_rate": round(_rate(gen, f"{arm}_flag"), 4),
            "impostor_catch_rate": round(_rate(imp, f"{arm}_flag"), 4),
            "auc": round(_auc(rows, arm), 4),
            "mean_genuine_deviation": round(_rate(gen, arm), 4),
            "mean_impostor_deviation": round(_rate(imp, arm), 4),
        }
    out["off_catch_at_on_flag_rate"] = round(
        catch_at_matched_bar(rows, "off", out["on"]["genuine_flag_rate"]), 4
    )
    out["flag_drop"] = round(_flag_drop(rows), 4)
    out["flag_drop_ci95"] = _by_author_ci(rows, _flag_drop)
    out["delta_auc_ci95"] = _by_author_ci(rows, lambda s: _auc(s, "on") - _auc(s, "off"))
    return out


def verdict(summary: dict) -> dict:
    off, on = summary["off"], summary["on"]
    engaged = (
        summary["genuine_engagement"] >= MIN_ENGAGEMENT
        and summary["n_genuine"] >= MIN_GENUINE
        and off["genuine_flag_rate"] >= MIN_OFF_FLAG_RATE
    )
    honest = summary["flag_drop"] >= MIN_FLAG_DROP and summary["flag_drop_ci95"][0] > 0
    separation = off["auc"] - on["auc"] <= MAX_AUC_DROP
    catch = summary["off_catch_at_on_flag_rate"] - on["impostor_catch_rate"] <= MAX_CATCH_DROP
    if not engaged:
        result = "uninformative"
    elif honest and separation and catch:
        result = "pass"
    else:
        result = "fail"
    return {
        "verdict": result,
        "E_engagement": engaged,
        "H_honest": honest,
        "C1_separation": separation,
        "C2_catch": catch,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="write the JSON report here")
    ap.add_argument("--jobs", type=int, default=max(1, (mp.cpu_count() or 2) - 1))
    args = ap.parse_args(argv)
    corpus_dir = _ROOT / "validation" / "corpus"

    cells, pooled = [], []
    for base_len, probe_len in ENGAGED_CELLS + REFERENCE_CELLS:
        engaged = (base_len, probe_len) in ENGAGED_CELLS
        t0 = time.perf_counter()
        material = _material(corpus_dir, base_len, probe_len)
        warm_cache(_all_texts(material), args.jobs)
        rows = run_cell(material, base_len, probe_len, engaged)
        s = summarise(rows)
        if engaged:
            pooled += rows
        cells.append(
            {"baseline_words": base_len, "probe_words": probe_len, "engaged": engaged, **s}
        )
        print(
            f"past {base_len:>4}w / new {probe_len:>4}w  "
            f"n={s['n_genuine']:>3}g/{s['n_impostor']:>4}i  "
            + "  ".join(
                f"{arm}: honest {s[arm]['genuine_flag_rate']:.1%} caught "
                f"{s[arm]['impostor_catch_rate']:.1%} AUC {s[arm]['auc']:.3f}"
                for arm in ARMS
            )
            + f"  [{time.perf_counter() - t0:.0f}s]",
            file=sys.stderr,
        )
    total = summarise(pooled)
    v = verdict(total)
    print(f"\npooled (engaged cells): {json.dumps(total, indent=1)}")
    print(f"VERDICT: {v['verdict'].upper()}  {v}")
    if args.out:
        report = {"cells": cells, "pooled": total, "verdict": v}
        Path(args.out).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
