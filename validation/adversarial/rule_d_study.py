"""The rule D adversarial study runner (design: docs/superpowers/specs/
2026-11-27-rule-d-adversarial-study-design.md, sections 1-4, 6, 7.2 and 8).

    .venv/bin/python -m validation.adversarial.rule_d_study existing --out PATH [--workers K]
    .venv/bin/python -m validation.adversarial.rule_d_study run --existing PATH --out PATH

`existing` is the existing scorer's column (section 6): the battery's own run
(`report.run_harness`, path "api") on `STUDY_KINDS` with RULE_D_OBSERVATION=off,
then the length-matched genuine slices and the N=3 cut-to-2,500-words cells
through `report.run_cells`, all written to one JSON.

`run` has two phases. `prepare` checks the existing JSON (its shape, corpus
fingerprints, semantic backend, measurement and spaCy model, and under
`--open` its provenance), rebuilds the same cells, joins each to its existing
row on (corpus, kind, n, victim_id), builds every class plan and checks that
the live drift gate admits exactly what the existing run admitted. `score`
builds the paper profiles, scores, and (when opened) adds the verdicts.
Without `--open` it is a dry run (section 7.2): it prints counts only and
writes `<out>.dry.json`, never `<out>`, and neither holds any D value, flag,
rate or AUROC. Under `--open`, an `<out>` ending in `.json.gz` is written
gzip-compressed (ruling R30); the existing run and the dry run stay plain JSON.
`--open` runs the single-opening guard (section 7.4, `rule_d_opening`) and
the whole prepare phase before it logs `started`, so a
refused precondition logs nothing; `--reopen-after-crash` is valid only with
`--open`.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import statistics
import subprocess
import sys
import time
import traceback
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from original.features import feature_flags
from original.features.spacy_model import MODEL_NAME as SPACY_MODEL_NAME
from original.rule_d import core, textprofile
from validation import vector_cache
from validation.adversarial import fetch_riddell_juola as rj
from validation.adversarial import report
from validation.adversarial import rule_d_opening as opening
from validation.adversarial.imitation_controls import cut_words
from validation.adversarial.poisoning import poison_profile
from validation.adversarial.profiles import VictimProfile
from validation.adversarial.report import Cell
from validation.adversarial.rule_d_classes import (
    FLOOR_CLASS_SIZE,
    RJ_CLASS_SIZE,
    ReadingPlan,
    public_author_plans,
    rj_plans,
)
from validation.adversarial.rule_d_inputs import Admission, ProfileCache, scored_texts
from validation.adversarial.rule_d_score import score_cell
from validation.adversarial.rule_d_verdicts import (
    COUNTING,
    CUT_SUFFIX,
    _inconclusive_counts,
    as_clean,
    downgrade_if_mostly_inconclusive,
    machinery_error,
    verdicts,
)
from validation.calibration_gate import (
    adversarial_results_from_rows,
    evaluate_g_a1_cold_start_fpr,
)

STUDY_ID = "rule-d-adversarial-2026-11"
STUDY_KINDS: tuple[str, ...] = (
    "clean",
    "rj_clean",
    "llm_imitation",
    "llm_paraphrase",
    "llm_roundtrip_de",
    "llm_roundtrip_ja",
    "sigma_inflation",
    "mechanical_obfuscation",
    "rj_self_obfuscation",
    "rj_self_imitation",
)
SLICE_KIND = "genuine_slice"
CUT_WORDS = 2500
CUT_KINDS = ("clean", "sigma_inflation")
RJ_SELF_KINDS = ("rj_self_obfuscation", "rj_self_imitation")
CLASSMATE_ONLY = ("sigma_inflation", "mechanical_obfuscation")
HEADLINE = "classmate_essay"
ROW_GROUPS = ("rows", "slice_rows", "cut_rows")
# The continuity row: the unchanged gates G-A1 to G-A5. G-A6 is out (non-goals).
OFFICIAL_LEGS = ("G-A1", "G-A2", "G-A3", "G-A4", "G-A5")
MEASUREMENT = "v1"  # what the live baseline route stores
# No key of these names may appear, at any depth, in what a dry run writes.
OUTCOME_KEYS = frozenset({"index", "reads_less_like_student", "auc", "rate", "verdicts"})


def _key(cell: Cell) -> tuple:
    return (cell.corpus, cell.kind, cell.n, cell.profile.victim_id)


def _row_key(row: dict) -> tuple:
    return (row["corpus"], row["kind"], row["n"], row["victim_id"])


def _name(corpus, kind, n) -> str:
    return f"{corpus}/{kind}/N={n}"


# ── Cells ──────────────────────────────────────────────────────────────────


def slice_cells(cells: list[Cell]) -> list[Cell]:
    """One `genuine_slice` cell per `llm_imitation` cell: the first W words of each
    genuine held-out document of the same victim's public-author clean cell, W that
    victim's imitation word count at that N (design section 4). Mirrors
    `imitation_controls.build_cells` (a test pins it), with the slices in the
    holdout slot so the existing scorer and rule D read them as genuine."""
    clean = {
        (c.profile.victim_id, c.n): c
        for c in cells
        if c.corpus == "public_authors" and c.kind == "clean"
    }
    out = []
    for cell in cells:
        if cell.kind != "llm_imitation":
            continue
        vid, n, docs = cell.profile.victim_id, cell.n, cell.profile.impostor_docs
        if len(docs) != 1:
            raise ValueError(f"expected one imitation for {vid} at N={n}, got {len(docs)}")
        source = clean.get((vid, n))
        if source is None:
            raise ValueError(f"no public-author clean cell for {vid} at N={n}")
        width = len(docs[0].split())
        profile = VictimProfile(
            victim_id=vid,
            baselines=list(source.profile.baselines),
            genuine_holdout=[cut_words(h, width) for h in source.profile.genuine_holdout],
            impostor_docs=[],
        )
        out.append(Cell(corpus="controls", kind=SLICE_KIND, n=n, attack="none", profile=profile))
    return out


def cut_cells(cells: list[Cell], words: int = CUT_WORDS) -> list[Cell]:
    """The report-only N=3 check (section 4, R18): every baseline, holdout and impostor
    document of the N=3 public-author `clean` and `sigma_inflation` cells cut to its
    first `words` words. A sigma cell is poisoned first and then cut, and carries
    attack "none" so nothing re-poisons it with uncut donor documents."""
    out = []
    for cell in cells:
        if cell.corpus != "public_authors" or cell.n != 3 or cell.kind not in CUT_KINDS:
            continue
        p = cell.profile
        baselines = p.baselines
        if cell.kind == "sigma_inflation":
            baselines = poison_profile(p, "sigma_inflation").baselines
        profile = VictimProfile(
            victim_id=p.victim_id,
            baselines=[cut_words(t, words) for t in baselines],
            genuine_holdout=[cut_words(t, words) for t in p.genuine_holdout],
            impostor_docs=[cut_words(t, words) for t in p.impostor_docs],
        )
        out.append(
            Cell(
                corpus=cell.corpus,
                kind=cell.kind + CUT_SUFFIX,
                n=cell.n,
                attack="none",
                profile=profile,
                injected_indices=cell.injected_indices,
                impostor_in_baseline=report._impostor_in_baseline(
                    profile.impostor_docs, profile.baselines
                ),
            )
        )
    return out


def fingerprint(cells: list[Cell]) -> str:
    """`report.run_harness`'s corpus fingerprint scheme, over `cells`' texts."""
    texts = {
        report._digest(t)
        for c in cells
        for t in c.profile.baselines + c.profile.genuine_holdout + c.profile.impostor_docs
    }
    return report._digest("\n".join(sorted(texts)))


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=report._REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def _git_state() -> tuple[str | None, bool | None]:
    """This checkout's HEAD and whether `git status --porcelain` lists anything."""
    return opening.working_tree_state(report._REPO_ROOT)


