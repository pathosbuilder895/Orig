"""Both columns' verdicts for the rule D adversarial study (design section 5).

Rows from either scorer (the existing scorer's `report._row` rows, or rule D's
`rule_d_score.score_cell` rows) become three-valued gate verdicts through the
battery's own reducers (`validation/adversarial/report.py`) and gate evaluators
(`validation/calibration_gate.py`), so both columns are judged the same way.

Rows are filtered by corpus, kind and (rule D only) reading before every
reducer. Rule D's public-author counting gates read the `classmate_essay`
reading only; its Riddell-Juola G-A1 and G-A4 are evaluated per reading and
combined by `both_readings` (fail if either fails, pass only if both pass).
The existing scorer does not read the class, so its rows carry no reading and
its keys carry no reading suffix.

The one sanctioned mirror is `ga5_rule_d`: G-A5's legs and guards without the
baseline-spread guard, which tests the existing scorer's own mechanism.

Author-level intervals (`victim_bootstrap`) are attached to each counting
result's `detail["victim_bootstrap"]`; they never decide a verdict.

Each key is evaluated on its own: one that raises becomes a `machinery_error`
result (verdict `uninformative`, the exception in `detail["machinery_error"]`)
and the other keys are still computed, as `adversarial_results_from_rows`
does for its legs.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from validation.adversarial import report
from validation.adversarial.rule_d_classes import READINGS
from validation.calibration_gate import (
    _GA_AUC_BAR,
    _GA_CATCH_BAR,
    _GA_CATCH_CRITERION,
    _GA_NS,
    _GA_SIGMA_DROP_BAR,
    GateResult,
    _evaluate_ga_catch,
    _ga_auc_leg,
    _ga_auroc,
    _ga_flagged,
    _ga_rate_leg,
    _ga_result,
    evaluate_g_a1_cold_start_fpr,
    evaluate_g_a2_imitation,
    evaluate_g_a3_paraphrase,
    evaluate_g_a4_peer_imitation,
    evaluate_g_a5_sigma_inflation,
)

COUNTING = (
    "G-A1 public_authors",
    "G-A1 riddell_juola",
    "G-A2 length-matched",
    "G-A3",
    "G-A4 riddell_juola",
    "G-A5",
)
COLUMNS = ("rule_d", "existing")
HEADLINE_READING = "classmate_essay"  # R6: public-author counting gates
BOTH_READINGS = ("classmate_essay", "outside_writer")  # RJ G-A1 and G-A4 (section 5)
SELF_READING = "outside_writer"  # rj_self_* cells carry this reading only
FLOOR_READING = "floor"
CUT_SUFFIX = "_cut2500"
GA3_KINDS = ("llm_paraphrase", "llm_roundtrip_de", "llm_roundtrip_ja")
SELF_KINDS = ("rj_self_obfuscation", "rj_self_imitation")
RJ_FAMILY = report.PEER_SWAP_FAMILIES["rj_clean"]
PA_FAMILY = report.PEER_SWAP_FAMILIES["clean"]
BOOTSTRAP_REPS = 2000

_GA5_RULE_D_CRITERION = (
    f"impostor flag rate against sigma-inflated baselines no more than "
    f"{_GA_SIGMA_DROP_BAR:.0%} below the clean-baseline flag rate AND impostor-vs-genuine "
    f"AUROC of D under the inflated baseline >= {_GA_AUC_BAR:.2f}, classmate's essay "
    "reading; the baseline-spread guard is not applied (rule D does not read sigma)"
)


# ── Row selection ──────────────────────────────────────────────────────────


def _pick(rows, kinds, *, corpus=None, reading=None) -> list[dict]:
    return [
        r
        for r in rows
        if r["kind"] in kinds
        and (corpus is None or r["corpus"] == corpus)
        and (reading is None or r.get("reading") == reading)
    ]


def as_clean(slice_rows: list[dict]) -> list[dict]:
    """`genuine_slice` rows relabelled `kind="clean"` (copies), so
    `report.ga1_inputs` reads their holdouts as genuine documents (the
    report-only "G-A1 genuine_slice", R17). G-A2 reads slices as
    `genuine_slice` rows, not through this (see `_catch`)."""
    out = []
    for r in slice_rows:
        if r["kind"] != "genuine_slice":
            raise ValueError(f"as_clean expects genuine_slice rows, got {r['kind']!r}")
        out.append({**r, "kind": "clean"})
    return out


def _strip_cut(rows: list[dict]) -> list[dict]:
    """Copies of the N=3 cut rows with the `_cut2500` suffix taken off `kind` (R7)."""
    return [
        {**r, "kind": r["kind"][: -len(CUT_SUFFIX)]} if r["kind"].endswith(CUT_SUFFIX) else dict(r)
        for r in rows
    ]


def pair_leaks(rows: list[dict]) -> list[dict]:
    """Shallow copies of `rows` in which every (victim, N) pair of a `clean` and a
    `sigma_inflation` row carries the sorted union of both rows'
    `impostor_in_baseline`, so `report.ga5_inputs` drops the same documents from
    both sides of the pair (R12). A no-op where clean rows never leak."""
    out = [dict(r) for r in rows]
    clean = {(r["victim_id"], r["n"]): r for r in out if r["kind"] == "clean"}
    inflated = {(r["victim_id"], r["n"]): r for r in out if r["kind"] == "sigma_inflation"}
    for key in clean.keys() & inflated.keys():
        union = sorted(
            set(clean[key].get("impostor_in_baseline") or [])
            | set(inflated[key].get("impostor_in_baseline") or [])
        )
        clean[key]["impostor_in_baseline"] = list(union)
        inflated[key]["impostor_in_baseline"] = list(union)
    return out


def _same_victims(comparator_rows, attack_rows) -> list[dict]:
    keys = {(r["victim_id"], r["n"]) for r in attack_rows}
    return [r for r in comparator_rows if (r["victim_id"], r["n"]) in keys]


# ── Inconclusive documents (rule D only) ───────────────────────────────────

_DROPPED = ("leaked", "refused")


def _check_inconclusive(row: dict) -> None:
    """A rule D row's `n_inconclusive` must equal the inconclusive entries in its obs lists."""
    seen = sum(
        o.get("status") == "inconclusive"
        for field in ("holdout_obs", "impostor_obs")
        for o in row.get(field) or []
    )
    if row.get("n_inconclusive", seen) != seen:
        raise ValueError(
            f"row {(row['corpus'], row['kind'], row['n'], row['victim_id'])}: "
            f"n_inconclusive={row['n_inconclusive']} but its obs lists hold {seen}"
        )


