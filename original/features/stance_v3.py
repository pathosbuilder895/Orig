"""features/stance_v3.py: third round of FEATURE_SET=3 stance rules.

Hedges and boosters (Hyland, *Metadiscourse*, 2005, ch. 3 and appendix) are
epistemic: a hedge withholds the writer's full commitment to a proposition, a
booster asserts it with certainty. Hyland asks that "every instance should be
studied in its sentential co-text", because most of the words on his lists
have other senses. ``original.features.tier3.hedge_spans`` and
``assertion_spans`` already drop many of those other senses; the two functions
here drop more, each one named after the sense it removes:

* ``hedge_rejected``: a hedge word used in a sense that is not epistemic.
* ``booster_spans``: since the eighth round boosters are counted the other
  way round, by a whitelist of forms that cannot be read any other way.

Both are called only under ``feature_flags.text_v3()`` (FEATURE_SET=3), from
tier3, so FEATURE_SET unset, 1 or 2 never reaches this module. Both take the
paper's clean text and the ``{offset: spaCy token}`` map (``None`` without
spaCy); without spaCy each rule either uses a plain word pattern or leaves
the place to tier3's existing decision.

The modal rules follow Coates (*The Semantics of the Modal Auxiliaries*,
1983): root (permission, ability, duty) "may" and "must" go with an agentive
subject and an action verb; epistemic ones with a stative verb, "be", or a
perfect.

The fourth round (sections marked "Fourth round") adds, from the answer
key's misses: frequency words in a question or an instruction; antithetic
"rather"; archaic "somewhat"; dynamic "could" after a superlative; a modal
sharing the sense of a concessive or purposive one it is coordinated with;
and phrases mentioned in quotation marks rather than used.
"""

from __future__ import annotations

import re

_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")


def _before(text: str, a: int, n: int) -> list[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text, max(0, a - 160), a)][-n:]


def _after(text: str, b: int, n: int) -> list[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text, b, min(len(text), b + 160))][:n]


#: Clause breaks: punctuation and the long dash (written by code point).
_CLAUSE_BREAK = re.compile("[,;:.!?()" + chr(0x2014) + "]")


def _clause_before(text: str, a: int) -> str:
    """The text from the last clause break up to ``a``, lower-cased."""
    return _CLAUSE_BREAK.split(text[max(0, a - 200) : a])[-1].lower()


def _sentence_around(text: str, a: int, b: int) -> str:
    start = max(text.rfind(c, 0, a) for c in ".!?\n")
    ends = [i for i in (text.find(c, b) for c in ".!?\n") if i >= 0]
    return text[start + 1 : min(ends) if ends else len(text)].lower()


# ── Hedges ───────────────────────────────────────────────────────────────────

#: A "that" clause after these verbs states a wish or a prayer, so its "may"
#: is optative ("we pray that the name of saint may be synonymous"), not a
#: softened claim.
_WISH_VERBS = frozenset(
    {
        "pray", "wish", "hope", "grant", "desire", "ask", "beseech", "entreat", "long",
        "cry", "command", "ordain", "will", "plead", "intercede", "beg", "petition",
    }
)  # fmt: skip
#: "may confidently expect", "may safely be entrusted": what is permitted or
#: warranted, not a possibility (the answer key: "the power of making treaties
#: may be safely lodged" is not a hedge).
_MAY_WARRANT = frozenset(
    {
        "confidently", "safely", "justly", "fairly", "rightly", "lawfully", "freely",
        "boldly", "securely", "properly", "reasonably", "fitly", "truly", "well",
    }
)  # fmt: skip
#: Action verbs that a permission "may" grants to a named person (Coates
#: 1983, root "may": agentive subject, dynamic verb): "he may come to and
#: remain at Louisville".
_PERMISSION_VERBS = frozenset(
    {
        "come", "go", "remain", "stay", "leave", "enter", "return", "depart", "proceed",
        "visit", "attend", "retain", "keep", "use", "choose", "vote", "sell", "buy",
        "apply", "withdraw", "resign", "marry", "sit", "rest", "eat", "drink",
    }
)  # fmt: skip
_PERSON_PRONOUNS = frozenset({"he", "she", "they", "you", "ye", "thou", "i", "we"})
#: Concessive clause openers: "although each of the parties may feel
#: disappointed", "though they may sometimes obstruct". The answer key labels
#: concessive "may" as not a hedge.
_CONCESSIVE = re.compile(r"\b(?:although|though|albeit|whatever|whatsoever|however)\b")
#: "Favorable as this view of the subject may be": an adjective or adverb, then
#: "as", opening the clause.
_AS_CONCESSIVE = re.compile(r"^\s*(?:and\s+|but\s+)?(?:\w+\s+){1,2}as\b")
#: "as far as an army may be considered": extent, not concession.
_AS_FAR = re.compile(r"^\s*(?:and\s+|but\s+)?(?:as|so|in\s+so)\s+(?:far|long|much|soon)\s+as\b")
#: "if I may use the expression", "if one might so describe it", "while I may
#: speak to-day": permission formulas.
_PERMISSION_FORMULA = re.compile(r"\b(?:if|while|whilst)\s+(?:i|we|one|you)\s*$", re.IGNORECASE)
_FREQUENCY = frozenset({"sometimes", "often", "frequently", "usually", "generally"})
#: Frequency words that set one occasion against another: "sometimes as
#: supplements, sometimes as correctives", "Sometimes he is afraid ...;
#: another time he fears". They divide events between occasions; they do not
#: soften a claim (answer key).
_CORRELATIVE_PARTNER = re.compile(
    r"\b(?:sometimes|at\s+times|another\s+time|at\s+other\s+times|other\s+times|"
    r"at\s+another\s+time|now\s+and\s+then)\b"
)
#: "nearly related", "nearly allied": closely, not approximately.
_NEARLY_CLOSELY = frozenset(
    {"related", "allied", "connected", "akin", "concerned", "affected", "touched", "resembling"}
)
#: People a "seem" can be seen by other than the writer and reader.
_OBSERVER_PRONOUNS = frozenset({"him", "her", "them", "thee"})


def hedge_rejected(text: str, a: int, b: int, toks) -> bool:
    """True when the hedge word at ``text[a:b]`` is used in a sense that does
    not soften the writer's commitment to a claim (Hyland 2005)."""
    w = text[a:b].lower().replace("’", "'")
    tok = toks.get(a) if toks is not None else None
    after = _after(text, b, 3)
    nxt = after[0] if after else ""
    if _mentioned(text, a, b):
        return True  # "on the whole"-ness: the phrase is named, not used
    if _hedge_fifth_round(text, a, b, w, tok, after):
        return True
    if _hedge_sixth_round(text, a, b, w, tok, after):
        return True
    if w in {"may", "might", "could"} and _modal_fourth_round(text, a, b, w, tok, toks):
        return True
    if w in {"may", "might"}:
        return _modal_not_hedge(text, a, b, w, tok, after)
    if w in _FREQUENCY:
        return (
            _frequency_correlative(text, a, b)
            or _frequency_not_hedge(text, a, b, tok)
            or (tok is not None and _narrative_or_own(tok))
        )
    if w == "somewhat" and _somewhat_pronoun(text, a, b, tok):
        return True
    if w == "nearly":
        return nxt in _NEARLY_CLOSELY
    if w in {"probable", "likely"} and _before(text, a, 2) == ["more", "than"]:
        return True  # "more than probable": a strengthened claim, not a softened one
    if w in {"possible", "impossible"}:
        # "it is possible to speak much": what can be done (dynamic
        # possibility, Coates 1983), not how sure the writer is.
        return nxt == "to"
    if w in {"suggest", "suggests", "suggested"}:
        return _suggest_not_hedge(text, b, tok, nxt)
    if w in {"suspect", "suspects"}:
        # Hyland's "suspect" introduces a proposition ("I suspect that ...");
        # "will not suspect him of any such virtue" accuses.
        if tok is not None:
            return not any(c.dep_ == "ccomp" for c in tok.children)
        return nxt != "that"
    if w == "believe":
        if nxt in {"in", "on"}:
            return True  # "I believe in Thee": faith, not a softened claim
    if w == "think":
        # "We think ninety-nine years a long time": think = consider, an
        # object and its description, no proposition (Hyland counts "think"
        # only where it introduces one).
        if tok is not None and any(c.dep_ == "dobj" for c in tok.children):
            return not any(c.dep_ == "ccomp" for c in tok.children)
    if w == "doubt":
        prev = _before(text, a, 1)
        if prev and prev[0] in {"don't", "didn't", "doesn't", "no", "nor", "never"}:
            return True  # "I don't doubt but that": certainty
    if w == "rather":
        # "rather dangerous than friendly": a preference between two, not a
        # softened degree.
        if "than" in after:
            return True
        return _rather_instead(text, a)
    if w == "fairly":
        # Hyland's "fairly" softens a degree ("fairly large"); before a verb
        # it means honestly ("than fairly appeared").
        if tok is not None and tok.i + 1 < len(tok.doc):
            return tok.doc[tok.i + 1].pos_ not in {"ADJ", "ADV"}
        return False
    if w in {"seem", "seems", "seemed", "seeming"}:
        if len(after) >= 2 and after[0] == "to":
            if after[1] in _OBSERVER_PRONOUNS:
                return True  # "began to seem to him": a character's view
            m = re.match(r"\s*to\s+([A-Z][a-z]+)\b", text[b:])
            if m and tok is not None:
                nt = tok.doc[tok.i + 2] if tok.i + 2 < len(tok.doc) else None
                return nt is not None and nt.pos_ == "PROPN"  # "seem to Archie"
    if w == "in a sense":
        # "in a sense that many Christians have no conception of": a meaning
        # of a word, not a softener.
        return nxt in {"that", "which", "of", "in"}
    return False


