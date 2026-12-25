"""The two answer-key papers (validation/answer_key): the key fits the papers."""

import pytest

from original.constants import ALL_FEATURE_CODES
from original.evidence_features import TIER17_CODES, TIER18_CODES
from original.features import feature_flags as ff
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from validation.answer_key import key, run


def test_every_compared_habit_has_exactly_one_answer():
    left_out = {*NOT_COMPUTED_FOR_BASELINES, *TIER17_CODES, *TIER18_CODES}
    assert run.codes() == [c for c in ALL_FEATURE_CODES if c not in left_out]
    groups = [key.PLACES, key.NUMBERS, key.HIGHER, key.NO_ANSWER]
    assert sum(map(len, groups)) == len(set().union(*groups))


def test_habits_read_another_way_under_fs3_have_a_v1_answer_too():
    assert set(key.HIGHER_V3) <= set(key.HIGHER)
    rows = {
        m: {r["code"]: r["verdict"] for r in run.grade(m)}["clausulae_consistency"]
        for m in ("v1", "fs3")
    }
    assert rows == {"v1": run.RIGHT, "fs3": run.RIGHT}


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


def test_school_key_covers_every_habit_that_can_be_pointed_to():
    from original import evidence
    from validation.answer_key.school import run as school

    papers = school.load("answer_key.json")["papers"]
    assert set(papers) == set(school.PAPERS.values())
    for paper, habits in papers.items():
        assert set(habits) == set(evidence.LOCATABLE)
        for marks in habits.values():
            for item in marks["expected"] + marks["not_expected"]:
                school.find(school.text_of(paper), item)  # raises if it is not there


def test_school_disagreements_and_verdicts_match():
    """A rule change that adds a disagreement, or fixes one, fails here until
    school/verdicts.json says who is right."""
    from validation.answer_key.school import run as school

    book = school.load("verdicts.json")
    said = {(v["paper"], v["habit"], v["text"]) for v in book["items"]}
    live = {
        (school.PAPERS[p], code, text)
        for (p, code), r in school.readings("fs3").items()
        for text in r["differs"]
    }
    assert live == said
    assert {v["verdict"] for v in book["items"]} <= set(book["kinds"])


def test_school_faults_are_shown_and_the_rest_is_arguable():
    from validation.answer_key.school import run as school

    live = {r["code"]: r for r in school.grade("v1")}
    rows = {r["code"]: r for r in school.grade("fs3")}
    assert live["first_person_ratio"]["papers"]["a"]["missed"][0]["text"] == "we've"
    assert rows["first_person_ratio"]["verdict"] == "right"
    lists = rows["polysyndeton_ratio"]
    assert lists["verdict"] == "right" and lists["papers"]["a"]["arguable"]


def test_the_command_writes_the_page(tmp_path, monkeypatch, capsys):
    page = tmp_path / "out.html"
    monkeypatch.setattr("sys.argv", ["run", "--page", str(page)])
    run.main()
    assert "school papers, repaired counting" in capsys.readouterr().out
    assert "/*DATA*/null" not in page.read_text()


@pytest.mark.parametrize(
    "name, missed, wrong",
    [("set1", 9, 1), ("set2", 14, 11), ("set3", 6, 3)],
)
def test_the_unread_sets_get_no_worse(name, missed, wrong):
    """Ceilings, not targets: a repair may lower them (README, "still wrong")."""
    from validation.answer_key.unread import run as unread

    with ff.measuring("fs3"):
        got = unread.totals(unread.score(name))
    assert got["missed"] <= missed and got["wrong"] <= wrong, got
    assert got["habits"] == 33


def test_the_unread_command_prints_every_set(monkeypatch, capsys):
    from validation.answer_key.unread import run as unread

    monkeypatch.setattr(unread, "SETS", ("set3",))
    unread.main(["--details"])
    out = capsys.readouterr().out
    assert "set3 v1:" in out and "set3 fs3:" in out and "missed" in out