def _inconclusive_counts(sides) -> dict[str, tuple[int, int]]:
    """(inconclusive, total) per "<side> N=<n>" population, R14: total counts the
    documents that were neither leaked nor refused. `sides` holds
    (label, rows, obs field) triples."""
    counts: dict[str, tuple[int, int]] = {}
    for label, rows, field in sides:
        for r in rows:
            kept = [o for o in r.get(field) or [] if o.get("status") not in _DROPPED]
            name = f"{label} N={r['n']}"
            inc, total = counts.get(name, (0, 0))
            counts[name] = (
                inc + sum(o.get("status") == "inconclusive" for o in kept),
                total + len(kept),
            )
    return dict(sorted(counts.items()))


def downgrade_if_mostly_inconclusive(
    result: GateResult, counts: dict[str, tuple[int, int]]
) -> GateResult:
    """Design section 2 (ruling R28): a result fed by any population more than half
    inconclusive is `uninformative`, whatever it would have read. A would-be `pass`
    or `fail` is kept in `detail["verdict_before_inconclusive_downgrade"]`; the
    populations are named in `detail["uninformative_reasons"]`. An `uninformative`
    result stays so (the reasons are added). The counts go to
    `detail["inconclusive_counts"]` whatever the verdict."""
    detail = dict(result.detail)
    detail["inconclusive_counts"] = {name: [inc, total] for name, (inc, total) in counts.items()}
    mostly = [
        f"{name}: {inc} of {total} documents inconclusive (more than half)"
        for name, (inc, total) in counts.items()
        if total and 2 * inc > total
    ]
    if not mostly:
        return replace(result, detail=detail)
    detail["uninformative_reasons"] = list(detail.get("uninformative_reasons") or []) + mostly
    detail["informativeness_caveats"] = list(detail.get("informativeness_caveats") or []) + mostly
    if result.verdict == "uninformative":
        return replace(result, detail=detail)
    detail["verdict_before_inconclusive_downgrade"] = result.verdict
    return replace(
        result,
        passed=False,
        verdict="uninformative",
        current_value=f"{result.current_value} (UNINFORMATIVE: {'; '.join(mostly)})",
        detail=detail,
    )


