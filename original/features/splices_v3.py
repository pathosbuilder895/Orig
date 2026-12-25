"""Comma splices read from the order of the words (FEATURE_SET=3).

``prosodic.comma_splice_spans`` finds a splice through the parse: two clauses
linked head to head, each with its subject. Student writing breaks that parse
where it splices most: a string of short statements, a space before the comma,
a verb without its ending. The words themselves are still in the plainest order
English has, so this second reading looks only at them and at their tags:

    [subject][finite verb] ... , [subject][finite verb] ...

with nothing before the first subject but a linking word, no word anywhere in
front of the comma that would leave the first part waiting for the second ("if",
"when", "the more", "I think", "so tired"), and no sign that the comma does
another job (a list of clauses that goes on, words quoted, a remark such as "he
said" or "you know"). (Quirk et al. 1985, App. III.8; Hacker, A Writer's
Reference, G6.) A place that is only likely is left out.

Every check looks at each word a fixed number of times.
"""

from __future__ import annotations

from .word_forms import word_tables

_FINITE = frozenset({"VBD", "VBZ", "VBP", "MD"})
_SUBJECT_PRONOUNS = frozenset({"i", "you", "he", "she", "it", "we", "they"})
_POINTING = frozenset({"this", "these", "there"})
_DETERMINERS = frozenset(
    "the a an my your his her our their this these those some many most every each".split()
)
#: Words that may stand before the first subject and leave its clause whole.
_LEADS = frozenset("and but so also now then well plus however therefore yet still overall".split())
#: Words that may open the second clause without joining it to the first.
_LINKS = frozenset(
    """
    also however therefore then now instead still otherwise besides moreover furthermore maybe
    sometimes
    """.split()
)
#: In front of the comma, any of these may leave the first part unfinished or
#: make the comma the end of an opening clause.
_OPENS_A_WAIT = frozenset(
    """
    if when whenever while whilst since although though unless until till once after before as
    because whether wherever where whereas whatever whoever whichever however why how what who
    whom whose which that than whereby wherein whereon whereupon provided supposing given
    according despite during
    """.split()
)
#: Of those, the ones that may stand *after* a whole clause: "I left because it
#: rained, I was wet".
_MAY_FOLLOW = frozenset(
    "because that which who when where while since before after until as how what why if".split()
)
#: Verbs whose clause is what is said, thought or shown: "I think, ..."; and as
#: a remark after the comma: "..., he said", "..., I guess".
_SAYING = frozenset(
    """
    say says said saying tell tells told think thinks thought believe believes believed know
    knows knew guess guesses suppose supposes feel feels felt mean means meant hope hopes hoped
    state states stated claim claims claimed argue argues argued explain explains explained
    write writes wrote ask asks asked reply replied answer answered mention mentions mentioned
    see sees saw show shows showed suggest suggests suggested agree agrees agreed bet imagine
    realize realizes realized understand wonder wondered notice noticed remember heard hear
    read reads add adds added admit admits admitted
    """.split()
)
_CONJUNCTIONS = frozenset({"and", "or", "nor", "but", "so", "yet", "for"})
_ENDS = frozenset({",", ";", ":", ".", "!", "?", "(", ")", "-", "--", "\u2014", "\u2013", "..."})
_QUOTE_MARKS = frozenset({'"', "\u201c", "\u201d", "``", "''"})
#: A comma can close none of these: the clause before it is not finished.
_UNFINISHED_TAGS = frozenset({"IN", "TO", "DT", "CC", "PRP$", "MD", "WDT", "WP", "WRB"})
_BE = frozenset({"is", "are", "was", "were", "am", "be", "been", "being"})
_HELPERS = frozenset({"be", "have", "do"})
_TIMES = frozenset({"time", "day", "week", "month", "year", "moment"})
#: "Knowing it is safe, we ...": a reason, not the subject of what follows.
_KNOWING = frozenset(
    "knowing thinking seeing hoping believing saying considering assuming according".split()
)
_MAX_NOUN_PHRASE = 5
_MIN_WORDS = 3
_MAX_TOKENS = 400


