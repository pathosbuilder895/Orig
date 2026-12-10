"""
validation/adversarial/tier_overlap.py: report-only. Which measurements put
gate G-A2's AI imitations, and the authors' own writing cut to the same
length, far from the authors' past papers?

G-A2 (length matched, 2026-11-20) found that the ~650-word Claude imitations
and the victims' own held-out documents cut to the same length are both
flagged, and that the score does not tell them apart (AUROC 0.27-0.43). This
asks what the two have in common: which tiers and measurements carry the
distance in each, and by how much, beside the same held-out documents at full
length.

Groups, scored on G-A2's live path and flags (`report.LIVE_SCORING_ENV`, the
API route):

  imitation  the `llm_imitation` cells (25 documents)
  slice      the `genuine_slice` cells: each victim's held-out documents cut
             to its imitation's word count (50)
  full       the same held-out documents uncut, against the same baselines
             (50)

For every scored document it records the route's z-vector and each feature's
term in the score's rms_z, `clip(z, -4, 4) * weight * active` squared over
`n_active` (`quantum/scoring.py:_rms_z_from_z`). Both are captured from the
first `_rms_z_from_z` call inside the route's `quantum_score` call and paired
with the reported score by its deviation. The patches only record: they return
exactly what the originals return.

Aggregates (tier shares, per-measurement means) read only the columns that
are MEASURABLE on `public_authors` (`validation/measurability.py`). Tier 16
is corpus-limited there and `catastrophe_index` is structurally blank; the
score still uses them, so their part of the distance is reported as one
separate "not measurable here" share, never as a finding. Report-only: no
gate reads it.

    .venv/bin/python -m validation.adversarial.tier_overlap collect \\
        --out validation/adversarial/reports/2026-11-30_tier_overlap.json
    .venv/bin/python -m validation.adversarial.tier_overlap summarize \\
        --report validation/adversarial/reports/2026-11-30_tier_overlap.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

GROUPS = ("imitation", "slice", "full")
CORPUS = "public_authors"
Z_CAP = 4.0
_ACTIONS = ("no_action", "monitor", "schedule_conversation", "escalate")

# Filled inside each worker process by the patched scorer.
_CAPTURED: list[dict] = []
_PENDING: dict = {}


# ── Collection ────────────────────────────────────────────────────────────────


def _install_patches() -> None:
    """Record, per route scoring call, the z-vector and per-feature rms_z
    terms of its first `_rms_z_from_z` call. Nothing returned changes."""
    import original.routers.students_scoring as route
    from original.quantum import scoring

    orig_rms = scoring._rms_z_from_z
    orig_score = route.quantum_score

    def rms_wrap(z, weight_vec, active, n_active):
        if "terms" not in _PENDING:
            weighted = np.clip(z, -Z_CAP, Z_CAP) * weight_vec * active.astype(np.float64)
            _PENDING["terms"] = (weighted**2 / max(int(n_active), 1)).tolist()
            _PENDING["z"] = np.asarray(z, dtype=float).tolist()
            _PENDING["active"] = np.asarray(active, dtype=bool).tolist()
            _PENDING["n_active"] = int(n_active)
        return orig_rms(z, weight_vec, active, n_active)

    def score_wrap(*args, **kwargs):
        _PENDING.clear()
        out = orig_score(*args, **kwargs)
        if "terms" in _PENDING:
            call = dict(_PENDING)
            call["dev"] = float(out.authorship.deviation_score)
            _CAPTURED.append(call)
        _PENDING.clear()
        return out

    scoring._rms_z_from_z = rms_wrap
    route.quantum_score = score_wrap


def _init() -> None:
    from validation.adversarial import report

    report._worker_init()
    _install_patches()


def match_calls(scores: list, calls: list[dict]) -> list[dict | None]:
    """Pair each reported score, in order, with the next captured call whose
    deviation is exactly equal (the API returns the score unrounded). A call
    with no reported score is skipped; a score with no call gets None. On the
    live route every captured call is a reported score, so the pairing is
    one to one."""
    out: list[dict | None] = []
    j = 0
    for s in scores:
        found = None
        k = j
        while s is not None and k < len(calls):
            if calls[k]["dev"] == s:
                found = calls[k]
                j = k + 1
                break
            k += 1
        out.append(found)
    return out


def _run_job(job: tuple) -> list[dict]:
    from validation.adversarial import report

    group, cell = job
    start = len(_CAPTURED)
    row = report._row(cell, "api")
    calls = _CAPTURED[start:]
    side = "impostor" if group == "imitation" else "holdout"
    scores = row.get(f"{side}_scores") or []
    actions = row.get(f"{side}_actions") or []
    words = row.get(f"{side}_words") or []
    docs = []
    for i, call in enumerate(match_calls(scores, calls)):
        docs.append(
            {
                "group": group,
                "victim": cell.profile.victim_id,
                "n": cell.n,
                "index": i,
                "words": words[i] if i < len(words) else None,
                "score": scores[i],
                "action": actions[i] if i < len(actions) else None,
                "terms": call["terms"] if call else None,
                "z": call["z"] if call else None,
                "active": call["active"] if call else None,
                "n_active": call["n_active"] if call else None,
            }
        )
    return docs


def build_jobs(ns=None, seed=None) -> list[tuple]:
    """(group, Cell) jobs: G-A2's own imitation and slice cells, plus one
    `genuine_full` cell per (victim, N) that has an imitation, scoring the
    uncut held-out documents against the same baselines."""
    from validation.adversarial import report
    from validation.adversarial.profiles import VictimProfile, build_victim_profiles

    ns = report.NS if ns is None else ns
    seed = report.HARNESS_SEED if seed is None else seed
    cells = report.build_cells(("llm_imitation", "genuine_slice"), ns, seed)
    jobs = [("imitation" if c.kind == "llm_imitation" else "slice", c) for c in cells]
    imitated = {(c.profile.victim_id, c.n) for c in cells if c.kind == "llm_imitation"}
    for n in ns:
        for p in build_victim_profiles(n_baselines=n, seed=seed):
            if (p.victim_id, n) not in imitated:
                continue
            profile = VictimProfile(
                victim_id=p.victim_id,
                baselines=list(p.baselines),
                genuine_holdout=list(p.genuine_holdout),
                impostor_docs=[],
            )
            cell = report.Cell(
                corpus="controls", kind="genuine_full", n=n, attack="none", profile=profile
            )
            jobs.append(("full", cell))
    return jobs


def _round_doc(doc: dict) -> dict:
    out = dict(doc)
    for key in ("terms", "z"):
        if out.get(key) is not None:
            out[key] = [round(float(v), 8) for v in out[key]]
    return out


def _scoring_code_changes() -> list[str] | None:
    """Uncommitted changes under original/ (the scoring code), or None when
    git is unavailable. An empty list means the run scored HEAD's code."""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--", "original"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [line[3:] for line in out.splitlines() if line.strip()]


