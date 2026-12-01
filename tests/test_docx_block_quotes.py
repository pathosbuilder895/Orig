"""A Word block quote is measured like the same quote pasted with an indent.

Today the .docx reader keeps paragraph text and drops indent and style, so a
block quote in a .docx is measured as the writer's prose while the same quote
pasted with a 4-space indent is removed by the citation cleaner. The format
test records that gap as known-red T-82 (blocker marker: it must start passing
when the reader is fixed, and the marker then comes off). The negative
controls hold the other side: a writer's own indented short text must keep
measuring as prose, whatever the reader learns to do with indents.
"""

from __future__ import annotations

import io
import textwrap

import numpy as np
import pytest

from original.constants import ALL_FEATURE_CODES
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


@pytest.mark.blocker
def test_docx_block_quote_measures_as_the_indented_paste(monkeypatch):
    """T-82: a .docx block quote is measured as prose, the indented paste is not."""
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    paras = _paras()
    items = [(t, "body") for t in paras[:3]] + [(KJV, "quote_style")]
    items += [(t, "body") for t in paras[3:]]
    docx_text = extract_text_from_bytes(_docx_with(items), "p.docx")
    paste_text = "\n\n".join(paras[:3] + [_indented(KJV)] + paras[3:])
    assert np.array_equal(feature_vector(docx_text), feature_vector(paste_text))


def test_the_paste_side_really_strips_the_quote(monkeypatch):
    """Witness for the xfail: the indented paste differs from the quote as prose."""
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
