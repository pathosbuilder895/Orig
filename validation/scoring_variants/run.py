"""Untried literature fixes to the distance, tested once on the G9P hold-out.

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.extract --jobs 3
    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.run derivation
    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.scoring_variants.run holdout

See README.md for the arms, the pre-registered rules and the results. The
``derivation`` phase reads only derivation writers (validation/proxy_bands/
manifest.json, split "derivation"): it fits the population reference,
chooses every free parameter and every arm's cut points, and writes
derivation_v1.json. The ``holdout`` phase refuses to run unless
derivation_v1.json and README.md are committed and unchanged, then scores
the hold-out writers once and writes report_v1.json.

Every trial is scored in process with ``quantum.scoring.score`` on the
pilot's settings (no peer model, typicality off), as the steady-habits
evaluation does. The arms reuse the z-vector, weights and active set that
``score()`` itself builds (captured at its one ``_rms_z_from_z`` call), so
the comparison differs only in how that material becomes one distance.

Not student writing.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from original.constants import ALL_FEATURE_CODES

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "validation/proxy_bands/manifest.json"
VECTORS = HERE / "vectors.npz"
DERIVATION = HERE / "derivation_v1.json"
REPORT = HERE / "report_v1.json"
HABIT_REF = ROOT / "original/data/habit_reference_v1.json"
STEADY_EVAL = ROOT / "validation/steady_habits/evaluation_v1.json"

HIGH = ("schedule_conversation", "escalate")
SEVERITY = {"no_action": 0, "monitor": 1, "schedule_conversation": 2, "escalate": 3}
TANH_DIVISOR = 2.35  # quantum/scoring.py _DEVIATION_TANH_DIVISOR
SHORT_WORDS = 250
PRIMARY_TARGET = 0.05  # G9's honest bar
SEED = 20261217
N_BOOT = 2000

# Free parameters, each chosen on derivation writers only (README).
C_OWN_BANDS = (0.5, 1.0, 1.5, 2.0)
C_POP_BANDS = (0.43, 0.75, 1.0)
D_RATIO_CUTS = (0.05, 0.1, 0.2, 0.3)

PILOT_ENV = {
    "TYPICALITY_SCORING": "0",
    "NULL_MODEL": "none",
    "FEATURE_SET": None,
    "OPPORTUNITY_MASK": None,
    "LENGTH_MATCHED_BASELINE": None,
    "LENGTH_MATCHED_SUBMISSION": None,
    "HABIT_WEIGHTS": "off",
    "QUOTE_STRIP_ENABLED": None,
    "CHARACTERISTIC_WEIGHTS": None,
    "TOPIC_VARIANCE_INFLATION": None,
}


# ── statistics ────────────────────────────────────────────────────────────────


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [0.0, 1.0]
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(c - h), 4), round(float(c + h), 4)]


def auc(own, other) -> float | None:
    """Chance a random other-writer paper reads further than a random own
    paper (ties count half)."""
    a, b = np.asarray(own, dtype=float), np.asarray(other, dtype=float)
    if a.size == 0 or b.size == 0:
        return None
    gt = (b[:, None] > a[None, :]).sum() + 0.5 * (b[:, None] == a[None, :]).sum()
    return float(gt / (a.size * b.size))


def cut_for_rate(own: list[float], rate: float) -> float:
    """The lowest cut that flags at most ``rate`` of ``own`` (flag = d >= cut):
    halfway between the k-th and (k+1)-th largest, k = floor(rate * n)."""
    d = sorted(own, reverse=True)
    k = int(np.floor(rate * len(d) + 1e-9))
    if k >= len(d):
        return float(d[-1])
    if k == 0:
        return float(d[0]) + 1e-9
    return float((d[k - 1] + d[k]) / 2.0)


def band(d: float, cuts: dict[str, float]) -> str:
    if d >= cuts["escalate"]:
        return "escalate"
    if d >= cuts["schedule_conversation"]:
        return "schedule_conversation"
    if d >= cuts["monitor"]:
        return "monitor"
    return "no_action"


# ── the arms ──────────────────────────────────────────────────────────────────


def _rms(z: np.ndarray, w: np.ndarray, keep: np.ndarray) -> float:
    n = int(keep.sum())
    if n == 0:
        return 0.0
    zc = np.clip(z, -4.0, 4.0) * w * keep
    return float(np.sqrt(np.sum(zc**2) / n))


def dev_from_rms(rms: float, adj: float) -> float:
    return float(np.clip(np.tanh(rms / TANH_DIVISOR) * adj, 0.0, 1.0))


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 1.0
    return float(1.0 - np.dot(a, b) / (na * nb))


def ternary(z: np.ndarray, b: float) -> np.ndarray:
    """+1 above, 0 near, -1 below: |z| < b is near."""
    return np.where(z >= b, 1.0, np.where(z <= -b, -1.0, 0.0))


def arm_cosine(t: dict, pop: dict, w: np.ndarray) -> float:
    """Cosine Delta (Evert et al. 2017): each text's habits as z-scores
    against the population of writers, weighted as score() weights them,
    over score()'s active set; the distance is 1 - cosine between the new
    paper's profile and the mean profile of the past papers. Scaling a
    profile does not change it, so how extreme a paper is overall drops out
    and only the pattern of over- and under-use counts."""
    act = t["active"]
    zs = (t["x"] - pop["mean"]) / pop["sd"]
    zp = (t["past"] - pop["mean"]) / pop["sd"]
    return cosine_distance(zs * w * act, zp.mean(axis=0) * w * act)


def arm_ternary_own(t: dict, w: np.ndarray, b: float) -> float:
    """Own-frame ternary: score()'s z (against the student's own past papers)
    reduced to above, near or below, then the same weighted root mean
    square. With band b this is the weighted share of habits outside
    +-b of the student's own spread."""
    return _rms(ternary(t["z"], b), w, t["active"])


