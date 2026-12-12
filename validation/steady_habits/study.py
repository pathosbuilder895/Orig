"""Which habits stay steady across genres and on short papers (README.md).

    .venv/bin/python -m validation.steady_habits.study

Reads vectors.npz from extract.py. Writes report_v1.json here and the
shipped list to original/data/steady_habits_v1.json. Criteria are fixed in
README.md and were committed before this script first ran.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from original.constants import ALL_FEATURE_CODES
from original.explainer import FEATURE_PLAIN_NAMES
from original.quantum.habit_weights import fit_reference
from validation.steady_habits.pools import SAME_GENRE_WORKS, half, work_of

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "original" / "data" / "steady_habits_v1.json"

# Pre-registered (README.md).
S_MIN_R = 0.5
G_MAX = 0.5
L_MAX_BIAS = 0.5
L_MAX_NOISE = 1.0
NOT_SAFE_G = 1.0
NOT_SAFE_BIAS = 1.0
NOT_SAFE_NOISE = 2.0
NO_SEPARATION_R = 0.1
# Post hoc (README "Addendum"): chosen after the pre-registered rule returned
# no habit, before the hold-out evaluation was run.
STEADIEST_QUANTILE = 75
UNTESTED_FOR_GENRE = {
    "theological_register_score": (
        "not tested: no genre pair here moves to or from a religious subject"
    ),
}
FACTOR_MIN, FACTOR_MAX = 0.25, 2.0
_VAR_FLOOR = 1e-8


def measured_codes() -> list[str]:
    from original.evidence import feature_info

    info = feature_info()
    return [c for c in ALL_FEATURE_CODES if info[c]["kind"] == "measured"]


def load(path: Path = HERE / "vectors.npz") -> dict:
    z = np.load(path)
    return {k: z[k] for k in z.files}


def _genre_shift(X, writer, genre, home, idx: np.ndarray) -> tuple[np.ndarray, int]:
    """Mean over two-genre writers of the corrected squared shift (D,)."""
    acc, n = np.zeros(X.shape[1]), 0
    for w in sorted(set(writer[idx].tolist())):
        rows = idx[writer[idx] == w]
        a = rows[home[rows]]
        b = rows[~home[rows]]
        if len(a) < 2 or len(b) < 1:
            continue
        va = X[a].var(axis=0, ddof=1)
        d2 = (X[b].mean(axis=0) - X[a].mean(axis=0)) ** 2 - va * (1 / len(a) + 1 / len(b))
        acc += d2
        n += 1
    return (acc / max(n, 1)), n


def _work_shift(X, writer, key, idx: np.ndarray) -> tuple[np.ndarray, int]:
    """The same correction between two works of one genre (reported only)."""
    acc, n = np.zeros(X.shape[1]), 0
    for w in SAME_GENRE_WORKS:
        rows = idx[writer[idx] == w]
        if not len(rows):
            continue
        by: dict[str, list[int]] = defaultdict(list)
        for i in rows:
            by[work_of(str(key[i]))].append(int(i))
        works = [v for v in by.values() if len(v) >= 2]
        if len(works) < 2:
            continue
        a, b = np.array(works[0]), np.array(works[1])
        within = (X[a].var(axis=0, ddof=1) + X[b].var(axis=0, ddof=1)) / 2
        acc += (X[b].mean(axis=0) - X[a].mean(axis=0)) ** 2 - within * (1 / len(a) + 1 / len(b))
        n += 1
    return acc / max(n, 1), n


def _short(
    d: dict, tag: str, sel_writers: set[str]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Per-habit mean and sd of (excerpt - whole), share unmeasured, n pairs."""
    whole = {}
    for i in np.where(d["tag"] == "whole")[0]:
        whole[str(d["key"][i])] = i
    diffs, masks = [], []
    for i in np.where(d["tag"] == tag)[0]:
        if str(d["writer"][i]) not in sel_writers:
            continue
        j = whole.get(str(d["key"][i]))
        if j is None:
            continue
        diffs.append(d["X"][i] - d["X"][j])
        masks.append(d["M"][i])
    D = np.vstack(diffs)
    return D.mean(axis=0), D.std(axis=0, ddof=1), np.vstack(masks).mean(axis=0), len(D)


