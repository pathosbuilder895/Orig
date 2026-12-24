"""Do the two writing mixes help inside the product's own score()?

    export HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1  # one thread each: about 3 minutes, not 15
    .venv/bin/python -m validation.writing_mixes.extract --jobs 4
    .venv/bin/python -m validation.writing_mixes.run --jobs 4
    .venv/bin/python -m validation.writing_mixes.run --fit

The rules are in README.md, committed before the first run. The first ``run``
writes report_v1.json. ``--fit`` then fits the committed reference
(original/data/writing_mixes_v1.json) on all the study's writers.

Every score is ``quantum.scoring.score`` under ``WRITING_MIXES`` off or on.
The only shortcut: each paper's words and grammar pairs are counted once with
the module's own ``_counts`` and then looked up. Not student writing.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import random
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from original.constants import ACTION_THRESHOLDS, ALL_FEATURE_CODES
from original.features import feature_flags as ff
from original.quantum import writing_mixes as wm
from original.quantum.scoring import ScoringConfig
from original.quantum.scoring import score as quantum_score
from original.quantum.state import BaselineSample, StudentState
from validation.habit_weights.study import _h, _pick
from validation.habit_weights.study_fs3 import _state as _fs3_state
from validation.scoring_variants.run import auc, cut_for_rate, wilson
from validation.writing_mixes.extract import N_NEW, N_PAST, OUT

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COUNTS = HERE / "counts.pkl"
REPORT = HERE / "report_v1.json"

# The 62 words of the research round, unchanged: articles, prepositions, joining
# words, helping verbs and small adverbs. Left out: I, you, he, she, we and
# their forms, which follow the kind of paper more than the writer.
SMALL_WORDS = json.loads((HERE / "small_words.json").read_text(encoding="utf-8"))
N_PAIRS = 60
SETTINGS = ("v1", "fs3", "v1+pattern")
# Settings that met the README's rules: only these go into the committed
# reference, so score() steps aside for the others.
PASSED = ("v1",)
RATES = {"monitor": 0.20, "schedule_conversation": 0.05, "escalate": 0.01}
FLAG_AT = float(ACTION_THRESHOLDS["schedule_conversation"][0])
N_DRAWS = 20
N_BOOT = 2000
SEED = 20261224


# ── papers and trials ─────────────────────────────────────────────────────────


def source(row: dict) -> str:
    if row["writer"].startswith("rj_"):
        return "crowd"
    return "theology" if row["group"] == "theology" else "published"


def half(writer: str) -> int:
    return _h(f"fold:{writer}") % 2


def index(rows: list[dict]) -> dict[str, dict[str, list[int]]]:
    """kind -> writer -> row numbers in file-name order."""
    out: dict = {k: defaultdict(list) for k in ("usual", "short", "set_topic", "ai")}
    for i, r in enumerate(rows):
        g = r["group"]
        out[g if g in out else "usual"][r["writer"]].append(i)
    for by in out.values():
        for w in by:
            by[w].sort(key=lambda i: rows[i]["path"])
    return out


def trials(rows: list[dict], same_half: bool = True) -> list[dict]:
    """One dict per comparison: case, claimed writer, draw, past rows, new row, own."""
    ix = index(rows)
    usual = ix["usual"]
    src = {w: source(rows[v[0]]) for w, v in usual.items()}
    claimed = sorted(w for w, v in usual.items() if len(v) > N_PAST)
    out = []

    def add(case, w, past, new, own, draw=0):
        out.append(
            {"case": case, "writer": w, "past": tuple(past), "new": new, "own": own, "draw": draw}
        )

    for w in claimed:
        past = usual[w][:N_PAST]
        mates = [
            o
            for o in usual
            if o != w and src[o] == src[w] and (not same_half or half(o) == half(w))
        ]
        for case, by in (("usual", None), ("short", ix["short"])):
            own = usual[w][N_PAST : N_PAST + N_NEW] if by is None else by[w]
            for i in own:
                add(case, w, past, i, True)
            for o in mates:
                for i in _pick(f"{w}:{o}", usual[o] if by is None else by[o], 3):
                    add(case, w, past, i, False)
        for i in ix["ai"]["ai"]:
            add("ai", w, past, i, False)
    topic = sorted(w for w in ix["set_topic"] if len(usual[w]) >= N_PAST)
    rng = random.Random(SEED)
    for w in topic:
        for k in range(N_DRAWS):
            past = rng.sample(usual[w], N_PAST)
            for o in topic:
                add("one_topic", w, past, ix["set_topic"][o][0], o == w, k)
    return out


# ── the reference ─────────────────────────────────────────────────────────────


def fit_profiles(counts: list[tuple]) -> dict:
    """The two word groups' averages and spreads over a set of papers."""
    total: dict[str, int] = defaultdict(int)
    for _, _, _, pairs in counts:
        for p, k in pairs.items():
            total[p] += k
    pair_items = sorted(sorted(total), key=lambda p: -total[p])[:N_PAIRS]
    words = np.array([[c[1].get(w, 0) * 100.0 / c[0] for w in SMALL_WORDS] for c in counts])
    pairs_ = np.array([[c[3].get(p, 0) / c[2] for p in pair_items] for c in counts])
    out = {}
    for key, items, m in (
        ("small_words", SMALL_WORDS, words),
        ("grammar_pairs", pair_items, pairs_),
    ):
        sd = m.std(axis=0, ddof=1)
        ok = [j for j in range(len(items)) if sd[j] > 0]
        out[key] = {
            "items": [items[j] for j in ok],
            "mean": [round(float(m[:, j].mean()), 8) for j in ok],
            "sd": [round(float(sd[j]), 8) for j in ok],
        }
    return out