def arm_ternary_pop(t: dict, pop: dict, w: np.ndarray, b: float) -> float:
    """Population-frame ternary (Evert's discretised Delta): each text's
    population z reduced to above, near or below; cosine distance between
    the new paper's pattern and the mean of the past papers' patterns."""
    act = t["active"]
    ts = ternary((t["x"] - pop["mean"]) / pop["sd"], b)
    tp = ternary((t["past"] - pop["mean"]) / pop["sd"], b).mean(axis=0)
    return cosine_distance(ts * w * act, tp * w * act)


def noisy_mask(cut: float) -> np.ndarray:
    """Habits whose between-writer / within-writer variance ratio in the
    habit-weights reference is below ``cut`` (habits the reference has no
    spread for are kept: they are never compared anyway)."""
    ref = json.loads(HABIT_REF.read_text(encoding="utf-8"))
    w = np.asarray(ref["within_var"], dtype=float)
    b = np.asarray(ref["between_var"], dtype=float)
    measured = (w > 1e-12) | (b > 1e-12)
    r = b / np.maximum(w, 1e-12)
    return measured & (r < cut)


def steady_weights(t: dict, w: np.ndarray) -> np.ndarray:
    from original.quantum.habit_weights import preserve_sum_of_squares
    from original.steady_habits import steadiness_factor

    f = steadiness_factor()
    out = preserve_sum_of_squares(w, f, t["active"])
    return w if out is None else out


def arm_distances(t: dict, pop: dict, params: dict) -> dict[str, float]:
    """Every arm's distance for one trial. ``params`` carries the derivation
    choices (or a grid of them in the derivation phase)."""
    w = t["w"]
    act = t["active"]
    out = {"A": t["deviation"]}
    out["B"] = arm_cosine(t, pop, w)
    for b in params["c_own_bands"]:
        out[f"C_own_{b}"] = dev_from_rms(arm_ternary_own(t, w, b), t["adj"])
    for b in params["c_pop_bands"]:
        out[f"C_pop_{b}"] = arm_ternary_pop(t, pop, w, b)
    for c in params["d_cuts"]:
        keep = act & ~params["noisy"][c]
        out[f"D_{c}"] = dev_from_rms(_rms(t["z"], w, keep), t["adj"])
    we = steady_weights(t, w)
    out["E"] = dev_from_rms(_rms(t["z"], we, act), t["adj"])
    # Combinations with steadiness weighting (candidates for F).
    out["F_E+B"] = arm_cosine(t, pop, we)
    for c in params["d_cuts"]:
        keep = act & ~params["noisy"][c]
        out[f"F_E+D_{c}"] = dev_from_rms(_rms(t["z"], we, keep), t["adj"])
    for b in params["c_own_bands"]:
        out[f"F_E+C_own_{b}"] = dev_from_rms(arm_ternary_own(t, we, b), t["adj"])
    for c in params["d_cuts"]:
        keep = act & ~params["noisy"][c]
        out[f"F_B+D_{c}"] = cosine_distance(
            ((t["x"] - pop["mean"]) / pop["sd"]) * w * keep,
            ((t["past"] - pop["mean"]) / pop["sd"]).mean(axis=0) * w * keep,
        )
    return out


