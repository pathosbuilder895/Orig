"""FEATURE_SET=3: when a reporting verb or "according to" brings in a real source.

Used only by the fs3 source rules in ``tier3`` (``appeal_to_authority_density``
and ``source_integration_style``); nothing here runs under FEATURE_SET 1 or 2.

A source is a named or identifiable person or text the writer cites as
evidence: Swales (1990, *Genre Analysis*, ch. 7) on integral and non-integral
citation, and Hyland (1999, "Academic attribution"; 2002, "Activity and
evaluation: reporting practices in academic writing") on reporting verbs, whose
subject is the cited author. So these do not cite anyone:

* a speaker the writer imagines: a reporting verb inside an "if" clause ("if
  the Antiquarian says"), or under "suppose", "imagine" or "it is possible
  that" ("Suppose that Reason maintains", "It is possible that God says");
* a type of person rather than a person: "the Evolutionist says", "the man of
  science says", and "he" when the nearest earlier subject is such a type or
  an indefinite one ("a physician may tell you ... He distinctly says");
* a verb inside a quotation the writer is quoting ("17, \"The Spirit and the
  bride say, Come.\""), or inside a character's speech in a narrative;
* "the time of which he writes": the verb is in a relative clause about a
  thing, not a report of anyone's words;
* a pointer to another part of the same book ("See also below").

And some appeals are to a body of thought or a people rather than to a named
source ("according to Christianity", "as the Germans say"): still an appeal,
but no source is named, so ``source_integration_style`` does not take the
sentence as bringing a source in.
"""

from __future__ import annotations

import re

from .once import once_per_paper

#: Words that open a clause the writer only imagines.
_CONDITION_MARKS = frozenset({"if", "unless", "lest"})
#: Verbs that set up a supposition ("Suppose that Reason maintains").
_SUPPOSE_HEADS = frozenset(
    {"suppose", "supposing", "imagine", "imagining", "fancy", "pretend", "assume", "grant"}
)
#: "It is possible that God says": an adjective of possibility over the clause.
_POSSIBLE_WORDS = frozenset({"possible", "conceivable", "imaginable", "thinkable"})
#: Common nouns that name a kind of person, not one person.
_GENERIC_PERSONS = frozenset(
    {"man", "men", "woman", "women", "person", "persons", "people", "one", "someone",
     "somebody", "anyone", "anybody", "everyone", "everybody", "fellow", "child"}
)  # fmt: skip
#: A kind of person "he" or "she" can stand for ("the man of science").
_ONE_PERSON = frozenset({"man", "woman", "person", "fellow"})
_DEMONSTRATIVES = frozenset({"this", "that", "these", "those"})
_INDEFINITE_DETS = frozenset({"a", "an", "any", "every", "each", "some", "no"})
#: Endings of a noun naming a follower of a school or a profession ("the
#: Evolutionist", "the Antiquarian").
_TYPE_ENDINGS = ("ist", "ists", "ian", "ians")
#: Endings of a noun naming a person by what they do ("a physician", "a
#: professor", "a Political Economist").
_PERSON_ENDINGS = ("er", "or", "ist", "ian", "man")
#: Where a name stands when it mentions a person.
_NAME_DEPS = frozenset({"nsubj", "nsubjpass", "pobj", "poss", "dobj", "appos", "compound"})
#: Opening words of a supposed scene, for text without a parse.
_SUPPOSE_OPENING = re.compile(
    r"^\W*(?:suppose|supposing|imagine|let us suppose|it is possible that|perhaps)\b",
    re.IGNORECASE,
)
_OPENING_MARKS = "\"'\u201c\u2018"
_SENTENCE_END = re.compile(r"[.!?][\"'\u201d\u2019)\]]*\s")
_OF_WHICH = re.compile(
    r"\b(?:of|about|on|upon)\s+(?:which|whom)\s+[\w'\u2019]+(?:\s+\w+)?\s*$",
    re.IGNORECASE,
)
_REPORT_FOLLOWS = re.compile(r"[\w'\u2019]*\s*[:\"\u201c]")
_INTERNAL_REF = re.compile(
    r"\s*,?\s*(?:below|above|infra|supra|ante|post|later|earlier)\b", re.IGNORECASE
)


def sentence_start(text: str, pos: int, tok=None) -> int:
    """Where the sentence holding ``pos`` starts: spaCy's sentence when there is
    a parse, else the last sentence end within 600 characters."""
    start = None
    if tok is not None:
        try:
            start = tok.sent.start_char
        except (AttributeError, ValueError):
            start = None
    if start is None:
        lo = max(0, pos - 600)
        start = lo
        for m in _SENTENCE_END.finditer(text, lo, pos):
            start = m.end()
    # an opening quotation mark the parse left on the sentence before
    if start > 0 and text[start - 1] in _OPENING_MARKS and (start < 2 or text[start - 2].isspace()):
        start -= 1
    return start


def inside_quotation(text: str, start: int, pos: int) -> bool:
    """``pos`` sits inside a quotation opened after ``start`` and not yet closed.

    Double quotes: curly ones open and close; a straight one toggles. Single
    quotes: an opening mark comes after a space, a dash or the start and before
    a letter; a closing one after a letter or a stop and before a space or a
    stop. An apostrophe between letters ("Crusoe's") is neither."""
    double = False
    single = False
    for i in range(start, pos):
        ch = text[i]
        if ch == "“":
            double = True
        elif ch == "”":
            double = False
        elif ch == '"':
            double = not double
        elif ch in "'‘’":
            before = text[i - 1] if i > start else " "
            after = text[i + 1] if i + 1 < len(text) else " "
            if ch == "‘" or (
                ch == "'" and not before.isalnum() and after.isalpha() and before not in ".,;:!?"
            ):
                single = True
            elif single and not after.isalnum() and (before.isalpha() or before in ".,;:!?"):
                single = False
    return double or single


