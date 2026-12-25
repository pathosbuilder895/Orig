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
from bisect import bisect_left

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
#: 10 since 2026-12-25 (docs/research/2026-12-25-seven-counting-slips.md): one
#: paragraph finder for every habit, word classes checked against a dictionary,
#: forms of common words are common, a source carried on by "he" or "the chorus"
#: is a source, and quoted words are not the writer's own argument steps.
#: 11 since 2026-12-25 (docs/research/2026-12-25-student-essays.md): words, links,
#: sources and quotation marks as school students type them, found by hand-marking
#: 36 real student essays.
RULES_VERSION = 11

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
#: "9 p. m.", and the page or part a number follows ("Par. 2").
_HOUR = re.compile(r"\b[ap]\. ?m\.(?=\s+[a-z\d])|\b[Pp]aras?\.(?=\s*\d)|\b[Pp]ar\.(?=\s*\d)")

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


#: Short forms that are also an everyday word, a first name or a common last
#: word ("the answer is no.", "my friend Josh.", "cows, pigs, etc."): before one
#: of the small words a sentence opens with, the stop ends the sentence.
_ALSO_WORDS = frozenset(
    """
    no etc ex num sam dan pet tit mar gal jude phil tim mic matt josh inc co ltd corp ave jr sr
    jan feb apr aug sept sep oct nov dec
    """.split()
)
_NEXT_CAPITAL = re.compile(r"\s+([A-Z][a-z']*)\b(?!\.)")
_NUMBER_WORDS = frozenset({"one", "two", "three", "first", "second"})


def _keep_short_form(m: re.Match) -> str:
    word = m.group(1)
    if word.lower() in _ALSO_WORDS:
        after = _NEXT_CAPITAL.match(m.string, m.end())
        opener = after.group(1).lower() if after else ""
        if opener in _OPENS_A_SENTENCE and opener not in _NUMBER_WORDS:
            return m.group(0)
    return word + _DOT


def _protect(text: str) -> str:
    text = _DOTTED.sub(lambda m: m.group(0).replace(".", _DOT), text)
    text = _ABBREV.sub(_keep_short_form, text)
    text = _HOUR.sub(lambda m: m.group(0).replace(".", _DOT), text)
    text = _PAGE_MARK.sub(lambda m: m.group(1) + _DOT, text)
    return _INITIAL.sub(_keep_initial, text)


# Sentence ends as students type them. Each rule needs more than the mark, since
# a wrong split shows a teacher half a sentence.
#
# * no space after the mark ("the cowboys.The boat", 'so far?"The ...');
# * a small letter after it ("why waste the money? or take the risk?", "It is a
#   good idea. it helps"), unless a speech tag, a title or a short form may go on.
_GLUED = re.compile('(?<![.!?])[.!?]++(["\u201c\u201d]?)(?=[' + UPPER + "])")
_SMALL = re.compile(r"(?<![.!?])([.!?]++)\s+(?=[a-z])")
_CAPITAL_WORD = re.compile("[" + UPPER + r"][\w'\u2019]*")
_SMALL_WORDS = re.compile(r"([a-z][\w'\u2019]*)(?:\s+([a-z]+))?")
_WORD_BEFORE = re.compile("([^\\W\\d_]+(?:['\u2019][^\\W\\d_]+)?|\\d+|[)\"\u201d])$")
_WEB = frozenset("com org net edu gov io co uk html htm php pdf doc docx jpg png js".split())
#: More short forms a small letter follows ("approx. five", "gov. control").
_SHORT_FORMS = frozenset(
    """
    ie eg est max min avg gov govt dept misc hr hrs yr yrs ft lb lbs oz mi km cm mm mph sq tel ext
    ff nn seq esp incl orig repr univ dist temp std ref refs def adj adv sing plur pl gk lat heb
    gr eng ger fr ital var par para lit dem ver abr assn bros mfg mt pt pts qt
    kg mg ml kw tsp tbsp gal qtr mo wk wks sc amt acct lbf cu
    cent doz cwt lib cap ver vers mons mss ms marg cic
    """.split()
)
#: States, only when typed with a capital ("Tuskegee, Ala.", "a big mass.").
_STATES = frozenset(
    """
    Ala Ariz Ark Calif Cal Colo Conn Del Fla Ga Ill Ind Kan Ky La Mass Md Mich Minn Miss Mo Mont
    Neb Nev Okla Ore Pa Penn Tenn Tex Va Vt Wash Wis Wyo
    """.split()
)
_NUMBER_THEN = re.compile(r"\d\s*$")
_ROMAN = re.compile(r"(?:xl|l?x{0,3})(?:ix|iv|v?i{0,3})", re.I)
#: "Oh! beloved ...", "Stop! stop!", "What? no": this short, it may only open one.
_CRY_WORDS = 3
_ASK_WORDS = 2
_TAG_VERBS = frozenset(
    """
    said says say asked asks ask wondered wonders thought thinks replied yelled shouted cried
    exclaimed whispered answered screamed called muttered added
    """.split()
)
_MARKS_AND_QUOTES = re.compile('[.!?"\u201c\u201d]')
_AFTER_A_TITLE = frozenset("is was are were and has have had of in or".split())


