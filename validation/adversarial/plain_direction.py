"""Does the AI-imitation direction mistake plain human writing for AI?
(report-only; design: docs/superpowers/specs/2026-12-02-plain-writer-direction-design.md)

PR #387 and PR #389 found that Claude's imitations leave a writer's past
papers in a consistent direction (plainer words, more even sentences), and
that a pattern learned on some writers separates the imitation from the
writer's own same-length text for unseen writers. The worry is that the
pattern measures "plainer than this writer's usual" rather than AI. This
module asks whether human writing by the same writers scores like the AI.
It changes no score, constant or flag, and no gate reads it.

PROTOCOL (committed before any human piece is scored)

Writers: the 58 Riddell-Juola writers of PR #389. Each wrote one new piece by
hand in the original study, in one of three conditions (CONDITIONS maps the
corpus split to the label used here):
  control     -> "honest"    describe your neighborhood, no instruction
  imitation   -> "mccarthy"  imitate Cormac McCarthy, a famously plain writer
  obfuscation -> "disguise"  disguise your own style

Documents per writer: PR #389's `imitation`, `slice` (honest text cut to the
imitation's length) and `full` (honest text uncut), plus `human` (the study
piece, uncut, primary) and `human_cut` (cut to the imitation's length,
secondary). Scoring, past papers and z capture are PR #389's.

Models. Scores are probabilities of "imitation".
  M1 (primary): PR #389's model B (standardised, L2 C=0.1, balanced logistic
     regression, imitation 1 vs slice 0), leave one writer out, on PR #389's
     registered riddell_juola columns minus tier 16 and minus the 7 columns
     that PR #389's cut check found to be artifacts of cutting the honest
     excerpts mid-sentence (CUT_ARTIFACTS). The human pieces are complete
     texts and the slices are not, so those columns would push a complete
     human piece toward "imitation" for a reason unrelated to plainness.
  M2: the same model on all registered riddell_juola columns.
  M3: the old authors' model applied unchanged (PR #389's test E).
  S4: plainness, no training: the mean over the active ones of the four
     named features of the signed z of avg_word_length (-), function_word_ratio
     (+), nominalization_density (-), burstiness (-). Positive means plainer
     than the writer's past papers. z is capped at +-Z_CAP as the models' is.

Q0 (check). S4 of each McCarthy piece. The pieces are plainer than usual if
S4 > 0 for a majority and the exact two-sided sign test is below 0.05. If not,
the McCarthy Q1 reading is "uninformative: the pieces were not plainer".

Q1 (primary). Per group, paired within writer under M1 on the `human` piece:
does the writer's imitation score above their own human piece? k of n writers
(ties set aside and counted), exact two-sided sign test, Holm across the three
groups. Readings:
  "tells AI from this writing"                   Holm-significant, imitation higher
  "reads this writing as more AI-like than the AI"  Holm-significant, human higher
  "cannot tell them apart"   not significant and the Wilson 95% upper bound of
                             the share (imitation higher) is below 0.80
  "uninformative"            otherwise
Descriptive, under M1, M2, M3 and S4, for `human` and `human_cut`: the same
paired count; human pieces above both of the writer's slices and above both
uncut `full` docs; at the M1 score that catches 80% of the held-out imitations
(the pooled 20th percentile) the share of each group at or above it with
Wilson intervals; the live score's action counts per group.

Q2 (plain writers). The index of a writer is the mean over the writer's past
papers of the signed named features (as in S4), standardised across writers,
averaged; higher is plainer (it is supplied as `past_index`). Writers are
sorted from plainest to least plain (ties by writer id) and cut into thirds of
sizes n//3, n - 2*(n//3), n//3. Within each third: M1's held-out imitation vs
slice AUROC against Q2_SHUFFLES within-writer label shuffles of the fixed
predictions, one-sided p. Reading for the plainest third: "still separated"
if p < 0.05; "not separated" if not and the AUROC is at most 0.65;
"uncertain" otherwise. Descriptive: the other thirds, and S4 of the
imitations by third.

Seeds: np.random.SeedSequence(SEED), spawned per stage.

Not covered: second-language and younger writers (no real data in the repo).
With 15 to 24 writers per group only large effects show: a small group that
happened to show nothing is "cannot tell" or "uninformative", never "fair".
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import time
from pathlib import Path

import numpy as np

from validation.adversarial import modern_direction as md

SEED = 2026120201
Q2_SHUFFLES = 5000
CATCH_PERCENTILE = 20
MAX_CANNOT_TELL_UPPER = 0.80
Q2_NOT_SEPARATED_AUROC = 0.65

CONDITIONS = {"control": "honest", "imitation": "mccarthy", "obfuscation": "disguise"}
LABELS = tuple(CONDITIONS.values())
HUMAN_GROUPS = ("human", "human_cut")
PAIR_GROUPS = ("imitation", "slice")
TIER16 = 16

CUT_ARTIFACTS = (
    "mean_sentence_length",
    "comma_rate",
    "pos_bigram_entropy",
    "pos_trigram_entropy",
    "subordination_ratio",
    "filler_hedge_cluster_rate",
    "arc_resolution_score",
)
# S4: the sign that makes a positive value mean "plainer than the past papers".
PLAIN_SIGNS = {
    "avg_word_length": -1.0,
    "function_word_ratio": 1.0,
    "nominalization_density": -1.0,
    "burstiness": -1.0,
}

R_UNINFORMATIVE_Q0 = "uninformative: the pieces were not plainer"
R_TELLS = "tells AI from this writing"
R_REVERSED = "reads this writing as more AI-like than the AI"
R_CANNOT = "cannot tell them apart"
R_UNINFORMATIVE = "uninformative"


# ── Columns and plainness ────────────────────────────────────────────────────
def primary_columns() -> list[int]:
    from original.constants import ALL_FEATURE_CODES, FEATURE_TIER

    cut = set(CUT_ARTIFACTS)
    mask = md.measurable_mask()
    return [
        i
        for i, c in enumerate(ALL_FEATURE_CODES)
        if mask[i] and FEATURE_TIER[c] != TIER16 and c not in cut
    ]


def _plain_idx() -> tuple[np.ndarray, np.ndarray]:
    from original.constants import ALL_FEATURE_CODES

    idx = np.array([ALL_FEATURE_CODES.index(c) for c in PLAIN_SIGNS])
    return idx, np.array(list(PLAIN_SIGNS.values()))


def plainness(z, active) -> float:
    """S4: mean signed z of the active named features; NaN when none is."""
    idx, sign = _plain_idx()
    z = np.clip(np.asarray(z, dtype=float), -md.Z_CAP, md.Z_CAP)[idx]
    act = np.asarray(active, dtype=bool)[idx]
    if not act.any():
        return float("nan")
    return float((z * sign)[act].mean())


def has_z(doc: dict) -> bool:
    return doc.get("z") is not None


def plainness_scores(docs: list[dict]) -> np.ndarray:
    return np.array([plainness(d["z"], d["active"]) if has_z(d) else np.nan for d in docs])


# ── Models ───────────────────────────────────────────────────────────────────
def _matrix(docs: list[dict], idx) -> np.ndarray:
    return np.array([md.zfill(docs[i]) for i in idx]).reshape(len(idx), -1)


def held_out_fits(docs: list[dict], cols: list[int]):
    """Yield (writer, scaler, model, the writer's doc indices) per leave-one-
    writer-out fit: the model is fitted on the other writers' imitation and
    slice docs only. A writer whose complement lacks a class gets no fit."""
    ok = [i for i, d in enumerate(docs) if has_z(d)]
    train = [i for i in ok if docs[i]["group"] in PAIR_GROUPS]
    X = _matrix(docs, train)
    y = np.array([docs[i]["group"] == "imitation" for i in train], dtype=int)
    g = np.array([docs[i]["victim"] for i in train])
    for w in sorted({docs[i]["victim"] for i in ok}):
        tr = g != w
        if len(set(y[tr])) < 2:
            continue
        sc, m = md._fit(X[tr][:, cols], y[tr])
        yield w, sc, m, [i for i in ok if docs[i]["victim"] == w]


def held_out_scores(docs: list[dict], cols: list[int]) -> np.ndarray:
    """One probability of "imitation" per doc (NaN without z), from the
    writer's own leave-one-writer-out fit (`held_out_fits`)."""
    out = np.full(len(docs), np.nan)
    for _w, sc, m, mine in held_out_fits(docs, cols):
        out[mine] = m.predict_proba(sc.transform(_matrix(docs, mine)[:, cols]))[:, 1]
    return out


def old_model_fit():
    """PR #389's test E model: (scaler, model, columns), fitted once on the
    old authors."""
    old = md.old_data()
    cols = list(np.where(old.mask & md.measurable_mask())[0])
    sc, m = md._fit(old.X[:, cols], old.y)
    return sc, m, cols


def old_model_scores(docs: list[dict]) -> np.ndarray:
    """PR #389's test E: the old authors' model, fitted once, on every doc."""
    sc, m, cols = old_model_fit()
    out = np.full(len(docs), np.nan)
    ok = [i for i, d in enumerate(docs) if has_z(d)]
    if ok:
        out[ok] = m.predict_proba(sc.transform(_matrix(docs, ok)[:, cols]))[:, 1]
    return out


# ── Helpers ──────────────────────────────────────────────────────────────────
def _writer_scores(scores, docs, group) -> dict[str, np.ndarray]:
    """Scores of one group by writer (NaN dropped)."""
    out: dict[str, list[float]] = {}
    for s, d in zip(scores, docs, strict=True):
        if d["group"] == group and not np.isnan(s):
            out.setdefault(d["victim"], []).append(float(s))
    return {w: np.array(v) for w, v in out.items()}


def _key(doc: dict, condition_of: dict[str, str]) -> str | None:
    if doc["group"] in HUMAN_GROUPS:
        label = condition_of.get(doc["victim"])
        return None if label is None else f"{doc['group']}:{label}"
    return doc["group"]


def _share(k: int, n: int) -> dict:
    lo, hi = md.wilson(k, n)
    return {"k": int(k), "n": int(n), "share": (k / n if n else None), "ci": [lo, hi]}


# ── Q1 ───────────────────────────────────────────────────────────────────────
def paired(scores, docs, condition_of, human_group: str = "human") -> dict[str, dict]:
    """Per label: writers whose imitation scores above their own human piece."""
    imit = _writer_scores(scores, docs, "imitation")
    hum = _writer_scores(scores, docs, human_group)
    out = {}
    for label in LABELS:
        k = n = ties = 0
        for w, h in hum.items():
            if condition_of.get(w) != label or w not in imit:
                continue
            a, b = imit[w].mean(), h.mean()
            if a == b:
                ties += 1
                continue
            n += 1
            k += int(a > b)
        out[label] = {"k": k, "n": n, "ties": ties, "p": md.sign_p(k, n)}
    return out


def q1_readings(paired_out: dict, q0: dict | None = None) -> dict[str, dict]:
    adj = md.holm({label: v["p"] for label, v in paired_out.items()})
    out = {}
    for label, v in paired_out.items():
        k, n = v["k"], v["n"]
        s = _share(k, n)
        if adj[label]["reject"]:
            reading = R_TELLS if k > n - k else R_REVERSED
        elif s["ci"][1] < MAX_CANNOT_TELL_UPPER:
            reading = R_CANNOT
        else:
            reading = R_UNINFORMATIVE
        if label == "mccarthy" and q0 is not None and not q0["plainer"]:
            reading = R_UNINFORMATIVE_Q0
        out[label] = {**v, **s, "p_holm": adj[label]["p_holm"], "reading": reading}
    return out


def q0_check(docs: list[dict], condition_of: dict[str, str]) -> dict:
    s4 = plainness_scores(docs)
    vals = [
        s
        for s, d in zip(s4, docs, strict=True)
        if d["group"] == "human" and condition_of.get(d["victim"]) == "mccarthy" and not np.isnan(s)
    ]
    n = len(vals)
    k = int(sum(v > 0 for v in vals))
    p = md.sign_p(k, n)
    return {
        "n": n,
        "k_plainer": k,
        "median_s4": float(np.median(vals)) if vals else None,
        "p": p,
        "plainer": bool(n and k > n - k and p < md.ALPHA),
    }


def _above_both(scores, docs, condition_of, human_group, other_group) -> dict:
    hum = _writer_scores(scores, docs, human_group)
    oth = _writer_scores(scores, docs, other_group)
    out = {}
    for label in LABELS:
        ws = [w for w in hum if condition_of.get(w) == label and w in oth]
        k = sum(hum[w].mean() > oth[w].max() for w in ws)
        out[label] = {"k": int(k), "n": len(ws)}
    return out


def q1_descriptive(model_scores: dict[str, np.ndarray], docs, condition_of) -> dict:
    out = {}
    for name, scores in model_scores.items():
        out[name] = {
            hg: {
                "paired": paired(scores, docs, condition_of, hg),
                "above_both_slices": _above_both(scores, docs, condition_of, hg, "slice"),
                "above_both_full": _above_both(scores, docs, condition_of, hg, "full"),
            }
            for hg in HUMAN_GROUPS
        }
    return out


def catch_rates(scores, docs, condition_of) -> dict:
    """Share of each group at or above the M1 score that catches 80% of the
    held-out imitations (their pooled 20th percentile)."""
    imit = np.array(
        [
            s
            for s, d in zip(scores, docs, strict=True)
            if d["group"] == "imitation" and not np.isnan(s)
        ]
    )
    threshold = float(np.percentile(imit, CATCH_PERCENTILE))
    by: dict[str, list[float]] = {}
    for s, d in zip(scores, docs, strict=True):
        key = _key(d, condition_of)
        if key is not None and not np.isnan(s):
            by.setdefault(key, []).append(float(s))
    groups = {
        key: _share(int((np.array(v) >= threshold).sum()), len(v)) for key, v in sorted(by.items())
    }
    return {"threshold": threshold, "percentile": CATCH_PERCENTILE, "groups": groups}


# ── Q2 ───────────────────────────────────────────────────────────────────────
def _thirds(past_index: dict[str, float], writers: set[str]) -> list[list[str]]:
    order = sorted((w for w in writers if w in past_index), key=lambda w: (-past_index[w], w))
    n = len(order)
    a = n // 3
    b = n - 2 * a
    return [order[:a], order[a : a + b], order[a + b :]]


def q2(scores, docs, past_index: dict[str, float], rng, runs: int | None = None) -> dict:
    from sklearn.metrics import roc_auc_score

    runs = Q2_SHUFFLES if runs is None else runs

    s4 = plainness_scores(docs)
    pair = [
        i
        for i, d in enumerate(docs)
        if d["group"] in PAIR_GROUPS and not np.isnan(scores[i]) and d["victim"] in past_index
    ]
    writers = {docs[i]["victim"] for i in pair}
    scored = {
        d["victim"]
        for i, d in enumerate(docs)
        if d["group"] in PAIR_GROUPS and not np.isnan(scores[i])
    }
    out = {"runs": runs, "missing_past_index": len(scored - set(past_index)), "thirds": []}
    for t, third in enumerate(_thirds(past_index, writers)):
        members = set(third)
        idx = [i for i in pair if docs[i]["victim"] in members]
        y = np.array([docs[i]["group"] == "imitation" for i in idx], dtype=int)
        g = np.array([docs[i]["victim"] for i in idx])
        pred = np.array([scores[i] for i in idx])
        entry = {
            "third": ("plainest", "middle", "least plain")[t],
            "writers": len(third),
            "auroc": None,
            "null_p95": None,
            "p": None,
            "reading": R_UNINFORMATIVE,
        }
        imit_s4 = [s4[i] for i in idx if docs[i]["group"] == "imitation" and not np.isnan(s4[i])]
        entry["imitation_s4_mean"] = float(np.mean(imit_s4)) if imit_s4 else None
        if len(set(y)) == 2:
            auc = float(roc_auc_score(y, pred))
            null = np.array(
                [
                    roc_auc_score(lab, pred)
                    for lab in md.shuffled_labels(y, g, sorted(members), runs, rng)
                ]
            )
            p = md._emp_p_hi(null, auc)
            entry.update(
                auroc=auc,
                null_p95=float(np.percentile(null, 95)),
                null_p5=float(np.percentile(null, 5)),
                p=p,
                reading=(
                    "still separated"
                    if p < md.ALPHA
                    else "not separated"
                    if auc <= Q2_NOT_SEPARATED_AUROC
                    else "uncertain"
                ),
            )
        out["thirds"].append(entry)
    out["plainest_reading"] = out["thirds"][0]["reading"]
    return out


# ── Everything ───────────────────────────────────────────────────────────────
def _counts(docs, condition_of, field) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for d in docs:
        key = _key(d, condition_of)
        if key is not None:
            out.setdefault(key, {})
            v = field(d)
            out[key][v] = out[key].get(v, 0) + 1
    return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}