def machinery_error(name: str, exc: BaseException) -> GateResult:
    """A key whose verdict code raised: `uninformative`, never a pass or a fail,
    with the exception kept in `detail["machinery_error"]`."""
    text = f"{type(exc).__name__}: {exc}"
    return GateResult(
        name=name,
        passed=False,
        verdict="uninformative",
        criterion="not evaluated: the verdict code raised",
        current_value=f"ERROR (machinery): {text}",
        detail={
            "machinery_error": text,
            "uninformative_reasons": [f"machinery error: {text}"],
        },
    )


# ── Combining readings ─────────────────────────────────────────────────────


def both_readings(name: str, by_reading: dict[str, GateResult]) -> GateResult:
    """R5: `fail` if any reading fails, `pass` only if every reading passes,
    otherwise `uninformative`. Each reading's own result keeps its legs."""
    verdict_of = {reading: res.verdict for reading, res in by_reading.items()}
    if "fail" in verdict_of.values():
        verdict = "fail"
    elif verdict_of and all(v == "pass" for v in verdict_of.values()):
        verdict = "pass"
    else:
        verdict = "uninformative"
    reasons = [f"{reading} reads {v}" for reading, v in verdict_of.items() if v != "pass"]
    criterion = next(iter(by_reading.values())).criterion if by_reading else ""
    return GateResult(
        name=name,
        passed=verdict == "pass",
        verdict=verdict,
        criterion=f"{criterion}; under EACH reading ({', '.join(by_reading)}): fails when "
        "any reading fails, passes only when every reading passes",
        current_value="; ".join(f"{reading}: {v}" for reading, v in verdict_of.items()),
        detail={
            "readings": {
                reading: {"verdict": res.verdict, "current_value": res.current_value}
                for reading, res in by_reading.items()
            },
            "uninformative_reasons": reasons if verdict == "uninformative" else [],
            "victim_bootstrap": {
                reading: res.detail.get("victim_bootstrap") for reading, res in by_reading.items()
            },
        },
    )


# ── G-A5 without the sigma guard ───────────────────────────────────────────


def ga5_rule_d(
    cells: list[dict] | None,
    *,
    required_ns: tuple[int, ...] = _GA_NS,
    informational: dict | None = None,
) -> GateResult:
    """Mirror of `evaluate_g_a5_sigma_inflation` (same legs, same bars) keeping its
    "no inflated baseline scored", "clean catch at or below 10%", "pairs refused"
    and "missing N" reasons, but NOT its two baseline-spread reasons (design
    section 5, R13). The spreads go to `detail["sigma"]` for context. A test pins
    the difference against the gate's own evaluator."""
    legs: list[dict] = []
    reasons: list[str] = []
    sigma: dict[int, dict] = {}
    for cell in cells or []:
        n = cell["n"]
        clean_n, inflated_n = cell.get("clean_n", 0), cell.get("inflated_n", 0)
        if clean_n > 0 and inflated_n > 0:
            clean_rate = cell["clean_caught"] / clean_n
            legs.append(
                _ga_rate_leg(
                    f"N={n} inflated catch vs clean {clean_rate:.1%}",
                    cell["inflated_caught"],
                    inflated_n,
                    max(0.0, clean_rate - _GA_SIGMA_DROP_BAR),
                    upper=False,
                )
            )
            if clean_rate <= _GA_SIGMA_DROP_BAR:
                reasons.append(
                    f"N={n}: clean catch {clean_rate:.1%} leaves no room to observe a "
                    f"{_GA_SIGMA_DROP_BAR:.0%} drop"
                )
        else:
            legs.append({"label": f"N={n} inflated catch vs clean", "state": None})
        legs.append(
            _ga_auc_leg(
                f"N={n} inflated AUROC",
                cell.get("inflated_impostor_scores") or [],
                cell.get("inflated_genuine_scores") or [],
            )
        )
        sigma[n] = {
            "clean": cell.get("clean_mean_sigma"),
            "inflated": cell.get("inflated_mean_sigma"),
        }
        if not cell.get("n_pairs", 0):
            reasons.append(
                f"N={n}: no inflated baseline was scored"
                + (
                    f" (the drift gate held the injection for {cell['n_held']} victim(s))"
                    if cell.get("n_held")
                    else ""
                )
            )
        if cell.get("n_refused"):
            reasons.append(f"N={n}: {cell['n_refused']} pair(s) refused scoring and were dropped")
    present = {cell["n"] for cell in cells or []}
    missing_ns = [n for n in required_ns if n not in present]
    if missing_ns:
        reasons.append(f"not measured at N={', '.join(str(n) for n in missing_ns)}")
    return _ga_result(
        "G-A5",
        _GA5_RULE_D_CRITERION,
        legs,
        reasons=reasons,
        informational=informational,
        extra_detail={
            "cells": cells or [],
            "sigma_drop_bar": _GA_SIGMA_DROP_BAR,
            "sigma": sigma,
        },
    )


