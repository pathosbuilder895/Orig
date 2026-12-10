"""Habits a paper gave nothing to measure, on the staff evidence (report only).

``original/features/nothing_to_measure.py`` says which habits had too few cases
on a paper for their extractor to measure (it then records a fixed stand-in),
and ``original/evidence.py`` puts that on every ``all_features`` entry as
``unmeasured`` plus ``none_anywhere`` for a counted habit at a real 0 on every
paper. Writing State reads both to say "Not enough to compare" or "None in
any paper" instead of comparing a stand-in. These pin:

* each count is the extractor's own: a habit is unmeasured exactly when its
  extractor returns its stand-in, and the helpers the extractors now share
  return what the extractors divided by before;
* the fields are present on every entry and change no value or rank;
* the page's copies of server lists stay equal to the server's.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from original import evidence as ev
from original.constants import ALL_FEATURE_CODES
from original.explainer import FEATURE_PLAIN_NAMES
from original.features import nothing_to_measure as ntm
from original.features import prosodic, tier6, tier7, tier16
from original.features.baseline_scope import NOT_COMPUTED_FOR_BASELINES
from original.features.opportunity import OPPORTUNITY_FEATURES
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

ROOT = Path(__file__).resolve().parents[1]
VIEW = ROOT / "demo" / "original" / "js" / "evidence-view.js"

# Short sentences, spaced hyphens as dashes, no citations, no hedges.
PLAIN = (
    "Take a simple case. The law says no - because it is wrong. We decide that a habit is fine. "
    "Is that a loss? It is actually remarkable. Start from liberty, and make the rule prove itself."
)
# Two paragraphs with citations of two formats, hedges, comma splices, a signal verb.
CITED = (
    "Smith argues that the claim may hold (Smith, 2020). Perhaps it is true, it is often said. "
    "According to Jones, the idea might work (Jones 2019, p. 4). It seems likely, it is clear. "
    "Brown notes that this is possibly wrong (Brown, 2018).\n\n"
    "Perhaps the matter is open. Smith suggests a middle way (Smith, 2020). It may be so, this is "
    "common. Jones claims the opposite (Jones 2019, p. 7). Maybe both are right, it is fine. "
    "Probably the truth lies between them, and it seems so to many readers today."
)


def _doc(text: str):
    prose, cd = preprocess(text)
    return TextDoc(prose), cd


def test_registry_covers_the_opportunity_features_and_the_new_stand_ins():
    assert set(OPPORTUNITY_FEATURES) <= set(ntm.NEEDS)
    assert set(ntm.NEEDS) <= set(ALL_FEATURE_CODES)
    for code in (
        "error_topology_consistency",
        "filler_hedge_cluster_rate",
        "signal_verb_entropy",
        "citation_density_cv",
        "citation_style_consistency",
        "chiasmus_rate",
        "source_integration_style",
        "arc_resolution_score",
        "vocabulary_introduction_rate",
    ):
        assert code in ntm.NEEDS, code


def test_a_plain_short_paper_has_nothing_to_measure_for_its_citation_habits():
    none = ntm.unmeasured_codes(PLAIN)
    for code in (
        "source_integration_style",
        "signal_verb_entropy",
        "citation_density_cv",
        "citation_style_consistency",
        "source_loyalty_index",
        "error_topology_consistency",
        "filler_hedge_cluster_rate",
        "arc_resolution_score",
    ):
        assert code in none, code
    # Enough words and sentences pairs for these.
    assert "vocabulary_introduction_rate" not in none
    assert "chiasmus_rate" not in none


def test_a_cited_paper_measures_them():
    none = ntm.unmeasured_codes(CITED)
    for code in (
        "citation_density_cv",
        "citation_style_consistency",
        "error_topology_consistency",
        "filler_hedge_cluster_rate",
        "arc_resolution_score",
    ):
        assert code not in none, code


@pytest.mark.parametrize("text", [PLAIN, CITED])
def test_unmeasured_exactly_where_the_extractor_records_its_stand_in(text):
    doc, cd = _doc(text)
    none = ntm.unmeasured_codes(text)
    stand_ins = {
        "error_topology_consistency": (prosodic._error_topology_consistency(doc), 0.5),
        "filler_hedge_cluster_rate": (tier7.filler_hedge_cluster_rate(doc), 0.0),
        "citation_style_consistency": (tier6.citation_style_consistency(doc), 0.0),
        "citation_density_cv": (tier16.citation_density_cv(cd), 0.0),
        "signal_verb_entropy": (tier16.signal_verb_entropy(cd), 0.0),
    }
    for code, (value, stand_in) in stand_ins.items():
        if code in none:
            assert value == stand_in, code


def test_the_shared_helpers_give_what_the_extractors_divided_by():
    doc, _ = _doc(CITED)
    assert sum(prosodic._splice_positions(doc).values()) >= 2
    assert len(tier7._hedge_positions(doc)) >= 3
    assert tier7._hedge_positions(TextDoc("Too short to count.")) == []
    assert sum(tier6._citation_format_counts(doc).values()) >= 2


def test_chiasmus_cases_follow_the_extractors_own_guards(monkeypatch):
    doc, _ = _doc(PLAIN)
    assert prosodic._chiasmus_pairs(doc) == len(doc.sentences) - 1
    assert prosodic._chiasmus_pairs(TextDoc("One. Two. Three.")) == 0
    monkeypatch.setattr(prosodic, "_spacy_ok", False)
    assert prosodic._chiasmus_pairs(doc) == 0
    assert prosodic._chiasmus_rate(doc) == 0.5


def test_citations_per_paragraph_need_two_paragraphs():
    one_par, cd1 = _doc("Smith argues so (Smith, 2020). Jones agrees (Jones, 2019).")
    assert ntm._per_paragraph_citations(one_par, cd1) == 0
    two, cd2 = _doc(CITED)
    assert ntm._per_paragraph_citations(two, cd2) == sum(cd2.citations_per_paragraph) > 0


def test_every_entry_says_what_each_paper_had_to_measure():
    past = [("past paper 1", CITED), ("past paper 2", PLAIN)]
    full = ev.build_all_features(PLAIN, past)
    assert len(full) == len(ALL_FEATURE_CODES)
    by = {f["code"]: f for f in full}
    for f in full:
        assert set(f["unmeasured"]) == {"this_paper", "past_papers"}
        assert len(f["unmeasured"]["past_papers"]) == 2
        assert isinstance(f["none_anywhere"], bool)
    assert by["citation_density_cv"]["unmeasured"] == {
        "this_paper": True,
        "past_papers": [False, True],
    }
    assert by["comma_rate"]["unmeasured"] == {"this_paper": False, "past_papers": [False, False]}


def test_the_fields_change_no_value_and_no_order(monkeypatch):
    past = [("past paper 1", CITED)]
    with_fields = ev.build_all_features(PLAIN, past)
    monkeypatch.setattr(ntm, "NEEDS", {})
    ntm.unmeasured_codes.cache_clear()
    try:
        without = ev.build_all_features(PLAIN, past)
    finally:
        ntm.unmeasured_codes.cache_clear()
    strip = [
        {k: v for k, v in f.items() if k not in ("unmeasured", "none_anywhere")}
        for f in with_fields
    ]
    strip_without = [
        {k: v for k, v in f.items() if k not in ("unmeasured", "none_anywhere")} for f in without
    ]
    assert strip == strip_without
    assert all(
        not any((f["unmeasured"]["this_paper"], *f["unmeasured"]["past_papers"])) for f in without
    )


def test_none_anywhere_is_a_counted_habit_at_a_real_zero_everywhere():
    no = {"this_paper": False, "past_papers": [False, False]}
    assert ev._none_anywhere("dash_rate", 0.0, [0.0, 0.0], no) is True
    assert ev._none_anywhere("dash_rate", 0.0, [0.0, 0.1], no) is False
    assert (
        ev._none_anywhere("dash_rate", 0.0, [], {"this_paper": False, "past_papers": []}) is False
    )
    assert ev._none_anywhere("type_token_ratio", 0.0, [0.0, 0.0], no) is False
    assert (
        ev._none_anywhere("chiasmus_rate", 0.0, [0.0], {"this_paper": True, "past_papers": [False]})
        is False
    )
    assert (
        ev._none_anywhere("chiasmus_rate", 0.0, [0.0], {"this_paper": False, "past_papers": [True]})
        is False
    )
    from original.constants import NORM_BOUNDS

    assert all(NORM_BOUNDS[c][0] == 0 for c in ev.COUNT_HABITS)
    past = [("past paper 1", PLAIN), ("past paper 2", PLAIN)]
    by = {f["code"]: f for f in ev.build_all_features(PLAIN, past)}
    assert by["quote_rate"]["none_anywhere"] is True  # no quotation marks in any paper
    assert by["comma_rate"]["none_anywhere"] is False


def test_the_page_lists_the_not_compared_habits_the_server_does():
    js = VIEW.read_text(encoding="utf-8")
    listed = re.search(r"var NOT_COMPARED_CODES = \[([^\]]*)\]", js).group(1)
    assert set(re.findall(r"'([a-z0-9_]+)'", listed)) == set(NOT_COMPUTED_FOR_BASELINES)


def test_one_list_of_modal_verbs_on_the_page_and_in_the_name():
    js = VIEW.read_text(encoding="utf-8")
    modals = re.search(r"var MODALS = '([^']*)';", js).group(1)
    assert FEATURE_PLAIN_NAMES["modal_verb_ratio"] == f"modal verbs ({modals})"
    assert f"({modals})" in ev.LOCATABLE["modal_verb_ratio"].what


def test_renamed_habits_read_what_they_measure():
    assert FEATURE_PLAIN_NAMES["source_integration_style"] == "quotes and cites sources"
    assert FEATURE_PLAIN_NAMES["clausulae_consistency"] == "ending sentences on a short word"
    assert FEATURE_PLAIN_NAMES["pronoun_ambiguity_rate"] == "pronouns after noun-heavy sentences"
    from original.evidence_features import display_info

    for code in ("adjective_rate", "adverb_rate"):
        assert "token" not in display_info(code)["unit"]
        assert display_info(code)["unit"].endswith("per 100 words and punctuation marks")


def test_under_fs3_the_fs3_opportunity_registry_decides():
    from original.features import feature_flags as ff
    from original.features import opportunity

    text = (
        "The town should keep its games. People like them, and nobody is hurt. "
        "Take a simple case. A child plays a game after school and goes home."
    )
    with ff.measuring("fs3"):
        expected = opportunity.below_floor(opportunity.opportunity_counts(text))
        assert ntm.unmeasured_codes(text) == expected
        # The fs3 registry is the one in force, not the v1 rules kept in NEEDS.
        assert "filler_hedge_cluster_rate" in expected
