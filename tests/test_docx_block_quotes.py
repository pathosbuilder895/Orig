"""A Word block quote is measured like the same quote pasted with an indent.

With the splitter on (``MATTER_SPLITTER_ENABLED``), the .docx reader's fact
lines say which paragraphs are block quotes (``features.block_quotes``), and
the measurement rewrites each verified one into the shape of an indented
paste (``block_quotes.body_ops``), which the citation cleaner removes and
counts toward the block-quote habit. So a .docx and the same paper pasted
with the quote indented measure exactly alike (gap T-82, closed by the
format test). The negative controls hold the other side: a writer's own
indented short text must keep measuring as prose, whatever the reader learns
to do with indents. The teacher's choice of parts, the evidence page's
mapping, the paper profile and the length match follow the same rewrite.
"""

from __future__ import annotations

import io
import logging
import textwrap

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES
from original.features import block_quotes as bq
from original.features import part_overrides as po
from original.features import preprocess as pp
from original.features.docx_facts import DOCX_TAG, without_facts
from original.features.matter import PAGE_MARK, PDF_TAG, find_parts
from original.features.pipeline import feature_vector
from original.upload_utils import extract_text_from_bytes
from tests.test_matter_parts_regression import _paper

KJV = (
    "Who shall separate us from the love of Christ? shall tribulation, or "
    "distress, or persecution, or famine, or nakedness, or peril, or sword? "
    "As it is written, For thy sake we are killed all the day long; we are "
    "accounted as sheep for the slaughter. Nay, in all these things we are "
    "more than conquerors through him that loved us. For I am persuaded, that "
    "neither death, nor life, nor angels, nor principalities, nor powers, nor "
    "things present, nor things to come, Nor height, nor depth, nor any other "
    "creature, shall be able to separate us from the love of God, which is in "
    "Christ Jesus our Lord."
)

OWN = {
    "prayer": [
        "Lord, make us honest in our reading.",
        "Make us patient with the text we do not yet understand.",
        "Keep us from using Your words to win our arguments.",
        "Amen.",
    ],
    "poem": [
        "The page is quiet where the argument ends,",
        "and what I owed the dead I have not paid;",
        "the ink goes dry, the reading still extends,",
        "and every footnote leans on what was said.",
    ],
    "outline": [
        "1. Liberty is limited only by harm to others.",
        "2. The majority can be a tyrant over the minority.",
        "3. Custom is not a reason, only a habit.",
    ],
    "letter": [
        "Dear Professor Hartley,",
        "I am sending this draft early so that you can tell me whether the "
        "argument holds before I build the last section on it.",
        "Respectfully, Jordan Reyes",
    ],
}


#: The writer's own points and letter, each introduced by a line ending in a
#: colon. The colon is no sign of a quotation: hand-indented, they are prose.
AFTER_COLON = {
    "points": (
        "My points are these:",
        [
            "First, liberty is limited only by the harm that is done to others.",
            "Second, the majority can be a tyrant over the minority.",
            "Third, custom is not a reason, only a habit we have kept.",
        ],
    ),
    "letter": (
        "Dear Professor Hale:",
        [
            "I am sending this draft early so that you can tell me whether the "
            "argument holds before I build the last section on it.",
        ],
    ),
}


def _indented(q: str) -> str:
    return "\n".join(
        "    " + ln
        for ln in textwrap.wrap(q, width=70, break_long_words=False, break_on_hyphens=False)
    )


def _docx_with(paragraphs: list[tuple[str, str]]) -> bytes:
    """Build a .docx from (text, kind) pairs.

    Kinds: body, quote_style (Word's Quote style), quote_manual (left indent
    0.5 inch, first-line 0), own_indented (same formatting; the label only says
    it is the writer's own text), hanging (left 0.5, first-line -0.5), list
    (List Number style), heading (Heading 1 style).
    """
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    for text, kind in paragraphs:
        if kind == "quote_style":
            doc.add_paragraph(text, style="Quote")
        elif kind == "list":
            doc.add_paragraph(text, style="List Number")
        elif kind == "heading":
            doc.add_paragraph(text, style="Heading 1")
        else:
            p = doc.add_paragraph(text)
            fmt = p.paragraph_format
            if kind in ("quote_manual", "own_indented"):
                fmt.left_indent = Inches(0.5)
                fmt.first_line_indent = Inches(0)
            elif kind == "hanging":
                fmt.left_indent = Inches(0.5)
                fmt.first_line_indent = Inches(-0.5)
            else:
                assert kind == "body", kind
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _paras() -> list[str]:
    paras = [p.strip() for p in _paper("mill").split("\n\n") if p.strip()]
    assert len(paras) > 3
    return paras


