"""
validation/adversarial/direction.py: report-only. Which way do gate G-A2's AI
imitations and the authors' own same-length excerpts move from the authors'
past papers, measurement by measurement and tier by tier?

The tier-overlap report (`tier_overlap.py`, 2026-11-30) found that both short
groups sit about as far from the past papers as each other, and that the
score does not tell them apart. Distance has no direction. This reads the same
stored z-vectors (no scoring) and asks whether the two groups move to
DIFFERENT sides, consistently enough across authors that a pattern learned on
some authors carries to an author it has not seen.

Protocol, written before the first run of a scratch version (2026-12-01),
after the separators in the tier-overlap note's section 3 had been seen on
the same documents. History: after that first run, exact ties were dropped
(it had counted stand-in values on both sides as one side). A first review
added the count null and the Holm correction over tiers. A second review
found that shuffling rows broke the design: each cross-work author's two
excerpt texts are cut again at every N, so a row shuffle could call one text
an imitation at one N and an excerpt at another, which made every null too
narrow. Every null now shuffles roles instead (below), and that review's
N=3-only check, its column ablations and its within-group correlations were
added. A "real-label" null the first review used (shuffled-label models read
against the true labels) was dropped: it is less powerful, not stricter.

  * z is the route's capped z (+-4). Only columns MEASURABLE on
    `public_authors` are read (`tier_overlap.measurable_mask`, checked with
    `measurability.assert_aggregatable`).
  * A document's ROLE is (author, group, index): one imitation role and two
    excerpt roles per author. An excerpt role is the same text at every N;
    the imitation role is the author's imitations. Every null permutes the
    imitation/excerpt label among an author's roles, applied at every N.
  * Direction per column: for each author, the mean z of that author's
    imitations minus the mean z of that author's excerpts, each over the
    documents where the column is active. Exact ties (stand-in values on both
    sides) are dropped. Columns with fewer than MIN_AUTHORS authors left are
    skipped. Two-sided exact sign test per column. The count of columns with
    sign-test p < 0.05 is compared with the role-shuffle null, which keeps
    the correlation between columns.
  * Leave-one-author-out logistic regression (standardised per fold, L2,
    C=0.1, balanced classes), imitation = 1, excerpt = 0, inactive columns
    filled with 0 (the author's own mean). Pooled held-out AUROC, per victim
    set; per author whether the imitations' mean probability is above every
    one of that author's excerpts; per imitation whether it is above both
    excerpts of its own (author, N) cell and above every excerpt of its
    author. Null: roles shuffled, the whole procedure rerun, AUROC read
    against the shuffled labels (Ojala and Garriga's test 1).
  * The same, each tier alone (tiers with at least two measurable columns),
    with a one-sided empirical p and Holm's correction over the tiers.
  * Sensitivity: the classifier and tiers again on the N=3 documents only,
    where every row is a different text.
  * Ablations (observed only, chosen after seeing the data): the classifier
    without the columns where the excerpt rather than the imitation moves
    (dashes, questions, counter-arguments, tier 14), and without all the
    consistent columns.
  * "Signals": consistent columns grouped by single linkage at |r| >= 0.7,
    r computed within group (each group's mean removed), so the label shift
    itself does not inflate it.
  * The full-length honest documents are scored by the same held-out models
    (never trained on). They are not length-matched, so that number is
    descriptive only.

Report-only: changes no score, constant or flag, and no gate reads it.

    .venv/bin/python -m validation.adversarial.direction run \\
        --out validation/adversarial/reports/2026-12-01_direction.json
    .venv/bin/python -m validation.adversarial.direction check \\
        --report validation/adversarial/reports/2026-12-01_direction.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import warnings
from math import comb
from pathlib import Path

import numpy as np

from validation.adversarial import tier_overlap as to

SOURCE = Path("validation/adversarial/reports/2026-11-30_tier_overlap.json")
SEED = 20261201
MIN_AUTHORS = 8
ALPHA = 0.05
C = 0.1
TIE = 1e-9
SIGNAL_R = 0.7
MIN_PAIR = 10
N_COUNT_NULL = 5000
N_SHUFFLE_ALL = 2000
N_SHUFFLE_TIER = 1000
ROUND = 4
# Columns where the excerpt, not the imitation, does the moving (section 4 of
# the note), dropped together with tier 14 in one ablation.
EXCERPT_SIDE = ("dash_rate", "question_ratio", "counter_argument_ratio")


# ── Small statistics ──────────────────────────────────────────────────────────


def sign_p(k: int, n: int) -> float:
    """Exact two-sided sign test: k of n on one side."""
    tail = sum(comb(n, j) for j in range(0, min(k, n - k) + 1)) / 2**n
    return min(1.0, 2 * tail)


def holm(pvals) -> list[float]:
    """Holm step-down adjusted p-values, in the input order."""
    p = np.asarray(pvals, dtype=float)
    adj = np.empty(len(p))
    running = 0.0
    for rank, i in enumerate(np.argsort(p, kind="stable")):
        running = max(running, min(1.0, (len(p) - rank) * p[i]))
        adj[i] = running
    return adj.tolist()


def empirical_p(observed: float, null) -> float:
    """One-sided: share of the null at or above the observed value, +1 smoothed."""
    null = np.asarray(null, dtype=float)
    return float((1 + (null >= observed).sum()) / (1 + len(null)))


# ── Data ──────────────────────────────────────────────────────────────────────


class Data:
    """The stored documents as arrays: short documents (imitation and excerpt)
    and full-length documents apart. `ns` keeps only those N."""

    def __init__(self, docs: list[dict], mask: np.ndarray, cross: set[str], ns=None):
        if ns is not None:
            docs = [d for d in docs if d["n"] in ns]
        short = [d for d in docs if d["group"] != "full"]
        full = [d for d in docs if d["group"] == "full"]
        self.mask = np.asarray(mask, dtype=bool)
        self.cross = set(cross)
        self.z = np.array([to._capped_z(d) for d in short])
        self.active = np.array([d["active"] for d in short], dtype=bool)
        self.y = np.array([d["group"] == "imitation" for d in short], dtype=int)
        self.author = np.array([d["victim"] for d in short])
        self.cell = np.array([f"{d['victim']}|{d['n']}" for d in short])
        self.role = np.array([f"{d['victim']}|{d['group']}|{d['index']}" for d in short])
        self.authors = sorted(set(self.author.tolist()))
        width = self.z.shape[1]
        self.full_z = np.array([to._capped_z(d) for d in full]).reshape(len(full), width)
        self.full_active = np.array([d["active"] for d in full], dtype=bool).reshape(
            len(full), width
        )
        self.full_author = np.array([d["victim"] for d in full])

    @property
    def x(self) -> np.ndarray:
        return np.where(self.active, self.z, 0.0)

    @property
    def full_x(self) -> np.ndarray:
        return np.where(self.full_active, self.full_z, 0.0)


def shuffle_roles(data: Data, rng) -> np.ndarray:
    """Permute the imitation/excerpt label among each author's roles, and give
    every row its role's new label, so a text keeps one label at every N."""
    out = data.y.copy()
    for a in data.authors:
        roles = sorted(set(data.role[data.author == a].tolist()))
        labels = [int(data.y[data.role == r][0]) for r in roles]
        for r, new in zip(roles, rng.permutation(labels), strict=True):
            out[data.role == r] = new
    return out