# ── scoring ───────────────────────────────────────────────────────────────────


@contextmanager
def env(**kv):
    import os

    saved = {k: os.environ.get(k) for k in kv}
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def load_vectors() -> dict[tuple[str, int], tuple[np.ndarray, int]]:
    d = np.load(VECTORS)
    return {
        (str(p), int(c)): (x, int(n))
        for p, c, n, x in zip(d["paper"], d["cut"], d["words"], d["X"], strict=True)
    }


def trials(split: str) -> list[dict]:
    """Same-length G9P trials of one split, plus the short cell: the same new
    papers cut to their 250-word opening when they hold 1.5 times that."""
    from validation.scoring_variants.extract import short_ok

    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ws = m["writers"]
    out = []
    for i, t in enumerate(m["trials"]):
        w = ws[t["writer"]]
        if w["split"] != split:
            continue
        base = {
            "g9p_trial": i,
            "writer": t["writer"],
            "pool": w["pool"],
            "kind": t["kind"],
            "paper": t["paper"],
            "past_papers": w["past"],
        }
        out.append({**base, "cell": "same", "cut": 0})
        if short_ok(t["paper"]):
            out.append({**base, "cell": "short", "cut": SHORT_WORDS})
    return out


def score_trials(ts: list[dict], vec: dict) -> None:
    """Score each trial with score() and attach what it built."""
    from original.quantum import scoring as qs
    from original.quantum.state import BaselineSample, StudentState

    captured: list[tuple] = []
    real = qs._rms_z_from_z

    def spy(z, weight_vec, active, n_active):
        captured.append((z.copy(), weight_vec.copy(), active.copy(), n_active))
        return real(z, weight_vec, active, n_active)

    qs._rms_z_from_z = spy
    try:
        with env(**PILOT_ENV):
            cfg = qs.ScoringConfig.from_env()
            for i, t in enumerate(ts):
                st = StudentState(student_id=f"variants:{i}")
                for j, p in enumerate(t["past_papers"]):
                    st.add_sample(
                        BaselineSample(
                            text="",
                            vector=vec[(p, 0)][0],
                            provenance="verified",
                            auth_weight=1.0,
                            assignment=f"a{j}",
                        )
                    )
                x, n = vec[(t["paper"], t["cut"])]
                fd = {c: float(v) for c, v in zip(ALL_FEATURE_CODES, x, strict=True)}
                captured.clear()
                r = qs.score(
                    state=st, submission_vector=x, feature_dict=fd, n_tokens=n, scoring_config=cfg
                )
                z, wv, act, n_act = captured[0]
                rms = real(z, wv, act, n_act)
                d_raw = float(np.tanh(rms / TANH_DIVISOR))
                dev = float(r.authorship.deviation_score)
                t.update(
                    deviation=dev,
                    action=r.recommendation.action,
                    z=z,
                    w=wv,
                    active=act.astype(bool),
                    adj=(dev / d_raw) if d_raw > 0 else 1.0,
                    x=np.asarray(x, dtype=float),
                    past=np.vstack([vec[(p, 0)][0] for p in t["past_papers"]]),
                    words=n,
                )
    finally:
        qs._rms_z_from_z = real