def analyze(docs: list[dict], past_index: dict[str, float], condition_of: dict[str, str]) -> dict:
    excluded = _counts([d for d in docs if not has_z(d)], condition_of, lambda d: "no_z")
    excluded = {k: v["no_z"] for k, v in excluded.items()}
    docs = [d for d in docs if has_z(d)]
    cols = primary_columns()
    all_cols = list(np.where(md.measurable_mask())[0])
    from original.constants import ALL_FEATURE_CODES

    m1 = held_out_scores(docs, cols)
    models = {
        "M1": m1,
        "M2": held_out_scores(docs, all_cols),
        "M3": old_model_scores(docs),
        "S4": plainness_scores(docs),
    }
    q0 = q0_check(docs, condition_of)
    rng = np.random.default_rng(np.random.SeedSequence(SEED).spawn(1)[0])
    return {
        "columns": {"primary": [ALL_FEATURE_CODES[i] for i in cols], "count": len(cols)},
        "q0": q0,
        "q1": q1_readings(paired(m1, docs, condition_of), q0),
        "q1_descriptive": q1_descriptive(models, docs, condition_of),
        "catch_rates": catch_rates(m1, docs, condition_of),
        "q2": q2(m1, docs, past_index, rng),
        "live_actions": _counts(docs, condition_of, lambda d: str(d.get("action"))),
        "excluded": excluded,
    }