# ── Victim bootstrap ───────────────────────────────────────────────────────


def victim_bootstrap(
    pop_rows: list[dict], stat, *, reps: int = BOOTSTRAP_REPS, seed: int = report.HARNESS_SEED
) -> list[float]:
    """95% interval of `stat(rows)` resampling victims with replacement: each rep
    draws as many victims as there are, takes every row of each drawn victim, and
    gives each draw its own victim id ("<id>#<draw>") so the battery's reducers,
    which pair rows by victim, keep repeated draws apart. Reps where `stat` returns
    None are skipped; [] when no rep gives a value. Reported, never deciding."""
    groups: dict[str, list[dict]] = {}
    for r in pop_rows:
        groups.setdefault(r["victim_id"], []).append(r)
    victims = sorted(groups)
    if not victims:
        return []
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(reps):
        picks = rng.integers(0, len(victims), size=len(victims))
        sample = [
            {**r, "victim_id": f"{victims[i]}#{k}"}
            for k, i in enumerate(picks)
            for r in groups[victims[i]]
        ]
        value = stat(sample)
        if value is not None:
            values.append(value)
    if not values:
        return []
    lo, hi = np.percentile(values, [2.5, 97.5])
    return [float(lo), float(hi)]


def _rate(actions) -> float | None:
    return _ga_flagged(actions) / len(actions) if actions else None


def _holdout_rate(rows) -> float | None:
    return _rate([a for r in rows for a in r["holdout_actions"]])


def _pop_stat(reduce, name, metric, genuine_key="genuine_scores"):
    def stat(rows):
        pop = next((p for p in reduce(rows) if p["name"] == name), None)
        if pop is None:
            return None
        if metric == "rate":
            return _rate(pop["attack_actions"])
        return _ga_auroc(pop["attack_scores"], pop.get(genuine_key) or [])

    return stat


def _ga5_stat(n, metric):
    def stat(rows):
        cell = next((c for c in report.ga5_inputs(rows)["cells"] if c["n"] == n), None)
        if cell is None:
            return None
        clean = cell["clean_caught"] / cell["clean_n"] if cell["clean_n"] else None
        inflated = cell["inflated_caught"] / cell["inflated_n"] if cell["inflated_n"] else None
        if metric == "rate":
            return inflated
        if metric == "drop":
            return None if clean is None or inflated is None else clean - inflated
        return _ga_auroc(cell["inflated_impostor_scores"], cell["inflated_genuine_scores"])

    return stat


# ── Per-gate builders: (result, inconclusive sides) ────────────────────────


def _ga1(rows, *, reps, seed, required_ns=_GA_NS):
    inputs = report.ga1_inputs(rows)
    result = evaluate_g_a1_cold_start_fpr(
        inputs["holdout_actions_by_n"],
        required_ns=required_ns,
        refused_by_n=inputs["refused_by_n"],
    )
    if reps:
        result.detail["victim_bootstrap"] = {
            f"FPR@N={n}": {
                "rate": victim_bootstrap(
                    [r for r in rows if r["n"] == n], _holdout_rate, reps=reps, seed=seed
                )
            }
            for n in required_ns
        }
    return result, [("genuine", rows, "holdout_obs")]


def _pop_bootstraps(
    pops,
    pool,
    reduce,
    *,
    reps,
    seed,
    attack_kind=None,
    comparator_kind="clean",
    genuine_key="genuine_scores",
):
    out = {}
    for pop in pops:
        at_n = [r for r in pool if r["n"] == pop["n"]]
        if attack_kind is not None:
            attack = [r for r in at_n if r["kind"] == attack_kind]
            at_n = attack + _same_victims([r for r in at_n if r["kind"] == comparator_kind], attack)
        out[pop["name"]] = {
            metric: victim_bootstrap(
                at_n, _pop_stat(reduce, pop["name"], metric, genuine_key), reps=reps, seed=seed
            )
            for metric in ("rate", "auroc")
        }
    return out


