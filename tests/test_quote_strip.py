"""Quoted words left out of the measured prose (``QUOTE_STRIP_ENABLED``, the
``quote`` measurement bit; ``features/quotes.py``).

Off (the default) nothing changes: the 40-word quote rule and the indented
block rule stay what they were. On, every double-quoted quotation of 8 words
or more leaves the measured prose too, with the student's own sentence kept
whole around it. The prose between two quotations is never removed (the
2026-10-24 bug class), single marks are never read, and a quotation over
paragraphs is removed only when written the usual way.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import matter, paragraphs, text_rules
from original.features import preprocess as pp
from original.features import quotes as q
from original.features import rules_stamp as rs

LQ, RQ = "“", "”"
EIGHT = "we are more than conquerors through him that loved us"  # 10 words
SEVEN = "a light to the nations and peoples"  # 7 words


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in (
        "FEATURE_SET",
        "MATTER_SPLITTER_ENABLED",
        "PARAGRAPH_BREAKS_ENABLED",
        "QUOTE_STRIP_ENABLED",
        "PAPER_PROFILE_ENABLED",
        "UPLOAD_ALSO_MEASURE",
    ):
        monkeypatch.delenv(name, raising=False)


def prose(text: str, measurement: str = "quote") -> str:
    with ff.measuring(measurement):
        return pp.preprocess(text)[0]


# ── Measurement ids, switch and stamp ────────────────────────────────────────


def test_every_id_has_a_quote_twin():
    base = {k: v for k, v in ff.MEASUREMENTS.items() if not v[3]}
    assert len(base) == 12
    for mid, key in base.items():
        twin = "quote" if mid == "v1" else mid + "+quote"
        assert ff.MEASUREMENTS[twin] == (*key[:3], True)
    assert len(ff.MEASUREMENTS) == 24


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "v1"),
        ({"QUOTE_STRIP_ENABLED": "0"}, "v1"),
        ({"QUOTE_STRIP_ENABLED": "1"}, "quote"),
        ({"QUOTE_STRIP_ENABLED": "on", "MATTER_SPLITTER_ENABLED": "1"}, "matter+quote"),
        (
            {"QUOTE_STRIP_ENABLED": "1", "FEATURE_SET": "3", "PARAGRAPH_BREAKS_ENABLED": "1"},
            "fs3+para+quote",
        ),
    ],
)
def test_requested_measurement(monkeypatch, env, expected):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert ff.requested_measurement() == expected
    assert ff.current_measurement() == expected


def test_cache_key_unchanged_with_the_switch_off():
    with ff.measuring("v1"):
        assert ff.cache_key() == (1, False)
    with ff.measuring("para"):
        assert ff.cache_key() == (1, False, True)
    with ff.measuring("quote"):
        assert ff.cache_key() == (1, False, False, True)


def test_without_text_v3_keeps_the_quote_bit():
    with ff.measuring("fs3+quote"):
        with ff.without_text_v3():
            assert ff.current_measurement() == "fs2+quote"


def test_stamps():
    m, p, qv = matter.RULES_VERSION, paragraphs.RULES_VERSION, q.RULES_VERSION
    assert rs.stamp("quote") == f"q{qv}"
    assert rs.stamp("matter+quote") == f"m{m}.q{qv}"
    assert rs.stamp("para+quote") == f"p{p}.q{qv}"
    assert rs.stamp("fs2+matter+para+quote") == f"m{m}.p{p}.q{qv}"
    t = rs.stamp("fs3+matter+para+quote")
    assert t.startswith(f"t{text_rules.RULES_VERSION}.b") and t.endswith(f".m{m}.p{p}.q{qv}")
    assert rs.uses_rules("quote") and rs.uses_rules("fs2+quote")
    # The ids without the bit are stamped exactly as before.
    assert rs.stamp("v1") is None and rs.stamp("matter") == m and rs.stamp("para") == f"p{p}"


@pytest.mark.parametrize("mid", ["quote", "fs2+quote", "matter+para+quote", "fs3+quote"])
def test_current_needs_todays_quote_version(mid):
    assert rs.current(mid, rs.stamp(mid))
    assert not rs.current(mid, None)  # never unstamped: the ids are new
    stale = str(rs.stamp(mid)).replace(f"q{q.RULES_VERSION}", f"q{q.RULES_VERSION + 1}")
    assert not rs.current(mid, stale)
    # The same id's stamp without the quote part is not current either.
    assert not rs.current(mid, rs.stamp(mid.removesuffix("+quote") if mid != "quote" else "v1"))


def test_parse_keeps_reading_old_stamps():
    assert rs.parse(2) == {"m": 2}
    assert rs.parse("p1") == {"p": 1}
    assert rs.parse("m2.p1") == {"m": 2, "p": 1}
    assert rs.parse("m2.p1.q1") == {"m": 2, "p": 1, "q": 1}
    assert rs.parse("q3") == {"q": 3}
    assert rs.parse("t2.b0123abcd.q1") == {"t": 2, "b": "0123abcd", "q": 1}
    assert rs.parse("q1.m2") is None


# ── Off: byte-identical ──────────────────────────────────────────────────────


TEXTS = [
    f'Paul says "{EIGHT}" (Rom 8:37). Then he turns to Israel.',
    f"Jesus said, {LQ}I am the way, the truth, and the life.{RQ} So I think.",
    f"Paul writes:\n\n{LQ}{EIGHT}.\n\n{LQ}{EIGHT}.{RQ}\n\nThat is all.",
]


@pytest.mark.parametrize("text", TEXTS)
def test_off_measures_every_quote_as_before(monkeypatch, text):
    before = pp.preprocess(text)
    monkeypatch.setenv("QUOTE_STRIP_ENABLED", "0")
    assert pp.preprocess(text) == before
    assert EIGHT.split()[3] in before[0] or "truth" in before[0]


# ── The rule ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("marks", [('"', '"'), (LQ, RQ)])
def test_eight_words_or_more_left_out(marks):
    o, c = marks
    out = prose(f"Paul says {o}{EIGHT}{c} in chapter eight.")
    assert out == "Paul says in chapter eight."


@pytest.mark.parametrize("marks", [('"', '"'), (LQ, RQ)])
def test_under_eight_words_stays(marks):
    o, c = marks
    text = f"Israel was called {o}{SEVEN}{c} by the prophet, and {o}grace{c} matters."
    assert prose(text) == prose(text, "v1")


def test_single_marks_are_never_read():
    for o, c in (("'", "'"), ("‘", "’")):
        text = f"Paul says {o}{EIGHT}{c} and the students' work goes on."
        assert prose(text) == prose(text, "v1")


@pytest.mark.parametrize(
    "between",
    [
        "and then, in my own words, the argument runs on about law and sin and the promise",
        "x " * 60,
    ],
)
@pytest.mark.parametrize("marks", [('"', '"'), (LQ, RQ), ('"', RQ)])
def test_prose_between_two_short_quotes_is_kept(marks, between):
    o, c = marks
    text = f"He calls it {o}good news{c} {between} before he calls it {o}the power of God.{c} End."
    out = prose(text)
    assert between.strip() in out


def test_prose_between_two_long_quotes_is_kept():
    own = "and here I say something of my own about it at some length"
    text = f'He says "{EIGHT}" {own} "{EIGHT}" again.'
    assert prose(text) == f"He says {own} again."


@pytest.mark.parametrize(
    "text",
    [
        f'He said "{EIGHT} and never closed it. Then more of my prose here.',  # unclosed
        f'He said "{EIGHT} "nested words here" and more" after.',  # nested double
        f"He said {LQ}{EIGHT}\n\nand the next paragraph closes{RQ} here.",  # blank line inside
    ],
)
def test_unclear_marks_keep_the_text(text):
    assert prose(text) == prose(text, "v1")


def test_quotation_over_paragraphs_written_the_usual_way():
    text = f"Paul writes:\n\n{LQ}{EIGHT}.\n\n{LQ}{EIGHT}.{RQ} (Rom 8:37)\n\nThat is all I say."
    out = prose(text)
    assert "conquerors" not in out and "That is all I say." in out and "Paul writes:" in out


def test_quotation_over_paragraphs_needs_a_close():
    text = f"Paul writes:\n\n{LQ}{EIGHT}.\n\n{LQ}{EIGHT}.\n\nThat is all I say."
    assert prose(text) == prose(text, "v1")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A frame around the quotation keeps the student's sentence.
        (
            f"As Paul writes, {LQ}{EIGHT},{RQ} which shows his hope.",
            "As Paul writes, which shows his hope.",
        ),
        # The quotation ends the sentence: the full stop stays, the
        # introducing comma goes, the next sentence is not joined to it.
        (f'Paul writes, "{EIGHT}." Then he turns.', "Paul writes. Then he turns."),
        # A citation after it is looked past.
        (f'Paul writes, "{EIGHT}" (Rom 8:37). Then he turns.', "Paul writes. Then he turns."),
        # A quoted question is not the student's question.
        (
            'Paul asks: "Who shall separate us from the love of Christ?" He answers no.',
            "Paul asks. He answers no.",
        ),
        # A quotation opening the sentence.
        (f"{LQ}{EIGHT},{RQ} Paul says in Romans.", "Paul says in Romans."),
        # Two quotations side by side.
        (f'He says "{EIGHT}", "{EIGHT}." Then more.', "He says. Then more."),
        # The end of the text.
        (f'Paul writes, "{EIGHT}."', "Paul writes."),
    ],
)
def test_the_students_sentence_keeps_its_shape(text, expected):
    assert prose(text) == expected


def test_citation_data_does_not_move():
    text = f'Paul says "{EIGHT}" (Rom 8:37). He calls it "grace" (Smith 2019, 44).'
    with ff.measuring("v1"):
        a = pp.preprocess(text)[1]
    with ff.measuring("quote"):
        b = pp.preprocess(text)[1]
    a.prose_word_count = b.prose_word_count = 0
    assert a == b


def test_block_quote_rules_are_unchanged_under_quote():
    long = " ".join([EIGHT] * 5)
    indented = "\n".join("    " + w for w in (long[:150], long[150:]))
    text = f"My words first.\n\n{indented}\n\nMy words after, as {LQ}{long}{RQ} said."
    out = prose(text)
    assert (
        "conquerors" not in out and "My words first." in out and "My words after, as said." in out
    )


# ── Report-only share ────────────────────────────────────────────────────────


def test_quoted_share_counts_words_inside_marks():
    assert q.quoted_share(f'I say "{EIGHT}" and "grace" here.') == (11, 15)
    assert q.quoted_share("No quotes at all.") == (0, 4)


# ── The coverage table (validation/quote_strip/README.md) ───────────────────


def test_coverage_table():
    pytest.importorskip("docx")
    from validation.quote_strip import coverage

    lo, me = "left out", "measured"
    expected = {
        "Long quote (52 words), curly marks": (lo, lo, lo, lo),
        "Long quote (52 words), straight marks": (lo, lo, lo, lo),
        "Inline quote, 11 words, curly": (me, me, lo, lo),
        "Inline quote, 11 words, straight": (me, me, lo, lo),
        "Inline quote, 7 words, straight": (me, me, me, me),
        "Scare quote / term, 2 words": (me, me, me, me),
        "Scripture, 10 words, curly": (me, me, lo, lo),
        "Two short quotes: the prose between them": (me, me, me, me),
        "Single marks, 11 words, curly": (me, me, me, me),
        "Single marks, 11 words, straight": (me, me, me, me),
        "Indented paste, 52 words": (lo, lo, lo, lo),
        "Unindented paste block, no marks": (me, me, me, me),
        "Quote over two paragraphs (convention)": (me, me, lo, lo),
        "Hand-indented .docx (0.5 in)": (me, me, me, me),
        "Quotation-style .docx": (me, lo, me, lo),
        "PDF block quote (indent lost)": (me, me, me, me),
    }
    ids = ("v1", "matter", "quote", "matter+quote")
    got = {label: tuple(coverage.status(t, m) for m in ids) for label, t in coverage.ROWS}
    assert got == expected


def test_stray_marks_around_a_removed_quote_keep_the_prose():
    """Score review 2026-12-10: removing an 8+ word quotation must not let the
    long-quote rule pair an unclosed mark with a stray closing one."""
    own = " ".join(["the student explains the point in plain words"] * 6)
    text = (
        f'He wrote "unclosed {own}. Paul writes, "we are more than conquerors '
        f'through him that loved us today" and {own}. end of it" said I.'
    )
    with ff.measuring("v1"):
        kept_v1 = len(pp._clean_prose(text).split())
    with ff.measuring("quote"):
        kept_quote = len(pp._clean_prose(text).split())
    assert kept_v1 > 100
    # Only the 13-word quotation itself goes.
    assert kept_v1 - kept_quote <= 14
