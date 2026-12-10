"""FEATURE_SET=3: a habit with nothing to measure never counts as a difference.

Under an fs3 measurement the extractor puts the bounds midpoint (0.5) in place
of every habit registered in ``features/opportunity.py`` that the paper gave
fewer opportunities than its floor. That value is not a measurement, so:

* the new paper: the scoring route applies the opportunity mask (as if
  OPPORTUNITY_MASK=on) for an fs3 measurement, whatever the flag says;
* the past papers: each fs3 measurement is stored with the habits it could
  not measure (``BaselineSample.extra_unmeasured``), and the measurement view
  leaves them out of that habit's mean and spread
  (``measurement._without_unmeasured``, ``StudentState._unmeasured_rows``).

v1 and fs2 stay exactly as they were.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import run  # repo-root launcher
from original import measurement as m
from original import principal as pr
from original import store
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, RECENCY_DECAY
from original.features import feature_flags as ff
from original.features import part_overrides as po
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository, reset_repository
from original.routers import students_scoring

ROOT = Path(__file__).resolve().parents[1]
app = run.load_legacy_demo_app()
client = TestClient(app)

_SID = "fs3u:student"
# Short, no citations, no "that"/"which", no lists: many fs3 habits have
# nothing to measure.
_TEXT = (
    "The harvest came late this year. Rain fell for nine days. Farmers waited "
    "in barns. Wheat rotted in fields. Prices rose in town. Bakers closed early. "
    "Children stayed home. Roads flooded near the river. Carts stood idle."
)
_IDX = {c: i for i, c in enumerate(ALL_FEATURE_CODES)}


@pytest.fixture
def clean_flags(monkeypatch):
    for name in (
        "FEATURE_SET",
        "MATTER_SPLITTER_ENABLED",
        "PARAGRAPH_BREAKS_ENABLED",
        "PAPER_PROFILE_ENABLED",
        "OPPORTUNITY_MASK",
        "UPLOAD_ALSO_MEASURE",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _new_paper_unmeasured() -> list[str]:
    return m.unmeasured_of(_TEXT, "fs3")


def _past_vectors(n: int = 5) -> list[np.ndarray]:
    """Past papers that really measured every habit the new paper cannot:
    a varying value far from the 0.5 placeholder."""
    rng = np.random.default_rng(23)
    codes = _new_paper_unmeasured()
    out = []
    for i in range(n):
        v = np.clip(rng.normal(0.5, 0.08, FEATURE_DIM), 0.0, 1.0)
        for c in codes:
            v[_IDX[c]] = 0.82 + 0.03 * (i % 3)
        out.append(v)
    return out


def _sample(v1: np.ndarray, fs3: np.ndarray | None, unmeasured=None, **kw) -> BaselineSample:
    extra = {"fs3": fs3} if fs3 is not None else None
    return BaselineSample(
        text=kw.pop("text", "seed sample"),
        vector=v1,
        provenance="instructor_verified",
        auth_weight=1.0,
        extra_vectors=extra,
        extra_vector_rules=m.rules_stamps(extra),
        extra_unmeasured={"fs3": list(unmeasured or [])} if fs3 is not None else None,
        **kw,
    )


@pytest.fixture
def tenant(clean_flags):
    client.post(
        "/tenants",
        json={"tenant_id": "fs3u", "name": "Unmeasured Seminary", "environment": "pilot"},
    )
    state = StudentState(student_id=_SID)
    for i, v in enumerate(_past_vectors()):
        state.add_sample(_sample(np.full(FEATURE_DIM, 0.5) + 0.01 * i, v, text=f"seed sample {i}"))
    get_repository().put(state)
    return pr.mint_principal_token("prof_fs3u", "professor", "fs3u")


@pytest.fixture
def spy(monkeypatch):
    real = students_scoring.quantum_score
    seen = {"real": real}

    def _spy(**kwargs):
        seen["kwargs"] = kwargs
        seen["result"] = real(**kwargs)
        return seen["result"]

    monkeypatch.setattr(students_scoring, "quantum_score", _spy)
    return seen


def _post(token):
    r = client.post(
        f"/students/{_SID}/score",
        json={"text": _TEXT},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _rescore(seen, vector: np.ndarray, **config) -> float:
    kw = dict(seen["kwargs"])
    kw["submission_vector"] = vector
    if config:
        kw["scoring_config"] = dataclasses.replace(kw["scoring_config"], **config)
    with ff.measuring("fs3"):
        return seen["real"](**kw).authorship.deviation_score


# ── The new paper ────────────────────────────────────────────────────────────


def test_fs3_short_paper_unmeasured_habits_do_not_move_the_deviation(tenant, spy, monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")
    body = _post(tenant)
    assert body["measurement"]["used"] == "fs3"
    result = spy["result"]
    # Applied with OPPORTUNITY_MASK unset: under fs3 it is not optional.
    assert spy["kwargs"]["scoring_config"].opportunity_mask == "on"
    assert result.opportunity_mask_applied is True
    unmeasured = set(result.unmeasured_features)
    assert unmeasured and unmeasured <= set(_new_paper_unmeasured())

    vec = np.asarray(spy["kwargs"]["submission_vector"], dtype=np.float64)
    idx = [_IDX[c] for c in unmeasured]
    assert np.allclose(vec[idx], 0.5)  # the extractor's placeholder is in the vector
    state = spy["kwargs"]["state"]
    at_mean = vec.copy()
    at_mean[idx] = state.baseline_mean[idx]
    anywhere = vec.copy()
    anywhere[idx] = 0.03
    d = result.authorship.deviation_score
    assert body["authorship"]["deviation_score"] == pytest.approx(d)
    assert _rescore(spy, at_mean) == pytest.approx(d, abs=1e-12)
    assert _rescore(spy, anywhere) == pytest.approx(d, abs=1e-12)
    # Without the mask the placeholder did count: the fix is what holds it.
    assert _rescore(spy, vec, opportunity_mask="off") > d + 1e-3


def test_fs3_forces_the_mask_even_when_the_flag_says_shadow(tenant, spy, monkeypatch):
    monkeypatch.setenv("FEATURE_SET", "3")
    monkeypatch.setenv("OPPORTUNITY_MASK", "shadow")
    _post(tenant)
    assert spy["result"].opportunity_mask_applied is True
    assert spy["result"].opportunity_mode == "on"


# ── The past papers ──────────────────────────────────────────────────────────


def _view_with_one_unmeasured():
    vectors = _past_vectors(4)
    code = "article_omission_rate"
    j = _IDX[code]
    for i, v in enumerate(vectors):
        v[j] = [0.2, 0.3, 0.5, 0.26][i]
    state = StudentState(student_id="t:a")
    for i, v in enumerate(vectors):
        state.add_sample(_sample(v, v.copy(), [code] if i == 2 else []))
    with ff.measuring("fs3"):
        return m._view(state, "fs3"), vectors, j


def test_past_paper_unmeasured_habit_leaves_its_mean_and_spread():
    view, vectors, j = _view_with_one_unmeasured()
    measured = [0, 1, 3]
    w = np.array([RECENCY_DECAY ** (3 - i) for i in range(4)])
    expected_mean = sum(w[i] * vectors[i][j] for i in measured) / w[measured].sum()
    assert view.baseline_mean[j] == pytest.approx(expected_mean, abs=1e-12)
    vals = np.array([vectors[i][j] for i in measured])
    floor = max(0.005, 0.15 / np.sqrt(3))
    assert view.baseline_std[j] == pytest.approx(max(vals.std(), floor), abs=1e-12)
    # Every other habit is exactly what the plain vectors give.
    plain = StudentState(
        student_id="t:b",
        samples=[_sample(v, None) for v in vectors],
    )
    others = np.arange(FEATURE_DIM) != j
    assert np.array_equal(view.baseline_mean[others], plain.baseline_mean[others])
    assert np.array_equal(view.baseline_std[others], plain.baseline_std[others])
    assert np.array_equal(view.active_feature_mask[others], plain.active_feature_mask[others])


def test_a_habit_measured_in_fewer_than_two_past_papers_is_left_out():
    vectors = _past_vectors(4)
    j = _IDX["article_omission_rate"]
    state = StudentState(student_id="t:a")
    for i, v in enumerate(vectors):
        v[j] = 0.5 if i else 0.3
        state.add_sample(_sample(v, v.copy(), [] if i == 0 else ["article_omission_rate"]))
    view = m._view(state, "fs3")
    assert view.baseline_mean[j] == pytest.approx(0.3)
    assert view.baseline_std[j] == 0.15
    assert not view.active_feature_mask[j]


def test_view_without_unmeasured_habits_is_unchanged():
    vectors = _past_vectors(3)
    state = StudentState(student_id="t:a", samples=[_sample(v, v + 0.01) for v in vectors])
    view = m._view(state, "fs3")
    assert view._unmeasured_rows is None
    for s, v in zip(view.samples, vectors, strict=True):
        assert np.array_equal(s.vector, v + 0.01)


def test_fs3_measurement_without_its_unmeasured_list_is_served_as_missing():
    v = _past_vectors(1)[0]
    s = _sample(v, v.copy())
    assert m.stored_vector(s, "fs3") is not None
    s.extra_unmeasured = None
    assert m.stored_vector(s, "fs3") is None
    assert m.unmeasured_for(s, "fs3") == frozenset()


# ── v1 and fs2 unchanged ─────────────────────────────────────────────────────


@pytest.mark.parametrize("feature_set", [None, "2"])
def test_v1_and_fs2_score_exactly_as_before(tenant, spy, monkeypatch, feature_set):
    if feature_set:
        monkeypatch.setenv("FEATURE_SET", feature_set)
        st = get_repository().get(_SID)
        for s in st.samples:
            s.extra_vectors = {**s.extra_vectors, "fs2": s.extra_vectors["fs3"]}
        get_repository().put(st)
    body = _post(tenant)
    assert body.get("measurement") is None or body["measurement"]["used"] in ("v1", "fs2")
    assert spy["kwargs"]["unmeasured_mask"] is None
    assert spy["kwargs"]["scoring_config"].opportunity_mask == "off"
    assert spy["result"].opportunity_mode is None
    state = spy["kwargs"]["state"]
    assert state._unmeasured_rows is None
    stored = get_repository().get(_SID)
    key = "fs2" if feature_set else None
    for got, s in zip(state.samples, stored.samples, strict=True):
        want = s.extra_vectors[key] if key else s.vector
        assert np.array_equal(got.vector, want)


def test_state_without_rows_computes_spread_as_before():
    vectors = _past_vectors(4)
    state = StudentState(student_id="t:a", samples=[_sample(v, None) for v in vectors])
    V = np.stack(vectors)
    assert np.array_equal(
        state.baseline_std, np.maximum(V.std(axis=0), max(0.005, 0.15 / np.sqrt(4)))
    )


@pytest.mark.parametrize("measurement", ["v1", "fs2", "fs2+matter", "matter+para"])
def test_other_measurements_store_nothing_new(measurement):
    assert m.unmeasured_of(_TEXT, measurement) is None
    assert m.unmeasured_at_upload(_TEXT, {measurement: np.zeros(FEATURE_DIM)}) is None
    assert m.unmeasured_at_upload(_TEXT, None) is None
    s = _sample(np.zeros(FEATURE_DIM), None)
    assert (
        "extra_unmeasured"
        not in json.loads(store._serialize(StudentState("t:a", [s])))["samples"][0]
    )


def test_upload_stores_the_unmeasured_habits_with_an_fs3_measurement():
    got = m.unmeasured_at_upload(_TEXT, {"fs3": np.zeros(FEATURE_DIM)})
    assert got == {"fs3": _new_paper_unmeasured()}
    assert "ibid_usage_rate" in got["fs3"]


# ── Storage: both backends ───────────────────────────────────────────────────


def _stored_state() -> StudentState:
    v = _past_vectors(2)
    choice = po.PartOverride(exclude=((0, 10),))
    text = "Title line\n" + _TEXT
    doc = po.to_stored(
        choice,
        text,
        {"fs3+matter": v[1]},
        {"fs3+matter": ["ibid_usage_rate", "article_omission_rate"]},
    )
    return StudentState(
        "t:a",
        samples=[
            _sample(v[0], v[0].copy(), ["ibid_usage_rate", "catastrophe_index"]),
            _sample(v[1], None, text=text, part_overrides=doc),
        ],
    )


def _check(back: StudentState):
    a, b = back.samples
    assert a.extra_unmeasured == {"fs3": ["catastrophe_index", "ibid_usage_rate"]}
    assert b.extra_unmeasured is None
    assert b.part_overrides["choice_unmeasured"] == {
        "fs3+matter": ["article_omission_rate", "ibid_usage_rate"]
    }


def test_unmeasured_round_trips_through_both_serialisers():
    from original.postgres_repository import PostgresRepository

    state = _stored_state()
    _check(store._deserialize(store._serialize(state)))
    _check(PostgresRepository._doc_to_state(PostgresRepository._state_to_doc(state)))


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def repo(request, store_reset):
    reset_repository()
    if request.param == "sqlite":
        yield get_repository()
    else:
        engine = request.getfixturevalue("postgres_schema")
        from original.db.models.live import LiveBase
        from original.postgres_repository import PostgresRepository

        with engine.begin() as conn:
            for table in reversed(LiveBase.metadata.sorted_tables):
                conn.execute(table.delete())
        yield PostgresRepository()
    reset_repository()


def test_unmeasured_survives_the_repository(repo):
    repo.put(_stored_state())
    _check(repo.get("t:a"))


def test_unknown_codes_are_dropped_on_read():
    s = {"extra_unmeasured": {"fs3": ["ibid_usage_rate", "no_such_habit", 3], "x": "bad"}}
    assert store._extra_unmeasured_from_doc(s) == {"fs3": ["ibid_usage_rate"]}
    assert store._extra_unmeasured_from_doc({}) is None


# ── Choice of parts ──────────────────────────────────────────────────────────


def test_fs3_choice_vector_needs_its_unmeasured_list(monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    state = _stored_state()
    s = state.samples[1]
    s.extra_vectors = {"fs3+matter": np.full(FEATURE_DIM, 0.25)}
    s.extra_vector_rules = m.rules_stamps(s.extra_vectors)
    s.extra_unmeasured = {"fs3+matter": ["ibid_usage_rate"]}
    assert po.choice_vector(s, "fs3+matter") is not None
    assert m.unmeasured_for(s, "fs3+matter") == {"ibid_usage_rate", "article_omission_rate"}
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "0")  # the choice is not served
    assert m.unmeasured_for(s, "fs3+matter") == {"ibid_usage_rate"}
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")
    del s.part_overrides["choice_unmeasured"]
    assert po.choice_vector(s, "fs3+matter") is None
    assert m.unmeasured_for(s, "fs3+matter") == {"ibid_usage_rate"}


# ── Backfill fills it ────────────────────────────────────────────────────────


def _backfill_module():
    spec = importlib.util.spec_from_file_location(
        "backfill_measurements_fs3u", ROOT / "scripts" / "backfill_measurements.py"
    )
    bf = importlib.util.module_from_spec(spec)
    sys.modules["backfill_measurements_fs3u"] = bf
    spec.loader.exec_module(bf)
    return bf


def test_backfill_stores_the_unmeasured_habits(repo, clean_flags):
    bf = _backfill_module()
    st = StudentState("t:a")
    for i in range(3):
        st.add_sample(
            BaselineSample(
                text=_TEXT + f" Note {i}.",
                vector=np.full(FEATURE_DIM, 0.5),
                provenance="verified",
                auth_weight=1.0,
            )
        )
    repo.put(st)
    report = bf.backfill(repo, "fs3", apply=True, extract=lambda t: np.full(FEATURE_DIM, 0.25))
    assert report.measured == 3
    got = repo.get("t:a")
    for s in got.samples:
        assert s.extra_unmeasured == {"fs3": m.unmeasured_of(s.text, "fs3")}
        assert m.stored_vector(s, "fs3") is not None
    # An fs3 measurement stored without its list is measured again.
    got.samples[0].extra_unmeasured = None
    repo.put(got)
    again = bf.backfill(repo, "fs3", apply=True, extract=lambda t: np.full(FEATURE_DIM, 0.25))
    assert (again.stale, again.measured) == (1, 1)
    assert repo.get("t:a").samples[0].extra_unmeasured == {
        "fs3": m.unmeasured_of(_TEXT + " Note 0.", "fs3")
    }
    assert (
        bf.backfill(repo, "fs3", apply=True, extract=lambda t: np.zeros(FEATURE_DIM)).measured == 0
    )


def test_typicality_band_is_withheld_when_past_papers_carry_unmeasured_habits():
    """The leave-one-out reference does not leave unmeasured habits out, so
    under fs3 its band is not comparable and must not be produced."""
    from original.quantum.scoring import ScoringConfig, score

    def _fd(v):
        return dict(zip(ALL_FEATURE_CODES, v.tolist(), strict=True))

    view, vectors, _ = _view_with_one_unmeasured()
    assert view._unmeasured_rows is not None
    cfg = ScoringConfig(typicality_scoring_enabled=True)
    new = vectors[0].copy()
    assert score(view, new, _fd(new), scoring_config=cfg).typicality_band is None
    plain = StudentState(student_id="t:b", samples=[_sample(v, None) for v in vectors])
    assert plain._unmeasured_rows is None
    # Witness: the same paper against the same papers without the rows gets a band.
    assert score(plain, new, _fd(new), scoring_config=cfg).typicality_band is not None
