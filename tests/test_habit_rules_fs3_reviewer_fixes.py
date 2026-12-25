"""FEATURE_SET=3: faults a review of the repaired counters found (2026-12-24).

Slow or crashing papers (long runs of blank lines, one very long sentence, a
name at the start of every sentence, a run-on "word"), papers typed in capitals,
a missing pronunciation file, the ten numbers shown for "how early new words
appear", and sentences that open with "however", "still" or "but for".

Expected values are worked out by hand from the rule in each test. The time
limits are far above what the counters need now and far below what they needed.
"""

from __future__ import annotations

import gzip
import logging
import time

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import opportunity, pipeline, prosodic, tier2, tier7, tier16
from original.features import preprocess as pp
from original.features.tier1 import TextDoc
from original.features.tier5 import is_spacy_available

needs_spacy = pytest.mark.skipif(not is_spacy_available(), reason="needs en_core_web_sm")


def _seconds(call, *args) -> float:
    start = time.perf_counter()
    call(*args)
    return time.perf_counter() - start


# ── Speed ────────────────────────────────────────────────────────────────────


def test_a_long_run_of_blank_lines_is_read_once():
    text = "Text here." + "\n" * 10000 + "More text."
    with ff.measuring("fs3"):
        assert _seconds(tier16.citations_v3, text) < 2  # was 21


@pytest.mark.parametrize(
    "text, heading",
    [
        ("Hope grows.\n\n\n** Works Cited **\n\n[1] Smith, John.", "** Works Cited **"),
        ("Hope grows.\n\nReferences:\n(Smith, 2019)", "References:"),
        ("Hope grows.\r\n\r\nSources\r\n\r\nSmith, John.", "Sources\r"),
    ],
)
def test_a_heading_is_its_own_line_and_no_more(text, heading):
    assert pp._LIST_OF_SOURCES.search(text).group() == heading


@pytest.mark.parametrize("line", ["Notes", "- Endnotes -", "Footnote:", "*Notes*"])
def test_notes_headings_are_found(line):
    found = tier16._NOTES_HEADING.search(f"Hope grows.\n\n{line}\n\n1. Smith, Hope, 44.")
    assert found.group() == line
    assert not tier16._NOTES_HEADING.search("He notes this.\n\nNotes on hope\n")


@needs_spacy
def test_one_very_long_sentence_is_read_quickly():
    doc = TextDoc("We said that " + "the lemur (a small one) ran and " * 1900 + "it slept.")
    with ff.measuring("fs3"):
        assert doc.spacy_doc is not None  # parsed before the clock starts
        assert len(doc.clean) > 60000
        assert _seconds(tier7._v3_word_choices, doc) < 2  # was 23


@needs_spacy
def test_a_name_at_the_start_of_every_sentence_is_looked_up_once():
    first = ["Ada", "Ben", "Cleo", "Dov", "Eli", "Fay", "Gus", "Hal", "Ivy", "Jon"]
    names = [f"{a}{b.lower()}{c.lower()}" for a in first for b in first for c in first]
    text = " ".join(f"{n} fed the horse." for n in names * 2)
    with ff.measuring("fs3"):
        parsed = TextDoc(text).spacy_doc
        opens = [t for t in parsed if t.is_sent_start]
        assert len(opens) > 1500
        assert _seconds(lambda: [tier2._common_noun_elsewhere(t) for t in opens]) < 1


@needs_spacy
@pytest.mark.parametrize(
    "text, lemma",
    [
        ("Dogs need walks. A dog sleeps.", "dog"),  # the singular
        ("Dogs need walks. Many dogs sleep.", "dog"),  # the same form
        ("Ponies eat hay. My pony sleeps.", "pony"),
        ("Dogs need walks. Many cats sleep.", None),
        ("Glass breaks. The glas sleeps.", None),  # -ss is no plural
    ],
)
def test_the_common_noun_behind_an_opening_plural(text, lemma):
    with ff.measuring("fs3"):
        assert tier2._common_noun_elsewhere(TextDoc(text).spacy_doc[0]) == lemma


@pytest.mark.parametrize(
    "word",
    ["a" + "'s" * 1200, "ba" + "ing" * 1200, "a" + "some" * 1200],
    ids=["s", "ing", "some"],
)
def test_a_run_on_word_does_not_crash(word):
    with ff.measuring("fs3"):
        assert prosodic._syllables_v3(word) >= 1
        assert prosodic._word_stress_v3(word, "NOUN")
        assert prosodic.long_vowels_v3(word)[1] >= 1