def _glued_end(text: str, m: re.Match, marks: list[int]) -> tuple[int, int] | None:
    """Where 'cowboys.The' or 'cowboys."The' breaks in two, or None. ``marks``:
    where the straight double marks of the text stand."""
    word = _WORD_BEFORE.search(text[max(0, m.start() - 30) : m.start()])
    if word is None:
        return None
    before = word.group()
    after = _CAPITAL_WORD.match(text, m.end()).group()
    if before in _QUOTES_AND_BRACKET and m.group().startswith(".."):
        return None  # '"...The Internet makes': what the quotation leaves out
    if before.isalpha() and (len(before) < 2 or not (before[-1].islower() or before.isupper())):
        return None
    if after.lower() in _WEB or (len(after) == 1 and after not in "AI"):
        return None
    token = text[max(0, m.start() - 60) : m.start()].rsplit(None, 1)[-1]
    if "@" in token or "//" in token or token.lower().startswith("www"):
        return None
    mark = m.group(1)
    opens = mark == "\u201c" or (mark == '"' and bisect_left(marks, m.start(1)) % 2 == 0)
    cut = m.start(1) if opens else m.end()
    return cut, cut


def _small_letter_end(text: str, m: re.Match) -> tuple[int, int] | None:
    """Where a sentence ends before a small letter, or None."""
    marks = m.group(1)
    word = _WORD_BEFORE.search(text[max(0, m.start() - 30) : m.start()])
    if word is None or set(marks) == {"."} and len(marks) > 1:
        return None
    before = word.group()
    first, second = _SMALL_WORDS.match(text, m.end()).groups()
    if first in _TAG_VERBS or second in _TAG_VERBS and first in {"i", "he", "she", "they", "we"}:
        return None
    if set(marks) != {"."}:
        if before[0].isupper() and first in _AFTER_A_TITLE:
            return None  # "Jeopardy! is on"
        said = _MARKS_AND_QUOTES.split(text[max(0, m.start() - 60) : m.start()])[-1]
        if len(said.split()) < (_ASK_WORDS if "?" in marks else _CRY_WORDS):
            return None
    elif before.isalpha():
        if len(before) < 2 or before.lower() in _SHORT_FORMS or first in _WEB:
            return None
        if _NUMBER_THEN.search(text[max(0, m.start() - 30) : m.start() - len(before)]) and (
            len(before) < 4
        ):
            return None  # "5 in. wide": a unit after its number
        if before in _STATES or _ROMAN.fullmatch(before):
            return None
    elif before.isdigit() and len(before) < 2:
        return None
    if len(first) == 1 and first not in "aiu":
        return None
    return m.end(1), m.end()


_QUOTES_AND_BRACKET = frozenset(')"\u201c\u201d')
_ONLY_A_LABEL = re.compile(r"\W*(?:\d{1,2}|[A-Za-z])[.)]\s*$")


def split_sentences(text: str) -> list[str]:
    """Sentences of one stretch of prose (whitespace already collapsed).

    Every sentence is a verbatim slice of ``text`` with its outer whitespace
    stripped, so callers can find it again in the text.
    """
    protected = _protect(text)
    cuts = [m.span() for m in _SPLIT.finditer(protected)]
    marks = [i for i, c in enumerate(protected) if c == '"']
    cuts += [c for m in _GLUED.finditer(protected) if (c := _glued_end(protected, m, marks))]
    cuts += [c for m in _SMALL.finditer(protected) if (c := _small_letter_end(protected, m))]
    pieces = []
    start = 0
    for a, b in sorted(set(cuts)):
        if _ONLY_A_LABEL.match(protected[start : min(a, start + 12)]) and a - start <= 12:
            continue  # "1. The first reason": the number belongs to its sentence
        pieces.append(protected[start:a])
        start = b
    pieces.append(protected[start:])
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


