"""Corrected text handling, used only under ``FEATURE_SET=3`` (``fs3``).

Every habit reads the same cleaned text, split into words and sentences by
``features/tier1.py`` and ``features/preprocess.py``. The 2026-12-07 review of
all 97 switched-on habits found four faults there that every habit inherits:

1. The footnote-number rule (``preprocess._FOOTNOTE_SUPERSCRIPT``) deleted
   digits that follow a colon or comma after a digit, so "John 3:16" became
   "John 3:" and "20,000" became "20,".
2. A word typed with a straight apostrophe ("don't") was dropped from the
   word list, and the same word typed with a curly apostrophe, as Word and
   Google Docs type it ("don’t"), was split into two words ("don", "t"), so
   word counts and every per-100-words rate changed with the keyboard.
3. The sentence splitter did not split after a closing quote or bracket
   (*She said "Stop." Then she left.* stayed one sentence), and it split after
   "St.", "e.g.", "et al." and similar when a capital followed.
4. Headings and title-block lines were glued onto the first sentence after
   them.

The functions here are the corrected versions. ``tier1`` and ``preprocess``
call them only when ``feature_flags.text_v3()`` is on, so with ``FEATURE_SET``
unset, ``1`` or ``2`` every measurement is byte-for-byte what it was.

``RULES_VERSION`` is stamped on every stored ``fs3`` measurement
(``features/rules_stamp.py``); raise it whenever a rule here changes what is
measured, so stored past-paper measurements made under older rules are
treated as missing and measured again by ``scripts/backfill_measurements.py``.
"""

from __future__ import annotations

import re

#: Version of every FEATURE_SET=3 rule: this module's text handling AND the
#: fs3 habit rules in every features module (tier1-tier10, tier16, prosodic,
#: pipeline, opportunity, lexicon_v2: any code behind
#: ``feature_flags.text_v3()``). Raise it whenever one of
#: them changes what is measured, so stored fs3 measurements go stale
#: (``rules_stamp``) and are measured again by the backfill. 2 since the
#: habit-audit counting fixes of 2026-12-10 (dashes, commands, linking uses,
#: clauses per 100 words, 250-word pieces, and the rest of that round), so any
#: fs3 measurement stored under the earlier rules is measured again. 3 since
#: 2026-12-14: list style no longer drops lettered items from a paper that
#: also has roman-numeral items (the two patterns never matched the same line).
#: 4 invalidates older FS3 vectors after changing exclusions, event roles
#: and availability. Earlier feature sets keep their original measurements.
#: 5 since the answer-key repairs of 2026-12-23 (validation/answer_key):
#: every passive verb, contractions of I and we, citations in brackets,
#: comma splices, lists, commands after an opener, and the rest of that round.
#: 6 since 2026-12-23: people named Grace or Christian are not theology words.
#: 7 since 2026-12-24 (validation/habit_answer_key): "8:30" and "20,000" are one
#: word, "the best book I've read" is not "Book I", "felt rushed" is not
#: passive, and a "that" in the sentence before no longer hides "might".
#: 8 since 2026-12-24 (docs/research/2026-12-24-every-habit-checked.md): sounds
#: come from the CMU dictionary, one finder reads every citation, and about
#: thirty whole-paper habits follow their approved definitions.
#: 9 since 2026-12-24 (docs/research/2026-12-24-quotes-and-cites-sources.md):
#: every citation the finder reads marks its sentence as quoting or citing a source.
RULES_VERSION = 9

# Internal non-word separator. Do not manufacture a word, a grammatical
# relation or punctuation across a removed passage. Never stored as user text.
GAP = "\ufffc"


# ── 1. Footnote numbers ──────────────────────────────────────────────────────

#: A footnote number attached to a word or punctuation, as before, but never
#: digits that continue a number ("3:16", "20,000", "1.5", "2:30") or open a
#: quotation ('"3 is not enough."').
FOOTNOTE_SUPERSCRIPT = re.compile(
    r"(?<=[a-zA-Z.,;:!?\"’”])(?<!\d[.,:;])(?<!^\")(?<!\s\")\^?\d{1,3}(?=[\s,.]|$)",
    re.MULTILINE,
)

# ── 2. Words ─────────────────────────────────────────────────────────────────

_APOSTROPHES = "'’"

#: A word with at most one inner apostrophe, straight or curly: "don't",
#: "don’t", "God's", "o'clock"; or a number with its inner commas, points or
#: colons, which is one word ("20,000", "3.5", "8:30", "3:16").
_TOKEN = re.compile(r"\b\d+(?:[.,:]\d+)+\b|\b\w+(?:['’]\w+)?\b")