# ── Fourth round: hedges ─────────────────────────────────────────────────────

#: Quotation marks around a phrase that is named rather than used.
_QUOTES = "\"'“”‘’«»"


def _mentioned(text: str, a: int, b: int) -> bool:
    """``text[a:b]`` stands inside its own quotation marks ("“on the
    whole”-ness"): the writer names the phrase, so it neither softens nor
    boosts a claim (the use/mention distinction; Hyland 2005 counts only
    markers the writer uses about a proposition)."""
    before = text[a - 1 : a] if a > 0 else ""
    after = text[b : b + 1]
    return bool(before) and before in _QUOTES and bool(after) and after in _QUOTES


#: "the very least that they could mean": a relative clause after a
#: superlative sets out the range of what is possible (Coates 1983, dynamic
#: "could"), not the writer's doubt.
_SUPERLATIVE_RELATIVE = re.compile(
    r"\b(?:least|most|best|worst|utmost|uttermost|(?:the|my|our|your|his|her|its|their)\s+\w+est)"
    r"\s+(?:that|which)\s+(?:[\w'’]+\s+){0,2}$",  # not the verb "suggest that it may"
    re.IGNORECASE,
)
#: "might seek the strangest lands and still find": the modal sets up a
#: concession that the rest of the sentence overrides (Quirk et al. 1985,
#: 15.40, concessive conditions), not a softened claim.
_AND_STILL = re.compile(r"^[^,.;:!?]{0,100}?\b(?:and|but)\s+(?:still|yet)\b", re.IGNORECASE)
_MODAL_WORD = re.compile(r"(?<![\w'’])(?:may|might)(?![\w'’])", re.IGNORECASE)


def _modal_fourth_round(text: str, a: int, b: int, w: str, tok, toks) -> bool:
    """Senses of "may", "might" and "could" that are not epistemic."""
    if _SUPERLATIVE_RELATIVE.search(text[max(0, a - 60) : a]):
        return True  # "the very least that they could mean"
    if w == "could":
        return False
    if _AND_STILL.match(text[b : b + 200]):
        return True  # "The soul might seek ... and still find"
    if tok is not None:
        head = tok.head
        subj = [
            c
            for c in head.children
            if c.dep_ in {"nsubj", "nsubjpass"} and c.left_edge.i == tok.i + 1 and c.i < head.i
        ]
        if subj:
            # "by this then may the soul ... understand": the subject follows
            # the modal after a fronted adverbial; inversion marks ability or
            # wish ("may" = can), not a hedge (Coates 1983).
            if any(t.i < tok.i for t in tok.sent if not t.is_punct):
                return True
    return _coordinated_with_rejected(text, a, b, toks)


def _sentence_start_offset(text: str, a: int) -> int:
    return max(text.rfind(c, 0, a) for c in ".!?\n") + 1


def _question_after(text: str, b: int) -> bool:
    m = re.search(r"[.!?]", text[b:])
    return bool(m) and m.group(0) == "?"


#: Openers of a concessive, purpose, wish or conditional clause, whose sense
#: a coordinated modal shares.
_SHARED_SENSE = re.compile(
    r"\b(?:that|lest|though|although|however(?!\s*,)|whatever|whatsoever|if|albeit)\b",
    re.IGNORECASE,
)


def _coordinated(toks, pa: int, a: int, opener: str) -> bool:
    """The modal at ``a`` continues the clause of the modal at ``pa``: its
    verb is a conjunct of that modal's verb ("however you may have reformed
    ..., and may have had"), or, under one "that", a further clause with its
    own subject ("that my faith may grow ..., and my charity ... may never
    fail"). Without a parse, only the plain text decides."""
    if toks is None:
        return True
    t, p = toks.get(a), toks.get(pa)
    if t is None or p is None:
        return False
    head = t.head
    for _ in range(6):
        if head.i == p.head.i:
            return True
        if head.dep_ != "conj" or head.head.i == head.i:
            break
        head = head.head
    own_subject = any(c.dep_ in {"nsubj", "nsubjpass"} for c in t.head.children)
    return opener in {"that", "lest"} and own_subject


def _coordinated_with_rejected(text: str, a: int, b: int, toks) -> bool:
    """A modal coordinated with an earlier one in the same sentence shares its
    sense: "however you may have reformed ..., and may have had ..., and may
    keep up" is concessive throughout; "that my faith may grow ..., and my
    charity ... may never fail" is one prayer. The chain is followed back to
    the modal whose own clause opens with a concession, purpose or wish; if
    that one is not counted as a hedge, neither is this one."""
    from . import tier3 as _t3  # tier3 imports this module; deferred to avoid a cycle

    start = _sentence_start_offset(text, a)
    cur = a
    for _ in range(6):
        prev = None
        for m in _MODAL_WORD.finditer(text, max(start, cur - 240), cur):
            prev = m
        if prev is None:
            return False
        between = text[prev.end() : cur]
        if (
            re.search(r"[;:(\[\])]", between)
            or not re.search(r"\b(?:and|or|nor)\b", between, re.I)
            or re.search(r"\bbut\b", between, re.I)  # "not only may ..., but may": a new claim
        ):
            return False
        pa, pb = prev.span()
        openers = list(_SHARED_SENSE.finditer(text, start, pa))
        opener = openers[-1] if openers else None
        governs = opener is not None and not re.search(r"[,;:]", text[opener.end() : pa])
        if not _coordinated(toks, pa, cur, opener.group(0).lower() if governs else ""):
            return False
        if governs:
            ptok = toks.get(pa) if toks is not None else None
            pw = text[pa:pb].lower()
            return not _t3._hedge_here(text, pa, pb, toks) or _modal_not_hedge(
                text, pa, pb, pw, ptok, _after(text, pb, 3)
            )
        cur = pa
    return False


#: The writer and the reader: a perfect-tense frequency report about them
#: ("you and they have been often together") tells what happened to them,
#: not a general claim.
_PERSONAL_SUBJECTS = frozenset({"i", "we", "you", "ye", "thou"})


def _frequency_not_hedge(text: str, a: int, b: int, tok) -> bool:
    """Hyland (2005) counts a frequency word as a hedge where it limits a
    general claim ("they often make a man lay to heart"). In a question it
    asks, in an instruction it tells the reader what to do, and in a
    perfect-tense report about named people it records what happened; none
    of these withholds commitment from a claim."""
    if _question_after(text, b) and (
        _INTERROGATIVE_OPEN.match(re.sub(r"\([^()]*\)", " ", text[_clause_start(text, a) : a]))
        or _INTERROGATIVE_OPEN.match(_clause_before(text, a))
    ):
        return True  # "what is usually done by persons of my station?"
    if tok is None:
        return False
    doc = tok.doc
    if tok.i + 1 < len(doc):
        nt = doc[tok.i + 1]
        lead = text[_clause_start(text, a) : a]
        if (
            nt.tag_ in {"VB", "VBP"}
            and nt.pos_ == "VERB"
            and not re.search(r"(?:eth|est|st)$", nt.lower_)
            and _IMPERATIVE_LEAD.match(lead)
            and not any(t.pos_ in {"VERB", "AUX"} and t.idx >= a - len(lead) for t in doc[: tok.i])
        ):
            # "In the midst of temptation often seek counsel": nothing but a
            # fronted phrase before a plain verb, so the verb is an imperative
            # (Quirk et al. 1985, 11.24).
            return True
    # "you and they have been ... or have been often together": the perfect
    # is on the frequency word's own verb, the subject may sit on the first
    # conjunct.
    head = tok.head
    if not any(
        c.dep_ == "aux" and c.lower_ in {"have", "has", "had", "hath"} for c in head.children
    ):
        return False
    return _subject_up(head) in _PERSONAL_SUBJECTS