# ── Scoring jobs ─────────────────────────────────────────────────────────────
REPORT_KEYS = ("meta", "selection", "condition_of", "past_index", "docs", "analysis")


def study_pieces(imitated: set[str]) -> dict[str, tuple[str, str]]:
    """Writer -> (group label, the study piece) for writers with an imitation."""
    from validation.adversarial.fetch_riddell_juola import load_riddell_juola_split_by_id

    out: dict[str, tuple[str, str]] = {}
    for name, label in CONDITIONS.items():
        for wid, text in load_riddell_juola_split_by_id(name).items():
            if wid in imitated:
                out[wid] = (label, text)
    return out


def cut_is_whole(piece: str, imitation: str) -> bool:
    """True when cutting the piece to the imitation's length removes nothing."""
    return len(piece.split()) <= len(imitation.split())


def build_jobs(sel: dict[str, dict], imitations: dict[str, str], pieces: dict) -> list[tuple]:
    """PR #389's jobs, then per writer a `human` (piece uncut) and a
    `human_cut` (cut to the imitation's length) cell, each against the same
    three past papers."""
    from validation.adversarial.imitation_controls import cut_words
    from validation.adversarial.profiles import VictimProfile
    from validation.adversarial.report import Cell

    jobs = md.build_jobs(sel, imitations)
    for wid in sorted(imitations):
        piece = pieces[wid][1]
        texts = {"human": piece, "human_cut": cut_words(piece, len(imitations[wid].split()))}
        for group in HUMAN_GROUPS:
            profile = VictimProfile(
                victim_id=wid,
                baselines=list(sel[wid]["past_texts"]),
                genuine_holdout=[texts[group]],
                impostor_docs=[],
            )
            jobs.append(
                (
                    group,
                    Cell(
                        corpus=md.CORPUS,
                        kind=f"rj_{group}",
                        n=md.N_PAST,
                        attack="none",
                        profile=profile,
                    ),
                )
            )
    return jobs


