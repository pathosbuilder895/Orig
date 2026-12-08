"""features/stance_v3.py: third round of FEATURE_SET=3 stance rules.

Hedges and boosters (Hyland, *Metadiscourse*, 2005, ch. 3 and appendix) are
epistemic: a hedge withholds the writer's full commitment to a proposition, a
booster asserts it with certainty. Hyland asks that "every instance should be
studied in its sentential co-text", because most of the words on his lists
have other senses. ``original.features.tier3.hedge_spans`` and
``assertion_spans`` already drop many of those other senses; the two functions
here drop more, each one named after the sense it removes:

* ``hedge_rejected``: a hedge word used in a sense that is not epistemic.
* ``booster_rejected``: a booster word used in a sense that is not epistemic.

Both are called only under ``feature_flags.text_v3()`` (FEATURE_SET=3), from
tier3, so FEATURE_SET unset, 1 or 2 never reaches this module. Both take the
paper's clean text, the span and the ``{offset: spaCy token}`` map (``None``
without spaCy); without spaCy each rule either uses a plain word pattern or
leaves the place to tier3's existing decision.

The modal rules follow Coates (*The Semantics of the Modal Auxiliaries*,
1983): root (permission, ability, duty) "may" and "must" go with an agentive
subject and an action verb; epistemic ones with a stative verb, "be", or a
perfect.

The fourth round (sections marked "Fourth round") adds, from the answer
key's misses: root "must" of a goal, a precondition, a purpose or fate;
"necessarily" of an unavoidable event or with necessity as the topic;
negated, purposive and "for aught we know" boosters; frequency words in a
question or an instruction; antithetic "rather"; archaic "somewhat"; dynamic
"could" after a superlative; a modal sharing the sense of a concessive or
purposive one it is coordinated with; and phrases mentioned in quotation
marks rather than used.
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
    r"\b(?:least|most|best|worst|utmost|uttermost|\w+est)\s+(?:that|which)\s+(?:[\w'’]+\s+){0,2}$",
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
    if marks & {"that", "lest"} and (head.dep_ != "ccomp" or _wish_or_bare_be(head.head)):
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
    return False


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


# ── Boosters ─────────────────────────────────────────────────────────────────

#: Adverbs that say how something is done as easily as how sure the writer
#: is (tier3's ``_MANNER_CAPABLE`` plus "certainly" and "surely", which in
#: "see definitely and certainly" also describe the seeing).
_MANNER_ADVERBS = frozenset(
    {
        "clearly", "plainly", "definitely", "distinctly", "manifestly", "decisively",
        "conclusively", "certainly", "surely",
    }
)  # fmt: skip
#: Verbs of perceiving or grasping: "clearly" before them says how well.
_GRASP_VERBS = frozenset(
    {"comprehend", "discern", "grasp", "apprehend", "recognize", "recognise", "conceive",
     "show", "reveal", "indicate", "point", "prove", "diagnose", "proclaim", "hear", "see"}
)  # fmt: skip
#: Words before an adverb that make it a degree or manner word ("pretty
#: clearly", "most clearly").
_DEGREE_WORDS = frozenset({"pretty", "very", "so", "too", "more", "less", "quite", "how", "as"})
#: Subjects that make "is clear" mean "free of guilt or debt", not "is
#: evident": "he is clear".
_CLEAR_PERSONS = frozenset({"he", "she", "i", "you", "they", "we", "thou", "who", "ye"})
#: "must be able", "must be honest": what someone is required to be (Coates
#: 1983, root "must" with an agentive subject).
_MUST_DUTY_COMPLEMENTS = frozenset(
    {
        "able", "ready", "willing", "prepared", "careful", "honest", "faithful", "patient",
        "humble", "diligent", "watchful", "forthcoming", "present", "absolute", "sure", "free",
        "made", "kept", "done", "given", "obeyed", "allowed",
    }
)  # fmt: skip
#: A subject naming a requirement: "whose chief qualification must be".
_REQUIREMENT_NOUNS = frozenset(
    {
        "qualification", "requirement", "condition", "rule", "aim", "goal", "object",
        "task", "duty", "test", "standard", "criterion", "principle", "policy", "license",
        "licence", "notice", "sentence", "money", "payment",
    }
)  # fmt: skip


def booster_rejected(text: str, a: int, b: int, toks) -> bool:
    """True when the booster at ``text[a:b]`` does not assert the writer's
    certainty (Hyland 2005)."""
    w = text[a:b].lower()
    if _mentioned(text, a, b):
        return True
    if w in _ADVERB_BOOSTERS and _adverb_manner_fifth_round(text, a, b, w, toks):
        return True
    if _booster_sixth_round(text, a, b, w, toks):
        return True
    if _booster_seventh_round(text, a, b, w, toks):
        return True
    if w == "there is no question":
        # Hyland's "there is no question that" asserts; "there is no question
        # here about restricting" says the matter is not at issue.
        nxt = _after(text, b, 1)
        return not (nxt and nxt[0] in {"that", "but"}) and not re.match(r"\s*[.;:!,]", text[b:])
    if w in _ADVERB_BOOSTERS and _booster_not_asserted(text, a, b, w, toks):
        return True
    if w in {"is clear", "is evident"}:
        prev = _before(text, a, 1)
        return w == "is clear" and bool(prev) and prev[0] in _CLEAR_PERSONS
    if w == "must":
        return _must_duty(text, a, b, toks)
    if w not in _MANNER_ADVERBS:
        return False
    prev = _before(text, a, 1)
    if prev and prev[0] in _DEGREE_WORDS:
        return True  # "seen pretty clearly"
    tok = toks.get(a) if toks is not None else None
    if tok is None:
        return False
    return _manner_use(tok)


# ── Fourth round: boosters ───────────────────────────────────────────────────

#: The adverbs on the booster list (``constants.ASSERTION_WORDS``).
_ADVERB_BOOSTERS = frozenset(
    {
        "clearly", "obviously", "certainly", "undoubtedly", "undeniably", "necessarily",
        "inevitably", "definitely", "unquestionably", "evidently", "plainly", "manifestly",
        "demonstrably", "conclusively", "decisively", "unmistakably", "indisputably",
        "incontrovertibly",
    }
)  # fmt: skip
#: Negators that put a following booster inside their scope.
_NEGATORS = frozenset({"not", "n't", "never", "neither", "nor", "no", "cannot", "hardly"})
#: Verbs a "necessarily" can modify and still mark a logical conclusion
#: ("the faith necessarily follows", "necessarily depends on", "necessarily
#: connected with").
_LOGICAL_VERBS = frozenset(
    {
        "follow", "depend", "imply", "involve", "mean", "entail", "require", "include",
        "exclude", "contain", "presuppose", "rest", "belong", "connect", "relate",
        "attend", "accompany", "flow", "arise", "lead", "be", "become", "remain",
        "suppose", "assume", "infer", "exist", "hold", "obtain", "consist", "apply",
    }
)  # fmt: skip
_NECESSITY_TOPIC = re.compile(r"\b(?:necessity|necessities)\b")
#: "that they may truly acknowledge and clearly make proof": a purpose or
#: wish clause states what is wanted, not what the writer asserts.
_PURPOSE_CLAUSE = re.compile(
    r"\b(?:that|lest)\s+(?:[\w'’]+\s+){1,4}(?:may|might)\b(?:\s+[\w'’]+){0,4}\s+(?:and|or)\s*$"
    r"|\b(?:so|in\s+order)\s+that\b",
    re.IGNORECASE,
)


def _booster_not_asserted(text: str, a: int, b: int, w: str, toks) -> bool:
    """An adverb booster that does not assert the writer's certainty."""
    clause = _clause_before(text, a)
    words = _WORD_RE.findall(clause.lower())
    near = words[-4:]
    if near[-1:] == ["only"]:
        near = near[:-2]  # "It not only certainly taught me": additive, not negation
    if any(x in _NEGATORS or x.endswith("n't") for x in near):
        # "It is not certainly un-Christian", "Neither was that notion
        # necessarily disturbed": a negated booster withholds certainty, as
        # Hyland's "not necessarily" does. The elliptical denial "Not
        # certainly to X" opens its sentence and keeps the booster.
        if not (words == ["not"] and _clause_is_sentence_start(text, a, clause)):
            return True
    if _PURPOSE_CLAUSE.search(clause):
        return True  # "that they may truly acknowledge and clearly make proof"
    if w in {"certainly", "surely"}:
        if re.search(r"\bfor\s+(?:aught|all)\b", clause):
            return True  # "for aught we can certainly know": as far as we know
        prev = words[-1:] if words else []
        nxt = _after(text, b, 1)
        if prev and prev[0] in {"can", "could", "cannot"} and nxt and nxt[0] in _KNOWING:
            return True  # "we can certainly know": know with certainty
    if w == "necessarily":
        return _necessarily_not_inference(text, a, b, toks)
    return False


