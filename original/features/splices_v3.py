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

What stands on either side of the comma may be longer than that plain order: an
opening word or phrase ("sometimes", "for example"), a subject only the parse can
measure ("some of the players"), a second statement that points back ("that is
why ...") or brings its own condition ("if you go, you ...").
"""

from __future__ import annotations

from . import misspelt_v3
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
    also however therefore therefor then now instead still otherwise besides moreover furthermore
    maybe sometimes well thus hence meanwhile nowadays today perhaps probably yes no
    """.split()
)
#: Phrases that open a statement without joining it to the one before.
_LINK_PHRASES = frozenset(
    tuple(phrase.split())
    for phrase in (
        "for example",
        "for instance",
        "as a result",
        "in fact",
        "in addition",
        "in conclusion",
        "of course",
        "after that",
        "that way",
        "this way",
        "at least",
        "in other words",
        "on the other hand",
        "most of the time",
    )
)
#: More words that may stand before the first subject of a whole clause.
_ORDER_WORDS = frozenset("first second third finally lastly usually".split())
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
    read reads add adds added admit admits admitted inform informs informed report reports
    reported
    """.split()
)
#: Of the verbs of saying, those of seeing and thinking: with "that" after them
#: ("..., people know that it works") they make a statement, not a remark.
_THINKING = frozenset("think know see feel believe understand realize notice agree".split())
_CONJUNCTIONS = frozenset({"and", "or", "nor", "but", "so", "yet", "for"})
_ENDS = frozenset({",", ";", ":", ".", "!", "?", "(", ")", "-", "--", "\u2014", "\u2013", "..."})
_QUOTE_MARKS = frozenset({'"', "\u201c", "\u201d", "``", "''"})
#: A comma can close none of these: the clause before it is not finished.
_UNFINISHED_TAGS = frozenset({"IN", "TO", "DT", "CC", "PRP$", "MD", "WDT", "WP", "WRB"})
_WH_WORDS = frozenset({"who", "what", "how", "where"})
_WILL = frozenset({"will", "would", "'ll", "\u2019ll", "wo"})
_SOFTENERS = frozenset(
    "not n't n\u2019t also just exactly only probably mostly really mainly".split()
)
_BE = frozenset({"is", "are", "was", "were", "am", "be", "been", "being"})
_HELPERS = frozenset({"be", "have", "do"})
_TIMES = frozenset({"time", "day", "week", "month", "year", "moment"})
#: "Knowing it is safe, we ...": a reason, not the subject of what follows.
_KNOWING = frozenset(
    "knowing thinking seeing hoping believing saying considering assuming according".split()
)
_SUBJECTS = frozenset({"nsubj", "nsubjpass", "expl"})
_MAX_NOUN_PHRASE = 5
_MAX_PARSED_SUBJECT = 8
_MIN_WORDS = 3
_MAX_TOKENS = 400


def opens_misspelt_subordinate(first) -> bool:
    """ "Altough it rained, we played.": every word that ``first`` can stand for
    opens a subordinate clause, so the comma after it joins no two statements."""
    offered = misspelt_v3.meant(first.lower_)
    return bool(offered) and offered <= _OPENS_A_WAIT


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


def _parsed_subject_end(toks, k: int, end: int) -> int | None:
    """The position after a subject of any other shape that opens at ``k``
    ("some of the players", "everyone", "car crashes"), as the parse has it:
    all of it there, no comma inside, and its own verb straight after it."""
    if k >= end or toks[k].lower_ in _CONJUNCTIONS | _OPENS_A_WAIT | {"neither"}:
        return None  # "..., that genuine faith cannot be forced"
    if toks[k].lower_ in ("only", "both"):
        return None
    for j in range(k, min(k + _MAX_PARSED_SUBJECT, end)):
        t = toks[j]
        if t.text == ",":
            return None
        if t.dep_ not in _SUBJECTS or t.pos_ not in ("NOUN", "PROPN", "PRON"):
            continue
        if t.left_edge.i != toks[k].i or t.tag_ in ("WP", "WDT") or t.lower_ in ("a", "an"):
            continue
        after = j + 1 + t.right_edge.i - t.i
        if after >= end or any(u.text == "," for u in toks[j:after]):
            return None
        verb = _finite_at(toks, after, end)
        if verb is not None and toks[verb].tag_ == "VBD" and toks[verb].lemma_ not in _HELPERS:
            return None  # "..., anger etched on his face": no verb of its own
        own = verb is not None and t.head.i in (toks[verb].i, toks[verb].head.i)
        return after if own else None
    return None


def _subject_end(toks, k: int, end: int) -> int | None:
    """The position after the subject that opens at ``k`` and has its finite
    verb next: read from the word order, or else from the parse."""
    after = _noun_phrase_end(toks, k, end)
    if after is None or _finite_at(toks, after, end) is None:
        after = _parsed_subject_end(toks, k, end) or after
    return after


def _past_link(toks, k: int) -> int:
    """The position after a word or phrase at ``k`` that opens a statement and
    joins nothing ("also", "for example"); ``k`` when there is none."""
    for n in (4, 3, 2):
        if tuple(t.lower_ for t in toks[k : k + n]) in _LINK_PHRASES:
            return min(k + n, len(toks))  # the slice is short at the end
    return k + (k < len(toks) and toks[k].lower_ in _LINKS)


def _past_opening(toks, k: int, comma: int) -> int:
    """The position after a linking word or a word of order that opens the clause
    at ``k`` with no comma after it ("sometimes", "first")."""
    after = _past_link(toks, k)
    if after == k and toks[k].lower_ in _ORDER_WORDS:
        after = k + 1
    return after if after < comma else k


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
    """ "Baking bread makes a mess", "Driving is fun": the verb whose subject
    is the -ing clause or word that opens at ``k``."""
    first = k + (k + 1 < end and toks[k].lower_ == "not")
    if first >= end or toks[first].tag_ != "VBG" or toks[first].lower_ in _KNOWING:
        return None
    for j in range(first + 1, end):
        t = toks[j]
        if t.lower_ in _OPENS_A_WAIT and t.pos_ != "ADP":
            return None
        if t.tag_ in _FINITE:
            head = t.head if t.dep_ in ("aux", "auxpass") else t
            own = any(
                c.dep_ == "csubj" and c.i < t.i or c.dep_ == "nsubj" and c.i == toks[first].i
                for c in head.children
            )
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
        if nxt.pos_ == "ADP" and toks[j - 1].pos_ == "ADP":
            return True  # "in and out of school"
        return nxt.tag_ not in ("IN", "VBG", "WRB", "UH") and nxt.pos_ != "SCONJ"
    if toks[j].pos_ == "ADP" or toks[j].dep_ == "det" or toks[j].tag_ == "DT":
        return True
    if _finite_at(toks, j + 1, comma) is not None or nxt.tag_ == "TO":
        return True  # "that drive", "what is", "how to"
    if toks[j].lower_ in ("when", "while") and nxt.tag_ == "VBG":
        return True  # "when taking the bus"
    after = _subject_end(toks, j + 1, comma)
    return after is not None and _finite_at(toks, after, comma) is not None


def _breaks_off(toks, verb: int, comma: int) -> bool:
    """The word before the comma cannot end a clause: "I left because, ..."."""
    last = toks[comma - 1]
    if last.dep_ == "prt" or last.tag_ == "IN" and any(c.i < last.i for c in last.children):
        return False  # "stuff up", "all that we can think of"
    if last.lower_ == "why" and toks[comma - 2].lower_ in _BE | _SOFTENERS:
        return False  # "That is why, ..."
    if last.lower_ in _BE | _SAYING and last.tag_ != "VBG":
        if any(t.lower_ in _WH_WORDS for t in toks[max(verb, comma - 6) : comma - 1]):
            return False  # "who the electors are", "from what we can tell"
    return last.tag_ in _UNFINISHED_TAGS or last.lower_ in _SAYING | _BE | _OPENS_A_WAIT


def _whole_first_clause(toks, start: int, comma: int) -> bool:
    """``toks[start:comma]`` is one whole statement that waits for nothing."""
    marks = [t.text for t in toks[start:comma] if t.text in ("(", ")")]
    if marks.count("(") != marks.count(")"):
        return False  # the comma stands inside a bracket
    k = _past_opening(toks, start, comma)
    while k < comma and toks[k].lower_ in _LEADS:
        k += 1
    if k > start and toks[k].lower_ in ("many", "much"):
        if toks[k - 1].lower_ in ("however", "so"):
            return False  # "However many people think so, ...", "So many came, ..."
    if opens_misspelt_subordinate(toks[k]):
        return False
    if toks[k].lower_ in ("each", "every") and toks[k + 1].lower_ in _TIMES:
        return False  # "Each time humans sent one, it ..."
    if toks[k].lower_ == "the" and toks[k + 1].tag_ in ("JJR", "RBR"):
        return False  # "The more people learn, the more ..."
    after_subject = _subject_end(toks, k, comma)
    if toks[k].lower_ == "that" and toks[k + 1].tag_ in _FINITE:
        if start == 0 or _pointing_back(toks, k, comma):
            after_subject = k + 1  # "That is half of us, ..."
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
    if toks[verb].lower_ in _SAYING and all(t.pos_ == "ADV" for t in toks[verb + 1 : comma]):
        return False  # "Mary knew very well, ..."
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
    if _breaks_off(toks, verb, comma):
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
            stands = follows == "that" and j + 2 < comma and toks[j + 2].tag_ in _FINITE
            if follows in _OPENS_A_WAIT and low != "as" and not stands:
                return False  # "because when you go, ...", "that if ..."
            if not _goes_on_whole(toks, j, comma):
                return False  # "I know that in the future, ..."
            pointed = prev is toks[verb] and toks[k].lower_ in ("that", "this")
            if pointed and low in ("when", "where"):
                pass  # "That is when we left, ..."
            elif low in ("if", "when", "while", "since", "before", "after", "until", "as", "where"):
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
            if after is not None and toks[j].head.pos_ in ("NOUN", "PROPN"):
                if toks[after - 1].dep_ == "conj" and toks[after - 1].head.i == toks[j].head.i:
                    continue  # "makes bakers and young farmers think"
            near = toks[after : min(after + 6, end)] if after is not None else ()
            if any(t.tag_ in _FINITE for t in near):
                return True  # "and the mix of humor and warmth is great"
    return False


def _condition_and_statement(toks, k: int, end: int) -> bool:
    """ "..., if you try it(,) you will like it": the second part brings its own
    condition at ``k``, so the comma before it joins two statements. "..., if
    you like the food you eat" is only a condition: with no comma or "then"
    between, the second verb must be "will" or "would"."""
    after = _noun_phrase_end(toks, k + 1, end)
    verb = _finite_at(toks, after, end) if after is not None else None
    if verb is None or toks[verb].lower_ in _SAYING:
        return False
    for j in range(verb + 1, end - 2):
        t = toks[j]
        low, m = t.lower_, j
        if t.text == "," or low in ("then", "than"):
            m = j + 1 + (t.text == "," and toks[j + 1].lower_ == "then")
        elif low in _OPENS_A_WAIT | _SAYING or t.text in _ENDS:
            return False
        elif low in _CONJUNCTIONS and t.pos_ != "ADP":
            return False
        elif low not in _SUBJECT_PRONOUNS:
            continue
        after = _noun_phrase_end(toks, m, end)
        verb = _finite_at(toks, after, end) if after is not None else None
        if verb is not None and (m > j or toks[verb].lower_ in _WILL):
            if toks[verb].head.dep_ != "relcl":
                return end - m >= _MIN_WORDS and toks[verb].lower_ not in _SAYING
        if m > j:
            return False
    return False


def _pointing_back(toks, k: int, end: int) -> bool:
    """ "..., that is why we left": "that" takes up the whole clause before, as it
    cannot when it opens a relative clause ("the car, that is red")."""
    if k + 3 >= end or toks[k].lower_ != "that":
        return False
    if toks[k + 1].lower_ == "means":
        # "a word, that means friend": what it means must be a statement
        if toks[k + 2].lower_ == "that":
            return True
        after = _subject_end(toks, k + 2, end)
        return after is not None and _finite_at(toks, after, end) is not None
    if toks[k + 1].lower_ not in ("is", "was", "'s", "\u2019s", "s"):
        return False
    j = k + 2
    while j < end and toks[j].lower_ in _SOFTENERS:
        j += 1
    return j + 2 < end and toks[j].lower_ in _WH_WORDS | {"why", "when", "because"}


def _what_statement(toks, k: int, end: int) -> bool:
    """ "..., what we need is a plan": the "what" clause is the subject, not the
    object of a verb before the comma ("we should do, what he thinks is right")."""
    if toks[k].lower_ != "what" or toks[k - 2].pos_ in ("VERB", "AUX"):
        return False
    after = _noun_phrase_end(toks, k + 1, end)
    verb = _finite_at(toks, after if after is not None else k + 1, end)
    if verb is None or toks[verb].lower_ in _BE:
        return False
    near = toks[verb + 1 : min(verb + 5, end - 2)]
    return any(t.lower_ in ("is", "was") for t in near) and all(t.text != "," for t in near)


def _joins_no_clause(toks, k: int, end: int, parallel: bool) -> bool:
    """What an "and" joins at ``k`` is a predicate ("and are very grateful") or a
    last noun, so it closes no series of clauses. In ``parallel`` clauses the
    predicate does close one: "I saw nothing, I heard nothing, and felt nothing"."""
    stop = next((j for j in range(k, end) if toks[j].text in _ENDS), end)
    part = toks[k:stop]
    if not part or any(t.dep_ in _SUBJECTS or t.dep_ == "csubj" for t in part):
        return False
    if part[0].tag_ in _FINITE:
        return not parallel
    return part[0].pos_ in ("NOUN", "PROPN") and len(part) <= _MIN_WORDS


def _whole_second_clause(toks, k: int, end: int, opening: str) -> bool:
    """A statement of its own opens at ``k``, straight after the comma.
    ``opening`` is the first word of the part before the comma."""
    if k >= end:
        return False
    if toks[k].lower_ in ("if", "when", "once"):
        return _condition_and_statement(toks, k, end)
    if _pointing_back(toks, k, end) or _what_statement(toks, k, end):
        return True
    past = _past_link(toks, k)
    linked = past > k
    if linked:
        k = past
        if k < end and toks[k].text == ",":
            k += 1
        elif k < end and toks[k].lower_ in _ORDER_WORDS:
            k += 1  # "well first I ..."
        if toks[k - 1].lower_ in ("however", "also") and k + 2 < end:
            if toks[k].lower_ in ("if", "when") and toks[k + 1].pos_ in ("PRON", "DET", "NOUN"):
                return True  # "..., however if they choose one early, they ..."
    if k + 1 < end and toks[k].lower_ == "not":
        if toks[k + 1].lower_ in ("all", "every", "everyone", "everybody", "many"):
            k += 1  # "not every student has one"
    after_subject = _subject_end(toks, k, end)
    if after_subject is None:
        return False
    if toks[k].text.istitle() and toks[k].pos_ in ("NOUN", "PROPN") and after_subject > k + 1:
        return False  # "in the club, Whites of lower standing had ...": may be a name
    if any(t.lower_ in ("which", "whom", "whose") for t in toks[k:after_subject]):
        return False  # "many places, some of which were old"
    subject = toks[after_subject - 1]
    if subject.dep_ not in _SUBJECTS:  # "some of the players": "some"
        subject = next((t for t in toks[k:after_subject] if t.dep_ in _SUBJECTS), subject)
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
    held = toks[verb].lower_ in _THINKING and toks[verb + 1].lower_ in ("that", "how")
    if toks[verb].lower_ in _SAYING and subject.lower_ not in ("i", "we", "you") and not held:
        return False  # "..., it says in the article": a remark on what was said
    if stop - k <= 4 and any(t.lower_ in _SAYING for t in toks[verb:stop]):
        return False  # "..., you could say."
    if stop - k <= 4 and toks[stop - 1].lower_ in ("afraid", "sure", "certain", "glad"):
        return False  # "..., I am afraid."
    if stop < end and toks[stop].text == ",":
        if stop - k <= 5 and any(t.lower_ in _SAYING | _BE for t in toks[verb:stop]):
            said = any(t.lower_ in _SAYING for t in toks[verb:stop])
            if said or subject.lower_ == "it" or toks[stop - 1].tag_ in ("VBN", "VBD"):
                return False  # "..., it is said, ..."
        nxt = toks[stop + 1] if stop + 1 < end else None
        if stop - k <= 5 and nxt is not None and nxt.tag_ == "IN" and nxt.pos_ == "ADP":
            return False  # "it may be found, I do not doubt it, by those who look"
        again = nxt is not None and nxt.lower_ == toks[k].lower_
        if again and (toks[k].lower_ not in _SUBJECT_PRONOUNS or opening == toks[k].lower_):
            return False  # "their manner softens, their words ..., their conduct ..."
        if nxt is not None and nxt.lower_ in ("that", "which", "who"):
            if not _pointing_back(toks, stop + 1, end):
                return False
    # "I came, I saw, and I won": a list of clauses, whatever stands between.
    for j in range(stop, end - 1):
        if toks[j].text in (";", ":", "."):
            break
        if toks[j].text != ",":
            continue
        if toks[j + 1].lower_ in ("but", "so", "because"):
            break  # no list of statements goes on past these
        if toks[j + 1].lower_ in ("and", "or", "nor"):
            if not _joins_no_clause(toks, j + 2, end, opening == toks[k].lower_):
                return False
    return True


def _holds_clause(toks, start: int, comma: int) -> bool:
    """A subject with a finite verb after it stands in ``toks[start:comma]``."""
    subject = False
    for t in toks[start:comma]:
        if subject and t.tag_ in _FINITE:
            return True
        subject = subject or t.dep_ in _SUBJECTS
    return False


def spliced_by_word_order(toks) -> bool:
    """Some comma of the sentence ``toks`` joins two whole statements alone."""
    toks = [t for t in toks if not t.is_space]
    if not 2 * _MIN_WORDS < len(toks) <= _MAX_TOKENS:
        return False
    if any(t.text in _QUOTE_MARKS for t in toks) or toks[-1].text == "?":
        return False
    start, waiting, waited = 0, False, False
    before = ""  # how the part before the last comma opened
    for k, t in enumerate(toks):
        # A full stop inside: a sentence opened with a small letter, or one after
        # an abbreviation ("the U.S. When you help, ...").
        after_stop = t.text[-1] == "." and toks[min(k + 1, len(toks) - 1)].text.istitle()
        if t.text in (";", ":", ".", "!", "?") or after_stop:
            start, waiting, waited, before = k + 1, False, False, ""
        elif t.text == ",":
            opening = toks[start].lower_
            # "He was the captain, he was the coach, he was the owner": a list.
            listed = k + 1 < len(toks) and before == opening == toks[k + 1].lower_
            # "When the bell rings, we go out, it is fun": the opening clause is
            # answered by the one after it, and waits no more.
            may_answer = waiting and waited and opening not in _CONJUNCTIONS
            if (not waiting or may_answer) and _whole_first_clause(toks, start, k):
                if not listed and _whole_second_clause(toks, k + 1, len(toks), opening):
                    return True
                if waiting:
                    start, waiting, waited, before = k + 1, False, False, opening
                    continue
            # An "if", "when" or "because" before this comma may still wait for
            # its main clause, or go on ("If it is cheap, it is safe, we ...").
            waited = not waiting and _holds_clause(toks, start, k)
            waiting = waiting or any(
                u.lower_ in _OPENS_A_WAIT and u.pos_ != "ADP" and u.dep_ != "det"
                for u in toks[start:k]
            )
            start, before = k + 1, opening
    return False