# ── Papers typed in capitals ─────────────────────────────────────────────────

# 14 words. Outside the 3,000 most common: lemur, twice.
PLAIN = "The lemur ran to the house and the other lemur sat in the garden."


@needs_spacy
@pytest.mark.parametrize(
    "text",
    [
        PLAIN,
        PLAIN.upper(),
        "The Lemur Ran to the House and the Other Lemur Sat in the Garden.",
    ],
)
def test_capitals_do_not_hide_the_words(text):
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        assert tier7._v3_word_choices(doc) == PLAIN.lower().rstrip(".").split()
        assert tier7.perplexity_proxy(TextDoc(" ".join([text] * 8))) == pytest.approx(2 / 14)


@needs_spacy
def test_a_paper_full_of_names_still_leaves_them_out():
    # said, walked, home against John, Mary, Boston: half is not most
    with ff.measuring("fs3"):
        words = tier7._v3_word_choices(TextDoc("He said John walked home with Mary to Boston."))
    assert words == ["he", "said", "walked", "home", "with", "to"]


@needs_spacy
@pytest.mark.parametrize("sentences, measured", [(16, False), (17, True)])
def test_uncommon_words_need_a_hundred_words(sentences, measured):
    text = " ".join(["The dog ran to the house."] * sentences)  # 96 and 102 words
    with ff.measuring("fs3"):
        left_out = opportunity.below_floor(opportunity.opportunity_counts(text))
    assert ("perplexity_proxy" not in left_out) is measured


# ── The pronunciation file ───────────────────────────────────────────────────

SOUND_HABITS = {
    "clausula_shape_preference",
    "clausula_type_consistency",
    "clausulae_consistency",
    "stress_entropy_unigram",
    "stress_entropy_bigram",
    "vowel_sonority_ratio",
    "metric_flatness_score",
    "breath_group_variance",
}
TWELVE = " ".join(["The farmer walked to the old market before the storm."] * 12)


@pytest.fixture
def pronunciation_file(monkeypatch, tmp_path):
    """Puts another file in the dictionary's place, and forgets it again."""
    caches = (prosodic._pronunciation_lines, prosodic._listed, prosodic._dictionary_sounds)

    def put(content: bytes | None):
        path = tmp_path / "pronunciations_v1.txt.gz"
        if content is not None:
            path.write_bytes(content)
        monkeypatch.setattr(prosodic, "_PRONUNCIATIONS", path)
        for c in caches:
            c.cache_clear()

    yield put
    for c in caches:
        c.cache_clear()


GOOD = prosodic._PRONUNCIATIONS.read_bytes()