_KNOWING = frozenset({"know", "tell", "say", "determine", "foresee", "predict", "judge", "affirm"})


def _clause_is_sentence_start(text: str, a: int, clause: str) -> bool:
    start = _sentence_start_offset(text, a)
    return not text[start : a - len(clause)].strip()


def _necessarily_not_inference(text: str, a: int, b: int, toks) -> bool:
    """Hyland's "necessarily" marks a logical conclusion ("he is necessarily
    more wretched", "the faith necessarily follows"). Where necessity is
    itself the topic ("it is not the necessity ..., yet it will necessarily
    happen") or the word says an event happens unavoidably ("a man situated
    as I am necessarily meets it", "necessarily occasioned by"), it describes
    the world rather than the writer's confidence (Quirk et al. 1985, 8.127:
    the same adverb as process adjunct)."""
    sent = _sentence_around(text, a, b)
    rest = sent.replace("necessarily", " ", 1)
    if _NECESSITY_TOPIC.search(rest) or "necessarily" in rest:
        return True
    tok = toks.get(a) if toks is not None else None
    if tok is None:
        return False
    doc = tok.doc
    j = tok.i + 1
    while j < len(doc) and doc[j].lower_ in {"to", "be", "been"} and doc[j].pos_ != "VERB":
        if doc[j].lower_ in {"be", "been"}:
            nt = doc[j + 1] if j + 1 < len(doc) else None
            if nt is None or nt.tag_ != "VBN":
                return False  # "must necessarily be supreme": a conclusion
        j += 1
    if j >= len(doc):
        return False
    v = doc[j]
    if v.pos_ != "VERB" or v.tag_ in {"VBG"}:
        return False
    return not _in_forms(v, _LOGICAL_VERBS) and not any(
        v.lower_.startswith(x) for x in ("connect", "relat", "involv", "impl", "attend", "bound")
    )