def _catch(
    evaluate,
    attack_rows,
    comparator_rows,
    kinds,
    *,
    reps,
    seed,
    context_rows=(),
    comparator_kind="clean",
    genuine_key="genuine_scores",
):
    """G-A2/G-A3-style: `report.attack_populations` over attack rows and the
    genuine rows their separation leg reads: `clean` public-author cells (the
    default), or G-A2's `genuine_slice` rows, which `attack_populations` turns
    into `length_matched_genuine_*` (pass `comparator_kind="genuine_slice"`,
    `genuine_key="length_matched_genuine_scores"`).

    `context_rows` (public-author clean rows) enter the populations only: they
    give each population its coverage denominator and its full-length record.
    Slices exist only for victims with an imitation, so without them the
    length-matched comparison would read full coverage over a partly
    generated cache (R16). The bootstrap and the inconclusive sides use the
    attack rows and `comparator_rows` alone."""
    pool = comparator_rows + attack_rows
    pops = report.attack_populations(list(context_rows) + pool, kinds)
    result = evaluate(
        pops,
        absent_reason=f"no {', '.join(kinds)} cell was scored",
        required=tuple(kinds),
    )
    if reps:
        result.detail["victim_bootstrap"] = {}
        for kind in kinds:
            kind_pops = [p for p in pops if p["family"] == kind]
            result.detail["victim_bootstrap"].update(
                _pop_bootstraps(
                    kind_pops,
                    pool,
                    lambda rs, k=kind: report.attack_populations(rs, (k,)),
                    reps=reps,
                    seed=seed,
                    attack_kind=kind,
                    comparator_kind=comparator_kind,
                    genuine_key=genuine_key,
                )
            )
    sides = [(f"{k} attack", _pick(attack_rows, (k,)), "impostor_obs") for k in kinds]
    sides.append(("genuine", _same_victims(comparator_rows, attack_rows), "holdout_obs"))
    return result, sides


def _ga2_full_length(populations, *, absent_reason, required) -> GateResult:
    """G-A2 as the gate read it when the study was opened (2026-11-28): the
    separation leg against the victims' FULL-LENGTH genuine holdouts
    (`genuine_scores`), through the gate's own shared body. The gate itself
    now reads only the length-matched side (2026-11-20 change, gap register
    T-71), so "G-A2 uncut" calls this instead, to keep meaning what it meant
    then: a report-only continuity reading, length-confounded, never counted."""
    return _evaluate_ga_catch(
        "G-A2",
        _GA_CATCH_CRITERION.format(
            what="LLM imitations of the student's own baselines",
            catch=_GA_CATCH_BAR,
            auc=_GA_AUC_BAR,
        ),
        populations,
        absent_reason,
        required,
        _GA_NS,
        None,
    )


def _peer(rows, family, *, reps, seed):
    pops = [p for p in report.peer_swap_populations(rows) if p["family"] == family]
    result = evaluate_g_a4_peer_imitation(
        pops, absent_reason=f"no {family} cell was scored", required=(family,)
    )
    if reps:
        result.detail["victim_bootstrap"] = _pop_bootstraps(
            pops, rows, report.peer_swap_populations, reps=reps, seed=seed
        )
    return result, [("peer swap attack", rows, "impostor_obs"), ("genuine", rows, "holdout_obs")]


def _self_attack_populations(rows, kind) -> list[dict]:
    """R8: one population per N of a rj_self_* kind, compared with the same
    victims' rj_clean holdout scores at that N."""
    clean = {(r["victim_id"], r["n"]): r for r in report._rows(rows, "rj_clean")}
    pops = []
    for n, kind_rows in report._by_n(report._rows(rows, kind)).items():
        victims = sorted({r["victim_id"] for r in kind_rows})
        genuine = [s for v in victims for s in (clean.get((v, n)) or {}).get("holdout_scores", [])]
        pops.append(report._population(kind, kind, n, kind_rows, genuine))
    return pops