#: A clause that opens as a question: a wh-word or an auxiliary first
#: ("whence is it that often ...?", "Does a belief cease ... as soon as it is
#: generally received?"), not a statement that reports one ("It is
#: sometimes asked, ..., what inducements could ...?").
_INTERROGATIVE_OPEN = re.compile(
    r"^\W*(?:(?:and|or|but|for|o)\W+)?(?:what|which|who|whom|whose|why|how|where|when|whence|"
    r"whither|whether|is|are|was|were|do|does|did|doth|can|could|shall|should|will|would|may|"
    r"might|have|has|had|hath|art|wilt|canst|shalt)\b",
    re.IGNORECASE,
)
#: What may stand before an imperative in its sentence: nothing, or one
#: prepositional phrase with no verb in it.
_IMPERATIVE_LEAD = re.compile(
    r"^\s*(?:(?:and|but|or|then|so)\s+)?(?:(?:in|at|on|by|with|under|amid|amidst|during|after|"
    r"before|for|from|among|amongst|upon)\s+[^,;:]*?,?\s*)?$",
    re.IGNORECASE,
)


def _clause_start(text: str, a: int) -> int:
    """Start of the sentence, or of the part after the last semicolon or
    colon, holding offset ``a``."""
    return max(text.rfind(c, 0, a) for c in ".!?;:\n") + 1


def _subject_up(head) -> str:
    for _ in range(4):
        subj = [c for c in head.children if c.dep_ in {"nsubj", "nsubjpass"}]
        if subj:
            return subj[0].lower_
        if head.dep_ != "conj" or head.head.i == head.i:
            return ""
        head = head.head
    return ""


def _somewhat_pronoun(text: str, a: int, b: int, tok) -> bool:
    """Archaic "somewhat" as a pronoun, "something" ("there is not somewhat
    corresponding", "somewhat else"): Hyland's "somewhat" is a downtoner
    before an adjective, adverb or verb, which "not" cannot precede."""
    prev = _before(text, a, 1)
    nxt = _after(text, b, 1)
    if (prev and prev[0] == "not") or (nxt and nxt[0] == "else"):
        return True
    return tok is not None and tok.dep_ in {"nsubj", "dobj", "attr", "pobj"}


def _rather_instead(text: str, a: int) -> bool:
    """Antithetic "rather" ("whereas pity is rather due to the criminal"):
    rather = instead, setting one claim against another (Quirk et al. 1985, 8.137,
    antithetic "rather"), not a downtoner."""
    prev = _before(text, a, 1)
    if prev and prev[0] in {"or", "but"}:
        return True  # "or rather", "but rather": a correction or contrast
    return bool(re.search(r"\b(?:whereas|instead|contrary)\b", _clause_before(text, a)))


#: "the fact that there may not be life", "a chance that it might rain": the
#: clause says what the noun is; it is no purpose (Quirk et al. 1985, 17.26).
CONTENT_NOUN_THAT = re.compile(
    r"\b(?:facts?|chances?|possibility|idea|belief|claim|theory|risk|danger|probability|"
    r"likelihood|opinion|argument)\s+that\s+(?:[\w'\u2019]+\s+){1,4}$",
    re.IGNORECASE,
)


def _modal_not_hedge(text: str, a: int, b: int, w: str, tok, after: list[str]) -> bool:
    nxt = after[0] if after else ""
    clause = _clause_before(text, a)
    if after[:2] == ["as", "well"]:
        return True  # "We may as well assert": it is no less reasonable to
    if nxt in _MAY_WARRANT or (len(after) >= 2 and nxt == "be" and after[1] in _MAY_WARRANT):
        if not (nxt == "well" and len(after) >= 2 and after[1] in {"be", "have"}):
            return True  # "may confidently expect", "may safely be entrusted"
    if _PERMISSION_FORMULA.search(text[max(0, a - 40) : a]):
        return True  # "if I may use the expression", "while I may speak"
    if _CONCESSIVE.search(clause) or (_AS_CONCESSIVE.search(clause) and not _AS_FAR.search(clause)):
        return True  # "although each may feel", "Favorable as this view may be"
    if re.search(r"\b(?:so|in\s+order)\s+that\b", clause):
        return True  # "so that they may see": purpose
    if tok is None:
        return False
    head = tok.head
    marks = {c.lower_ for c in head.children if c.dep_ == "mark"}
    if (
        marks & {"that", "lest"}
        and (head.dep_ != "ccomp" or _wish_or_bare_be(head.head))
        and not CONTENT_NOUN_THAT.search(text[_sentence_start_offset(text, a) : a])
    ):
        return True  # "that the name of saint may be synonymous": purpose or wish
    if w == "may" and head.pos_ == "VERB" and head.i > tok.i:
        lemma = head.lemma_.lower() or head.lower_
        subj = [c for c in head.children if c.dep_ == "nsubj"]
        if (
            subj
            and (subj[0].lower_ in _PERSON_PRONOUNS - {"i", "we"} or subj[0].pos_ == "PROPN")
            and (lemma in _PERMISSION_VERBS or head.lower_ in _PERMISSION_VERBS)
            and not any(
                c.dep_ in {"xcomp", "advcl"}
                and c.i > head.i
                and c.tag_ == "VB"
                and any(g.lower_ == "to" for g in c.children)
                for c in head.children
            )  # "may come to see": epistemic
        ):
            return True  # "he may come to and remain at Louisville": permission
    if w == "may" and _licence_do(text, tok, head):
        return True  # "what a government may do to us": permission, not a hedge
    return False


#: Subjects too vague to hold a licence: "This may do more harm than good",
#: "It may do to us what war did" (possibility).
_NOT_AGENTS = frozenset({"it", "this", "that", "these", "those", "which", "what", "there"})
#: After "may do": an act done to someone ("may do to us") or whatever the
#: doer pleases ("may do whatever they like"), the licence sense of "may"
#: (Coates 1983, 4.1, root "may" of permission). "may do harm" stays a hedge.
_LICENCE_AFTER_DO = re.compile(
    r"\s+(?:to\s+[a-z]|(?:what|whatever|as)\b[^.;:!?]{0,40}?\b(?:please|pleases|pleased|"
    r"like|likes|liked|choose|chooses|chose|wish|wishes|wished|will|wills)\b)",
    re.IGNORECASE,
)


def _licence_do(text: str, tok, head) -> bool:
    """FEATURE_SET=3, audit of 2026-12-10: "may do" with a noun or personal
    subject in the licence sense, as the pronoun rule above has it for verbs
    of motion and choice: "a government may do to us", "The rulers may do
    whatever they please"."""
    if head.i < tok.i or head.lower_ != "do":  # the bare form "may" takes
        return False
    subj = _subject_up(head)
    if not subj or subj in _NOT_AGENTS:
        return False
    return bool(_LICENCE_AFTER_DO.match(text, head.idx + len(head.text)))


#: Verbs whose "that" clause reports a thought, a statement or a finding, so
#: a "may" in it can be the writer's softening ("I believe that it may").
_PROPOSITION_VERBS = frozenset(
    {
        "think", "believe", "know", "say", "suppose", "hold", "maintain", "argue", "claim",
        "admit", "assume", "fear", "suspect", "feel", "find", "see", "show", "prove",
        "suggest", "seem", "appear", "mean", "follow", "happen", "learn", "observe",
        "remark", "conclude", "grant", "allow", "concede", "confess", "deny", "doubt",
        "imagine", "conceive", "consider", "judge", "reckon", "guess", "expect", "infer",
        "presume", "recognize", "recognise", "realize", "realise", "remember", "forget",
        "notice", "perceive", "understand", "teach", "tell", "write", "read", "hear",
        "state", "assert", "declare", "affirm", "contend", "insist", "note", "add",
        "answer", "reply", "object", "urge", "apprehend", "trust", "agree", "indicate",
        "imply", "reveal", "demonstrate", "establish", "acknowledge", "explain", "warn",
        "remind", "assure", "inform", "persuade", "convince", "predict", "foresee",
        "make", "ensure", "result", "turn", "chance", "occur", "contemplate", "fancy",
    }
)  # fmt: skip


def reported_claim(tok) -> bool:
    """The modal ``tok`` stands in a "that" clause a verb of finding or
    thinking reports ("These results suggest that time outdoors may help"):
    the clause is a claim, not a purpose, so its "may" softens it."""
    if tok is None:
        return False
    head = tok.head
    if head.dep_ != "ccomp" or not any(c.lower_ == "that" for c in head.children):
        return False
    return head.head.pos_ == "VERB" and _in_forms(head.head, _PROPOSITION_VERBS - _WISH_VERBS)


#: "sort of dull", "kind of liked it": Quirk et al. (1985, 8.111) call them
#: compromisers, Biber et al. (1999, 7.14) hedges of conversation.
_SORT_KIND = re.compile(r"(?<![\w'\u2019-])(sort|kind)\s+of(?![\w'\u2019-])", re.IGNORECASE)
#: "a kind of", "what sort of", "the same kind of": the noun, a type of thing.
_BEFORE_NOUN_SORT = frozenset({"DET", "ADJ", "NUM", "ADP"})
_TYPE_WORDS = frozenset(
    {"what", "which", "whatever", "whichever", "some", "any", "this", "that", "his", "her",
     "their", "our", "my", "your", "its", "own", "of", "one", "every", "each", "no",
     "either", "neither"}
)  # fmt: skip