# ── Paragraphs ───────────────────────────────────────────────────────────────
# One finder, read by every FEATURE_SET=3 habit that looks at paragraphs, so a
# paper has the same paragraphs whatever is counted in them. A habit may leave
# some of them out for its own reason (a heading, a list item, a quotation set
# off from the text), but none of them splits the paper for itself.
#
# A blank line ends a paragraph. A single line break ends one only where the
# writer meant it to:
#
# * in a paper typed or pasted with one return after each paragraph, every line
#   is a paragraph. Such a block holds a line of paragraph length
#   (``paragraphs.MIN_LINE_WORDS`` words) and most of its longer lines end a
#   sentence. The lines of a poem in it stay together (``_verse_runs``);
# * in lines cut at a fixed width, a break says nothing by itself. Three things
#   do: an indented line after the end of a sentence (when only some lines are
#   indented), the start of a list, and a short title above the first full line.
#
# A list typed line under line is one piece, however many items it has; an item
# as long as a paragraph is one of its own.
#
# A piece that opens in small letters where the one before it broke off in the
# middle of a sentence is the rest of that paragraph, whatever stands between.
_LIST_LINE = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-zA-Z][.)]|[-*\u2022\u25aa\u25e6])\s+\S")
_INDENTED = re.compile(r"^[ \t]+\S")
_ENDS_SENTENCE = re.compile("[.!?:][\"'\u201d\u2019)\\]]*\\s*$")
_BROKE_OFF = re.compile(r"[\w,\u2014-][_*]*\s*$")
_VERSE_LINE_ENDS = re.compile("[,;:\u2014-][\"'\u201d\u2019)]*\\s*$")
_VERSE_COMMA = re.compile(r"[,;][_*]*\s*$")
_QUOTE_OPENS = re.compile("\\s*[\"'\u201c\u2018]")
_ENDS_INITIAL = re.compile(r"\b[A-Z]\.\s*$")
_VERSE_MIN_LINES = 4
#: The end of a slice of a sentence ("How we", "It is to"), not of a title.
_TITLE_UNFINISHED = re.compile(
    r"\b(?:a|an|and|as|at|by|for|from|he|i|in|is|it|my|of|on|or|our|she|that|the|their|they"
    r"|to|was|we|who|with|you)$",
    re.I,
)
#: "Introduction", "2. The second study", "IV. Results".
_TITLE_OPENS = re.compile(r"(?:(?:\d{1,2}(?:\.\d{1,2})*|[IVX]{1,5})[.)]?\s+)?[^\W\d_a-z]")
#: A line set at a fixed width is at least about this many characters long.
_FULL_LINE_CHARS = 55


def goes_on(before: str, after: str) -> bool:
    """``after`` carries on the sentence ``before`` broke off: it opens in small
    letters, or both are short and ``before`` stops at a comma (two lines of
    verse, "Dear Sam," and what follows, but not a quotation the first one leads
    up to). ``before`` is the last piece alone, not all it was joined to."""
    if _LIST_LINE.match(after) or is_heading_block(before):
        return False
    if after.lstrip(" \t_*")[:1].islower():
        return _BROKE_OFF.search(before[-20:]) is not None
    return (
        _VERSE_COMMA.search(before[-20:]) is not None
        and len(before.split()) <= HEADING_MAX_WORDS
        and len(after.split()) <= HEADING_MAX_WORDS
        and (_QUOTE_OPENS.match(after) is None or _QUOTE_OPENS.match(before) is not None)
    )


def _one_return_each(lines: list[str]) -> bool:
    """Is each line of this block a paragraph, not a slice of one?"""
    from .paragraphs import _SENT_END, MIN_LINE_WORDS

    if not any(len(line.split()) >= MIN_LINE_WORDS for line in lines):
        return False
    long = [line for line in lines[:-1] if len(line.split()) > HEADING_MAX_WORDS]
    return 2 * sum(1 for line in long if _SENT_END.search(line.strip())) >= len(long)


