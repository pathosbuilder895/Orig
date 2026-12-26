"""
features/tier9.py — Cognitive Sequencing (Argument Topology).

Tracks the sequence of rhetorical moves (Q=Question, C=Claim, E=Evidence,
K=Concession, R=Resolution, N=Neutral) and computes:

  1. structural_centrist_penalty (standalone): bigram-diversity of the move
     sequence vs. a low-diversity AI-canonical Q→C→E pattern. Low diversity
     = high penalty (AI-like).

  2. argument_sequence_likelihood (comparison): mean log-likelihood of the
     submission's move sequence under the Markov transition matrix M learned
     from the student's baseline texts.

     L = (1/T) Σₜ log P(mₜ | mₜ₋₁)

     Mapped to [0,1]: score = clip(1 + L/3, 0, 1)
       (L ∈ (−∞, 0]; L≈0 → score≈1.0; L=−3 → score=0.0)

Note: uses plain-string sentence list from TextDoc (doc.sentences); no spaCy
required for this tier.
"""

import math
import re

import numpy as np

from ..constants import DISCOURSE_MARKERS
from . import feature_flags as _ff
from .text_rules import GAP
from .tier1 import TextDoc

# ── Rhetorical move labels ────────────────────────────────────────────────────

_MOVE_LABELS = ["Q", "C", "E", "K", "R", "N"]
_MOVE_IDX = {m: i for i, m in enumerate(_MOVE_LABELS)}

# Evidence cue phrases
_EVIDENCE_CUES = {
    "according to",
    "studies show",
    "research shows",
    "data suggests",
    "the text states",
    "as cited",
    "for example",
    "for instance",
    "as shown",
    "evidence shows",
    "the passage",
    "scripture states",
    "as written",
    "as recorded",
    "ibid",
    "et al",
    "cf.",
}

# Resolution cue words (causal + temporal conclusion markers)
_RESOLUTION_CUES = {
    "therefore",
    "thus",
    "hence",
    "consequently",
    "in conclusion",
    "to summarize",
    "finally",
    "in summary",
    "it follows",
    "accordingly",
    "as a result",
    "for this reason",
}

# Claim cue phrases
_CLAIM_CUES = {
    "i argue",
    "i contend",
    "one can conclude",
    "this shows",
    "this demonstrates",
    "this means",
    "this implies",
    "this proves",
    "the argument is",
    "it is argued",
}


def _tag_move(sentence: str) -> str:
    """
    Classify a sentence string into one of six rhetorical move types using
    keyword heuristics.  Priority: Q > K > R > E > C > N.
    """
    text_lower = sentence.lower().strip()
    stripped = sentence.strip()

    # Q — Question: ends with '?'
    if stripped.endswith("?"):
        return "Q"

    # K — Concession: adversative discourse marker
    for marker, kind in DISCOURSE_MARKERS.items():
        if kind == "adversative" and marker in text_lower:
            return "K"

    # R — Resolution: causal/conclusion markers
    for cue in _RESOLUTION_CUES:
        if cue in text_lower:
            return "R"

    # E — Evidence: citation/example cues
    for cue in _EVIDENCE_CUES:
        if cue in text_lower:
            return "E"

    # C — Claim: explicit claim language
    for cue in _CLAIM_CUES:
        if cue in text_lower:
            return "C"

    # N — Neutral (background, elaboration)
    return "N"


def _build_move_sequence(doc: TextDoc) -> list[str]:
    """Return the rhetorical move label for each sentence in the document."""
    return [_tag_move(s) for s in doc.sentences]


# ── Standalone feature ────────────────────────────────────────────────────────


def extract_tier9_standalone(doc: TextDoc) -> dict[str, float]:
    """
    structural_centrist_penalty: how much the submission's move sequence
    resembles the repetitive, low-diversity AI pattern (Q→C→E cycles).

    Metric: 1 − (unique_bigrams / total_bigrams)
      Low diversity (few unique transitions) → high penalty → score near 1.0
      High diversity (many unique transitions) → low penalty → score near 0.0
    """
    if _ff.text_v3():
        return {"structural_centrist_penalty": _structural_repetition_v3(doc)}
    moves = _build_move_sequence(doc)
    if len(moves) < 3:
        return {"structural_centrist_penalty": 0.5}

    bigrams = list(zip(moves, moves[1:], strict=False))
    unique_ratio = len(set(bigrams)) / max(len(bigrams), 1)
    # Low unique_ratio (repetitive Q→C→E) → high centrist_penalty
    centrist_penalty = float(np.clip(1.0 - unique_ratio, 0.0, 1.0))
    return {"structural_centrist_penalty": centrist_penalty}