def test_docx_block_quote_measures_as_the_indented_paste(monkeypatch):
    """A .docx block quote measures exactly as the same quote pasted with an
    indent (all 109 measurements; gap T-82)."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    items = [(t, "body") for t in paras[:3]] + [(KJV, "quote_style")]
    items += [(t, "body") for t in paras[3:]]
    docx_text = extract_text_from_bytes(_docx_with(items), "p.docx")
    paste_text = "\n\n".join(paras[:3] + [_indented(KJV)] + paras[3:])
    assert np.array_equal(feature_vector(docx_text), feature_vector(paste_text))


def test_the_paste_side_really_strips_the_quote(monkeypatch):
    """Witness for the format test: the indented paste differs from the quote
    as prose, so the two sides it compares could differ."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    as_prose = np.asarray(feature_vector("\n\n".join(paras[:3] + [KJV] + paras[3:])))
    as_paste = np.asarray(feature_vector("\n\n".join(paras[:3] + [_indented(KJV)] + paras[3:])))
    i = ALL_FEATURE_CODES.index("block_quote_rate")
    assert as_prose[i] != as_paste[i]


@pytest.mark.parametrize("own", ["prayer", "poem", "outline", "letter"])
def test_own_indented_writing_measures_as_unindented(own, monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()

    def build(kind: str) -> str:
        items = [(t, "body") for t in paras[:3]] + [(t, kind) for t in OWN[own]]
        items += [(t, "body") for t in paras[3:]]
        return extract_text_from_bytes(_docx_with(items), "p.docx")

    assert np.array_equal(
        feature_vector(build("own_indented")), feature_vector(build("body"))
    )


@pytest.mark.parametrize("own", sorted(AFTER_COLON))
def test_own_writing_after_a_colon_measures_as_unindented(own, monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    lead, lines = AFTER_COLON[own]

    def build(kind: str) -> str:
        items = [(t, "body") for t in paras[:3]] + [(lead, "body")]
        items += [(t, kind) for t in lines] + [(t, "body") for t in paras[3:]]
        return extract_text_from_bytes(_docx_with(items), "p.docx")

    assert np.array_equal(feature_vector(build("own_indented")), feature_vector(build("body")))


# ── Only a quotation style verifies (final review, Ruling 25) ────────────────

#: The writer's own text set in by hand in ordinary formatting, each shape
#: carrying what an earlier rule read as a quotation's second sign (an indent
#: of 0.4 inch or more plus a right indent, tighter spacing, a footnote
#: reference, or a closing bracket). Those signs turn up in a writer's own
#: work, so none of them verifies anything: each paragraph is only possible.
#: Each entry: the lines, and the fact bit the indented lines carry (None:
#: the sign is in the words, a closing bracket).
OWN_SIGNED = {
    # (a) single-spaced in a double-spaced paper
    "single_spaced_prayer": (OWN["prayer"], "tight_spacing"),
    "single_spaced_poem": (OWN["poem"], "tight_spacing"),
    "single_spaced_outline": (OWN["outline"], "tight_spacing"),
    # (b) a template whose Normal style has a 0.1-inch right indent
    "template_right_indent": (OWN["poem"], "right_indent"),
    # (c) the writer's own lines ending in brackets that are no citation
    "bracketed_ending": (
        [
            "I come back to this question at the end (my notes).",
            "The argument has a gap here that I cannot yet close (see above).",
            "What follows is my own reading of the chapter (draft two).",
        ],
        None,
    ),
    # (d) the writer's own paragraph carrying a footnote reference
    "footnote_ref": (
        [
            "I return to this point in the last section, where the whole argument "
            "depends on whether the reader grants it."
        ],
        "footnote_ref",
    ),
    "both_sides": (OWN["prayer"], "right_indent"),
    "points_with_references": (
        [
            "First, the love of God is never earned (Rom. 5:8).",
            "Second, grace makes a new kind of obedience possible (Eph. 2:10).",
            "Third, love answers love (1 John 4:19).",
        ],
        None,
    ),
}


def _own_paper(shape: str, indent: bool) -> str:
    """Mill's paragraphs with the ``OWN_SIGNED[shape]`` lines after the third,
    read from a .docx; with ``indent`` the lines are set in half an inch on
    the left (and the right too for ``both_sides``), without it they keep
    every other format (spacing, footnote reference, the template)."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.shared import Inches

    lines, _ = OWN_SIGNED[shape]
    paras = _paras()
    doc = Document()
    normal = doc.styles["Normal"].paragraph_format
    single = shape.startswith("single_spaced")
    if single:
        normal.line_spacing = 2.0
    if shape == "template_right_indent":
        normal.right_indent = Inches(0.1)
    for t in paras[:3]:
        doc.add_paragraph(t)
    for t in lines:
        p = doc.add_paragraph(t)
        fmt = p.paragraph_format
        if single:
            fmt.line_spacing = 1.0
        if indent:
            fmt.left_indent = Inches(0.5)
            if shape == "both_sides":
                fmt.right_indent = Inches(0.5)
        if shape == "footnote_ref":
            ref = OxmlElement("w:footnoteReference")
            ref.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}id", "1")
            p.add_run()._r.append(ref)
    for t in paras[3:]:
        doc.add_paragraph(t)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


def _range(text: str, para: str) -> tuple[int, int]:
    """The whole lines of ``para`` in ``text`` (its newline in), as
    ``QuoteParts`` gives a range."""
    a = text.index(para)
    return a, a + len(para) + 1


@pytest.mark.parametrize("shape", sorted(OWN_SIGNED))
def test_own_indented_text_with_a_sign_is_only_possible(shape, splitter):
    """Final review C1 (Ruling 25): the writer's own text set in by hand in
    ordinary formatting, in a paper with body prose. Its paragraphs carry a
    sign an earlier rule took for a quotation's, yet nothing is verified or
    counted: each is possible (measured and listed), and the paper measures
    exactly as the same paper with those paragraphs not set in (all 109)."""
    from original.features.docx_facts import facts_by_paragraph

    lines, sign = OWN_SIGNED[shape]
    text, plain = _own_paper(shape, True), _own_paper(shape, False)
    facts = [f for _, _, _, f in facts_by_paragraph(text)]
    assert len(facts) == len(lines) and all(f.extra_left_tenths >= 5 for f in facts)
    if sign is not None:  # the control carries the sign it is named for
        assert all(getattr(f, sign) for f in facts), shape
    else:
        assert all(line.endswith(").") for line in lines)
    assert not any(f.quote_style or f.list_item or f.heading_style for f in facts)
    found = bq.find(text)
    assert found == bq.QuoteParts([], [_range(text, t) for t in lines])
    assert _quote_parts(text) == [] and _possible_quotes(text) == found.possible
    assert bq.counted_ranges(text) == [] and bq.counted_by_rules(text) == []
    prose, data = pp.preprocess(text)
    # Measured as prose (the citation cleaner still drops a bracketed citation).
    assert all(t.split(" (")[0] in prose for t in lines) and data.block_quote_word_count == 0
    assert facts_by_paragraph(plain) == []  # not set in: no fact line at all
    assert np.array_equal(_vec(text), _vec(plain))


def test_a_hand_indented_quote_is_possible_until_the_teacher_sets_it_aside(both_switches):
    """A real quotation set in half an inch by hand, MLA style, with its
    citation in brackets: only possible, so measured as prose exactly as the
    same paragraph not set in. The teacher's "Set this part aside" counts it,
    and the paper then measures as the quote pasted with an indent, as the
    same quote in Word's Quote style does without a choice."""
    mla = SECOND + " (Smith 45)."
    text = _quoted("quote_manual", mla)
    assert _quote_parts(text) == []
    (part,) = _possible_quotes(text)
    assert part == _range(text, mla)
    assert bq.counted_ranges(text) == []
    prose, data = pp.preprocess(text)
    assert SECOND in prose and data.block_quote_word_count == 0
    assert np.array_equal(_vec(text), _vec(_quoted("body", mla)))
    chosen = po.chosen(text, po.validate(text, [list(part)], None))
    assert bq.counted_ranges(chosen) == [part]
    assert pp.preprocess(chosen)[1].block_quote_word_count == len(mla.split())
    assert np.array_equal(_vec(chosen), _vec(_pasted(mla)))
    styled = _quoted("quote_style", mla)
    assert _quote_parts(styled) == [_range(styled, mla)] == bq.counted_ranges(styled)
    assert np.array_equal(_vec(styled), _vec(_pasted(mla)))


# ── Measuring a .docx block quote (features.block_quotes.body_ops) ───────────

#: A quotation set in by hand with no other sign: only a possible block quote.
SECOND = (
    "Nay, in all these things we are more than conquerors through him that loved us, "
    "for neither death nor life shall separate us from the love of God."
)
#: A hymn typed as one Quote-style paragraph, its lines soft line breaks apart.
HYMN = [
    "Amazing grace, how sweet the sound",
    "That saved a wretch like me;",
    "I once was lost, but now am found,",
    "Was blind, but now I see.",
]


@pytest.fixture
def splitter(monkeypatch):
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")


@pytest.fixture
def both_switches(monkeypatch, splitter):
    monkeypatch.setenv("PAPER_PROFILE_ENABLED", "1")


def _quoted(kind: str = "quote_style", quote: str = KJV) -> str:
    """Mill's paragraphs with ``quote`` after the third, read from a .docx."""
    paras = _paras()
    items = [(t, "body") for t in paras[:3]] + [(quote, kind)]
    items += [(t, "body") for t in paras[3:]]
    return extract_text_from_bytes(_docx_with(items), "p.docx")


def _pasted(quote: str = KJV, paras: list[str] | None = None, at: int = 3) -> str:
    """The same paper pasted, ``quote`` indented after paragraph ``at``."""
    paras = _paras() if paras is None else paras
    return "\n\n".join(paras[:at] + [_indented(quote)] + paras[at:])


def _vec(text: str) -> np.ndarray:
    return np.asarray(feature_vector(text))


def _quote_parts(text: str) -> list[tuple[int, int]]:
    return [(r.start, r.end) for r in find_parts(text).quotes]


def _possible_quotes(text: str) -> list[tuple[int, int]]:
    return [(r.start, r.end) for r in find_parts(text).possible if r.kind == "block_quote"]


def test_indented_matches_the_test_helper():
    """The shape a verified quote takes in the measured body is the indented
    paste this module builds by hand (``_indented``), for any quote that
    wraps onto two lines or more."""
    for q in (KJV, SECOND, " ".join(HYMN), "\n".join(HYMN)):
        assert len(_indented(q).split("\n")) >= 2
        assert bq.indented(q) == _indented(q)


def test_teacher_can_measure_a_verified_quote_as_prose(both_switches):
    """Including a verified quote (the teacher's "Measure this part") measures
    it as prose: the .docx then measures exactly as it was read before the
    reader kept facts, the quote among the writer's words."""
    text = _quoted()
    (quote,) = _quote_parts(text)
    assert bq.counted_ranges(text) == [quote]
    chosen = po.chosen(text, po.validate(text, None, [list(quote)]))
    assert bq.counted_ranges(chosen) == []
    before_b = without_facts(text)  # the pre-B extraction: no fact lines, no tag
    assert not before_b.endswith(DOCX_TAG) and bq.counted_ranges(before_b) == []
    assert np.array_equal(_vec(chosen), _vec(before_b))
    assert not np.array_equal(_vec(text), _vec(before_b))


def test_teacher_setting_aside_a_possible_quote_counts_it(both_switches):
    """Setting aside exactly a possible block quote counts it toward the
    block-quote habit, as the rules count a verified one: the paper then
    measures as the verified case, all 109 measurements."""
    text = _quoted("quote_manual")
    assert _quote_parts(text) == []
    (part,) = _possible_quotes(text)
    assert bq.counted_ranges(text) == []
    chosen = po.chosen(text, po.validate(text, [list(part)], None))
    assert bq.counted_ranges(chosen) == [part]
    i = ALL_FEATURE_CODES.index("block_quote_rate")
    counted, verified = _vec(chosen), _vec(_quoted("quote_style"))
    assert counted[i] == verified[i] > _vec(text)[i]
    assert np.array_equal(counted, verified)
    assert np.array_equal(counted, _vec(_pasted()))


def _hymn_docx(stanzas: bool) -> str:
    """Mill's paragraphs with ``HYMN`` after the third as one Quote-style
    paragraph: its lines one soft line break apart, or with ``stanzas`` a
    blank line (two soft breaks) between its two halves."""
    from docx import Document

    paras = _paras()
    doc = Document()
    for t in paras[:3]:
        doc.add_paragraph(t)
    run = doc.add_paragraph(style="Quote").add_run()
    for k, line in enumerate(HYMN):
        if k:
            run.add_break()
            if stanzas and k == 2:
                run.add_break()
        run.add_text(line)
    for t in paras[3:]:
        doc.add_paragraph(t)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


@pytest.mark.parametrize("stanzas", [False, True], ids=["one_piece", "two_stanzas"])
def test_block_quote_with_line_breaks_is_kept_out_whole(stanzas, splitter):
    """Review Focus 4: a hymn typed with soft line breaks inside one
    Quote-style paragraph is kept out whole, every line, and every word
    counts toward the habit, exactly as the hymn pasted line by line with an
    indent."""
    text = _hymn_docx(stanzas)
    assert len(_quote_parts(text)) == (2 if stanzas else 1)
    prose, data = pp.preprocess(text)
    for words in ("Amazing grace", "wretch like me", "now am found", "now I see"):
        assert words not in prose
    assert data.block_quote_word_count == sum(len(line.split()) for line in HYMN)
    halves = [HYMN[:2], HYMN[2:]] if stanzas else [HYMN]
    block = "\n\n".join("\n".join("    " + line for line in half) for half in halves)
    paras = _paras()
    pasted = "\n\n".join(paras[:3] + [block] + paras[3:])
    assert pp.preprocess(text) == pp.preprocess(pasted)
    assert np.array_equal(_vec(text), _vec(pasted))


def _body_only_docx() -> str:
    """Mill's paragraphs and a list of sources, every one typed as body
    prose: no fact line anywhere, only the tag."""
    entries = [
        "Works Cited",
        "Arendt, Hannah. The Human Condition. U of Chicago P, 1998.",
        "Berlin, Isaiah. Four Essays on Liberty. Oxford UP, 1969.",
        "Rawls, John. A Theory of Justice. Harvard UP, 1971.",
    ]
    return extract_text_from_bytes(_docx_with([(t, "body") for t in _paras() + entries]), "p.docx")


def test_docx_without_quotes_measures_as_before_with_the_splitter_on(splitter):
    """Review Focus 5: a .docx with no indented paragraph carries only the
    tag, so its parts and its measured prose are those of the same text
    without the tag."""
    text = _body_only_docx()
    untagged = text[: -len(DOCX_TAG)]
    assert text.endswith(DOCX_TAG) and without_facts(text) == untagged

    def parts(t: str):  # a part running to the end of the text holds the tag
        found = find_parts(t)
        return [
            (r.kind, without_facts(t[r.start : r.end])) for r in [*found.set_aside, *found.possible]
        ]

    assert parts(text) == parts(untagged) and "back_matter" in dict(parts(text))
    assert _quote_parts(text) == [] and _possible_quotes(text) == []
    assert bq.counted_ranges(text) == []
    assert bq.body_ops(text, pp.body_segments(text)) == []
    assert pp._body(text) == pp._body(untagged)
    assert pp.preprocess(text) == pp.preprocess(untagged)
    assert np.array_equal(_vec(text), _vec(untagged))


def test_engine_view_matches_preprocess_on_docx_quotes(splitter):
    """The evidence page's mapped rebuild makes the same rewrite: it matches
    the engine byte for byte (``engine_view`` returns None otherwise), the
    quote is not in it, and no measured character maps to a fact line."""
    from original import evidence as ev

    ev.engine_view.cache_clear()
    for text in (_quoted(), _hymn_docx(True), _quoted("quote_manual")):
        view = ev.engine_view(text)
        assert view is not None
        assert view.prose.text == pp.preprocess(text)[0]
        assert all(text[o] not in (PAGE_MARK, " ") for o in view.prose.origin if o >= 0)
    assert "more than conquerors" not in ev.engine_view(_quoted()).prose.text
    ev.engine_view.cache_clear()


def test_paper_profile_lists_block_quotes(both_switches):
    """The paper profile lists a verified quote as set aside by the rules and
    a possible one as measured, both "Block quote", follows the teacher's
    choice for each, and counts the counted quotes' words."""
    from original.paper_profile import paper_profile

    paras = _paras()
    items = [(t, "body") for t in paras[:3]] + [(KJV, "quote_style")]
    items += [(t, "body") for t in paras[3:6]] + [(SECOND, "quote_manual")]
    items += [(t, "body") for t in paras[6:]]
    text = extract_text_from_bytes(_docx_with(items), "p.docx")
    profile = paper_profile(text)
    quotes = [p for p in profile["parts"] if p["kind"] == "block_quote"]
    assert [(p["label"], p["possible"], p["status"], p["by"]) for p in quotes] == [
        ("Block quote", False, "set_aside", "rules"),
        ("Block quote", True, "measured", "rules"),
    ]
    assert [p["words"] for p in quotes] == [len(KJV.split()), len(SECOND.split())]
    assert profile["quotes"]["block_quote_words"] == len(KJV.split())

    verified, possible = ([q["start"], q["end"]] for q in quotes)
    chosen = po.chosen(text, po.validate(text, [possible], [verified]))
    profile = paper_profile(chosen)
    quotes = [p for p in profile["parts"] if p["kind"] == "block_quote"]
    assert [(p["status"], p["by"]) for p in quotes] == [
        ("measured", "teacher"),
        ("set_aside", "teacher"),
    ]
    assert not [p for p in profile["parts"] if p["kind"] == "chosen"]
    assert profile["quotes"]["block_quote_words"] == len(SECOND.split())


def test_a_quote_whose_fact_line_is_cut_with_a_part_set_aside(both_switches):
    """A part set aside can end where a quote's own text starts, taking in the
    quote's fact line (here a teacher's range over the paragraph before; a
    list of sources ends at the next kept line the same way). Only the quote
    lies in the body, and only it is rewritten."""
    text = _quoted()
    (quote,) = _quote_parts(text)
    paras = _paras()
    before = text.index(paras[2])
    chosen = po.chosen(text, po.validate(text, [[before, quote[0]]], None))
    segments = pp.body_segments(chosen)
    assert any(s == quote[0] for s, _ in segments)  # the fact line is outside the body
    assert bq.counted_ranges(chosen) == [quote]
    expected = _pasted(paras=paras[:2] + paras[3:], at=2)
    assert pp.preprocess(chosen) == pp.preprocess(expected)
    assert np.array_equal(_vec(chosen), _vec(expected))

    # The same ops on any segments: an op starts at the quote's text when
    # its fact line lies outside them.
    cut = [(0, quote[0] - 15), (quote[0], len(text))]
    body = "".join(text[a:b] for a, b in cut)
    ((start, end, repl),) = bq.body_ops(text, cut)
    assert body[start:end] == KJV and repl == bq.indented(KJV)
    ((start, end, repl),) = bq.body_ops(text, [(0, len(text))])
    assert text[start : start + 15].strip() == "" and text[start + 15 : end] == KJV


@pytest.mark.parametrize("switch", ["0", "1"])
def test_a_paste_a_pdf_or_untagged_text_measures_as_before(switch, monkeypatch):
    """Anything not read from a .docx with facts carries no counted quote, so
    it measures exactly as before this rewrite existed (here, as with
    ``body_ops`` stubbed out), splitter on or off: an indented paste, a PDF's
    text, and a typed text carrying the characters of a fact line."""
    from original.features.docx_facts import ParagraphFacts, encode

    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", switch)
    fact = encode(ParagraphFacts(True, 8, True, True, True, False, False))
    paras = _paras()
    texts = [
        _pasted(),
        _pasted() + PDF_TAG,
        "\n\n".join(paras[:3] + [fact + "\n" + KJV] + paras[3:]),  # no tag: not a .docx
    ]
    now = [_vec(t) for t in texts]
    for t in texts:
        assert bq.counted_ranges(t) == [] and bq.body_ops(t, pp.body_segments(t)) == []
    monkeypatch.setattr(bq, "body_ops", lambda text, segments: [])
    for t, v in zip(texts, now, strict=True):
        assert np.array_equal(v, _vec(t))


def test_length_match_pieces_slice_the_body_with_quote_blocks(splitter):
    """The length match cuts past papers into pieces of the measured body
    (``preprocess._body``), which now holds each counted quote as an indented
    block: the pieces are slices of that body and hold every word once."""
    from original.quantum import length_match as lm

    text = _quoted()
    body = lm._body(text)
    assert body == pp._body(text) and _indented(KJV) in body
    assert lm.body_word_count(text) == len(body.split())
    pieces = lm.paper_pieces(text, 300)
    assert len(pieces) > 1 and all(p in body for p in pieces)
    assert [w for p in pieces for w in p.split()] == body.split()


def test_a_possible_quote_that_is_also_another_part_is_plain_removal(both_switches):
    """A possible block quote with exactly the range of another possible part
    (a set-in paragraph alone on the first page, too long for a title page
    and no sentence, is also a possible title page): setting it aside
    removes it, and nothing is counted."""
    from docx import Document
    from docx.shared import Inches

    own = " ".join(["and the long road goes on past the hill"] * 15)
    paras = _paras()[3:]
    doc = Document()
    doc.add_paragraph(own).paragraph_format.left_indent = Inches(0.5)
    doc.add_paragraph(paras[0]).paragraph_format.page_break_before = True
    for p in paras[1:]:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text_from_bytes(buf.getvalue(), "p.docx")
    (part,) = _possible_quotes(text)
    kinds = sorted(r.kind for r in find_parts(text).possible if (r.start, r.end) == part)
    assert kinds == ["block_quote", "title_page"]
    chosen = po.chosen(text, po.validate(text, [list(part)], None))
    assert bq.counted_ranges(chosen) == []
    prose, data = pp.preprocess(chosen)
    assert "long road" not in prose and data.block_quote_word_count == 0
    assert "long road" in pp.preprocess(text)[0]


def _share_paper(n_body: int) -> str:
    """``n_body`` long body paragraphs, then KJV in a quotation style."""
    long = _paras()[3]
    words = long.split()
    piece = " ".join(words[:60])
    return extract_text_from_bytes(
        _docx_with([(piece, "body")] * n_body + [(KJV, "quote_style")]), "p.docx"
    )


def test_counted_quotes_are_capped_at_a_share_of_the_body(splitter, caplog):
    """Ruling 20: if counted quotes would take more than ``MAX_COUNTED_SHARE``
    of the measured body's words (counted before any quote is removed), none
    is counted: each is measured as prose and listed as possible, and one
    warning with no text of the paper is logged."""
    assert bq.MAX_COUNTED_SHARE == 0.40
    q = len(KJV.split())
    # 60 words a body paragraph: the share is q / (q + 60 n).
    under = next(n for n in range(1, 20) if q <= 0.40 * (q + 60 * n))
    over = under - 1
    assert q / (q + 60 * under) <= 0.40 < q / (q + 60 * over)

    text = _share_paper(under)
    (quote,) = _quote_parts(text)
    with caplog.at_level(logging.WARNING, logger="original.features.block_quotes"):
        assert bq.counted_ranges(text) == [quote]
    assert not caplog.records
    assert "more than conquerors" not in pp.preprocess(text)[0]

    text = _share_paper(over)
    (quote,) = _quote_parts(text)
    bq._counted.cache_clear()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="original.features.block_quotes"):
        assert bq.counted_ranges(text) == []
        assert bq.counted_ranges(text) == []  # decided once per text
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and "conquerors" not in record.getMessage()
    assert bq.body_ops(text, pp.body_segments(text)) == []
    assert "more than conquerors" in pp.preprocess(text)[0]

    from original.paper_profile import paper_parts

    (listed,) = [p for p in paper_parts(text) if p["kind"] == "block_quote"]
    assert (listed["possible"], listed["status"], listed["by"]) == (True, "measured", "rules")


def test_a_quote_opening_the_body_after_a_title_page_is_kept_out(splitter):
    """A title page set aside, then a page break, then a quote in a quotation
    style: only whitespace stands before the quote in the body, so its block
    starts the body and the cleaner removes and counts it, as it does a
    quote opening a paper with no title page."""
    from docx import Document
    from docx.enum.text import WD_BREAK

    from original import evidence as ev

    paras = _paras()[3:]

    def paper(title: bool) -> str:
        doc = Document()
        if title:
            for line in ("Jordan Reyes", "Professor Hartley", "PHIL 210", "14 March 2026"):
                doc.add_paragraph(line)
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        doc.add_paragraph(KJV, style="Quote")
        for p in paras:
            doc.add_paragraph(p)
        buf = io.BytesIO()
        doc.save(buf)
        return extract_text_from_bytes(buf.getvalue(), "p.docx")

    titled, plain = paper(True), paper(False)
    assert [r.kind for r in find_parts(titled).set_aside] == ["title_page"]
    for text in (titled, plain):
        assert len(bq.counted_ranges(text)) == 1
        prose, data = pp.preprocess(text)
        assert "more than conquerors" not in prose
        assert data.block_quote_word_count == len(KJV.split())
        ev.engine_view.cache_clear()
        assert ev.engine_view(text) is not None
    assert pp.preprocess(titled) == pp.preprocess(plain)
    assert pp.preprocess(plain) == pp.preprocess("\n\n".join([_indented(KJV), *paras]))
    ev.engine_view.cache_clear()


# ── A quote counts only if the cleaner removes its block (fix round 1) ───────


def _tab_docx() -> str:
    """Mill's paragraphs each started with a Tab (a paragraph indent typed
    into the text, which the reader keeps), KJV in Word's Quote style after
    the third."""
    from docx import Document

    paras = _paras()
    doc = Document()
    for t in paras[:3]:
        doc.add_paragraph("\t" + t)
    doc.add_paragraph(KJV, style="Quote")
    for t in paras[3:]:
        doc.add_paragraph("\t" + t)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "p.docx")