def fit_base(x: np.ndarray, other: np.ndarray, writers: np.ndarray) -> dict:
    """The joining formula and its cut points from one starting score's trials.

    Logistic, light ridge, no negative weight (a larger distance must never
    lower the result). Each writer counts once, own and other sides equally."""
    from scipy.optimize import minimize

    weight = np.zeros(len(x))
    for w in np.unique(writers):
        for side in (True, False):
            sel = (writers == w) & (other == side)
            if sel.any():
                weight[sel] = 1.0 / sel.sum()
    weight /= weight.sum()
    mean, sd = np.average(x, axis=0, weights=weight), x.std(axis=0)
    z = (x - mean) / sd
    y = np.where(other, 1.0, -1.0)

    def loss(p):
        m = y * (z @ p[:3] + p[3])
        s = 1.0 / (1.0 + np.exp(m))
        g = -weight * y * s
        return (
            float(np.sum(weight * np.logaddexp(0.0, -m)) + 0.005 * p[:3] @ p[:3]),
            np.concatenate([z.T @ g + 0.01 * p[:3], [g.sum()]]),
        )

    r = minimize(
        loss, np.full(4, 0.1), jac=True, method="L-BFGS-B", bounds=[(0, None)] * 3 + [(None, None)]
    )
    b = {
        "mean": [float(v) for v in mean],
        "sd": [float(v) for v in sd],
        "coef": [float(v) for v in r.x[:3]],
        "intercept": float(r.x[3]),
    }
    own = [wm.joined(v[0], wm.MixDistances(v[1], v[2]), b) for v in x[~other]]
    b["cut_points"] = {k: cut_for_rate(own, q) for k, q in RATES.items()}
    return b


# ── scoring ───────────────────────────────────────────────────────────────────

_ROWS: list[dict] = []
_COUNTS: dict[str, tuple] = {}


def _init() -> None:
    global _ROWS, _COUNTS
    _ROWS = pickle.loads(OUT.read_bytes())
    _COUNTS = pickle.loads(COUNTS.read_bytes())
    wm._counts = _COUNTS.__getitem__  # type: ignore[assignment]


def _count(text: str) -> tuple:
    return wm._counts(text)