# ── FEATURE_SET=3: argument steps, by whole words ────────────────────────────
#
# structural_centrist_penalty under FEATURE_SET=3 reads how predictable the
# writer's sequence of argument steps is. Each sentence is one step (Toulmin
# 1958; Swales 1990 move analysis), by cues matched as whole words and, for
# words with an everyday sense, by their role in the sentence (spaCy):
#   Q question   the sentence ends with "?"
#   K contrast   but / yet / however / although / though / whereas /
#                nevertheless / nonetheless / instead / on the other hand ...
#                joining clauses. Not "contribute", "butterfly", "enthusiastic",
#                "a while" (a noun), "but three" (= only), "as though",
#                "however great", "everyone but Sam" (= except), "not only
#                ... but" (adds), "while we were waiting" (time)
#   R conclusion therefore / thus / hence / consequently / accordingly at the
#                start of a sentence or after , ; : (not "be thus engaged"),
#                in conclusion / to sum up / as a result / for this reason ...
#   E evidence   for example / for instance / according to / such as / a
#                quotation / a scripture reference / "it is written" / "the
#                article states" ... In a paper that reads as a story a
#                quotation is its characters talking, so it is no evidence
#   C claim      I think / I believe / in my opinion / I argue / this paper argues /
#                the main point /
#                this is why / this shows / it is clear that / the main verb
#                carries should, must or ought (not a guess: "he must be tired")
#   N none of these
# (first that applies, in that order). Words inside quotation marks are someone
# else's and signal nothing; quoting a source is still evidence, by the words
# around the quotation. The value is the share of sentences
# that signal an argument step: tagged anything but N. An earlier fs3 rule
# read how predictable the order of steps was (1 minus the conditional
# entropy of the next step), but with about 70% of sentences carrying no cue
# that number mostly restated how many sentences did, and the order itself
# was no more predictable than the same steps shuffled
# (validation/habit_accuracy/comparison_check.py). The share is what the
# tagger reads exactly, and it does not rise with paper length. No reading
# (0.5) under ``MIN_MOVE_SENTENCES`` sentences or without spaCy.
MIN_MOVE_SENTENCES = 10
_CONTRAST_WORDS = frozenset(
    {"but", "yet", "however", "although", "though", "whereas", "nevertheless",
     "nonetheless", "instead", "while", "whilst", "notwithstanding"}
)  # fmt: skip
_CONTRAST_PHRASES = re.compile(
    r"\b(?:on the other hand|in contrast|by contrast|on the contrary|even so|"
    r"at the same time|despite|in spite of|albeit)\b"
    # "Unlike in Utopia, idleness here ...", not "It was unlike him to be late"
    r"|^\W*unlike\b[^;:.]*,",
    re.IGNORECASE,
)
_CONCLUDE_WORDS = frozenset({"therefore", "thus", "thusly", "hence", "consequently", "accordingly"})
_CONCLUDE_PHRASES = re.compile(
    r"\b(?:in conclusion|in summary|in sum|in short|"
    r"as a result|for this reason|it follows that|all in all)\b"
    # opening a sentence or after a pause, not "wrote notes to summarize the talk"
    r"|(?:^|[,;:]\s)\W*(?:to conclude|to sum up|to summ?ari[sz]e)\b"
    # "Because of this, ...", not "because of this storm"
    r"|\b(?:because of|due to) (?:this|that|these)(?=,| (?:i|we|you|he|she|it|they|the|many|some|"
    r"most|people)\b)"
    # "As such, ...", "and as such he ...", not "politics as such", "as such a tale"
    r"|(?:^|[,;:]\s)\W*(?:and )?as such(?=,| (?:i|we|you|he|she|it|they|the|this|these)\b)",
    re.IGNORECASE,
)
_EVIDENCE = re.compile(
    r"\b(?i:for example|for instance|in this example|according to|such as|e\.g\.|"
    r"studies show|research shows|"
    r"data (?:suggest|show)s?|evidence (?:suggests|shows)|it is written|as (?:it is )?written|"
    r"as recorded|scripture (?:states|says)|ibid|et al|"
    r"the (?:text|article|author|passage|study|report|research) (?:states|says|shows|explains|"
    r"argues|claims|suggests|describes|found|tells (?:us|the reader)|writes)|"
    # "An example of this is ...", "Another example would be ...", not "set an example"
    r"(?<!set )(?:an|another|one|a (?:good|clear|great)) example "
    r"(?:of|is|was|would|can|comes|from)|"
    r"to (?:give|name|take) (?:an?|another|one) (?:\w+ )?example|"
    # "X is evidence of Y", "Evidence of this can be seen in ...", not "There
    # was no evidence of a fire" or "the police took evidence"
    r"(?<!there )(?:is|are|was|were) (?:\w+ )?(?:evidence|proof) (?:of|that|for)|"
    r"(?:evidence|proof) (?:of|for|that) [^.;:]*?\b(?:can|may|could) be (?:seen|found))\b"
    r"|\b(?:[1-3]\s?)?[A-Z][a-z]+\.?\s+\d+:\d+"
)
#: Where a long quotation was taken out before measuring.
_LONG_QUOTATION = re.compile(GAP)
#: Verbs that hand a sentence's words or claim to a source (Hyland 1999,
#: "Academic attribution"). In the past tense everyday telling uses many of the
#: same words ("Sam explained that he was late"), so only the ones for arguing
#: and finding count there.
_REPORTS_NOW = frozenset(
    {"argues", "asserts", "claims", "contends", "maintains", "suggests", "notes", "observes",
     "states", "writes", "explains", "says", "insists", "affirms", "declares", "concludes",
     "acknowledges", "describes", "reports", "reveals", "finds", "emphasizes", "stresses",
     "highlights", "estimates", "shows", "indicates", "warns", "proposes",
     "argue", "assert", "claim", "contend", "maintain", "suggest", "note", "observe", "state",
     "write", "explain", "say", "insist", "conclude", "describe", "report", "reveal", "find",
     "emphasize", "stress", "estimate", "show", "indicate", "warn", "propose"}
)  # fmt: skip
_REPORTS_PAST = frozenset(
    {"argued", "asserted", "contended", "concluded", "observed", "noted", "wrote", "found",
     "reported", "estimated", "proposed"}
)  # fmt: skip
#: What a person says only when the claim follows: "Smith shows that" reads a
#: character's or an artist's doing as often as a source's claim.
_THING_SHOWS = frozenset({"shows", "show", "reveals", "reveal", "indicates", "indicate"})
#: Sources that are not names: people and texts cited for what they claim.
_SOURCE_NOUNS = frozenset(
    {"scholar", "scholars", "scholarship", "researcher", "researchers", "research", "scientist",
     "scientists", "expert", "experts", "critic", "critics", "historian", "historians",
     "author", "authors", "economist", "economists", "psychologist", "psychologists", "study",
     "studies", "report", "reports", "article", "articles", "survey", "surveys", "literature",
     "data", "evidence", "statistics", "findings", "results", "poll", "polls"}
)  # fmt: skip
#: "Mom says that ...": written with a capital, but no one cites her.
_FAMILY = frozenset({"mom", "mum", "dad", "mother", "father", "grandma", "grandpa", "mommy",
                     "daddy", "grandmother", "grandfather", "aunt", "uncle"})  # fmt: skip