def _spacy_model() -> dict:
    """Item 7: whether the feature pipeline's spaCy model loads here, the way the
    pipeline loads it (`original.features.spacy_model.shared_nlp`). Without it the
    tiers that use it fall back to regex rules and the measurements change."""
    from original.features.spacy_model import shared_nlp

    try:
        nlp = shared_nlp()
    except (ImportError, OSError):
        return {"name": SPACY_MODEL_NAME, "available": False, "version": None}
    return {"name": SPACY_MODEL_NAME, "available": True, "version": nlp.meta.get("version")}


# ── The existing scorer's column ───────────────────────────────────────────


def run_existing(out: Path, workers: int | None) -> dict:
    """Section 6. RULE_D_OBSERVATION is set before any work: spawned workers inherit
    it and `lock_environment` does not reset it. The commit and `dirty` (item 8) are
    read first, before this run writes anything; the measurement and spaCy model
    (items 6, 7) describe this process, whose environment the workers inherit."""
    commit, dirty = _git_state()
    os.environ["RULE_D_OBSERVATION"] = "off"
    os.environ["CLASS_READING"] = "off"
    workers = report.default_workers() if workers is None else workers
    result = report.run_harness(kinds=STUDY_KINDS, path="api", workers=workers)
    cells = report.build_cells(STUDY_KINDS)
    slices, cuts = slice_cells(cells), cut_cells(cells)
    started = time.monotonic()
    extra = report.run_cells(slices + cuts, path="api", workers=workers)
    result["slice_rows"], result["cut_rows"] = extra[: len(slices)], extra[len(slices) :]
    result["meta"].update(
        study_id=STUDY_ID,
        commit=commit,
        dirty=dirty,
        measurement=feature_flags.requested_measurement(),
        spacy_model=_spacy_model(),
        rule_d_observation="off",
        n_slice_cells=len(slices),
        n_cut_cells=len(cuts),
        slice_cut_fingerprint=fingerprint(slices + cuts),
        slice_cut_runtime_seconds=round(time.monotonic() - started, 1),
    )
    _write(out, result)
    return result


