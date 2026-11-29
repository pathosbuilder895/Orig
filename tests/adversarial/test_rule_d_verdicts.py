"""Both columns' verdicts for the rule D adversarial study (hand-built rows only)."""

from __future__ import annotations

import pytest

from validation.adversarial import report, rule_d_verdicts
from validation.adversarial.rule_d_classes import READINGS
from validation.adversarial.rule_d_verdicts import (
    COUNTING,
    as_clean,
    both_readings,
    downgrade_if_mostly_inconclusive,
    ga5_rule_d,
    verdicts,
    victim_bootstrap,
)
from validation.calibration_gate import (
    GateResult,
    _ga_rate_leg,
    _ga_result,
    evaluate_g_a5_sigma_inflation,
)

REPS = 50  # bootstrap reps in tests: enough to exercise the path, fast


def _row(
    kind,
    *,
    n=3,
    victim="v",
    corpus="public_authors",
    reading="classmate_essay",
    holdout_actions=(),
    holdout_scores=None,
    impostor_actions=(),
    impostor_scores=None,
    holdout_inconclusive=0,
    inconclusive=(),
    leaked=(),
    **over,
):
    """A row in the harness schema. `reading=None` gives an existing-scorer row (no
    reading, no obs lists); otherwise a rule D row whose obs lists match its actions."""
    h_act = list(holdout_actions)
    h_sc = [0.1] * len(h_act) if holdout_scores is None else list(holdout_scores)
    i_act = list(impostor_actions)
    i_sc = [0.9] * len(i_act) if impostor_scores is None else list(impostor_scores)
    in_base = sorted(set(inconclusive) | set(leaked))
    row = {
        "corpus": corpus,
        "kind": kind,
        "n": n,
        "victim_id": victim,
        "injected_indices": [],
        "impostor_in_baseline": in_base,
        "n_baseline_docs": n,
        "held_baseline_indices": [],
        "scoring_refused": False,
        "mean_baseline_std": 0.1,
        "holdout_actions": h_act,
        "holdout_scores": h_sc,
        "impostor_actions": i_act,
        "impostor_scores": i_sc,
    }
    if reading is not None:

        def status(i):
            return "leaked" if i in leaked else "inconclusive" if i in inconclusive else "observed"

        row.update(
            reading=reading,
            holdout_obs=[{"status": "observed"} for _ in h_act]
            + [{"status": "inconclusive", "reason": "r"} for _ in range(holdout_inconclusive)],
            impostor_obs=[{"status": status(i)} for i in range(len(i_act))],
            n_inconclusive=holdout_inconclusive + len(set(inconclusive)),
            n_leak_dropped=len(set(leaked)),
        )
    row.update(over)
    return row


def _clear(k):
    return ["no_action"] * k


def _flagged(k):
    return ["monitor"] * k


def _rj(reading, actions, n, **kw):
    return _row(
        "rj_clean", n=n, corpus="riddell_juola", reading=reading, holdout_actions=actions, **kw
    )


def _rd(rows, slices=(), cuts=()):
    return verdicts(list(rows), list(slices), list(cuts), column="rule_d", bootstrap_reps=REPS)


def _ex(rows, slices=(), cuts=()):
    return verdicts(list(rows), list(slices), list(cuts), column="existing", bootstrap_reps=REPS)


# ── G-A1 ───────────────────────────────────────────────────────────────────


def test_ga1_split_by_corpus():
    pa = [_row("clean", n=n, reading=None, holdout_actions=_flagged(80)) for n in report.NS]
    rj = [_rj(None, _clear(80), n) for n in report.NS]
    both = _ex(pa + rj)
    assert both["G-A1 public_authors"].verdict == "fail"
    assert both["G-A1 riddell_juola"].verdict == "pass"
    # Independent: removing one corpus's rows leaves the other's result unchanged.
    assert _ex(rj)["G-A1 riddell_juola"].current_value == both["G-A1 riddell_juola"].current_value
    alone = _ex(pa)["G-A1 public_authors"]
    assert alone.current_value == both["G-A1 public_authors"].current_value
    legs = {leg["label"]: leg["n"] for leg in both["G-A1 public_authors"].detail["legs"]}
    assert legs == {"FPR@N=3": 80, "FPR@N=5": 80, "FPR@N=10": 80}