_PICTURES = frozenset({"figure", "table", "chart", "graph", "diagram"})
_SPEAKS = (
    r"(?:says?|said|tells?|told|asks?|asked|puts? it|adds?|added|quotes?|quoted|"
    r"replies|replied|responds?|responded|remarks?|remarked|recalls?|recalled|"
    + "|".join(sorted(_REPORTS_NOW | _REPORTS_PAST | {"stated", "explained", "described"}))
    + r")"
)
_MARKS = '"\u201c\u201d'
#: A quotation counts when the sentence says who speaks ("He says, ...", "...",
#: writes Lee) or gives its page or source in brackets. Quotation marks alone
#: may set off a phrase, a title or a doubtful word.
_QUOTED_SOURCE = re.compile(
    r"\b" + _SPEAKS + r"\b(?:\s+[\w'\u2019/]+){0,4}\s*[,:]?\s*[\"\u201c]\w[^" + _MARKS + r"]{10}"
    # Ten characters before the closing mark, looked back at from the mark: reading
    # forward from every letter instead is very slow on a long line without marks.
    # not 'The "rotten apple" theory describes': the marks set off a phrase
    r"|(?<=[^" + _MARKS + r"]{10})(?:[,.!][\"\u201d]|[\"\u201d],|[\"\u201d](?!\s+[a-z]+\s+[a-z])"
    r"|[\"\u201d](?=\s+(?:he|she|they|the|an?|one|" + _SPEAKS + r")\b))"
    r"\s+(?:[\w.'\u2019]+\s+){0,3}" + _SPEAKS + r"\b"
    r"|(?<=[^" + _MARKS + r"]{10})[\"\u201d]\s*\((?:[A-Z][^()]*|p{0,2}\.?\s*\d[^()]*)\)"
)
_CLAIM = re.compile(
    r"\b(?:i (?:think|believe|argue|contend|maintain|would argue|am convinced)|"
    r"(?:this|my|our) (?:paper|essay) (?:will )?(?:argues?|contends?|maintains?|claims?)|"
    r"in my (?:opinion|view)|it is my (?:belief|opinion|view)|the main point|my point|"
    r"this is why|that is why|this (?:shows|demonstrates|proves|means|implies)|"
    r"the (?:\w+ )?(?:problem|issue|trouble|flaw|weakness) with (?:this|that|these|such)\b"
    r"[^.,;:]* is that|"
    r"(?:it is|it['\u2019]s) (?:\w+ly |very )?(?:clear|evident|obvious) that|"
    r"(?:it is|it['\u2019]s) (?:\w+ly |very )?(?:important|necessary|essential|"
    r"crucial|vital|imperative) "
    r"(?:to|that)|"
    r"(?:one|we|you) (?:can|must|may|could) (?:\w+ )?conclude)\b",
    re.IGNORECASE,
)
#: What "this", "these examples" or "that result" do in an argument.
_POINT_VERBS = frozenset(
    {"show", "shows", "demonstrate", "demonstrates", "prove", "proves", "mean", "means",
     "imply", "implies", "suggest", "suggests", "indicate", "indicates", "explain", "explains",
     "illustrate", "illustrates", "highlight", "highlights", "reveal", "reveals", "confirm",
     "confirms", "showed", "proved", "suggested", "demonstrated"}
)  # fmt: skip
_POINT_NOUNS = frozenset(
    {"example", "examples", "evidence", "data", "result", "results", "finding", "findings",
     "fact", "facts", "statistic", "statistics", "number", "numbers", "quote", "quotes",
     "quotation", "passage", "argument", "arguments", "case", "cases", "difference",
     "differences", "analysis", "comparison", "point", "points", "observation", "trend"}
)  # fmt: skip
_DEONTIC = frozenset({"should", "must", "ought"})
#: "Everyone but Sam", "nothing but trouble", "cannot but": except or only.
_BUT_EXCEPT_AFTER = frozenset(
    {"everyone", "everybody", "everything", "everywhere", "nobody", "nothing", "none",
     "nowhere", "anyone", "anybody", "anything", "all", "cannot", "else",
     "help"}  # "cannot help but"
)  # fmt: skip
_NOT_ONLY = re.compile(r"\bnot (?:only|just|merely)\b", re.IGNORECASE)
#: What takes a stretch of time: "While I slept, the cat ate" (Quirk et al.
#: 1985, 15.31: temporal "while" goes with a verb of duration).
_LASTING_VERBS = frozenset(
    {"slept", "waited", "watched", "sat", "stood", "walked", "ate", "drove", "talked",
     "played", "cooked", "rode", "swam"}
)  # fmt: skip


