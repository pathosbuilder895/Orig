"""FEATURE_SET=3 text handling (original/features/text_rules.py).

Each fault comes from the 2026-12-07 review of all 97 switched-on habits; the
test texts reproduce what that review found. With FEATURE_SET unset, 1 or 2
nothing here changes: the old behaviour is pinned alongside.
"""

from __future__ import annotations

import glob
from pathlib import Path

import pytest

from original import evidence as ev
from original.features import feature_flags as ff
from original.features import preprocess as pp
from original.features import rules_stamp as rs
from original.features import text_rules as tr
from original.features import tier1
from original.features.pipeline import feature_vector
from original.features.tier1 import TextDoc, _tokenize

ROOT = Path(__file__).resolve().parents[1]


def doc(text: str, measurement: str) -> TextDoc:
    with ff.measuring(measurement):
        prose, _ = pp.preprocess(text)
        return TextDoc(prose)


# ── 1. Numbers after a colon or comma ────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Paul writes in John 3:16 that God loved us.", "John 3:16"),
        ("The army had 20,000 men.", "20,000"),
        ("Read Rom. 3:28 and Gal. 2:16 again.", "Gal. 2:16"),
        ("It rose 1.5 percent by 2:30 that day.", "2:30"),
    ],
)
def test_numbers_are_kept_whole(text, kept):
    with ff.measuring("fs3"):
        assert kept in pp.preprocess(text)[0]
    with ff.measuring("v1"):  # the old rule, unchanged
        assert kept not in pp.preprocess(text)[0]


def test_real_footnote_numbers_are_still_removed():
    text = "Calvin calls it the main hinge of religion.12 Barth disagrees,3 at length."
    with ff.measuring("fs3"):
        prose = pp.preprocess(text)[0]
    assert "religion. Barth" in prose and "disagrees, at" in prose


# ── 2. Words with apostrophes ────────────────────────────────────────────────


def test_one_word_whichever_apostrophe_is_typed():
    straight = doc("I don't know. It's late.", "fs3")
    curly = doc("I don’t know. It’s late.", "fs3")
    assert straight.words == curly.words == ["I", "don't", "know", "It's", "late"]
    assert straight.word_count == curly.word_count == 5
    # Before: the straight form vanished and the curly one split in two.
    assert doc("I don't know.", "v1").words == ["I", "know"]
    assert doc("I don’t know.", "v1").words == ["I", "don", "t", "know"]


def test_tokenize_switches_with_the_measurement():
    with ff.measuring("fs3"):
        assert _tokenize("don’t stop") == ["don’t", "stop"]
    with ff.measuring("fs2"):
        assert _tokenize("don’t stop") == ["don", "t", "stop"]


@pytest.mark.parametrize("token", ["don't", "don’t", "God's", "o'clock", "Hello"])
def test_is_word(token):
    assert tr.is_word(token)


@pytest.mark.parametrize("token", ["3", "20th", "don't9"])
def test_is_not_word(token):
    assert not tr.is_word(token)


# ── 3. Sentence breaks ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('She said "Stop." Then she left.', ['She said "Stop."', "Then she left."]),
        ("She asked “Why?” He shrugged.", ["She asked “Why?”", "He shrugged."]),
        ("It ended (as planned.) Then rain.", ["It ended (as planned.)", "Then rain."]),
        ("St. Paul met Dr. Smith. They talked.", ["St. Paul met Dr. Smith.", "They talked."]),
        (
            "Some fruit, e.g. Apples, keep. Others rot.",
            ["Some fruit, e.g. Apples, keep.", "Others rot."],
        ),
        ("Smith et al. Argue this. We agree.", ["Smith et al. Argue this.", "We agree."]),
        ("See Rom. 3:28 for this. It is clear.", ["See Rom. 3:28 for this.", "It is clear."]),
        ("In 1863. 300 men came.", ["In 1863.", "300 men came."]),
    ],
)
def test_split_sentences(text, expected):
    assert tr.split_sentences(text) == expected


def test_sentences_are_slices_of_the_clean_text():
    text = Path(sorted(glob.glob(str(ROOT / "validation/corpus/douglass_*.txt")))[0]).read_text()
    d = doc(text, "fs3")
    for sentence in d.sentences:
        assert sentence in d.clean