def collect(workers: int) -> dict:
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from validation.adversarial.imitation_controls import _git_sha
    from validation.adversarial.report import LIVE_SCORING_ENV

    jobs = build_jobs()

    def cost(job):
        p = job[1].profile
        return -sum(len(t.split()) for t in p.baselines + p.genuine_holdout + p.impostor_docs)

    jobs.sort(key=cost)
    started = time.monotonic()
    docs: list[dict] = []
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init) as pool:
        futures = [pool.submit(_run_job, job) for job in jobs]
        for done, future in enumerate(as_completed(futures), 1):
            docs += future.result()
            if done % 10 == 0 or done == len(jobs):
                print(f"[tier_overlap] {done}/{len(jobs)} cells", flush=True)
    order = {g: i for i, g in enumerate(GROUPS)}
    docs.sort(key=lambda d: (order[d["group"]], d["n"], d["victim"], d["index"]))
    docs = [_round_doc(d) for d in docs]
    meta = {
        "git_sha": _git_sha(),
        "scoring_code_uncommitted": _scoring_code_changes(),
        "live_scoring_env": dict(LIVE_SCORING_ENV),
        "workers": workers,
        "runtime_seconds": round(time.monotonic() - started, 1),
        "n_cells": len(jobs),
        "unmatched": sum(d["terms"] is None for d in docs),
        # The vector cache keys on text, not code version: a run that used
        # one did not necessarily score at git_sha.
        "vector_cache": os.environ.get("CALIBRATION_GATE_VECTOR_CACHE") or None,
    }
    return {"meta": meta, "docs": docs}