def _noun_phrase_end(toks, k: int, end: int) -> int | None:
    """The position after a plain subject opening at ``k``: a pronoun, or a
    short noun phrase opened by a determiner or a plural noun. None when none
    opens there."""
    if k >= end:
        return None
    t = toks[k]
    if t.lower_ in _SUBJECT_PRONOUNS:
        return k + 1
    if t.lower_ in _POINTING and k + 1 < end and toks[k + 1].tag_ in _FINITE:
        return k + 1
    opened = t.lower_ in _DETERMINERS
    j, noun = k + opened, None
    while j < end and j - k <= _MAX_NOUN_PHRASE:
        u = toks[j]
        if u.lower_ in _OPENS_A_WAIT:
            return None  # "whereon small boats lay"
        if u.pos_ in ("NOUN", "PROPN") or (opened and u.pos_ == "NUM"):
            noun = u
        elif u.pos_ != "ADJ" and u.tag_ not in ("VBG", "HYPH"):
            break
        elif noun is not None and u.tag_ == "VBG":
            break
        j += 1
    if noun is None or toks[j - 1] is not noun:
        return None
    if not opened and (noun.tag_ != "NNS" or j - k > 3):
        return None
    return j


def _finite_at(toks, k: int, end: int) -> int | None:
    """The position of the finite verb at ``k``, past at most two adverbs."""
    for j in range(k, min(k + 3, end)):
        t = toks[j]
        if t.tag_ in _FINITE:
            return j
        if t.pos_ != "ADV" or t.lower_ in _OPENS_A_WAIT:
            return None
    return None


def _verb_of_ing_subject(toks, k: int, end: int) -> int | None:
    """ "Not using a car makes us even": the verb whose subject is the -ing
    clause that opens at ``k``."""
    first = k + (k + 1 < end and toks[k].lower_ == "not")
    if first >= end or toks[first].tag_ != "VBG" or toks[first].lower_ in _KNOWING:
        return None
    for j in range(first + 1, end):
        t = toks[j]
        if t.lower_ in _OPENS_A_WAIT and t.pos_ != "ADP":
            return None
        if t.tag_ in _FINITE:
            head = t.head if t.dep_ in ("aux", "auxpass") else t
            own = any(c.dep_ == "csubj" and c.i < t.i for c in head.children)
            return j if own else None
    return None


def _agrees(subject, verb) -> bool:
    """A past form straight after a noun may be a participle ("the car used in
    the test"), and a plain form after a singular noun is no verb of its own."""
    if subject.pos_ not in ("NOUN", "PROPN"):
        return True
    if verb.tag_ == "VBD" and verb.lower_.endswith("ed"):
        return verb.dep_ not in ("acl", "amod", "relcl")
    if verb.tag_ == "VBZ" and subject.tag_ == "NN" and verb.pos_ == "VERB":
        # "the cheek bones a little salient": the "verb" may be a plural noun
        # when what follows it is, or could be, a describing word.
        tables = word_tables()
        adjectives = tables[1]["adj"] if tables else frozenset()
        return not any(
            c.i > verb.i and (c.pos_ == "ADJ" or c.dep_ == "dobj" and c.lower_ in adjectives)
            for c in verb.children
        )
    if verb.tag_ == "VBP" and subject.tag_ in ("NN", "NNP"):
        return verb.lower_ in ("are", "have", "do")
    return True


def _goes_on_whole(toks, j: int, comma: int) -> bool:
    """What the linking word ``toks[j]`` opens is there before the comma: a
    clause after "that", "because", "if"; after "and" at least no opening
    phrase of a clause still to come ("and depending on the weather, ...")."""
    nxt = toks[j + 1]
    if nxt.lower_ == "even":
        return False  # "that even though it is far, ..."
    if toks[j].lower_ in _CONJUNCTIONS:
        while nxt.pos_ == "ADV" and nxt.lower_ not in _OPENS_A_WAIT:
            j += 1
            if j + 1 >= comma:
                return False
            nxt = toks[j + 1]  # "and then when ..."
        return nxt.tag_ not in ("IN", "VBG", "WRB", "UH") and nxt.pos_ != "SCONJ"
    if toks[j].pos_ == "ADP" or toks[j].dep_ == "det" or toks[j].tag_ == "DT":
        return True
    if _finite_at(toks, j + 1, comma) is not None or nxt.tag_ == "TO":
        return True  # "that drive", "what is", "how to"
    after = _noun_phrase_end(toks, j + 1, comma)
    return after is not None and _finite_at(toks, after, comma) is not None