def test_on_a_tab_indented_paper_a_quote_is_possible_and_measured(both_switches):
    """Every paragraph started with a Tab: once the quote is indented too,
    the cleaner reads indentation as the paper's paragraph style and removes
    nothing, as it does for the same paper pasted with the quote indented.
    So the quote does not count: it is measured, listed as possible, no
    words are claimed for it, and the teacher's "Set this part aside" removes
    it as plain removal."""
    from original.paper_profile import paper_profile

    text = _tab_docx()
    (quote,) = _quote_parts(text)  # the rules verify it
    paras = _paras()
    tabbed = ["\t" + p for p in paras]
    pasted = "\n\n".join(tabbed[:3] + [_indented(KJV)] + tabbed[3:])
    assert pp.preprocess(pasted)[1].block_quote_word_count == 0  # the cleaner's own rule
    assert bq.counted_ranges(text) == [] and bq.counted_by_rules(text) == []
    assert bq.body_ops(text, pp.body_segments(text)) == []
    prose, data = pp.preprocess(text)
    assert "Who shall separate us" in prose and data.block_quote_word_count == 0
    profile = paper_profile(text)
    (part,) = [p for p in profile["parts"] if p["kind"] == "block_quote"]
    assert (part["possible"], part["status"], part["by"]) == (True, "measured", "rules")
    assert profile["quotes"]["block_quote_words"] == 0

    chosen = po.chosen(text, po.validate(text, [list(quote)], None))
    assert bq.counted_ranges(chosen) == []
    prose, data = pp.preprocess(chosen)
    assert "Who shall separate us" not in prose and data.block_quote_word_count == 0
    (part,) = [p for p in paper_profile(chosen)["parts"] if p["kind"] == "block_quote"]
    assert (part["status"], part["by"]) == ("set_aside", "teacher")


