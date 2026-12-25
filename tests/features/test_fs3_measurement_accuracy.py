"""Synthetic end-to-end controls for the FS3 measurement audit."""

import pytest

from original import evidence
from original.constants import BASE_FEATURE_CODES, TIER17_CODES, TIER18_CODES
from original.features import (
    comparison_v3,
    opportunity,
    part_overrides,
    pipeline,
    prosodic,
    rules_stamp,
    text_rules,
    tier1,
    tier2,
    tier3,
    tier4,
    tier5,
    tier6,
    tier7,
)
from original.features import feature_flags as ff
from original.features.preprocess import preprocess
from original.paper_profile import paper_parts

MODE = "fs3+matter+quote"
BODY = "\n\n".join(
    f"The {item} gives us an independent way to test whether the original letter is intact. "
    "I checked the record, but the final date was unclear. We reviewed the archives."
    for item in ("seal", "signature", "catalogue", "ink", "binding", "paper")
)


@pytest.fixture(autouse=True)
def fs3():
    with ff.measuring(MODE):
        yield


def measured(text):
    return pipeline.extract_raw_and_unmeasured(text), comparison_v3.paper_profile(text)


def test_full_prose_and_comparison_profiles_ignore_apparatus():
    decorated = (
        "Dating the Letter\nA study of the evidence\nMarch 2024\n\nThe surviving evidence\n\n"
        + BODY
        # A set-off quotation says whose it is: without a citation it could
        # be a story's dialogue, which stays (test_dialogue_and_source_quotes.py).
        + "\n\n“Which source does this support?” (Smith, 2020)"
        + "\n\n(Smith, 2020, pp. 12–13)\n\n1. I prefer the earlier copy."
        + "\n\nJones, B. 2021. The Manuscript."
    )
    ((got, unmeasured), profile), ((want, want_unmeasured), want_profile) = (
        measured(decorated),
        measured(BODY),
    )
    # The quotation is not measured as prose, but it is counted.
    assert got.pop("quote_rate") == 1 / tier1.TextDoc(BODY).word_count * 100
    assert want.pop("quote_rate") == 0
    assert (got, unmeasured, profile) == (want, want_unmeasured, want_profile)
    assert tier1.TextDoc(preprocess(decorated)[0]).words == tier1.TextDoc(BODY).words


def test_possible_note_is_visible_and_reversible():
    note = "1. My final observation concerns the seal."
    text = BODY + "\n\n" + note
    part = next(p for p in paper_parts(text) if p["kind"] == "footnote")
    assert part["possible"] and part["status"] == "set_aside"
    assert note not in preprocess(text)[0]
    choice = part_overrides.validate(text, [], part["ranges"])
    with part_overrides.measuring_stored_choice():
        restored = part_overrides.chosen(text, choice)
        assert note in preprocess(restored)[0]
    assert note in preprocess(text + "\n\n2. Another point follows.")[0]


@pytest.mark.parametrize("mode", ["fs3", MODE])
def test_short_quotes_keep_commentary_and_located_examples(mode):
    with ff.measuring(mode):
        a = "Smith writes “We can wait” (Smith, 2020). However, I disagree."
        b = a.replace("We can wait", "However, grace may prevail")
        assert measured(a) == measured(b)
        v = evidence.engine_view(b)
        assert v is not None
        assert "Smith writes" in v.clean.text and "I disagree" in v.clean.text
        assert "grace" not in v.clean.text
        [(start, _)] = tier3.pronoun_spans(v.doc, True)
        assert v.clean.origin[start] == b.index("I disagree")
        assert v.clean.origin[v.clean.text.index(text_rules.GAP)] == -1


@pytest.mark.parametrize("length", [1, 4, 7, 8, 9, 42])
def test_no_join_across_quote(length):
    text = "We listened to “" + "music " * (length - 1) + "music” (Smith, 2022) to learn."
    d = tier1.TextDoc(preprocess(text)[0])
    assert not comparison_v3.doubled_word_spans(d)
    assert text_rules.GAP in d.clean
    assert not any(text_rules.GAP in g for g in comparison_v3.char_trigrams(d))
    if d.spacy_doc is not None:
        assert all(s.text.count("to") <= 1 for s in d.spacy_doc.sents)
    assert comparison_v3.doubled_word_spans(tier1.TextDoc("We went to to town."))