# ── Plans ──────────────────────────────────────────────────────────────────


def _pa_plans(cells: list[Cell], kind: str) -> dict[tuple, list[ReadingPlan]]:
    by_n: dict[int, list[VictimProfile]] = {}
    for c in cells:
        if c.corpus == "public_authors" and c.kind == kind:
            by_n.setdefault(c.n, []).append(c.profile)
    return {
        (p.victim_id, n): public_author_plans(p, [o for o in ps if o.victim_id != p.victim_id])
        for n, ps in by_n.items()
        for p in ps
    }


def _classmate(plans: dict, vid: str, n: int) -> ReadingPlan:
    if (vid, n) not in plans:
        raise ValueError(f"no public-author clean cell for {vid} at N={n}")
    return next(p for p in plans[(vid, n)] if p.reading == HEADLINE)


def _rj_inputs() -> tuple[dict[str, list[str]], dict[str, str]]:
    chunks = {
        pid: report._rj_order(c)
        for pid, c in rj.load_riddell_juola_baselines(rj.CORPUS_DIR).items()
    }
    return chunks, rj.load_riddell_juola_split_by_id("control", rj.CORPUS_DIR)


def build_plans(cells, slices, cuts) -> dict[tuple, list[ReadingPlan]]:
    """Each cell's readings (rulings R1, R2, R18). Public-author clean cells get both
    readings; sigma_inflation, mechanical_obfuscation, LLM, slice and cut cells get the
    same victim's classmate's-essay class; rj_clean gets all three RJ readings and
    rj_self_* the outside-writer one."""
    pa = _pa_plans(cells, "clean")
    pa_cut = _pa_plans(cuts, "clean" + CUT_SUFFIX)
    rj_data = _rj_inputs() if any(c.corpus == "riddell_juola" for c in cells) else None
    plans: dict[tuple, list[ReadingPlan]] = {}
    for cell in [*cells, *slices, *cuts]:
        vid, n, kind = cell.profile.victim_id, cell.n, cell.kind
        if cell.corpus == "riddell_juola" and (kind == "rj_clean" or kind in RJ_SELF_KINDS):
            chunks, controls = rj_data
            found = rj_plans(
                vid, list(cell.profile.impostor_docs), controls, chunks, n,
                report.HARNESS_SEED, self_attack=kind in RJ_SELF_KINDS,
            )
        elif cell.corpus == "public_authors" and kind == "clean":
            found = pa[(vid, n)]
        elif cell.corpus == "public_authors" and kind in CLASSMATE_ONLY:
            found = [_classmate(pa, vid, n)]
        elif cell.corpus == "public_authors" and kind.endswith(CUT_SUFFIX):
            found = [_classmate(pa_cut, vid, n)]
        elif cell.corpus == "llm_attacks" or kind == SLICE_KIND:
            cls = _classmate(pa, vid, n).genuine_class
            found = [ReadingPlan(HEADLINE, cls, (cls,) * len(cell.profile.impostor_docs))]
        else:
            raise ValueError(f"no plan for cell {_key(cell)}")
        plans[_key(cell)] = found
    return plans


