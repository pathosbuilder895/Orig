"""The two answer-key papers (validation/answer_key): the key fits the papers."""

from original.constants import ALL_FEATURE_CODES
from original.evidence_features import TIER17_CODES, TIER18_CODES
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from validation.answer_key import key, run


def test_every_compared_habit_has_exactly_one_answer():
    left_out = {*NOT_COMPUTED_FOR_BASELINES, *TIER17_CODES, *TIER18_CODES}
    assert run.codes() == [c for c in ALL_FEATURE_CODES if c not in left_out]
    groups = [key.PLACES, key.NUMBERS, key.HIGHER, key.NO_ANSWER]
    assert sum(map(len, groups)) == len(set().union(*groups))


def test_every_marked_place_is_in_its_paper():
    for paper in "ab":
        text, paragraphs = run.load(paper)
        sentences = [s for p in paragraphs for s in p]
        assert all(text[a : a + len(s)] == s for a, s in sentences)
        for spec in key.PLACES.values():
            for a, b, _, label in run.spots(spec[paper], sentences):
                assert text[a:b] == label


def test_a_wrong_catch_and_a_miss_are_both_reported():
    expected = [(0, 3, True, "But"), (10, 12, True, "so"), (20, 25, False, "might")]
    assert run.match(expected, [(0, 3), (30, 33)], once=False) == ([(0, 3)], [(10, 12)], [(30, 33)])