# ── Summary ───────────────────────────────────────────────────────────────────


def measurable_mask() -> np.ndarray:
    """True for the feature columns aggregates may read on this corpus."""
    from original.constants import ALL_FEATURE_CODES
    from validation import measurability

    keep = set(measurability.measurable_codes(CORPUS))
    return np.array([c in keep for c in ALL_FEATURE_CODES])


def cross_work_victims() -> set[str]:
    """The six victims whose baselines and held-out documents are separate
    works of continuous prose (validation/public_authors/cross_work_manifest.json)."""
    from validation.adversarial import profiles

    manifest = profiles._load_json(profiles._CROSS_WORK_MANIFEST_PATH)
    return set(profiles._group_cross_work_manifest_by_author(manifest))


def _shares(doc: dict) -> np.ndarray:
    terms = np.asarray(doc["terms"], dtype=float)
    total = terms.sum()
    return terms / total if total > 0 else np.zeros_like(terms)


def _capped_z(doc: dict) -> np.ndarray:
    return np.clip(np.asarray(doc["z"], dtype=float), -Z_CAP, Z_CAP)


def tier_table(docs: list[dict], mask: np.ndarray) -> dict:
    """Per group and tier: the mean share of a document's rms_z^2 that the
    tier's measurable active columns carry, and their mean |z| (capped).
    `not_measurable` is the mean share carried by active columns outside the
    mask."""
    from original.constants import ALL_FEATURE_CODES, FEATURE_TIER

    tier_of = np.array([FEATURE_TIER[c] for c in ALL_FEATURE_CODES])
    out: dict = {}
    for g in GROUPS:
        per_tier: dict = defaultdict(lambda: {"share": [], "abs_z": []})
        outside = []
        for d in (x for x in docs if x["group"] == g):
            share, absz = _shares(d), np.abs(_capped_z(d))
            active = np.asarray(d["active"], dtype=bool)
            outside.append(float(share[active & ~mask].sum()))
            for t in np.unique(tier_of[mask & active]):
                idx = mask & active & (tier_of == t)
                per_tier[int(t)]["share"].append(float(share[idx].sum()))
                per_tier[int(t)]["abs_z"].append(float(absz[idx].mean()))
        out[g] = {
            "tiers": {
                str(t): {
                    "share": float(np.mean(v["share"])),
                    "mean_abs_z": float(np.mean(v["abs_z"])),
                    "n_docs": len(v["share"]),
                }
                for t, v in sorted(per_tier.items())
            },
            "not_measurable_share": float(np.mean(outside)) if outside else None,
        }
    return out


def feature_table(docs: list[dict], mask: np.ndarray) -> dict:
    """Per group and measurable column: mean share of rms_z^2, mean signed
    z (capped, over documents where the column is active) and the share of
    those documents beyond 2 SD."""
    from original.constants import ALL_FEATURE_CODES

    out: dict = {}
    for g in GROUPS:
        ds = [x for x in docs if x["group"] == g]
        if not ds:
            continue
        shares = np.array([_shares(d) for d in ds])
        z = np.array([_capped_z(d) for d in ds])
        active = np.array([d["active"] for d in ds], dtype=bool)
        cols = {}
        for i, code in enumerate(ALL_FEATURE_CODES):
            if not mask[i] or not active[:, i].any():
                continue
            zi = z[active[:, i], i]
            cols[code] = {
                "share": float(shares[:, i].mean()),
                "mean_z": float(zi.mean()),
                "beyond_2sd": float(np.mean(np.abs(zi) > 2.0)),
            }
        out[g] = cols
    return out