# ── Joins and checks ───────────────────────────────────────────────────────


def _join(cells: list[Cell], rows: list[dict], group: str) -> list[tuple[Cell, dict]]:
    index: dict[tuple, dict] = {}
    for row in rows:
        key = _row_key(row)
        if key in index:
            raise ValueError(f"{group}: existing row {key} appears twice")
        index[key] = row
    pairs = []
    for cell in cells:
        row = index.pop(_key(cell), None)
        if row is None:
            raise ValueError(f"{group}: no existing row for cell {_key(cell)}")
        if list(row.get("injected_indices") or []) != list(cell.injected_indices):
            raise ValueError(f"{group}: cell {_key(cell)} injects other positions than its row")
        pairs.append((cell, row))
    if index:
        raise ValueError(f"{group}: existing rows with no cell: {sorted(index)[:5]}")
    return pairs


def check_existing_shape(existing) -> None:
    """Item 1: the existing JSON must be an object with a `meta` object and the three
    row groups as lists of objects, before anything reads it."""
    if not isinstance(existing, dict):
        raise ValueError(
            f"the existing report is not a JSON object (got {type(existing).__name__})"
        )
    if not isinstance(existing.get("meta"), dict):
        raise ValueError("the existing report has no `meta` object")
    for name in ROW_GROUPS:
        rows = existing.get(name)
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"the existing report's `{name}` is not a list of row objects")


def load_existing(path: Path) -> dict:
    try:
        existing = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise opening.OpeningRefused(
            f"the existing file {path} is not readable JSON: {exc}"
        ) from exc
    check_existing_shape(existing)
    return existing


def _check_existing(meta: dict, cells, slices, cuts) -> None:
    if meta.get("study_id") != STUDY_ID:
        raise ValueError("the existing report was not written by `rule_d_study existing`")
    for field, group in (("corpus_fingerprint", cells), ("slice_cut_fingerprint", slices + cuts)):
        if meta.get(field) != fingerprint(group):
            raise ValueError(f"{field} differs from the rebuilt cells: the corpus changed")
    backend = vector_cache.semantic_backend()
    if meta.get("semantic_backend") != backend:
        raise ValueError(
            f"semantic backend {backend!r} differs from the existing run's "
            f"{meta.get('semantic_backend')!r}"
        )
    measurement = feature_flags.requested_measurement()
    if meta.get("measurement") != measurement:
        raise ValueError(
            f"measurement {measurement!r} differs from the existing run's "
            f"{meta.get('measurement')!r}"
        )
    spacy_model = _spacy_model()
    if meta.get("spacy_model") != spacy_model:
        raise ValueError(
            f"spaCy model {spacy_model!r} differs from the existing run's "
            f"{meta.get('spacy_model')!r}"
        )


def check_admission(pairs, admission) -> dict[tuple, tuple]:
    """Section 2: the live drift gate, posting each cell's scored baselines to a fresh
    student, must hold exactly what the existing run held. Returns each cell's scored
    texts (baselines, holdouts, impostors)."""
    texts = {}
    with report.live_scoring_env():
        for cell, row in pairs:
            scored = scored_texts(cell)
            held = admission.held(scored[0])
            if held != list(row.get("held_baseline_indices") or []):
                raise ValueError(
                    f"admission check: {_key(cell)} holds {held}, "
                    f"the existing run held {row.get('held_baseline_indices')}"
                )
            texts[_key(cell)] = scored
    return texts