def _manner_use(tok) -> bool:
    """``tok`` (a booster-capable adverb) describes how a verb's action is
    done. Stance adverbs come before the verb or are set off by commas;
    clause-final and after-the-verb position is the manner adjunct's
    (Quirk et al., *A Comprehensive Grammar*, 1985, 8.88 and 8.123)."""
    if tok.dep_ == "conj" and tok.head.pos_ == "ADV":
        return _manner_use(tok.head)  # "see definitely and certainly"
    doc = tok.doc
    if tok.i >= 3 and doc[tok.i - 1].lower_ in {"and", "or"}:
        first = doc[tok.i - 2]
        if first.pos_ == "ADV" and first.lower_.endswith("ly") and doc[first.i - 1].pos_ == "VERB":
            return True  # the same pair, parsed without the conj link
    head = tok.head
    if head.pos_ != "VERB":
        return False
    set_off = (tok.i > 0 and doc[tok.i - 1].text == ",") or (
        tok.i + 1 < len(doc) and doc[tok.i + 1].text == ","
    )
    if head.i < tok.i and not set_off:
        return True  # "hear the word of pardon clearly", "diagnoses sin clearly"
    if head.i > tok.i and tok.lower_ in {"clearly", "plainly", "distinctly"}:
        lemma = head.lemma_.lower() or head.lower_
        if lemma in _GRASP_VERBS or any(head.lower_.startswith(v) for v in _GRASP_VERBS):
            return True  # "he clearly comprehended", "not clearly discerning"
    return False