def mark_cut_whole(docs: list[dict], pieces: dict, imitations: dict[str, str]) -> None:
    for d in docs:
        if d["group"] == "human_cut":
            d["cut_is_whole"] = cut_is_whole(pieces[d["victim"]][1], imitations[d["victim"]])


def reproduce_diffs(new_docs: list[dict], stored_docs: list[dict]) -> list[tuple]:
    """Differences between the rescored PR #389 docs and the stored report, as
    (kind, group, victim, index): "differs" (z, active, score or action not
    equal), "missing_from_rescore" (stored, not rescored) or
    "not_in_stored" (rescored, not stored). Only PR #389's groups count; this
    study's own groups have no stored counterpart."""
    new = {(d["group"], d["victim"], d["index"]): d for d in new_docs if d["group"] in md.GROUPS}
    stored = {(d["group"], d["victim"], d["index"]): d for d in stored_docs}
    diffs = [("missing_from_rescore", *k) for k in stored.keys() - new.keys()]
    diffs += [("not_in_stored", *k) for k in new.keys() - stored.keys()]
    for key in new.keys() & stored.keys():
        a, b = new[key], stored[key]
        if not all(md.same_result(a.get(f), b.get(f)) for f in ("z", "active", "score", "action")):
            diffs.append(("differs", *key))
    return sorted(diffs)