def _while_is_time(t) -> bool:
    """ "while" meaning "during the time that": its clause is progressive
    ("while we were eating"), has no subject ("while eating"), or tells what
    someone did for a time in the past ("while I slept")."""
    verb = t.head
    kids = list(verb.children)
    subject = any(c.dep_ in {"nsubj", "nsubjpass"} for c in kids)
    if verb.tag_ == "VBG":
        return not subject or any(c.dep_ == "aux" for c in kids)
    if verb.tag_ == "VBN" and not subject:
        return True
    return verb.lower_ in _LASTING_VERBS and verb.tag_ == "VBD"


def _contrast_token(t) -> bool:
    w = t.lower_
    if w not in _CONTRAST_WORDS or t.pos_ not in {"CCONJ", "SCONJ", "ADV"}:
        return False
    if t.dep_ not in {"cc", "mark", "advmod", "preconj"}:
        return False
    nxt = t.nbor(1) if t.i + 1 < len(t.doc) else None
    prv = t.nbor(-1) if t.i > 0 else None
    if (
        w == "but"
        and prv is not None  # "But ten minutes helps" opens on a contrast
        and t.i != t.sent.start
        and nxt is not None
        and (nxt.pos_ == "NUM" or nxt.lower_ in {"one", "few", "little"})
    ):
        return False  # "but three ways": only
    if w == "but" and prv is not None and t.i != t.sent.start:
        if prv.lower_ in _BUT_EXCEPT_AFTER:
            return False  # "everyone but Sam": except
        if _NOT_ONLY.search(t.doc[t.sent.start : t.i].text):
            return False  # "not only ... but": adds a point
    if w == "instead" and nxt is not None and nxt.lower_ == "of":
        return False  # "instead of paying": a preposition
    if w in {"while", "whilst"} and _while_is_time(t):
        return False
    if w == "yet" and nxt is not None and nxt.lower_ in {"again", "another", "more", "to"}:
        return False  # "yet again": once more
    if w == "though" and prv is not None and prv.lower_ == "as":
        return False  # "as though": manner
    if w == "however" and nxt is not None and nxt.pos_ in {"ADJ", "ADV"}:
        return False  # "however great": degree
    return True