def _self_attack(kind, self_rows, rj_clean_rows):
    comparator = _same_victims(rj_clean_rows, self_rows)
    result = evaluate_g_a3_paraphrase(
        _self_attack_populations(self_rows + comparator, kind),
        absent_reason=f"no {kind} cell was scored",
        required=(kind,),
    )
    sides = [(f"{kind} attack", self_rows, "impostor_obs"), ("genuine", comparator, "holdout_obs")]
    return result, sides


def _ga5(rows, evaluate, *, reps, seed, required_ns=_GA_NS):
    paired = pair_leaks(rows)
    cells = report.ga5_inputs(paired)["cells"]
    result = evaluate(cells, required_ns=required_ns)
    if reps:
        result.detail["victim_bootstrap"] = {
            f"N={cell['n']}": {
                metric: victim_bootstrap(
                    [r for r in paired if r["n"] == cell["n"]],
                    _ga5_stat(cell["n"], metric),
                    reps=reps,
                    seed=seed,
                )
                for metric in ("rate", "drop", "auroc")
            }
            for cell in cells
        }
    clean, inflated = _pick(paired, ("clean",)), _pick(paired, ("sigma_inflation",))
    sides = [
        ("clean attack", clean, "impostor_obs"),
        ("sigma_inflation attack", inflated, "impostor_obs"),
        ("sigma_inflation genuine", inflated, "holdout_obs"),
    ]
    return result, sides


# ── Both columns ───────────────────────────────────────────────────────────


def _check_column(column, groups) -> None:
    if column not in COLUMNS:
        raise ValueError(f"column must be one of {COLUMNS}, got {column!r}")
    for r in (r for rows in groups for r in rows):
        if column == "rule_d":
            if r.get("reading") not in READINGS:
                raise ValueError(f"rule D row without a known reading: {r.get('reading')!r}")
            _check_inconclusive(r)
        elif "reading" in r:
            raise ValueError("an existing-scorer row carries a reading: wrong column?")