def test_marker_and_quote_boundaries():
    assert not comparison_v3.paper_profile("We went to (Smith, 2022) to learn.")["mistakes"][
        "doubled_word"
    ]
    assert not tier4.quote_rate(tier1.TextDoc("She wrote “light."))
    assert tier4.quote_rate(tier1.TextDoc("She called this “light.”")) > 0
    assert "unfinished" in preprocess("Smith writes “unfinished.")[0]
    assert "ordinary" in preprocess("I call this “ordinary” language.")[0]


def test_shared_marks():
    s = "At 10:30 I read John 3:16 and checked 1,200 votes at https://example.org."
    d = tier1.TextDoc(s)
    assert tier4.comma_rate(d) == tier4.semicolon_colon_rate(d) == 0
    assert len(prosodic.breath_groups_v3(d)) == 1
    assert tier4.punctuation_marks_v3(s) == {"period": 1}
    view = evidence.engine_view(s + " I saw one thing: rain, then snow; we left.")
    for code, count in (("comma_rate", 1), ("semicolon_colon_rate", 2)):
        spec = evidence.LOCATABLE[code]
        level, spans = spec.locate(view)
        assert level == "prose" and len(spans) == count
        assert spec.formula(count, view.doc) == pytest.approx(spec.value(view.doc))
    assert tier4.dash_rate(tier1.TextDoc("A well–known result on pages 1–4.")) == 0
    assert tier4.dash_rate(tier1.TextDoc("We had time—barely.")) > 0


def test_roles_and_shared_links():
    for text, expected in [
        ("He wore a ring on the other hand.", False),
        ("On the other hand, prices fell.", True),
        ("Arrange them however you wish.", False),
        ("However, the letter survived.", True),
    ]:
        doc = tier1.TextDoc(text)
        assert bool(tier2.discourse_marker_density(doc)) == expected
        assert bool(tier2.transition_density(doc)) == expected
    assert not pipeline.paragraph_left_open_v3("Still water is safe.")
    assert pipeline.paragraph_left_open_v3("Still, what happened?")
    assert not tier3.theology_spans(
        tier1.TextDoc("Grace mailed the letter. The grace period ended.")
    )
    assert tier3.theology_spans(tier1.TextDoc("Grace brings hope."))
    assert tier3._personal_pronoun_count(tier1.TextDoc("Part I discusses the US.")) == 0
    assert tier3._personal_pronoun_count(tier1.TextDoc("I discuss this with you.")) == 2
    assert tier6.list_item_counts(tier1.TextDoc("1. Introduction\n2. Conclusion")) == (0, 0)
    assert tier6.list_item_counts(tier1.TextDoc("1. Apples\n2. Pears")) == (2, 0)


def test_parsed_roles():
    if not tier5.is_spacy_available():
        pytest.skip("requires English parser")
    assert tier1.passive_voice_ratio(tier1.TextDoc("The book was read by everyone.")) == 1
    assert not tier1.passive_voice_ratio(tier1.TextDoc("The wall was red. The door was open."))
    assert tier6._that_which_counts(tier1.TextDoc("I asked which source to trust.")) == (0, 0)
    assert tier6._that_which_counts(tier1.TextDoc("The source, which I cited, survives.")) == (0, 0)
    assert tier6._that_which_counts(
        tier1.TextDoc("The source which supports the claim survives.")
    ) == (0, 1)
    assert "that_which_ratio" in opportunity.below_floor(
        opportunity.opportunity_counts("The source which supports the claim survives.")
    )
    assert not tier3.hedge_spans(tier1.TextDoc("You may leave."))
    assert tier3.hedge_spans(tier1.TextDoc("The source may be incomplete."))
    assert not tier1.modal_verb_ratio(tier1.TextDoc("We met in May 2020."))
    assert prosodic.comma_splice_spans(tier1.TextDoc("The meeting ended, we left."))
    assert not prosodic.comma_splice_spans(tier1.TextDoc("When the meeting ended, we left."))