def _then_concludes(t, sent) -> bool:
    """ "It is likely, then, that ...", "The answer, then, is ...": "then" set
    off by commas beside a present "is" or "are" (Quirk et al. 1985, 8.144).
    Not the next event ("He sat, then, after a pause, spoke") or "if ...,
    then"."""
    if t.i == sent.start or t.i + 2 >= sent.end:
        return False
    if t.nbor(-1).text != "," or t.nbor(1).text != ",":
        return False
    after = t.nbor(2)
    return (
        t.head.lower_ in {"is", "are"}
        and (after.lower_ in {"that", "to"} or after.i == t.head.i)
        and not any(u.lower_ in {"if", "when"} for u in sent.doc[sent.start : t.i])
    )


def _conclude_token(t, sent) -> bool:
    if t.lower_ == "then":
        return _then_concludes(t, sent)
    if t.lower_ not in _CONCLUDE_WORDS:
        return False
    if t.lower_ == "thus" and t.i + 1 < sent.end and t.nbor(1).lower_ == "far":
        return False  # "Thus far": until now
    if t.i == sent.start:
        return True
    if t.i + 1 < len(t.doc) and t.nbor(1).tag_ == "VBG":
        return False  # "..., thus helping them": a result inside the clause
    prv = t.nbor(-1)
    return prv.text in {",", ";", ":"} or (prv.i == sent.start and prv.is_punct)


_SUBJECTS = frozenset({"nsubj", "nsubjpass", "expl", "csubj"})
#: "So far", "So long as", "So did I", "so many", "so that": not a conclusion.
_SO_NOT_THEREFORE = frozenset(
    {"far", "long", "that", "much", "many", "few", "little", "as", "called", "on", "forth", "to",
     "too", "and", "or", "am", "is", "are", "was", "were", "do", "does", "did", "have", "has",
     "had", "can", "could", "will", "would", "should", "must", "may", "might", "be", "not"}
)  # fmt: skip
#: "She said so", "I think so", "even so", "or so", "not so".
_SO_AFTER = frozenset(
    {"say", "says", "said", "think", "thinks", "thought", "hope", "do", "does", "did", "doing",
     "even", "or", "not", "is", "are", "was", "were", "be", "ever", "more", "just", "if", "quite"}
)  # fmt: skip
_PURPOSE_MODALS = frozenset({"can", "could", "will", "would", "may", "might", "'ll", "\u2019ll"})