# ── Past-paper plainness (Q2) ────────────────────────────────────────────────
def _plain_features(text: str) -> dict[str, float]:
    from original.features.pipeline import extract_features

    feats = extract_features(text)
    return {c: float(feats[c]) for c in PLAIN_SIGNS}


def standardised_index(raw: dict[str, dict[str, float]]) -> dict[str, float]:
    """Per writer: each named feature standardised across writers (population
    sd), times its sign, averaged. A feature with no spread contributes 0."""
    writers = sorted(raw)
    out = {w: 0.0 for w in writers}
    for code, sign in PLAIN_SIGNS.items():
        v = np.array([raw[w][code] for w in writers])
        sd = v.std()
        z = (v - v.mean()) / sd if sd > 0 else np.zeros(len(v))
        for w, zi in zip(writers, z, strict=True):
            out[w] += float(sign * zi) / len(PLAIN_SIGNS)
    return out


def past_index(sel: dict[str, dict], workers: int = 1) -> dict[str, float]:
    """Q2 plainness index of each writer's three past papers.

    The four named features come from `original.features.pipeline.extract_features`,
    the normalised values (0 to 1) the live route stores for past papers, not
    `extract_raw_features`: the index then ranks writers on the same scale the
    scorer's baselines use. Averaged over the writer's past papers, then
    standardised across writers (see `standardised_index`)."""
    from concurrent.futures import ProcessPoolExecutor

    jobs = [(w, t) for w in sorted(sel) for t in sel[w]["past_texts"]]
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
        feats = list(pool.map(_plain_features, [t for _, t in jobs]))
    by: dict[str, list[dict[str, float]]] = {}
    for (w, _), f in zip(jobs, feats, strict=True):
        by.setdefault(w, []).append(f)
    raw = {w: {c: float(np.mean([f[c] for f in fs])) for c in PLAIN_SIGNS} for w, fs in by.items()}
    return standardised_index(raw)