def _ancestors(tok, limit: int = 8):
    seen = 0
    cur = tok
    while seen < limit:
        yield cur
        if cur.head is cur:
            return
        cur = cur.head
        seen += 1


def hypothetical(tok, text: str, start: int, a: int) -> bool:
    """The reporting verb at text[a:] (token ``tok``, or None without a parse)
    is said by a speaker the writer imagines: under "if"/"unless", or under
    "suppose", "imagine", "it is possible that"."""
    if _SUPPOSE_OPENING.match(text[start:a]):
        return True
    if tok is None:
        clause = re.split(r"[,;:\u2014]", text[start:a])[-1].lower().split()
        return any(w in _CONDITION_MARKS for w in clause[:-1][-4:])
    for i, anc in enumerate(_ancestors(tok)):
        if any(c.dep_ == "mark" and c.lower_ in _CONDITION_MARKS for c in anc.children):
            return True
        if i > 0 and anc.lower_ in _SUPPOSE_HEADS and anc.tag_ in {"VB", "VBG"}:
            return True
        if any(c.dep_ in {"acomp", "attr"} and c.lower_ in _POSSIBLE_WORDS for c in anc.children):
            return True
    return False


def type_of_person(subj, unique_sources: frozenset) -> bool:
    """``subj`` names a kind of person, not one: "the Evolutionist", "the man
    of science", "a professor". A source noun ("a Western writer", "the
    apostle") is judged by the caller's own rules."""
    low = subj.lower_
    if low in unique_sources:
        return False
    dets = {c.lower_ for c in subj.children if c.dep_ == "det"}
    named_part = any(
        c.dep_ in {"compound", "poss", "flat", "appos"} and c.pos_ == "PROPN" for c in subj.children
    )
    if low in _GENERIC_PERSONS:
        return not named_part
    if dets & _INDEFINITE_DETS and subj.pos_ != "PROPN":
        return True
    # singular only: "the Vedantists say" is a school, judged as a people
    return (
        "the" in dets
        and not named_part
        and subj.tag_ in {"NN", "NNP"}
        and low.endswith(_TYPE_ENDINGS)
    )


def people_or_doctrine(tok) -> bool:
    """A people ("the Germans", tagged as a plural proper noun) or a body of
    thought ("Christianity", "Judaism"): an appeal, but to no named source."""
    if tok.tag_ == "NNPS":
        return True
    low = tok.lower_
    has_det = any(c.dep_ == "det" for c in tok.children)
    return not has_det and tok.text[:1].isupper() and low.endswith(("ity", "ism"))


def doctrine_word(word: str) -> bool:
    """Without a parse: "Christianity", "Calvinism"."""
    return word[:1].isupper() and word.lower().endswith(("ity", "ism"))


def pronoun_unidentified(pron) -> bool:
    """For "he"/"she" as the subject of a reporting verb: the nearest earlier
    mention of a person is a kind of person or an indefinite one ("a physician
    may tell you ... He distinctly says"; "a professor is found ... as he
    himself maintains"; "The man of science says ... but he says it calmly"),
    not a name. With a name nearer ("Nietzsche ... He says"), or no person
    mentioned in the last 200 words, the source counts as identified."""
    doc = pron.doc
    for j in range(pron.i - 1, max(-1, pron.i - 201), -1):
        t = doc[j]
        dets = {c.lower_ for c in t.children if c.dep_ == "det"}
        if t.pos_ == "PROPN" and t.tag_ == "NNP" and not dets and t.dep_ in _NAME_DEPS:
            return False
        if t.dep_ not in {"nsubj", "nsubjpass"} or t.pos_ not in {"NOUN", "PROPN"}:
            continue
        if t.lower_ in _ONE_PERSON:
            # "this distinguished person": one person the writer has named
            return not (dets & _DEMONSTRATIVES or any(c.dep_ == "poss" for c in t.children))
        if dets & _INDEFINITE_DETS and t.lower_.endswith(_PERSON_ENDINGS):
            return True
    return False


def about_a_thing(text: str, a: int) -> bool:
    """ "the time of which he writes": the verb at ``a`` closes a relative
    clause on "which"/"whom" after a preposition."""
    if _REPORT_FOLLOWS.match(text, a):
        return False  # "of which he says: \u201c...": the words follow
    return bool(_OF_WHICH.search(text[max(0, a - 60) : a]))


def internal_reference(text: str, b: int) -> bool:
    """ "See also below": a pointer to another part of the same book."""
    return bool(_INTERNAL_REF.match(text, b))


def broken_sentence(sentence: str) -> bool:
    """A sentence the splitter cut wrongly, so quoting it would show a piece
    of one: it starts at a bare verse number ("17, \"The Spirit ...") or stops
    on a comma, a semicolon, a colon or a dash ("“...is not,” Dr.
    Bucke says,")."""
    s = sentence.strip()
    if re.match(r"^\d+\s*[,:]", s):
        return True
    return bool(s) and s[-1] in ",;:\u2014-"