#: Verbs of showing, telling or asking whose wh-clause object is an indirect
#: question ("I will show him what great things he must suffer").
_ASKING_VERBS = re.compile(
    r"\b(?:show|shew|tell|teach|ask|asks|asked|inquire|enquire|know|learn|consider|declare|"
    r"shows|showed|shewed|tells|told|taught|knows|knew|learned|learnt|considered|declared)\b"
)
_WH_OPEN = re.compile(r"^\s*(?:what|how|which|whom|whither|whence|where|when|why|whether)\b")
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
#: "that the approved may be made manifest": a purpose after the necessity.
_PURPOSE_AFTER = re.compile(
    r"^[^.;:!?]*?,\s*(?:that|lest|so\s+that|in\s+order\s+that)\s+(?:[\w'’]+\s+){1,5}"
    r"(?:may|might|should|shall)\b",
    re.IGNORECASE,
)


def _must_root_fourth_round(text: str, a: int, b: int, after: list[str]) -> bool:
    """Root "must" (Coates 1983: necessity imposed by a duty, a goal, a
    purpose or fate) that tier3's frames read as a conclusion."""
    prev = _before(text, a, 2)
    if prev and prev[-1] in {"ever", "always", "forever", "eternally"}:
        return True  # "that which he knows was always and always must be"
    if after and after[0] == "first":
        return True  # "you must first have lived": a precondition
    sent_before = text[_sentence_start_offset(text, a) : a].lower()
    if _GOAL_BEFORE.search(sent_before):
        return True  # necessity relative to a goal, not an inference
    if _PURPOSE_AFTER.match(text[b : b + 240]):
        return True  # "there must also be heresies, that the approved may be made manifest"
    if re.search(r"\b(?:this|that|so|thus)\s+it\s*$", sent_before) and re.match(
        r"\s+be\s*[;:.!,]", text[b : b + 10]
    ):
        return True  # "This it must be; and there is no means of escaping": fate accepted
    clause = _clause_before(text, a)
    if _WH_OPEN.match(clause) and _ASKING_VERBS.search(
        sent_before[: len(sent_before) - len(clause)]
    ):
        return True  # "I will show him ... what great things he must suffer": what is in store
    return False


def _must_duty(text: str, a: int, b: int, toks) -> bool:
    """``must`` that tier3 judged epistemic but that states a requirement."""
    after = _after(text, b, 3)
    if _must_root_fourth_round(text, a, b, after):
        return True
    if after and after[0] in {"ever", "always", "forever", "invariably"}:
        # "reflections which must ever precede the formation of a government":
        # a standing requirement, not a conclusion about this case (Coates
        # 1983: epistemic "must" infers from evidence about a situation).
        return True
    if len(after) >= 2 and after[0] == "be" and after[1] in _MUST_DUTY_COMPLEMENTS:
        return True  # "he must be able", "he felt he must be honest"
    # Fifth round (decision 3): an adverb between "must" and its "be" does not
    # change the requirement ("they must equally be free", Coates 1983).
    plain = [x for x in _after(text, b, 5) if not x.endswith("ly")]
    if len(plain) >= 2 and plain[0] == "be" and plain[1] in _MUST_DUTY_COMPLEMENTS:
        return True
    if len(after) >= 2 and after[0] == "be" and after[1:3] in (["as", "little"], ["as", "few"]):
        return True  # "there must be as little display about it as possible"
    tok = toks.get(a) if toks is not None else None
    if tok is None:
        return False
    head = tok.head
    for c in head.children:
        if c.dep_ in {"nsubj", "nsubjpass"}:
            lemma = c.lemma_.lower() or c.lower_
            if lemma in _REQUIREMENT_NOUNS or c.lower_.rstrip("s") in _REQUIREMENT_NOUNS:
                return True  # "whose chief qualification must be temper"
    # "must appear prominently": a manner adverb after the verb is an instruction.
    if head.pos_ == "VERB" and head.i + 1 < len(head.doc):
        nt = head.doc[head.i + 1]
        if nt.pos_ == "ADV" and nt.lower_.endswith("ly") and nt.lower_ not in _MANNER_ADVERBS:
            return True
    return False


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


