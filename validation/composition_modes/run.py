"""Real-writing check of how much a change in how a paper is made moves
Original's habits (2026-12-19). Not synthetic: the Riddell-Juola corpus
(validation/adversarial/corpus/riddell_juola/, CC0, adult crowd workers).

Each participant has earlier writing (baselines/) and wrote one new piece
under one condition: ``control`` (no instruction), ``obfuscation`` (asked
to hide their own style) or ``imitation`` (asked to write like Cormac
McCarthy). Obfuscation and imitation stand in for "the same student, but the
paper was made differently": the writer is genuine, the style was changed on
purpose. Every participant's past papers are the first 4 of their baselines.

For each genuine piece we score it against its own writer's 4 past papers
and against every other participant's 4 past papers (other-writer trials,
control pieces only). Reported per condition: the engine's
``deviation_score``, AUC of own-writer vs other-writer, and for each habit
family the share of habits outside the writer's past-paper range.

Translation is NOT run here: no offline translation model was reachable
from the build environment. Run ``python -m validation.composition_modes.run``.
Rules fixed before the first run: 4 past papers, first 4 sorted by name;
every piece used whole; v1 measurement (``feature_vector``); no flags; no
retuning on the result.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from original import composition_mode as cm
from original.constants import ALL_FEATURE_CODES
from original.features.pipeline import feature_vector
from original.quantum.scoring import score as quantum_score
from original.quantum.state import BaselineSample, StudentState

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "validation" / "adversarial" / "corpus" / "riddell_juola"
OUT = Path(__file__).resolve().parent / "report_2026-12-19.json"
N_PAST = 4
COL = {c: i for i, c in enumerate(ALL_FEATURE_CODES)}

FAMILIES = {
    "punctuation": cm._PUNCTUATION,
    "mistakes": cm._ERRORS,
    "layout": cm._LAYOUT,
    "letter patterns": cm._LETTERS,
    "vocabulary": cm._VOCABULARY,
    "small words": cm._SMALL_WORDS,
    "linking words": cm._LINKS,
    "grammar": cm._GRAMMAR,
    "sentence length": ("mean_sentence_length", "sentence_length_variance", "burstiness"),
    "voice": (
        "contraction_rate",
        "first_person_ratio",
        "hedging_density",
        "epistemic_certainty_ratio",
    ),
}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").strip()


def _past(pid: str) -> list[str]:
    files = sorted((CORPUS / "baselines" / pid).glob("*.txt"))
    return [_read(f) for f in files[:N_PAST]]


def _state(pid: str, texts: list[str]) -> StudentState:
    samples = [
        BaselineSample(
            text=t,
            vector=feature_vector(t),
            provenance="verified",
            auth_weight=0.7,
            assignment="baseline",
            submitted_at="2026-01-01T00:00:00",
        )
        for t in texts
    ]
    return StudentState(student_id=pid, samples=samples)


def _auc(pos: list[float], neg: list[float]) -> float | None:
    """P(own-writer distance < other-writer distance), ties half."""
    if not pos or not neg:
        return None
    wins = sum((p < n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def _auc_interval(
    pos: list[float], neg_by_writer: dict[str, list[float]], seed: int = 20261219
) -> list[float] | None:
    """95% interval by resampling own pieces and other-writer pieces (by the
    piece's author), 1000 draws, fixed seed."""
    if len(pos) < 2 or not neg_by_writer:
        return None
    rng = np.random.default_rng(seed)
    keys = sorted(neg_by_writer)
    draws = []
    for _ in range(1000):
        p = [pos[i] for i in rng.integers(0, len(pos), len(pos))]
        n = [d for k in rng.choice(keys, len(keys)) for d in neg_by_writer[k]]
        a = _auc(p, n)
        if a is not None:
            draws.append(a)
    return [round(float(np.percentile(draws, 2.5)), 3), round(float(np.percentile(draws, 97.5)), 3)]


def main() -> int:
    pieces = {
        cond: {f.stem: _read(f) for f in sorted((CORPUS / cond).glob("*.txt"))}
        for cond in ("control", "obfuscation", "imitation")
    }
    writers = sorted(
        {pid for c in pieces.values() for pid in c}
        & {d.name for d in (CORPUS / "baselines").iterdir() if len(list(d.glob("*.txt"))) >= N_PAST}
    )
    past = {pid: _past(pid) for pid in writers}
    states = {pid: _state(pid, past[pid]) for pid in writers}
    past_vecs = {pid: np.array([s.vector for s in states[pid].samples]) for pid in writers}

    measured: dict[str, np.ndarray] = {}

    def score(pid: str, text: str) -> tuple[float, np.ndarray]:
        # The paper's own measurement (feature_vector), which does not depend
        # on whose past papers it is compared with; the 7 comparison codes
        # are never compared by score() (baseline_scope.py), so they are not
        # computed here.
        if text not in measured:
            measured[text] = np.asarray(feature_vector(text), dtype=float)
        vec = measured[text]
        feats = dict(zip(ALL_FEATURE_CODES, vec.tolist(), strict=True))
        r = quantum_score(states[pid], vec, feats, submission_id="cm", n_tokens=len(text.split()))
        return float(r.authorship.deviation_score), vec

    own: dict[str, list[float]] = {c: [] for c in pieces}
    outside: dict[str, dict[str, list[float]]] = {c: {f: [] for f in FAMILIES} for c in pieces}
    vec_cache: dict[tuple[str, str], np.ndarray] = {}
    for cond, by in pieces.items():
        for pid, text in by.items():
            if pid not in states:
                continue
            d, vec = score(pid, text)
            own[cond].append(d)
            vec_cache[(cond, pid)] = vec
            lo, hi = past_vecs[pid].min(axis=0), past_vecs[pid].max(axis=0)
            for fam, codes in FAMILIES.items():
                idx = [COL[c] for c in codes]
                out = [(vec[i] < lo[i] - 1e-9) or (vec[i] > hi[i] + 1e-9) for i in idx]
                outside[cond][fam].append(float(np.mean(out)))
        print(cond, len(own[cond]), file=sys.stderr)

    # Other-writer trials: every control piece against every other writer's past papers.
    other: list[float] = []
    other_by: dict[str, list[float]] = {}
    other_out: dict[str, list[float]] = {f: [] for f in FAMILIES}
    for author, text in pieces["control"].items():
        if author not in states:
            continue
        for pid in writers:
            if pid == author:
                continue
            d, vec = score(pid, text)
            other.append(d)
            other_by.setdefault(author, []).append(d)
            lo, hi = past_vecs[pid].min(axis=0), past_vecs[pid].max(axis=0)
            for fam, codes in FAMILIES.items():
                idx = [COL[c] for c in codes]
                other_out[fam].append(
                    float(
                        np.mean([(vec[i] < lo[i] - 1e-9) or (vec[i] > hi[i] + 1e-9) for i in idx])
                    )
                )

    report = {
        "status": "Real writing (Riddell-Juola, CC0, adult crowd workers), not student writing. "
        "Translation not run (no offline translation model reachable).",
        "past_papers": N_PAST,
        "writers": len(writers),
        "n": {c: len(v) for c, v in own.items()} | {"other_writer_trials": len(other)},
        "median_deviation": {c: round(float(np.median(v)), 3) for c, v in own.items()}
        | {"other_writer": round(float(np.median(other)), 3)},
        "auc_own_vs_other": {
            c: (round(a, 3) if (a := _auc(v, other)) is not None else None) for c, v in own.items()
        },
        "auc_95_interval": {c: _auc_interval(v, other_by) for c, v in own.items()},
        "share_of_habits_outside_past_range": {
            fam: {c: round(float(np.mean(outside[c][fam])), 3) for c in pieces}
            | {"other_writer": round(float(np.mean(other_out[fam])), 3)}
            for fam in FAMILIES
        },
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