def population(vec: dict) -> dict:
    """Per-habit mean and spread over every whole paper of a derivation
    writer (past papers and new papers; AI essays left out). Spread floored
    at 0.005, the engine's own floor."""
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ws = m["writers"]
    papers = set()
    for w in ws.values():
        if w["split"] == "derivation":
            papers |= set(w["past"])
    for t in m["trials"]:
        if ws[t["writer"]]["split"] == "derivation" and t["kind"] != "ai":
            papers.add(t["paper"])
    X = np.vstack([vec[(p, 0)][0] for p in sorted(papers)])
    return {
        "mean": X.mean(axis=0),
        "sd": np.maximum(X.std(axis=0, ddof=1), 0.005),
        "n_papers": len(papers),
    }


# ── summaries ─────────────────────────────────────────────────────────────────


def rates(rs: list[dict], key: str, cuts: dict[str, float]) -> dict:
    out = {}
    for kind in ("own", "other", "ai"):
        sel = [r for r in rs if r["kind"] == kind]
        k = sum(band(r[key], cuts) in HIGH for r in sel)
        out[kind] = {
            "n": len(sel),
            "conversation_plus": k,
            "rate": round(k / len(sel), 4) if sel else None,
            "ci": wilson(k, len(sel)),
            "monitor_plus": round(
                sum(SEVERITY[band(r[key], cuts)] >= 1 for r in sel) / max(len(sel), 1), 4
            ),
        }
    return out


def today_rates(rs: list[dict]) -> dict:
    out = {}
    for kind in ("own", "other", "ai"):
        sel = [r for r in rs if r["kind"] == kind]
        k = sum(r["action"] in HIGH for r in sel)
        out[kind] = {
            "n": len(sel),
            "conversation_plus": k,
            "rate": round(k / len(sel), 4) if sel else None,
            "ci": wilson(k, len(sel)),
            "monitor_plus": round(
                sum(SEVERITY[r["action"]] >= 1 for r in sel) / max(len(sel), 1), 4
            ),
        }
    return out


def cell_auc(rs: list[dict], key: str) -> dict:
    own = [r[key] for r in rs if r["kind"] == "own"]
    oth = [r[key] for r in rs if r["kind"] == "other"]
    ai = [r[key] for r in rs if r["kind"] == "ai"]
    a1, a2 = auc(own, oth), auc(own, ai)
    return {
        "other_vs_own": None if a1 is None else round(a1, 4),
        "ai_vs_own": None if a2 is None else round(a2, 4),
    }


def make_cuts(own_dist: list[float], target: float, monitor_rate: float, esc_rate: float):
    sc = cut_for_rate(own_dist, target)
    mon = min(cut_for_rate(own_dist, monitor_rate), sc)
    esc = max(cut_for_rate(own_dist, esc_rate), sc)
    return {"monitor": mon, "schedule_conversation": sc, "escalate": esc}


# ── derivation phase ──────────────────────────────────────────────────────────