def tokenize(text: str) -> list[str]:
    """Words and numbers, keeping one inner apostrophe of either kind and a
    number's inner commas, points and colons."""
    return _TOKEN.findall(text)


def straight(token: str) -> str:
    """The token with a curly apostrophe typed as a straight one."""
    return token.replace("\u2019", "'")


def is_word(token: str) -> bool:
    """A token made of letters, apart from one inner apostrophe."""
    bare = token.replace("'", "").replace("’", "")
    return bare.isalpha() and (bare == token or token[0] not in _APOSTROPHES)


# ── 3 and 4. Sentences ───────────────────────────────────────────────────────

#: Short forms that end in a full stop but do not end a sentence. Matched
#: case-insensitively, as whole words.
ABBREVIATIONS = (
    # titles and names
    "Dr",
    "Mr",
    "Mrs",
    "Ms",
    "Prof",
    "Rev",
    "Fr",
    "Sr",
    "Jr",
    "St",
    "Mt",
    "Gen",
    "Col",
    "Capt",
    "Lt",
    "Sgt",
    "Gov",
    "Sen",
    "Rep",
    "Pres",
    "Hon",
    # reference and citation
    "cf",
    "ibid",
    "op",
    "cit",
    "loc",
    "vol",
    "vols",
    "no",
    "nos",
    "ed",
    "eds",
    "trans",
    "p",
    "pp",
    "ch",
    "chap",
    "sec",
    "fig",
    "ca",
    "approx",
    "vs",
    "etc",
    "viz",
    "al",
    # books of the Bible, as commonly shortened
    "Ex",
    "Exod",
    "Lev",
    "Num",
    "Deut",
    "Josh",
    "Judg",
    "Sam",
    "Kgs",
    "Chr",
    "Neh",
    "Esth",
    "Ps",
    "Prov",
    "Eccl",
    "Isa",
    "Jer",
    "Lam",
    "Ezek",
    "Dan",
    "Hos",
    "Obad",
    "Mic",
    "Nah",
    "Hab",
    "Zeph",
    "Hag",
    "Zech",
    "Mal",
    "Matt",
    "Mk",
    "Lk",
    "Jn",
    "Rom",
    "Cor",
    "Gal",
    "Eph",
    "Phil",
    "Thess",
    "Tim",
    "Tit",
    "Philem",
    "Heb",
    "Jas",
    "Pet",
    "Jude",
    # other common short forms
    "Inc",
    "Co",
    "Ltd",
    "Corp",
    "Ave",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Aug",
    "Sept",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
#: Letters for a character class in the FEATURE_SET=3 name rules, accented
#: Latin ones and combining accents included: "García", "Åberg".
UPPER = "A-Z" + "".join(
    chr(c) for c in (*range(0xC0, 0x250), *range(0x1E00, 0x1F00)) if chr(c).isupper()
)
LETTER = "A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff\u0300-\u036f"
_ABBREV = re.compile(r"\b(" + "|".join(ABBREVIATIONS) + r")\.", re.IGNORECASE)
#: Dotted short forms: e.g., i.e., a.m., p.m., U.S., N.T.
_DOTTED = re.compile(r"\b(?:[A-Za-z]\.){2,}")
#: "pg. 12", "pgs. 70-77"; a film "rated PG." can end a sentence.
_PAGE_MARK = re.compile(r"\b(pgs?)\.(?=\s*\d)", re.IGNORECASE)
#: Not a temperature: "10 °C." can end a sentence.
_INITIAL = re.compile(r"(?<!\u00b0)(?<!\u00b0 )\b([" + UPPER + r"])\.")
#: A single capital with a stop is part of a name only when a name goes on after
#: it: another initial ("J. S. Mill") or a capitalised word that is not one of
#: the small words a sentence opens with ("John F. Kennedy", but "World War I.
#: The war ended").
_NAME_GOES_ON = re.compile(r"\s*(?:[" + UPPER + r"]\.|([" + UPPER + r"][\w'\u2019-]+))")
_OPENS_A_SENTENCE = frozenset(
    """
    a an the this that these those it its he him his she her hers they them their we us our you
    your i my me who what when where why how which whose there here then now
    and but or nor so yet if although though because while since until unless after before as
    in on at by for from to of with without about over under into during through between among
    is are was were be been do does did has have had can could will would shall should must might
    not no none nobody nothing some many most few all each every both several another other
    one two three also however therefore thus still later next finally first second even only
    people everyone someone maybe perhaps
    """.split()
)
#: What a single capital labels when it is no initial: "World War I", "vitamin
#: C", "Plan B", "got a B", "as tall as I".
_LETTER_LABEL = re.compile(
    r"(?:\b(?:war|vitamins?|plan|type|grade|group|class|team|option|figure|fig|appendix|exhibit|part|"
    r"section|point|room|block|hepatitis|step|column|row|model|level|schedule|table|chapter|act|"
    r"scene|book|volume|version|side|division|league|letter|answer|question|straight|a|an)"
    r"|\b(?:and|or|but|than|as|so|did|do|am|was|is|nor|neither|have|had|can|will|could|would)(?=\s+I$))"
    r"\s+[A-Z]$",
    re.IGNORECASE,
)
_DOT = "\x00"

#: A sentence ends at . ! or ?, optionally followed by closing quotes or
#: brackets, then space, then something that can start a sentence (an accented
#: capital too: "The plates move. Åberg claims ..."). The marks of
#: plain-text italics and bold ("_Above all things._ And John") can stand on
#: either side of the gap.
_SPLIT = re.compile(
    r"(?<=[.!?])\s+(?=[_*]{0,2}[" + UPPER + r"0-9\"'(\[“‘])"
    # A removed quotation opened the next sentence (GAP): '... "Go," said Mom.'
    r"|(?<=[.!?])\s+(?=\ufffc)"
    r"|(?<=[.!?][\"'”’)\]_*])\s+(?=[_*]{0,2}[" + UPPER + r"0-9\"'(\[“‘])"
    r"|(?<=[.!?][\"'”’)\]_*][\"'”’)\]_*])\s+(?=[_*]{0,2}[" + UPPER + r"0-9\"'(\[“‘])"
)


def _keep_initial(m: re.Match) -> str:
    """The stop after a single capital hidden from the splitter when the capital
    is an initial in a name (``_NAME_GOES_ON``)."""
    after = _NAME_GOES_ON.match(m.string, m.end())
    if after is None:
        return m.group(0)
    if after.group(1) is not None and (
        after.group(1).lower() in _OPENS_A_SENTENCE
        or _LETTER_LABEL.search(m.string[max(0, m.start() - 20) : m.end(1)])
    ):
        return m.group(0)
    return m.group(1) + _DOT


def _protect(text: str) -> str:
    text = _DOTTED.sub(lambda m: m.group(0).replace(".", _DOT), text)
    text = _ABBREV.sub(lambda m: m.group(1) + _DOT, text)
    text = _PAGE_MARK.sub(lambda m: m.group(1) + _DOT, text)
    return _INITIAL.sub(_keep_initial, text)


def split_sentences(text: str) -> list[str]:
    """Sentences of one stretch of prose (whitespace already collapsed).

    Every sentence is a verbatim slice of ``text`` with its outer whitespace
    stripped, so callers can find it again in the text.
    """
    protected = _protect(text)
    pieces = _SPLIT.split(protected)
    return [p.replace(_DOT, ".").strip() for p in pieces if p.strip()]


#: A line ends like prose when its last character is one of these.
_PROSE_END = re.compile("[.!?:;,\"'\u201d\u2019)\\]\u2014\\-]\\s*$")
HEADING_MAX_WORDS = 12


def is_heading_block(block: str) -> bool:
    """A block (text between blank lines) that is a heading or a title block:
    every line is short (at most ``HEADING_MAX_WORDS`` words) and none ends
    like a sentence. Hard-wrapped prose is not, because its last line ends
    with punctuation."""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    if not lines:
        return False
    return all(len(ln.split()) <= HEADING_MAX_WORDS and not _PROSE_END.search(ln) for ln in lines)


def blocks(text: str) -> list[str]:
    """The text's blocks (split at blank lines), headings left out."""
    return [b for b in re.split(r"\n\s*\n", text) if b.strip() and not is_heading_block(b)]


def sentences_of(text: str) -> list[str]:
    """Sentences of a whole text: headings left out, each block split on its
    own (so no sentence runs from one paragraph into the next), whitespace
    collapsed as in ``tier1._clean``."""
    out: list[str] = []
    for block in blocks(text):
        out.extend(split_sentences(re.sub(r"\s+", " ", block).strip()))
    return out


def paragraphs_of(text: str) -> list[list[str]]:
    """Paragraphs as lists of sentences, headings left out. Each sentence is a
    slice of its block (line breaks kept), as ``tier1._split_paragraphs``
    gives. A text with no prose block at all is one paragraph holding the
    whole text, so the list is never empty (as ``tier1._split_paragraphs``)."""
    out = [sents for block in blocks(text) if (sents := split_sentences(block.strip()))]
    return out if out else [[text]]
