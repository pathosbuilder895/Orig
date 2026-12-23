"""The shadow repository copies a finished change; it never runs the change twice (R7)."""

from __future__ import annotations

import numpy as np
import pytest

from original.constants import FEATURE_DIM
from original.quantum.state import BaselineSample, StudentState
from original.repository import ShadowRepository
from original.store import StudentRemovedError


class Memory:
    def __init__(self):
        self.rows: dict[str, StudentState] = {}

    def get(self, sid):
        return self.rows.get(sid)

    def put(self, state):
        self.rows[state.student_id] = state

    def update_state(self, sid, change):
        if sid not in self.rows:
            raise StudentRemovedError(sid)
        change(self.rows[sid])
        return self.rows[sid]


def _add(state):
    state.add_sample(BaselineSample("text", np.full(FEATURE_DIM, 0.5), "verified", 0.9))


def test_the_change_runs_once_and_the_result_is_copied():
    primary, shadow = Memory(), Memory()
    primary.put(StudentState("t:a"))
    calls = []

    def change(state):
        calls.append(1)
        _add(state)

    out = ShadowRepository(primary, shadow).update_state("t:a", change)
    assert calls == [1] and len(out.samples) == 1
    assert len(shadow.get("t:a").samples) == 1


def test_an_erased_student_reaches_neither_copy():
    primary, shadow = Memory(), Memory()
    repo = ShadowRepository(primary, shadow)
    with pytest.raises(StudentRemovedError):
        repo.update_state("t:a", _add)
    assert not primary.rows and not shadow.rows

    # Erased just after the primary's save: not copied.
    primary.put(StudentState("t:a"))
    real = primary.update_state

    def then_erase(sid, change):
        state = real(sid, change)
        del primary.rows[sid]
        return state

    primary.update_state = then_erase
    repo.update_state("t:a", _add)
    assert not shadow.rows


def test_a_shadow_that_fails_does_not_fail_the_save(caplog):
    primary, shadow = Memory(), Memory()
    primary.put(StudentState("t:a"))

    def boom(state):
        raise RuntimeError("shadow down")

    shadow.put = boom
    assert len(ShadowRepository(primary, shadow).update_state("t:a", _add).samples) == 1
    assert "REPO_SHADOW divergence" in caplog.text