_NOT_SURE = re.compile(
    r"\b(?:i|we)\s*(?:am|are|['\u2019]m|['\u2019]re)\s+(not\s+(?:so\s+|entirely\s+|really\s+|"
    r"quite\s+)?(?:sure|certain))\b(?!\s+(?:of|about|how|why|what|where|when|who)\b)(?=\s+\w)",
    re.IGNORECASE,
)


def not_sure_spans(text: str) -> list[tuple[int, int]]:
    """ "I'm not sure that is true": the writer's own doubt about a claim
    (Hyland 2005, epistemic hedges). Not "I'm not sure how to begin"."""
    return [m.span(1) for m in _NOT_SURE.finditer(text)]


def compromiser_spans(text: str, toks) -> list[tuple[int, int]]:
    """Adverbial "sort of" / "kind of"; not the noun, nor "It was kind of him"."""
    out = []
    for m in _SORT_KIND.finditer(text):
        a, b = m.span()
        if re.search(r"(?:^|[.!?;:(\n])\s*$", text[max(0, a - 3) : a]):
            continue
        prev = (_before(text, a, 1) or [""])[0]
        nxt = (_after(text, b, 1) or [""])[0]
        if prev in _TYPE_WORDS or not nxt:
            continue
        if m.group(1).lower() == "kind" and nxt in {"him", "her", "you", "them", "me", "us"}:
            continue  # "It was kind of him to wait"
        tok = toks.get(a) if toks is not None else None
        if tok is None or tok.i == 0:
            if prev in {"is", "was", "are", "were", "am", "be", "i", "we", "it", "just"}:
                out.append((a, b))
            continue
        before = tok.doc[tok.i - 1]
        if before.pos_ in _BEFORE_NOUN_SORT:
            continue
        after = tok.doc[tok.i + 2] if tok.i + 2 < len(tok.doc) else None
        if before.pos_ in {"NOUN", "PROPN"} and (
            after is None or after.pos_ not in {"VERB", "AUX", "ADJ", "ADV"}
        ):
            continue
        out.append((a, b))
    return out


def _wish_or_bare_be(gov) -> bool:
    """The word a "that ... may" clause hangs from asks for something ("pray
    that"), or is a bare "be" with no adjective or noun to report ("We are all
    to cry ..., that the name may be"), so the clause gives a purpose."""
    lemma = gov.lemma_.lower() or gov.lower_
    if lemma in _WISH_VERBS or gov.lower_ in _WISH_VERBS:
        return True
    if gov.lower_ in {"be", "is", "are", "was", "were", "am"} or lemma == "be":
        return not any(c.dep_ in {"acomp", "attr"} for c in gov.children)
    if gov.pos_ == "VERB" and gov.tag_ != "VBN":
        # "may He stir us ... that the name of saint may be": a that-clause
        # after a verb that does not report a thought or a statement.
        return not _in_forms(gov, _PROPOSITION_VERBS)
    return False


_ENDINGS = (
    ("", ""), ("s", ""), ("es", ""), ("ed", ""), ("d", ""), ("ing", ""), ("ing", "e"),
    ("ied", "y"), ("ies", "y"),
)  # fmt: skip
_IRREGULAR_PAST = frozenset(
    {
        "thought", "said", "held", "knew", "known", "saw", "seen", "felt", "found", "meant",
        "taught", "told", "understood", "wrote", "written", "heard", "made",
    }
)  # fmt: skip


def _in_forms(tok, lemmas: frozenset) -> bool:
    """``tok`` is a form of one of ``lemmas`` (the shared spaCy pipeline has
    no lemmatizer, so endings are stripped)."""
    w = tok.lower_
    if (tok.lemma_ or "").lower() in lemmas:
        return True
    for end, add in _ENDINGS:
        if w.endswith(end) and w[: len(w) - len(end)] + add in lemmas:
            return True
    return w in _IRREGULAR_PAST


def _frequency_correlative(text: str, a: int, b: int) -> bool:
    sent = _sentence_around(text, a, b)
    found = list(_CORRELATIVE_PARTNER.finditer(sent))
    return len(found) >= 2


def _suggest_not_hedge(text: str, b: int, tok, nxt: str) -> bool:
    """Hyland's "suggest" puts forward a proposition tentatively ("the
    examples suggest that ..."). With a noun object it means "propose" or
    "call to mind" ("suggest to them leagues", "It suggests a radiance"), and
    a "should" clause after it is a proposal ("suggested that he should not
    steal")."""
    if nxt in {"themselves", "itself"}:
        return True  # "things will suggest themselves": occur to the mind
    if tok is None:
        return nxt != "that"
    clauses = [c for c in tok.children if c.dep_ == "ccomp"]
    if not clauses:
        return True
    return any(
        c2.dep_ == "aux" and c2.lower_ in {"should", "shall"} for c in clauses for c2 in c.children
    )


# ── Goals before "must" (used by the eighth round) ───────────────────────────

#: Goals and preconditions: "in order to die you must first have lived",
#: "If the teachers ... are to be cognisant ..., everything must be free".
_GOAL_BEFORE = re.compile(
    r"\b(?:in\s+order\s+to|so\s+as\s+to)\b"
    r"|\bif\s+(?:[\w'’]+\s+){1,6}(?:is|are|was|were|be|am)\s+to\s+\w+"
    # Fifth round (decision 3): an if-clause of wanting or of "would" names a
    # goal, so the "must" after it states what the goal requires (Coates
    # 1983, root "must"): "If the change-worshipper wishes to estimate his own
    # progress, he must be loyal", "if it would be pleasant, Thy grace must
    # be there", "as you would not have your counsels ineffectual, there must
    # be government".
    r"|\bif\s+(?:[\w'’-]+\s+){1,6}(?:wish|wishes|wished|want|wants|wanted|desire|desires|"
    r"desired|intend|intends|intended|mean|means|hope|hopes)\s+to\b"
    r"|\bif\s+(?:[\w'’]+\s+){1,4}would\s+(?:be|have)\b"
    r"|\bas\s+(?:[\w'’]+\s+){1,3}would\s+not\s+have\b"
)


# ── Fifth round (decisions of 2026-12-08) ────────────────────────────────────
# The answer key's seven label decisions (validation/habit_accuracy/
# labelling_brief.md) made rules; numbers below refer to those decisions.

#: Number words an approximator can loosen ("some fifty years"). "one" is left
#: out: "some one" is the old spelling of "someone".
_APPROX_NUMBERS = frozenset(
    {
        "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
        "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
        "eighty", "ninety", "hundred", "hundreds", "thousand", "thousands", "dozen",
        "dozens", "score", "million", "millions",
    }
)  # fmt: skip
_SOME_NUMBER = re.compile(r"(?<![\w'’])some(?=\s+(?:\d|([A-Za-z]+)\b))", re.IGNORECASE)


def approximator_spans(text: str) -> list[tuple[int, int]]:
    """Decision 1. Hyland (2005) lists approximators of quantity as hedges:
    a word that loosens a number ("some fifty years") withholds commitment
    to the exact figure. "about", "around", "almost", "nearly", "roughly"
    and "approximately" are already on the FEATURE_SET=2 list; "some" before
    a number is added here."""
    out = []
    for m in _SOME_NUMBER.finditer(text):
        word = m.group(1)
        if word is None or word.lower() in _APPROX_NUMBERS:
            out.append(m.span())
    return out


#: Determiners and nouns that name someone other than the writer after
#: "seem to" or "appear to" ("although it appear to a man right and good").
_EXPERIENCER_OPENERS = frozenset(
    {"a", "an", "the", "any", "every", "some", "many", "most", "all", "men", "others", "one"}
)
_APPEAR_SEEM = frozenset(
    {"appear", "appears", "appeared", "seem", "seems", "seemed", "it appears", "it seems"}
)
#: "the hour when it appears": "appear" in a time clause means "come into
#: view" or "be published", not "seem".
_TEND = frozenset({"tend", "tends", "tended", "tending"})
#: "Nothing could be more truly thought out": a negated comparison states the
#: highest degree, so "could" there is emphatic, not tentative.
_COULD_EMPHATIC_AFTER = re.compile(r"\s+be\s+(?:\w+\s+)?(?:more|less|better|worse|\w+er)\b", re.I)
_NEGATIVE_SUBJECT = re.compile(r"\b(?:nothing|nobody|none|no\s+one|no|never)\b")
#: "A chemist may tell his secrets to a carpenter, and he shall be never the
#: wiser": the "may" grants a case that the rest of the sentence makes no
#: difference (Quirk et al. 1985, 15.40, concessive conditions).
_AND_NONE_THE = re.compile(
    r"^[^.;:!?]{0,120}?,\s*(?:and|but)\s+(?:[\w'’]+\s+){0,3}(?:never|none)\s+the\s+"
    r"(?:wiser|better|worse|less|more)\b",
    re.IGNORECASE,
)
#: "I might easily, if the time allowed, multiply": what the writer could do,
#: not how sure the writer is (Coates 1983, root possibility).
_ABILITY_ADVERBS = frozenset({"easily", "readily"})
#: "May God in his mercy grant that ...": an optative "may" opening the
#: sentence, or a verb of praying before "that", makes the sentence a prayer.
_OPTATIVE_OPEN = re.compile(r"^\W*(?:and\s+|o\s+)?may\s+(?:[A-Z]\w*|he|she|it|they|we|you|thy)\b")
#: "grant" not after "I" or "we": "I grant, then, that ... may" concedes a
#: claim the writer then softens, it does not pray.
_PRAYER_THAT = re.compile(
    r"\b(?:pray|prays|prayed|beseech|entreat|entreats|wish|wishes|(?<!\bi\s)(?<!\bwe\s)grants?)\s*"
    r"(?:,[^,;.]{1,40},\s*)?that\b",
    re.IGNORECASE,
)
#: "might easily, if the time allowed": the writer's own unrealised ability.
_TIME_ALLOWED = re.compile(
    r"^\W*(?:\w+\W+){0,2}if\s+(?:the\s+)?(?:time|space|occasion|leisure)\s+"
    r"(?:allowed|permitted|served)\b",
    re.IGNORECASE,
)
#: "the hour when it appears": a time clause with a pronoun subject.
_TIME_CLAUSE = re.compile(
    r"\b(?:when|whenever|until|till|before|after|once)\s+(?:it|he|she|they|this|that)\s*$",
    re.IGNORECASE,
)
_DO_OR_PREP = frozenset(
    {"do", "does", "did", "doth", "done", "doing", "of", "for", "with", "into", "upon", "to"}
)