def test_rj_ga1_needs_both_readings():
    rows = [_rj("classmate_essay", _clear(80), n) for n in report.NS]
    rows += [_rj("outside_writer", _flagged(80), n) for n in report.NS]
    got = _rd(rows)
    assert got["G-A1 riddell_juola classmate_essay"].verdict == "pass"
    assert got["G-A1 riddell_juola outside_writer"].verdict == "fail"
    assert got["G-A1 riddell_juola"].verdict == "fail"
    assert got["G-A1 riddell_juola"].detail["readings"]["classmate_essay"]["verdict"] == "pass"


@pytest.mark.parametrize(
    "first, second, expected",
    [
        ("pass", "pass", "pass"),
        ("pass", "fail", "fail"),
        ("uninformative", "fail", "fail"),
        ("pass", "uninformative", "uninformative"),
    ],
)
def test_both_readings_combination(first, second, expected):
    def result(verdict):
        return GateResult(
            name="x", passed=verdict == "pass", verdict=verdict, criterion="c", current_value="v"
        )

    got = both_readings(
        "G-A4 riddell_juola", {"classmate_essay": result(first), "outside_writer": result(second)}
    )
    assert got.verdict == expected and got.name == "G-A4 riddell_juola"


def test_rj_ga4_combines_its_readings():
    def rows(reading, flag):
        return [
            _rj(
                reading,
                _clear(10),
                n,
                victim=f"p{v}",
                holdout_scores=[0.1] * 10,
                impostor_actions=_flagged(10) if flag else _clear(10),
                impostor_scores=[0.9] * 10 if flag else [0.05] * 10,
            )
            for n in report.NS
            for v in range(5)
        ]

    got = _rd(rows("classmate_essay", True) + rows("outside_writer", False))
    assert got["G-A4 riddell_juola classmate_essay"].verdict == "pass"
    assert got["G-A4 riddell_juola outside_writer"].verdict == "fail"
    assert got["G-A4 riddell_juola"].verdict == "fail"


# ── G-A2 ───────────────────────────────────────────────────────────────────


def test_ga2_length_matched_uses_slices():
    rows, slices = [], []
    for v in ("a", "b"):
        rows.append(_row("clean", victim=v, holdout_actions=_clear(2), holdout_scores=[0.1, 0.1]))
        # The other reading's clean rows must not reach the public-author gates (R6).
        rows.append(
            _row(
                "clean",
                victim=v,
                reading="outside_writer",
                holdout_actions=_clear(3),
                holdout_scores=[0.99] * 3,
            )
        )
        rows.append(
            _row(
                "llm_imitation",
                victim=v,
                corpus="llm_attacks",
                impostor_actions=_flagged(1),
                impostor_scores=[0.5],
            )
        )
        slices.append(
            _row(
                "genuine_slice",
                victim=v,
                corpus="controls",
                holdout_actions=_clear(1),
                holdout_scores=[0.9],
            )
        )
    got = _rd(rows, slices)

    def auc_leg(key):
        return next(leg for leg in got[key].detail["legs"] if "AUROC" in leg["label"])

    matched, uncut = auc_leg("G-A2 length-matched"), auc_leg("G-A2 uncut")
    assert (matched["auc"], matched["n_genuine"]) == (0.0, 2)  # slices score 0.9 > 0.5
    assert (uncut["auc"], uncut["n_genuine"]) == (1.0, 4)  # classmate_essay clean, 0.1 < 0.5


def _ga2_rows(column, imitated_at_n3, words=650):
    """13 public-author victims with a clean row at every N; imitations (and their
    slices) for every victim at N=5 and 10 but only `imitated_at_n3` of them at N=3.
    Imitations and slices carry `words` as their word counts (None: no counts, as
    in rows scored before 2026-11-20), which G-A2 needs to verify the match."""
    reading = "classmate_essay" if column == "rule_d" else None
    imitation_words = {} if words is None else {"impostor_words": [words]}
    slice_words = {} if words is None else {"holdout_words": [words]}
    rows, slices = [], []
    for n in report.NS:
        for v in range(13):
            rows.append(
                _row("clean", n=n, victim=f"v{v}", reading=reading, holdout_actions=_clear(1))
            )
            if n == 3 and v >= imitated_at_n3:
                continue
            rows.append(
                _row(
                    "llm_imitation",
                    n=n,
                    victim=f"v{v}",
                    corpus="llm_attacks",
                    reading=reading,
                    impostor_actions=_flagged(1),
                    **imitation_words,
                )
            )
            slices.append(
                _row(
                    "genuine_slice",
                    n=n,
                    victim=f"v{v}",
                    corpus="controls",
                    reading=reading,
                    holdout_actions=_clear(1),
                    **slice_words,
                )
            )
    return rows, slices