def imagined_or_quoted(text: str, a: int, tok) -> bool:
    """The reporting verb at ``a`` cites no one: it is inside a quotation, said
    by an imagined speaker, or closes "of which he writes"."""
    start = sentence_start(text, a, tok)
    return (
        inside_quotation(text, start, a)
        or hypothetical(tok, text, start, a)
        or about_a_thing(text, a)
    )


def nearest_subject(verb):
    """The verb's subject. When the parse gives it two ("Those Christians ...
    dwelt ...; as the apostle observes"), the one nearest before the verb is
    the one the verb reports."""
    subjects = [c for c in verb.children if c.dep_ == "nsubj"]
    before = [c for c in subjects if c.i < verb.i]
    if before:
        return before[-1]
    return subjects[0] if subjects else None


# ── Where the source's words end and the writer's own begin ──────────────────
# A writer's comment on a source is in the writer's own words (Petric 2007,
# "Rhetorical functions of citations in high- and low-rated master's
# theses"): so a quotation never counts as the comment, however it reads.


def quotation_spans(text: str) -> tuple[list[tuple[int, int]], bool]:
    """(spans of the quotations in ``text``, marks included; whether the last
    one is still open at the end). Same quotation marks as inside_quotation:
    double quotes open and close (a straight one toggles); a single quote
    opens after a space or a dash and before a letter, and closes after a
    letter or a stop. An apostrophe between letters is neither."""
    spans: list[tuple[int, int]] = []
    kind = ""  # "", "d" (double) or "s" (single)
    start = 0
    for i, ch in enumerate(text):
        before = text[i - 1] if i > 0 else " "
        after = text[i + 1] if i + 1 < len(text) else " "
        if kind == "":
            if ch in '“"':
                kind, start = "d", i
            elif ch == "‘" or (
                ch == "'" and not before.isalnum() and after.isalpha() and before not in ".,;:!?"
            ):
                kind, start = "s", i
        elif kind == "d" and ch in '”"':
            spans.append((start, i + 1))
            kind = ""
        elif (
            kind == "s"
            and ch in "'’"
            and not after.isalnum()
            and (before.isalpha() or before in ".,;:!?")
        ):
            spans.append((start, i + 1))
            kind = ""
    if kind:
        spans.append((start, len(text)))
    return spans, bool(kind)


#: Short forms that open on an apostrophe: "'tis", "rock 'n' roll", "get 'em".
_CLIPPED = (
    r"(?:tis|twas|twere|twill|em|til|till|cause|cuz|cos|coz|bout|round|n|neath|gainst|tween"
    r"|nuff|nother|ere|er|im|allo|ello)\b"
)
_CURLY_TO_STRAIGHT = str.maketrans("\u201c\u201d", '""')
#: Where a single quotation mark opens, where one closes, and a blank line.
_SINGLE_MARKS = re.compile(
    r"(?P<open>(?<![^\s(\[{\u2014\u2013\-\"\u201c])['\u2018](?=[^\W\d_])(?!" + _CLIPPED + r"))"
    r"|(?P<close>(?<=[\w.,;:!?\u2026)])['\u2019](?!\w))"
    r"|(?P<gap>\n[ \t]*\n)",
    re.IGNORECASE,
)
#: An ending that is an apostrophe as often as a mark: "the dogs' bowl", "goin' home".
_OWNER_OR_CLIPPED = re.compile(r"(?:s|\bn|in|\bo|\bth|\ban)['\u2019]$", re.IGNORECASE)
_STOP_INSIDE = re.compile(r"[.!?]\s")
#: A single mark that closes this far on closes something else.
_MAX_SINGLE_WORDS = 60


def _single_ranges(text: str) -> list[tuple[int, int]]:
    """Quotations in single marks. "The dogs' bowl" ends on the same character
    as a quotation, so such an ending counts only when nothing clearer follows
    and what it closes is a few words with no pause."""
    out: list[tuple[int, int]] = []
    start: int | None = None
    unsure: int | None = None

    def close_unsure() -> None:
        if start is not None and unsure is not None:
            inside = text[start + 1 : unsure - 1]
            if len(inside.split()) <= 5 and not re.search(r"[.,;:!?]", inside):
                out.append((start, unsure))

    for m in _SINGLE_MARKS.finditer(text):
        if m.lastgroup != "close":  # a new quotation, or a new paragraph
            close_unsure()
            start, unsure = (m.start() if m.lastgroup == "open" else None), None
            continue
        if start is None:
            continue
        inside = text[start + 1 : m.start()]
        if _OWNER_OR_CLIPPED.search(text, max(0, m.end() - 4), m.end()) and (
            re.match(r"\s+\w", text[m.end() : m.end() + 4]) or _STOP_INSIDE.search(inside)
        ):
            unsure = unsure or m.end()
            continue
        if len(inside.split()) <= _MAX_SINGLE_WORDS:
            out.append((start, m.end()))
        start = unsure = None
    close_unsure()
    return out


def quoted_ranges(text: str) -> list[tuple[int, int]]:
    """Where the quotations of a whole paper stand, marks included, in order.

    For asking whose words these are, so a mark that never closes hides
    nothing: double marks are read by ``quotes.quote_spans``, which needs an
    opening and a closing mark with no other mark and no blank line between
    them (a line break is fine), once as typed and once with curly marks read
    as straight ones (a quotation may open on one kind and close on the
    other). Single marks: ``_single_ranges``."""
    from .quotes import quote_spans, typed_quote_spans

    found = typed_quote_spans(text)
    for a, b in (*quote_spans(text.translate(_CURLY_TO_STRAIGHT)), *_single_ranges(text)):
        if not any(a < y and x < b for x, y in found):
            found.append((a, b))
    return sorted(found)