def measure(d: dict, writers: set[str]) -> dict:
    """Every per-habit number for one set of writers, over all 109 codes."""
    whole = d["tag"] == "whole"
    inw = np.array([str(w) in writers for w in d["writer"]])
    X, writer = d["X"], d["writer"].astype(str)
    home = d["home"].astype(bool)
    h = np.where(whole & inw & home)[0]
    ref = fit_reference(X[h], writer[h], np.array(["general"] * len(h)), d["cohort"][h].astype(str))
    within = np.asarray(ref["within_var"])
    between = np.asarray(ref["between_var"])
    sd_b = np.sqrt(np.maximum(between, _VAR_FLOOR))
    r = between / np.maximum(within, _VAR_FLOOR)
    allw = np.where(whole & inw)[0]
    g2, n_gw = _genre_shift(X, writer, d["genre"], home, allw)
    g = np.sqrt(np.maximum(g2, 0.0)) / sd_b
    crowd = np.array([w.startswith("rj_") for w in writer])
    g2c, n_c = _genre_shift(X, writer, d["genre"], home, allw[crowd[allw]])
    g2p, n_p = _genre_shift(X, writer, d["genre"], home, allw[~crowd[allw]])
    w2, n_work = _work_shift(X, writer, d["key"], allw)
    out = {
        "n_writers_separation": ref["n_writers"],
        "n_papers_separation": ref["n_documents"],
        "n_writers_genre": n_gw,
        "n_writers_genre_crowd": n_c,
        "n_writers_genre_published": n_p,
        "n_writers_work": n_work,
        "within_var": within,
        "between_var": between,
        "r": r,
        "g": g,
        "g_crowd": np.sqrt(np.maximum(g2c, 0)) / sd_b,
        "g_published": np.sqrt(np.maximum(g2p, 0)) / sd_b,
        "work_shift": np.sqrt(np.maximum(w2, 0)) / sd_b,
    }
    for tag in ("250", "400"):
        mu, sd, um, n = _short(d, tag, writers)
        out[f"bias_{tag}"] = mu / sd_b
        out[f"noise_{tag}"] = sd / sd_b
        out[f"unmeasured_{tag}"] = um
        out[f"n_pairs_{tag}"] = n
    out["r_genre"] = between / np.maximum(within + (g * sd_b) ** 2, _VAR_FLOOR)
    out["r_short"] = between / np.maximum(
        within + (out["bias_250"] ** 2 + out["noise_250"] ** 2) * between, _VAR_FLOOR
    )
    out["r_steady"] = np.minimum(out["r_genre"], out["r_short"])
    return out


def verdicts(m: dict, i: int) -> dict:
    s = bool(m["r"][i] >= S_MIN_R)
    gk = bool(m["g"][i] <= G_MAX)
    lk = bool(abs(m["bias_250"][i]) <= L_MAX_BIAS and m["noise_250"][i] <= L_MAX_NOISE)
    reason = None
    if m["g"][i] > NOT_SAFE_G:
        reason = "moves with genre"
    elif abs(m["bias_250"][i]) > NOT_SAFE_BIAS:
        reason = "pushed one way on short papers"
    elif m["noise_250"][i] > NOT_SAFE_NOISE:
        reason = "too noisy on short papers"
    return {
        "S": s,
        "G": gk,
        "L": lk,
        "steady": s and gk and lk,
        "not_safe": reason,
        "no_separation": bool(m["r"][i] < NO_SEPARATION_R),
    }


def factor_from(r_steady: np.ndarray, idx: list[int]) -> np.ndarray:
    """sqrt(r/(1+r)), median 1 over the measured habits, clipped; 1.0 elsewhere."""
    out = np.ones(len(ALL_FEATURE_CODES))
    raw = np.sqrt(np.maximum(r_steady[idx], 0) / (1 + np.maximum(r_steady[idx], 0)))
    med = float(np.median(raw))
    if med > 0:
        out[idx] = np.clip(raw / med, FACTOR_MIN, FACTOR_MAX)
    return out


def _r(x: float) -> float:
    return round(float(x), 4)