@pytest.mark.parametrize("column", ["rule_d", "existing"])
def test_ga2_length_matched_keeps_the_coverage_screen(column):
    def ga2(imitated):
        rows, slices = _ga2_rows(column, imitated)
        got = verdicts(rows, slices, [], column=column, bootstrap_reps=REPS)
        return got["G-A2 length-matched"], got["G-A2 uncut"]

    matched, uncut = ga2(6)
    reason = "llm_imitation N=3 covers 6 of 13 victim profiles"
    assert matched.verdict == uncut.verdict == "uninformative"
    assert reason in matched.detail["uninformative_reasons"]
    assert reason in uncut.detail["uninformative_reasons"]
    assert ga2(13)[0].verdict == "pass"


@pytest.mark.parametrize("column", ["rule_d", "existing"])
def test_ga2_length_matched_withholds_a_pass_without_word_counts(column):
    """The study's rows were scored before rows carried word counts, so the gate
    cannot verify the cut: a would-be pass is withheld, a failing leg still fails.
    "G-A2 uncut" reads the full-length side and needs no counts."""
    rows, slices = _ga2_rows(column, 13, words=None)
    got = verdicts(rows, slices, [], column=column, bootstrap_reps=REPS)
    matched = got["G-A2 length-matched"]
    assert matched.verdict == "uninformative"
    assert any(
        "not cut to the imitation's word count" in r
        for r in matched.detail["uninformative_reasons"]
    )
    assert got["G-A2 uncut"].verdict == "pass"

    # Imitations flagged as rarely as honest work: the catch legs fail, so the
    # verdict is fail whatever the length match.
    for r in rows:
        if r["kind"] == "llm_imitation":
            r["impostor_actions"] = _clear(1)
    caught_none = verdicts(rows, slices, [], column=column, bootstrap_reps=REPS)
    assert caught_none["G-A2 length-matched"].verdict == "fail"


@pytest.mark.parametrize("column", ["rule_d", "existing"])
def test_ga2_length_matched_bootstrap_reads_the_slices(column):
    """The victim bootstrap resamples the imitations with their slices, so its
    AUROC interval is the length-matched leg's, not the full-length one."""
    rows, slices = _ga2_rows(column, 13)
    for r in rows:
        if r["kind"] == "clean":
            r["holdout_scores"] = [0.99]  # full-length side: imitations look genuine
    got = verdicts(rows, slices, [], column=column, bootstrap_reps=REPS)
    matched = got["G-A2 length-matched"]
    leg = next(x for x in matched.detail["legs"] if x["label"] == "llm_imitation N=5 AUROC")
    boot = matched.detail["victim_bootstrap"]["llm_imitation N=5"]["auroc"]
    assert leg["auc"] == 1.0  # imitations 0.9 vs slices 0.1
    assert boot == [1.0, 1.0]  # every resample: 0.9 vs 0.1 (full-length would give 0.0)
    uncut = next(
        x for x in got["G-A2 uncut"].detail["legs"] if x["label"] == "llm_imitation N=5 AUROC"
    )
    assert uncut["auc"] == 0.0  # imitations 0.9 vs full-length 0.99


def test_as_clean_relabels_slices_only():
    s = _row("genuine_slice", corpus="controls", holdout_actions=_clear(1))
    out = as_clean([s])
    assert out[0]["kind"] == "clean" and s["kind"] == "genuine_slice"
    with pytest.raises(ValueError):
        as_clean([_row("clean")])


# ── G-A5 ───────────────────────────────────────────────────────────────────


def _ga5_cell(n, *, clean_caught=40, n_pairs=6, sigma=0.1):
    return {
        "n": n,
        "n_pairs": n_pairs,
        "n_held": 0,
        "n_refused": 0,
        "n_leaked_docs": 0,
        "clean_caught": clean_caught,
        "clean_n": 40,
        "inflated_caught": 40,
        "inflated_n": 40,
        "clean_mean_sigma": sigma,
        "inflated_mean_sigma": sigma,
        "inflated_impostor_scores": [0.9] * 40,
        "inflated_genuine_scores": [0.1] * 10,
    }