def test_a_piece_after_a_line_of_spaces_does_not_count(splitter):
    """A Quote-style paragraph whose two pieces are parted by a line holding
    only a space: the cleaner removes an indented block only at the start of
    the text or after a truly blank line, so the second piece's block would
    stay. That piece does not count and is measured; the first one does."""
    from docx import Document

    first, second = " ".join(HYMN[:2]), " ".join(HYMN[2:])
    paras = _paras()
    doc = Document()
    for t in paras[:3]:
        doc.add_paragraph(t)
    run = doc.add_paragraph(style="Quote").add_run(first)
    run.add_break()
    run.add_text(" ")
    run.add_break()
    run.add_text(second)
    for t in paras[3:]:
        doc.add_paragraph(t)
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text_from_bytes(buf.getvalue(), "p.docx")
    assert "\n \n" in text
    one, two = _quote_parts(text)
    assert bq.counted_ranges(text) == [one]
    prose, data = pp.preprocess(text)
    assert "wretch like me" not in prose and "now I see" in prose
    assert data.block_quote_word_count == len(first.split())


def test_a_spaced_block_typed_into_the_docx_does_not_disturb_the_count(splitter):
    """Two lines the writer typed with four leading spaces (a soft line break
    apart, no indent of their own, so no fact line) are an indented block to
    the citation cleaner too, before the Quote-style quote. Reading off what
    the cleaner removes skips that block (it is no counted quote) and still
    finds the quote's own, so the quote counts; the cleaner treats the typed
    block exactly as it would without facts."""
    from docx import Document

    paras = _paras()
    spaced = ["    I set these two lines in with spaces,", "    as a paste would carry them."]
    doc = Document()
    for t in paras[:3]:
        doc.add_paragraph(t)
    run = doc.add_paragraph().add_run(spaced[0])
    run.add_break()
    run.add_text(spaced[1])
    for t in paras[3:5]:
        doc.add_paragraph(t)
    doc.add_paragraph(KJV, style="Quote")
    for t in paras[5:]:
        doc.add_paragraph(t)
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text_from_bytes(buf.getvalue(), "p.docx")
    assert "\n".join(spaced) in text
    (quote,) = _quote_parts(text)
    assert bq.counted_ranges(text) == [quote]
    prose, data = pp.preprocess(text)
    assert "set these two lines" not in prose and "more than conquerors" not in prose
    spaced_words = sum(len(line.split()) for line in spaced)
    assert data.block_quote_word_count == spaced_words + len(KJV.split())
    plain = without_facts(text)
    assert pp.preprocess(plain)[1].block_quote_word_count == spaced_words