def _so_concludes(t, sent) -> bool:
    """ "so" meaning "therefore" (Quirk et al. 1985, 8.144, 15.49): it opens
    the sentence ("So, I left early") or a clause with its own subject and verb
    ("it rained, so we stayed in"). Not degree ("so tired that"), "so that",
    "so far", "so did I", or a purpose with no pause before it ("I ran so I
    could catch the bus")."""
    if t.lower_ != "so" or t.i + 1 >= sent.end:
        return False
    nxt = t.nbor(1)
    opening = not any(u.is_alpha and u.lower_ != "and" for u in sent.doc[sent.start : t.i])
    if opening and nxt.text == ",":
        return True
    if nxt.lower_ in _SO_NOT_THEREFORE:
        return False
    if t.dep_ == "advmod" and t.head.i > t.i and t.head.pos_ in {"ADJ", "ADV"}:
        before = sent.doc[t.i + 1 : t.head.i]
        if not any(c.dep_ in _SUBJECTS for c in before):
            return False  # "so very tired"
    if opening:
        return True
    prv = t.nbor(-1)
    if prv.lower_ in _SO_AFTER or not (prv.is_alpha or prv.text in {",", ";", ":", ")"}):
        return False
    start = t.i + 1
    if nxt.lower_ in {"instead", "rather", "after", "because", "by", "for", "in", "without"}:
        # "and so instead of fixing it, doctors ...": the clause starts after
        # the phrase
        start = next((u.i + 1 for u in sent.doc[start : sent.end] if u.text == ","), start)
    for u in sent.doc[start : min(sent.end, start + 15)]:
        if u.dep_ in _SUBJECTS and u.head.i > u.i:
            verb = u.head
            break
        if u.pos_ in {"VERB", "AUX"} or u.text in {",", ";"}:
            return False
    else:
        return False
    paused = prv.text in {",", ";", ":", ")"} or prv.lower_ == "and"
    return paused or not any(c.lower_ in _PURPOSE_MODALS for c in verb.children)


def _this_shows(sent, own) -> bool:
    """ "This may explain why ...", "These examples show ...", "These many
    examples I have given demonstrate ...": what was just said is made to prove
    a point. Not "This sign means stop"."""
    for t in own:
        if t.lower_ not in _POINT_VERBS or t.pos_ not in {"VERB", "AUX", "NOUN"}:
            continue
        for s in t.children:
            if s.dep_ != "nsubj" or s.i > t.i:
                continue
            if s.lower_ in {"this", "that", "these"} and s.tag_ == "DT":
                return True
            if s.lower_ in _POINT_NOUNS and any(
                c.lower_ in {"this", "that", "these", "those"} for c in s.children
            ):
                return True
    return False


def _names_a_source(sent, own) -> bool:
    """ "Butler describes how ...", "Scholarship asserts that ...", "Figure 1
    shows ...": a named or cited source, a reporting verb, and what it reports
    (Swales 1990, ch. 7). Not a guess or a wish about someone ("if Smith
    argues"), and not a person's doing ("Lee shows kindness")."""
    for t in own:
        w = t.lower_
        past = w in _REPORTS_PAST and t.tag_ == "VBD"
        if not (past or (w in _REPORTS_NOW and t.tag_ in {"VBZ", "VBP"})):
            continue
        kids = list(t.children)
        if any(c.dep_ == "mark" and c.lower_ in {"if", "unless"} for c in kids):
            continue
        subj = next((c for c in kids if c.dep_ == "nsubj" and c.i < t.i), None)
        if subj is None:
            continue
        near = {subj.lower_} | {c.lower_ for c in subj.children if c.dep_ in {"nmod", "compound"}}
        if near & _PICTURES and any(u.like_num for u in sent.doc[subj.left_edge.i : t.i]):
            return True
        named = subj.pos_ == "PROPN" and subj.lower_ not in _FAMILY
        source = subj.lower_ in _SOURCE_NOUNS
        if not (named or source):
            continue
        if named and w in _THING_SHOWS:
            continue
        after = sent.doc[t.i + 1 : min(sent.end, t.i + 4)]
        if any(u.lower_ in {"that", "how", "why", "what", "whether"} for u in after):
            return True
        if any(c.dep_ == "ccomp" and c.i > t.i for c in kids):
            return True
    return False