# ── Counts for meta ────────────────────────────────────────────────────────


def _spread(values: list) -> dict | None:
    if not values:
        return None
    return {"min": min(values), "median": statistics.median(values), "max": max(values)}


def _populations(rows: list[dict]) -> dict[str, dict]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        name = f"{_name(r['corpus'], r['kind'], r['n'])}/{r['reading']}"
        groups.setdefault(name, []).append(r)
    out = {}
    for name, group in sorted(groups.items()):
        obs = [o for r in group for o in r["holdout_obs"] + r["impostor_obs"]]
        reasons = Counter(o.get("reason") for o in obs if o.get("status") == "inconclusive")
        live = [r for r in group if not r["scoring_refused"]]
        out[name] = {
            "cells": len(group),
            "refused": len(group) - len(live),
            "documents": len(obs),
            "class_size": _spread([r["class_size"] for r in live]),
            "impostor_class_size": _spread([s for r in live for s in r["impostor_class_sizes"]]),
            "leak_dropped": sum(r["n_leak_dropped"] for r in group),
            "claimed_in_class": sum(r["claimed_in_class"] for r in group),
            "cells_with_claimed_in_class": sum(1 for r in group if r["claimed_in_class"]),
            "inconclusive": sum(reasons.values()),
            "inconclusive_reasons": dict(sorted(reasons.items())),
        }
    return out


def _word_counts(texts: dict[tuple, tuple]) -> dict[str, dict]:
    sides: dict[str, dict[str, list[int]]] = {}
    for (corpus, kind, n, _), (_, holdouts, impostors) in texts.items():
        pop = sides.setdefault(_name(corpus, kind, n), {"holdout": [], "impostor": []})
        pop["holdout"] += [core.word_count(t) for t in holdouts]
        pop["impostor"] += [core.word_count(t) for t in impostors]
    return {
        name: {side: _spread(v) for side, v in pop.items() if v}
        for name, pop in sorted(sides.items())
    }


def _outcome_keys(obj, path: str = "") -> list[str]:
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in OUTCOME_KEYS:
                found.append(f"{path}/{k}")
            found += _outcome_keys(v, f"{path}/{k}")
    elif isinstance(obj, list | tuple):
        for i, v in enumerate(obj):
            found += _outcome_keys(v, f"{path}[{i}]")
    return found


# ── Verdicts (not in a dry run) ────────────────────────────────────────────


def _slice_ga1(slice_rows: list[dict], column: str):
    """R17, report-only: G-A1's genuine flag rate on the length-matched slices."""
    if column == "rule_d":
        slice_rows = [r for r in slice_rows if r.get("reading") == HEADLINE]
    inputs = report.ga1_inputs(as_clean(slice_rows))
    result = evaluate_g_a1_cold_start_fpr(
        inputs["holdout_actions_by_n"], refused_by_n=inputs["refused_by_n"]
    )
    result = replace(result, name="G-A1 genuine_slice")
    result.detail["column"] = column
    if column == "rule_d":
        sides = [("genuine", slice_rows, "holdout_obs")]
        result = downgrade_if_mostly_inconclusive(result, _inconclusive_counts(sides))
    return result


def _verdicts(scored: dict, existing: dict) -> dict:
    """Item 9: never raises. `verdicts` guards each key itself; a column whose call
    still raises gets a machinery error under every counting key, and the slice and
    official rows are guarded the same way, so the scored rows are always written."""
    out = {}
    for column, src in (("rule_d", scored), ("existing", existing)):
        try:
            got = verdicts(src["rows"], src["slice_rows"], src["cut_rows"], column=column)
        except Exception as exc:  # noqa: BLE001
            got = {name: machinery_error(name, exc) for name in COUNTING}
        try:
            got["G-A1 genuine_slice"] = _slice_ga1(src["slice_rows"], column)
        except Exception as exc:  # noqa: BLE001
            got["G-A1 genuine_slice"] = machinery_error("G-A1 genuine_slice", exc)
        for result in got.values():
            result.detail.setdefault("column", column)
        out[column] = {k: asdict(v) for k, v in got.items()}
    try:
        official = adversarial_results_from_rows(
            existing["rows"], existing["meta"], legs=OFFICIAL_LEGS
        )
        if len({g.name for g in official}) != len(official):
            raise ValueError("the official gates returned two results under one name")
        out["official"] = {g.name: asdict(g) for g in official}
    except Exception as exc:  # noqa: BLE001
        out["official"] = {leg: asdict(machinery_error(leg, exc)) for leg in OFFICIAL_LEGS}
    return out