def _whole_first_clause(toks, start: int, comma: int) -> bool:
    """``toks[start:comma]`` is one whole statement that waits for nothing."""
    k = start
    while k < comma and toks[k].lower_ in _LEADS:
        k += 1
        if toks[k].lower_ in ("many", "much"):
            return False  # "However many people think so, ..."
    if toks[k].lower_ in ("each", "every") and toks[k + 1].lower_ in _TIMES:
        return False  # "Each time humans sent one, it ..."
    if toks[k].lower_ == "the" and toks[k + 1].tag_ in ("JJR", "RBR"):
        return False  # "The more people learn, the more ..."
    after_subject = _noun_phrase_end(toks, k, comma)
    if after_subject is None:
        verb = _verb_of_ing_subject(toks, k, comma)
        if verb is None:
            return False
    else:
        verb = _finite_at(toks, after_subject, comma)
        if verb is None or not _agrees(toks[after_subject - 1], toks[verb]):
            return False
    if comma - k < _MIN_WORDS or toks[verb].lower_ in _SAYING and comma - verb <= 2:
        return False  # "I think, ..."
    last = toks[comma - 1]
    if (
        toks[verb] is last
        and last.tag_ == "VBD"
        and after_subject
        and toks[after_subject - 1].pos_ == "NOUN"
    ):
        return False  # "The work done, we went home."
    if toks[k].lower_ in ("it", "that") and comma - k == 3 and last.pos_ == "ADJ":
        return False  # "It is evident, it could not be done": what is evident
    if last.tag_ == "VBG" and toks[comma - 2].tag_ in ("RB", "HYPH"):
        return False  # "... and strictly speaking, there is ..."
    if last.tag_ in _UNFINISHED_TAGS or last.lower_ in _SAYING | _BE | _OPENS_A_WAIT:
        return False
    if last.pos_ in ("CCONJ", "INTJ") or last.lower_ in _CONJUNCTIONS:
        return False
    if toks[verb].text.istitle() and toks[verb].text.isalpha():
        return False  # a title: "Driverless Cars Are Coming, ..."
    # Walk the rest: every clause opened inside must be whole by the comma, and
    # none may itself be the opening of a longer one ("because if you go, ...").
    j = after_subject or verb
    while j < comma:
        t, prev = toks[j], toks[j - 1]
        low = t.lower_
        if low in ("only", "just", "merely") and prev.lower_ in ("not", "n't", "n\u2019t"):
            return False  # "It is not only cheap, it is ..."
        if low in ("so", "too", "such") and j + 1 < comma and toks[j + 1].pos_ in ("ADJ", "ADV"):
            return False  # "He was so tired, he slept"
        if low in ("time", "day", "moment", "way", "minute", "year", "more", "less"):
            nxt = toks[j + 1] if j + 1 < comma else None
            if nxt is not None and nxt.lower_ in _SUBJECT_PRONOUNS | {"the"}:
                return False  # "... and every time I drive, I ..."
        if low in ("each", "every") and toks[j + 1 if j + 1 < comma else j].lower_ in _TIMES:
            if prev.lower_ in _CONJUNCTIONS or prev.lower_ in _OPENS_A_WAIT:
                return False  # "... but each time it was tried, it ..."
        opens = low in _OPENS_A_WAIT or low in _CONJUNCTIONS and t.pos_ != "ADP"
        if opens and j + 1 < comma:
            if low in _OPENS_A_WAIT and low not in _MAY_FOLLOW:
                if t.pos_ != "ADP" and low not in ("than", "during", "despite"):
                    return False
            follows = toks[j + 1].lower_
            if follows in _OPENS_A_WAIT and low != "as":
                return False  # "because when you go, ...", "that if ..."
            if not _goes_on_whole(toks, j, comma):
                return False  # "I know that in the future, ..."
            if low in ("if", "when", "while", "since", "before", "after", "until", "as", "where"):
                # after a whole clause it belongs to that clause; straight after
                # a verb of saying or a linking word it opens what comes next
                if (
                    prev.lower_ in _SAYING | _BE
                    or prev.pos_ in ("CCONJ", "ADP", "SCONJ")
                    or prev.is_punct
                ):
                    return False
                if j - verb < 2 and prev is toks[verb]:
                    return False
        if low in _SAYING and j + 1 < comma and toks[j + 1].tag_ == "IN":
            if toks[j + 1].lower_ not in ("that", "about", "of", "like"):
                return False  # "I think in the future, ..."
        j += 1
    return True


def _another_clause_after_and(toks, k: int, end: int) -> bool:
    """ "... and the end is great": a further statement before ``end``."""
    for j in range(k, end - 2):
        if toks[j].lower_ in ("and", "or", "nor"):
            after = _noun_phrase_end(toks, j + 1, end)
            near = toks[after : min(after + 6, end)] if after is not None else ()
            if any(t.tag_ in _FINITE for t in near):
                return True  # "and the mix of humor and warmth is great"
    return False