def test_a_teachers_exclude_counts_whatever_the_share(both_switches):
    """The share cap is a rule about the rules' own verified quotes. A
    teacher setting aside a possible quote counts it whatever the share
    (``part_overrides.MAX_EXCLUDED_SHARE`` bounds the choice), and never
    returns the rules' quotes to the prose."""
    from original.paper_profile import paper_parts

    piece = " ".join(_paras()[3].split()[:60])
    items = [(piece, "body")] * 2 + [(KJV, "quote_style"), (piece, "body")]
    items += [(SECOND, "quote_manual")]
    text = extract_text_from_bytes(_docx_with(items), "p.docx")
    (quote,) = _quote_parts(text)
    (possible,) = _possible_quotes(text)
    assert bq.counted_ranges(text) == [quote]
    together = len(KJV.split()) + len(SECOND.split())
    assert together > bq.MAX_COUNTED_SHARE * (3 * 60 + together)  # over the share together
    chosen = po.chosen(text, po.validate(text, [list(possible)], None))
    assert bq.counted_ranges(chosen) == [quote, possible]
    prose, data = pp.preprocess(chosen)
    assert "Who shall separate us" not in prose and "neither death nor life" not in prose
    assert data.block_quote_word_count == together
    listed = [(p["possible"], p["status"], p["by"]) for p in paper_parts(chosen)]
    assert (False, "set_aside", "rules") in listed and (True, "set_aside", "teacher") in listed
