"""The rule D study runner: cells, the existing-scorer run, plans, joins and the dry run.

Fixtures only: `report.build_cells`, the Riddell-Juola loaders, poisoning, admission,
the profile cache and the scorer are all replaced, so nothing here reads the real
corpora or scores a real document.
"""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from dataclasses import replace

import numpy as np
import pytest

from original.rule_d import core
from tests.adversarial._git_isolation import isolate
from validation import vector_cache
from validation.adversarial import (
    fetch_riddell_juola,
    generators,
    imitation_controls,
    profiles,
    report,
    rule_d_inputs,
    rule_d_opening,
    rule_d_score,
    rule_d_study,
    runner,
)
from validation.adversarial.profiles import VictimProfile
from validation.adversarial.report import Cell
from validation.adversarial.rule_d_score import OBS_FIELDS
from validation.adversarial.rule_d_study import STUDY_KINDS, cut_cells, slice_cells
from validation.adversarial.rule_d_verdicts import COUNTING

@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    isolate(monkeypatch)


OUTCOME_KEYS = {"index", "reads_less_like_student", "auc", "rate", "verdicts"}
_REAL_PREPARE = rule_d_study._prepare_environment
_REAL_SPACY = rule_d_study._spacy_model
SPACY = {"name": "en_core_web_sm", "available": True, "version": "3.8.0"}
FAKE_COMMIT = "c" * 40
MEASUREMENT_VARS = ("FEATURE_SET", "MATTER_SPLITTER_ENABLED", "PARAGRAPH_BREAKS_ENABLED")
OFFICIAL = ["G-A1", "G-A2", "G-A3", "G-A4", "G-A5"]
PA = ("a", "b", "c", "d")
IMITATION_WORDS = 650


def _text(tag: str, words: int) -> str:
    return " ".join(f"{tag}w{i}" for i in range(words))


def _pa_profiles(n: int, words: int = 400, holdout_words: int = 1000) -> list[VictimProfile]:
    base = [
        VictimProfile(
            victim_id=v,
            baselines=[_text(f"{v}n{n}b{i}", words) for i in range(n)],
            genuine_holdout=[_text(f"{v}h{j}", holdout_words) for j in range(2)],
            impostor_docs=[],
        )
        for v in PA
    ]
    return [
        replace(p, impostor_docs=[o.baselines[0] for o in base if o.victim_id != p.victim_id])
        for p in base
    ]


def _poison(profile: VictimProfile, mode: str) -> VictimProfile:
    """Stands in for `poison_profile`: the first impostor document (another victim's
    first paper) replaces baseline 1, so the leak path is exercised too."""
    assert mode == "sigma_inflation"
    return replace(
        profile, baselines=[profile.baselines[0], profile.impostor_docs[0], *profile.baselines[2:]]
    )


def _rj_data():
    pids = [f"p{i}" for i in range(8)]
    chunks = {p: [_text(f"{p}c{j}", 300) for j in range(4)] for p in pids}
    controls = {p: _text(f"{p}essay", 400) for p in pids}
    return chunks, controls


def _sigma_cell(profile: VictimProfile, n: int) -> Cell:
    poisoned = _poison(profile, "sigma_inflation").baselines
    return Cell(
        "public_authors", "sigma_inflation", n, "sigma_inflation", profile,
        injected_indices=(1,),
        impostor_in_baseline=report._impostor_in_baseline(profile.impostor_docs, poisoned),
    )


def _fixture_cells() -> list[Cell]:
    pa = _pa_profiles(3)
    a = pa[0]
    cells = [Cell("public_authors", "clean", 3, "none", p) for p in pa]
    cells.append(_sigma_cell(a, 3))
    cells.append(Cell("public_authors", "mechanical_obfuscation", 3, "mechanical_obfuscation", a))
    for kind, doc in (
        ("llm_imitation", _text("imit", IMITATION_WORDS)),
        ("llm_paraphrase", _text("para", 400)),
    ):
        cells.append(
            Cell("llm_attacks", kind, 3, "none", VictimProfile("a", list(a.baselines), [], [doc]))
        )
    chunks, controls = _rj_data()
    for pid in ("p0", "p1"):
        peers = [p for p in sorted(controls) if p != pid][:5]
        prof = VictimProfile(
            pid, report._rj_order(chunks[pid])[:3], [controls[pid]], [controls[p] for p in peers]
        )
        cells.append(Cell("riddell_juola", "rj_clean", 3, "none", prof))
    prof = VictimProfile("p0", report._rj_order(chunks["p0"])[:3], [], [_text("p0imit", 400)])
    cells.append(Cell("riddell_juola", "rj_self_imitation", 3, "none", prof))
    return cells


class FakeCache:
    vectors: list = []  # every text a vector was extracted for, across instances

    def vector(self, text):
        type(self).vectors.append(text)
        return np.zeros(3)

    def profile(self, text, label):
        return {"text": text, "label": label, "words": core.word_count(text)}


class FakeAdmission:
    held_map: dict = {}
    created = 0

    def __init__(self, client=None):
        type(self).created += 1

    def held(self, texts):
        return list(type(self).held_map.get(tuple(texts), []))


def _fake_attack(profile, attack, path="score", *, client=None):
    nh, ni = len(profile.genuine_holdout), len(profile.impostor_docs)
    return runner.AttackResult(
        victim_id=profile.victim_id, attack=attack, path=path,
        n_baselines=len(profile.baselines),
        holdout_actions=("no_action",) * nh, impostor_actions=("monitor",) * ni,
        holdout_max_action=None, impostor_max_action=None,
        imitation_success=None, poisoning_success=None, sigma_proxy=None,
        holdout_scores=(0.2,) * nh, impostor_scores=(0.8,) * ni, mean_baseline_std=0.1,
        holdout_probabilities=(0.9,) * nh, impostor_probabilities=(0.1,) * ni,
    )