@needs_spacy
@pytest.mark.parametrize(
    "content",
    [
        None,  # missing
        b"",
        b"not a gzip file",
        GOOD[: len(GOOD) // 2],  # cut short
        gzip.compress(b"no header"),
        gzip.compress(b"\n;;; header\n"),  # no words
        gzip.compress(b"\n;;; header\n<html>oops</html>\n"),
    ],
    ids=["missing", "empty", "not gzip", "cut short", "no header", "no words", "a web page"],
)
def test_without_the_dictionary_sound_is_not_measured(content, pronunciation_file, caplog):
    pronunciation_file(content)
    with ff.measuring("fs3"), caplog.at_level(logging.WARNING, logger=prosodic.__name__):
        counts = opportunity.opportunity_counts(TWELVE)
        raw, unmeasured = pipeline.extract_raw_and_unmeasured(TWELVE)
    assert {h: counts[h] for h in SOUND_HABITS} == dict.fromkeys(SOUND_HABITS, 0)
    assert unmeasured >= SOUND_HABITS
    assert "mean_sentence_length" not in unmeasured and raw["mean_sentence_length"] == 10
    said = [r for r in caplog.records if "pronunciation file" in r.message]
    assert len(said) == 1


@needs_spacy
def test_with_the_dictionary_sound_is_measured():
    with ff.measuring("fs3"):
        counts = opportunity.opportunity_counts(TWELVE)
    assert all(counts[h] for h in SOUND_HABITS - {"metric_flatness_score"})
    assert prosodic.sounds_available()


# ── How early new words appear ───────────────────────────────────────────────


def _different(n: int) -> str:
    letters = "bcdfghjklm"
    return " ".join(
        f"{letters[i // 100]}o{letters[i // 10 % 10]}a{letters[i % 10]}u" for i in range(n)
    )


def test_the_tenths_shown_average_to_the_habit():
    words = _different(200)
    text = f"{words}. {words}. {_different(90)}."  # 490 words
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        out = ev.build_breakdown(
            "vocabulary_introduction_rate", text, [("past paper 1", "Too few.")]
        )
        value = tier7.vocabulary_introduction_rate(doc)
    shown = out["this_paper"]
    assert len(shown) == 10 and shown == sorted(shown) and shown[-1] == 1.0
    assert sum(shown) / 10 == pytest.approx(value, abs=1e-4)
    assert "250 words" in out["label"] and "100 words or fewer" in out["too_short"]
    assert out["past_papers"][0]["values"] is None
    assert not [k for k in out if k.endswith("_v3")]


def test_the_tenths_by_hand():
    # 120 words, 60 different ones and then the same again: a tenth is 12 words,
    # so 12, 24, 36, 48 and 60 of the 60 are in, and nothing new after that.
    text = f"{_different(60)}. {_different(60)}."
    with ff.measuring("fs3"):
        shown = ev._vocab_tenths(TextDoc(text))
        assert shown == pytest.approx([0.2, 0.4, 0.6, 0.8, 1, 1, 1, 1, 1, 1])
        assert ev._vocab_tenths(TextDoc(_different(100) + ".")) is None  # needs over 100


def test_the_v1_tenths_are_the_whole_paper():
    with ff.measuring("v1"):
        out = ev.build_breakdown("vocabulary_introduction_rate", _different(100) + ".", [])
    assert out["this_paper"] == pytest.approx([i / 10 for i in range(1, 11)])
    assert out["label"] == "Share of the paper's different words already used, tenth by tenth"
    assert not [k for k in out if k.endswith("_v3")]


# ── "However", "Still", "But for" ────────────────────────────────────────────

CONTRASTS = [
    "However scientists disagree.",
    "However students need sleep.",
    "However scientists disagree, and the debate goes on.",
    "However hard work pays off.",
    "However many people disagree.",
    "However if it rains, we stay home.",
    "However in my opinion, we should wait.",
    "However when he came home, the dog was gone.",
    "However,\nscientists disagree.",
    "However.",
    "Still people argue.",
    "Still many people argue.",
    "Still schools start too early.",
    "Still nobody came.",
    "\u201cStill, water was hard to find.",
    "But for now, we would wait.",
    "But for years, they would have laughed.",
    "But for example, we could have waited.",
    "But for many students, that would be hard.",
]
NOT_CONTRASTS = [
    "However hard he tried, he could not lift it.",
    "However hard he tried he could not lift it.",
    "However late it was, Sam kept reading.",
    "However small, every vote counts.",
    "However it happened, the window was broken.",
    "However many times we asked, she said no.",
    "However much we begged, she said no.",
    "Still waters run deep.",
    "Still air fills the room.",
    "Still wet from the rain, we sat down.",
    "Still in his coat, he sat down.",
    "But for the rain, we would have won.",
    "But for the rain, we'd have won.",
    "But for him, they could not have finished.",
]


@needs_spacy
@pytest.mark.parametrize("sentence", CONTRASTS)
def test_a_contrast_leaves_the_paragraph_open(sentence):
    assert pipeline.paragraph_left_open_v3(sentence) is True


@needs_spacy
@pytest.mark.parametrize("sentence", NOT_CONTRASTS)
def test_the_same_words_doing_another_job(sentence):
    assert pipeline.paragraph_left_open_v3(sentence) is False


def test_without_a_parse_the_wording_decides(monkeypatch):
    monkeypatch.setattr(pipeline, "_get_nlp", lambda: "unavailable")
    assert pipeline.paragraph_left_open_v3("However, scientists disagree.")
    assert not pipeline.paragraph_left_open_v3("Still waters run deep.")
    assert not pipeline.paragraph_left_open_v3("However hard he tried, he fell.")


# ── Sentences around plain-text italics ──────────────────────────────────────


def test_italic_marks_do_not_join_sentences():
    text = 'Peter says, "Love."\n_Above all things._ And John goes farther. **Hope.** It _stays._'
    want = ['Peter says, "Love."', "_Above all things._", "And John goes farther.", "**Hope.**"]
    with ff.measuring("fs3"):
        assert TextDoc(text).sentences == [*want, "It _stays._"]
        assert TextDoc("It is 5.2 *or so* long. A 3.5 _m_ rope.").sentences == [
            "It is 5.2 *or so* long.",
            "A 3.5 _m_ rope.",
        ]