def _state(setting: str, writer: str, past: tuple[int, ...]) -> StudentState:
    if setting == "fs3":
        x = np.array([_ROWS[i]["fs3"] for i in past])
        m = np.array([[c in _ROWS[i]["unmeasured"] for c in ALL_FEATURE_CODES] for i in past])
        return _fs3_state(writer, x, m)
    return StudentState(
        student_id=f"wm:{writer}",
        samples=[
            BaselineSample(
                text="",
                vector=_ROWS[i]["v1"],
                provenance="verified",
                auth_weight=1.0,
                assignment=f"a{k}",
            )
            for k, i in enumerate(past)
        ],
    )


def _score_chunk(job: tuple[list[dict], str, str | None]) -> list[tuple]:
    """(deviation, action, small words, grammar pairs) for each trial. With a
    reference path the switch is on; without, off."""
    ts, setting, ref_path = job
    ref = None
    if ref_path:
        os.environ["WRITING_MIXES_PATH"] = ref_path
        ref = wm.load_reference()
        assert ref is not None, ref_path
    name = "fs3" if setting == "fs3" else "v1"
    cfg = ScoringConfig(
        measurement=name,
        opportunity_mask="on" if setting == "fs3" else "off",
        pattern_distance="on" if setting == "v1+pattern" else "off",
        writing_mixes="on" if ref_path else "off",
    )
    out, states = [], {}
    for t in ts:
        key = (t["writer"], t["past"])
        if key not in states:
            states = {key: _state(setting, *key)}
        r = _ROWS[t["new"]]
        mask = (
            np.array([c in r["unmeasured"] for c in ALL_FEATURE_CODES])
            if setting == "fs3"
            else None
        )
        d = wm.mix_distances(r["text"], [_ROWS[i]["text"] for i in t["past"]], ref) if ref else None
        with ff.measuring(name):
            res = quantum_score(
                state=states[key],
                submission_vector=r[name],
                feature_dict=dict(zip(ALL_FEATURE_CODES, r[name].tolist(), strict=True)),
                n_tokens=r["words"],
                scoring_config=cfg,
                unmeasured_mask=mask,
                writing_mixes=d,
            )
        if ref_path and d is not None:
            assert res.writing_mixes_applied
        out.append(
            (res.authorship.deviation_score, res.recommendation.action)
            + ((d.small_words, d.grammar_pairs) if d else (np.nan, np.nan))
        )
    return out