# ── 4. Headings and title blocks ─────────────────────────────────────────────

PAPER = """Week 3 Reflection
Ms. Lopez, Grade 9

The Water Cycle

Rain falls on the hills. It runs to the sea.

The sun warms the sea. Water rises as vapour."""


def test_headings_are_not_sentences_or_paragraphs():
    d = doc(PAPER, "fs3")
    assert d.sentences == [
        "Rain falls on the hills.",
        "It runs to the sea.",
        "The sun warms the sea.",
        "Water rises as vapour.",
    ]
    assert [len(p) for p in d.paragraphs] == [2, 2]
    old = doc(PAPER, "v1")
    assert old.sentences[0].startswith("Week 3 Reflection")
    assert len(old.paragraphs) == 4


def test_hard_wrapped_prose_is_not_a_heading():
    block = (
        "The river ran past the mill and on\n"
        "through the town to the sea, where\n"
        "it met the tide at last."
    )
    assert not tr.is_heading_block(block)
    assert tr.is_heading_block("Chapter One")
    assert tr.is_heading_block("Jane Doe\nEnglish 9\nMarch 3, 2026")


def test_text_with_only_headings_keeps_one_paragraph():
    assert tr.paragraphs_of("Title Only") == [["Title Only"]]
    d = doc("Title Only", "fs3")
    assert d.paragraphs == [["Title Only"]]


# ── Switch and stamps ────────────────────────────────────────────────────────


def test_switch():
    with ff.measuring("fs3"):
        assert ff.text_v3() and ff.lexicon_v2()
    for mid in ("v1", "fs2", "matter", "fs2+matter+para"):
        with ff.measuring(mid):
            assert not ff.text_v3()


@pytest.mark.parametrize(
    ("mid", "rest"),
    [("fs3", ""), ("fs3+matter", ".m2"), ("fs3+para", ".p1"), ("fs3+matter+para", ".m2.p1")],
)
def test_fs3_stamps(monkeypatch, mid, rest):
    from original.features import norm_v3

    stamp = f"t{tr.RULES_VERSION}.b{norm_v3.bounds_digest()[:8]}{rest}"
    assert rs.uses_rules(mid)
    assert rs.stamp(mid) == stamp
    assert rs.current(mid, stamp)
    assert not rs.current(mid, None)  # fs3 never existed unstamped
    assert not rs.current(mid, f"t{tr.RULES_VERSION}" + rest)  # no bounds digest: not current
    # The habit-audit counting fixes (2026-12-10) raised the text rules to 2,
    # so a measurement stamped under version 1 is stale.
    assert tr.RULES_VERSION >= 2
    assert not rs.current(mid, f"t1.b{norm_v3.bounds_digest()[:8]}{rest}")
    monkeypatch.setattr(tr, "RULES_VERSION", tr.RULES_VERSION + 1)
    assert not rs.current(mid, stamp)  # a rule change makes it stale


def test_fs3_stamp_goes_stale_when_a_bound_moves(monkeypatch):
    from original.features import norm_v3

    stamp = rs.stamp("fs3")
    assert rs.current("fs3", stamp)
    moved = dict(norm_v3.NORM_BOUNDS_V3)
    code = sorted(moved)[0]
    moved[code] = (moved[code][0], moved[code][1] * 1.5 + 1.0)
    monkeypatch.setattr(norm_v3, "NORM_BOUNDS_V3", moved)
    assert rs.stamp("fs3") != stamp and not rs.current("fs3", stamp)
    # Old ids carry no bounds part, and the fs3 table never moves them.
    assert rs.stamp("matter") == 2 and rs.stamp("fs2+matter+para") == "m2.p1"


def test_old_stamps_unchanged():
    assert rs.stamp("v1") is None and rs.stamp("fs2") is None
    assert rs.stamp("matter") == 2 and rs.stamp("fs2+para") == "p1"
    assert rs.parse("m1.p1") == {"m": 1, "p": 1}
    assert rs.parse("t1.m1.p1") == {"t": 1, "m": 1, "p": 1}
    assert rs.parse("t1.b0123abcd.m1") == {"t": 1, "b": "0123abcd", "m": 1}
    assert rs.parse("t1.m1.b0123abcd") is None and rs.parse("t1.bXYZ") is None
    assert rs.parse("t1.p1.m1") is None and rs.parse("t0") is None