def _hedge_fifth_round(text: str, a: int, b: int, w: str, tok, after: list[str]) -> bool:
    """Senses of hedge words that the 2026-12-08 decisions (and the
    remaining answer-key misses) put outside softening."""
    nxt = after[0] if after else ""
    prev = _before(text, a, 1)
    prev = prev[0] if prev else ""
    if w in _TEND and nxt == "to":
        # Hyland's "tend to" softens a following verb ("students tend to
        # agree"); with a noun after "to" it means "lead to" ("such as tended
        # to a wise conduct").
        if tok is not None and tok.i + 2 < len(tok.doc):
            nt = tok.doc[tok.i + 2]
            return nt.pos_ not in {"VERB", "AUX", "ADV"}
        return len(after) >= 2 and after[1] in {"a", "an", "the", "his", "her", "their", "its"}
    if w in _APPEAR_SEEM:
        if len(after) >= 2 and nxt == "to" and after[1] in _EXPERIENCER_OPENERS:
            # "although it appear to a man right and good": how it looks to
            # someone else, not the writer's softening (Hyland counts the
            # writer's own tentativeness).
            return not (after[1] == "the" and len(after) >= 3 and after[2] in {"writer", "author"})
        if w in {"appears", "appear", "it appears"}:
            lead = text[max(0, a - 40) : a] + ("it" if w == "it appears" else "")
            if _TIME_CLAUSE.search(lead.rstrip() if w != "it appears" else lead):
                return True  # "the hour when it appears": is published, comes into view
    if w in {"may", "might"}:
        if after[:3] == ["just", "as", "well"]:
            return True  # "might just as well do things slowly": equally well
        if nxt in _ABILITY_ADVERBS and (
            prev in {"i", "we"} or _TIME_ALLOWED.match(text[b : b + 80])
        ):
            return True  # "I might easily, if the time allowed, multiply": could easily
        if _AND_NONE_THE.match(text[b : b + 200]):
            return True  # "may tell his secrets ..., and he shall be never the wiser"
        sent_before = text[_sentence_start_offset(text, a) : a]
        if _OPTATIVE_OPEN.match(sent_before) or _PRAYER_THAT.search(sent_before):
            # Decision 7: a wishing "may" in a prayer ("May God grant that
            # you may have means which may have a new effect") does not soften.
            return True
    if w == "could":
        if nxt in _ABILITY_ADVERBS and prev in {"i", "we"}:
            return True
        if _COULD_EMPHATIC_AFTER.match(text[b : b + 40]) and _NEGATIVE_SUBJECT.search(
            _clause_before(text, a)
        ):
            return True  # "Nothing could be more truly thought out": emphatic
    if w == "somewhat" and prev in _DO_OR_PREP and tok is not None and tok.i + 1 < len(tok.doc):
        # "the power to do somewhat unique": archaic pronoun "something"
        # with an adjective after it; the downtoner would grade a word
        # ("do somewhat better"), which a plain adjective after "do" is not.
        return tok.doc[tok.i + 1].tag_ == "JJ"
    return False


def _narrative_or_own(tok) -> bool:
    """Decision 2. A frequency word whose verb is joined to a past-tense verb
    ("he began to greet me, come sometimes into my lecture room") reports
    what happened in a story; one whose clause has the writer as subject
    ("I find myself often almost overcome") reports the writer's own life.
    Neither limits a general claim, which is where Hyland (2005) counts a
    frequency word as a hedge."""
    head = tok.head
    for _ in range(4):
        subj = [c for c in head.children if c.dep_ in {"nsubj", "nsubjpass"}]
        if subj and subj[0].lower_ in {"myself", "ourselves"}:
            return True
        if head.tag_ == "VBD" and head.i != tok.head.i:
            return True
        if head.dep_ not in {"conj", "xcomp"} or head.head.i == head.i:
            return False
        head = head.head
    return False


# ── Sixth round (modern writers) ─────────────────────────────────────────────
# Misses the answer key found on modern student and essay writing
# (items_fs3_fresh3): modals of ability, hypotheses and reported argument,
# frequency words in instructions and in progressive reports, concessive
# "may seem", "may or may not" and "doubt" of other people. (Its booster
# rules were replaced by the eighth round's whitelist.)

#: "could" saying what someone said or argued in a hypothetical argument:
#: "if Sola Fide is true, then one could say": the consequence of a
#: condition someone else proposes (Coates 1983, hypothetical "could").
_IF_THEN_BEFORE = re.compile(r"\bif\b[^.;:!?]*,\s*then\s+(?:[\w'’]+\s+){0,2}$", re.IGNORECASE)
#: "how things could be easier": "could" inside a wh-clause of manner or
#: degree names a hypothetical possibility, not a softened claim.
_HOW_CLAUSE = re.compile(r"\bhow\s+(?:[\w'’-]+\s+){1,4}$", re.IGNORECASE)
#: Instruction frames: "you should aim for", "you need to", "make sure".
_INSTRUCTION = re.compile(
    r"\b(?:you|ye)\s+(?:should|must|need\s+to|ought\s+to|have\s+to|will\s+want\s+to)\b",
    re.IGNORECASE,
)
_FREQUENCY_6 = frozenset(
    {"sometimes", "often", "frequently", "usually", "generally", "typically", "normally"}
)
#: Concessive "while"/"although" before "may seem" or "might appear":
#: "while they may seem a hazard, they are anything but" (decision 7).
_CONCESSIVE_MAY = re.compile(
    r"\b(?:while|whilst|although|though|even\s+if)\s+(?:[\w'’]+\s+){1,4}(?:may|might)\s+$",
    re.IGNORECASE,
)
_SUBORDINATORS = re.compile(
    r"\b(?:that|which|who|whom|whose|because|if|when|whenever|unless|since|although|though|"
    r"while|where)\b"
)