def _whole_second_clause(toks, k: int, end: int) -> bool:
    """A statement of its own opens at ``k``, straight after the comma."""
    linked = k < end and toks[k].lower_ in _LINKS
    if linked:
        k += 1
        if k < end and toks[k].text == ",":
            k += 1
        if toks[k - 1].lower_ in ("however", "also") and k + 2 < end:
            if toks[k].lower_ in ("if", "when") and toks[k + 1].pos_ in ("PRON", "DET", "NOUN"):
                return True  # "..., however if they choose one early, they ..."
    after_subject = _noun_phrase_end(toks, k, end)
    if after_subject is None:
        return False
    subject = toks[after_subject - 1]
    if toks[k].lower_ in ("this", "these", "those") and toks[k].dep_ == "det" and linked:
        return False
    verb = _finite_at(toks, after_subject, end)
    if verb is None or not _agrees(subject, toks[verb]):
        return False
    if subject.pos_ in ("NOUN", "PROPN") and (
        subject.dep_ not in ("nsubj", "nsubjpass") or toks[verb].dep_ in ("relcl", "acl", "amod")
    ):
        return False  # the noun may be one more item of a list before the comma
    if toks[k].tag_ == "PRP$" and toks[verb].tag_ == "VBD" and toks[verb].lemma_ not in _HELPERS:
        return False  # "..., their hands clutched together": no clause of its own
    stop = next((j for j in range(k, end) if toks[j].text in _ENDS), end)
    if stop - k <= 4 and stop < end and toks[stop].text == ";":
        return False  # "..., it is true; she ..."
    if _another_clause_after_and(toks, verb, stop):
        return False  # "The plot is good, the cast is fine and the end is great."
    if stop - k < _MIN_WORDS or stop <= verb + 1:
        return False
    if toks[verb].lower_ in _SAYING and (stop - verb <= 2 or toks[stop - 1].tag_ == "IN"):
        return False  # "..., he said to me", "..., I think so"
    if toks[verb].lower_ in _SAYING and subject.lower_ not in ("i", "we", "you"):
        return False  # "..., it says in the article": a remark on what was said
    if stop - k <= 4 and any(t.lower_ in _SAYING for t in toks[verb:stop]):
        return False  # "..., you could say."
    if stop < end and toks[stop].text == ",":
        if stop - k <= 5 and any(t.lower_ in _SAYING | _BE for t in toks[verb:stop]):
            return False  # "..., it is said, ..."
        nxt = toks[stop + 1] if stop + 1 < end else None
        if nxt is not None and nxt.lower_ in ("that", "which", "who", toks[k].lower_):
            return False  # "their manner softens, their words ..., their conduct ..."
    # "I came, I saw, and I won": a list of clauses, whatever stands between.
    for j in range(stop, end - 1):
        if toks[j].text in (";", ":", "."):
            break
        if toks[j].text == "," and toks[j + 1].lower_ in ("and", "or", "nor"):
            return False
    return True


def spliced_by_word_order(toks) -> bool:
    """Some comma of the sentence ``toks`` joins two whole statements alone."""
    toks = [t for t in toks if not t.is_space]
    if not 2 * _MIN_WORDS < len(toks) <= _MAX_TOKENS:
        return False
    if any(t.text in _QUOTE_MARKS for t in toks) or toks[-1].text == "?":
        return False
    start, waiting = 0, False
    before = ""  # how the part before the last comma opened
    for k, t in enumerate(toks):
        # A full stop inside: a sentence opened with a small letter, or one after
        # an abbreviation ("the U.S. When you help, ...").
        after_stop = t.text[-1] == "." and toks[min(k + 1, len(toks) - 1)].text.istitle()
        if t.text in (";", ":", ".", "!", "?") or after_stop:
            start, waiting, before = k + 1, False, ""
        elif t.text == ",":
            opening = toks[start].lower_
            # "He was the captain, he was the coach, he was the owner": a list.
            listed = k + 1 < len(toks) and before == opening == toks[k + 1].lower_
            if (
                not waiting
                and not listed
                and _whole_first_clause(toks, start, k)
                and _whole_second_clause(toks, k + 1, len(toks))
            ):
                return True
            # An "if", "when" or "because" before this comma may still wait for
            # its main clause, or go on ("If it is cheap, it is safe, we ...").
            waiting = waiting or any(
                u.lower_ in _OPENS_A_WAIT and u.pos_ != "ADP" and u.dep_ != "det"
                for u in toks[start:k]
            )
            start, before = k + 1, opening
    return False