def _means(z: np.ndarray, active: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """Per column, the mean z over `rows` where active; nan where none is."""
    n = active[rows].sum(0)
    s = np.where(active[rows], z[rows], 0.0).sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 0, s / np.maximum(n, 1), np.nan)


def author_diffs(data: Data, y: np.ndarray) -> np.ndarray:
    """authors x columns: imitation mean z minus excerpt mean z, nan where
    either side has no active document or the two are tied."""
    out = np.full((len(data.authors), data.z.shape[1]), np.nan)
    for k, a in enumerate(data.authors):
        mine = data.author == a
        d = _means(data.z, data.active, mine & (y == 1)) - _means(
            data.z, data.active, mine & (y == 0)
        )
        keep = np.isfinite(d) & (np.abs(d) > TIE)
        out[k, keep] = d[keep]
    return out


def _consistent_count(diffs: np.ndarray, mask: np.ndarray) -> tuple[int, int]:
    tried = consistent = 0
    for j in np.where(mask)[0]:
        col = diffs[:, j][np.isfinite(diffs[:, j])]
        if len(col) < MIN_AUTHORS:
            continue
        tried += 1
        consistent += sign_p(int((col < 0).sum()), len(col)) < ALPHA
    return consistent, tried


def _assert_measurable(codes) -> None:
    from validation import measurability

    measurability.assert_aggregatable(list(codes), to.CORPUS)