def derivation() -> dict:
    vec = load_vectors()
    pop = population(vec)
    ts = trials("derivation")
    score_trials(ts, vec)
    params = {
        "c_own_bands": C_OWN_BANDS,
        "c_pop_bands": C_POP_BANDS,
        "d_cuts": D_RATIO_CUTS,
        "noisy": {c: noisy_mask(c) for c in D_RATIO_CUTS},
    }
    for t in ts:
        t["dist"] = arm_distances(t, pop, params)
    same = [t for t in ts if t["cell"] == "same"]
    short = [t for t in ts if t["cell"] == "short"]
    names = list(same[0]["dist"])

    def recs(rs, name):
        return [{"kind": r["kind"], "d": r["dist"][name]} for r in rs]

    aucs = {
        n: {
            "same": round(auc(*_split(recs(same, n))), 4),
            "short": round(auc(*_split(recs(short, n))), 4),
        }
        for n in names
    }

    def pick(prefix: str) -> str:
        c = [n for n in names if n.startswith(prefix)]
        return max(c, key=lambda n: (aucs[n]["same"], aucs[n]["short"]))

    chosen = {"A": "A", "B": "B", "C": pick("C_"), "D": pick("D_"), "E": "E"}
    chosen["F"] = pick("F_")
    # Today's derivation rates (product cut points), for the second target
    # and for the monitor and escalate cut points.
    own = [t for t in same if t["kind"] == "own"]
    today_own_conv = sum(t["action"] in HIGH for t in own) / len(own)
    today_own_mon = sum(SEVERITY[t["action"]] >= 1 for t in own) / len(own)
    today_own_esc = sum(t["action"] == "escalate" for t in own) / len(own)
    targets = {"g9_bar": PRIMARY_TARGET, "today_rate": round(today_own_conv, 4)}
    cuts = {}
    for arm, name in chosen.items():
        od = [t["dist"][name] for t in own]
        cuts[arm] = {
            tg: make_cuts(od, rate, today_own_mon, min(today_own_esc, rate))
            for tg, rate in targets.items()
        }
    der = {
        "study": "scoring_variants_v1 derivation",
        "student_writing": False,
        "writers": "G9P derivation writers only",
        "n_trials": {
            "same": _counts(same),
            "short": _counts(short),
        },
        "population_reference": {
            "n_papers": pop["n_papers"],
            "mean": [round(float(v), 6) for v in pop["mean"]],
            "sd": [round(float(v), 6) for v in pop["sd"]],
        },
        "noisy_habits": {
            str(c): [ALL_FEATURE_CODES[i] for i in np.flatnonzero(params["noisy"][c])]
            for c in D_RATIO_CUTS
        },
        "candidate_auc": aucs,
        "chosen": chosen,
        "today_derivation_own_rates": {
            "conversation_plus": round(today_own_conv, 4),
            "monitor_plus": round(today_own_mon, 4),
            "escalate": round(today_own_esc, 4),
        },
        "targets": targets,
        "cut_points": cuts,
        "derivation_results": {
            arm: {
                cell: {
                    "auc": cell_auc(_flat(rs, name), "d"),
                    **{tg: rates(_flat(rs, name), "d", cuts[arm][tg]) for tg in targets},
                }
                for cell, rs in (("same", same), ("short", short))
            }
            for arm, name in chosen.items()
        },
        "derivation_today_product_cuts": {
            "same": today_rates(same),
            "short": today_rates(short),
        },
    }
    DERIVATION.write_text(json.dumps(der, indent=1) + "\n", encoding="utf-8")
    return der


def _split(rs):
    return [r["d"] for r in rs if r["kind"] == "own"], [r["d"] for r in rs if r["kind"] == "other"]


def _flat(rs, name):
    return [{"kind": r["kind"], "writer": r["writer"], "d": r["dist"][name]} for r in rs]


def _counts(rs):
    return {k: sum(r["kind"] == k for r in rs) for k in ("own", "other", "ai")} | {
        "writers": len({r["writer"] for r in rs})
    }


# ── hold-out phase ────────────────────────────────────────────────────────────


def _committed_unchanged(path: Path) -> bool:
    rel = str(path.relative_to(ROOT))
    try:
        subprocess.run(
            ["git", "ls-files", "--error-unmatch", rel], cwd=ROOT, check=True, capture_output=True
        )
        diff = subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", rel], cwd=ROOT, capture_output=True
        )
    except subprocess.CalledProcessError:
        return False
    return diff.returncode == 0