# ── Round 5: reporting verbs that report no cited source ─────────────────────
# Hyland (1999, "Academic attribution") and Swales (1990, ch. 7): a citation
# brings in someone's claim as evidence. These verbs bring in no claim, or no
# one cited for it.

#: "In sending the asteroid, Mazzucchelli demonstrates": a means phrase.
_MEANS_PREPS = frozenset({"in", "by"})
#: Verbs that read as "shows by what he does" when a means phrase goes with
#: them (Hyland 1999 counts "demonstrate" as a factive verb: the writer's own
#: acceptance, not the source's words).
_SHOWING_VERBS = frozenset({"demonstrates", "demonstrate"})
#: Pronouns that point back to the same person as "he" / "she".
_SAME_PERSON = {
    "he": frozenset({"he", "him", "his", "himself"}),
    "she": frozenset({"she", "her", "hers", "herself"}),
}


def relative_on_a_thing(verb) -> bool:
    """ "all the things Trump says", "the dialect that he writes of", "One
    thing he teaches": the verb sits in a relative clause on a noun, so it
    names what someone talks about; no claim is reported. "All that
    Shakspeare says" (on a pronoun) is judged by the other rules."""
    return verb.dep_ == "relcl" and verb.head.pos_ == "NOUN"


def shown_by_doing(verb) -> bool:
    """ "In sending the asteroid, Mazzucchelli demonstrates that ...": what an
    author shows by a choice in the story is the writer's own reading of the
    work, not a claim the author makes (a means phrase "in"/"by" + -ing)."""
    if verb.lower_ not in _SHOWING_VERBS:
        return False
    return any(
        c.dep_ == "prep"
        and c.lower_ in _MEANS_PREPS
        and any(g.dep_ == "pcomp" and g.tag_ == "VBG" for g in c.children)
        for c in verb.children
    )


def speaks_of_self(verb, subj) -> bool:
    """ "She states that she does not visit family", "he argues that his
    family couldn't be corrupted", "he explains that everything he did was for
    Ireland": a person known only as "he"/"she" says something about
    themselves. That is a character, an interviewee or the person being
    discussed speaking for themselves, not a source cited for a claim
    (Hyland 1999). A named source speaking of his own method ("Descartes says
    that he never had to think") is not judged here."""
    same = _SAME_PERSON.get(subj.lower_)
    if same is None:
        return False
    for clause in (c for c in verb.children if c.dep_ == "ccomp"):
        for s in (c for c in clause.children if c.dep_ in {"nsubj", "nsubjpass"}):
            if any(t.lower_ in same for t in s.subtree):
                return True
    return False


#: Past forms that cannot be read as a present ("we put" can).
_IRREGULAR_PAST = frozenset(
    {"was", "were", "had", "did", "went", "came", "saw", "felt", "knew", "got", "took",
     "made", "said", "told", "thought", "began", "ran", "sat", "stood", "left", "met",
     "found", "heard", "kept", "won", "lost", "became", "gave", "spent", "drove", "wrote"}
)  # fmt: skip


def _plainly_past(tok) -> bool:
    """A past tense whose form shows it: -ed, or an irregular past form."""
    return tok.tag_ == "VBD" and (tok.lower_.endswith("ed") or tok.lower_ in _IRREGULAR_PAST)


def reports_the_writer(tok) -> bool:
    """The source at ``tok`` (a reporting verb, or "According" of "according
    to") reports the writer's own experience: "According to Jane, we were
    visibly shaking", "Mr. Smith states that here I will learn". The person is
    a witness in the writer's own story, not a source cited as evidence
    (Swales 1990, ch. 7). "I" is always the writer; "we" only with a verb in
    the past, a particular event (a generic "we" in the present, "according
    to the Fable, we put our shoulder to the wheel", is everyone)."""
    if tok.lower_ == "according":
        clauses = [tok.head]
    else:
        clauses = [c for c in tok.children if c.dep_ == "ccomp"]
    for clause in clauses:
        for s in (c for c in clause.children if c.dep_ in {"nsubj", "nsubjpass"}):
            if s.text == "I":
                return True
            if s.lower_ == "we" and (
                _plainly_past(clause)
                or any(c.dep_ in {"aux", "auxpass"} and _plainly_past(c) for c in clause.children)
            ):
                return True
    return False


def pronoun_speaker(tok) -> bool:
    """The reporting verb at ``tok`` has only "he"/"she" as its subject, so
    the sentence names no source ("He argues that many people will buy
    insurance")."""
    subj = nearest_subject(tok)
    return subj is not None and subj.lower_ in _SAME_PERSON


#: "...because diabetes develops in children, according to the Diabetes
#: Research Institute Foundation.": the attribution closes the sentence.
_ACCORDING_AT_END = re.compile(
    r",\s*according\s+to\s+[^,;:]+[.!?][\"'\u201d\u2019)\]]*\s*$", re.IGNORECASE
)


def attribution_at_end(sentence: str) -> bool:
    """The sentence ends on ", according to X.": the whole sentence is the
    source's claim (Swales 1990: a non-integral citation attributes the
    proposition before it), so nothing in it is the writer's comment."""
    return bool(_ACCORDING_AT_END.search(sentence))