def _verse_runs(lines: list[str]) -> set[int]:
    """Lines that go on with the line before because both are lines of a poem:
    four or more short lines in a row, at least half of which do not end a
    sentence and at least one of which stops at a comma or the like. A title
    block has no comma at its line ends, and turns of speech end sentences."""
    out: set[int] = set()
    i = 0
    while i < len(lines):
        j = i
        while (
            j < len(lines)
            and len(lines[j].split()) <= HEADING_MAX_WORDS
            and not _LIST_LINE.match(lines[j])
        ):
            j += 1
        run = lines[i:j]
        if len(run) >= _VERSE_MIN_LINES:
            open_ends = sum(1 for line in run if not _ENDS_SENTENCE.search(line))
            if 2 * open_ends >= len(run) and any(_VERSE_LINE_ENDS.search(line) for line in run):
                out.update(range(i + 1, j))
        i = max(j, i + 1)
    return out


def _breaks(lines: list[str]) -> list[int]:
    """Which lines of a block (no blank line in it) open a new piece."""
    from .paragraphs import MIN_LINE_WORDS

    if len(lines) < 2:
        return []
    items = [bool(_LIST_LINE.match(line)) for line in lines]
    if _one_return_each(lines):
        joined = _verse_runs(lines)
        joined.update(
            i
            for i in range(1, len(lines))
            if items[i]
            and items[i - 1]
            and max(len(line.split()) for line in lines[i - 1 : i + 1]) < MIN_LINE_WORDS
        )
        return [i for i in range(1, len(lines)) if i not in joined]
    out = []
    width = max(len(line.rstrip()) for line in lines)
    indented = [bool(_INDENTED.match(line)) for line in lines]
    # The indents of a poem mark no paragraphs.
    poem = max(len(line.strip()) for line in lines) < _FULL_LINE_CHARS and _verse_runs(lines)
    marks = 0 < sum(indented) < len(lines) and not poem
    listed = sum(items) >= 2
    item_words = MIN_LINE_WORDS if not items[0] else 0  # since the last item began
    for i in range(1, len(lines)):
        prev = lines[i - 1]
        item_words += len(prev.split())
        ended = _ENDS_SENTENCE.search(prev) is not None
        # "J. / B. Smith" and "Ibid. / 4." can fall that way by chance, so a
        # list needs a second item and a first one that opens the block or
        # follows the end of a sentence or a title ("Notes").
        titled = i == 1 and is_heading_block(prev) and len(prev.strip()) < 0.5 * width
        after_end = ended and not _ENDS_INITIAL.search(prev)
        item = listed and items[i] and (after_end or items[i - 1] or titled)
        long_enough = item_words >= MIN_LINE_WORDS
        if item:
            item_words = 0
        opens = marks and indented[i] and not lines[i].lstrip()[:1].islower()
        list_over = listed and items[i - 1] and ended
        if long_enough if item else (ended and opens) or (list_over and not items[i]):
            out.append(i)
    # A title typed right above the text: it stops well short of the width,
    # and the line under it is a full one.
    for i in range(1, len(lines)):
        title = lines[i - 1].strip()
        if (
            not is_heading_block(title)
            or len(title) > 0.7 * width
            or not (_TITLE_OPENS.match(title) and (title[0].isdigit() or title[0].isupper()))
            or _TITLE_UNFINISHED.search(title)
        ):
            break
        full = len(lines[i].rstrip())
        if full >= max(_FULL_LINE_CHARS, 0.8 * width) and lines[i].lstrip()[:1].isupper():
            out.append(i)
            break
    return sorted(set(out))


def paragraph_spans(text: str) -> list[tuple[int, int]]:
    """Every paragraph of ``text`` as (start, end), in order, headings and list
    items among them. An indent stays with the line it opens."""
    found: list[tuple[int, int]] = []
    block: list[str] = []
    starts: list[int] = []

    def close() -> None:
        if block:
            cuts = [0, *_breaks(block), len(block)]
            for a, b in zip(cuts, cuts[1:], strict=False):
                found.append((starts[a], starts[b - 1] + len(block[b - 1].rstrip())))
        block.clear()
        starts.clear()

    pos = 0
    for line in text.split("\n"):
        if line.strip():
            block.append(line)
            starts.append(pos)
        else:
            close()
        pos += len(line) + 1
    close()
    out: list[tuple[int, int]] = []
    last = ""
    for a, b in found:
        piece = text[a:b]
        if out and goes_on(last, piece):
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
        last = piece
    return out


def blocks(text: str) -> list[str]:
    """The text's paragraphs (``paragraph_spans``), headings left out."""
    found = (text[a:b] for a, b in paragraph_spans(text))
    return [b for b in found if not is_heading_block(b)]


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