#: Booster adverbs that can say how something is done or known (decision 6).
_HOW_ADVERBS = frozenset(
    {"clearly", "certainly", "plainly", "surely", "distinctly", "definitely", "evidently",
     "inevitably", "manifestly"}
)  # fmt: skip
#: Participles and infinitives of knowing: "shall be certainly known", "able
#: certainly to know".
_KNOWN_FORMS = frozenset(
    {"known", "seen", "shown", "proved", "proven", "understood", "perceived", "recognized",
     "recognised", "ascertained", "demonstrated", "revealed",
     "know", "see", "tell", "say", "determine", "ascertain", "discern", "judge", "understand"}
)  # fmt: skip
_BE_FORMS = frozenset({"be", "is", "are", "was", "were", "am", "been", "being", "art"})


def _adverb_manner_fifth_round(text: str, a: int, b: int, w: str, toks) -> bool:
    """Decision 6. A degree or manner adverb says how something is done or
    known, not how sure the writer is. Quirk et al. (1985, 8.88-8.92 and
    8.127) separate the manner or process adjunct, which sits inside the
    verb phrase, from the stance disjunct, which comments on the whole
    clause; Hyland (2005) counts only the second as a booster."""
    if w not in _HOW_ADVERBS:
        return False
    tok = toks.get(a) if toks is not None else None
    if tok is None:
        return False
    doc = tok.doc
    head = tok.head
    # "most surely and clearly judge", "finally and inevitably settle": an
    # adverb coordinated with another adverb before the same verb. Adjuncts
    # coordinate freely; a stance disjunct does not pair with a time or
    # manner adverb.
    verb_after = (head.pos_ == "VERB" and head.i > tok.i) or (
        tok.i + 1 < len(doc) and doc[tok.i + 1].pos_ == "VERB"
    )
    if verb_after:
        if tok.i >= 2 and doc[tok.i - 1].lower_ in {"and", "or"}:
            first = doc[tok.i - 2]
            if first.pos_ == "ADV" and first.lower_.endswith("ly"):
                return True
        if tok.i + 2 < len(doc) and doc[tok.i + 1].lower_ in {"and", "or"}:
            second = doc[tok.i + 2]
            if second.pos_ == "ADV" and second.lower_.endswith("ly") and second.head.i == head.i:
                return True
    # "shall be certainly known": inside a passive of knowing, between the
    # auxiliary and the participle.
    if (
        head.tag_ == "VBN"
        and head.i > tok.i
        and head.lower_ in _KNOWN_FORMS
        and any(c.dep_ == "auxpass" and c.i < tok.i for c in head.children)
    ):
        return True
    # "able certainly to know": a split infinitive of knowing.
    if (
        tok.i + 2 < len(doc)
        and doc[tok.i + 1].lower_ == "to"
        and doc[tok.i + 2].lower_ in _KNOWN_FORMS
        and not (tok.i > 0 and doc[tok.i - 1].lower_ in _BE_FORMS)
    ):
        return True
    # "sees any one evidently preparing", "most evidently distinguishing
    # glory": a participle with no finite verb of its own describes how the
    # action looks or goes; "he is evidently preparing" keeps its "is".
    if (
        head.tag_ == "VBG"
        and head.i > tok.i
        and head.dep_ in {"acl", "amod", "conj", "advcl", "xcomp", "dobj", "pobj"}
        and not any(c.dep_ in {"aux", "auxpass"} for c in head.children)
    ):
        return True
    return False