def unmarked_block_quote(sentence: str, verbs: frozenset) -> bool:
    """ "Grossman writes: Grendal fights inhumanly, ...": a reporting verb and
    a colon followed straight away by words with no quotation mark. The
    source's words follow unmarked, so where they end and the writer's begin
    cannot be told. A colon followed by nothing or only a reference ("states:
    (USA Today).", where the quotation itself was set aside) is not judged."""
    for m in re.finditer(r"\b([a-z]+)\s*:\s*(?:\u2014|--)?\s*", sentence):
        if m.group(1) in verbs and sentence[m.end() : m.end() + 1].isalpha():
            return True
    return False


# ── Round 6: a comment counts only where the writer's own voice is plain ─────
# Rounds of rules that took a follow-up as a comment unless it looked like more
# reporting did not converge: new papers kept bringing follow-ups that report
# more of the source in new ways. So a comment clause is now taken only when it
# carries at least one clear sign of the writer (Hyland 2005, "Metadiscourse",
# on the writer's stance; Petric 2007 on what a writer does with a citation):
# self mention, an attitude, booster or hedge word, a pointer back to the
# source's words, or a conclusion drawn from them.

#: First person singular: always the writer outside a quotation.
_FIRST_SINGULAR = re.compile(r"\bI\b|\b(?i:me|my|mine|myself)\b")
#: First person plural; "US" in capitals is the country (Hyland 2005).
_FIRST_PLURAL = re.compile(r"\b(?i:we|our|ours|ourselves)\b|\b(?:us|Us)\b")

#: Attitude markers, boosters and hedges (Hyland 2005, appendix lists, kept to
#: words that judge or weigh a claim). Left out: frequency words ("often"),
#: the plain "possible" and "apparent", and "would", which a source's own
#: claims carry as often as the writer's comment does.
STANCE_WORDS = frozenset(
    {
        # attitude markers
        "admittedly", "amazing", "amazingly", "appropriate", "appropriately",
        "inappropriate", "astonishing", "astonishingly", "correct", "correctly",
        "incorrect", "incorrectly", "curious", "curiously", "desirable", "disappointing",
        "fortunately", "unfortunately", "hopefully", "important", "importantly",
        "interesting", "interestingly", "preferable", "remarkable", "remarkably",
        "shocking", "shockingly", "striking", "strikingly", "surprising", "surprisingly",
        "surprise", "unbelievable", "understandable", "understandably", "unexpected",
        "unexpectedly", "unusual", "unusually", "significant", "significantly",
        "convincing", "convincingly", "unconvincing", "flawed", "problematic",
        "questionable", "valid", "invalid", "persuasive", "persuasively", "compelling",
        "insightful", "accurate", "accurately", "inaccurate", "misleading", "mistaken",
        "wrong", "wrongly", "rightly", "apt", "aptly", "unfair", "naive", "simplistic",
        "absurd", "fascinating", "troubling", "disturbing", "ironic", "ironically",
        "notably", "noteworthy", "crucial", "agree", "agrees", "disagree", "disagrees",
        "wisely", "foolish", "admirable", "excellent", "profound", "fantastic",
        # evaluative nouns: the writer judging the claim
        "contradiction", "mistake", "misstatement", "absurdity", "flaw",
        # boosters
        "actually", "certainly", "clearly", "decidedly", "definitely", "evidently",
        "indeed", "indisputably", "obviously", "obvious", "surely", "undeniably",
        "undoubtedly", "doubtless", "unquestionably",
        # hedges
        "perhaps", "probably", "likely", "unlikely", "possibly", "presumably",
        "arguably", "seemingly", "apparently", "may", "might", "could", "seems", "seem",
    }
)  # fmt: skip
#: The writer's own recommendation ("Applications should only be trusted
#: ones"). It is the writer's only when the source recommended nothing: after
#: "a reform needs to be simpler", "A reform must also apply to Congress ...
#: they should not be exempt" carries on the source's recommendation.
_RECOMMENDS = frozenset({"should", "ought"})
_SOURCE_RECOMMENDS = re.compile(r"\b(?i:should|ought|must|needs?\s+to|has\s+to|have\s+to)\b")
_STANCE_PHRASES = re.compile(
    r"\b(?i:of\s+course|in\s+fact|it\s+is\s+safe\s+to\s+say"
    # endophoric markers (Hyland 2005): the writer pointing within the paper
    r"|as\s+(?:will\s+be\s+|was\s+|is\s+)?(?:shown|seen|discussed|mentioned|noted)"
    r"\s+(?:above|below|earlier|later|in|before))\b"
)

