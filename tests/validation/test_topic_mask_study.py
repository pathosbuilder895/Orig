"""validation/topic_mask/run.py: the study's pure helpers and its pass rule."""

import hashlib

from validation.topic_mask import run


def test_first_words_keeps_breaks_and_counts():
    text = "one two\nthree\n\nfour five six"
    assert run.first_words(text, 0, 3) == "one two\nthree"
    assert run.first_words(text, 3, 2) == "four five"
    assert run.first_words(text, 10, 2) == ""


def test_overlap_finds_a_draft():
    a = " ".join(f"w{i}" for i in range(40))
    assert run._overlap(a, a) == 1.0
    assert run._overlap(a, " ".join(f"v{i}" for i in range(40))) == 0.0


def test_rj_split_is_sha_parity():
    for wid in ("00b941", "0bea01", "2ce4c4", "abcdef"):
        even = int(hashlib.sha256(wid.encode()).hexdigest(), 16) % 2 == 0
        assert run.rj_derivation(wid) is even


def test_vocab_list_matches_preregistration():
    assert len(run.VOCAB) == 16 and run.V_MASK.sum() == 16


def _cell(auc_diff_lo, auc_diff, honest, catch):
    return {"auc_diff": auc_diff, "auc_diff_ci95": [auc_diff_lo, 1.0], "honest_flag": {"rate": honest}, "catch": {"rate": catch}}


def _pooled(cand_cross, cand_same):
    a = {"honest_flag": {"rate": 0.20}, "catch": {"rate": 0.40}}
    return {
        "cross": {"A": a, **{k: cand_cross for k in run.CANDIDATES}},
        "same": {"A": a, **{k: cand_same for k in run.CANDIDATES}},
    }


def test_verdict_pass_needs_every_check():
    good = _pooled(_cell(0.01, 0.03, 0.20, 0.40), _cell(-0.02, 0.0, 0.21, 0.36))
    assert run.verdicts(good)["B"]["verdict"] == "PASS"
    # cross-topic interval touching 0 fails
    bad = _pooled(_cell(0.0, 0.03, 0.20, 0.40), _cell(-0.02, 0.0, 0.21, 0.36))
    assert run.verdicts(bad)["B"]["verdict"] == "FAIL"
    # same-topic honest flags 3 points up fails
    bad = _pooled(_cell(0.01, 0.03, 0.20, 0.40), _cell(-0.02, 0.0, 0.23, 0.40))
    assert run.verdicts(bad)["B"]["checks"]["same_honest_within_2pt"] is False
    # same-topic catch 6 points down fails
    bad = _pooled(_cell(0.01, 0.03, 0.20, 0.40), _cell(-0.02, 0.0, 0.20, 0.34))
    assert run.verdicts(bad)["B"]["checks"]["same_catch_within_5pt"] is False