def same_side(docs: list[dict], code: str) -> tuple[int, int]:
    """Over (victim, N) pairs with both an imitation and slices where the
    column is active: how many have the imitation's z and the slices' mean
    z on the same side of the past papers' mean."""
    from original.constants import ALL_FEATURE_CODES

    i = ALL_FEATURE_CODES.index(code)
    by_pair: dict = defaultdict(lambda: defaultdict(list))
    for d in docs:
        if d["group"] in ("imitation", "slice") and d["active"][i]:
            by_pair[(d["victim"], d["n"])][d["group"]].append(float(d["z"][i]))
    same = n = 0
    for groups in by_pair.values():
        if groups["imitation"] and groups["slice"]:
            n += 1
            same += int(np.sign(np.mean(groups["imitation"])) == np.sign(np.mean(groups["slice"])))
    return same, n


def rates(docs: list[dict]) -> dict:
    out = {}
    for g in GROUPS:
        ds = [x for x in docs if x["group"] == g]
        if not ds:
            continue
        steps = [_ACTIONS.index(d["action"]) for d in ds]
        rms = [float(np.sqrt(np.sum(d["terms"]))) for d in ds]
        words = [d["words"] for d in ds]
        out[g] = {
            "n": len(ds),
            "words_min": min(words),
            "words_max": max(words),
            "median_score": float(np.median([d["score"] for d in ds])),
            "median_rms_z": float(np.median(rms)),
            "monitor_plus": float(np.mean([s >= 1 for s in steps])),
            "conversation_plus": float(np.mean([s >= 2 for s in steps])),
        }
    return out


def _auroc(high: list[float], low: list[float]) -> float | None:
    """P(a value from `high` exceeds one from `low`), ties counted half."""
    if not high or not low:
        return None
    h, lo = np.asarray(high)[:, None], np.asarray(low)[None, :]
    return float(((h > lo).sum() + 0.5 * (h == lo).sum()) / (h.size * lo.size))


def set_counts(docs: list[dict], code: str) -> dict:
    """Per victim set: how many imitations and excerpts have the column
    active, and how many distinct victims those imitations come from. A
    per-set reading resting on one or two victims should say so."""
    from original.constants import ALL_FEATURE_CODES

    i = ALL_FEATURE_CODES.index(code)
    cross = cross_work_victims()
    out = {}
    for name, in_cross in (("cross_work", True), ("plain", False)):
        ds = [d for d in docs if d["active"][i] and (d["victim"] in cross) == in_cross]
        imits = [d for d in ds if d["group"] == "imitation"]
        out[name] = {
            "imitations": len(imits),
            "imitation_victims": len({d["victim"] for d in imits}),
            "excerpts": sum(d["group"] == "slice" for d in ds),
        }
    return out


def separation(
    docs: list[dict], mask: np.ndarray, top: int | None = 12, min_n: int = 10
) -> list[dict]:
    """Per measurable column active on at least `min_n` imitations, how well
    its own capped z tells the same-length excerpts from the imitations:
    AUROC of excerpt z above imitation z, pooled and per victim set, ranked
    by distance from 0.5. Post hoc: every column is tried on the same
    documents it is read on, so the best of them are expected to look
    better than they are."""
    from original.constants import ALL_FEATURE_CODES

    cross = cross_work_victims()
    sets = {
        "all": lambda d: True,
        "cross_work": lambda d: d["victim"] in cross,
        "plain": lambda d: d["victim"] not in cross,
    }
    out = []
    for i, code in enumerate(ALL_FEATURE_CODES):
        if not mask[i]:
            continue
        row = {"code": code}
        for name, keep in sets.items():
            vals = {
                g: [
                    float(_capped_z(d)[i])
                    for d in docs
                    if d["group"] == g and d["active"][i] and keep(d)
                ]
                for g in ("imitation", "slice")
            }
            row[name] = _auroc(vals["slice"], vals["imitation"])
            if name == "all":
                row["n_imitation"], row["n_slice"] = len(vals["imitation"]), len(vals["slice"])
        if row["all"] is not None and row["n_imitation"] >= min_n:
            row["n_by_set"] = set_counts(docs, code)
            out.append(row)
    out.sort(key=lambda r: -abs(r["all"] - 0.5))
    return out if top is None else out[:top]