#: Moving or turning before speaking: "She walked over and said, ...".
_MOVES = frozenset(
    {"walked", "sauntered", "ran", "came", "went", "turned", "stepped", "stood", "sat",
     "leaned", "nodded", "smiled", "laughed", "sighed", "looked", "shrugged", "stopped",
     "jumped", "rushed", "grinned", "frowned"}
)  # fmt: skip


def _someone_talking(sent) -> bool:
    """The quotation is people talking in a story, not a source: he or she
    speaks in a manner ('..., he says with a grin'), or someone moves and then
    speaks ('She walked over and said, "..."')."""
    for t in sent:
        if t.lower_ not in {"says", "said", "asks", "asked", "replies", "replied", "told"}:
            continue
        if any(c.dep_ == "nsubj" and c.lower_ in {"he", "she", "i"} for c in t.children):
            nxt = sent.doc[t.i + 1 : min(sent.end, t.i + 3)]
            if len(nxt) == 2 and nxt[0].lower_ == "with" and nxt[1].lower_ in {"a", "an"}:
                return True
        if t.dep_ == "conj" and t.head.tag_ == "VBD" and t.head.lower_ in _MOVES:
            return True
    return False


def _states_a_duty(sent, own) -> bool:
    """The main verb carries should, must or ought, and "must" is not a guess
    ("He must be tired by now", ``stance_v3``'s rule for a conclusion) or one
    of two facts told about someone ("The driver must cross a desert and is
    often alone")."""
    from .stance_v3 import _must_concludes

    ids = {t.i for t in own}
    if sent.root.i not in ids:
        return False  # the sentence's verb stands inside a quotation
    kids = [c for c in sent.root.children if c.i in ids]
    told_as_fact = any(
        c.dep_ == "conj" and c.tag_ == "VBZ" and not any(g.dep_ in _SUBJECTS for g in c.children)
        for c in kids
    )
    for c in kids:
        if c.dep_ == "aux" and c.lower_ in _DEONTIC:
            if c.lower_ == "must" and told_as_fact:
                continue
            toks = {t.idx: t for t in sent.doc}
            if c.lower_ != "must" or not _must_concludes(
                sent.doc.text, c.idx, c.idx + len(c.text), toks
            ):
                return True
    return False


#: "I asked myself, "Why am I here?"", "My question is, "...?"": the writer asks.
_OWN_QUESTION = re.compile(
    r"\b(?:[Mm]y|[Oo]ur)\s+(?:\w+\s+){0,3}questions?\b"
    r"|\bI\s+(?:\w+\s+)?(?:asked?\s+myself|wonder(?:ed)?)\b"
)


def _hide(text: str, start: int, quoted: list[tuple[int, int]]) -> str:
    """``text`` (from ``start`` in the paper) with every letter that stands
    inside a quotation made an "x", so no cue can match there."""
    for a, b in quoted:
        lo, hi = max(a - start, 0), min(b - start, len(text))
        if lo < hi:
            text = text[:lo] + re.sub(r"[^\W_]|\?", "x", text[lo:hi]) + text[hi:]
    return text


def tag_move_v3(sent, story: bool = False, quoted: list[tuple[int, int]] | None = None) -> str:
    """One sentence span's argument step (see the note above). ``story``: the
    paper reads as a story, so its quotations are dialogue. ``quoted``: the
    paper's quotations (``sources_v3.quoted_ranges``); the words in them are
    someone else's, so they signal no step of the writer's."""
    if quoted is None:
        from .sources_v3 import quoted_ranges

        quoted = quoted_ranges(sent.doc.text)
    quoted = [(a, b) for a, b in quoted if a < sent.end_char and sent.start_char < b]
    text = sent.text.strip()
    if quoted:
        own_text = _hide(sent.text, sent.start_char, quoted).strip()
        own = [t for t in sent if not any(a <= t.idx < b for a, b in quoted)]
    else:
        own_text, own = text, list(sent)
    ends_on = own_text if not _OWN_QUESTION.search(own_text) else text
    if ends_on.rstrip("\"'\u201d\u2019)").endswith("?"):
        return "Q"
    if _CONTRAST_PHRASES.search(own_text) or any(_contrast_token(t) for t in own):
        return "K"
    if _CONCLUDE_PHRASES.search(own_text) or any(
        _conclude_token(t, sent) or _so_concludes(t, sent) for t in own
    ):
        return "R"
    if _EVIDENCE.search(own_text):
        return "E"
    if not story:
        # Quoting is itself the evidence step, so this reads the whole sentence.
        cited = _LONG_QUOTATION.search(text) or _QUOTED_SOURCE.search(text)
        if (cited and not _someone_talking(sent)) or _names_a_source(sent, own):
            return "E"
    if _CLAIM.search(own_text) or _this_shows(sent, own) or _states_a_duty(sent, own):
        return "C"
    return "N"