def score_all(ex, ts: list[dict], setting: str, ref_path: str | None, n: int = 24) -> list[tuple]:
    size = max(1, len(ts) // n + 1)
    chunks = [(ts[i : i + size], setting, ref_path) for i in range(0, len(ts), size)]
    return [r for c in ex.map(_score_chunk, chunks) for r in c]


# ── reading the result ────────────────────────────────────────────────────────


def by_writer(ts: list[dict], dev: np.ndarray, flagged: np.ndarray) -> dict[str, tuple]:
    """writer -> (AUC, share of own flagged, share of others flagged), the
    writer's draws averaged."""
    groups: dict = defaultdict(lambda: ([], []))
    for i, t in enumerate(ts):
        groups[(t["writer"], t["draw"])][0 if t["own"] else 1].append(i)
    acc = defaultdict(list)
    for (w, _), (a, b) in groups.items():
        if a and b:
            acc[w].append((auc(dev[a], dev[b]), flagged[a].mean(), flagged[b].mean()))
    return {w: tuple(np.mean(v, axis=0)) for w, v in acc.items()}


def compare(off: dict[str, tuple], on: dict[str, tuple]) -> dict:
    ws = sorted(set(off) & set(on))
    a, b = np.array([off[w] for w in ws]), np.array([on[w] for w in ws])
    draw = np.random.default_rng(SEED).integers(0, len(ws), (N_BOOT, len(ws)))
    d = (b - a)[draw].mean(axis=1)
    out: dict = {"writers": len(ws)}
    for k, name in enumerate(("auc", "own_flagged", "other_flagged")):
        out[name] = {
            "off": round(float(a[:, k].mean()), 4),
            "on": round(float(b[:, k].mean()), 4),
            "gain": round(float((b - a)[:, k].mean()), 4),
            "gain_95": [round(float(q), 4) for q in np.percentile(d[:, k], (2.5, 97.5))],
        }
    return out


def _tally(flags: np.ndarray) -> list:
    k, n = int(flags.sum()), len(flags)
    return [k, n, wilson(k, n)]


def verdict(c: dict) -> dict:
    u = c["usual"]
    checks = {
        "1 usual: AUC gain interval above 0": u["auc"]["gain_95"][0] > 0,
        "2 usual: more other writers caught, interval above 0": u["other_flagged"]["gain_95"][0]
        > 0,
        "3 usual: own flagged at most 7% and at most 1 point more": u["own_flagged"]["on"] <= 0.07
        and u["own_flagged"]["gain"] <= 0.01,
        "4 300 words not lower, AI lower end above -0.01": c["short"]["auc"]["gain"] >= 0
        and c["ai"]["auc"]["gain_95"][0] > -0.01,
        "5 one topic does not fall by more than 0.02": c["one_topic"]["auc"]["gain"] >= -0.02,
    }
    return {"checks": checks, "verdict": "PASS" if all(checks.values()) else "FAIL"}


def study(jobs: int) -> dict:
    rows = pickle.loads(OUT.read_bytes())
    if not COUNTS.exists():
        with ProcessPoolExecutor(jobs) as ex:
            got = list(ex.map(_count, [r["text"] for r in rows], chunksize=8))
        COUNTS.write_bytes(pickle.dumps({r["text"]: c for r, c in zip(rows, got, strict=True)}))
    counts = pickle.loads(COUNTS.read_bytes())
    human = [r for r in rows if r["group"] in ("general", "theology")]
    short_texts = sorted(r["path"] for r in rows if counts[r["text"]][0] < wm.MIN_WORDS)
    ts = trials(rows)
    h = np.array([half(t["writer"]) for t in ts])
    own = np.array([t["own"] for t in ts])
    case = np.array([t["case"] for t in ts])
    who = np.array([t["writer"] for t in ts])
    group = {r["writer"]: source(r) for r in human}
    same = np.array([half(rows[t["new"]]["writer"]) == half(t["writer"]) for t in ts])
    report: dict = {
        "papers": len(rows),
        "too_short_after_cleaning": short_texts,
        "trials": {
            c: [int(((case == c) & own).sum()), int(((case == c) & ~own).sum())]
            for c in dict.fromkeys(case)
        },
        "settings": {},
        "fits": {},
    }
    with (
        ProcessPoolExecutor(jobs, initializer=_init) as ex,
        tempfile.TemporaryDirectory() as tmp,
    ):
        for setting in SETTINGS:
            off = score_all(ex, ts, setting, None)
            dev_off = np.array([r[0] for r in off])
            dev_on, flag_on, flag_off, act_on = (np.zeros(len(ts)) for _ in range(4))
            for test in (0, 1):
                fit = (h != test) & (case == "usual")
                fit_papers = [counts[r["text"]] for r in human if half(r["writer"]) != test]
                ref: dict = {**fit_profiles(fit_papers), "bases": {}}
                x = np.array(
                    [(dev_off[i], *_dist(rows, counts, ts[i], ref)) for i in np.where(fit)[0]]
                )
                ok = ~np.isnan(x).any(axis=1)
                ref["bases"][setting] = fit_base(x[ok], ~own[fit][ok], who[fit][ok])
                p = Path(tmp) / f"{setting}{test}.json"
                p.write_text(json.dumps(ref), encoding="utf-8")
                sel = np.where(h == test)[0]
                on = score_all(ex, [ts[i] for i in sel], setting, str(p))
                dev_on[sel] = [r[0] for r in on]
                flag_on[sel] = [r[0] >= FLAG_AT for r in on]
                act_on[sel] = [r[1] in ("schedule_conversation", "escalate") for r in on]
                cut = cut_for_rate(dev_off[fit & own].tolist(), RATES["schedule_conversation"])
                flag_off[sel] = dev_off[sel] >= cut
                report["fits"][f"{setting} tested on half {test}"] = {
                    **ref["bases"][setting],
                    "off_cut": cut,
                    "pairs": ref["grammar_pairs"]["items"],
                }
            picks = {c: case == c for c in ("usual", "short", "ai", "one_topic")}
            # AI papers carry no own paper of their own: read against the usual own papers.
            picks["ai"] = (case == "ai") | ((case == "usual") & own)
            picks["theology"] = (case == "usual") & np.array([group[w] == "theology" for w in who])
            picks["one_topic_same_half"] = (case == "one_topic") & same
            for s in ("crowd", "published"):
                picks[s] = (case == "usual") & np.array([group[w] == s for w in who])
            res = {}
            for name, m in picks.items():
                sub = [ts[i] for i in np.where(m)[0]]
                res[name] = compare(
                    by_writer(sub, dev_off[m], flag_off[m]), by_writer(sub, dev_on[m], flag_on[m])
                )
            u = case == "usual"
            res["counts_usual"] = {
                f"{side}_{arm}": [
                    int(f[u & s].sum()),
                    int((u & s).sum()),
                    wilson(int(f[u & s].sum()), int((u & s).sum())),
                ]
                for side, s in (("own", own), ("other", ~own))
                for arm, f in (("off", flag_off), ("on", flag_on), ("on_action", act_on))
            }
            res.update(verdict(res))
            report["settings"][setting] = res
    p = report["settings"]["v1+pattern"]["usual"]["auc"]["gain_95"][0]
    report["adds_to_pattern_distance"] = bool(p > 0)
    return report


def _dist(rows, counts, t, ref) -> tuple[float, float]:
    wm._counts = counts.__getitem__  # type: ignore[assignment]
    d = wm.mix_distances(rows[t["new"]]["text"], [rows[i]["text"] for i in t["past"]], ref)
    return (d.small_words, d.grammar_pairs) if d else (np.nan, np.nan)


def fit_final(jobs: int) -> dict:
    """The committed reference: the same fit, on every writer of the study."""
    rows, counts = pickle.loads(OUT.read_bytes()), pickle.loads(COUNTS.read_bytes())
    human = [r for r in rows if r["group"] in ("general", "theology")]
    ts = [t for t in trials(rows, same_half=False) if t["case"] == "usual"]
    own = np.array([t["own"] for t in ts])
    who = np.array([t["writer"] for t in ts])
    ref: dict = {
        "note": "Fitted by validation/writing_mixes/run.py --fit. Adults who took part in a "
        "study, published writers and theology papers, not students.",
        "papers": len(human),
        "writers": len({r["writer"] for r in human}),
        **fit_profiles([counts[r["text"]] for r in human]),
        "bases": {},
    }
    mix = np.array([_dist(rows, counts, t, ref) for t in ts])
    with ProcessPoolExecutor(jobs, initializer=_init) as ex:
        for setting in PASSED:
            dev = np.array([r[0] for r in score_all(ex, ts, setting, None)])
            x = np.column_stack([dev, mix])
            ok = ~np.isnan(x).any(axis=1)
            ref["bases"][setting] = fit_base(x[ok], ~own[ok], who[ok])
    return ref


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--fit", action="store_true")
    a = ap.parse_args()
    if a.fit:
        wm.DATA_PATH.write_text(json.dumps(fit_final(a.jobs), indent=1) + "\n", encoding="utf-8")
        assert wm._load(str(wm.DATA_PATH)) is not None
        print(f"wrote {wm.DATA_PATH}")
        return
    r = study(a.jobs)
    REPORT.write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "fits"}, indent=1))


if __name__ == "__main__":
    main()