# ── 1. Direction per column ───────────────────────────────────────────────────


def direction_rows(data: Data) -> list[dict]:
    """One row per measurable column with at least MIN_AUTHORS authors."""
    from original.constants import ALL_FEATURE_CODES, FEATURE_TIER

    diffs = author_diffs(data, data.y)
    per_author = {}
    for a in data.authors:
        mine = data.author == a
        full = data.full_author == a
        per_author[a] = (
            _means(data.z, data.active, mine & (data.y == 1)),
            _means(data.z, data.active, mine & (data.y == 0)),
            _means(data.full_z, data.full_active, full)
            if full.any()
            else np.full(data.z.shape[1], np.nan),
        )

    rows = []
    for j in np.where(data.mask)[0]:
        keep = [k for k in range(len(data.authors)) if np.isfinite(diffs[k, j])]
        if len(keep) < MIN_AUTHORS:
            continue
        lower = sum(diffs[k, j] < 0 for k in keep)

        def mean_of(which: int, authors: list[int], j: int = j) -> float | None:
            vals = [per_author[data.authors[k]][which][j] for k in authors]
            vals = [v for v in vals if np.isfinite(v)]
            return round(float(np.mean(vals)), ROUND) if vals else None

        row = {
            "code": ALL_FEATURE_CODES[j],
            "tier": int(FEATURE_TIER[ALL_FEATURE_CODES[j]]),
            "n_authors": len(keep),
            "imitation_lower": int(lower),
            "p": round(sign_p(int(lower), len(keep)), 6),
            "median_diff": round(float(np.median(diffs[keep, j])), ROUND),
            "mean_z": {
                "imitation": mean_of(0, keep),
                "slice": mean_of(1, keep),
                "full": mean_of(2, keep),
            },
        }
        for name, inside in (("cross_work", True), ("plain", False)):
            ks = [k for k in keep if (data.authors[k] in data.cross) == inside]
            row[name] = {
                "n_authors": len(ks),
                "imitation_lower": int(sum(diffs[k, j] < 0 for k in ks)),
                "mean_z": {
                    "imitation": mean_of(0, ks),
                    "slice": mean_of(1, ks),
                    "full": mean_of(2, ks),
                },
            }
        rows.append(row)
    rows.sort(key=lambda r: (r["p"], -abs(r["median_diff"]), r["code"]))
    return rows


def consistent_null(data: Data, n: int, rng) -> dict:
    """The count of sign-test p < ALPHA columns, observed and under the
    role shuffle."""
    observed, tried = _consistent_count(author_diffs(data, data.y), data.mask)
    null = [
        _consistent_count(author_diffs(data, shuffle_roles(data, rng)), data.mask)[0]
        for _ in range(n)
    ]
    return {
        "observed": observed,
        "columns_tried": tried,
        "n_null": n,
        "null_mean": round(float(np.mean(null)), ROUND),
        "null_95th": float(np.percentile(null, 95)),
        "null_max": int(max(null)),
        "p": round(empirical_p(observed, null), 6),
    }


def _pair_r(data: Data, i: int, j: int, within: bool) -> float | None:
    """Pearson r of columns i and j over the short documents where both are
    active; `within` removes each group's (imitation, excerpt) mean first."""
    both = data.active[:, i] & data.active[:, j]
    if both.sum() < MIN_PAIR:
        return None
    u, v = data.z[both, i].copy(), data.z[both, j].copy()
    if within:
        for g in (0, 1):
            rows = data.y[both] == g
            if rows.any():
                u[rows] -= u[rows].mean()
                v[rows] -= v[rows].mean()
    if u.std() == 0 or v.std() == 0:
        return None
    return float(np.corrcoef(u, v)[0, 1])


def correlation(data: Data, a: str, b: str, within: bool = True) -> float | None:
    """r of two measurable columns' z (see `_pair_r`), rounded."""
    from original.constants import ALL_FEATURE_CODES

    _assert_measurable([a, b])
    r = _pair_r(data, ALL_FEATURE_CODES.index(a), ALL_FEATURE_CODES.index(b), within)
    return None if r is None else round(r, ROUND)