#: Nouns that name the cited words themselves ("this quote", "these figures").
_CITED_NOUNS = (
    r"quote|quotes|quotation|claim|claims|statement|statements|idea|ideas|passage|finding"
    r"|findings|argument|arguments|view|views|worldview|point|points|notion|concept|theory"
    r"|statistic|statistics|number|numbers|figure|figures|data|evidence|example|observation"
    r"|assertion|description|definition|belief|beliefs|perspective|reasoning|logic|line"
    r"|lines|sentence|phrase|words?|excerpt|analysis|conclusion|interpretation|explanation"
    r"|suggestion|approach|message|thought|thoughts|reading|insight|question|image|vow"
    r"|promise|remark|comment|response|answer|advice|warning|lesson|verse|metaphor|symbol"
    r"|(?:type|kind|sort)\s+of\s+[a-z]+"
)
#: Verbs a writer uses to say what the cited words do ("this shows").
_POINTER_VERBS = (
    r"shows?|showed|means?|meant|suggests?|suggested|implies|imply|implied|demonstrates?"
    r"|proves?|illustrates?|indicates?|reveals?|explains?|highlights?|emphasi[sz]es?"
    r"|reflects?|supports?|makes?|made|helps?|leads?|led|raises?|ties|relates?|connects?"
    r"|(?:is|was|are|were|does|do|did|can|could|may|might|would|will|should|has|have)"
    r"(?:n['’]t)?|isn['’]t|seems?|appears?"
)
#: A pointer back to the source's words as the subject of the writer's verb
#: (Halliday & Hasan 1976, demonstrative reference), at the clause opening or
#: after a fronted phrase: "This shows", "These statistics show", "This
#: quote", "of the two mentioned here, this is"; anywhere: "which means",
#: "in other words", "that is,", "meaning that"; and a noun phrase in
#: apposition renaming the quotation ("..." A message that Chanticleer
#: ignores).
_POINTER_BACK = re.compile(
    r"(?:^\W*|,\s*)(?i:(?:and|but|so|yet|while|although|though)\s+)?(?i:this|these|such)\s+"
    r"(?:(?i:[a-z'’-]+\s+)?(?i:" + _CITED_NOUNS + r")s?\b"
    r"|(?:[a-z]+ly\s+)?(?i:" + _POINTER_VERBS + r")\b)"
    r"|\b(?i:which)\s+(?:[a-z]+ly\s+)?"
    r"(?i:shows|means|suggests|implies|demonstrates|proves|illustrates|indicates|reveals)\b"
    r"|\b(?i:in\s+other\s+words|that\s+is\s+to\s+say|that\s+is\s*,|meaning\s+that)"
    r"|^\W*(?i:a|an)\s+(?:[a-z]+\s+)?(?i:" + _CITED_NOUNS + r")s?\s+(?:that|which)\b"
    # the writer explaining it: "it is because he has not hate or love enough"
    r"|^\W*(?i:(?:and|but)\s+)?(?i:it|this|that)\s+is\s+(?:(?:partly|simply|only)\s+)?"
    r"(?i:because|why)\b"
    # the source's words as the object of the writer's verb: "Later botanists
    # more than confirm his observations"
    # "explains what this sentence really means", "supports this claim"
    r"|\b(?i:what|how|why)\s+(?i:this|that|these|those)\s+(?i:" + _CITED_NOUNS + r")s?\b"
    r"|\b[a-z]+(?:s|ed)\s+(?i:this|these|those)\s+(?i:" + _CITED_NOUNS + r")s?\b"
    r"|\b(?!(?:and|but|or|nor|of|in|on|to|with|that|for|by|from|as|at|about|through)\b)"
    r"[a-z]+\s+(?i:his|her|their)\s+(?i:" + _CITED_NOUNS + r")s?\b"
)
#: The writer naming what the source means: "Lang's point here is that",
#: "his argument is that".
_SOURCE_POINT_IS = re.compile(
    r"\b(?:[Hh]is|[Hh]er|[Tt]heir|[A-Z][\w-]*['’]s?)\s+(?:main\s+|central\s+|real\s+)?"
    r"(?i:point|argument|claim|message|idea|meaning|purpose|intent)\s+(?:here\s+)?is\s+that\b"
)
#: A conclusion drawn by the writer, opening the clause (Halliday & Hasan
#: 1976, causal conjunction).
_CONCLUSION_OPENING = re.compile(
    r"^\W*(?i:thus|therefore|so|hence|consequently|as\s+a\s+result|accordingly)\b"
)
#: "according to Ray", "..., he tells us,": the clause is attributed to a
#: source, so it is the source's, not the writer's.
_ATTRIBUTED = re.compile(
    r"\b(?i:according\s+to)\s+[A-Z]"
    # "..., he tells us, ...": a reporting frame set off inside the clause
    r"|,\s*(?:he|she|they|[A-Z][\w.'\u2019-]*)\s+(?:also\s+)?"
    r"(?:says|said|tells\s+us|told\s+us|adds|added|writes|wrote|argues|argued|insists"
    r"|maintains|observes|notes|explains|continues|claims)\s*(?:,|$)"
    # "the income which he considered to be $1,500": the source's own view
    r"|\b(?:which|that|whom|what)\s+(?:he|she|they)\s+(?:also\s+)?(?:considers?|considered"
    r"|calls?|called|describes?|described|says?|said|believes?|believed|thinks?|thought"
    r"|sees?|saw|regards?|regarded|deems?|deemed)\b"
)


def first_person_plural(text: str) -> bool:
    return bool(_FIRST_PLURAL.search(text))


def plain_writer_voice(clause: str, source: str) -> bool:
    """``clause`` (outside any quotation) shows the writer plainly: "I"/"my";
    "we"/"our"/"us" when the source itself did not speak of "we" (a source
    saying "our actions give us a starting point" makes a following "we" the
    source's generic "we", not the writer's); a word of attitude or stance;
    "should"/"ought" when the source recommended nothing; a pointer back to
    the cited words; or a conclusion marker opening the clause. ``source`` is
    the citing sentence, quotations included."""
    if _ATTRIBUTED.search(clause):
        return False  # "..., according to Ray": still the source's claim
    if _FIRST_SINGULAR.search(clause):
        return True
    if _FIRST_PLURAL.search(clause) and not first_person_plural(source):
        return True
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", clause)}
    if words & STANCE_WORDS or _STANCE_PHRASES.search(clause):
        return True
    if words & _RECOMMENDS and not _SOURCE_RECOMMENDS.search(source):
        return True
    return bool(
        _POINTER_BACK.search(clause)
        or _SOURCE_POINT_IS.search(clause)
        or _CONCLUSION_OPENING.match(clause)
    )