# ── Sixth round (modern writers) ─────────────────────────────────────────────
# Misses the answer key found on modern student and essay writing
# (items_fs3_fresh3): modals of ability, hypotheses and reported argument,
# frequency words in instructions and in progressive reports, concessive
# "may seem", "may or may not", "doubt" of other people, negated and
# narrative boosters, ironic "Obviously ..., right?" and more "must" of duty.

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
#: Ironic tag at the end of a sentence: "Obviously, if you can't see it, it
#: cannot exist, right?" A tag question asks the reader to agree with a view
#: the writer is mocking; it does not assert the writer's certainty.
_IRONIC_TAG = re.compile(
    r"^[^.!?]*,\s*(?:right|correct|eh|huh|no|isn['’]t\s+it|don['’]t\s+you\s+think)\s*\?",
    re.IGNORECASE,
)
#: Adjectives of attitude or conduct after root "must be": "the worker must
#: be aware", "the church must also be intentional" (Coates 1983: root
#: "must" with an agentive subject states a requirement).
_MUST_CONDUCT = frozenset(
    {
        "aware", "intentional", "mindful", "vigilant", "cautious", "attentive", "responsible",
        "accountable", "committed", "deliberate", "proactive", "sensitive", "transparent",
        "respectful", "flexible", "involved", "engaged", "supportive", "alert", "considerate",
        "generous", "obedient",
    }
)  # fmt: skip
#: Words that may stand between "must" and "be" without changing its sense.
_MUST_GAP = frozenset({"also", "still", "therefore", "then", "thus", "too"})
_NEGATING_PREPS = frozenset({"without"})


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


def _booster_sixth_round(text: str, a: int, b: int, w: str, toks) -> bool:
    sent = text[_sentence_start_offset(text, a) :]
    if w in _ADVERB_BOOSTERS and _IRONIC_TAG.match(sent):
        return True  # "Obviously, if you can't see it, it cannot exist, right?"
    if w in _ADVERB_BOOSTERS:
        near = [x.replace("’", "'") for x in _WORD_RE.findall(_clause_before(text, a))[-3:]]
        if any(x in _NEGATING_PREPS or x.endswith("n't") for x in near):
            # "without necessarily knowing", "aren’t necessarily good": the
            # negated booster withholds certainty (Hyland 2005, "not
            # necessarily"), also with a curly apostrophe.
            return True
    tok = toks.get(a) if toks is not None else None
    if w == "inevitably" and tok is not None:
        head = tok.head
        if head.pos_ == "VERB" and head.tag_ == "VBD" and head.i > tok.i:
            return True  # "contemporaries they inevitably met": what happened in the story
        prev = _before(text, a, 1)
        if prev and prev[0] in {"almost", "nearly"} and head.pos_ == "VERB":
            # "they're almost inevitably interviewed by": almost always, a
            # frequency, unless a modal makes it a prediction ("will almost
            # inevitably be full of pride").
            if not any(c.tag_ == "MD" for c in head.children):
                return True
    if w == "must":
        words = [x for x in _after(text, b, 4) if x not in _MUST_GAP]
        if len(words) >= 2 and words[0] == "be" and words[1] in _MUST_CONDUCT:
            # "The worker must be aware", "must also be intentional"; not
            # "it must be obvious", where no one is asked to act.
            subj = _before(text, a, 1)
            return not (subj and subj[0] in {"it", "there", "this", "that"})
    return False