def move_sequence_v3(doc: TextDoc) -> list[str]:
    """The step of each sentence (FEATURE_SET=3); [] without spaCy."""
    from .sources_v3 import quoted_ranges, reads_as_a_story
    from .tier2 import _sentence_spans

    if doc.spacy_doc is None:
        return []
    story = reads_as_a_story(doc)
    quoted = quoted_ranges(doc.spacy_doc.text)
    return [tag_move_v3(s, story, quoted) for s in _sentence_spans(doc) if s is not None and len(s)]


def move_opportunities(doc: TextDoc) -> int:
    """fs3: sentences the step tagger read (``features/opportunity.py``)."""
    return len(move_sequence_v3(doc))


def _structural_repetition_v3(doc: TextDoc) -> float:
    """fs3: share of sentences that signal an argument step (see above)."""
    moves = move_sequence_v3(doc)
    if len(moves) < MIN_MOVE_SENTENCES:
        return 0.5
    return sum(1 for m in moves if m != "N") / len(moves)


# ── Profile extraction (for comparison at scoring time) ──────────────────────


def extract_tier9_profile(doc: TextDoc) -> dict[str, object]:
    """Extract the raw move sequence to store as a baseline profile."""
    return {"_argument_sequence_profile": _build_move_sequence(doc)}


# ── Comparison feature ────────────────────────────────────────────────────────


def compute_tier9_comparison(
    sub_profile: dict[str, object],
    baseline_profiles: dict[str, object],
) -> dict[str, float]:
    """
    argument_sequence_likelihood: mean log-likelihood of the submission's
    move sequence under the Markov transition matrix learned from baseline.

    M[i][j] = P(move_j | move_i) — estimated from baseline bigram counts
               with Laplace (add-0.1) smoothing.

    L = (1/T) Σₜ log P(mₜ | mₜ₋₁)   — mean log-prob (∈ (−∞, 0])
    score = clip(1 + L / 3, 0, 1)     — 0→1 scaling (L=0 → 1.0; L=−3 → 0.0)
    """
    # Build transition matrix from all baseline move sequences
    M = np.full((6, 6), 0.1, dtype=np.float64)  # Laplace smoothing
    for seq in baseline_profiles.get("_argument_sequence_profiles", []):
        for a, b in zip(seq, seq[1:], strict=False):
            M[_MOVE_IDX.get(a, 5)][_MOVE_IDX.get(b, 5)] += 1.0
    # Row-normalise → probability distribution
    row_sums = M.sum(axis=1, keepdims=True)
    M = M / row_sums

    sub_seq = sub_profile.get("_argument_sequence_profile", [])
    if len(sub_seq) < 2:
        return {"argument_sequence_likelihood": 0.5}

    # Mean log-probability of the submission's transition sequence
    log_probs = [
        math.log(float(M[_MOVE_IDX.get(a, 5)][_MOVE_IDX.get(b, 5)]) + 1e-9)
        for a, b in zip(sub_seq, sub_seq[1:], strict=False)
    ]
    mean_ll = float(np.mean(log_probs))  # ∈ (−∞, 0]

    # Map to [0,1]: score ≈ 1.0 when L≈0 (highly likely), ≈ 0 when L≤−3
    score = float(np.clip(1.0 + mean_ll / 3.0, 0.0, 1.0))
    return {"argument_sequence_likelihood": score}