def bootstrap(rs: list[dict], arms: list[str], cuts: dict, base: str = "A") -> dict:
    """Writer-level bootstrap (hold-out writers resampled with replacement):
    95% intervals of each arm's own and other rates, AUC, and its AUC and
    catch differences against ``base`` at the same target."""
    rng = np.random.default_rng(SEED)
    writers = sorted({r["writer"] for r in rs})
    by = {w: [r for r in rs if r["writer"] == w] for w in writers}
    acc: dict[str, dict[str, list[float]]] = {
        a: {k: [] for k in ("own", "other", "auc", "auc_gain", "catch_gain", "own_change")}
        for a in arms
    }
    for _ in range(N_BOOT):
        pick = [r for w in rng.choice(writers, size=len(writers)) for r in by[w]]
        own = [r for r in pick if r["kind"] == "own"]
        oth = [r for r in pick if r["kind"] == "other"]
        if not own or not oth:
            continue
        a0 = auc([r["d"][base] for r in own], [r["d"][base] for r in oth])
        c0 = np.mean([r["d"][base] >= cuts[base]["schedule_conversation"] for r in oth])
        o0 = np.mean([r["d"][base] >= cuts[base]["schedule_conversation"] for r in own])
        for a in arms:
            sc = cuts[a]["schedule_conversation"]
            o = float(np.mean([r["d"][a] >= sc for r in own]))
            c = float(np.mean([r["d"][a] >= sc for r in oth]))
            u = auc([r["d"][a] for r in own], [r["d"][a] for r in oth])
            acc[a]["own"].append(o)
            acc[a]["other"].append(c)
            acc[a]["auc"].append(u)
            acc[a]["auc_gain"].append(u - a0)
            acc[a]["catch_gain"].append(c - c0)
            acc[a]["own_change"].append(o - o0)
    return {
        a: {
            k: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]
            for k, v in d.items()
        }
        for a, d in acc.items()
    }


def verdict(arm: str, res: dict) -> dict:
    """The pre-registered pass rule (README, "Pass rule"), at the G9-bar
    cut points on the hold-out."""
    same = res["same"]["g9_bar"]
    short_auc = res["short"]["auc"]["other_vs_own"]
    base_short = res["_base_short_auc"]
    checks = {
        "own_at_or_under_5pct": same["rates"]["own"]["rate"] <= PRIMARY_TARGET,
        "catch_not_below_today_matched": same["catch_gain_vs_A"] >= 0,
        "auc_gain_interval_above_0": same["bootstrap"]["auc_gain"][0] > 0,
        "short_auc_not_worse_by_0_02": short_auc >= base_short - 0.02,
    }
    g9p_bar = {
        "own_upper_at_or_under_5pct": same["rates"]["own"]["ci"][1] <= 0.05,
        "other_lower_at_or_over_50pct": same["rates"]["other"]["ci"][0] >= 0.50,
    }
    return {
        "checks": checks,
        "verdict": "pass" if all(checks.values()) else "fail",
        "g9p_strict_bar": g9p_bar,
    }