# ── The run ────────────────────────────────────────────────────────────────


@dataclass
class Prepared:
    """Everything the prepare phase checked and built, for `score`."""

    existing: dict
    code_commit: str | None
    started: float
    cells: list[Cell]
    slices: list[Cell]
    cuts: list[Cell]
    groups: dict[str, list[tuple[Cell, dict]]]
    plans: dict[tuple, list[ReadingPlan]]
    admission: Admission
    cache: ProfileCache
    texts: dict[tuple, tuple]


def prepare(existing, *, code_commit: str | None = None, root: Path | None = None) -> Prepared:
    """The checks that can refuse (item 1): the existing JSON's shape, under `--open`
    its provenance (`code_commit` is C; item 8), the fingerprints, semantic backend,
    measurement and spaCy model, the joins, the class plans and the admission
    reproduction check. Nothing here is logged or scored; the dry run runs it too."""
    started = time.monotonic()
    check_existing_shape(existing)
    if code_commit is not None:
        opening.check_existing_provenance(
            _repo_root() if root is None else root, existing["meta"], code_commit
        )
    cells = report.build_cells(STUDY_KINDS)
    slices, cuts = slice_cells(cells), cut_cells(cells)
    _check_existing(existing["meta"], cells, slices, cuts)
    groups = {
        name: _join(group, existing[name], name)
        for name, group in zip(ROW_GROUPS, (cells, slices, cuts), strict=True)
    }
    plans = build_plans(cells, slices, cuts)
    admission = Admission()
    texts = check_admission([p for pairs in groups.values() for p in pairs], admission)
    return Prepared(
        existing=existing,
        code_commit=code_commit,
        started=started,
        cells=cells,
        slices=slices,
        cuts=cuts,
        groups=groups,
        plans=plans,
        admission=admission,
        cache=ProfileCache(),
        texts=texts,
    )


def score(prep: Prepared, *, dry_run: bool) -> dict:
    """Build the profiles and score every prepared cell. Returns {"meta", "rows",
    "slice_rows", "cut_rows"} plus "verdicts" when not a dry run. A dry run's result
    is checked for outcome keys before it is returned."""
    cells, slices, cuts = prep.cells, prep.slices, prep.cuts
    scored = {
        name: [
            row
            for cell, ex_row in pairs
            for row in score_cell(
                cell,
                ex_row,
                prep.plans[_key(cell)],
                cache=prep.cache,
                admission=prep.admission,
                dry_run=dry_run,
            )
        ]
        for name, pairs in prep.groups.items()
    }
    ex_meta = prep.existing["meta"]
    meta = {
        "study_id": STUDY_ID,
        "dry_run": dry_run,
        "commit": _git_commit(),
        "code_commit": prep.code_commit,
        "existing_commit": ex_meta.get("commit"),
        "existing_dirty": ex_meta.get("dirty"),
        "corpus_fingerprint": ex_meta.get("corpus_fingerprint"),
        "slice_cut_fingerprint": ex_meta.get("slice_cut_fingerprint"),
        "semantic_backend": ex_meta.get("semantic_backend"),
        "measurement": feature_flags.requested_measurement(),
        "spacy_model": _spacy_model(),
        "seed": report.HARNESS_SEED,
        "ns": list(report.NS),
        "kinds": list(STUDY_KINDS),
        "live_scoring_env": dict(report.LIVE_SCORING_ENV),
        "rule_d_study_id": core.STUDY_ID,
        "rule_d_thresholds": dict(core.THRESHOLDS),
        "rule_d_floors": {
            "min_peer_students": core.MIN_PEER_STUDENTS,
            "min_peer_papers": core.MIN_PEER_PAPERS,
            "min_new_words": core.MIN_NEW_WORDS,
        },
        "rj_class_size": RJ_CLASS_SIZE,
        "floor_class_size": FLOOR_CLASS_SIZE,
        "vectorizer": textprofile.artifact_meta(),
        "cell_counts": dict(
            sorted(Counter(_name(*_key(c)[:3]) for c in cells + slices + cuts).items())
        ),
        "populations": _populations([r for name in ROW_GROUPS for r in scored[name]]),
        "word_counts": _word_counts(prep.texts),
        "runtime_seconds": round(time.monotonic() - prep.started, 1),
    }
    result = {"meta": meta, **scored}
    if dry_run:
        found = _outcome_keys(result)
        if found:
            raise RuntimeError(f"a dry run would write outcome keys: {found[:5]}")
    else:
        result["verdicts"] = _verdicts(scored, prep.existing)
    return result