#: Pronouns that, opening a follow-up, stand for the source or what it
#: describes ("It pushes us to earn our own living", "He follows this up").
_PRONOUN_SUBJECT = re.compile(
    r"^\W*(?i:(?:and|but|then|also)\s+)?(?:He|She|They|he|she|they)\s+[a-z]"
    r"|^\W*(?i:(?:and|but|then|also)\s+)?(?:It|it)\s+(?!(?:is|was|would|will|may|might|can"
    r"|could|should|must|seems|seemed|appears|appeared|becomes|became|has|had|makes)\b)"
    r"[a-z]+(?:s|ed)\b"
)


def pronoun_for_the_source(clause: str) -> bool:
    """The clause opens on "he"/"she"/"they", or on "it" with a verb of its
    own ("It pushes"), standing for the source or what it describes. An
    "it" opening "it is likely", "it would be" is the writer's frame."""
    return bool(_PRONOUN_SUBJECT.match(clause))


#: "Here he equates morality with sacrifice", "Here Paul is showing": the
#: writer reading what the source does in the passage just quoted (Halliday &
#: Hasan 1976, "here" as reference back), as long as the verb is not one more
#: reporting verb ("Here he says").
_HERE_READING = re.compile(
    r"^\W*(?i:here|in\s+this\s+(?:passage|quote|quotation|verse|line|statement))\s*,?\s+"
    r"(?:he|she|they|[A-Z][\w.'’-]*(?:\s+[A-Z][\w.'’-]*){0,2})\s+"
    r"(?:(?:is|was|are|were)\s+)?(?:[a-z]+ly\s+)?(?P<verb>[a-z]+)"
)


def reading_here(clause: str, reporting: frozenset) -> bool:
    """``clause`` opens "Here he equates ...": the writer's reading of the
    passage, unless its verb is one of the ``reporting`` verbs."""
    m = _HERE_READING.match(clause)
    return (
        bool(m)
        and m.group("verb") not in reporting
        and not m.group("verb").endswith(
            ("says", "saying", "writes", "writing", "states", "stating")
        )
    )


# ── Round 6: appeals that cite no outside source ─────────────────────────────
# Hyland (1999) and Swales (1990, ch. 7): an appeal brings in someone outside
# the writer's text as the origin of a claim. In a paper about a story, poem or
# film, the people inside the work (its characters, its narrator) speak in the
# work being analysed; quoting them is reading the work, not appealing to an
# authority (Genette 1980, "Narrative Discourse", on the narrator as a voice
# inside the narrative).

#: "There is a moment in The Strange where Maria offers ... and he explains":
#: a scene of the work, so whoever speaks in it is a character.
_SCENE = re.compile(
    r"\b(?i:moment|scene|episode)\s+(?:(?i:in|of)\s+[^,;:.!?]{1,60}?\s+)?"
    r"(?i:where|when|in\s+which)\b"
)
#: Nouns for a voice inside the work being analysed.
WORK_VOICES = frozenset({"narrator", "narrators"})


def in_a_scene(text: str, start: int, a: int) -> bool:
    """The reporting verb at ``a`` (in a sentence starting at ``start``) is
    said in a scene of the work the writer describes ("a moment in X where
    ... he explains")."""
    return bool(_SCENE.search(text[start:a]))


def not_a_source_agent(by_tok, source_nouns: frozenset) -> bool:
    """ "as suggested by the creation of groups": the agent after "as ... by"
    is a common noun naming an event or a thing, not a person, a named work
    or a source noun, so no one is cited (an appeal needs a source as its
    agent, Hyland 1999)."""
    obj = next((c for c in by_tok.children if c.dep_ == "pobj"), None)
    if obj is None or obj.pos_ != "NOUN":
        return False
    if obj.lower_ in source_nouns or obj.lower_.endswith(_PERSON_ENDINGS):
        return False
    return not any(
        c.pos_ == "PROPN" and c.dep_ in {"compound", "poss", "nmod"} for c in obj.children
    )


# ── Round 8: speakers in a story the paper itself tells ─────────────────────
# A story with dialogue (fan fiction, a novel chapter) quotes its characters
# in turns of speech closed by a dialogue tag ("..., Susan said"; "...,"
# said Myrcella). What a character says inside such a turn ("in the words of
# Aslan", "Tommen maintains that ...") is part of the story, not an outside
# source the writer brings in (Swales 1990, ch. 7; Hyland 1999). Speech tags
# in the past tense are the narrative ones (Biber et al. 1999 §11.2.1 on
# reporting clauses in fiction); an essay cites in the present ("Pope says").

#: Past-tense dialogue tags of narrative fiction.
_DIALOGUE_TAG_WORDS = (
    "said|asked|replied|cried|answered|exclaimed|shouted|whispered|muttered|yelled|"
    "snapped|sighed|laughed|called|began|started|continued|added|demanded|murmured"
)
_SPEAKER = r"(?:([A-Z][a-z]+)|he|she|they|I)"
#: '...," Susan said', '...?" he asked', '...," said Myrcella'.
_DIALOGUE_TAG = re.compile(
    r"[,!?\u2014-]\s*[\"\u201d]\s*(?:" + _SPEAKER + r"\s+(?:" + _DIALOGUE_TAG_WORDS + r")\b"
    r"|(?:" + _DIALOGUE_TAG_WORDS + r")\s+([A-Z][a-z]+)\b)"
)
#: A story with dialogue: at least this many dialogue tags next to a quotation.
_MIN_DIALOGUE_TAGS = 5
#: How far back to look for the quotation mark that opened a turn of speech.
_TURN_LOOKBACK = 3000


