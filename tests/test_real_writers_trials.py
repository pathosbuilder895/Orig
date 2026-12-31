"""Trial builder and metrics for the real-writer test. Made-up strings, no corpus."""

from __future__ import annotations

import hashlib

import pytest

from validation.real_writers.trials import Doc, build_trials, metrics


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _docs(sizes: dict[str, tuple[str, int]]) -> list[Doc]:
    return [
        Doc(writer=w, group=g, doc_id=f"{w}-{k}", text=f"made up text {w} {k}")
        for w, (g, n) in sizes.items()
        for k in range(n)
    ]


SIZES = {
    "a": ("teen", 4),
    "b": ("teen", 6),
    "c": ("teen", 9),
    "d": ("adult", 4),
    "e": ("adult", 5),
    "f": ("adult", 7),
    "few": ("teen", 3),
}
DOCS = _docs(SIZES)
ELIGIBLE = set(SIZES) - {"few"}
OWNER = {d.doc_id: d.writer for d in DOCS}


def test_deterministic_and_input_order_does_not_matter():
    first = build_trials(DOCS, seed="s")
    assert first == build_trials(DOCS, seed="s")
    assert first == build_trials(list(reversed(DOCS)), seed="s")
    assert first != build_trials(DOCS, seed="another")


def test_one_own_and_one_other_trial_per_eligible_writer():
    trials = build_trials(DOCS, seed="s")
    assert sorted((t.claimed, t.kind) for t in trials) == sorted(
        (w, k) for w in ELIGIBLE for k in ("own", "other")
    )
    for t in trials:
        assert (t.true_writer == t.claimed) == (t.kind == "own")
        assert OWNER[t.new] == t.true_writer
        assert all(OWNER[i] == t.claimed for i in t.past)


def test_past_and_new_follow_the_hash_order():
    trials = build_trials(DOCS, seed="s")
    for t in trials:
        ordered = sorted((i for i, w in OWNER.items() if w == t.claimed), key=lambda i: _h("s" + i))
        assert t.past == tuple(ordered[1 : 1 + min(5, len(ordered) - 1)])
        assert t.new not in t.past
        assert 3 <= len(t.past) <= 5
        if t.kind == "own":
            assert t.new == ordered[0]


def test_other_writer_is_same_group_first_by_hash():
    group = {w: g for w, (g, _) in SIZES.items()}
    for t in build_trials(DOCS, seed="s"):
        assert t.group == group[t.claimed] == group[t.true_writer]
        if t.kind == "other":
            pool = [w for w in ELIGIBLE if w != t.claimed and group[w] == t.group]
            assert t.true_writer == min(pool, key=lambda w: _h("s" + t.claimed + w))
            theirs = [i for i, w in OWNER.items() if w == t.true_writer]
            assert t.new == min(theirs, key=lambda i: _h("s" + i))


def test_mates_are_same_group_others_in_hash_order():
    docs = _docs({f"w{k}": ("teen", 4) for k in range(8)} | {"z": ("adult", 4), "y": ("adult", 4)})
    for t in build_trials(docs, seed="s", classmates=3):
        if t.group != "teen":
            continue
        pool = [f"w{k}" for k in range(8) if f"w{k}" not in (t.claimed, t.true_writer)]
        assert t.mates == tuple(sorted(pool, key=lambda w: _h("sk" + t.claimed + w))[:3])


def test_writers_with_too_few_docs_are_skipped_everywhere():
    for t in build_trials(DOCS, seed="s"):
        assert "few" not in (t.claimed, t.true_writer, *t.mates)


def test_writer_alone_in_group_gets_no_trial():
    docs = _docs({"a": ("teen", 4), "b": ("teen", 4), "solo": ("adult", 4)})
    assert {t.claimed for t in build_trials(docs, seed="s")} == {"a", "b"}


def test_past_limits_are_parameters():
    trials = build_trials(DOCS, seed="s", past_min=5, past_max=5)
    # f has 7 docs but no eligible adult peer (d has 4, e has 5).
    assert {t.claimed for t in trials} == {"b", "c"}
    assert all(len(t.past) == 5 for t in trials)


def _records(kind: str, flags: dict[str, list]) -> list[dict]:
    return [{"claimed": w, "kind": kind, "flagged": f} for w, fs in flags.items() for f in fs]


def test_metrics_on_hand_built_records():
    records = _records("own", {"a": [False], "b": [False], "c": [False], "d": [True], "e": [None]})
    records += _records("other", {"a": [True], "b": [True], "c": [False], "d": [None], "e": [None]})
    out = metrics(records)
    assert (out["own"]["n"], out["own"]["n_refused"]) == (5, 1)
    assert (out["other"]["n"], out["other"]["n_refused"]) == (5, 2)
    assert out["own"]["rate"] == pytest.approx(0.75)
    assert out["other"]["rate"] == pytest.approx(2 / 3)
    for kind in ("own", "other"):
        low, high = out[kind]["interval"]
        assert 0.0 <= low <= out[kind]["rate"] <= high <= 1.0
        assert low < high
    assert out["meets_goal"] is False
    assert metrics(records) == out
    assert metrics(list(reversed(records))) == out


def test_meets_goal_needs_both_rates_at_ninety():
    own = _records("own", {f"w{k}": [k == 0] for k in range(10)})
    other = _records("other", {f"w{k}": [k != 0] for k in range(10)})
    assert metrics(own + other)["meets_goal"] is True
    worse = _records("other", {f"w{k}": [k > 1] for k in range(10)})
    assert metrics(own + worse)["meets_goal"] is False


def test_interval_resamples_writers_not_papers():
    # One writer's ten papers move together, so the interval spans all or nothing.
    out = metrics(_records("own", {"a": [False] * 10, "b": [True] * 10}))
    assert out["own"]["interval"] == (0.0, 1.0)


def test_side_with_nothing_scored_is_not_a_pass():
    out = metrics(_records("own", {"a": [False]}) + _records("other", {"a": [None]}))
    assert out["other"]["rate"] is None
    assert out["other"]["interval"] is None
    assert out["meets_goal"] is False