# ── Seventh round: count only forms that carry the writer's certainty ──────
# Five rounds of rejecting known misses did not converge on "must": every new
# sample brought another "must" of requirement. So for "must be" the rule is
# now positive (``must_be_inference``, called from tier3): it counts only the
# forms in which Coates (1983, ch. 3) and Palmer (*Mood and Modality*, 2001,
# 2.2) find epistemic "must", a conclusion the writer draws, and drops the
# rest. The adverb rules below (``_booster_seventh_round``) remove the
# places where a booster adverb grades a word instead of commenting on the
# whole clause (Quirk et al. 1985, 8.88-8.92: subjunct of degree versus
# disjunct).

#: Subjects with which "must be" + complement is a conclusion about a state of
#: affairs, not a duty laid on someone: "it must be history", "there must be
#: sin somewhere", "this must be the highest good" (Coates 1983, 3.2: the
#: epistemic "must" of an inanimate or existential subject). "" is a "must"
#: with no subject of its own ("Ahh, must be a problem with the sensor").
_INFERENCE_SUBJECTS = frozenset({"it", "there", "this", "that", "these", "those", ""})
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
#: A frame that marks the clause as reasoning: a verb of believing or
#: concluding, or "clear/sure that" (Palmer 2001, 2.2.1: epistemic "must" is
#: a deduction, and the deduction is often framed this way): "assumes as a
#: hypothesis that the dependence must be complete", "'tis clear that all
#: the good must be happy", "what, it is evident, must be the results".
_INFERENCE_FRAME = re.compile(
    r"\b(?:assumes?|assumed|assuming|believes?|believed|believing|think|thinks|thought|"
    r"supposes?|supposed|supposing|concludes?|concluded|concluding|infers?|inferred|"
    r"reason\s+thus|takes?\s+it\s+on\s+faith|of\s+course|"
    r"(?:clear|evident|obvious|certain|sure|plain)\s*(?:,|,?\s+that\b))",
    re.IGNORECASE,
)
#: A reason given for the conclusion: "must be happy for the very reason
#: that they are good", "must be the other because she has no choice".
_REASON_AFTER = re.compile(
    r"^[^.;:!?]*?\b(?:because|since|for\s+the\s+(?:very\s+)?reason)\b", re.IGNORECASE
)
#: Degree words before the adjective: "her district must be very proud". A
#: requirement is met or not; a degree of a state is inferred (Coates 1983).
_DEGREE_BEFORE_ADJ = frozenset(
    {"very", "quite", "extremely", "truly", "really", "deeply", "terribly", "awfully", "most"}
)
#: "how miserable those must be": an exclamation about a state.
_HOW_EXCLAIM = re.compile(r"\bhow\s+\w+\s+(?:[\w'’]+\s+){0,3}$", re.IGNORECASE)


def must_goal_after(text: str, b: int) -> bool:
    """A goal clause follows the "must" in its sentence (root "must")."""
    return bool(_GOAL_AFTER.match(text[b : b + 240]))