@pytest.fixture
def study(monkeypatch):
    cells = _fixture_cells()
    chunks, controls = _rj_data()
    FakeAdmission.held_map, FakeAdmission.created = {}, 0
    FakeCache.vectors = []
    monkeypatch.setattr(report, "build_cells", lambda *a, **k: list(cells))
    monkeypatch.setattr(
        fetch_riddell_juola, "load_riddell_juola_baselines",
        lambda corpus_dir=None: {p: list(reversed(c)) for p, c in chunks.items()},
    )
    monkeypatch.setattr(
        fetch_riddell_juola, "load_riddell_juola_split_by_id",
        lambda name, corpus_dir=None: dict(controls) if name == "control" else {},
    )
    monkeypatch.setattr(rule_d_study, "poison_profile", _poison)
    monkeypatch.setattr(rule_d_inputs, "poison_profile", _poison)
    monkeypatch.setattr(rule_d_study, "Admission", FakeAdmission)
    monkeypatch.setattr(rule_d_study, "ProfileCache", FakeCache)
    monkeypatch.setattr(rule_d_study, "_prepare_environment", lambda: None)
    monkeypatch.setattr(runner, "run_attack", _fake_attack)
    monkeypatch.setattr(vector_cache, "semantic_backend", lambda: "tfidf")
    monkeypatch.setattr(rule_d_study, "_spacy_model", lambda: dict(SPACY))
    monkeypatch.setattr(rule_d_study, "_git_state", lambda: (FAKE_COMMIT, False))
    for var in MEASUREMENT_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("RULE_D_OBSERVATION", "on")
    return cells


@pytest.fixture
def existing(study, tmp_path):
    path = tmp_path / "existing.json"
    rule_d_study.run_existing(path, workers=1)
    return path