def _hedge_sixth_round(text: str, a: int, b: int, w: str, tok, after: list[str]) -> bool:
    before = text[max(0, a - 200) : a]
    sent_before = text[_sentence_start_offset(text, a) : a]
    if w in {"may", "might"} and after[:3] == ["or", w, "not"]:
        # "may or may not": one expression of uncertainty, counted once, on
        # its second modal (Hyland 2005 counts the hedge, not its words).
        return True
    if w in {"seem", "seems", "appear", "appears"} and _CONCESSIVE_MAY.search(before):
        return True  # "while they may seem a hazard, they are anything but"
    if w == "could":
        if _IF_THEN_BEFORE.search(sent_before):
            return True  # "if Sola Fide is true, then one could say": hypothetical
        if _HOW_CLAUSE.search(_clause_before(text, a) + " "):
            return True  # "suggesting how things could be easier"
        if tok is not None:
            root = tok.sent.root
            subj = [c.lower_ for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
            if root.tag_ == "VBD" and root.i < tok.i and subj and subj[0] in {"i", "we"}:
                # "I decided that I would search for documentation that could
                # help": the past of "can" in the writer's own story.
                return True
    if w == "doubt" and tok is not None and tok.pos_ == "VERB":
        # Hyland counts the writer's doubt ("I may well doubt"), not what
        # other people doubt ("media that doubt his ability").
        subj = [c for c in tok.children if c.dep_ == "nsubj"]
        if subj and subj[0].lower_ not in {"i", "we", "one"}:
            return True
    if w in _FREQUENCY_6:
        lead = text[_clause_start(text, a) : a]
        opening = re.match(r"^\W*(?:(?:and|but|so|then)\W+)?$", lead, re.IGNORECASE)
        if _INSTRUCTION.search(lead) or (
            opening and _INSTRUCTION.match(re.sub(r"^\s*,?\s*", "", text[b : b + 40]))
        ):
            # Decision 2: "Typically, you should aim for about 30 minutes",
            # "you should usually rest": inside an instruction a frequency
            # word is advice, not a claim.
            return True
        if re.match(r"\s+being\s+\w+(?:ed|en)\b", text[b : b + 40]):
            return True  # "are frequently being disciplined": events reported as they happen
        prev = _before(text, a, 1)
        if prev and prev[0] in {"and", "but", "or"}:
            clause = _CLAUSE_BREAK.split(re.sub(r"\([^()]*\)", " ", sent_before))[-1].lower()
            if re.match(
                r"^\s*(?:(?:and|but|so|yet)\s+)?(?:i|we)\s+\w+", clause
            ) and not _SUBORDINATORS.search(clause):
                return True  # "but I say things less directly and often in the background"
    return False


# ── Goals after "must" (used by the eighth round) ────────────────────────────

#: A goal named after the "must": "the former must be familiar with systems if
#: they are to assist the latter", "a data journalist must be conscious of it
#: if they want to portray the truth". The necessity is relative to the goal,
#: root "must" (Coates 1983, 3.1; decision 3).
_GOAL_AFTER = re.compile(
    r"^[^.;:!?]*?\b(?:"
    r"if\s+(?:[\w'’-]+\s+){1,5}(?:is|are|was|were|am|be)\s+to\s+\w+"
    r"|if\s+(?:[\w'’-]+\s+){1,5}(?:want|wants|wanted|wish|wishes|wished|hope|hopes|"
    r"intend|intends|mean|means|desire|desires)\s+to\b"
    r"|in\s+order\s+to\b|so\s+as\s+to\b)",
    re.IGNORECASE,
)


def must_goal_after(text: str, b: int) -> bool:
    """A goal clause follows the "must" in its sentence (root "must")."""
    return bool(_GOAL_AFTER.match(text[b : b + 240]))


# ── Eighth round: boosters by whitelist ─────────────────────────────────────
# Six rounds of removing, one by one, the senses each new sample showed did
# not converge: every unread sample brought another use of a listed word
# that does not assert the writer's certainty ("decide clearly", "must also
# be", "almost certainly"). So from this round a confidence word counts only
# in a form that cannot be read any other way, and every other use is left
# out. Fewer places are counted; the ones counted should be right.
#
# The forms (``booster_spans``, called by ``tier3.assertion_spans``):
#  1. A stance adverb used as a sentence adverbial (Hyland 2005, boosters;
#     Biber et al. 1999, 10.2, stance adverbials; Quirk et al. 1985,
#     8.123-8.127, disjuncts):
#       * first in its sentence (or after a semicolon or colon, or one
#         leading "and", "but", "so"...), followed by a comma or by the
#         subject: "Clearly, the plan failed", "Certainly the author knew";
#       * right after a finite copula or auxiliary that has its subject
#         before it: "This is clearly wrong", "He was certainly aware", "It
#         will undoubtedly fail";
#       * between the subject and a finite copula or auxiliary: "He
#         certainly was", "This, of course, is wrong".
#     "clearly", "plainly" and "manifestly" can also say how something is
#     done, so they do not count before a verb ("can clearly demarcate",
#     "is clearly stated"), and no adverb counts before a verb of knowing
#     ("we can certainly know": how surely someone knows, decision 6).
#     Before a lexical verb with no auxiliary ("he clearly decided") no
#     adverb counts: there it may modify the verb. "evidently" counts only
#     first in its sentence (elsewhere it may say how something looked,
#     decision 6). "no doubt" and "without doubt" are adverbials wherever
#     they stand ("He is no doubt right"), except as the object of a verb or
#     preposition ("I have no doubt", "beyond no doubt").
#  2. "it is clear / obvious / evident / certain / undeniable that" with a
#     clause after it; "there is no doubt that"; "I am sure / certain that".
#  3. Epistemic "must" (Coates 1983, ch. 3): "must have" + past participle;
#     "must be" + -ing; "must be" + a noun phrase or adjective only with the
#     subject it, this, that, there, these, those, he, she or they and no
#     "to" after the complement. No other "must": not "must" + any other
#     verb, "must also be", "must be exactly", "must be our duty".
#  4. Of the rest of the old list only the words whose labelled places
#     (answer key, every items file) were at least 95% right are kept, and
#     only in the positions of form 1: "plainly" (7 of 7), "unquestionably"
#     (5 of 5), "manifestly" (1 of 1), "undeniably" (1 of 1). Dropped:
#     "necessarily" (15 of 25), "inevitably" (1 of 8), "absolutely" (0 of
#     7), "there is no question" (1 of 2), and the words with no labelled
#     history ("demonstrably", "conclusively", "decisively", "unmistakably",
#     "indisputably", "incontrovertibly").
# Never counted: a question, an if-clause, a negated or lowered form ("not
# necessarily", "almost certainly", "so clearly"), a one-word reply in
# dialogue ("Certainly.", "Most certainly."), and a phrase quoted to be named.

#: Forms 1 and 4.
_STANCE_ADVERBS = frozenset(
    {"clearly", "obviously", "certainly", "surely", "undoubtedly", "definitely", "evidently",
     "indeed", "of course", "no doubt", "without doubt", "without a doubt",
     "plainly", "unquestionably", "manifestly", "undeniably", "indisputably"}
)  # fmt: skip
#: Adverbials that stand anywhere in the clause (form 1, last point).
_DOUBT_PHRASES = frozenset({"no doubt", "without doubt", "without a doubt"})
#: Adverbs that can also say how an action is done (Quirk et al. 1985,
#: 8.88-8.92, manner adjuncts): never before a verb.
_MANNER_ALSO = frozenset({"clearly", "plainly", "manifestly"})
_ADVERB_RE = re.compile(
    r"(?<![\w'’-])(?:"
    + "|".join(w.replace(" ", r"\s+") for w in sorted(_STANCE_ADVERBS, key=len, reverse=True))
    + r")(?![\w'’-])",
    re.IGNORECASE,
)
#: Words right before the adverb that negate, lower or grade it: "not
#: clearly", "almost certainly", "so clearly", "sometimes clearly present".
_LOWERING = frozenset(
    {"not", "never", "nor", "neither", "without", "cannot", "almost", "nearly", "virtually",
     "practically", "probably", "perhaps", "maybe", "possibly", "hardly", "scarcely", "so",
     "very", "too", "how", "as", "more", "less", "least", "quite", "pretty", "fairly",
     "rather", "sometimes", "often", "usually", "always", "seldom", "rarely", "occasionally",
     "frequently", "generally"}
)  # fmt: skip
#: Words a one-word reply may carry besides the adverb: "Most certainly.",
#: "Oh, yes, indeed."
_REPLY_WORDS = frozenset(
    {"yes", "no", "oh", "ah", "well", "why", "sir", "madam", "ma'am", "most", "very", "quite",
     "and", "but", "not", "so"}
)  # fmt: skip
#: Leading words a sentence adverbial may follow: "But surely the ...".
_LEADING = frozenset(
    {"and", "but", "yet", "so", "or", "now", "then", "thus", "hence", "still", "however"}
)
#: Finite auxiliaries and copulas, for text without a parse.
_FINITE_AUX = frozenset(
    {"is", "are", "was", "were", "am", "has", "have", "had", "will", "would", "can", "could",
     "may", "might", "shall", "should", "does", "do", "did"}
)  # fmt: skip
#: Modals of obligation: "he must certainly arrange" strengthens a duty, not
#: a claim (fifth-sample labels).
_OBLIGATION = frozenset({"must", "ought", "need", "needs"})
_FINITE_TAGS = frozenset({"VBZ", "VBP", "VBD", "MD"})
_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass", "expl", "csubj"})
#: Words that open a subject, for text without a parse.
_SUBJECT_OPENERS = frozenset(
    {"the", "this", "that", "these", "those", "it", "he", "she", "they", "we", "i", "you",
     "there", "a", "an", "his", "her", "their", "our", "my", "its", "such", "some", "all",
     "each", "every", "one", "many", "both"}
)  # fmt: skip
#: Verbs of knowing: "we can certainly know" says how surely someone knows.
_KNOW_VERBS = frozenset(
    {"know", "knows", "knew", "known", "tell", "say", "determine", "foresee", "predict",
     "judge", "see", "seen", "understand", "understood"}
)  # fmt: skip
#: Words before "no doubt" that make it a noun phrase, not an adverbial:
#: "I have no doubt", "there was no doubt about it", "beyond no doubt".
_DOUBT_OBJECT = frozenset(
    {"have", "has", "had", "having", "there", "of", "with", "in", "beyond", "without", "little",
     "any", "some", "a", "the", "leave", "leaves", "left", "feel", "felt"}
)  # fmt: skip
#: Form 2.
_IT_IS_THAT = re.compile(
    r"(?<![\w'’])it\s+((?:is|was|['’]s)\s+(?:(?:also|now|thus|therefore|then|quite|perfectly|"
    r"abundantly|entirely|equally)\s+)?(clear|obvious|evident|certain|undeniable))\s+that\b",
    re.IGNORECASE,
)
_NO_DOUBT_THAT = re.compile(
    r"(?<![\w'’])there\s+(?:is|was|can\s+be|could\s+be)\s+(no\s+doubt)\s+(?:but\s+)?that\b",
    re.IGNORECASE,
)
_SURE_THAT = re.compile(
    r"(?<![\w'’])(?:i\s+am|i['’]?m|we\s+are|we['’]re)\s+(?:(?:quite|very|absolutely)\s+)?"
    r"(sure|certain|confident|convinced|positive)\s+"
    r"(?:that\b|(?=(?:i|you|he|she|it|we|they|the|my|our|your|his|her|their|this|these|"
    r"those|there|everyone|everybody|nobody|people)\b))",
    re.IGNORECASE,
)
_MUST_RE = re.compile(r"(?<![\w'’])must(?![\w'’])", re.IGNORECASE)
#: Form 3: subjects with which "must be" + complement is a conclusion.
_MUST_BE_SUBJECTS = frozenset(
    {"it", "this", "that", "there", "these", "those", "he", "she", "they"}
)
#: Words that may stand between "must" and "have" in a conclusion: "must
#: surely have been".
_MUST_HAVE_GAP = frozenset({"surely", "certainly", "indeed", "then", "therefore", "thus"})
_HAVE_PARTICIPLE = re.compile(
    r"\s+(?:(?:" + "|".join(sorted(_MUST_HAVE_GAP)) + r")\s+)?have\s+(?:\w+ly\s+)?([A-Za-z]+)",
    re.IGNORECASE,
)
#: Speakers and addressees: "we must be going" is a plan, not a conclusion.
_PERSONS = frozenset({"i", "we", "you", "ye", "thou"})
#: What someone is required to be: "he must be able", "she must be careful"
#: (Coates 1983, 3.1, root "must" with a person as subject).
_MUST_REQUIRED = frozenset(
    {"able", "ready", "willing", "prepared", "careful", "honest", "faithful", "patient",
     "humble", "diligent", "watchful", "aware", "mindful", "responsible", "free", "sure",
     "present"}
)  # fmt: skip
#: Nouns that make "it must be our first duty" a duty, not a conclusion.
_DUTY_NOUNS = re.compile(
    r"^\s*(?:[\w'’]+\s+){0,3}(?:duty|duties|obligation|task|job|responsibility|aim|goal|"
    r"purpose|priority|business|rule|requirement)\b",
    re.IGNORECASE,
)


def booster_spans(text: str, toks) -> list[tuple[int, int]]:
    """Confident-statement places under FEATURE_SET=3: only the forms listed
    above. ``toks`` is the ``{offset: spaCy token}`` map, or None without a
    parse (each form then uses a plain word pattern)."""
    out = []
    for m in _ADVERB_RE.finditer(text):
        if adverb_asserts(text, *m.span(), toks):
            out.append(m.span())
    for m in _IT_IS_THAT.finditer(text):
        a, b = m.span(1)
        if m.group(2).lower() in {"certain", "obvious", "undeniable"}:
            a = m.start()  # the list's own phrases: "it is certain", "is clear"
        if _asserted(text, a, b):
            out.append((a, b))
    for pattern in (_NO_DOUBT_THAT, _SURE_THAT):
        for m in pattern.finditer(text):
            if _asserted(text, *m.span(1)):
                out.append(m.span(1))
    for m in _MUST_RE.finditer(text):
        a, b = m.span()
        perfect = bool(_HAVE_PARTICIPLE.match(text[b:]))
        if _must_concludes(text, a, b, toks) and _asserted(text, a, b, perfect):
            out.append((a, b))
    return sorted(set(out))


def adverb_asserts(text: str, a: int, b: int, toks) -> bool:
    """The stance adverb at ``text[a:b]`` says how sure the writer is (form 1)."""
    return _adverb_counts(text, a, b, toks) and _asserted(text, a, b)


def _asserted(text: str, a: int, b: int, perfect: bool = False) -> bool:
    """Not named in quotation marks, not in a question, an if-clause or a
    one-word reply. ``perfect``: "must have" + participle, which concludes
    even inside a condition ("if we think of life as He must have thought")."""
    if _mentioned(text, a, b) or _question_after(text, b):
        return False
    if not perfect and re.search(r"\b(?:if|unless|whether)\b", _clause_before(text, a)):
        return False  # "if he must go": a hypothetical asserts nothing
    return not _one_word_reply(text, a, b)


def _one_word_reply(text: str, a: int, b: int) -> bool:
    """ "Certainly.", "Most certainly.", "“Definitely,” he said": a reply in
    dialogue agrees with a speaker; it asserts no proposition of the
    writer's. The sentence, or the quotation around the adverb, holds no
    word but the adverb and reply words."""
    start = _sentence_start_offset(text, a)
    ends = [i for i in (text.find(c, b) for c in ".!?\n") if i >= 0]
    end = min(ends) if ends else len(text)
    opened = text.rfind("“", start, a)
    closed = text.find("”", b, end + 2)
    if opened >= 0 and closed >= 0 and "”" not in text[opened:a]:
        start, end = opened, closed
    rest = _WORD_RE.findall(text[start:a] + " " + text[b:end])
    return all(w.lower() in _REPLY_WORDS for w in rest)


def _adverb_counts(text: str, a: int, b: int, toks) -> bool:
    """Form 1: the adverb at ``text[a:b]`` comments on its whole clause."""
    w = " ".join(text[a:b].lower().split())
    prev = _before(text, a, 1)
    if prev and (prev[0] in _LOWERING or prev[0].endswith(("n't", "n’t"))):
        return False  # "not necessarily", "almost certainly", "so clearly"
    if prev and prev[0] == "most" and w in _MANNER_ALSO:
        return False  # "most clearly seen": degree; "most certainly" stays emphatic
    tok = toks.get(a) if toks is not None else None
    if _sentence_initial(text, a, tok):
        if text[b:].lstrip().startswith((",", ";", ":", chr(0x2014))):
            return True  # "Clearly, the plan failed."
        return _subject_follows(text, b, tok)
    if w == "evidently":
        return False  # decision 6: elsewhere it may say how something looked
    if text[:a].rstrip().endswith(",") and text[b:].lstrip().startswith(","):
        return True  # set off by commas: "Prayer, certainly, when ... is omnipotent"
    if _after_fronted_clause(text, a, b, tok):
        return True  # "And if he does not know, certainly the evolutionists do not"
    if w in _DOUBT_PHRASES:
        # "there was no doubt about it": only "there is no doubt that" (form 2)
        noun = prev and (prev[0] in _DOUBT_OBJECT or "there" in _before(text, a, 3))
        return not (w == "no doubt" and noun)
    if tok is None:
        return _after_aux_plain(text, a, b, w) or _before_aux_plain(text, a, b)
    return _after_aux(tok, w, b) or _before_aux(tok, b, w)


def _sentence_initial(text: str, a: int, tok) -> bool:
    """Nothing but punctuation and at most one leading "and", "but"... before
    ``a`` in its sentence or after its last semicolon or colon."""
    if tok is not None:
        start = max([t.i + 1 for t in tok.sent if t.i < tok.i and t.text in {";", ":"}] or [0])
        lead = [
            t.lower_
            for t in tok.sent
            if t.i >= start and t.i < tok.i and not (t.is_punct or t.is_space or t.like_num)
        ]
    else:
        start = max(
            _sentence_start_offset(text, a), text.rfind(";", 0, a) + 1, text.rfind(":", 0, a) + 1
        )
        lead = _WORD_RE.findall(text[start:a].lower())
    if lead[-1:] == ["most"]:
        lead = lead[:-1]  # "Most evidently, he was a wretched man"
    return len(lead) <= 1 and all(x in _LEADING for x in lead)


#: Openers of a fronted subordinate clause, after which a main clause starts.
_FRONTED = re.compile(
    r"^\W*(?:(?:and|but|yet|so)\s+)?(?:if|when|whenever|although|though|because|since|"
    r"while|unless|after|before|once)\b",
    re.IGNORECASE,
)


def _after_fronted_clause(text: str, a: int, b: int, tok) -> bool:
    """First in the main clause after a fronted subordinate clause, and then
    followed by a comma or the subject: "If X, then certainly Y", "And if he
    does not know, certainly the ordinary evolutionists do not"."""
    start = _sentence_start_offset(text, a)
    comma = text.rfind(",", start, a)
    if comma < 0 or not _FRONTED.match(text[start:comma]):
        return False
    lead = _WORD_RE.findall(text[comma:a].lower())
    if len(lead) > 1 or not all(x in _LEADING for x in lead):
        return False
    return text[b:].lstrip().startswith(",") or _subject_follows(text, b, tok)


def _token_after(tok, b: int):
    """The first token at or after offset ``b`` (past "of course")."""
    doc = tok.doc
    j = tok.i + 1
    while j < len(doc) and doc[j].idx < b:
        j += 1
    return doc[j] if j < len(doc) else None


def _subject_follows(text: str, b: int, tok) -> bool:
    """The subject of the clause starts right after the adverb: "Certainly
    the author knew"; not "Clearly demarcate the line"."""
    if tok is None:
        nxt = re.match(r"\s*([A-Za-z]+)", text[b:])
        return bool(nxt) and (
            nxt.group(1).lower() in _SUBJECT_OPENERS or nxt.group(1)[:1].isupper()
        )
    nt = _token_after(tok, b)
    if nt is None:
        return False
    # The parse may hang the adverb on the subject ("Undoubtedly the manner
    # of asserting ..."), so the subject's first word may be the adverb.
    return any(
        s.dep_ in _SUBJECT_DEPS and s.left_edge.i in {nt.i, tok.i} and nt.i <= s.i for s in nt.sent
    )


def _finite_aux(t) -> bool:
    return t.pos_ == "AUX" and t.tag_ in _FINITE_TAGS and t.lower_ not in _OBLIGATION


def _verb_follows_ok(w: str, nt) -> bool:
    """What follows the adverb leaves it a comment on the clause."""
    if nt is None:
        return True
    if w in _MANNER_ALSO and nt.pos_ in {"VERB", "AUX"}:
        return False  # "can clearly see", "is clearly stated": may say how
    return nt.lower_ not in _KNOW_VERBS  # "we can certainly know" (decision 6)


def _after_aux(tok, w: str, b: int) -> bool:
    """ "This is clearly wrong", "It will undoubtedly fail"."""
    doc = tok.doc
    i = tok.i - 1
    if i > 0 and doc[i].lower_ in {"most", "also"}:
        i -= 1  # "I should most certainly have", "is also clearly"
    if i < 0 or not _finite_aux(doc[i]):
        return False
    aux = doc[i]
    if not any(t.i < aux.i and t.dep_ in _SUBJECT_DEPS for t in aux.sent):
        return False  # "Is it clearly so": the subject follows, a question
    return _verb_follows_ok(w, _token_after(tok, b))


#: Finite copulas besides "be" (Quirk et al. 1985, 16.21): "This idea
#: certainly seems to be the case". Not after a manner adverb: "plainly
#: appear" says how something appears.
_COPULAS = frozenset(
    {"seem", "seems", "seemed", "appear", "appears", "appeared", "become", "becomes",
     "became", "remain", "remains", "remained"}
)  # fmt: skip
_DO_FORMS = frozenset({"do", "does", "did"})


def _copula_or_operator(t, w: str) -> bool:
    """A finite copula, or "do" standing for the verb phrase ("as I certainly
    did,"): both carry no manner for the adverb to describe."""
    if t.tag_ not in _FINITE_TAGS:
        return False
    if t.lower_ in _COPULAS or t.lower_ in _BE_WORDS:
        return w not in _MANNER_ALSO
    nxt = t.doc[t.i + 1] if t.i + 1 < len(t.doc) else None
    return t.lower_ in _DO_FORMS and (nxt is None or nxt.is_punct)


_BE_WORDS = frozenset({"is", "are", "was", "were", "am", "'s", "’s", "'re", "’re", "'m", "’m"})


#: "it certainly gave Luther a power": these two say how sure the writer is
#: even before a plain verb (Biber et al. 1999, 10.2); "clearly saw" may not.
_NEVER_MANNER = frozenset({"certainly", "undoubtedly"})


def _before_aux(tok, b: int, w: str) -> bool:
    """ "He certainly was", "This, of course, is wrong": between the subject
    and a finite copula or auxiliary."""
    doc = tok.doc
    nt = _token_after(tok, b)
    if nt is None or not (
        _finite_aux(nt)
        or _copula_or_operator(nt, w)
        or (w in _NEVER_MANNER and nt.tag_ in {"VBD", "VBZ", "VBP"} and nt.pos_ == "VERB")
    ):
        return False
    # Never first in the sentence here (that case is decided above), so a
    # word precedes it; set off by commas ("This, of course, is") it was
    # counted above too.
    prev = doc[tok.i - 1]
    return any(
        s.dep_ in _SUBJECT_DEPS
        and s.left_edge.i <= prev.i <= s.right_edge.i
        and s.head.i in {nt.i, nt.head.i}
        for s in prev.sent
    )


def _after_aux_plain(text: str, a: int, b: int, w: str) -> bool:
    prev = _before(text, a, 2)
    if len(prev) < 2 or prev[-1] not in _FINITE_AUX or prev[-2] not in _SUBJECT_OPENERS:
        return False
    nxt = _after(text, b, 1)
    if w in _MANNER_ALSO:
        return bool(nxt) and nxt[0] in {"a", "an", "the", "not", "true", "false", "wrong", "right"}
    return not (nxt and nxt[0] in _KNOW_VERBS)


def _before_aux_plain(text: str, a: int, b: int) -> bool:
    prev = _before(text, a, 1)
    nxt = _after(text, b, 1)
    return bool(prev and nxt) and prev[0] in _SUBJECT_OPENERS and nxt[0] in _FINITE_AUX


def _must_concludes(text: str, a: int, b: int, toks) -> bool:
    """Form 3: epistemic "must" (Coates 1983, ch. 3)."""
    after = _after(text, b, 4)
    if after and after[0] in _MUST_HAVE_GAP and after[1:2] == ["have"]:
        after = after[1:]
    if not after or after[0] not in {"have", "be"}:
        return False  # "must" + any other verb, "must also be"
    tok = toks.get(a) if toks is not None else None
    if after[0] == "have":
        m = _HAVE_PARTICIPLE.match(text[b:])
        if not m:
            return False
        ptok = toks.get(b + m.start(1)) if toks is not None else None
        if ptok is not None:
            return ptok.tag_ == "VBN"  # "must have been", "must have known"
        word = m.group(1).lower()
        return word.endswith(("ed", "en")) or word in {"had", "known", "done", "felt", "thought"}
    if len(after) < 2 or not re.match(r"\s+be\b", text[b:]):
        return False
    sent_before = text[_sentence_start_offset(text, a) : a]
    if (
        must_goal_after(text, b)
        or _GOAL_BEFORE.search(sent_before.lower())
        or _FOR_TO_GOAL.match(sent_before)
        or _PURPOSE_THAT.match(text[b : b + 240])
    ):
        # Decision 3: what a goal or purpose requires, not a conclusion: "for
        # the critique to function there must be a real", "there must be
        # choices so that individuals can select plans".
        return False
    if tok is None:
        return _must_be_plain(text, a, after)
    doc = tok.doc
    # "must be" and at least one word after it were found in the text above.
    comp = doc[min(tok.i + 2, len(doc) - 1)]
    subj = _subject_before(tok)
    if comp.tag_ == "VBG":
        return subj not in _PERSONS  # "she must be joking"; not "we must be going"
    if comp.tag_ == "VBN" or comp.pos_ in {"ADV", "ADP", "PART", "PUNCT", "VERB", "AUX", "SCONJ"}:
        return False  # "must be read", "must be exactly", "must be for all"
    if comp.lower_ in {"no", "none"} or comp.lower_ in _MUST_REQUIRED:
        return False  # "there must be no force", "he must be able"
    if subj not in _MUST_BE_SUBJECTS:
        return False  # "allegory must be unequivocal": a requirement
    rest = text[comp.idx : comp.idx + 80]
    if _DUTY_NOUNS.match(rest):
        return False  # "It must be our first duty"
    # "it must be possible to ...": a "to" after the complement names what is
    # required for a goal.
    return not re.match(r"(?:[\w'’-]+\s+){1,3}to\b", rest)


#: A fronted infinitival goal: "For 'verisimilitude' to function as a
#: critique, there must be ...".
_FOR_TO_GOAL = re.compile(r"^\W*for\s+(?:\S+\s+){1,5}to\s+[a-z]+", re.IGNORECASE)
#: A purpose clause after the "must": "so that individuals can select".
_PURPOSE_THAT = re.compile(r"^[^.;:!?]*?\b(?:so\s+that|in\s+order\s+that)\b", re.IGNORECASE)


def _subject_before(modal) -> str:
    """The lower-cased subject before ``modal`` ("" if none)."""
    subjects = [
        c for c in modal.head.children if c.dep_ in {"nsubj", "nsubjpass", "expl"} and c.i < modal.i
    ]
    return max(subjects, key=lambda c: c.i).lower_ if subjects else ""


def _must_be_plain(text: str, a: int, after: list[str]) -> bool:
    """Form 3 without a parse: the word before "must" is the subject."""
    prev = _before(text, a, 1)
    subj = prev[0] if prev else ""
    if after[1].endswith("ing"):
        return subj not in _PERSONS
    if subj not in _MUST_BE_SUBJECTS:
        return False
    comp = after[1]
    if comp in {"no", "none", "to"} or comp in _MUST_REQUIRED or comp.endswith(("ly", "ed")):
        return False
    return "to" not in after[2:4] and not _DUTY_NOUNS.match(" ".join(after[1:]))