# ── The whole pipeline and the evidence pages ────────────────────────────────


def test_vector_differs_only_under_fs3():
    with ff.measuring("v1"):
        v1 = feature_vector(PAPER)
    with ff.measuring("fs2"):
        fs2 = feature_vector(PAPER)
    with ff.measuring("fs3"):
        fs3 = feature_vector(PAPER)
    assert len(fs3) == len(v1)
    assert list(fs3) != list(fs2)


@pytest.mark.parametrize("mid", ["fs3", "fs3+matter+para"])
def test_evidence_still_locates_every_habit(mid):
    papers = sorted(glob.glob(str(ROOT / "validation/corpus/*.txt")))[::40]
    with ff.measuring(mid):
        for path in papers:
            text = Path(path).read_text()
            for code in ev.LOCATABLE:
                reading = ev.read_paper(text, code)
                assert reading is not None
                assert reading.places is not None or reading.unplaced is not None, (path, code)


# ── Readings that must not follow FEATURE_SET=3 ──────────────────────────────


def test_genre_label_ignores_the_new_text_handling():
    from original.context.resolvers import resolve_genre

    papers = sorted(glob.glob(str(ROOT / "validation/corpus/*.txt")))[::40]
    for path in papers:
        text = Path(path).read_text()
        with ff.measuring("fs2"):
            old = resolve_genre(text)
        with ff.measuring("fs3"):
            new = resolve_genre(text)
            assert ff.text_v3()  # the block is restored after the call
        assert new == old, path


def test_without_text_v3_changes_nothing_below_fs3():
    with ff.measuring("fs2+matter"):
        with ff.without_text_v3():
            assert ff.current_measurement() == "fs2+matter"
    with ff.measuring("fs3+para"):
        with ff.without_text_v3():
            assert ff.current_measurement() == "fs2+para"
        assert ff.current_measurement() == "fs3+para"


# ── The evidence page counts as the engine does ──────────────────────────────


def test_stored_words_use_the_engine_word_rule():
    text = "We don’t know. They can't say why it isn't so."
    with ff.measuring("fs3"):
        assert ev._engine_word_count(text) == TextDoc(text).word_count == 10
    with ff.measuring("v1"):
        assert ev._engine_word_count(text) == sum(1 for t in tier1._tokenize(text) if t.isalpha())


@pytest.mark.parametrize("apostrophe", ["'", "’"])
def test_contracted_modals_count_whatever_the_keyboard(apostrophe):
    from original.features import lexicon_v2

    text = f"We can{apostrophe}t stop now. They couldn{apostrophe}t either, but we should try."
    with ff.measuring("fs3"):
        spans = lexicon_v2.modal_spans(TextDoc(text))
        words = [text[a:b].replace("\u2019", "'").lower() for a, b in spans]
    assert words == ["can't", "couldn't", "should"]


def test_latinate_marks_match_the_engine_under_fs3():
    text = "The nation’s education shaped its determination and its population."
    with ff.measuring("fs3"):
        view = ev.engine_view(text)
        _, spans = ev._latinate_words(view)
        marked = [view.clean.text[a:b] for a, b in spans]
    assert "nation" not in marked and "nation’s" not in marked
    assert {"education", "determination", "population"} <= set(marked)


@pytest.mark.parametrize(
    "text, want",
    [
        (
            "The plates move. Åberg claims that they rise.",
            ["The plates move.", "Åberg claims that they rise."],
        ),
        ("She said “Stop.” Élise left.", ["She said “Stop.”", "Élise left."]),
        ("“Go!” (Really.) Øre is a coin.", ["“Go!”", "(Really.)", "Øre is a coin."]),
        # An accented initial, and an initial before an accented name, end nothing.
        ("We read J. Åberg and É. Zola.", ["We read J. Åberg and É. Zola."]),
        ("It ended at 5 p.m. été is French.", ["It ended at 5 p.m. été is French."]),
    ],
)
def test_a_sentence_can_open_with_an_accented_capital(text, want):
    assert tr.split_sentences(text) == want
