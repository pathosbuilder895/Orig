"""The weekly calibration battery measures without the report-only extras.

Rule D, the staff evidence and the preliminary score are on by default and
never change a score or an action, but rule D reads every student in the
workspace on each scoring request. The battery puts hundreds of made-up
students in one workspace, so each request got slower than the last and the
G5 leg was killed by its time limit (four red weekly runs in a row to
2026-12-21). ``run_all()`` turns the three off and puts them back.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from original import class_reading, evidence, rule_d
from validation import calibration_gate as cg

REPO_ROOT = Path(__file__).resolve().parents[1]
BATTERY = REPO_ROOT / ".github" / "workflows" / "calibration-battery.yml"


def _seen() -> dict:
    """What the scoring route's own readers say right now."""
    return {
        "rule_d": rule_d.mode(),
        "class_reading": class_reading.mode(),
        "evidence": evidence.evidence_enabled(),
        "preliminary": evidence.preliminary_enabled(),
    }


ALL_OFF = {"rule_d": "off", "class_reading": "off", "evidence": False, "preliminary": False}


@pytest.fixture(autouse=True)
def _keep_typicality(monkeypatch):
    # _run_all_gates sets this one and leaves it; restored here for other tests.
    monkeypatch.setenv("TYPICALITY_SCORING", "0")


def _record_g2(monkeypatch) -> list[dict]:
    seen: list[dict] = []

    def fake(client):
        seen.append(_seen())
        return [0.5] * 5, [0.1] * 5, 0

    monkeypatch.setattr(cg, "_compute_g2_q_values", fake)
    return seen


def test_extras_are_off_inside_a_leg_and_unset_again_after(monkeypatch):
    for key in cg.REPORT_ONLY_OFF:
        monkeypatch.delenv(key, raising=False)
    before = _seen()
    assert before == {"rule_d": "on", "class_reading": "on", "evidence": True, "preliminary": True}
    seen = _record_g2(monkeypatch)

    results = cg.run_all(only={"G2"})

    assert [r.name for r in results] == ["G2"]
    assert seen == [ALL_OFF]
    assert not set(cg.REPORT_ONLY_OFF) & set(os.environ)
    assert _seen() == before


def test_a_callers_own_settings_come_back_even_when_the_run_crashes(monkeypatch):
    monkeypatch.setenv("RULE_D_OBSERVATION", "shadow")
    monkeypatch.setenv("EVIDENCE_PASSAGES_ENABLED", "1")
    monkeypatch.setenv("PRELIMINARY_SCORE_ENABLED", "yes")
    seen = []

    def boom(only):
        seen.append(_seen())
        raise RuntimeError("leg crashed")

    monkeypatch.setattr(cg, "_run_all_gates", boom)
    with pytest.raises(RuntimeError, match="leg crashed"):
        cg.run_all(only={"G2"})

    assert seen == [ALL_OFF]
    assert os.environ["RULE_D_OBSERVATION"] == "shadow"
    assert os.environ["EVIDENCE_PASSAGES_ENABLED"] == "1"
    assert os.environ["PRELIMINARY_SCORE_ENABLED"] == "yes"


def test_pilot_path_legs_keep_their_own_settings_and_hand_back_the_batterys(monkeypatch):
    """G9 and G9P set typicality off and the drift gate advisory on top; the
    battery's own values are back when they finish."""
    monkeypatch.setenv("DRIFT_GATE", "hold")
    seen = []

    def fake(only):
        os.environ["TYPICALITY_SCORING"] = "1"
        with cg._pilot_path_env():
            seen.append((os.environ["TYPICALITY_SCORING"], os.environ["DRIFT_GATE"], _seen()))
        seen.append((os.environ["TYPICALITY_SCORING"], os.environ["DRIFT_GATE"], _seen()))
        return []

    monkeypatch.setattr(cg, "_run_all_gates", fake)
    cg.run_all()
    assert seen == [("0", "advisory", ALL_OFF), ("1", "hold", ALL_OFF)]


def _workflow_line(key: str) -> str:
    lines = [ln.strip() for ln in BATTERY.read_text().splitlines()]
    (found,) = [ln for ln in lines if ln.startswith(f"{key}:")]
    return found.split(":", 1)[1].strip().strip('"')


def test_the_weekly_workflow_sets_the_same_values():
    for key, value in cg.REPORT_ONLY_OFF.items():
        assert _workflow_line(key) == value


def test_the_weekly_workflow_never_restores_measurements_of_other_code():
    """A restore key without the code hash hands the run any older cache."""
    keys = [
        ln.strip()
        for ln in BATTERY.read_text().splitlines()
        if ln.strip().removeprefix("key: ").startswith("calibration-vectors-")
    ]
    assert len(keys) == 2  # the key itself, and one restore key
    assert all("hashFiles(" in k for k in keys), keys
    inputs = [k[k.index("hashFiles(") : k.index(") }}")] for k in keys]
    assert inputs[0] == inputs[1]
    for source in (
        "original/constants.py",
        "original/features/**",
        "original/tension_arc.py",
        "original/data/word_frequencies.json",
    ):
        assert f"'{source}'" in inputs[0]