def _outcome_keys(obj, path=""):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in OUTCOME_KEYS:
                found.append(f"{path}/{k}")
            found += _outcome_keys(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found += _outcome_keys(v, f"{path}[{i}]")
    return found


# ── Cells ──────────────────────────────────────────────────────────────────


def test_study_kinds_match_the_design():
    assert set(STUDY_KINDS) == {
        "clean", "rj_clean", "llm_imitation", "llm_paraphrase", "llm_roundtrip_de",
        "llm_roundtrip_ja", "sigma_inflation", "mechanical_obfuscation",
        "rj_self_obfuscation", "rj_self_imitation",
    }
    assert len(STUDY_KINDS) == 10
    for kind in ("obfuscated_baselines", "outsourced_baselines"):
        assert kind not in STUDY_KINDS
    assert not [k for k in STUDY_KINDS if k.startswith("rj_embedded")]
    assert set(STUDY_KINDS) <= set(report.ALL_KINDS)


def test_slice_cells_cut_to_the_imitation_length():
    cells = _fixture_cells()
    (sliced,) = slice_cells(cells)
    clean_a = next(c for c in cells if c.kind == "clean" and c.profile.victim_id == "a")
    assert (sliced.corpus, sliced.kind, sliced.n) == ("controls", "genuine_slice", 3)
    assert sliced.attack == "none"
    assert sliced.profile.impostor_docs == []
    assert sliced.profile.baselines == clean_a.profile.baselines
    assert len(sliced.profile.genuine_holdout) == len(clean_a.profile.genuine_holdout)
    sources = clean_a.profile.genuine_holdout
    for doc, source in zip(sliced.profile.genuine_holdout, sources, strict=True):
        assert len(doc.split()) == IMITATION_WORDS
        assert source.startswith(doc)


def test_slice_cells_need_exactly_one_imitation():
    cells = _fixture_cells()
    two = [
        replace(c, profile=replace(c.profile, impostor_docs=c.profile.impostor_docs * 2))
        if c.kind == "llm_imitation" else c
        for c in cells
    ]
    with pytest.raises(ValueError, match="expected one imitation"):
        slice_cells(two)


def test_slice_cells_mirror_imitation_controls(monkeypatch):
    """The one sanctioned mirror: the same slices `imitation_controls.build_cells` makes,
    moved from the impostor slot to the holdout slot."""
    imitation = _text("imit", IMITATION_WORDS)

    class FakeImitation:
        def __init__(self, vid):
            self.vid = vid

        def load_entries(self):
            return [({"n_baselines": 3}, imitation)] if self.vid == "a" else []

    monkeypatch.setattr(generators, "LLMImitation", FakeImitation)
    monkeypatch.setattr(
        profiles, "build_victim_profiles", lambda n_baselines, seed: _pa_profiles(n_baselines)
    )
    theirs = imitation_controls.build_cells([{"kind": "llm_imitation", "victim_id": "a", "n": 3}])
    (their_slice,) = (c for c in theirs if c.kind == "genuine_slice")
    (ours,) = slice_cells(_fixture_cells())
    assert ours.profile.genuine_holdout == their_slice.profile.impostor_docs
    assert ours.profile.baselines == their_slice.profile.baselines
    assert (ours.corpus, ours.kind, ours.n) == (their_slice.corpus, their_slice.kind, their_slice.n)


def test_cut_cells_only_touch_n3_public_authors(monkeypatch):
    monkeypatch.setattr(rule_d_study, "poison_profile", _poison)
    cells = []
    for n in (3, 5):
        pa = _pa_profiles(n, words=3000, holdout_words=3000)
        cells += [Cell("public_authors", "clean", n, "none", p) for p in pa]
        cells.append(_sigma_cell(pa[0], n))
        cells.append(
            Cell("public_authors", "mechanical_obfuscation", n, "mechanical_obfuscation", pa[0])
        )
    a3 = _pa_profiles(3, words=3000, holdout_words=3000)[0]
    llm = VictimProfile("a", a3.baselines, [], ["x"])
    cells.append(Cell("llm_attacks", "llm_paraphrase", 3, "none", llm))
    rj = VictimProfile("p0", ["c"] * 3, ["e"], ["f"])
    cells.append(Cell("riddell_juola", "rj_clean", 3, "none", rj))

    cut = cut_cells(cells)
    assert sorted((c.kind, c.profile.victim_id) for c in cut) == sorted(
        [("clean_cut2500", v) for v in PA] + [("sigma_inflation_cut2500", "a")]
    )
    assert all(c.n == 3 and c.corpus == "public_authors" and c.attack == "none" for c in cut)
    for c in cut:
        p = c.profile
        for doc in p.baselines + p.genuine_holdout + p.impostor_docs:
            assert len(doc.split()) == 2500
    clean_a = next(c for c in cut if c.kind == "clean_cut2500" and c.profile.victim_id == "a")
    assert clean_a.injected_indices == () and clean_a.impostor_in_baseline == ()
    cut_a = [imitation_controls.cut_words(t, 2500) for t in a3.baselines]
    assert clean_a.profile.baselines == cut_a
    sigma = next(c for c in cut if c.kind == "sigma_inflation_cut2500")
    poisoned = _poison(a3, "sigma_inflation").baselines
    assert sigma.profile.baselines == [imitation_controls.cut_words(t, 2500) for t in poisoned]
    assert sigma.injected_indices == (1,)
    # The donor is impostor 0 (cut the same way), so the leak is found on the cut texts.
    assert sigma.impostor_in_baseline == (0,)
    assert sigma.profile.impostor_docs == clean_a.profile.impostor_docs


# ── Plans ──────────────────────────────────────────────────────────────────


def test_plans_per_cell(study):
    cells = study
    slices, cuts = slice_cells(cells), cut_cells(cells)
    plans = rule_d_study.build_plans(cells, slices, cuts)
    readings = {k: [p.reading for p in v] for k, v in plans.items()}
    assert readings[("public_authors", "clean", 3, "a")] == ["classmate_essay", "outside_writer"]
    for kind in ("sigma_inflation", "mechanical_obfuscation"):
        assert readings[("public_authors", kind, 3, "a")] == ["classmate_essay"]
    head = plans[("public_authors", "clean", 3, "a")][0]
    assert {m.writer_id for m in head.genuine_class} == {"b", "c", "d"}
    for kind in ("sigma_inflation", "mechanical_obfuscation"):
        assert plans[("public_authors", kind, 3, "a")][0] == head
    (llm,) = plans[("llm_attacks", "llm_imitation", 3, "a")]
    assert llm.reading == "classmate_essay" and llm.genuine_class == head.genuine_class
    assert llm.impostor_classes == (head.genuine_class,)
    (sl,) = plans[("controls", "genuine_slice", 3, "a")]
    assert sl.reading == "classmate_essay" and sl.genuine_class == head.genuine_class
    assert sl.impostor_classes == ()
    assert readings[("riddell_juola", "rj_clean", 3, "p0")] == [
        "classmate_essay", "outside_writer", "floor"
    ]
    assert readings[("riddell_juola", "rj_self_imitation", 3, "p0")] == ["outside_writer"]
    # RJ classmates' papers come from the loaders' chunks in report._rj_order.
    chunks, _ = _rj_data()
    rj_cls = plans[("riddell_juola", "rj_clean", 3, "p0")][1].genuine_class
    for m in rj_cls:
        assert list(m.papers) == report._rj_order(chunks[m.writer_id])[:3]
    (cut_clean,) = plans[("public_authors", "clean_cut2500", 3, "a")]
    assert cut_clean.reading == "classmate_essay"
    cut_b = next(c for c in cuts if c.kind == "clean_cut2500" and c.profile.victim_id == "b")
    member_b = next(m for m in cut_clean.genuine_class if m.writer_id == "b")
    assert list(member_b.papers) == cut_b.profile.baselines[1:]
    assert plans[("public_authors", "sigma_inflation_cut2500", 3, "a")] == [cut_clean]


# ── The existing scorer's run ──────────────────────────────────────────────


def test_run_existing_turns_rule_d_off_and_keeps_the_row_groups_apart(study, tmp_path, monkeypatch):
    calls = []
    real = report.run_cells

    def spy(cells, path="api", workers=1):
        calls.append(([c.kind for c in cells], path, workers, os.environ["RULE_D_OBSERVATION"]))
        return real(cells, path=path, workers=1)

    monkeypatch.setattr(report, "run_cells", spy)
    out = tmp_path / "existing.json"
    result = rule_d_study.run_existing(out, workers=3)
    assert [(path, workers, flag) for _, path, workers, flag in calls] == [
        ("api", 3, "off"), ("api", 3, "off")
    ]
    assert set(calls[0][0]) <= set(STUDY_KINDS)
    assert json.loads(out.read_text()) == json.loads(rule_d_study.dumps(result))
    assert {r["kind"] for r in result["slice_rows"]} == {"genuine_slice"}
    assert {r["kind"] for r in result["cut_rows"]} == {"clean_cut2500", "sigma_inflation_cut2500"}
    assert len(result["rows"]) == len(study)
    meta = result["meta"]
    assert meta["kinds"] == list(STUDY_KINDS)
    assert meta["study_id"] == rule_d_study.STUDY_ID
    assert meta["n_slice_cells"] == 1 and meta["n_cut_cells"] == 5
    cells = study
    assert meta["slice_cut_fingerprint"] == rule_d_study.fingerprint(
        slice_cells(cells) + cut_cells(cells)
    )
    assert meta["corpus_fingerprint"] == rule_d_study.fingerprint(cells)
    assert meta["commit"] == FAKE_COMMIT and meta["dirty"] is False
    assert meta["measurement"] == "v1"
    assert meta["spacy_model"] == SPACY


def test_run_existing_reads_the_tree_state_before_scoring(study, tmp_path, monkeypatch):
    """Item 8: the commit and dirtiness describe the tree the run started from, before
    its own output (or anything a long run writes) can make the tree dirty."""
    events = []
    monkeypatch.setattr(
        rule_d_study, "_git_state", lambda: events.append("state") or (FAKE_COMMIT, True)
    )
    real = report.run_harness
    monkeypatch.setattr(
        report, "run_harness", lambda **kw: events.append("harness") or real(**kw)
    )
    result = rule_d_study.run_existing(tmp_path / "e.json", workers=1)
    assert events == ["state", "harness"]
    assert result["meta"]["dirty"] is True


# ── Joins and the admission check ──────────────────────────────────────────


def test_join_raises_on_a_missing_existing_row(existing):
    data = json.loads(existing.read_text())
    data["rows"] = data["rows"][1:]
    with pytest.raises(ValueError, match="no existing row"):
        rule_d_study.run_rule_d(data, dry_run=True)


@pytest.mark.parametrize("group", ["rows", "slice_rows", "cut_rows"])
def test_join_raises_on_a_duplicate_existing_row(existing, group):
    data = json.loads(existing.read_text())
    data[group].append(dict(data[group][0]))
    with pytest.raises(ValueError, match="twice"):
        rule_d_study.run_rule_d(data, dry_run=True)


def test_join_raises_on_a_missing_slice_or_cut_row(existing):
    for group in ("slice_rows", "cut_rows"):
        data = json.loads(existing.read_text())
        data[group] = data[group][:-1]
        with pytest.raises(ValueError, match="no existing row"):
            rule_d_study.run_rule_d(data, dry_run=True)


def test_join_raises_on_an_extra_row_or_other_injected_positions(existing):
    data = json.loads(existing.read_text())
    data["rows"].append({**data["rows"][0], "victim_id": "nobody"})
    with pytest.raises(ValueError, match="no cell"):
        rule_d_study.run_rule_d(data, dry_run=True)
    data = json.loads(existing.read_text())
    sigma = next(r for r in data["rows"] if r["kind"] == "sigma_inflation")
    sigma["injected_indices"] = [2]
    with pytest.raises(ValueError, match="injects"):
        rule_d_study.run_rule_d(data, dry_run=True)


def test_a_changed_corpus_raises(existing, study):
    data = json.loads(existing.read_text())
    data["meta"]["corpus_fingerprint"] = "0" * 64
    with pytest.raises(ValueError, match="fingerprint"):
        rule_d_study.run_rule_d(data, dry_run=True)


@pytest.mark.parametrize(
    "field, value, match",
    [
        ("measurement", "fs2", "measurement"),
        ("measurement", None, "measurement"),
        ("spacy_model", {**SPACY, "available": False, "version": None}, "spaCy"),
        ("spacy_model", {**SPACY, "version": "3.7.1"}, "spaCy"),
        ("spacy_model", None, "spaCy"),
        ("semantic_backend", "st", "semantic backend"),
    ],
)
def test_a_changed_measurement_or_spacy_model_raises(existing, field, value, match):
    data = json.loads(existing.read_text())
    data["meta"][field] = value
    with pytest.raises(ValueError, match=match):
        rule_d_study.run_rule_d(data, dry_run=True)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: [],
        lambda d: "text",
        lambda d: {k: v for k, v in d.items() if k != "meta"},
        lambda d: {**d, "meta": []},
        lambda d: {**d, "rows": {}},
        lambda d: {**d, "cut_rows": [1]},
        lambda d: {k: v for k, v in d.items() if k != "slice_rows"},
    ],
)
def test_an_existing_report_of_the_wrong_shape_raises(existing, mutate):
    """Item 1: a non-object existing JSON used to raise AttributeError deep inside."""
    with pytest.raises(ValueError, match="existing report"):
        rule_d_study.run_rule_d(mutate(json.loads(existing.read_text())), dry_run=True)