def test_missing_capability_and_sparse_text(monkeypatch):
    monkeypatch.setattr(tier5, "_nlp", "unavailable")
    # fs3 reads its own published word list since 2026-12-24, not _WORD_FREQS.
    monkeypatch.setattr(tier7, "_COMMON_WORDS", frozenset())
    _, absent = pipeline.extract_raw_and_unmeasured(BODY)
    assert {
        "noun_verb_ratio",
        "passive_voice_ratio",
        "adjective_rate",
        "pos_bigram_entropy",
        "clause_depth_mean",
        "perplexity_proxy",
        "chiasmus_rate",
    } <= absent
    assert "semicolon_colon_rate" not in absent
    _, nothing = pipeline.extract_raw_and_unmeasured("")
    assert nothing == set(BASE_FEATURE_CODES) - set(TIER17_CODES + TIER18_CODES)
    assert "breath_group_regularity" in pipeline.extract_raw_and_unmeasured("I went home.")[1]


def test_old_versions_and_stamps():
    current = rules_stamp.stamp(MODE)
    assert rules_stamp.current(MODE, current)
    assert not rules_stamp.current(MODE, "t3." + current.split(".", 1)[1])
    for mid in ("v1", "fs2"):
        with ff.measuring(mid):
            text = "Jones writes “I may go” now."
            assert preprocess(text)[0] == text
            assert tier4.comma_rate(tier1.TextDoc("I saw 1,200 votes.")) > 0


@pytest.mark.parametrize("mode", ["fs3", MODE])
def test_attribution_survives_without_quoted_words(mode):
    if not tier5.is_spacy_available():
        pytest.skip("requires English parser")
    with ff.measuring(mode):
        text = (
            "The rain fell (Jones, 2021).  \n\n  Smith   writes: “I am home.” "
            "Johnson says, “We must go”; and our business is over."
            # Cited, so these are sources and not two people talking in a story.
            "\n\nWorks Cited\n\nJohnson, B. Going. 2019.\n\nSmith, A. Homes. 2020."
        )
        view = evidence.engine_view(text)
        assert view is not None
        assert "I am home" not in view.doc.clean and "We must go" not in view.doc.clean
        assert [view.doc.clean[p : p + 4] for p in view.doc.quoted_frames] == ["writ", "says"]
        code = "source_integration_style"
        reading = evidence.read_paper(text, code)
        # "The rain fell (Jones, 2021)." names its source in brackets, so it counts
        # too (owner decision 2026-12-22, counting rules 5).
        assert [text[p.start : p.end].split()[0] for p in reading.places] == [
            "The",
            "Smith",
            "Johnson",
        ]
        assert reading.value == pytest.approx(1.0)
        assert pipeline.extract_raw_features(text)[code] == reading.value
        # The identical cleaned sentence without the quote is a missing lead-in.
        assert evidence.read_paper("Smith writes.", code).value == 0
        assert evidence.read_paper("Smith writes: “Home.”", code).value == 0


def test_fallbacks_stay_out_of_comparisons(monkeypatch):
    text = "The dog and the cat."
    monkeypatch.setattr(tier1.TextDoc, "spacy_doc", property(lambda doc: None))
    doc = tier1.TextDoc(text)
    assert tier1.function_word_ratio(doc) == pytest.approx(3 / 5)
    assert tier5.noun_verb_ratio(doc) == 1.0
    assert {"function_word_ratio", "noun_verb_ratio"} <= opportunity.below_floor(
        opportunity.opportunity_counts(text)
    )


def test_quotation_cannot_hide_a_header_or_move_a_bibliography():
    from pathlib import Path

    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "paper_matter" / "mla_variants.txt"
    paper = fixture.read_text(encoding="utf-8")
    quote = (
        "“" + "The current passes through the valley and into the sea. " * 25 + "The river falls.”"
    )
    plain = preprocess(paper)[0]
    assert "John Roe" not in plain and "Works Cited" not in plain
    assert "refuses to gloat" in plain
    for text in (
        quote + "\n\n" + paper,
        paper + "\n\n" + quote,
        paper.replace("In the final paragraph", quote + "\n\nIn the final paragraph"),
    ):
        view = evidence.engine_view(text)
        assert view is not None
        assert view.doc.words == tier1.TextDoc(plain).words
        assert view.clean.origin[view.clean.text.index("refuses")] == text.index("refuses")