def signals(data: Data, codes: list[str], r_min: float = SIGNAL_R) -> list[list[str]]:
    """Group columns whose within-group r is at least r_min in size (single
    linkage). Descriptive: it says how many separate things the consistent
    columns are, not what they mean."""
    from original.constants import ALL_FEATURE_CODES

    _assert_measurable(codes)
    idx = [ALL_FEATURE_CODES.index(c) for c in codes]
    parent = list(range(len(idx)))

    def root(a: int) -> int:
        while parent[a] != a:
            a = parent[a]
        return a

    for a in range(len(idx)):
        for b in range(a + 1, len(idx)):
            r = _pair_r(data, idx[a], idx[b], within=True)
            if r is not None and abs(r) >= r_min:
                parent[root(b)] = root(a)
    groups: dict[int, list[str]] = {}
    for a, c in enumerate(codes):
        groups.setdefault(root(a), []).append(c)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: (-len(g), g))


# ── 2. Leave one author out ───────────────────────────────────────────────────


def loao(data: Data, cols: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Held-out P(imitation) for every short document, and for every
    full-length document from the model that did not see its author."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    x, fx = data.x[:, cols], data.full_x[:, cols]
    pred = np.zeros(len(y))
    pred_full = np.zeros(len(data.full_author))
    for a in data.authors:
        train, test = data.author != a, data.author == a
        scale = StandardScaler().fit(x[train])
        model = LogisticRegression(C=C, class_weight="balanced", max_iter=5000)
        with warnings.catch_warnings():
            # numpy on Accelerate warns spuriously inside the lbfgs matmuls.
            warnings.simplefilter("ignore", RuntimeWarning)
            model.fit(scale.transform(x[train]), y[train])
            pred[test] = model.predict_proba(scale.transform(x[test]))[:, 1]
            full = data.full_author == a
            if full.any():
                pred_full[full] = model.predict_proba(scale.transform(fx[full]))[:, 1]
    return pred, pred_full


def above_every_excerpt(data: Data, pred: np.ndarray, y: np.ndarray) -> int:
    """Authors whose imitations' mean probability is above every one of
    their own excerpts'."""
    return int(
        sum(
            pred[(data.author == a) & (y == 1)].mean() > pred[(data.author == a) & (y == 0)].max()
            for a in data.authors
        )
    )


def imitation_counts(data: Data, pred: np.ndarray) -> dict:
    """Per imitation: above both excerpts of its own (author, N) cell, and
    above every excerpt of its author; and authors with every imitation above
    every one of their excerpts."""
    imit = np.where(data.y == 1)[0]

    def top(rows: np.ndarray) -> float:
        return pred[rows & (data.y == 0)].max()

    by_author = {
        a: all(pred[i] > top(data.author == a) for i in imit if data.author[i] == a)
        for a in data.authors
    }
    return {
        "imitations": len(imit),
        "above_own_cell_excerpts": int(sum(pred[i] > top(data.cell == data.cell[i]) for i in imit)),
        "above_every_author_excerpt": int(
            sum(pred[i] > top(data.author == data.author[i]) for i in imit)
        ),
        "authors_with_every_imitation_above": int(sum(by_author.values())),
    }


def classify(data: Data, cols: np.ndarray, n_shuffle: int, rng) -> dict:
    pred, pred_full = loao(data, cols, data.y)
    imit = pred[data.y == 1].tolist()
    in_cross = np.isin(data.author, list(data.cross))

    def auroc(rows: np.ndarray) -> float | None:
        v = to._auroc(pred[rows & (data.y == 1)].tolist(), pred[rows & (data.y == 0)].tolist())
        return None if v is None else round(v, ROUND)

    auc = to._auroc(imit, pred[data.y == 0].tolist())
    null_auc, null_above = [], []
    for _ in range(n_shuffle):
        y = shuffle_roles(data, rng)
        p, _ = loao(data, cols, y)
        null_auc.append(to._auroc(p[y == 1].tolist(), p[y == 0].tolist()))
        null_above.append(above_every_excerpt(data, p, y))
    vs_full = to._auroc(imit, pred_full.tolist())
    out = {
        "columns": len(cols),
        "auroc": round(auc, ROUND),
        "auroc_cross_work": auroc(in_cross),
        "auroc_plain": auroc(~in_cross),
        "auroc_vs_full_length": None if vs_full is None else round(vs_full, ROUND),
        "authors_above_every_excerpt": above_every_excerpt(data, pred, data.y),
        "authors": len(data.authors),
        "per_imitation": imitation_counts(data, pred),
        "n_shuffle": n_shuffle,
    }
    if n_shuffle:
        out.update(
            {
                "null_95th": round(float(np.percentile(null_auc, 95)), ROUND),
                "null_max": round(float(max(null_auc)), ROUND),
                "p": round(empirical_p(auc, null_auc), 6),
                "null_above_mean": round(float(np.mean(null_above)), ROUND),
                "null_above_max": int(max(null_above)),
            }
        )
    return out


def tier_columns(mask: np.ndarray) -> dict[int, np.ndarray]:
    """Tier -> its measurable columns, for tiers with at least two."""
    from original.constants import ALL_FEATURE_CODES, FEATURE_TIER

    tier_of = np.array([FEATURE_TIER[c] for c in ALL_FEATURE_CODES])
    out = {}
    for t in sorted(set(tier_of[mask].tolist())):
        cols = np.where(mask & (tier_of == t))[0]
        if len(cols) >= 2:
            out[int(t)] = cols
    return out


def tier_results(data: Data, n_shuffle: int, seed: int, stage: int) -> dict:
    """Each tier alone, with Holm over the tiers when shuffled."""
    tiers = {
        t: classify(data, cols, n_shuffle, np.random.default_rng([seed, stage, t]))
        for t, cols in tier_columns(data.mask).items()
    }
    if n_shuffle:
        adjusted = holm([v["p"] for v in tiers.values()])
        for t, adj in zip(tiers, adjusted, strict=True):
            tiers[t]["p_holm"] = round(adj, 6)
    return {str(t): v for t, v in tiers.items()}


def ablations(data: Data, consistent: list[str]) -> dict:
    """Observed held-out results without some columns (no shuffles; chosen
    after seeing the data, so descriptive only)."""
    from original.constants import ALL_FEATURE_CODES, FEATURE_TIER

    def without(codes) -> dict:
        drop = {ALL_FEATURE_CODES.index(c) for c in codes}
        cols = np.array([j for j in np.where(data.mask)[0] if j not in drop])
        out = classify(data, cols, 0, None)
        return {k: out[k] for k in ("columns", "auroc", "authors_above_every_excerpt")}

    tier14 = [c for i, c in enumerate(ALL_FEATURE_CODES) if data.mask[i] and FEATURE_TIER[c] == 14]
    return {
        "without_excerpt_side": {
            "dropped": sorted(EXCERPT_SIDE) + sorted(tier14),
            **without(list(EXCERPT_SIDE) + tier14),
        },
        "without_consistent": {"dropped": sorted(consistent), **without(consistent)},
    }


# ── Run ───────────────────────────────────────────────────────────────────────


def analyse(
    docs: list[dict],
    mask: np.ndarray,
    cross: set[str],
    n_count_null: int = N_COUNT_NULL,
    n_shuffle_all: int = N_SHUFFLE_ALL,
    n_shuffle_tier: int = N_SHUFFLE_TIER,
    seed: int = SEED,
) -> dict:
    """Everything the report holds except `meta`. Each stage has its own
    random stream, so changing one stage's run count leaves the others alone."""
    from original.constants import ALL_FEATURE_CODES

    _assert_measurable([c for c, keep in zip(ALL_FEATURE_CODES, mask, strict=True) if keep])
    data = Data(docs, mask, cross)
    n3 = Data(docs, mask, cross, ns={3})
    rows = direction_rows(data)
    consistent = [r["code"] for r in rows if r["p"] < ALPHA]
    all_cols = np.where(data.mask)[0]
    return {
        "direction": rows,
        "consistent": {
            **consistent_null(data, n_count_null, np.random.default_rng([seed, 0])),
            "codes": consistent,
            "signals": signals(data, consistent),
        },
        "classifier": classify(data, all_cols, n_shuffle_all, np.random.default_rng([seed, 1])),
        "tiers": tier_results(data, n_shuffle_tier, seed, 2),
        "n3_only": {
            "classifier": classify(n3, all_cols, n_shuffle_all, np.random.default_rng([seed, 3])),
            "tiers": tier_results(n3, n_shuffle_tier, seed, 4),
        },
        "ablations": ablations(data, consistent),
    }


def _code_uncommitted() -> bool | None:
    """True when this module differs from HEAD, so meta.git_sha does not
    hold the code that wrote the report; None when git is unavailable."""
    import subprocess

    here = Path(__file__).resolve()
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--", str(here)],
            capture_output=True,
            text=True,
            check=True,
            cwd=here.parent,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return bool(out.strip())


def _meta(source: Path, counts: dict) -> dict:
    import sklearn

    from validation.adversarial.imitation_controls import _git_sha

    return {
        "source": str(source),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "git_sha": _git_sha(),
        "code_uncommitted": _code_uncommitted(),
        "seed": SEED,
        "sklearn": sklearn.__version__,
        **counts,
    }


def _print_classifier(name: str, k: dict) -> None:
    q = k["per_imitation"]
    print(
        f"{name}, {k['columns']} columns: AUROC {k['auroc']} (cross-work "
        f"{k['auroc_cross_work']}, plain {k['auroc_plain']}; vs full length "
        f"{k['auroc_vs_full_length']}), authors above every excerpt "
        f"{k['authors_above_every_excerpt']}/{k['authors']}; imitations above own cell "
        f"{q['above_own_cell_excerpts']}/{q['imitations']}, above every author excerpt "
        f"{q['above_every_author_excerpt']}/{q['imitations']}"
    )
    if k["n_shuffle"]:
        print(
            f"  roles shuffled, {k['n_shuffle']} runs: 95th {k['null_95th']}, max "
            f"{k['null_max']}, p {k['p']}; above every excerpt mean "
            f"{k['null_above_mean']}, max {k['null_above_max']}"
        )


def _print_tiers(tiers: dict) -> None:
    for t, v in tiers.items():
        extra = f" p {v['p']} Holm {v['p_holm']}" if v["n_shuffle"] else ""
        print(f"  tier {t:>2s} ({v['columns']} cols) AUROC {v['auroc']}{extra}")


def print_report(result: dict) -> None:
    c = result["consistent"]
    print(
        f"columns on a consistent side (sign p<{ALPHA}): {c['observed']} of "
        f"{c['columns_tried']}; roles shuffled, {c['n_null']} runs: mean "
        f"{c['null_mean']}, 95th {c['null_95th']}, max {c['null_max']}, p {c['p']}"
    )
    for r in result["direction"]:
        if r["p"] >= ALPHA:
            continue
        side = "lower" if r["imitation_lower"] * 2 > r["n_authors"] else "higher"
        top = max(r["imitation_lower"], r["n_authors"] - r["imitation_lower"])
        m = r["mean_z"]
        print(
            f"  {r['code']:34s} t{r['tier']:<2d} AI {side} {top}/{r['n_authors']} "
            f"p={r['p']:.4f}  z imit {m['imitation']:+.2f} excerpt {m['slice']:+.2f} "
            f"full {m['full']:+.2f}"
        )
    print("  signals:", "; ".join(", ".join(g) for g in c["signals"]))
    _print_classifier("leave one author out", result["classifier"])
    _print_tiers(result["tiers"])
    _print_classifier("N=3 only", result["n3_only"]["classifier"])
    _print_tiers(result["n3_only"]["tiers"])
    for name, a in result["ablations"].items():
        print(
            f"{name} ({len(a['dropped'])} dropped): AUROC {a['auroc']}, "
            f"authors above every excerpt {a['authors_above_every_excerpt']}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="analyse the tier-overlap report and write the result")
    r.add_argument("--source", type=Path, default=SOURCE)
    r.add_argument("--out", type=Path, required=True)
    k = sub.add_parser("check", help="recompute a stored result and compare")
    k.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "run":
        source = args.source
        counts = {
            "n_count_null": N_COUNT_NULL,
            "n_shuffle_all": N_SHUFFLE_ALL,
            "n_shuffle_tier": N_SHUFFLE_TIER,
        }
    else:
        stored = json.loads(args.report.read_text())
        source = Path(stored["meta"]["source"])
        counts = {k: stored["meta"][k] for k in ("n_count_null", "n_shuffle_all", "n_shuffle_tier")}
    docs = json.loads(source.read_text())["docs"]
    result = analyse(docs, to.measurable_mask(), to.cross_work_victims(), **counts)
    print_report(result)
    if args.cmd == "run":
        report = {"meta": _meta(source, counts), **result}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
        return 0
    if stored["meta"]["source_sha256"] != hashlib.sha256(source.read_bytes()).hexdigest():
        print("error: the source report changed since this result was written", file=sys.stderr)
        return 1
    if json.loads(json.dumps(result, sort_keys=True)) != {k: stored[k] for k in result}:
        print("error: the stored result differs from the recomputed one", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from validation.benchmark.reproducibility import lock_environment

    lock_environment()
    sys.exit(main())