def holdout(force: bool = False) -> dict:
    if not force and not (
        _committed_unchanged(DERIVATION) and _committed_unchanged(HERE / "README.md")
    ):
        raise SystemExit(
            "derivation_v1.json and README.md must be committed and unchanged "
            "before the hold-out is opened (pre-registration)."
        )
    der = json.loads(DERIVATION.read_text(encoding="utf-8"))
    vec = load_vectors()
    pop = {
        "mean": np.asarray(der["population_reference"]["mean"]),
        "sd": np.asarray(der["population_reference"]["sd"]),
    }
    chosen = der["chosen"]
    params = {
        "c_own_bands": tuple(
            float(chosen[k].split("_")[-1])
            for k in ("C", "F")
            if chosen[k].startswith(("C_own", "F_E+C_own"))
        ),
        "c_pop_bands": tuple(
            float(chosen[k].split("_")[-1]) for k in ("C",) if chosen[k].startswith("C_pop")
        ),
        "d_cuts": tuple(
            float(chosen[k].split("_")[-1])
            for k in ("D", "F")
            if chosen[k].startswith(("D_", "F_E+D", "F_B+D"))
        ),
    }
    params["noisy"] = {c: noisy_mask(c) for c in params["d_cuts"]}
    ts = trials("holdout")
    score_trials(ts, vec)
    arms = list(chosen)
    for t in ts:
        allD = arm_distances(t, pop, params)
        t["d"] = {a: allD[chosen[a]] for a in arms}
    out_cells = {}
    for cell in ("same", "short"):
        rs = [t for t in ts if t["cell"] == cell]
        cell_res = {"today_product_cuts": today_rates(rs), "n": _counts(rs)}
        cell_res["today_product_cuts"]["auc"] = cell_auc(
            [{"kind": r["kind"], "d": r["deviation"]} for r in rs], "d"
        )
        for tg in der["targets"]:
            cuts = {a: der["cut_points"][a][tg] for a in arms}
            boot = bootstrap(rs, arms, cuts)
            base_c = rates([{"kind": r["kind"], "d": r["d"]["A"]} for r in rs], "d", cuts["A"])
            for a in arms:
                flat = [{"kind": r["kind"], "d": r["d"][a]} for r in rs]
                rt = rates(flat, "d", cuts[a])
                cell_res.setdefault(a, {"auc": cell_auc(flat, "d")})[tg] = {
                    "cut_points": cuts[a],
                    "rates": rt,
                    "catch_gain_vs_A": round(
                        (rt["other"]["rate"] or 0) - (base_c["other"]["rate"] or 0), 4
                    ),
                    "bootstrap": boot[a],
                }
        # Descriptive: catch at the hold-out cut that flags as many own
        # papers as today's product cut points do (not a pre-registered
        # quantity; it uses hold-out own papers to place the cut).
        own = [r for r in rs if r["kind"] == "own"]
        oth = [r for r in rs if r["kind"] == "other"]
        k = sum(r["action"] in HIGH for r in own)
        for a in arms:
            od = sorted((r["d"][a] for r in own), reverse=True)
            c = od[k - 1] if k > 0 else float("inf")
            cell_res[a]["descriptive_catch_at_today_holdout_own_count"] = round(
                sum(r["d"][a] >= c for r in oth) / len(oth), 4
            )
        out_cells[cell] = cell_res
    verdicts = {}
    for a in arms:
        if a == "A":
            continue
        res = {
            "same": out_cells["same"][a],
            "short": out_cells["short"][a],
            "_base_short_auc": out_cells["short"]["A"]["auc"]["other_vs_own"],
        }
        verdicts[a] = verdict(a, res)

    # Fidelity: today's arm reproduces the recorded G9P run; arm E
    # reproduces the steady-habits evaluation's steady_weight arm.
    rec = json.loads((ROOT / "validation/proxy_band_rates.json").read_text(encoding="utf-8"))
    by_trial = {r["trial"]: r for r in rec["records"]}
    same = [t for t in ts if t["cell"] == "same"]
    agree = sum(by_trial[t["g9p_trial"]]["action"] == t["action"] for t in same)
    gap = max(abs(by_trial[t["g9p_trial"]]["deviation_score"] - t["deviation"]) for t in same)
    steady = json.loads(STEADY_EVAL.read_text(encoding="utf-8"))["records"]
    sk = {
        (r["cell"], r["paper"], r["writer"], r["kind"]): r["steady_weight_deviation"]
        for r in steady
    }
    e_gap = [
        abs(sk[(t["cell"], t["paper"], t["writer"], t["kind"])] - t["d"]["E"])
        for t in ts
        if (t["cell"], t["paper"], t["writer"], t["kind"]) in sk
    ]
    report = {
        "study": "scoring_variants_v1 hold-out",
        "student_writing": False,
        "holdout_opened": "once, by this run (G9P hold-out writers)",
        "chosen": chosen,
        "targets": der["targets"],
        "fidelity": {
            "today_vs_recorded_g9p": {
                "n": len(same),
                "same_action": agree,
                "max_abs_deviation_gap": round(gap, 6),
            },
            "E_vs_steady_evaluation": {
                "n": len(e_gap),
                "max_abs_gap": round(max(e_gap), 6) if e_gap else None,
            },
        },
        "cells": out_cells,
        "verdicts": verdicts,
        "records": [
            {
                "cell": t["cell"],
                "writer": t["writer"],
                "pool": t["pool"],
                "kind": t["kind"],
                "paper": t["paper"],
                "action_today": t["action"],
                **{f"d_{a}": round(t["d"][a], 6) for a in arms},
            }
            for t in ts
        ],
    }
    REPORT.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("derivation", "holdout"))
    a = ap.parse_args()
    if a.phase == "derivation":
        der = derivation()
        print(json.dumps({k: v for k, v in der.items() if k != "population_reference"}, indent=1))
    else:
        rep = holdout()
        print(json.dumps({k: v for k, v in rep.items() if k != "records"}, indent=1))


if __name__ == "__main__":
    main()