def must_be_inference(text: str, a: int, b: int, modal, be, comp) -> bool:
    """Whether "must be" + ``comp`` (the first word after "be" that is not
    an adverb) concludes something, Coates' and Palmer's epistemic "must".

    Counted: a progressive ("must be joking"); an it/there/this/that subject
    ("it must be history", "there must be sin somewhere"); a noun phrase
    that identifies the subject ("Kuzmich must be the prolific author", "the
    government must be a weak one"); an adjective with a degree word ("must
    be very proud"), inside a frame of reasoning ("assuming that the deity
    must be non-existent") or with a reason after it ("must be happy for the
    very reason that"). Not counted: anything else, so a third-person
    subject with a plain adjective ("allegory must be unequivocal") states
    what is required of it, and a goal after the "must" ("must be familiar
    with systems if they are to assist") makes it a requirement too."""
    if must_goal_after(text, b):
        return False
    if comp.tag_ == "VBG":
        return True  # "she must be joking"
    # The subject nearest before the modal: a parse can hang two subjects
    # on one "be" ("this treatment ..., for momentous it must be, ...").
    subjects = [
        c
        for c in (*be.children, *modal.head.children)
        if c.dep_ in {"nsubj", "nsubjpass", "expl"} and c.i < modal.i
    ]
    subj = max(subjects, key=lambda c: c.i) if subjects else None
    if (subj.lower_ if subj is not None else "") in _INFERENCE_SUBJECTS:
        return True
    doc = comp.doc
    nxt = doc[comp.i + 1] if comp.i + 1 < len(doc) else None
    if comp.pos_ in {"NOUN", "PROPN"} and nxt is not None and nxt.tag_ == "VBN":
        return False  # "the plane must now be emergency landed": a passive
    if comp.pos_ in {"DET", "NOUN", "PROPN", "PRON", "NUM"}:
        return True  # identifies the subject: "must be the ecological other"
    if comp.i > 0 and doc[comp.i - 1].lower_ in _DEGREE_BEFORE_ADJ:
        return True
    sent_before = text[_sentence_start_offset(text, a) : a]
    if _INFERENCE_FRAME.search(sent_before) or _HOW_EXCLAIM.search(sent_before):
        return True
    return bool(_REASON_AFTER.match(text[b : b + 240]))


#: Booster adverbs that also grade a word ("clearly present", "almost
#: certainly").
_CLAUSE_ADVERBS = frozenset(
    {"clearly", "obviously", "evidently", "certainly", "surely", "undoubtedly", "definitely",
     "plainly", "manifestly"}
)  # fmt: skip
#: "almost certainly", "nearly certainly": the approximator lowers the
#: certainty, so the pair is a hedged form (both labellers; Hyland 2005
#: counts approximators as hedges).
_APPROXIMATING = frozenset({"almost", "nearly", "virtually", "practically"})
#: Frequency adverbs: "a property sometimes clearly present" describes how
#: often and how plainly a property shows, not how sure the writer is.
_FREQUENCY_BEFORE = frozenset(
    {"sometimes", "usually", "often", "always", "seldom", "rarely", "occasionally", "never"}
)
#: "it is clear whether students are meeting them": "clear" means
#: determinable, an indirect question follows, and nothing is asserted.
_INDIRECT_QUESTION = frozenset({"whether", "if", "how"})
#: "the trauma that is evident throughout the sections": in a relative
#: clause with a place after it, "evident" means visible there.
_PLACE_PREPS = frozenset({"throughout", "in", "within", "across", "among", "on"})


def _booster_seventh_round(text: str, a: int, b: int, w: str, toks) -> bool:
    if w in _CLAUSE_ADVERBS:
        prev = _before(text, a, 1)
        if prev and prev[0] in _APPROXIMATING:
            return True  # "you've almost certainly seen one"
        if prev and prev[0] in _FREQUENCY_BEFORE:
            return True  # "a property sometimes clearly present"
        # "for clearly pleasant or unpleasant stimuli": the adverb grades a
        # choice between two adjectives (a degree subjunct, Quirk et al.
        # 1985, 8.104); it cannot assert one of them.
        nxt = _after(text, b, 3)
        if len(nxt) >= 3 and nxt[1] == "or":
            tok = toks.get(a) if toks is not None else None
            if tok is None:
                return nxt[2].startswith(("un", "in", "non", "dis")) and nxt[2].endswith(nxt[0])
            doc = tok.doc
            if (
                tok.i + 3 < len(doc)
                and doc[tok.i + 1].pos_ == "ADJ"
                and doc[tok.i + 3].pos_ == "ADJ"
            ):
                return True
    if w == "is clear":
        nxt = _after(text, b, 1)
        return bool(nxt) and nxt[0] in _INDIRECT_QUESTION
    if w == "is evident":
        prev = _before(text, a, 1)
        nxt = _after(text, b, 1)
        return bool(prev and nxt) and prev[0] in {"that", "which"} and nxt[0] in _PLACE_PREPS
    return False