def run_rule_d(existing: dict, *, dry_run: bool) -> dict:
    """`prepare` then `score` (no provenance check: that is `--open`'s)."""
    return score(prepare(existing), dry_run=dry_run)


# ── Output ─────────────────────────────────────────────────────────────────


def dumps(result: dict) -> str:
    """JSON with every row group one compact line per row (as `report.dumps_report`
    does for `rows`) and everything else indented."""
    items = []
    for key in sorted(result):
        value = result[key]
        if key in ROW_GROUPS:
            body = ",\n".join(
                "    " + json.dumps(r, sort_keys=True, separators=(",", ":"), default=str)
                for r in value
            )
            items.append(f"  {json.dumps(key)}: " + (f"[\n{body}\n  ]" if value else "[]"))
        else:
            block = json.dumps(value, indent=2, sort_keys=True, default=str)
            items.append(f"  {json.dumps(key)}: " + block.replace("\n", "\n  "))
    return "{\n" + ",\n".join(items) + "\n}\n"


def _write(path: Path, result: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(result))


GZIP_SUFFIX = ".json.gz"


def _write_opened(path: Path, result: dict) -> None:
    """The opened results (ruling R30). A path ending in `.json.gz` gets `dumps`'s
    exact text gzip-compressed (mtime 0, no file name in the header, so the
    decompressed text depends on the content only; the compressed bytes can differ
    across zlib builds, so hash the decompressed text): the opening's JSON is over the repository's 700 KB
    limit for added files uncompressed. Any other path is written as `_write` does.
    The existing run and the dry run always use `_write`."""
    if not str(path).endswith(GZIP_SUFFIX):
        _write(path, result)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(dumps(result).encode("utf-8"), compresslevel=9, mtime=0))


def dry_path(out: Path) -> Path:
    return Path(f"{out}.dry.json")


def _print_counts(meta: dict) -> None:
    print(f"rule D study {meta['study_id']}: dry run, {meta['runtime_seconds']} s")
    print("cells (corpus/kind/N):")
    for name, k in meta["cell_counts"].items():
        print(f"  {name}: {k}")
    print("classes, leaks and inconclusive documents (corpus/kind/N/reading):")
    for name, pop in meta["populations"].items():
        size, imp = pop["class_size"], pop["impostor_class_size"]
        sizes = "no class" if size is None else f"class {size['min']}-{size['max']}"
        if imp is not None:
            sizes += f", impostor classes {imp['min']}-{imp['max']}"
        print(
            f"  {name}: {pop['cells']} cells ({pop['refused']} refused), "
            f"{pop['documents']} documents, {sizes}, {pop['leak_dropped']} leaks dropped, "
            f"{pop['claimed_in_class']} claimed papers also in the class "
            f"({pop['cells_with_claimed_in_class']} cells), "
            f"{pop['inconclusive']} inconclusive"
        )
        for reason, k in pop["inconclusive_reasons"].items():
            print(f"      {k} x {reason}")
    print("word counts, min / median / max (corpus/kind/N side):")
    for name, by_side in meta["word_counts"].items():
        for side, s in by_side.items():
            print(f"  {name} {side}: {s['min']} / {s['median']} / {s['max']}")