def _separation_counts(rows: list[dict]) -> dict:
    """How many columns were tried, and how many reached AUROC >= 0.8 or
    <= 0.2 pooled, and in both victim sets."""

    def far(v):
        return v is not None and (v >= 0.8 or v <= 0.2)

    return {
        "columns_tried": len(rows),
        "pooled_far": sum(far(r["all"]) for r in rows),
        "both_sets_far": sum(far(r["cross_work"]) and far(r["plain"]) for r in rows),
    }


def standouts(
    docs: list[dict], mask: np.ndarray, z_short: float = 1.0, z_full: float = 0.5
) -> list[str]:
    """Columns that read differently on any short text, by a rule chosen
    after looking: in each victim set separately, the imitations' and the
    excerpts' mean z are on the same side and at least `z_short` from the
    past papers, while the full-length documents' mean z is within `z_full`."""
    from original.constants import ALL_FEATURE_CODES

    cross = cross_work_victims()
    picked = []
    for i, code in enumerate(ALL_FEATURE_CODES):
        if not mask[i]:
            continue
        ok = True
        for in_cross in (True, False):
            means = {}
            for g in GROUPS:
                vals = [
                    float(_capped_z(d)[i])
                    for d in docs
                    if d["group"] == g and d["active"][i] and (d["victim"] in cross) == in_cross
                ]
                means[g] = float(np.mean(vals)) if vals else None
            if None in means.values():
                ok = False
                break
            mi, ms, mf = means["imitation"], means["slice"], means["full"]
            if not (
                np.sign(mi) == np.sign(ms) and min(abs(mi), abs(ms)) >= z_short and abs(mf) < z_full
            ):
                ok = False
                break
        if ok:
            picked.append(code)
    return picked


def excess_share(docs: list[dict], codes: list[str]) -> dict:
    """For the imitations and the excerpts: the mean share of rms_z^2 the
    columns carry, and the part of the extra rms_z^2 over the full-length
    documents (difference of group means) that they carry."""
    from original.constants import ALL_FEATURE_CODES

    idx = [ALL_FEATURE_CODES.index(c) for c in codes]

    def means(g):
        ds = [d for d in docs if d["group"] == g]
        total = float(np.mean([np.sum(d["terms"]) for d in ds]))
        part = float(np.mean([np.sum(np.asarray(d["terms"])[idx]) for d in ds]))
        share = float(np.mean([_shares(d)[idx].sum() for d in ds]))
        return total, part, share

    full_total, full_part, _ = means("full")
    out = {}
    for g in ("imitation", "slice"):
        total, part, share = means(g)
        extra = total - full_total
        out[g] = {
            "share": share,
            "extra_rms_z2": extra,
            "share_of_extra": (part - full_part) / extra if extra > 0 else None,
        }
    return out


def summarize(docs: list[dict], top: int = 10) -> dict:
    from validation import measurability

    docs = [d for d in docs if d["terms"] is not None]
    mask = measurable_mask()
    feats = feature_table(docs, mask)
    measurability.assert_aggregatable(sorted({c for g in feats.values() for c in g}), CORPUS)
    picked = standouts(docs, mask)
    imit, sl = feats.get("imitation", {}), feats.get("slice", {})
    common = sorted(imit, key=lambda c: -(imit[c]["share"] + sl.get(c, {}).get("share", 0.0)))
    diff = {c: imit[c]["share"] - sl[c]["share"] for c in imit if c in sl}

    def entry(code):
        e = {g: feats[g].get(code) for g in feats}
        e["code"] = code
        return e

    return {
        "rates": rates(docs),
        "tiers": tier_table(docs, mask),
        "top_shared": [{**entry(c), "same_side": list(same_side(docs, c))} for c in common[:top]],
        "imitation_only": [entry(c) for c in sorted(diff, key=lambda c: -diff[c])[:8]],
        "slice_only": [entry(c) for c in sorted(diff, key=lambda c: diff[c])[:8]],
        "standouts": {
            "codes": picked,
            "excess": excess_share(docs, picked) if picked else None,
            "n_by_set": {c: set_counts(docs, c) for c in picked},
        },
        "separation": separation(docs, mask),
        "separation_tried": _separation_counts(separation(docs, mask, top=None)),
    }