@pytest.mark.parametrize(
    "first",
    [
        {},
        {"clean_caught": 2},
        {"n_pairs": 0, "n_held": 2},
        {"n_refused": 1},
        {"inflated_caught": 10},
        {"inflated_genuine_scores": [0.95] * 10},
    ],
)
def test_ga5_rule_d_matches_the_gate_when_sigma_grew(first):
    """The mirror: once the spread grew, rule D's G-A5 and the gate's own agree."""
    cells = [{**_ga5_cell(3), "inflated_mean_sigma": 0.2, **first}]
    cells += [{**_ga5_cell(n), "inflated_mean_sigma": 0.2} for n in (5, 10)]
    ours, gate = ga5_rule_d(cells), evaluate_g_a5_sigma_inflation(cells)
    assert ours.verdict == gate.verdict
    assert ours.detail["legs"] == gate.detail["legs"]
    assert ours.detail["informativeness_caveats"] == gate.detail["informativeness_caveats"]
    assert (
        ga5_rule_d(cells[:1]).detail["uninformative_reasons"]
        == (evaluate_g_a5_sigma_inflation(cells[:1]).detail["uninformative_reasons"])
    )


def test_ga5_rule_d_ignores_sigma_growth():
    cells = [_ga5_cell(n) for n in report.NS]
    assert evaluate_g_a5_sigma_inflation(cells).verdict == "uninformative"
    got = ga5_rule_d(cells)
    assert got.verdict == "pass"
    assert got.detail["sigma"][3] == {"clean": 0.1, "inflated": 0.1}


@pytest.mark.parametrize(
    "cell, reason",
    [
        (dict(clean_caught=2), "leaves no room"),
        (dict(n_pairs=0), "no inflated baseline was scored"),
    ],
)
def test_ga5_rule_d_keeps_the_other_guards(cell, reason):
    cells = [_ga5_cell(3, **cell)] + [_ga5_cell(n) for n in (5, 10)]
    got = ga5_rule_d(cells)
    assert got.verdict != "pass"
    assert any(reason in r for r in got.detail["informativeness_caveats"])
    assert ga5_rule_d(cells[1:]).verdict == "uninformative"  # N=3 missing


def _ga5_pair(clean_kw, inflated_kw):
    clean = _row("clean", holdout_actions=_clear(1), impostor_actions=_flagged(2), **clean_kw)
    inflated = _row(
        "sigma_inflation",
        holdout_actions=_clear(1),
        impostor_actions=_flagged(2),
        injected_indices=[2],
        **inflated_kw,
    )
    return [clean, inflated]


@pytest.mark.parametrize("column, expected", [("rule_d", "pass"), ("existing", "uninformative")])
def test_ga5_columns_differ_only_by_the_sigma_guard(column, expected):
    reading = "classmate_essay" if column == "rule_d" else None
    rows = []
    for n in report.NS:
        rows.append(_row("clean", n=n, reading=reading, impostor_actions=_flagged(40)))
        rows.append(
            _row(
                "sigma_inflation",
                n=n,
                reading=reading,
                injected_indices=[2],
                holdout_actions=_clear(10),
                impostor_actions=_flagged(40),
            )
        )
    got = verdicts(rows, [], [], column=column, bootstrap_reps=REPS)["G-A5"]
    assert got.verdict == expected  # both spreads 0.1: only the gate's sigma guard objects


def test_ga5_pairing_drops_inflated_leaks_from_clean_side():
    rows = _ga5_pair({}, {"inconclusive": [0], "impostor_scores": [None, 0.9]})
    cell = _rd(rows)["G-A5"].detail["cells"][0]
    assert (cell["clean_n"], cell["inflated_n"]) == (1, 1)


def test_ga5_pairing_drops_clean_leaks_from_inflated_side():
    rows = _ga5_pair({"inconclusive": [1], "impostor_scores": [0.9, None]}, {})
    cell = _rd(rows)["G-A5"].detail["cells"][0]
    assert (cell["clean_n"], cell["inflated_n"]) == (1, 1)
    assert cell["inflated_impostor_scores"] == [0.9]
    assert rows[1]["impostor_in_baseline"] == []  # the caller's rows are not modified


# ── Downgrade ──────────────────────────────────────────────────────────────


def _result(passing):
    leg = _ga_rate_leg("FPR", 0 if passing else 80, 80, 0.05, upper=True)
    return _ga_result("G-A1", "c", [leg])