def _prepare_environment() -> None:
    """R19: the environment the existing scorer's workers had (`report._worker_init`:
    the env lock's pinned flags, a fresh ORIGINAL_DB, LIVE_SCORING_ENV), with
    RULE_D_OBSERVATION=off as `run_existing` set it for them. Runs before any
    admission, app client or feature extraction.

    Item 6: `ProfileCache` calls `feature_vector` bare, which follows FEATURE_SET,
    MATTER_SPLITTER_ENABLED and PARAGRAPH_BREAKS_ENABLED, while the live baseline
    route stores v1; any other measurement is refused."""
    os.environ["RULE_D_OBSERVATION"] = "off"
    os.environ["CLASS_READING"] = "off"
    report._worker_init()
    measurement = feature_flags.requested_measurement()
    if measurement != MEASUREMENT:
        raise RuntimeError(
            f"the environment asks for measurement {measurement!r}, not {MEASUREMENT!r}: "
            "unset FEATURE_SET, MATTER_SPLITTER_ENABLED, PARAGRAPH_BREAKS_ENABLED and "
            "QUOTE_STRIP_ENABLED"
        )


def _repo_root() -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    )
    return Path(out.stdout.strip())


def _refuse(why: object) -> int:
    print(f"refused: {why}; nothing was logged, scored or written", file=sys.stderr)
    return 2


def _open(args) -> int:
    """The single opening (section 7.4). In order: the git checks, R22/R23, the
    existing JSON loaded and type-checked, `_prepare_environment`, the whole prepare
    phase, and only then the `started` line, scoring, `<out>` and `completed`.
    Any failure before `started` is a refusal that logs and writes nothing (item 1);
    a crash in scoring leaves the `started` line and no `<out>`."""
    root = _repo_root()
    try:
        commit = opening.check_can_open(root, reopen_after_crash=args.reopen_after_crash)
        opening.check_existing_tracked(root, args.existing)
        if args.out.exists():
            raise opening.OpeningRefused(f"the output {args.out} already exists")
        existing = load_existing(args.existing)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (opening.OpeningRefused, ValueError, subprocess.CalledProcessError) as exc:
        return _refuse(exc)
    try:
        _prepare_environment()
        prep = prepare(existing, code_commit=commit, root=root)
    except Exception as exc:  # noqa: BLE001 (every failure here is a refused precondition)
        if not isinstance(exc, opening.OpeningRefused):
            traceback.print_exc(file=sys.stderr)
        return _refuse(f"{type(exc).__name__}: {exc}")
    opening.log_started(root, head)
    result = score(prep, dry_run=False)
    _write_opened(args.out, result)
    opening.log_completed(root)
    print(f"wrote {args.out} (code commit {commit})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("existing", help="score the study's cells with the existing scorer")
    ex.add_argument("--out", type=Path, required=True)
    ex.add_argument("--workers", type=int, default=None)
    run = sub.add_parser("run", help="rule D: a dry run unless --open")
    run.add_argument("--existing", type=Path, required=True, help="the `existing` JSON")
    run.add_argument(
        "--out",
        type=Path,
        required=True,
        help="a dry run writes <out>.dry.json; --open gzips <out> when it ends in .json.gz",
    )
    run.add_argument("--open", action="store_true")
    run.add_argument("--reopen-after-crash", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "existing":
        run_existing(args.out, args.workers)
        print(f"wrote {args.out}")
        return 0
    if args.reopen_after_crash and not args.open:
        print("error: --reopen-after-crash needs --open; nothing was run", file=sys.stderr)
        return 2
    if args.open:
        return _open(args)
    _prepare_environment()
    result = score(prepare(load_existing(args.existing)), dry_run=True)
    path = dry_path(args.out)
    _write(path, result)
    _print_counts(result["meta"])
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    from validation.benchmark.reproducibility import lock_environment

    lock_environment()
    sys.exit(main())