def print_summary(summary: dict) -> None:
    for g, r in summary["rates"].items():
        print(
            f"{g:9s} n={r['n']:3d} words {r['words_min']}-{r['words_max']} "
            f"median score {r['median_score']:.3f} rms_z {r['median_rms_z']:.2f} "
            f"monitor+ {r['monitor_plus']:.0%} conversation+ {r['conversation_plus']:.0%}"
        )
    print("\ntier  share (mean |z|) per group")
    tiers = sorted({int(t) for g in summary["tiers"].values() for t in g["tiers"]})
    for t in tiers:
        cells = []
        for g in GROUPS:
            s = summary["tiers"].get(g, {}).get("tiers", {}).get(str(t))
            cells.append(f"{s['share']:6.1%} ({s['mean_abs_z']:.2f})" if s else "-")
        print(f"{t:>4}  " + "  ".join(f"{c:>15}" for c in cells))
    print(
        "not measurable here: "
        + ", ".join(f"{g} {v['not_measurable_share']:.1%}" for g, v in summary["tiers"].items())
    )

    def line(e):
        parts = [f"{e['code']:36s}"]
        for g in GROUPS:
            v = e.get(g)
            parts.append(
                f"{v['share']:5.1%} z{v['mean_z']:+.2f} >2sd {v['beyond_2sd']:3.0%}" if v else "-"
            )
        return "  ".join(parts)

    print("\nlargest shared pull (imitation + slice share)")
    for e in summary["top_shared"]:
        print(line(e) + f"  same side {e['same_side'][0]}/{e['same_side'][1]}")
    print("\nimitation only")
    for e in summary["imitation_only"]:
        print(line(e))
    print("\nslice only")
    for e in summary["slice_only"]:
        print(line(e))
    st = summary["standouts"]
    print("\nshort-text standouts:", ", ".join(st["codes"]))
    if st["excess"]:
        for g, v in st["excess"].items():
            print(
                f"  {g}: {v['share']:.1%} of distance, "
                f"{v['share_of_extra']:.0%} of the extra over full length"
            )
    print("\nseparation, excerpt z above imitation z (AUROC; post hoc)")
    for r in summary["separation"]:
        cw = "-" if r["cross_work"] is None else f"{r['cross_work']:.2f}"
        pl = "-" if r["plain"] is None else f"{r['plain']:.2f}"
        print(
            f"  {r['code']:36s} all {r['all']:.2f}  cross-work {cw}  plain {pl}  "
            f"(n {r['n_imitation']}/{r['n_slice']})"
        )


def write_report(report: dict, path: Path) -> None:
    """meta and summary indented, one document per line."""
    head = {k: v for k, v in report.items() if k != "docs"}
    body = ",\n".join("  " + json.dumps(d, sort_keys=True) for d in report["docs"])
    text = json.dumps(head, indent=1, sort_keys=True)
    text = text[: text.rindex("}")].rstrip() + ',\n "docs": [\n' + body + "\n ]\n}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="score the three groups and write the report")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--workers", type=int, default=None)
    s = sub.add_parser("summarize", help="recompute and print the summary of a report")
    s.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "collect":
        from validation.adversarial.report import default_workers

        report = collect(args.workers or default_workers())
        report["summary"] = summarize(report["docs"])
        write_report(report, args.out)
        print(json.dumps(report["meta"], indent=2, sort_keys=True))
        print_summary(report["summary"])
        return 1 if report["meta"]["unmatched"] else 0

    report = json.loads(args.report.read_text())
    summary = summarize(report["docs"])
    print_summary(summary)
    if summary != report.get("summary"):
        print("error: the stored summary differs from the recomputed one", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from validation.benchmark.reproducibility import lock_environment

    lock_environment()
    sys.exit(main())