def test_mostly_inconclusive_downgrades_any_verdict_to_uninformative():
    """Ruling R28 (design section 2): a population more than half inconclusive gets
    `uninformative`, whether the would-be verdict was pass or fail."""
    passing, failing = _result(True), _result(False)
    assert (passing.verdict, failing.verdict) == ("pass", "fail")
    for result in (passing, failing):
        down = downgrade_if_mostly_inconclusive(result, {"genuine N=3": (6, 10)})
        assert down.verdict == "uninformative" and not down.passed
        assert down.detail["verdict_before_inconclusive_downgrade"] == result.verdict
        assert any("genuine N=3" in r for r in down.detail["uninformative_reasons"])
        assert "UNINFORMATIVE" in down.current_value
        same = downgrade_if_mostly_inconclusive(result, {"genuine N=3": (5, 10)})
        assert same.verdict == result.verdict
        assert "verdict_before_inconclusive_downgrade" not in same.detail


def test_uninformative_stays_uninformative():
    unin = _ga_result("G-A1", "c", [])
    assert unin.verdict == "uninformative"
    for counts in ({"genuine N=3": (6, 10)}, {"genuine N=3": (0, 10)}, {}):
        got = downgrade_if_mostly_inconclusive(unin, counts)
        assert got.verdict == "uninformative" and not got.passed
        assert "verdict_before_inconclusive_downgrade" not in got.detail
    got = downgrade_if_mostly_inconclusive(unin, {"genuine N=3": (6, 10)})
    assert any("genuine N=3" in r for r in got.detail["uninformative_reasons"])


def test_verdicts_downgrade_a_mostly_inconclusive_population():
    rows = [
        _rj("classmate_essay", _clear(80), n, holdout_inconclusive=81 if n == 3 else 0)
        for n in report.NS
    ]
    got = _rd(rows)["G-A1 riddell_juola classmate_essay"]
    assert got.verdict == "uninformative"
    assert got.detail["inconclusive_counts"]["genuine N=3"] == [81, 161]


def test_verdicts_downgrade_a_mostly_inconclusive_failure():
    rows = [
        _rj("classmate_essay", _flagged(80), n, holdout_inconclusive=81 if n == 3 else 0)
        for n in report.NS
    ]
    got = _rd(rows)["G-A1 riddell_juola classmate_essay"]
    assert got.verdict == "uninformative"
    assert got.detail["verdict_before_inconclusive_downgrade"] == "fail"


def test_inconsistent_inconclusive_count_raises():
    with pytest.raises(ValueError):
        _rd([_rj("classmate_essay", _clear(1), 3, n_inconclusive=4)])


# ── Columns and report-only keys ───────────────────────────────────────────

_REPORT_ONLY = {
    "G-A2 uncut",
    "mechanical_obfuscation",
    "rj_self_obfuscation",
    "rj_self_imitation",
    "N3 cut 2500 G-A1",
    "N3 cut 2500 G-A5",
}


def test_existing_column_has_no_readings():
    rows = [_row("clean", reading=None, holdout_actions=_clear(1)), _rj(None, _clear(1), 3)]
    got = _ex(rows)
    assert not [
        k for k in got if any(k.endswith(f" {r}") or k.startswith(f"{r} ") for r in READINGS)
    ]
    assert set(got) == set(COUNTING) | _REPORT_ONLY | {"G-A4 public_authors"}
    with pytest.raises(ValueError):
        _ex([_row("clean", holdout_actions=_clear(1))])  # a rule D row in the wrong column


def test_rule_d_column_keys():
    got = _rd([_row("clean", holdout_actions=_clear(1))])
    suffixed = {
        f"{g} {r}"
        for g in ("G-A1 riddell_juola", "G-A4 riddell_juola", "G-A4 public_authors")
        for r in ("classmate_essay", "outside_writer")
    }
    assert set(got) == set(COUNTING) | _REPORT_ONLY | suffixed | {"floor G-A1", "floor G-A4"}
    assert all(got[k].name == k for k in got)


def test_cut_rows_are_n3_only_report_keys():
    cuts = [
        _row("clean_cut2500", holdout_actions=_clear(4)),
        _row(
            "sigma_inflation_cut2500",
            holdout_actions=_clear(1),
            impostor_actions=_flagged(2),
            injected_indices=[2],
        ),
    ]
    got = _rd([], cuts=cuts)
    ga1 = got["N3 cut 2500 G-A1"]
    assert list(ga1.detail["per_n"]) == [3] and ga1.detail["legs"][0]["n"] == 4
    ga5 = got["N3 cut 2500 G-A5"]
    assert [c["n"] for c in ga5.detail["cells"]] == [3]
    assert not any("not measured at N=" in r for r in ga5.detail["informativeness_caveats"])
    assert cuts[0]["kind"] == "clean_cut2500"


