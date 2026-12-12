"""Topic masking study (pre-registered in validation/topic_mask/README.md).

    .venv/bin/python -m validation.topic_mask.run [--out report.json] [--rows rows.json]

Arms A, B, Bg, C1, C2, D, Dm on three committed corpora (cross_work, pan20,
rj derivation writers), each in a same-topic and a cross-topic cell. Every
arm scores the identical trials. See the README for the definitions and the
pass criteria, which were committed before the first run of this script.

Published prose, fan fiction and adult study participants; not student
writing in a class.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from original.constants import ALL_FEATURE_CODES, FEATURE_DIM  # noqa: E402
from original.context.resolvers import resolve_topic  # noqa: E402
from original.features.pipeline import feature_vector  # noqa: E402
from original.features.topic_mask import mask_topic_words  # noqa: E402
from original.quantum.scoring import ScoringConfig  # noqa: E402
from original.quantum.scoring import score as quantum_score  # noqa: E402
from original.quantum.state import BaselineSample, StudentState  # noqa: E402
from original.rule_d import core as rd  # noqa: E402
from validation.power import wilson_interval  # noqa: E402
from validation.short_regime.stats import auc  # noqa: E402

SEED = 20261212
BOOT = 1000
FLAGGED = {"schedule_conversation", "escalate"}
TOPIC_GATE = 0.25  # TOPIC_NOVELTY_BOUNDS["low"], unchanged
PAPER_WORDS = 1250
SCORED_ARMS = ("A", "B", "Bg", "C1", "C2")
ARMS = SCORED_ARMS + ("D", "Dm")
CANDIDATES = ("B", "Bg", "C1", "C2", "D")
CELLS = ("same", "cross")

VOCAB = (
    "type_token_ratio",
    "hapax_legomena_rate",
    "avg_word_length",
    "lexical_chain_density",
    "thematic_progression_score",
    "paragraph_topic_position",
    "theological_register_score",
    "char_trigram_entropy",
    "perplexity_proxy",
    "repetition_gap_entropy",
    "transition_predictability",
    "vocabulary_introduction_rate",
    "semantic_field_dispersion",
    "semantic_field_concentration",
    "latinate_ratio",
    "nominalization_density",
)
V_IDX = np.array([ALL_FEATURE_CODES.index(c) for c in VOCAB])
V_MASK = np.zeros(FEATURE_DIM, dtype=bool)
V_MASK[V_IDX] = True

CACHE_PATH = Path(os.environ.get("TOPIC_MASK_CACHE", "/tmp/topic_mask_vectors.json"))
_CACHE: dict[str, list[float]] = {}


# ----------------------------------------------------------------- text --
def first_words(text: str, start: int, n: int) -> str:
    """Words start..start+n of ``text``, line and paragraph breaks kept."""
    spans = [m.span() for m in re.finditer(r"\S+", text)]
    piece = spans[start : start + n]
    if not piece:
        return ""
    return text[piece[0][0] : piece[-1][1]]


def n_words(text: str) -> int:
    return len(text.split())


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------- features --
def _load_cache() -> None:
    if CACHE_PATH.exists():
        _CACHE.update(json.loads(CACHE_PATH.read_text()))


def _save_cache() -> None:
    CACHE_PATH.write_text(json.dumps(_CACHE))


def vec(text: str, masked: bool) -> np.ndarray:
    key = ("m:" if masked else "r:") + _sha(text)
    if key not in _CACHE:
        _CACHE[key] = [float(x) for x in feature_vector(mask_topic_words(text) if masked else text)]
        if len(_CACHE) % 40 == 0:
            _save_cache()
    return np.asarray(_CACHE[key], dtype=float)


def arm_vec(text: str, arm: str) -> np.ndarray:
    if arm in ("A", "B", "Bg"):
        return vec(text, False)
    if arm == "C1":
        return vec(text, True)
    out = vec(text, False).copy()  # C2: vocabulary habits from masked text
    out[V_IDX] = vec(text, True)[V_IDX]
    return out


# -------------------------------------------------------------- corpora --
def load_cross_work() -> dict[str, dict]:
    man = json.loads((_ROOT / "validation/public_authors/cross_work_manifest.json").read_text())
    base = _ROOT / "validation/public_authors/cross_work_corpus"
    works: dict[str, dict[str, list[str]]] = {}
    for e in man["entries"]:
        works.setdefault(e["author_id"], {}).setdefault(e["partition_role"], [])
        if e["work_id"] not in works[e["author_id"]][e["partition_role"]]:
            works[e["author_id"]][e["partition_role"]].append(e["work_id"])

    def paper(author: str, work: str, chunk: int) -> str:
        t = (base / author / f"{work}_{chunk:02d}.txt").read_text(encoding="utf-8")
        return first_words(t, 0, PAPER_WORDS)

    out = {}
    for author, roles in sorted(works.items()):
        bw, pw = roles["baseline"], roles["probe"]
        out[author] = {
            "past": [paper(author, w, c) for w in bw for c in (1, 2)],
            "same": [paper(author, w, c) for w in bw for c in (5, 7)],
            "cross": [paper(author, w, c) for w in pw for c in (1, 5)],
        }
    return out


def load_pan20() -> dict[str, dict]:
    base = _ROOT / "validation/pan20_cross_fandom/corpus"
    out = {}
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        docs = [(d / f"{i:04d}_authentic.txt").read_text(encoding="utf-8") for i in range(6)]

        def halves(t: str) -> list[str]:
            return [first_words(t, 0, PAPER_WORDS), first_words(t, PAPER_WORDS, PAPER_WORDS)]

        out[d.name] = {
            "past": halves(docs[0]) + halves(docs[1]),
            "same": halves(docs[2]),
            "cross": [halves(docs[i])[0] for i in (3, 4, 5)],
        }
    return out


def _num_key(p: Path) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p.name))


def _shingles(text: str) -> set:
    w = re.findall(r"[a-z0-9']+", text.lower())
    return {tuple(w[i : i + 8]) for i in range(len(w) - 7)}


def _overlap(a: str, b: str) -> float:
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / len(sa) if sa else 0.0


def rj_derivation(writer_id: str) -> bool:
    return int(hashlib.sha256(writer_id.encode()).hexdigest(), 16) % 2 == 0


def load_rj() -> tuple[dict[str, dict], dict]:
    base = _ROOT / "validation/adversarial/corpus/riddell_juola/baselines"
    out, info = {}, {"skipped": [], "distances": {}}
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        if not rj_derivation(d.name):
            continue  # hold-out writers are never read
        files = sorted(d.glob("*.txt"), key=_num_key)
        texts = [f.read_text(encoding="utf-8") for f in files]
        past = texts[:3]
        cands = [
            t
            for t in texts[3:]
            if n_words(t) >= 250 and all(_overlap(t, p) < 0.30 for p in past)
        ]
        if len(past) < 3 or len(cands) < 4:
            info["skipped"].append(d.name)
            continue
        dist = []
        for t in cands:
            r = resolve_topic(t, past)
            dist.append(float(r["baseline_distance"]) if not r.get("degraded") else float("nan"))
        order = [i for i in np.argsort(dist) if not np.isnan(dist[i])]
        if len(order) < 4:
            info["skipped"].append(d.name)
            continue
        out[d.name] = {
            "past": past,
            "same": [cands[i] for i in order[:2]],
            "cross": [cands[i] for i in order[-2:]],
        }
        info["distances"][d.name] = {
            "same": [round(dist[i], 4) for i in order[:2]],
            "cross": [round(dist[i], 4) for i in order[-2:]],
        }
    return out, info


# -------------------------------------------------------------- scoring --
def build_state(name: str, past: list[str], arm: str) -> StudentState:
    samples = [
        BaselineSample(text=t, vector=arm_vec(t, arm), provenance="verified", auth_weight=1.0)
        for t in past
    ]
    return StudentState(student_id=f"tm:{name}", samples=samples)


def score_one(state: StudentState, text: str, arm: str, leave_out=None) -> tuple[float, bool]:
    v = arm_vec(text, arm)
    res = quantum_score(
        state=state,
        submission_vector=v,
        feature_dict=dict(zip(ALL_FEATURE_CODES, (float(x) for x in v))),
        n_tokens=n_words(text),
        scoring_config=ScoringConfig(),
        leave_out=leave_out,
    )
    return float(res.authorship.deviation_score), res.recommendation.action in FLAGGED


_PROFILES: dict[str, dict] = {}


def profile(text: str) -> dict:
    key = _sha(text)
    if key not in _PROFILES:
        p = rd.build_paper_profile(text, vec(text, False), "", lambda t: vec(t, False), False)
        p["pieces"] = [p["vector"]]  # whole papers (README: zO uses whole past papers)
        _PROFILES[key] = p
    return _PROFILES[key]


def run_corpus(corpus: str, data: dict[str, dict]) -> list[dict]:
    rows = []
    writers = sorted(data)
    for w in writers:
        states = {arm: build_state(w, data[w]["past"], arm) for arm in SCORED_ARMS}
        claimed = [profile(t) for t in data[w]["past"]]
        peers = {o: [profile(t) for t in data[o]["past"]] for o in writers if o != w}
        n_other = 1 if corpus == "rj" else 2
        for cell in CELLS:
            trials = [("genuine", w, t) for t in data[w][cell]] + [
                ("other", o, t) for o in writers if o != w for t in data[o][cell][:n_other]
            ]
            for kind, writer, text in trials:
                topic = resolve_topic(text, data[w]["past"])
                d = float(topic["baseline_distance"])
                gated = (not topic.get("degraded")) and d > TOPIC_GATE
                row = {
                    "corpus": corpus,
                    "cell": cell,
                    "kind": kind,
                    "author": w,
                    "writer": writer,
                    "words": n_words(text),
                    "topic_distance": round(d, 4),
                    "gated": gated,
                }
                for arm in SCORED_ARMS:
                    lo = None
                    if arm == "B" or (arm == "Bg" and gated):
                        lo = V_MASK
                    row[arm], row[f"{arm}_flag"] = score_one(states[arm], text, arm, lo)
                obs = rd.observe(text, vec(text, False), claimed, peers)
                if obs.status == "observed":
                    row["D"], row["D_flag"] = float(obs.index), bool(obs.reads_less_like_student)
                    row["Dm"] = -float(obs.components["word_shape_profile"])
                    row["D_config"] = obs.configuration
                else:
                    row["D"] = row["D_flag"] = row["Dm"] = None
                rows.append(row)
        _save_cache()
        print(f"  {corpus} {w}: {len(rows)} rows", flush=True)
    return rows


# ------------------------------------------------------------ summaries --
def _auc_rows(rows: list[dict], arm: str) -> float | None:
    g = [r[arm] for r in rows if r["kind"] == "genuine" and r.get(arm) is not None]
    o = [r[arm] for r in rows if r["kind"] == "other" and r.get(arm) is not None]
    if not g or not o:
        return None
    return float(auc(np.array(g), np.array(o)))


def _rate(rows: list[dict], arm: str, kind: str) -> dict | None:
    xs = [r[f"{arm}_flag"] for r in rows if r["kind"] == kind and r.get(f"{arm}_flag") is not None]
    if not xs:
        return None
    k = int(sum(xs))
    lo, hi = wilson_interval(k, len(xs))
    return {"k": k, "n": len(xs), "rate": round(k / len(xs), 4), "ci95": [round(lo, 4), round(hi, 4)]}


def _boot_diffs(rows: list[dict], arm: str, rng: np.random.Generator) -> list[float]:
    by = {}
    for r in rows:
        by.setdefault(r["corpus"], {}).setdefault(r["author"], []).append(r)
    diffs = []
    for _ in range(BOOT):
        sample = []
        for authors in by.values():
            names = sorted(authors)
            for a in rng.choice(names, size=len(names), replace=True):
                sample.extend(authors[a])
        x, y = _auc_rows(sample, arm), _auc_rows(sample, "A")
        if x is not None and y is not None:
            diffs.append(x - y)
    return diffs


def summarise(rows: list[dict]) -> dict:
    g = [r for r in rows if r["kind"] == "genuine"]
    o = [r for r in rows if r["kind"] == "other"]
    out: dict = {
        "genuine": len(g),
        "other": len(o),
        "writers": len({r["author"] for r in g}),
        "mean_topic_distance_genuine": round(float(np.mean([r["topic_distance"] for r in g])), 4),
        "gated_share_genuine": round(float(np.mean([r["gated"] for r in g])), 4),
        "gated_share_other": round(float(np.mean([r["gated"] for r in o])), 4),
    }
    rng = np.random.default_rng(SEED)
    for arm in ARMS:
        a = _auc_rows(rows, arm)
        entry: dict = {"auc": None if a is None else round(a, 4)}
        if arm != "Dm":
            entry["honest_flag"] = _rate(rows, arm, "genuine")
            entry["catch"] = _rate(rows, arm, "other")
        if arm in SCORED_ARMS:
            entry["mean_dev_genuine"] = round(float(np.mean([r[arm] for r in g])), 4)
            entry["mean_dev_other"] = round(float(np.mean([r[arm] for r in o])), 4)
        if arm != "A" and a is not None:
            diffs = _boot_diffs(rows, arm, rng)
            entry["auc_diff"] = round(a - _auc_rows(rows, "A"), 4)
            entry["auc_diff_ci95"] = [round(float(np.percentile(diffs, p)), 4) for p in (2.5, 97.5)]
        out[arm] = entry
    return out


def verdicts(pooled: dict) -> dict:
    same, cross = pooled["same"], pooled["cross"]
    out = {}
    for arm in CANDIDATES:
        c, s, ca, sa = cross[arm], same[arm], cross["A"], same["A"]
        checks = {
            "cross_auc_gain": c["auc_diff_ci95"][0] > 0,
            "cross_honest_not_higher": c["honest_flag"]["rate"] <= ca["honest_flag"]["rate"],
            "same_auc_diff_ok": s["auc_diff"] >= -0.01 and s["auc_diff_ci95"][0] > -0.05,
            "same_honest_within_2pt": s["honest_flag"]["rate"] - sa["honest_flag"]["rate"] <= 0.02,
            "same_catch_within_5pt": sa["catch"]["rate"] - s["catch"]["rate"] <= 0.05,
        }
        out[arm] = {"checks": checks, "verdict": "PASS" if all(checks.values()) else "FAIL"}
    return out


def habit_table(data_by_corpus: dict[str, dict], rows: list[dict] | None = None) -> list[dict]:
    """Per habit: how much masking moves it, and mean |z| of genuine and
    other-writer cross-topic papers against the writer's past papers, on the
    text as written (A) and on masked text (C1). A writer contributes to a
    habit's z means only where the habit is active in that writer's past
    papers (as written for "raw", masked for "masked"); ``n_writers_*`` says
    how many did."""
    move = {c: [] for c in ALL_FEATURE_CODES}
    zs = {(k, m): {c: [] for c in ALL_FEATURE_CODES} for k in ("genuine", "other") for m in ("raw", "masked")}
    writers = {m: np.zeros(FEATURE_DIM, dtype=int) for m in ("raw", "masked")}
    for corpus, data in data_by_corpus.items():
        for w, d in data.items():
            for t in d["past"]:
                diff = np.abs(vec(t, False) - vec(t, True))
                for i, c in enumerate(ALL_FEATURE_CODES):
                    move[c].append(diff[i])
            other_texts = [d2["cross"][0] for o, d2 in data.items() if o != w]
            for m in ("raw", "masked"):
                s = build_state(w, d["past"], "A" if m == "raw" else "C1")
                act = s.active_feature_mask
                writers[m] += act
                for kind, texts in (("genuine", d["cross"]), ("other", other_texts)):
                    for t in texts:
                        z = np.minimum(np.abs((vec(t, m == "masked") - s.baseline_mean) / s.baseline_std), 6.0)
                        for i, c in enumerate(ALL_FEATURE_CODES):
                            if act[i]:
                                zs[(kind, m)][c].append(float(z[i]))

    def mean_or_none(xs: list[float]) -> float | None:
        return round(float(np.mean(xs)), 3) if xs else None

    table = []
    for i, c in enumerate(ALL_FEATURE_CODES):
        if writers["raw"][i] == 0 and writers["masked"][i] == 0:
            continue
        e = {
            "habit": c,
            "vocab": c in VOCAB,
            "mean_abs_change_when_masked": round(float(np.mean(move[c])), 4),
            "n_writers_raw": int(writers["raw"][i]),
            "n_writers_masked": int(writers["masked"][i]),
        }
        for (k, m), by in zs.items():
            e[f"z_{k}_{m}"] = mean_or_none(by[c])
        for m in ("raw", "masked"):
            g, o = e[f"z_genuine_{m}"], e[f"z_other_{m}"]
            e[f"sep_{m}"] = None if g is None or o is None else round(o - g, 3)
        table.append(e)
    return table


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--rows", default=None)
    ap.add_argument("--only", default=None, help="comma list of corpora (smoke runs)")
    ap.add_argument(
        "--habits-into",
        default=None,
        help="recompute only the descriptive habit table into an existing report (needs the vector cache)",
    )
    args = ap.parse_args(argv)
    _load_cache()
    if args.habits_into:
        rep = json.loads(Path(args.habits_into).read_text())
        corpora = {"cross_work": load_cross_work(), "pan20": load_pan20(), "rj": load_rj()[0]}
        rep["habits"] = habit_table(corpora)
        Path(args.habits_into).write_text(json.dumps(rep, indent=1) + "\n")
        return 0
    data: dict[str, dict] = {}
    rj, rj_info = {}, {}
    only = set(args.only.split(",")) if args.only else {"cross_work", "pan20", "rj"}
    if "cross_work" in only:
        data["cross_work"] = load_cross_work()
    if "pan20" in only:
        data["pan20"] = load_pan20()
    if "rj" in only:
        rj, rj_info = load_rj()
        data["rj"] = rj
    rows: list[dict] = []
    for corpus, d in data.items():
        print(f"corpus {corpus}: {len(d)} writers", flush=True)
        rows += run_corpus(corpus, d)
    report: dict = {
        "study": "topic-mask-2026-12-12",
        "rj_info": rj_info,
        "by_corpus": {
            c: {cell: summarise([r for r in rows if r["corpus"] == c and r["cell"] == cell]) for cell in CELLS}
            for c in data
        },
        "pooled": {cell: summarise([r for r in rows if r["cell"] == cell]) for cell in CELLS},
    }
    report["verdicts"] = verdicts(report["pooled"])
    report["habits"] = habit_table(data)
    _save_cache()
    print(json.dumps({"pooled": report["pooled"], "verdicts": report["verdicts"]}, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n")
    if args.rows:
        Path(args.rows).write_text(json.dumps(rows) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
