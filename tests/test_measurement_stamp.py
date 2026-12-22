"""Each past paper says which counters measured it, and the repair script
reaches the database the app uses (R10)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from original import measurement_stamp
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM, TIER17_CODES
from original.features import spacy_model
from original.features.feature_flags import measuring
from original.quantum.state import BaselineSample, StudentState
from original.repository import get_repository, reset_repository

ROOT = Path(__file__).resolve().parent.parent
PINNED = ROOT / "tests" / "data" / "default_counters_pinned.json"
# Read by a sentence encoder when one is installed, so they are not the same
# everywhere; every other default habit is pinned.
MACHINE_DEPENDENT = {
    "semantic_field_dispersion",
    "semantic_centroid_proximity",
    "catastrophe_index",
}

TEXTS = [
    "My grandmother kept bees behind the old barn, and every spring she let me carry the "
    "smoker. I was afraid of them; she was not. \u201cMove slowly,\u201d she said, \u201cand they will "
    "forgive you.\u201d Perhaps they did.\n\nHowever, the year the river rose we lost four hives, "
    "and she did not speak of it until winter. Therefore I learned to wait. What would you "
    "have done? I still do not know (Smith, 2019, p. 4).",
    "The council voted to close the library on Sundays. It was a small decision: nobody "
    "objected, nobody cheered, and the budget was approved in ten minutes. Yet the people who "
    "used it on Sundays were the people who had nowhere else to go. Because they were not at "
    "the meeting, their absence was read as consent.\n\nThis essay argues that silence is not "
    "agreement. First, it shows who was missing. Second, it asks why. In fact, the answer is "
    "simple; it was held at noon, on a Tuesday, when they were at work.",
]


@pytest.fixture(autouse=True)
def _fresh(store_reset):
    reset_repository()
    yield
    reset_repository()


def _default_values() -> list[dict[str, float]]:
    from original.features.pipeline import feature_vector

    with measuring("v1"):
        return [dict(zip(ALL_FEATURE_CODES, map(float, feature_vector(t)), strict=True)) for t in TEXTS]


def test_a_default_counter_that_moves_needs_a_new_version():
    """If this fails, a default habit now counts differently. Raise
    COUNTERS_VERSION in original/measurement_stamp.py and write the new values
    into tests/data/default_counters_pinned.json in the same change, and say so
    in the pull request: stored papers will read as measured by an older
    version until scripts/reextract_baselines.py is run."""
    pinned = json.loads(PINNED.read_text())
    assert pinned["counters"] == measurement_stamp.COUNTERS_VERSION
    installed = measurement_stamp.current_stamp()
    # Another spaCy release (CI takes the newest, the pilot the locked one) must
    # give the same values too, so it is compared, not refused.
    assert pinned["model"] == installed["model"]
    for text_values, expected in zip(_default_values(), pinned["values"], strict=True):
        moved = {
            code: (expected[code], round(value, 6))
            for code, value in text_values.items()
            if code not in MACHINE_DEPENDENT and abs(value - expected[code]) > 1e-4
        }
        assert not moved, f"pinned with spaCy {pinned['spacy']}, have {installed['spacy']}"


def _sample(text="words", value=0.5, rules=None) -> BaselineSample:
    return BaselineSample(
        text=text,
        vector=np.full(FEATURE_DIM, value),
        provenance="verified",
        auth_weight=0.9,
        vector_rules=rules,
    )


def test_a_paper_without_a_stamp_is_unknown_never_current():
    now = measurement_stamp.current_stamp()
    papers = [_sample(), _sample(rules=now), _sample(rules={**now, "counters": 0})]
    papers += [_sample(rules={**now, "model": "en_core_web_sm 3.0.0"}), _sample(rules="junk")]
    assert [measurement_stamp.status(p) for p in papers] == [
        "unknown",
        "current",
        "older",
        "older",
        "unknown",
    ]
    assert measurement_stamp.counts(papers) == {"current": 1, "older": 2, "unknown": 2}


def test_a_package_that_is_not_installed_is_named_missing():
    assert measurement_stamp._installed("no-such-package-here") == "missing"


def test_every_new_paper_is_stamped_and_the_page_is_told(live_client):
    sid = "stamp-new"
    one = live_client.post(f"/students/{sid}/baseline", json={"text": TEXTS[0]})
    assert one.status_code == 200, one.text
    two = live_client.post(
        f"/students/{sid}/baseline/upload-batch",
        files=[("files", ("council.txt", TEXTS[1].encode(), "text/plain"))],
    )
    assert two.json()["imported"] == 1
    repo = get_repository()
    state = repo.get(sid)
    assert [s.vector_rules for s in state.samples] == [measurement_stamp.current_stamp()] * 2
    state.samples[0].vector_rules = None
    repo.put(state)
    body = live_client.get(f"/students/{sid}").json()
    assert body["measured_by"] == {"current": 1, "older": 0, "unknown": 1}


# ── scripts/reextract_baselines.py ───────────────────────────────────────────


def _script():
    spec = importlib.util.spec_from_file_location(
        "reextract_baselines", ROOT / "scripts" / "reextract_baselines.py"
    )
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _broken(repo, sid="t:a", text=TEXTS[0]):
    """A paper stored with wrong values, and typing habits measured at the time."""
    sample = _sample(text, 0.123)
    sample.vector[[ALL_FEATURE_CODES.index(c) for c in TIER17_CODES]] = 0.7
    repo.put(StudentState(sid, samples=[sample, _sample("", 0.2)]))


def check_repair(repo, capsys):
    """Shared with the Postgres test below."""
    script = _script()
    _broken(repo)
    assert script.main([]) == 0
    out = capsys.readouterr().out
    assert "dry run: nothing is written" in out and "papers written: 0" in out
    assert "at least one habit that moves: 1" in out and "mean_sentence_length: 1" in out
    assert TEXTS[0][:20] not in out
    assert repo.get("t:a").samples[0].vector[0] == pytest.approx(0.123)

    assert script.main(["--apply", "--confirm", "v1"]) == 0
    assert "papers written: 1" in capsys.readouterr().out
    fixed, empty = repo.get("t:a").samples
    expected = _default_values()[0]
    for k, code in enumerate(ALL_FEATURE_CODES):
        want = 0.7 if code in TIER17_CODES else expected[code]
        assert fixed.vector[k] == pytest.approx(want), code
    assert fixed.vector_rules == measurement_stamp.current_stamp()
    assert empty.vector_rules is None and empty.vector[0] == pytest.approx(0.2)

    saves = []
    real = type(repo).update_state
    repo.update_state = lambda sid, change: saves.append(sid) or real(repo, sid, change)
    try:
        assert script.main(["--apply", "--confirm", "v1"]) == 0
    finally:
        del repo.update_state
    assert saves == [] and "papers written: 0" in capsys.readouterr().out


def test_the_script_repairs_a_broken_measurement(capsys):
    check_repair(get_repository(), capsys)


@pytest.mark.postgres
def test_the_script_repairs_it_on_postgres_too(postgres_available, monkeypatch, capsys):
    if not postgres_available:
        pytest.skip("no Postgres")
    from original.db import postgres_session
    from original.db.models.live import LiveBase

    LiveBase.metadata.create_all(bind=postgres_session.get_engine())
    monkeypatch.setenv("REPO_BACKEND", "postgres")
    reset_repository()
    repo = get_repository()
    for sid in repo.list_ids():
        repo.delete_student(sid)
    try:
        check_repair(repo, capsys)
    finally:
        repo.delete_student("t:a")


def test_right_values_without_a_stamp_only_get_the_stamp(capsys):
    from original.features.pipeline import feature_vector

    script, repo = _script(), get_repository()
    with measuring("v1"):
        vector = feature_vector(TEXTS[1])
    repo.put(StudentState("t:b", samples=[_sample(TEXTS[1])]))
    state = repo.get("t:b")
    state.samples[0].vector = vector
    repo.put(state)
    report = script.reextract(repo, apply=True, student="t:b", extract=feature_vector)
    assert (report.moved, report.stamped, report.written) == (0, 1, 1)
    after = repo.get("t:b").samples[0]
    assert after.vector_rules == measurement_stamp.current_stamp()
    assert np.array_equal(after.vector, vector)


def test_papers_that_change_or_fail_are_reported_and_left_alone(capsys):
    script, repo = _script(), get_repository()
    repo.put(StudentState("t:c", samples=[_sample("one"), _sample("two"), _sample("three")]))
    repo.put(StudentState("t:d", samples=[_sample("four")]))
    repo.put(StudentState("t:e", samples=[_sample("five"), _sample("six")]))

    def extract(text):
        if text == "one":  # someone removes the last paper and edits the second
            state = repo.get("t:c")
            state.samples = [state.samples[0], _sample("two, again")]
            repo.put(state)
        if text == "four":
            repo.delete_student("t:d")
        if text == "five":
            raise RuntimeError("cannot read")
        return np.zeros(3) if text == "six" else np.full(FEATURE_DIM, 0.9)

    report = script.reextract(repo, apply=True, extract=extract)
    assert report.written == 1 and repo.get("t:c").samples[0].vector[0] == pytest.approx(0.9)
    assert report.changed == ["t:c#1", "t:c#2", "t:d"]
    assert report.failed == ["t:e#0 (RuntimeError)", "t:e#1 (ValueError)"]
    assert repo.get("t:d") is None
    text = "\n".join(report.lines())
    assert "could not be measured: t:e#0" in text and "left alone: t:c#1" in text


def test_the_script_never_reports_success_having_read_nothing(monkeypatch, capsys):
    script = _script()
    assert script.main([]) == 2
    assert script.main(["--student", "t:nobody"]) == 2
    assert "No students were found" in capsys.readouterr().out
    get_repository().put(StudentState("t:a", samples=[_sample("one")]))
    monkeypatch.setattr(spacy_model, "language_model_ready", lambda: False)
    assert script.main(["--apply", "--confirm", "v1"]) == 2
    assert "did not load" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv", [["--apply"], ["--apply", "--confirm", "yes"], ["--apply", "--dry-run"]]
)
def test_writing_needs_the_confirm_word(argv):
    with pytest.raises(SystemExit) as stop:
        _script().main(argv)
    assert stop.value.code == 2


def test_the_script_exits_one_when_something_was_left_undone(monkeypatch):
    from original.features import pipeline

    get_repository().put(StudentState("t:a", samples=[_sample("one")]))

    def boom(_):
        raise RuntimeError

    monkeypatch.setattr(pipeline, "feature_vector", boom)
    assert _script().main([]) == 1