def test_rj_self_attack_compares_with_rj_clean_outside_writer():
    rows = [
        _row(
            "rj_self_obfuscation",
            corpus="riddell_juola",
            reading="outside_writer",
            victim="p1",
            impostor_actions=_flagged(1),
            impostor_scores=[0.5],
        ),
        _rj("outside_writer", _clear(2), 3, victim="p1", holdout_scores=[0.1, 0.2]),
        _rj("classmate_essay", _clear(3), 3, victim="p1", holdout_scores=[0.9] * 3),
    ]
    got = _rd(rows)["rj_self_obfuscation"]
    leg = next(leg for leg in got.detail["legs"] if "AUROC" in leg["label"])
    assert (leg["auc"], leg["n_genuine"]) == (1.0, 2)


# ── Bootstrap ──────────────────────────────────────────────────────────────


def _victims(k):
    return [
        _row("clean", victim=f"v{i}", holdout_actions=_flagged(1) if i % 2 else _clear(1))
        for i in range(k)
    ]


def _rate(rows):
    actions = [a for r in rows for a in r["holdout_actions"]]
    return sum(a != "no_action" for a in actions) / len(actions) if actions else None


def test_victim_bootstrap_is_seeded():
    rows = _victims(6)
    first = victim_bootstrap(rows, _rate, reps=200)
    assert first == victim_bootstrap(rows, _rate, reps=200)
    assert len(first) == 2 and 0.0 <= first[0] <= first[1] <= 1.0


def test_victim_bootstrap_keeps_repeated_victims_apart():
    rows = _victims(5)
    assert victim_bootstrap(rows, lambda rs: len({r["victim_id"] for r in rs}), reps=50) == [5, 5]
    assert victim_bootstrap([], _rate) == []


def test_counting_results_carry_bootstrap_intervals():
    rows = [_rj(None, _clear(5), n, victim=f"p{v}") for n in report.NS for v in range(4)]
    got = _ex(rows)["G-A1 riddell_juola"]
    assert set(got.detail["victim_bootstrap"]) == {"FPR@N=3", "FPR@N=5", "FPR@N=10"}
    assert got.detail["victim_bootstrap"]["FPR@N=3"]["rate"] == [0.0, 0.0]


# ── Machinery errors (item 9) ──────────────────────────────────────────────


def _raise(*a, **k):
    raise RuntimeError("evaluator broke")


@pytest.mark.parametrize("column", ["rule_d", "existing"])
def test_a_raising_evaluator_is_a_machinery_error_for_its_keys_only(monkeypatch, column):
    monkeypatch.setattr(rule_d_verdicts, "evaluate_g_a2_imitation", _raise)
    monkeypatch.setattr(rule_d_verdicts, "_evaluate_ga_catch", _raise)  # G-A2 uncut's path
    reading = "classmate_essay" if column == "rule_d" else None
    rows = [_row("clean", n=n, reading=reading, holdout_actions=_clear(80)) for n in report.NS]
    got = verdicts(rows, [], [], column=column, bootstrap_reps=REPS)
    for key in ("G-A2 length-matched", "G-A2 uncut"):
        assert got[key].name == key and got[key].verdict == "uninformative"
        assert not got[key].passed
        assert "evaluator broke" in got[key].detail["machinery_error"]
        assert got[key].detail["column"] == column
        assert "ERROR (machinery)" in got[key].current_value
    assert "machinery_error" not in got["G-A1 public_authors"].detail
    assert got["G-A1 public_authors"].verdict == "pass"


def test_a_raising_reading_leaves_the_combined_result_uninformative(monkeypatch):
    real = rule_d_verdicts._ga1

    def flaky(rows, **kw):
        if rows and rows[0].get("reading") == "outside_writer":
            raise RuntimeError("reading broke")
        return real(rows, **kw)

    monkeypatch.setattr(rule_d_verdicts, "_ga1", flaky)
    rows = [_rj(r, _clear(80), n) for r in ("classmate_essay", "outside_writer") for n in report.NS]
    got = _rd(rows)
    assert got["G-A1 riddell_juola outside_writer"].detail["machinery_error"]
    assert got["G-A1 riddell_juola classmate_essay"].verdict == "pass"
    assert got["G-A1 riddell_juola"].verdict == "uninformative"


def test_machinery_error_result():
    res = rule_d_verdicts.machinery_error("G-A3", ValueError("bad"))
    assert (res.name, res.verdict, res.passed) == ("G-A3", "uninformative", False)
    assert res.detail["machinery_error"] == "ValueError: bad"
    assert res.detail["uninformative_reasons"]
