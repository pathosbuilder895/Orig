"""Which quotation shapes are measured as the writer's prose, per measurement.

Each row builds a short paper whose quotation carries a marker word
(``QMARK``) that appears nowhere else, measures it with
``features.preprocess.preprocess`` under each measurement id, and reports
whether the marker survives into the measured prose: ``left out`` (gone),
``measured`` (still there). The .docx rows are real .docx files read by the
upload reader; the PDF row is the text pypdf gives (no indent survives),
ending with the PDF tag the reader adds.

Run: ``python -m validation.quote_strip.coverage`` (prints a Markdown table).
"""

from __future__ import annotations

import io
import sys
import textwrap

from original.features import feature_flags as ff
from original.features.matter import PDF_PAGE_BREAK, PDF_TAG
from original.features.preprocess import preprocess

QMARK = "zephyrine"

OWN = (
    "I begin with the question of grace because it shapes everything that "
    "follows in this paper. My claim is modest, and I will try to keep it "
    "that way as the argument goes on."
)
OWN2 = (
    "The second half of the chapter turns to the church at Rome and to what "
    "Paul expects of it. I read this turn as pastoral rather than polemical."
)
OWN3 = "So the passage asks less of our theory than of our patience, and I think that is right."

LONG = (
    "For I am persuaded that neither death nor life nor angels nor "
    "principalities nor powers nor things present nor things to come nor "
    f"height nor depth nor any other {QMARK} creature shall be able to "
    "separate us from the love of God which is in Christ Jesus our Lord, "
    "and this is the ground of our hope"
)  # 52 words
MID = f"we are more than conquerors through him that {QMARK} loved us"  # 11 words
SHORT = f"{QMARK} grace"  # 2 words (a term / scare quote)
SEVEN = f"a light to the {QMARK} nations, Isaiah"  # 7 words
SCRIPTURE = f"I am the way, the truth, and the {QMARK} life"  # 10 words


def _paper(middle: str) -> str:
    return f"{OWN}\n\n{middle}\n\n{OWN2}\n\n{OWN3}"


def _indented(q: str) -> str:
    return "\n".join("    " + ln for ln in textwrap.wrap(q, width=70, break_long_words=False))


def _docx(kind: str) -> str:
    from docx import Document
    from docx.shared import Inches

    from original.upload_utils import extract_text_from_bytes

    doc = Document()
    doc.add_paragraph(OWN + " As Paul puts it in Romans:")
    if kind == "style":
        doc.add_paragraph(LONG + ".", style="Quote")
    else:
        p = doc.add_paragraph(LONG + ".")
        p.paragraph_format.left_indent = Inches(0.5)
        p.paragraph_format.first_line_indent = Inches(0)
    doc.add_paragraph(OWN2)
    doc.add_paragraph(OWN3)
    buf = io.BytesIO()
    doc.save(buf)
    return extract_text_from_bytes(buf.getvalue(), "paper.docx")


def _pdf() -> str:
    lines = textwrap.wrap(OWN + " As Paul puts it in Romans:", width=80)
    lines += textwrap.wrap(LONG + " (Rom 8:38-39).", width=70)
    lines += textwrap.wrap(OWN2, width=80)
    page2 = textwrap.wrap(OWN3, width=80)
    return "\n".join(lines) + PDF_PAGE_BREAK + "\n".join(page2) + PDF_TAG


#: (row label, text). The quote in each row holds QMARK.
ROWS: list[tuple[str, str]] = [
    ("Long quote (52 words), curly marks", _paper(f"Paul writes, “{LONG}.” {OWN3}")),
    ("Long quote (52 words), straight marks", _paper(f'Paul writes, "{LONG}." {OWN3}')),
    ("Inline quote, 11 words, curly", _paper(f"Paul says “{MID}” (Rom 8:37). {OWN3}")),
    ("Inline quote, 11 words, straight", _paper(f'Paul says "{MID}" (Rom 8:37). {OWN3}')),
    (
        "Inline quote, 7 words, straight",
        _paper(f'Israel is called "{SEVEN}" in my reading. {OWN3}'),
    ),
    (
        "Scare quote / term, 2 words",
        _paper(f'This is what some call "{SHORT}" in the tradition. {OWN3}'),
    ),
    ("Scripture, 10 words, curly", _paper(f"Jesus said, “{SCRIPTURE}” (John 14:6). {OWN3}")),
    (
        "Two short quotes: the prose between them",
        _paper(
            f'He calls it "good news" and then, in my own words, the {QMARK} '
            f"argument runs on for a long while about law, sin, flesh and spirit, "
            f"and about the promise made to Abraham long before the law came, "
            f'before he finally calls it "the power of God." {OWN3}'
        ),
    ),
    ("Single marks, 11 words, curly", _paper(f"Paul says ‘{MID}’ (Rom 8:37). {OWN3}")),
    ("Single marks, 11 words, straight", _paper(f"Paul says '{MID}' (Rom 8:37). {OWN3}")),
    ("Indented paste, 52 words", _paper(f"As Paul puts it:\n\n{_indented(LONG + '.')}\n\n{OWN3}")),
    ("Unindented paste block, no marks", _paper(f"As Paul puts it:\n\n{LONG}.\n\n{OWN3}")),
    (
        "Quote over two paragraphs (convention)",
        _paper(f"Paul writes:\n\n“{LONG}.\n\n“{MID}.”\n\n{OWN3}"),
    ),
    ("Hand-indented .docx (0.5 in)", _docx("manual")),
    ("Quotation-style .docx", _docx("style")),
    ("PDF block quote (indent lost)", _pdf()),
]


def status(text: str, measurement: str) -> str:
    with ff.measuring(measurement):
        prose, _ = preprocess(text)
    return "measured" if QMARK in prose else "left out"


def table(measurements: list[str]) -> str:
    out = ["| Quote shape | " + " | ".join(measurements) + " |"]
    out.append("|---|" + "---|" * len(measurements))
    for label, text in ROWS:
        out.append(f"| {label} | " + " | ".join(status(text, m) for m in measurements) + " |")
    return "\n".join(out)


if __name__ == "__main__":
    ids = sys.argv[1:] or [
        m for m in ("v1", "matter", "quote", "matter+quote") if m in ff.MEASUREMENTS
    ]
    print(table(ids))