def test_admission_mismatch_raises(existing, study):
    a_baselines = next(c for c in study if c.kind == "clean" and c.profile.victim_id == "a")
    FakeAdmission.held_map = {tuple(a_baselines.profile.baselines): [1]}
    with pytest.raises(ValueError, match="admission"):
        rule_d_study.run_rule_d(json.loads(existing.read_text()), dry_run=True)


# ── Dry run and the CLI ────────────────────────────────────────────────────


def test_dry_run_output_has_no_outcomes(existing, tmp_path, capsys, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("observe called in a dry run")

    monkeypatch.setattr(rule_d_score.core, "observe", boom)
    out = tmp_path / "study.json"
    capsys.readouterr()
    assert rule_d_study.main(["run", "--existing", str(existing), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert not out.exists()
    dry = rule_d_study.dry_path(out)
    assert dry == tmp_path / "study.json.dry.json"
    assert dry.exists()
    data = json.loads(dry.read_text())
    assert _outcome_keys(data) == []
    assert set(data) == {"meta", "rows", "slice_rows", "cut_rows"}
    counts = "\n".join(line for line in printed.splitlines() if not line.startswith("wrote "))
    for word in ("auroc", "auc", "flag", "reads_less", "index", "rate", "threshold"):
        assert word not in counts.lower(), word
    assert "public_authors/clean/N=3" in printed
    for row in data["rows"] + data["slice_rows"] + data["cut_rows"]:
        assert row["reading"] in ("classmate_essay", "outside_writer", "floor")
        for field in ("holdout_actions", "holdout_scores", "impostor_actions", "impostor_scores"):
            assert row[field] == []
    meta = data["meta"]
    assert meta["dry_run"] is True
    assert meta["study_id"] == "rule-d-adversarial-2026-11"
    assert meta["rule_d_thresholds"] == core.THRESHOLDS
    assert meta["rule_d_study_id"] == core.STUDY_ID
    ex_meta = json.loads(existing.read_text())["meta"]
    assert meta["corpus_fingerprint"] == ex_meta["corpus_fingerprint"]
    words = meta["word_counts"]
    assert words["controls/genuine_slice/N=3"] == {
        "holdout": {"min": IMITATION_WORDS, "median": IMITATION_WORDS, "max": IMITATION_WORDS}
    }
    assert words["public_authors/clean/N=3"]["impostor"] == {"min": 400, "median": 400, "max": 400}
    assert words["public_authors/clean/N=3"]["holdout"]["max"] == 1000
    pops = meta["populations"]
    sigma = pops["public_authors/sigma_inflation/N=3/classmate_essay"]
    assert sigma["leak_dropped"] == 1  # the donor document handed back as an impostor
    assert pops["public_authors/clean/N=3/classmate_essay"]["class_size"]["max"] == 3
    assert meta["cell_counts"]["public_authors/clean_cut2500/N=3"] == 4
    assert meta["runtime_seconds"] >= 0
    assert meta["measurement"] == "v1" and meta["spacy_model"] == SPACY
    assert meta["existing_commit"] == FAKE_COMMIT and meta["existing_dirty"] is False
    assert meta["code_commit"] is None
    for row in data["rows"] + data["slice_rows"] + data["cut_rows"]:
        assert isinstance(row["claimed_in_class"], int)
    assert sigma["claimed_in_class"] == 0  # the fixture injects a first paper, not a class one
    assert "claimed papers also in the class" in printed
    # R20: the scored documents, slice and cut cells included, are extracted too.
    extracted = set(FakeCache.vectors)
    cells = report.build_cells()
    for cell in slice_cells(cells) + cut_cells(cells):
        assert set(cell.profile.genuine_holdout) <= extracted, cell.kind
    cut_clean = [c for c in cut_cells(cells) if c.kind == "clean_cut2500"]
    assert set(cut_clean[0].profile.impostor_docs) <= extracted


def test_dry_run_counts_inconclusive_documents_and_refusals(existing):
    data = json.loads(existing.read_text())
    pops = rule_d_study.run_rule_d(data, dry_run=True)["meta"]["populations"]
    # p0 and p1 each name 5 of the 7 other participants as peer-swap sources, so the
    # outside-writer class (sources removed) has 2 students: below rule D's floor.
    outside = pops["riddell_juola/rj_clean/N=3/outside_writer"]
    assert outside["class_size"] == {"min": 2, "median": 2, "max": 2}
    assert outside["inconclusive"] == outside["documents"] == 12
    (reason,) = outside["inconclusive_reasons"]
    assert "at least 3 other students" in reason
    assert outside["inconclusive_reasons"][reason] == 12
    assert pops["riddell_juola/rj_clean/N=3/classmate_essay"]["inconclusive"] == 0
    assert pops["riddell_juola/rj_clean/N=3/floor"]["inconclusive"] == 12

    for row in data["rows"]:
        if row["kind"] == "rj_clean":
            row["scoring_refused"] = True
    pops = rule_d_study.run_rule_d(data, dry_run=True)["meta"]["populations"]
    classmate = pops["riddell_juola/rj_clean/N=3/classmate_essay"]
    assert classmate["refused"] == 2 and classmate["inconclusive"] == 0
    assert classmate["class_size"] is None


def _poison_class_paper(profile: VictimProfile, mode: str) -> VictimProfile:
    """Like `_poison`, but the injected paper is the donor's SECOND paper, which the donor
    also has approved in the class: the N=5/10 shape of the real poisoning (ruling R27)."""
    assert mode == "sigma_inflation"
    donor = next(p for p in _pa_profiles(3) if p.baselines[0] == profile.impostor_docs[0])
    return replace(
        profile, baselines=[profile.baselines[0], donor.baselines[1], *profile.baselines[2:]]
    )


def test_dry_run_counts_claimed_papers_the_class_also_has(existing, capsys, monkeypatch):
    """Item 3: kept in the class (spec section 3), counted per row and per population."""
    monkeypatch.setattr(rule_d_inputs, "poison_profile", _poison_class_paper)
    result = rule_d_study.run_rule_d(json.loads(existing.read_text()), dry_run=True)
    sigma_rows = [r for r in result["rows"] if r["kind"] == "sigma_inflation"]
    assert [r["claimed_in_class"] for r in sigma_rows] == [1]
    assert {r["claimed_in_class"] for r in result["rows"] if r["kind"] != "sigma_inflation"} == {0}
    pops = result["meta"]["populations"]
    sigma = pops["public_authors/sigma_inflation/N=3/classmate_essay"]
    assert (sigma["claimed_in_class"], sigma["cells_with_claimed_in_class"]) == (1, 1)
    assert pops["public_authors/clean/N=3/classmate_essay"]["claimed_in_class"] == 0
    rule_d_study._print_counts(result["meta"])
    line = next(
        l for l in capsys.readouterr().out.splitlines()
        if "public_authors/sigma_inflation/N=3/classmate_essay" in l
    )
    assert "1 claimed papers also in the class (1 cells)" in line


def test_reopen_flag_alone_is_refused(existing, tmp_path, capsys):
    out = tmp_path / "study.json"
    code = rule_d_study.main(
        ["run", "--existing", str(existing), "--out", str(out), "--reopen-after-crash"]
    )
    assert code != 0
    assert not out.exists() and not rule_d_study.dry_path(out).exists()


def test_run_prepares_the_environment_before_anything_else(existing, tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(rule_d_study, "_prepare_environment", lambda: events.append("prepare"))
    real_build = report.build_cells
    monkeypatch.setattr(
        report, "build_cells", lambda *a, **k: events.append("build") or real_build()
    )

    class Recording(FakeAdmission):
        def __init__(self, client=None):
            events.append("admission")

    monkeypatch.setattr(rule_d_study, "Admission", Recording)
    argv = ["run", "--existing", str(existing), "--out", str(tmp_path / "o.json")]
    assert rule_d_study.main(argv) == 0
    assert events[0] == "prepare" and "admission" in events


def test_prepare_environment_matches_the_existing_scorers_workers(monkeypatch):
    calls = []
    monkeypatch.setattr(report, "_worker_init", lambda: calls.append("init"))
    monkeypatch.setenv("RULE_D_OBSERVATION", "on")
    for var in MEASUREMENT_VARS:
        monkeypatch.delenv(var, raising=False)
    _REAL_PREPARE()
    assert calls == ["init"]
    assert os.environ["RULE_D_OBSERVATION"] == "off"


@pytest.mark.parametrize(
    "var, value",
    [("FEATURE_SET", "2"), ("MATTER_SPLITTER_ENABLED", "1"), ("PARAGRAPH_BREAKS_ENABLED", "1")],
)
def test_prepare_environment_refuses_a_measurement_other_than_v1(monkeypatch, var, value):
    """Item 6: `ProfileCache` calls `feature_vector` bare, so a shell switch would
    change rule D's measurement while the live baseline route stores v1."""
    monkeypatch.setattr(report, "_worker_init", lambda: None)
    monkeypatch.setenv("RULE_D_OBSERVATION", "on")
    for v in MEASUREMENT_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv(var, value)
    with pytest.raises(RuntimeError, match="measurement"):
        _REAL_PREPARE()


def test_spacy_model_reports_a_missing_model(monkeypatch):
    """Item 7: a missing model makes the pipeline fall back to regex rules; record it."""

    class Missing:
        @staticmethod
        def load(name):
            raise OSError(f"[E050] Can't find model '{name}'")

    monkeypatch.setitem(sys.modules, "spacy", Missing)
    assert _REAL_SPACY() == {"name": "en_core_web_sm", "available": False, "version": None}


def test_spacy_model_reports_the_installed_model():
    got = _REAL_SPACY()
    assert got["name"] == "en_core_web_sm" and isinstance(got["available"], bool)
    assert (got["version"] is not None) == got["available"]


# ── Opening (fixtures only; the CLI cannot open yet) ───────────────────────


def fake_observe(text, vec, claimed, peers):
    """A full Observation, prose fields included, as `core.observe` returns one."""
    return core.Observation(
        status="observed",
        index=float(len(text) % 7),
        reads_less_like_student=len(text) % 2 == 0,
        summary="prose " * 40,
        configuration="matched_1200_1200",
        configuration_note="note " * 20,
        threshold=-1.244517,
        components={"character_profile": 0.1, "word_shape_profile": 0.2, "original_features": 0.3},
        reads_like=["a"] * 3,
        reads_less_like=["b"] * 3,
        confidence_note="conf " * 20,
        classmates=len(peers),
        classmate_papers=sum(len(v) for v in peers.values()),
    )


def test_run_rule_d_opened_on_fixtures(existing, monkeypatch):
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    data = json.loads(existing.read_text())
    result = rule_d_study.run_rule_d(data, dry_run=False)
    assert set(result) == {"meta", "rows", "slice_rows", "cut_rows", "verdicts"}
    v = result["verdicts"]
    assert set(v) == {"rule_d", "existing", "official"}
    for column in ("rule_d", "existing"):
        assert "G-A1 genuine_slice" in v[column]
        assert v[column]["G-A1 genuine_slice"]["name"] == "G-A1 genuine_slice"
        for name, res in v[column].items():
            assert res["verdict"] in ("pass", "fail", "uninformative"), name
    # Item 5: the continuity row is G-A1 to G-A5; G-A6 is out of the study (non-goals).
    assert list(v["official"]) == OFFICIAL
    for row in result["rows"] + result["slice_rows"] + result["cut_rows"]:
        assert row["reading"]
        # Item 10: an observation keeps the spec section 8 fields only.
        for o in row["holdout_obs"] + row["impostor_obs"]:
            if o["status"] == "observed":
                assert set(o) == set(OBS_FIELDS)
    json.loads(rule_d_study.dumps(result))  # serialisable


def _boom(*a, **k):
    raise RuntimeError("the verdict code broke")


def test_a_verdict_crash_keeps_every_row(existing, monkeypatch):
    """Item 9: an error in the verdict code after scoring becomes a machinery-error
    result per key, never a lost run."""
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    monkeypatch.setattr(rule_d_study, "verdicts", _boom)
    monkeypatch.setattr(rule_d_study, "_slice_ga1", _boom)
    monkeypatch.setattr(rule_d_study, "adversarial_results_from_rows", _boom)
    data = json.loads(existing.read_text())
    result = rule_d_study.run_rule_d(data, dry_run=False)
    for group in ("rows", "slice_rows", "cut_rows"):
        assert len(result[group]) >= len(data[group]) > 0
    for column in ("rule_d", "existing"):
        got = result["verdicts"][column]
        assert set(got) == set(COUNTING) | {"G-A1 genuine_slice"}
        for name, res in got.items():
            assert res["name"] == name and res["verdict"] == "uninformative"
            assert "the verdict code broke" in res["detail"]["machinery_error"]
            assert res["detail"]["column"] == column
    assert list(result["verdicts"]["official"]) == OFFICIAL
    for res in result["verdicts"]["official"].values():
        assert res["verdict"] == "uninformative" and "broke" in res["detail"]["machinery_error"]
    json.loads(rule_d_study.dumps(result))


def test_one_raising_gate_leaves_the_others(existing, monkeypatch):
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    from validation.adversarial import rule_d_verdicts

    monkeypatch.setattr(rule_d_verdicts, "evaluate_g_a2_imitation", _boom)
    result = rule_d_study.run_rule_d(json.loads(existing.read_text()), dry_run=False)
    for column in ("rule_d", "existing"):
        got = result["verdicts"][column]
        assert got["G-A2 length-matched"]["detail"]["machinery_error"]
        assert got["G-A2 length-matched"]["verdict"] == "uninformative"
        assert "machinery_error" not in got["G-A1 public_authors"]["detail"]


def test_dumps_round_trips_and_keeps_rows_compact():
    result = {
        "meta": {"a": 1, "b": {"c": [1, 2]}},
        "rows": [{"x": 1}, {"x": 2}],
        "slice_rows": [],
        "cut_rows": [{"y": [1]}],
    }
    text = rule_d_study.dumps(result)
    assert json.loads(text) == result
    assert '    {"x":1}' in text and '    {"y":[1]}' in text


# ── The opening through the CLI, on fixtures in a temp clone ───────────────


def _g(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def open_repo(existing, tmp_path, monkeypatch):
    """A temp clone with a bare remote: a base commit B, the code commit C holding
    the existing scorer's JSON (recorded as made at B from a clean tree), and P adding
    the pre-registration that names C. `commit(meta_update)` builds C and P."""
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    remote.mkdir()
    work.mkdir()
    _g(remote, "init", "--bare", "-b", "main")
    _g(work, "init", "-b", "main")
    _g(work, "config", "user.name", "t")
    _g(work, "config", "user.email", "t@example.org")
    _g(work, "remote", "add", "origin", str(remote))
    (work / "code.py").write_text("x = 1\n")
    _g(work, "add", ".")
    _g(work, "commit", "-m", "base")
    base = _g(work, "rev-parse", "HEAD")
    monkeypatch.setattr(rule_d_study, "_repo_root", lambda: work)

    def commit(meta_update=None):
        data = json.loads(existing.read_text())
        data["meta"].update({"commit": base, "dirty": False, **(meta_update or {})})
        (work / "existing.json").write_text(json.dumps(data))
        _g(work, "add", ".")
        _g(work, "commit", "-m", "code")
        c = _g(work, "rev-parse", "HEAD")
        prereg = work / rule_d_opening.PREREG
        prereg.parent.mkdir(parents=True, exist_ok=True)
        prereg.write_text(f"# Prereg\n\n**Code commit:** `{c}`\n")
        _g(work, "add", ".")
        _g(work, "commit", "-m", "prereg")
        _g(work, "push", "-u", "origin", "main")
        return c

    return work, base, commit


def _open_argv(work, out):
    return ["run", "--existing", str(work / "existing.json"), "--out", str(out), "--open"]


def _nothing_logged(work):
    return (
        not (work / rule_d_opening.OPENINGS_LOG).exists()
        and not rule_d_opening.shared_log_path(work).exists()
    )


def test_open_refuses_a_fingerprint_mismatch_and_logs_nothing(open_repo, tmp_path, capsys):
    """Item 1: a refused precondition, not a scoring crash, so no `started` line."""
    work, _, commit = open_repo
    commit({"corpus_fingerprint": "0" * 64})
    out = tmp_path / "study.json"
    assert rule_d_study.main(_open_argv(work, out)) == 2
    err = capsys.readouterr().err
    assert "fingerprint" in err and "nothing was logged" in err
    assert _nothing_logged(work) and not out.exists()


def test_open_refuses_an_admission_mismatch_and_logs_nothing(open_repo, study, tmp_path, capsys):
    work, _, commit = open_repo
    commit()
    a = next(c for c in study if c.kind == "clean" and c.profile.victim_id == "a")
    FakeAdmission.held_map = {tuple(a.profile.baselines): [1]}
    out = tmp_path / "study.json"
    assert rule_d_study.main(_open_argv(work, out)) == 2
    assert "admission" in capsys.readouterr().err
    assert _nothing_logged(work) and not out.exists()


@pytest.mark.parametrize(
    "update, match",
    [
        ({"dirty": True}, "clean tree"),
        ({"commit": "0" * 40}, "ancestor"),
        ({"commit": None}, "no commit"),
    ],
)
def test_open_refuses_an_unverifiable_existing_run(open_repo, tmp_path, capsys, update, match):
    """Item 8: a dirty existing run, or one from a commit that is not C or before it."""
    work, _, commit = open_repo
    commit(update)
    out = tmp_path / "study.json"
    assert rule_d_study.main(_open_argv(work, out)) == 2
    assert match in capsys.readouterr().err
    assert _nothing_logged(work) and not out.exists()


def test_open_end_to_end_on_fixtures(open_repo, tmp_path, monkeypatch):
    work, base, commit = open_repo
    c = commit()
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    out = tmp_path / "study.json"
    assert rule_d_study.main(_open_argv(work, out)) == 0
    head = _g(work, "rev-parse", "HEAD")
    tree = (work / rule_d_opening.OPENINGS_LOG).read_text()
    assert tree == rule_d_opening.shared_log_path(work).read_text()
    assert [line.split("\t")[2:] for line in tree.splitlines()] == [[head, "completed"]]
    data = json.loads(out.read_text())
    assert data["meta"]["code_commit"] == c and data["meta"]["dry_run"] is False
    assert data["meta"]["existing_commit"] == base and data["meta"]["existing_dirty"] is False
    assert list(data["verdicts"]["official"]) == OFFICIAL


def _capture_score(monkeypatch):
    """Record what `score` returned, i.e. what the writer was handed."""
    seen = []
    real = rule_d_study.score

    def spy(prep, *, dry_run):
        seen.append(real(prep, dry_run=dry_run))
        return seen[-1]

    monkeypatch.setattr(rule_d_study, "score", spy)
    return seen


@pytest.mark.parametrize("name", ["study.json.gz", "study.json"])
def test_open_writes_gzip_only_for_a_json_gz_out(open_repo, tmp_path, monkeypatch, name):
    """Ruling R30: an out path ending in `.json.gz` holds the plain writer's exact text,
    gzip-compressed; a plain `.json` out is today's text, uncompressed."""
    work, _, commit = open_repo
    commit()
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    seen = _capture_score(monkeypatch)
    out = tmp_path / name
    assert rule_d_study.main(_open_argv(work, out)) == 0
    (result,) = seen
    plain = rule_d_study.dumps(result)
    raw = out.read_bytes()
    if name.endswith(".gz"):
        assert raw[:2] == b"\x1f\x8b"
        assert gzip.decompress(raw).decode() == plain
        with gzip.open(out, "rt") as f:
            assert json.load(f) == json.loads(plain)
        assert not (tmp_path / "study.json").exists()
    else:
        assert raw.decode() == plain
    lines = (work / rule_d_opening.OPENINGS_LOG).read_text().splitlines()
    assert [line.split("\t")[3] for line in lines] == ["completed"]


def test_gzip_output_is_byte_stable(tmp_path):
    result = {"meta": {"a": 1}, "rows": [{"x": 1}], "slice_rows": [], "cut_rows": []}
    a, b = tmp_path / "a.json.gz", tmp_path / "b.json.gz"
    rule_d_study._write_opened(a, result)
    rule_d_study._write_opened(b, result)
    assert a.read_bytes() == b.read_bytes()
    assert gzip.decompress(a.read_bytes()).decode() == rule_d_study.dumps(result)


def test_the_existing_run_and_the_dry_run_stay_plain_json(existing, tmp_path):
    json.loads(existing.read_text())  # the existing run's writer is untouched
    out = tmp_path / "study.json.gz"
    assert rule_d_study.main(["run", "--existing", str(existing), "--out", str(out)]) == 0
    dry = rule_d_study.dry_path(out)
    assert dry.name == "study.json.gz.dry.json"
    json.loads(dry.read_text())
    assert not out.exists()


def test_open_writes_the_rows_when_the_verdict_code_raises(open_repo, tmp_path, monkeypatch):
    work, _, commit = open_repo
    commit()
    monkeypatch.setattr(rule_d_score.core, "observe", fake_observe)
    monkeypatch.setattr(rule_d_study, "verdicts", _boom)
    out = tmp_path / "study.json"
    assert rule_d_study.main(_open_argv(work, out)) == 0
    data = json.loads(out.read_text())
    assert data["rows"] and data["slice_rows"] and data["cut_rows"]
    lines = (work / rule_d_opening.OPENINGS_LOG).read_text().splitlines()
    assert [line.split("\t")[3] for line in lines] == ["completed"]


# ── The committed record ───────────────────────────────────────────────────

_REPORTS = os.path.join(
    os.path.dirname(__file__), "..", "..", "validation", "adversarial", "reports"
)
# Results a later gate change is known to move (results doc, "After the opening:
# G-A2's new inputs"): their verdicts must still match; every other one in full.
_MOVED_SINCE_OPENING = {
    ("rule_d", "G-A2 length-matched"),
    ("existing", "G-A2 length-matched"),
    ("official", "G-A2"),
}


def test_the_committed_rows_reproduce_the_recorded_verdicts():
    """The study was opened once; its verdicts are a function of its committed rows.
    A change to a reducer or gate that silently moves one of them fails here."""
    with gzip.open(os.path.join(_REPORTS, "2026-11-27_rule_d_study.json.gz"), "rt") as f:
        scored = json.load(f)
    with open(os.path.join(_REPORTS, "2026-11-27_rule_d_study_existing_scorer.json")) as f:
        existing = json.load(f)
    got = json.loads(json.dumps(rule_d_study._verdicts(scored, existing), default=str))
    recorded = scored["verdicts"]
    assert set(got) == set(recorded)
    for column, results in recorded.items():
        assert set(got[column]) == set(results), column
        for key, want in results.items():
            have = got[column][key]
            assert have["verdict"] == want["verdict"], (column, key)
            if (column, key) not in _MOVED_SINCE_OPENING:
                assert have == want, (column, key)
    for column in ("rule_d", "existing"):  # same comparison, new gate wording
        have = got[column]["G-A2 length-matched"]["detail"]
        want = recorded[column]["G-A2 length-matched"]["detail"]
        for field in ("legs", "uninformative_reasons", "victim_bootstrap"):
            assert have.get(field) == want.get(field), (column, field)