def run(d: dict) -> tuple[dict, dict]:
    codes = measured_codes()
    idx = [ALL_FEATURE_CODES.index(c) for c in codes]
    writers = sorted(set(d["writer"].astype(str).tolist()))
    halves = {k: {w for w in writers if half(w) == k} for k in (0, 1)}
    m = {
        "fit": measure(d, halves[0]),
        "confirm": measure(d, halves[1]),
        "all": measure(d, set(writers)),
    }
    keys = (
        "r",
        "g",
        "g_crowd",
        "g_published",
        "work_shift",
        "bias_250",
        "noise_250",
        "bias_400",
        "noise_400",
        "unmeasured_250",
        "r_genre",
        "r_short",
        "r_steady",
    )
    rows = []
    for c, i in zip(codes, idx, strict=True):
        vf, vc = verdicts(m["fit"], i), verdicts(m["confirm"], i)
        row = {"code": c, "plain": FEATURE_PLAIN_NAMES.get(c, c)}
        for part in ("fit", "confirm", "all"):
            row[part] = {k: _r(m[part][k][i]) for k in keys}
        row["fit"]["verdict"] = vf
        row["confirm"]["verdict"] = vc
        row["steady"] = vf["steady"] and vc["steady"]
        row["selected_on_fit"] = vf["steady"]
        row["not_safe"] = vf["not_safe"] if (vf["not_safe"] and vc["not_safe"]) else None
        row["no_separation"] = vf["no_separation"] and vc["no_separation"]
        rows.append(row)
    rows.sort(key=lambda r: -r["all"]["r_steady"])
    factor = factor_from(m["all"]["r_steady"], idx)

    def counts(part: str) -> dict:
        return {
            k: (int(v) if isinstance(v, (int, np.integer)) else v)
            for k, v in m[part].items()
            if k.startswith("n_")
        }

    steady = [r["code"] for r in rows if r["steady"]]
    q = {
        part: float(np.percentile([r[part]["r_steady"] for r in rows], STEADIEST_QUANTILE))
        for part in ("fit", "confirm")
    }
    for r in rows:
        top = r["fit"]["r_steady"] >= q["fit"] and r["confirm"]["r_steady"] >= q["confirm"]
        r["top_quarter_both_halves"] = bool(top)
        r["steadiest"] = bool(top and not r["not_safe"] and r["code"] not in UNTESTED_FOR_GENRE)
        r["untested_for_genre"] = UNTESTED_FOR_GENRE.get(r["code"])
    steadiest = [r["code"] for r in rows if r["steadiest"]]
    sel = [r["code"] for r in rows if r["selected_on_fit"]]
    not_safe = {r["code"]: r["not_safe"] for r in rows if r["not_safe"]}
    report = {
        "study": "steady_habits_v1",
        "student_writing": False,
        "measurement": "v1",
        "criteria": {
            "S_min_r": S_MIN_R,
            "G_max": G_MAX,
            "L_max_bias": L_MAX_BIAS,
            "L_max_noise": L_MAX_NOISE,
            "not_safe_g": NOT_SAFE_G,
            "not_safe_bias": NOT_SAFE_BIAS,
            "not_safe_noise": NOT_SAFE_NOISE,
            "no_separation_r": NO_SEPARATION_R,
        },
        "n": {"fit": counts("fit"), "confirm": counts("confirm"), "all": counts("all")},
        "summary": {
            "habits": len(codes),
            "selected_on_fit": len(sel),
            "confirmed": len(steady),
            "confirmation_rate": round(len(steady) / len(sel), 3) if sel else None,
            "pass_S_fit": sum(r["fit"]["verdict"]["S"] for r in rows),
            "pass_G_fit": sum(r["fit"]["verdict"]["G"] for r in rows),
            "pass_L_fit": sum(r["fit"]["verdict"]["L"] for r in rows),
            "pass_S_confirm": sum(r["confirm"]["verdict"]["S"] for r in rows),
            "pass_G_confirm": sum(r["confirm"]["verdict"]["G"] for r in rows),
            "pass_L_confirm": sum(r["confirm"]["verdict"]["L"] for r in rows),
            "rank_corr_r_steady_fit_confirm": _r(
                _spearman(
                    [r["fit"]["r_steady"] for r in rows], [r["confirm"]["r_steady"] for r in rows]
                )
            ),
            "steady": steady,
            "steadiest_post_hoc": steadiest,
            "top_quarter_thresholds": {k: _r(v) for k, v in q.items()},
            "not_safe": not_safe,
            "no_separation": [r["code"] for r in rows if r["no_separation"]],
        },
        "habits": rows,
    }
    data = {
        "version": 1,
        "student_writing": False,
        "measurement": "v1",
        "built_by": "validation/steady_habits/study.py",
        "codes": list(ALL_FEATURE_CODES),
        "steady": steady,
        "steadiest": steadiest,
        "steadiest_rule": (
            "post hoc: steadiness (r_steady) in the top quarter on both halves of "
            "the writers, not on the not-safe list, genre shift actually tested"
        ),
        "not_safe": not_safe,
        "factor": [round(float(x), 6) for x in factor],
        "note": (
            "steady: the pre-registered rule (none passed). steadiest: the habits that "
            "stayed steadiest for the same writer across a change of genre and on a 250-word "
            "opening while still telling writers apart, relative to the other habits. "
            "Published and "
            "crowd-sourced writing, not student writing. See validation/steady_habits/README.md."
        ),
    }
    return report, data


def _spearman(a: list[float], b: list[float]) -> float:
    ra = np.argsort(np.argsort(a))
    rb = np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


def main() -> None:
    report, data = run(load())
    (HERE / "report_v1.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    DATA.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    s = report["summary"]
    print(json.dumps({k: v for k, v in s.items() if k not in ("not_safe",)}, indent=1))
    print("not safe:", s["not_safe"])


if __name__ == "__main__":
    main()
