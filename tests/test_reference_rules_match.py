"""The numbers set from measured papers must be rebuilt when counting changes.

Three things were worked out from papers measured under the repaired counters
(FEATURE_SET=3): the 0-1 bounds, the action cut points and the habit
reference. Each says which counting rules (``text_rules.RULES_VERSION``) it
was built on, and the last two which bounds. This test fails when one of them
no longer matches today's rules, unless the mismatch is written down below.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from original.features import norm_v3, text_rules
from original.quantum import fs3_thresholds
from original.quantum import habit_weights as hw

DATA = Path(__file__).resolve().parents[1] / "original" / "data"

#: KNOWN DEBT, to be paid in session 2 of the 2026-12-22 fix plan: PR 412
#: raised the rules to 4 and the answer-key repairs of 2026-12-23 to 5; neither
#: rebuilt the three. All three were built on rules 2 (2026-12-10; the habit
#: reference 2026-12-17, on a branch that did not yet have rules 3).
#: Harmless while FEATURE_SET=3 is off. Do NOT
#: edit this to go green after another rules change: rebuild, then empty it.
KNOWN_DEBT = {
    "fs3 bounds": {"built on rules": 2, "rules today": 5},
    "fs3 cut points": {"built on rules": 2, "rules today": 5},
    "fs3 habit reference": {"built on rules": 2, "rules today": 5},
}


def _provenance(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))["provenance"]


def built_on() -> dict[str, int]:
    return {
        "fs3 bounds": _provenance("norm_bounds_fs3.json")["rules_version"],
        "fs3 cut points": fs3_thresholds.BUILT_ON_RULES_VERSION,
        "fs3 habit reference": _provenance("habit_reference_fs3_v1.json")["rules_version"],
    }


def _mismatches() -> dict[str, dict[str, int]]:
    today = text_rules.RULES_VERSION
    return {
        name: {"built on rules": built, "rules today": today}
        for name, built in built_on().items()
        if built != today
    }


def test_every_reference_was_built_on_todays_rules_or_is_named_debt():
    assert _mismatches() == KNOWN_DEBT


def test_another_rules_change_is_caught(monkeypatch):
    monkeypatch.setattr(text_rules, "RULES_VERSION", text_rules.RULES_VERSION + 1)
    assert _mismatches() != KNOWN_DEBT


def test_cut_points_and_reference_were_built_on_todays_bounds():
    """Both sit on the bounds' scale, so new bounds mean new ones of these."""
    today = norm_v3.bounds_digest()
    assert fs3_thresholds.BUILT_ON_BOUNDS_DIGEST == today
    assert _provenance("habit_reference_fs3_v1.json")["bounds_digest"] == today


# ── The loader ───────────────────────────────────────────────────────────────


@pytest.fixture
def no_override(monkeypatch):
    monkeypatch.delenv("HABIT_REFERENCE_PATH", raising=False)
    hw._warn_stale.cache_clear()


def test_a_reference_built_on_other_rules_is_not_used(no_override, caplog):
    assert "fs3 habit reference" in KNOWN_DEBT  # drop this test's premise with the debt
    with caplog.at_level(logging.WARNING, logger=hw.__name__):
        assert hw.load_reference("fs3") is None
        assert hw.habit_weight_factor("fs3+matter+para+quote") is None
    assert len(caplog.records) == 1 and "until you rebuild it" in caplog.text


def test_a_reference_built_on_todays_rules_is_used(no_override, monkeypatch):
    built = built_on()["fs3 habit reference"]
    monkeypatch.setattr(text_rules, "RULES_VERSION", built)
    assert hw.load_reference("fs3")["measurement"] == "fs3"


def test_a_reference_built_on_other_bounds_is_not_used(no_override, monkeypatch):
    monkeypatch.setattr(text_rules, "RULES_VERSION", built_on()["fs3 habit reference"])
    monkeypatch.setattr(norm_v3, "bounds_digest", lambda: "other")
    assert hw.load_reference("fs3") is None


def test_the_live_reference_does_not_depend_on_the_repaired_rules(no_override, monkeypatch):
    before = hw.habit_weight_factor("v1")
    monkeypatch.setattr(text_rules, "RULES_VERSION", 99)
    after = hw.habit_weight_factor("v1")
    assert before is not None and (before == after).all()


@pytest.mark.parametrize("stated,used", [(None, True), (1, False)])
def test_a_file_named_by_hand_is_used_unless_it_names_other_rules(
    no_override, tmp_path, monkeypatch, stated, used
):
    """The studies fit a reference on the spot and pass it by path."""
    ref = json.loads((DATA / "habit_reference_fs3_v1.json").read_text(encoding="utf-8"))
    ref["provenance"] = {} if stated is None else {"rules_version": stated}
    path = tmp_path / f"ref_{stated}.json"
    path.write_text(json.dumps(ref), encoding="utf-8")
    monkeypatch.setenv("HABIT_REFERENCE_PATH", str(path))
    assert (hw.load_reference("fs3") is not None) is used