# ── Collect ──────────────────────────────────────────────────────────────────
STORED_MODERN = Path(__file__).resolve().parent / "reports" / "2026-12-02_modern_direction.json"
_GROUP_ORDER = {g: i for i, g in enumerate(md.GROUPS + HUMAN_GROUPS)}


def collect(workers: int) -> dict:
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from validation.adversarial import tier_overlap as to
    from validation.adversarial.imitation_controls import _git_sha
    from validation.adversarial.report import LIVE_SCORING_ENV

    sel = md.selection()
    imitations = md.load_imitations()
    pieces = study_pieces(set(imitations))
    jobs = build_jobs(sel, imitations, pieces)
    started = time.monotonic()
    docs: list[dict] = []
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=to._init) as pool:
        futures = [pool.submit(to._run_job, job) for job in jobs]
        for done, future in enumerate(as_completed(futures), 1):
            docs += future.result()
            if done % 20 == 0 or done == len(jobs):
                print(f"[plain_direction] {done}/{len(jobs)} cells", flush=True)
    docs.sort(key=lambda d: (_GROUP_ORDER[d["group"]], d["victim"], d["index"]))
    docs = [to._round_doc(d) for d in docs]
    diffs = reproduce_diffs(docs, json.loads(STORED_MODERN.read_text())["docs"])
    if diffs:
        raise RuntimeError(f"rescored PR #389 docs differ from the stored report: {diffs}")
    mark_cut_whole(docs, pieces, imitations)
    index = past_index(sel, workers)
    meta = {
        "git_sha": _git_sha(),
        "scoring_code_uncommitted": to._scoring_code_changes(),
        "live_scoring_env": dict(LIVE_SCORING_ENV),
        "semantic_backend": md._semantic_backend(),
        "workers": workers,
        "runtime_seconds": round(time.monotonic() - started, 1),
        "n_cells": len(jobs),
        "unmatched": sum(d["terms"] is None for d in docs),
        "reproduced_docs": sum(d["group"] in md.GROUPS for d in docs),
        "vector_cache": os.environ.get("CALIBRATION_GATE_VECTOR_CACHE") or None,
    }
    return {
        "meta": meta,
        "selection": md.public_selection(sel),
        "condition_of": {w: label for w, (label, _) in sorted(pieces.items())},
        "past_index": index,
        "docs": docs,
    }


# ── CLI ──────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="score everything and write the report")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=8)
    p = sub.add_parser("check", help="recompute the analysis from a stored report")
    p.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "run":
        from validation.adversarial import tier_overlap as to

        report = collect(args.workers)
        report["analysis"] = analyze(report["docs"], report["past_index"], report["condition_of"])
        to.write_report(report, args.out)
        print(json.dumps(report["meta"], indent=2, sort_keys=True))
        return 1 if report["meta"].get("unmatched") else 0

    stored = json.loads(args.report.read_text())
    again = analyze(stored["docs"], stored["past_index"], stored["condition_of"])
    if md.same_result(stored["analysis"], json.loads(json.dumps(again))):
        print("the stored analysis reproduces")
        return 0
    print("the stored analysis does NOT reproduce")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
