"""scripts/backfill_measurements.py with the FEATURE_SET=3 measurements
("fs3", "fs3+matter+para"): the stored measurement carries today's
``t<text>.b<bounds>`` stamp, ``vector`` never changes, a second run writes
nothing, a stale stamp is measured again, and scoring's plan uses fs3 only
when every past paper carries a current one (ADR-014).

The stale-stamp report is pinned as a known failure: ``_rules_label`` only
names the splitter ("m") and paragraph ("p") parts of a stamp, so the text
("t") and bounds ("b") parts of an fs3 stamp raise KeyError while printing
the report (the write itself has already happened)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from original import measurement as m
from original.constants import FEATURE_DIM
from original.features import feature_flags as ff
from original.features import rules_stamp, text_rules
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository, reset_repository

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "backfill_measurements_fs3", ROOT / "scripts" / "backfill_measurements.py"
)
bf = importlib.util.module_from_spec(_spec)
sys.modules["backfill_measurements_fs3"] = bf  # dataclasses look their module up
_spec.loader.exec_module(bf)

V1 = np.full(FEATURE_DIM, 0.5)


@pytest.fixture
def repo(store_reset):
    reset_repository()
    yield get_repository()
    reset_repository()


@pytest.fixture
def clean_flags(monkeypatch):
    for name in ("FEATURE_SET", "MATTER_SPLITTER_ENABLED", "PARAGRAPH_BREAKS_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _state(sid: str, n: int) -> StudentState:
    st = StudentState(student_id=sid)
    for i in range(n):
        st.add_sample(
            BaselineSample(
                text=f"paper {i}", vector=V1.copy(), provenance="verified", auth_weight=1.0
            )
        )
    return st


class Extract:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, text):
        self.calls.append(ff.current_measurement())
        return np.full(FEATURE_DIM, 0.25)


@pytest.mark.parametrize("measurement", ["fs3", "fs3+matter+para"])
def test_fs3_backfill_stamps_keeps_vector_and_is_idempotent(repo, measurement):
    repo.put(_state("t:a", 3))
    ex = Extract()
    first = bf.backfill(repo, measurement, apply=True, extract=ex)
    assert (first.measured, first.written_students) == (3, 1)
    assert ex.calls == [measurement] * 3
    today = rules_stamp.stamp(measurement)
    assert today.startswith(f"t{text_rules.RULES_VERSION}.b{rules_stamp.bounds_tag()}")
    for s in repo.get("t:a").samples:
        assert np.array_equal(s.vector, V1)
        assert s.extra_vector_rules == {measurement: today}
        assert m.stored_vector(s, measurement) is not None
    ex.calls.clear()
    second = bf.backfill(repo, measurement, apply=True, extract=ex)
    assert (second.measured, second.written_students, second.already) == (0, 0, 3)
    assert ex.calls == []
    assert "already measured as" in "\n".join(second.lines())


def test_stale_fs3_stamp_is_measured_again(repo):
    repo.put(_state("t:a", 2))
    bf.backfill(repo, "fs3", apply=True, extract=Extract())
    st = repo.get("t:a")
    st.samples[0].extra_vector_rules = {"fs3": "t1.b00000000"}
    repo.put(st)
    assert m.stored_vector(repo.get("t:a").samples[0], "fs3") is None
    ex = Extract()
    report = bf.backfill(repo, "fs3", apply=True, extract=ex)
    assert (report.stale, report.measured, report.already) == (1, 1, 1)
    assert ex.calls == ["fs3"]
    s = repo.get("t:a").samples[0]
    assert s.extra_vector_rules == {"fs3": rules_stamp.stamp("fs3")}
    assert np.array_equal(s.vector, V1)


def test_stale_fs3_report_prints(repo):
    repo.put(_state("t:a", 1))
    bf.backfill(repo, "fs3", apply=True, extract=Extract())
    st = repo.get("t:a")
    st.samples[0].extra_vector_rules = {"fs3": "t1.b00000000"}
    repo.put(st)
    report = bf.backfill(repo, "fs3", apply=False, extract=Extract())
    assert report.stale == 1
    text = "\n".join(report.lines())
    assert "text rules" in text and "bounds" in text


def test_scoring_plan_uses_fs3_only_when_every_paper_has_it(repo, clean_flags):
    repo.put(_state("t:a", 3))
    clean_flags.setenv("FEATURE_SET", "3")
    assert m.plan_for(repo.get("t:a")).used == "v1"
    bf.backfill(repo, "fs3", apply=True, extract=Extract())
    plan = m.plan_for(repo.get("t:a"))
    assert plan.used == "fs3" and plan.stamp()["past_papers_measured"] == 3
    st = repo.get("t:a")
    st.add_sample(
        BaselineSample(text="new", vector=V1.copy(), provenance="verified", auth_weight=1.0)
    )
    repo.put(st)
    plan = m.plan_for(repo.get("t:a"))
    assert plan.used == "v1" and "fallback" in plan.stamp()
    clean_flags.delenv("FEATURE_SET")
    assert m.plan_for(repo.get("t:a")).stamp() is None  # default: no stamp at all
