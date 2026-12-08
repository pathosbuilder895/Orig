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
    if w in {"may", "might"}:
        return _modal_not_hedge(text, a, b, w, tok, after)
    if w in _FREQUENCY:
        return _frequency_correlative(text, a, b)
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
        return "than" in after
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
        "humble", "diligent", "watchful", "forthcoming", "present", "absolute", "sure",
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


def _must_duty(text: str, a: int, b: int, toks) -> bool:
    """``must`` that tier3 judged epistemic but that states a requirement."""
    after = _after(text, b, 3)
    if after and after[0] in {"ever", "always", "forever", "invariably"}:
        # "reflections which must ever precede the formation of a government":
        # a standing requirement, not a conclusion about this case (Coates
        # 1983: epistemic "must" infers from evidence about a situation).
        return True
    if len(after) >= 2 and after[0] == "be" and after[1] in _MUST_DUTY_COMPLEMENTS:
        return True  # "he must be able", "he felt he must be honest"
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