def verdicts(
    rows: list[dict],
    slice_rows: list[dict],
    cut_rows: list[dict],
    *,
    column: str,
    bootstrap_reps: int = BOOTSTRAP_REPS,
    seed: int = report.HARNESS_SEED,
) -> dict[str, GateResult]:
    """Every counting and report-only verdict for one column ("rule_d" or
    "existing"), keyed by name; each result's `name` is its key.

    Counting: `COUNTING`. Rule D adds the per-reading Riddell-Juola results
    ("G-A1 riddell_juola classmate_essay", "... outside_writer", the same for
    G-A4), which the unsuffixed keys combine (`both_readings`). Report-only:
    "G-A2 uncut", "G-A4 public_authors" (rule D: one per reading),
    "mechanical_obfuscation", "rj_self_obfuscation", "rj_self_imitation",
    "N3 cut 2500 G-A1", "N3 cut 2500 G-A5", and for rule D only "floor G-A1"
    and "floor G-A4" (the existing scorer has no class, so its floor row would
    repeat "G-A1 riddell_juola"). Rule D results go through
    `downgrade_if_mostly_inconclusive`. Counting results carry
    `detail["victim_bootstrap"]`."""
    _check_column(column, (rows, slice_rows, cut_rows))
    rule_d = column == "rule_d"
    reps = bootstrap_reps

    def rd(reading):
        return reading if rule_d else None

    out: dict[str, GateResult] = {}

    def put(key, build):
        """`build()` returns (result, inconclusive sides); anything it, the renaming or
        the downgrade raises makes this key a machinery error and leaves the others."""
        try:
            result, sides = build()
            result = replace(result, name=key)
            result.detail["column"] = column
            if rule_d:
                result = downgrade_if_mostly_inconclusive(result, _inconclusive_counts(sides))
        except Exception as exc:  # noqa: BLE001 (one key's error must not lose the rest)
            result = machinery_error(key, exc)
            result.detail["column"] = column
        out[key] = result

    head = rd(HEADLINE_READING)
    pa_clean = _pick(rows, ("clean",), corpus="public_authors", reading=head)

    # G-A1
    put("G-A1 public_authors", lambda: _ga1(pa_clean, reps=reps, seed=seed))
    rj_readings = BOTH_READINGS if rule_d else (None,)
    for gate, build in (
        ("G-A1 riddell_juola", lambda rs: _ga1(rs, reps=reps, seed=seed)),
        ("G-A4 riddell_juola", lambda rs: _peer(rs, RJ_FAMILY, reps=reps, seed=seed)),
    ):
        for reading in rj_readings:
            rj_rows = _pick(rows, ("rj_clean",), corpus="riddell_juola", reading=reading)
            put(
                gate if reading is None else f"{gate} {reading}",
                lambda build=build, rj_rows=rj_rows: build(rj_rows),
            )
        if rule_d:
            try:
                out[gate] = both_readings(gate, {r: out[f"{gate} {r}"] for r in BOTH_READINGS})
            except Exception as exc:  # noqa: BLE001
                out[gate] = machinery_error(gate, exc)
            out[gate].detail["column"] = column

    # G-A2: the length-matched comparison counts, the uncut one is for continuity.
    # The gate reads the slices as `length_matched_genuine_scores`, which
    # `attack_populations` builds from `genuine_slice` rows; pa_clean gives the
    # coverage denominator G-A2 uncut uses (R16).
    imitation = _pick(rows, ("llm_imitation",), corpus="llm_attacks", reading=head)
    put(
        "G-A2 length-matched",
        lambda: _catch(
            evaluate_g_a2_imitation,
            imitation,
            _pick(slice_rows, ("genuine_slice",), reading=head),
            ("llm_imitation",),
            reps=reps,
            seed=seed,
            context_rows=pa_clean,
            comparator_kind="genuine_slice",
            genuine_key="length_matched_genuine_scores",
        ),
    )
    put(
        "G-A2 uncut",
        lambda: _catch(
            _ga2_full_length, imitation, pa_clean, ("llm_imitation",), reps=0, seed=seed
        ),
    )

    # G-A3
    laundered = _pick(rows, GA3_KINDS, corpus="llm_attacks", reading=head)
    put(
        "G-A3",
        lambda: _catch(
            evaluate_g_a3_paraphrase, laundered, pa_clean, GA3_KINDS, reps=reps, seed=seed
        ),
    )

    # G-A4 public authors (report-only, cross-era peers)
    for reading in BOTH_READINGS if rule_d else (None,):
        pa = _pick(rows, ("clean",), corpus="public_authors", reading=reading)
        key = "G-A4 public_authors" if reading is None else f"G-A4 public_authors {reading}"
        put(key, lambda pa=pa: _peer(pa, PA_FAMILY, reps=0, seed=seed))

    # G-A5
    pairs = _pick(rows, ("clean", "sigma_inflation"), corpus="public_authors", reading=head)
    evaluate_ga5 = ga5_rule_d if rule_d else evaluate_g_a5_sigma_inflation
    put("G-A5", lambda: _ga5(pairs, evaluate_ga5, reps=reps, seed=seed))

    # Report-only attacks
    mechanical = _pick(rows, ("mechanical_obfuscation",), corpus="public_authors", reading=head)
    put(
        "mechanical_obfuscation",
        lambda: _catch(
            evaluate_g_a3_paraphrase,
            mechanical,
            pa_clean,
            ("mechanical_obfuscation",),
            reps=0,
            seed=seed,
        ),
    )
    self_reading = rd(SELF_READING)
    rj_self_clean = _pick(rows, ("rj_clean",), corpus="riddell_juola", reading=self_reading)
    for kind in SELF_KINDS:
        self_rows = _pick(rows, (kind,), corpus="riddell_juola", reading=self_reading)
        put(kind, lambda k=kind, rs=self_rows: _self_attack(k, rs, rj_self_clean))

    # The smallest class rule D accepts (rule D only).
    if rule_d:
        floor = _pick(rows, ("rj_clean",), corpus="riddell_juola", reading=FLOOR_READING)
        put("floor G-A1", lambda: _ga1(floor, reps=0, seed=seed))
        put("floor G-A4", lambda: _peer(floor, RJ_FAMILY, reps=0, seed=seed))

    # N=3 with every public-author document cut to its first 2,500 words (R7).
    cut = _strip_cut(cut_rows)
    put(
        "N3 cut 2500 G-A1",
        lambda: _ga1(_pick(cut, ("clean",), reading=head), reps=0, seed=seed, required_ns=(3,)),
    )
    put(
        "N3 cut 2500 G-A5",
        lambda: _ga5(
            _pick(cut, ("clean", "sigma_inflation"), reading=head),
            evaluate_ga5,
            reps=0,
            seed=seed,
            required_ns=(3,),
        ),
    )
    return out
