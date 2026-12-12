"""original/steady_habits.py and the steady-habits study's pure helpers."""

from __future__ import annotations

import json

import numpy as np
import pytest

from original import steady_habits as sh
from original.constants import ALL_FEATURE_CODES, FEATURE_DIM


@pytest.fixture(autouse=True)
def _fresh_cache():
    sh._load.cache_clear()
    yield
    sh._load.cache_clear()


def _write(tmp_path, monkeypatch, data) -> None:
    p = tmp_path / "steady.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("STEADY_HABITS_PATH", str(p))


def _good() -> dict:
    return {
        "codes": list(ALL_FEATURE_CODES),
        "steady": [],
        "steadiest": ["comma_rate", "avg_word_length"],
        "not_safe": {"contraction_rate": "moves with genre"},
        "factor": [1.0] * FEATURE_DIM,
    }


class TestCommittedData:
    def test_loads_and_lists_are_habits(self):
        d = sh.load()
        assert d is not None
        st = sh.steady_habits()
        assert st and st <= set(ALL_FEATURE_CODES)
        assert not st & set(sh.not_safe_habits())

    def test_preregistered_rule_found_none(self):
        assert sh.preregistered_steady() == frozenset()

    def test_steadiest_are_compared_habits(self):
        from original.evidence import feature_info

        info = feature_info()
        assert all(info[c]["kind"] == "measured" for c in sh.steady_habits())

    def test_factor_shape_and_bounds(self):
        f = sh.steadiness_factor()
        assert f is not None and f.shape == (FEATURE_DIM,)
        assert np.all((f >= 0.25 - 1e-9) & (f <= 2.0 + 1e-9))

    def test_reasons_are_plain(self):
        allowed = {
            "moves with genre",
            "pushed one way on short papers",
            "too noisy on short papers",
        }
        assert set(sh.not_safe_habits().values()) <= allowed


class TestFailClosed:
    def test_other_measurement_abstains(self):
        assert sh.steady_habits("fs3") == frozenset()
        assert sh.not_safe_habits("fs3") == {}
        assert sh.steadiness_factor("fs3") is None

    def test_missing_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("STEADY_HABITS_PATH", str(tmp_path / "nope.json"))
        assert sh.load() is None
        assert sh.steady_habits() == frozenset()
        assert sh.preregistered_steady() == frozenset()
        assert sh.not_safe_habits() == {}
        assert sh.steadiness_factor() is None

    def test_not_json(self, tmp_path, monkeypatch):
        p = tmp_path / "bad.json"
        p.write_text("{", encoding="utf-8")
        monkeypatch.setenv("STEADY_HABITS_PATH", str(p))
        assert sh.load() is None

    def test_good_override(self, tmp_path, monkeypatch):
        _write(tmp_path, monkeypatch, _good())
        assert sh.steady_habits() == {"comma_rate", "avg_word_length"}
        assert sh.not_safe_habits() == {"contraction_rate": "moves with genre"}

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda d: d.update(codes=list(reversed(d["codes"]))),
            lambda d: d.update(steadiest=["not_a_habit"]),
            lambda d: d.update(steady="comma_rate"),
            lambda d: d.update(not_safe=["comma_rate"]),
            lambda d: d.update(not_safe={"comma_rate": 1}),
            lambda d: d.update(factor=[1.0] * (FEATURE_DIM - 1)),
            lambda d: d.update(factor=[True] * FEATURE_DIM),
            lambda d: d.update(factor=[0.0] * FEATURE_DIM),
            lambda d: d.update(factor="x"),
        ],
    )
    def test_malformed_is_none(self, tmp_path, monkeypatch, mutate):
        d = _good()
        mutate(d)
        _write(tmp_path, monkeypatch, d)
        assert sh.load() is None

    def test_not_a_dict(self, tmp_path, monkeypatch):
        _write(tmp_path, monkeypatch, [1, 2])
        assert sh.load() is None


class TestStudyHelpers:
    def test_pieces_cut_at_size(self):
        from validation.steady_habits.pools import pieces

        para = " ".join(["word."] * 100)
        out = pieces(["\n\n".join([para] * 40)], size=1000)
        assert len(out) == 4
        assert all(len(p.split()) == 1000 for p in out)

    def test_pieces_split_long_paragraph(self):
        from validation.steady_habits.pools import pieces

        out = pieces([" ".join(["One two three four."] * 600)], size=1000)
        assert len(out) == 2 and all(len(p.split()) >= 1000 for p in out)

    def test_pieces_drop_short_tail(self):
        from validation.steady_habits.pools import pieces

        out = pieces(["a " * 1000, "b " * 100], size=1000)
        assert len(out) == 1

    def test_excerpt_ends_at_sentence(self):
        from validation.steady_habits.pools import excerpt

        text = "\n\n".join(["Alpha beta gamma delta epsilon. " * 10] * 5)
        ex = excerpt(text, 120)
        n = len(ex.split())
        assert 120 <= n <= 125 and ex.endswith(".")
        assert excerpt("too short.", 50) is None

    def test_half_is_stable(self):
        from validation.steady_habits.pools import half

        assert half("chesterton") == half("chesterton")
        assert {half(f"w{i}") for i in range(20)} == {0, 1}

    def test_factor_from_median_one(self):
        from validation.steady_habits.study import factor_from

        r = np.zeros(FEATURE_DIM)
        idx = [0, 1, 2]
        r[idx] = [0.1, 1.0, 10.0]
        f = factor_from(r, idx)
        assert f[1] == pytest.approx(1.0)
        assert f[0] < 1 < f[2]
        assert np.all(f[3:] == 1.0)

    def test_genre_shift_removes_noise(self):
        from validation.steady_habits.study import _genre_shift

        rng = np.random.default_rng(0)
        X = rng.normal(0, 1, size=(400, 2))
        X[200:, 1] += 3.0  # the second genre moves habit 1 only
        writer = np.array([f"w{i // 20}" for i in range(200)] * 2)
        home = np.array([True] * 200 + [False] * 200)
        g2, n = _genre_shift(X, writer, None, home, np.arange(400))
        assert n == 10
        assert abs(g2[0]) < 0.5 and g2[1] == pytest.approx(9.0, abs=1.5)