def dialogue_speakers(text: str) -> tuple[int, frozenset[str]]:
    """(number of dialogue tags next to a quotation, names that speak in them)."""
    n = 0
    names = set()
    for m in _DIALOGUE_TAG.finditer(text):
        n += 1
        name = m.group(1) or m.group(2)
        if name:
            names.add(name)
    return n, frozenset(names)


def tells_a_story_with_dialogue(text: str) -> bool:
    return dialogue_speakers(text)[0] >= _MIN_DIALOGUE_TAGS


def in_a_turn_of_speech(text: str, pos: int) -> bool:
    """``pos`` sits inside a double-quoted turn of speech opened earlier in its
    paragraph and not yet closed. A straight quote typed between two letters
    ("wasn"t") is an apostrophe typed with the wrong key, not a mark; a
    straight quote after a space or the start opens, any other closes. The
    turn may run over several sentences ("I spoke briefly ... He maintains
    that ... the cup.")."""
    lo = max(0, pos - _TURN_LOOKBACK)
    brk = text.rfind("\n\n", lo, pos)
    if brk != -1:
        lo = brk
    inside = False
    for i in range(lo, pos):
        ch = text[i]
        if ch == "\u201c":
            inside = True
        elif ch == "\u201d":
            inside = False
        elif ch == '"':
            before = text[i - 1] if i > 0 else " "
            after = text[i + 1] if i + 1 < len(text) else " "
            if before.isalpha() and after.isalpha():
                continue  # "wasn"t": an apostrophe
            inside = before.isspace() or before in "([\u2014-" or i == 0
    return inside


# ── Round 9: a paper that reads as a story ───────────────────────────────────
# In a story, "X says", "So Hatch says:", "Dorothy says that" are its
# characters speaking (Biber et al. 1999 §11.2.1 on reporting clauses in
# fiction), whether or not quotation marks are typed. Rule-by-rule repairs
# kept missing new novels (unread fresh9, 2026-12-09: authority right in 15
# of 15 essay places, 0 of 13 in novels), so the whole paper is read once:
# a story is not measured for appeals to authority at all.
#
# Two kinds of evidence, both from the whole paper, each paired with a low
# rate of nominalisations, the plainest sign of expository prose (Biber 1988,
# dimension 1; abstract nouns in -tion, -ment, -ness, -ity, -ism, -ance,
# -ence); every essay, sermon and paper of argument in the development
# corpora has more of them than the bars below once it has dialogue:
#  1. dialogue: a share of the sentences open with a quotation mark, the
#     turns of a conversation, as fiction is written;
#  2. narration in the present tense with bare speech tags ("He says We
#     aren't getting ...", "So I says I would ...").
# A paper under 1,000 words is not judged: a single anecdote in a sermon or
# a short scene quoted in an essay can look like either, and a paper the
# test cannot judge is measured as before.
# Narration alone (past tense, third person, names) was tried and dropped:
# autobiography and travel writing (Douglass, Thoreau) read the same way.

STORY_MIN_WORDS = 1000
#: Share of sentences that open with a quotation mark.
STORY_MIN_DIALOGUE_SHARE = 0.15
#: Nominalisations per 1,000 words allowed alongside dialogue.
STORY_MAX_NOMINALS_DIALOGUE = 28.0
#: Bare "<name or pronoun> says" per 1,000 words.
STORY_MIN_SAYS_RATE = 4.0
#: Nominalisations per 1,000 words allowed alongside "says" narration.
STORY_MAX_NOMINALS_SAYS = 8.0

_NOMINAL = re.compile(
    r"\b[a-z]{3,}(?:tion|tions|ment|ments|ness|ity|ities|ism|isms|ance|ances|ence|ences)\b"
)
_OPENS_WITH_QUOTE = re.compile(r"^[\s(\[]*[\"“‘']")
_BARE_SAYS = re.compile(r"\b(?:[A-Z][a-z]+|he|she|I)\s+says\b")


def story_evidence(doc) -> dict[str, float]:
    """The whole-paper measures ``reads_as_a_story`` decides on."""
    n = doc.word_count
    sentences = doc.sentences
    per_k = 1000.0 / n if n else 0.0
    return {
        "words": float(n),
        "dialogue_share": (
            sum(1 for s in sentences if _OPENS_WITH_QUOTE.match(s)) / len(sentences)
            if sentences
            else 0.0
        ),
        "nominals_per_1000": len(_NOMINAL.findall(doc.clean)) * per_k,
        "says_per_1000": len(_BARE_SAYS.findall(doc.clean)) * per_k,
    }


@once_per_paper
def reads_as_a_story(doc) -> bool:
    """The paper (a ``TextDoc``) tells a story through its characters' speech."""
    if doc.word_count < STORY_MIN_WORDS:
        return False
    e = story_evidence(doc)
    if (
        e["dialogue_share"] >= STORY_MIN_DIALOGUE_SHARE
        and e["nominals_per_1000"] <= STORY_MAX_NOMINALS_DIALOGUE
    ):
        return True
    return (
        e["says_per_1000"] >= STORY_MIN_SAYS_RATE
        and e["nominals_per_1000"] <= STORY_MAX_NOMINALS_SAYS
    )
