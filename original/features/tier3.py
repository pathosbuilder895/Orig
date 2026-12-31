"""
features/tier3.py — Tier 3: Rhetorical Fingerprint + Theological Register

Twelve features capturing the deepest layer of writing identity:
epistemic stance, source integration style, argumentation posture,
and SBTS-specific theological register.
"""

import bisect
import re
from functools import lru_cache

from ..constants import (
    ASSERTION_WORDS,
    AUTHORITY_MARKERS,
    CLAIM_MARKERS,
    CONFESSIONAL_MARKERS,
    FIRST_PERSON,
    HEDGE_WORDS,
    PERSONAL_PRONOUNS,
    SCRIPTURE_PATTERNS,
    STOP_WORDS,
    THEOLOGICAL_TERMS,
)
from . import feature_flags as _ff
from . import lexicon_v2 as _v2
from . import link_spellings as _spell
from . import misspelt_v3 as _misspelt
from . import sources_v3 as _src3
from . import stance_v3 as _stance3
from . import text_rules as _text_rules
from . import text_sources_v3 as _text3
from .once import once_per_paper
from .tier1 import TextDoc, _tokenize

# ── Helpers ──────────────────────────────────────────────────────────────────


def _per_100(count: float, word_count: int) -> float:
    if not word_count:
        return 0.0
    return count / word_count * 100


def _count_phrases(text: str, phrases: set[str]) -> int:
    """Count occurrences of a set of phrases/words in lower-cased text."""
    lower = text.lower()
    count = 0
    for phrase in phrases:
        if " " in phrase:
            count += lower.count(phrase)
        else:
            count += len(re.findall(r"\b" + re.escape(phrase) + r"\b", lower))
    return count


# ── Tier 3 extractors ────────────────────────────────────────────────────────


def epistemic_certainty_ratio(doc: TextDoc) -> float:
    """
    Assert markers / (assert + hedge markers).
    Near 1.0 = highly assertive; near 0.0 = heavily hedged.
    """
    hedges, asserts = _epistemic_counts(doc)
    total = hedges + asserts
    if total == 0:
        return 0.5  # neutral baseline
    return asserts / total


@once_per_paper
def _epistemic_counts(doc: TextDoc) -> tuple[int, int]:
    """(hedge markers, assertion markers). Shared with features/opportunity.py,
    so the mask counts what the extractor divides by under either word-list
    version (FEATURE_SET)."""
    if _ff.text_v3():
        return _epistemic_counts_v3(doc)
    if _ff.lexicon_v2():
        return len(_v2.hedge_spans(doc)), len(_v2.assertion_spans(doc))
    hedges = _count_phrases(doc.clean, HEDGE_WORDS)
    asserts = _count_phrases(doc.clean, ASSERTION_WORDS)
    return hedges, asserts


def hedging_density(doc: TextDoc) -> float:
    """Hedge markers per 100 words."""
    if _ff.text_v3():
        return _per_100(len(hedge_spans(doc)), doc.word_count)
    if _ff.lexicon_v2():
        return _per_100(len(_v2.hedge_spans(doc)), doc.word_count)
    return _per_100(_count_phrases(doc.clean, HEDGE_WORDS), doc.word_count)


def assertion_density(doc: TextDoc) -> float:
    """Strong assertion markers per 100 words."""
    if _ff.text_v3():
        return _per_100(len(assertion_spans(doc)), doc.word_count)
    if _ff.lexicon_v2():
        return _per_100(len(_v2.assertion_spans(doc)), doc.word_count)
    return _per_100(_count_phrases(doc.clean, ASSERTION_WORDS), doc.word_count)


def source_integration_style(doc: TextDoc) -> float:
    """
    Scale 0 → 1 from cite-and-move (0) to full synthesis (1).

    Heuristic:
    - Detect citation sentences (contain a reference pattern or authority marker)
    - For each citation sentence, check if the NEXT sentence provides
      commentary (≥5 content words, no citation, starts with an evaluative word)
    - cite_with_comment / max(1, citation_count) → normalized
    """
    if _ff.text_v3():
        return quotes_and_cites_share_v3(doc)
    lower = doc.clean.lower()
    sents = doc.sentences
    citation_indices, commented = _source_integration_parts(doc)

    if not citation_indices:
        # No citations detected — check if synthesis language present
        synth_markers = {
            "in other words",
            "this means",
            "what paul means",
            "the significance",
            "this implies",
            "therefore",
        }
        synth_count = _count_phrases(lower, synth_markers)
        return min(synth_count / max(1, len(sents)) * 3, 1.0)

    return len(commented) / len(citation_indices)


def _source_integration_parts(doc: TextDoc) -> tuple[list[int], list[int]]:
    """(citing sentences, citing sentences followed by the writer's own comment),
    as sentence indices in document order. source_integration_style's rule;
    shared with original/evidence.py, which quotes the second list."""
    sents = doc.sentences
    if _ff.text_v3():
        return _source_integration_parts_v3(doc)
    citation_indices = []
    for i, sent in enumerate(sents):
        has_ref = any(re.search(p, sent) for p in SCRIPTURE_PATTERNS)
        has_auth = _count_phrases(sent, set(AUTHORITY_MARKERS)) > 0
        if has_ref or has_auth:
            citation_indices.append(i)
    citing = set(citation_indices)
    commented = []
    for idx in citation_indices:
        if idx + 1 < len(sents):
            next_sent = sents[idx + 1]
            # Commentary: no citation, has evaluative/analytical words
            if (idx + 1) not in citing:
                cw = [w for w in _tokenize(next_sent) if w.lower() not in STOP_WORDS and len(w) > 3]
                if len(cw) >= 4:
                    commented.append(idx)
    return citation_indices, commented


_ADVERSATIVE_OPENERS = {
    "however",
    "nevertheless",
    "nonetheless",
    "yet",
    "but",
    "although",
    "even though",
    "while",
    "despite",
    "granted",
    "admittedly",
    "it might be objected",
    "one might argue",
    "some would argue",
    "critics contend",
    "it could be said",
    "one could argue",
}


def _opens_with_contrast(sentence: str) -> bool:
    """counter_argument_ratio's rule for one sentence: a contrast or concession
    word among its first six words. Shared with original/evidence.py.
    FEATURE_SET=3: the opening rule in _opens_with_contrast_v3."""
    if _ff.text_v3():
        return _opens_with_contrast_v3(sentence)
    first_words = " ".join(_tokenize(sentence)[:6]).lower()
    # Use word-boundary regex to avoid false positives from substring matches
    # (e.g. "but" inside "about"). Check only the first ~6 tokens.
    return any(re.search(r"\b" + re.escape(op) + r"\b", first_words) for op in _ADVERSATIVE_OPENERS)


def counter_argument_ratio(doc: TextDoc) -> float:
    """
    Adversative / concessive sentences / total sentences.
    Signals that the writer acknowledges and addresses objections.
    """
    if not doc.sentence_count:
        return 0.0
    count = sum(1 for sent in doc.sentences if _opens_with_contrast(sent))
    return count / doc.sentence_count


def claim_density(doc: TextDoc) -> float:
    """Toulmin claim/conclusion markers per 100 words."""
    if _ff.text_v3():
        return _per_100(len(claim_spans(doc)), doc.word_count)
    return _per_100(_count_phrases(doc.clean, CLAIM_MARKERS), doc.word_count)


_ENDS_IN_QUESTION = re.compile("\\?[.!?\"'\u201d\u2019]*$")

#: A question typed without its mark: a question word or not, then the verb
#: before its subject ("How can this be helpful to schools."). "Should you ..."
#: may be an if, and "Don't you go ..." an order.
_ASKS = re.compile(
    r"(?:(?:and|but|so|or|then|well|now)\s+)?(?:"
    r"(?:what|why|how|who|where|when)\s+(?:is|are|do|does|did|can|could|would|should|will|was"
    r"|were)\s+(?:the|a|you|we|it|they|this|that|i|he|she|people|there|your|our|these)\b"
    r"|(?:do|does|did|is|isn['\u2019]?t|are|can|would|wouldn['\u2019]?t|will|have)"
    r"\s+(?:you|we|it|they|this|i|he|she)\s+(?!really\s+is\b)"
    r"|don['\u2019]?t\s+you\s+(?!go\b|dare\b|ever\b|let\b))",
    re.IGNORECASE,
)


#: "What is the most important thing is that you try.": a statement after all.
_ASKS_THEN_TELLS = re.compile(
    r"\b(?:is|was|are)\s+(?:that|because|what|how|why|when|where|to|if)\b", re.IGNORECASE
)


def is_question(sentence: str) -> bool:
    """question_ratio's rule for one sentence, shared with original/evidence.py.
    FEATURE_SET=3: the mark may stand inside a closing quotation mark or have a
    stop typed after it ("at a young age?."), or be missing (``_ASKS``)."""
    if _ff.text_v3():
        s = sentence.strip()
        if _ENDS_IN_QUESTION.search(s[-8:]):
            return True
        asks = _ASKS.match(s)
        return asks is not None and not _ASKS_THEN_TELLS.search(s, asks.end())
    return sentence.strip().endswith("?")


def question_ratio(doc: TextDoc) -> float:
    """Interrogative sentences / total sentences."""
    if not doc.sentence_count:
        return 0.0
    questions = sum(1 for s in doc.sentences if is_question(s))
    return questions / doc.sentence_count


# Academic-prose imperatives
_ACADEMIC_IMPERATIVES = {
    "consider",
    "note",
    "observe",
    "recall",
    "recognize",
    "acknowledge",
    "see",
    "compare",
    "contrast",
    "examine",
    "notice",
    "imagine",
    "suppose",
    "assume",
    "grant",
    "reflect",
    "think",
    "understand",
    "distinguish",
    "apply",
    "evaluate",
    "assess",
}
# Pastoral / homiletical imperatives common in theological writing
_PASTORAL_IMPERATIVES = {
    "receive",
    "pray",
    "confess",
    "serve",
    "give",
    "seek",
    "trust",
    "follow",
    "remember",
    "read",
    "listen",
    "come",
    "go",
    "be",
    "love",
    "forgive",
    "worship",
    "ask",
    "rest",
    "rejoice",
    "repent",
    "believe",
    "obey",
    "know",
    "take",
    "keep",
    "let",
}
_IMPERATIVE_VERBS = _ACADEMIC_IMPERATIVES | _PASTORAL_IMPERATIVES


def _is_imperative(sentence: str) -> bool:
    """imperative_density's rule for one sentence: it starts with a verb from the list.

    Shared with original/evidence.py, which re-runs it to quote the sentences counted.
    FEATURE_SET=3: the rule in _is_imperative_v3."""
    if _ff.text_v3():
        return _is_imperative_v3(sentence)
    first = re.match(r"(\w+)", sentence.lstrip())
    return bool(first and first.group(1).lower() in _IMPERATIVE_VERBS)


def imperative_density(doc: TextDoc) -> float:
    """
    Imperative constructions per 100 words.
    Heuristic: sentence starts with a base-form verb (not a pronoun/article).

    Covers both academic imperatives (consider, examine, note) and the
    pastoral/homiletical register common in theological writing (pray, receive,
    confess, serve, give, seek, trust, follow, read, come, go, be).
    """
    if not doc.word_count:
        return 0.0

    count = sum(1 for sent in doc.sentences if _is_imperative(sent))
    return _per_100(count, doc.word_count)


_ROMAN_LABEL = re.compile(
    r"\b(?:part|chapter|section|book|volume|vol\.?|act|appendix|world war|table|figure|point)\s+$",
    re.I,
)


#: A pronoun with a verb joined on. "One's" and "who's" are not in the list of
#: pronouns this is checked against, so only personal ones count.
_PRONOUN_CONTRACTION = re.compile(r"([a-z]+)['\u2019](?:m|re|ve|ll|d|s)$")


_LETS_SOMEONE = re.compile(r"\s+(?:me|you|him|her|it|them|us|people|the|a|my|your)\b", re.I)


def _roman_numeral(text: str, a: int, b: int) -> bool:
    """The "I" at ``a`` is a number ("Book I", "Part I of the poem"), not the
    writer ("the best book I read", "the part I liked")."""
    label = _ROMAN_LABEL.search(text[max(0, a - 25) : a])
    if label is None:
        return False
    if label.group(0).lstrip()[:1].isupper():
        return True
    return re.match(r"\s+(?!(?:of|and|or|to)\b)[a-z]", text[b:]) is None


def pronoun_spans(doc: TextDoc, first_only: bool = False) -> list[tuple[int, int]]:
    """Use one denominator and evidence filter for personal pronoun choices."""
    from .text_rules import _TOKEN
    from .typed_words import bare_contractions

    out = []
    joined = {c.start: c.pronoun for c in bare_contractions(doc.clean) if c.pronoun}
    for m in _TOKEN.finditer(doc.clean):
        w = m.group().lower()
        head = _PRONOUN_CONTRACTION.match(w)
        if head:
            w = head.group(1)  # "I'm", "we've", "they'll": the pronoun is still there
            if w == "let" and not _LETS_SOMEONE.match(doc.clean, m.end()):
                w = "us"  # "let's" is "let us"; in "it let's me rest" it is "lets"
        if m.start() in joined:
            w = joined[m.start()]  # "im", "theyre", "lets" typed without the apostrophe
            head = True
        if w not in PERSONAL_PRONOUNS or (first_only and w not in FIRST_PERSON):
            continue
        if w == "i" and not head and _roman_numeral(doc.clean, *m.span()):
            continue
        if m.group() == "US" and not doc.clean.isupper():
            continue
        out.append(m.span())
    return out


def _personal_pronoun_count(doc: TextDoc) -> int:
    """Personal pronouns of any person. Shared with features/opportunity.py."""
    if _ff.text_v3():
        return len(pronoun_spans(doc))
    return sum(1 for w in doc.lower_words if w in PERSONAL_PRONOUNS)


def first_person_ratio(doc: TextDoc) -> float:
    """First-person pronouns / all personal pronouns."""
    all_pron = _personal_pronoun_count(doc)
    if not all_pron:
        return 0.0
    if _ff.text_v3():
        return len(pronoun_spans(doc, True)) / all_pron
    first = sum(1 for w in doc.lower_words if w in FIRST_PERSON)
    return first / all_pron


def appeal_to_authority_density(doc: TextDoc) -> float:
    """Citation and authority-appeal language per 100 words."""
    if _ff.text_v3():
        return _per_100(len(authority_spans(doc)), doc.word_count)
    return _per_100(_count_phrases(doc.clean, set(AUTHORITY_MARKERS)), doc.word_count)


def conclusion_strategy_score(doc: TextDoc) -> float:
    """
    Scale 0→1: 0 = bare summary, 1 = summary + implication + open question.

    Detects the presence of:
    - Summary markers ("in summary", "in conclusion", "to conclude", "thus", "therefore")
    - Implication markers ("this means", "therefore", "consequently", "implications")
    - Open-ended markers ("further research", "future work", "remains to be seen",
                          "question for", "invites further")
    """
    if _ff.text_v3():
        return _conclusion_strategy_v3(doc)
    lower = doc.clean.lower()
    # Only look in the last 20% of text
    cutoff = max(0, int(len(lower) * 0.8))
    conclusion_text = lower[cutoff:]

    summary_markers = {
        "in summary",
        "in conclusion",
        "to conclude",
        "to summarize",
        "thus",
        "therefore",
        "in sum",
        "in short",
        "briefly",
    }
    implication_markers = {
        "this means",
        "this implies",
        "this suggests",
        "the implication",
        "what this means",
        "consequently",
        "it follows",
        "the significance",
        "for the church",
        "for theology",
        "for ministry",
    }
    open_markers = {
        "further research",
        "future work",
        "remains to be seen",
        "question for further",
        "deserves further",
        "invites further",
        "more work is needed",
        "not yet resolved",
        "an open question",
    }

    has_summary = _count_phrases(conclusion_text, summary_markers) > 0
    has_implication = _count_phrases(conclusion_text, implication_markers) > 0
    has_open = _count_phrases(conclusion_text, open_markers) > 0

    return (int(has_summary) + int(has_implication) + int(has_open)) / 3.0


def theological_register_score(doc: TextDoc) -> float:
    """
    Density of SBTS theological vocabulary (domain-specific).
    Normalized by total word count so longer essays don't score artificially higher.
    """
    if not doc.word_count:
        return 0.0
    if _ff.text_v3():
        return min(len(theology_spans(doc)) / doc.word_count / 0.15, 1.0)
    hits = sum(1 for w in doc.lower_words if w in THEOLOGICAL_TERMS)
    # Also check for multi-word theological phrases (conservative count: each phrase = 1 hit)
    lower = doc.clean.lower()
    for marker in CONFESSIONAL_MARKERS:
        if marker in lower:
            hits += 1

    # Normalize: typical theological essay has ~3-8% theological terms
    # Cap at 0.15 raw rate → maps to 1.0
    raw_rate = hits / doc.word_count
    return min(raw_rate / 0.15, 1.0)


# ── FEATURE_SET=3: theology words and conclusion moves ───────────────────────
#
# theological_register_score counts words of Christian theology, each use.
# The list is the core of a standard glossary of theological terms (Grenz,
# Guretzki & Nordling, Pocket Dictionary of Theological Terms, 1999), minus
# words with a common everyday or political sense ("text", "passage",
# "narrative", "federal", "economic", "autonomy", "election", "kingdom",
# "ministry", "covenant", "redemption", "reconciliation", "spirit", ...) that
# made an English or history paper read as theology. Phrases are matched as
# phrases, every time they occur, and a word inside a counted phrase is not
# counted again. It is topic vocabulary: it moves when the subject of the
# assignment moves.
_THEOLOGY_WORDS = frozenset(
    """
    god gods god's christ christ's jesus jesus' christian christians christianity
    christological christology gospel gospels scripture scriptures scriptural
    bible bible's biblical theology theologies theological theologian theologians
    doctrine doctrines doctrinal sin sins sinned sinning sinful sinfulness sinner
    sinners grace atonement atoning justification justified justify justifies
    sanctification sanctified sanctify sanctifies glorification regeneration
    regenerate salvation saviour savior soteriology propitiation expiation
    imputation imputed incarnation incarnate trinity trinitarian triune
    resurrection eschatology eschatological ecclesiology ecclesial pneumatology
    hamartiology sacrament sacraments sacramental baptism baptisms baptize
    baptized baptise baptised eucharist liturgy liturgical exegesis exegetical
    exegete eisegesis hermeneutic hermeneutics hermeneutical apostle apostles
    apostolic messiah messianic repent repented repentance prayer prayers pray
    prayed praying worship worshipped worshiped church churches clergy pastor
    pastors pastoral sermon sermons preach preached preaching preacher
    righteousness unrighteousness holiness piety godliness godly ungodly
    heresy heresies heretical heretic orthodoxy crucifixion crucified
    crucify divine divinity deity heaven heavenly hell damnation angel angels
    devil satan gentile gentiles torah testament epistle epistles pentecost
    pentecostal parousia kenosis perichoresis pericope perspicuity covenantal
    ecclesiastical evangelical protestant catholic congregationalism
    cessationism continuationism hypostatic kerygmatic doxological protology
    inerrancy infallibility predestination predestined providence apostasy
    depravity creeds creed confessional
    """.split()
)
_THEOLOGY_PHRASES = (
    "holy spirit", "holy ghost", "word of god", "son of god", "kingdom of god",
    "kingdom of heaven", "body of christ", "lord's supper", "lord’s supper",
    "original sin", "means of grace", "sola scriptura", "sola fide", "sola gratia",
    "new testament", "old testament", "baptist faith and message", "by faith",
    "the lord", "our lord", "eternal life", "the cross",
)  # fmt: skip
_THEOLOGY_PHRASE_RE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(p).replace(r"\ ", r"\s+")
        for p in sorted(_THEOLOGY_PHRASES, key=len, reverse=True)
    )
    + r")\b",
    re.IGNORECASE,
)
_THEOLOGY_WORD_RE = re.compile(r"\b[A-Za-z]+(?:['’][A-Za-z]*)?")


#: "Grace" and "Christian" are also first names. A place is a person when the
#: capitalised word is given a title or a kinship word, or does what only a
#: person does. Doctrine words take verbs too ("Grace teaches us", "Grace sent
#: Paul", "Grace ran to meet the prodigal") and "Christian" is mostly an
#: adjective ("our sister Christian churches"), so those are left out. One
#: such place settles only itself. Two of them settle the word for the paper,
#: except where it is plainly the doctrine ("God's Grace", "Christian hope").
_PERSON_DOES = (
    r"(?:mailed|wrote|laughed|laughs|likes|ate|eats|drove|drives|sat|sits|slept|nodded|"
    r"shouted|whispered|grabbed|forgot|studied|studies|bought|smiled(?!\s+(?:up)?on\b))"
)
_KIN = (
    r"(?:aunt|uncle|sister|brother|cousin|friend|daughter|son|classmate|teammate|"
    r"roommate|neighbor|neighbour)"
)
#: What may follow a name but not an adjective: the end of the phrase or a verb.
_NO_NOUN_NEXT = (
    r"(?=\s*[,.;:!?)]|['\u2019]s\b|\s+(?:is|was|has|had|who|" + _PERSON_DOES[3:-1] + r")\b)"
)
_PERSON_RES = tuple(
    re.compile(p)
    for p in (
        # "Grace likes art", "Then Christian ate", not "the Christian ate" or
        # "every Christian studies" (one believer, not a name).
        r"(?P<before>[A-Za-z]+[ ])?\b(?P<name>Grace|Christian)\s+"
        r"(?:(?:never|always|often|also|then|really|just|quickly|slowly)\s+)?"
        + _PERSON_DOES
        + r"\b",
        # "Grace met Faith at school", "Grace called her mother"; "Grace met me"
        # and "Grace called Paul" may be doctrine.
        r"(?P<before>[A-Za-z]+[ ])?\b(?P<name>Grace|Christian)\s+(?:met|called)\s+"
        r"(?:[A-Z][a-z]+\s+(?:at|after|for)|(?:his|her)\s+(?:mother|mom|father|dad|friends?|"
        r"sister|brother|teacher|boss|parents?|cousin|aunt|uncle|coach))\b",
        r"\b(?:Ms|Mrs|Mr|Miss|Dr|Prof)\.?\s+(?P<name>Grace|Christian)\b",
        r"\b(?:Aunt|(?:[Mm]y|[Hh]is|[Hh]er)\s+(?i:" + _KIN + r"))\s+(?P<name>Grace)\b",
        r"\b(?:Uncle|(?:[Mm]y|[Hh]is|[Hh]er)\s+(?i:"
        + _KIN
        + r"))\s+(?P<name>Christian)"
        + _NO_NOUN_NEXT,
        r"\b(?:boy|girl|man|woman|student|kid|"
        + _KIN[3:-1]
        + r")\s+named\s+(?P<name>Grace|Christian)"
        + _NO_NOUN_NEXT,
        # "Christian Smith wrote it", not "Christian Europe" or "Christian Scholars".
        r"(?P<before>[A-Za-z]+[ ])?\b(?P<name>Christian)\s+"
        r"(?!Europe|Rome|Scripture|America|Church)[A-Z][a-z]+(?<!s)\s+" + _PERSON_DOES + r"\b",
    )
)
_ONE_BELIEVER = frozenset(
    "a an the each every any no one another this that some many most fellow early young "
    "good true faithful devout modern first new old which what your my our his her their".split()
)
#: The adjective's usual company, and the doctrine named in full.
_DOCTRINE_NEXT = re.compile(
    r"\s+(?:of\s+(?:God|Christ|the\s+Lord)\b|(?!(?:and|or|but|is|was|has|had|who|to|at|in|on|"
    r"for|with|from|as|by|did|does|will|would|could|can|may|might|never|always|also|then|"
    + _PERSON_DOES[3:-1]
    + r")\b)[a-z]+)"
)


def _name_part(word: str) -> str:
    return re.sub(r"['\u2019]s?$", "", word)


def _people_named(text: str) -> tuple[frozenset[int], frozenset[str]]:
    """Where "Grace" or "Christian" is a person's name (start offsets), and
    which of the two the paper uses as one throughout (two such places)."""
    if "Grace" not in text and "Christian" not in text:
        return frozenset(), frozenset()
    places = {
        m.start("name"): m.group("name")
        for rx in _PERSON_RES
        for m in rx.finditer(text)
        if (m.groupdict().get("before") or "").strip().lower() not in _ONE_BELIEVER
    }
    names = list(places.values())
    return frozenset(places), frozenset(n for n in names if names.count(n) >= 2)


def _used_as_a_thing(text: str, a: int, b: int) -> bool:
    """Doctrine even in a paper with a person so named: "God's Grace", "the
    Christian faith", "a Christian", "Grace of God"."""
    before = re.search(r"([A-Za-z]+(?:['\u2019]s)?)\s+$", text[max(0, a - 30) : a])
    word = before.group(1).lower().replace("\u2019", "'") if before else ""
    if word in _ONE_BELIEVER or word in {"god's", "christ's", "divine"}:
        return True
    if text[a:b] == "Christian":
        return bool(_DOCTRINE_NEXT.match(text, b))
    return bool(re.match(r"\s+(?:of\s+(?:God|Christ|the\s+Lord)|alone|abounds)\b", text[b:]))


#: Listed words that other school subjects use in their own sense: starfish
#: regenerate, Providence is a city, a pastoral is a poem, Ares is a god. They
#: count only in a paper that also uses a word from ``_ONLY_THEOLOGY``.
_OTHER_SUBJECTS = frozenset({"regenerate", "regeneration", "providence", "pastoral", "pastorals"})
_LOWER_CASE_GOD = frozenset({"god", "gods", "god's"})
#: Words with one meaning, in no need of company.
_ONLY_THEOLOGY = frozenset(
    """
    god god's christ christ's jesus jesus' christian christians christianity christology
    christological gospel gospels scripture scriptures scriptural bible bible's biblical
    theology theologies theological theologian theologians sin sins sinner sinners sinful
    atonement justification sanctification salvation incarnation trinity trinitarian
    resurrection eschatology ecclesiology sacrament sacraments baptism eucharist exegesis
    apostle apostles messiah righteousness holiness church churches pastor pastors doctrine
    doctrines predestination
    """.split()
)
#: "the cross country team", "the cross section": not the cross of Christ.
_NOT_THE_CROSS = re.compile(r"[\s-]+(?:country|section|street|street's|walk|bar|stitch)\b", re.I)
_NOT_THE_LORD = re.compile(
    r"\s+(?:of\s+the\s+(?:flies|rings|dance|manor)|mayor|chancellor)\b", re.I
)


def _is_theology_phrase(text: str, a: int, b: int) -> bool:
    """ "the Lord", not "the lord of the manor"; "the cross", not "the cross
    country team"."""
    phrase = text[a:b].lower()
    if phrase.endswith(" lord"):
        return text[b - 4] == "L" and not _NOT_THE_LORD.match(text, b)
    return phrase != "the cross" or not _NOT_THE_CROSS.match(text, b)


def theology_spans(doc) -> list[tuple[int, int]]:
    """Theology words and phrases in ``doc.clean`` (see the note above)."""
    text = doc.clean
    places, people = _people_named(text)
    spans = [
        m.span() for m in _THEOLOGY_PHRASE_RE.finditer(text) if _is_theology_phrase(text, *m.span())
    ]
    shared = []  # places of words another subject may be using
    company = bool(spans)
    taken = bytearray(len(text))
    for a, b in spans:
        taken[a:b] = b"\x01" * (b - a)
    for m in _THEOLOGY_WORD_RE.finditer(text):
        a, b = m.span()
        if any(taken[a:b]):
            continue
        w = m.group(0).lower().replace("’", "'")
        if w == "grace":
            following = text[b : b + 60]
            if re.match(r"\s+(?:periods?|notes?|marks?)\b", following, re.I):
                continue
            if text[a:b] == "Grace" and re.match(
                r"\s+(?!God\b|Christ\b|Jesus\b)[A-Z][a-z]+\b", following
            ):
                continue  # "Grace Kelly"
            if text[a:b] == "Grace" and re.match(
                r"\s+(?:said|asked|walked|signed|visited|arrived)\b", following
            ):
                continue  # this place only: some of these can be doctrine's verbs
        if a in places or (_name_part(text[a:b]) in people and not _used_as_a_thing(text, a, b)):
            continue
        if w in _THEOLOGY_WORDS or (w.endswith("'s") and w[:-2] in _THEOLOGY_WORDS):
            if w in _OTHER_SUBJECTS or (w in _LOWER_CASE_GOD and text[a] == "g"):
                shared.append((a, b))
                continue
            company = company or w in _ONLY_THEOLOGY
            spans.append((a, b))
    return sorted(spans + shared if company else spans)


# conclusion_strategy_score: how the paper ends. The conclusion is the last
# paragraph of at least ``CONCLUSION_MIN_WORDS`` words (a closing line such
# as a signature is skipped), or the last three sentences of a paper written
# as one paragraph. Three moves of a conclusion are looked for (Swales 1990;
# Yang & Allison 2003; Bunton 2005): it sums up, it draws out what follows
# (an implication, a recommendation, or an inference opened by "Thus" or
# "Therefore"), it opens a further question. The value is
# the share of the three that are there: 0, 1/3, 2/3 or 1.
CONCLUSION_MIN_WORDS = 15
#: A paragraph that is a note ("[1] This objection ...", "2. Ibid."), not prose.
_NOTE_OPEN = re.compile(r"^\s*(?:\[\d+\]|\(\d+\)|\d+[.)]\s)")
_SUMMARY_OPENERS = re.compile(
    r"(?:^|(?<=[.!?]\s)|(?<=[.!?][\"'”’]\s))[\"'“‘]?"
    r"(?:in conclusion|in summary|to sum up|to summ?ari[sz]e|in sum|overall|all in all|"
    r"in short|in brief|in the end|to conclude|to recapitulate|in a word|on the whole)\b",
    re.IGNORECASE,
)
_SUMMARY_ANYWHERE = re.compile(
    r"\b(?:(?:I|we) (?:have |may |must |shall |can )?(?:conclude|concluded)|"
    r"(?:led|bound|forced) to conclude|we (?:have )?(?:seen|shown|found)|"
    r"as (?:I|we) have (?:seen|shown|argued|noted)|this (?:paper|essay|study) has "
    r"(?:shown|argued|examined|explored|considered))\b",
    re.IGNORECASE,
)
#: A sentence that opens by drawing an inference ("Thus we perceive that
#: ...", "Therefore, ..."). Only at the start of a sentence: "and therefore an
#: impossibility" inside a clause is not a concluding move.
_INFERENCE_OPENERS = re.compile(
    r"(?:^|(?<=[.!?]\s)|(?<=[.!?][\"'\u201d\u2019]\s))"
    r"(?:thus|therefore|hence|consequently|accordingly)\b",
    re.IGNORECASE,
)
_IMPLICATION = re.compile(
    r"\b(?:(?:this|that|which|it) (?:shows|means|matters|implies|suggests|teaches)|"
    r"(?:this|that|it) is (?:important|significant|why)|"
    r"the (?:lesson|implication|implications|significance)|"
    r"so (?:we|you|I) (?:should|can|must)|it follows that|"
    r"(?:we|you|one|christians|believers|the church|students|people|everyone|"
    r"society|pastors|readers) (?:should|must|ought to|need to)\b|let us)",
    re.IGNORECASE,
)
_OPEN = re.compile(
    r"\b(?:further (?:research|study|work|inquiry|investigation|reflection)|"
    r"remains? to be (?:seen|answered|explored|determined)|i wonder|in the future|"
    r"some ?day|more (?:work|research|study) (?:is|will be) (?:needed|required)|"
    r"(?:an|one) open question|yet to be (?:answered|resolved|determined|seen)|"
    r"(?:deserves|invites|merits|warrants) (?:further|more))\b",
    re.IGNORECASE,
)


def conclusion_text(doc) -> str:
    """The paper's conclusion (see the note above), whitespace collapsed."""
    paras = [p for p in doc.paragraphs if p and p[0].strip() and not _NOTE_OPEN.match(p[0])]
    if len(paras) >= 2:
        for para in reversed(paras):
            joined = " ".join(" ".join(para).split())
            if len(joined.split()) >= CONCLUSION_MIN_WORDS:
                return joined
    return " ".join(" ".join(doc.sentences[-3:]).split())


def conclusion_moves(doc) -> tuple[bool, bool, bool]:
    """(sums up, draws out what follows, opens a further question)."""
    text = conclusion_text(doc)
    sents = _v2_split(text)
    summary = bool(_SUMMARY_OPENERS.search(text) or _SUMMARY_ANYWHERE.search(text))
    implication = bool(_IMPLICATION.search(text) or _INFERENCE_OPENERS.search(text))
    opens = bool(_OPEN.search(text)) or any(
        s.rstrip().rstrip("\"'”’)").endswith("?") for s in sents
    )
    return summary, implication, opens


def _v2_split(text: str) -> list[str]:
    from .text_rules import split_sentences

    return split_sentences(text)


def _conclusion_strategy_v3(doc) -> float:
    if not doc.word_count:
        return 0.0
    return sum(conclusion_moves(doc)) / 3.0


# ── FEATURE_SET=3 rules (fs3 only) ───────────────────────────────────────────
# Under ``feature_flags.text_v3()`` the stance, source and argument habits
# below count by the rules a reader would apply. Every function here returns
# ``(start, end)`` spans in ``TextDoc.clean`` (or decides one sentence), and the
# extractor counts exactly what it returns, so the staff evidence page can
# quote the same places. With FEATURE_SET unset, 1 or 2 none of it runs.
#
# Word classes come from the paper's own spaCy parse (``TextDoc.spacy_doc``).
# Without spaCy each rule falls back to a narrower word rule that prefers not
# counting over counting wrong.

_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_MODALS = frozenset(
    {"can", "could", "may", "might", "must", "shall", "should", "will", "would", "cannot"}
)
_DEGREE_BEFORE = frozenset({"so", "very", "too", "how", "as", "more", "most", "less", "quite"})
_PREPOSITIONS = frozenset(
    {
        "in", "at", "on", "by", "with", "from", "to", "into", "upon", "for", "of", "under",
        "over", "through", "during", "within", "without", "after", "before", "among",
    }
)  # fmt: skip


@once_per_paper
def _tokens_by_offset(doc) -> dict | None:
    """{character offset in doc.clean: spaCy token}, or None without spaCy."""
    sp = doc.spacy_doc
    if sp is None:
        return None
    return {t.idx: t for t in sp}


def _words_after(text: str, b: int, n: int) -> list[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text, b, min(len(text), b + 120))][:n]


def _words_before(text: str, a: int, n: int) -> list[str]:
    return [m.group(0).lower() for m in _WORD_RE.finditer(text, max(0, a - 120), a)][-n:]


def _next_char(text: str, b: int) -> str:
    rest = text[b:].lstrip()
    return rest[:1]


def _sentence_is_question(text: str, b: int) -> bool:
    """The sentence holding offset ``b`` ends with a question mark."""
    m = re.search(r"[.!?]", text[b:])
    return bool(m) and m.group(0) == "?"


def _past_clause(tok) -> bool:
    """The clause of ``tok`` is in the past tense (narrative, not a claim)."""
    head = tok.head
    for _ in range(4):
        if head.pos_ in {"VERB", "AUX"} or head.head is head:
            break
        head = head.head
    if head.tag_ == "VBD":
        return True
    return any(c.dep_ in {"aux", "auxpass"} and c.tag_ == "VBD" for c in head.children)


def _first_person_clause(tok) -> bool:
    """The clause of ``tok`` has the writer as subject ("I sometimes find",
    "my heart has often melted")."""
    head = tok.head
    for _ in range(4):
        if head.pos_ in {"VERB", "AUX"} or head.head is head:
            break
        head = head.head
    for c in head.children:
        if c.dep_ in {"nsubj", "nsubjpass"}:
            if c.lower_ in {"i", "we"}:
                return True
            return any(p.dep_ == "poss" and p.lower_ in {"my", "our"} for p in c.children)
    return False


def _is_passive_participle(tok) -> bool:
    """``tok`` (a verb after a modal) heads a passive: "may be altered"."""
    return tok.tag_ == "VBN" and any(c.dep_ == "auxpass" for c in tok.children)


# ── Hedges (Hyland 2005) ─────────────────────────────────────────────────────
# Hyland (Metadiscourse, 2005, appendix) lists hedges for academic writing and
# asks that "every instance should be studied in its sentential co-text": a
# hedge withholds full commitment to a proposition. So, on top of the
# FEATURE_SET=2 rules (features/lexicon_v2.py), a modal of ability, condition,
# purpose or wish, a frequency word in a past-tense narrative clause, and a
# degree word that only intensifies are not counted.

#: "could" softens a claim before these verbs ("it could be", "could mean").
_COULD_EPISTEMIC = frozenset(
    {
        "be", "have", "mean", "suggest", "indicate", "imply", "explain", "account",
        "reflect", "represent", "argue", "say", "lead", "result", "become", "prove",
        "point", "signal", "help",
    }
)  # fmt: skip
#: A passive after "may" is permission or procedure ("may be altered"), except
#: with a verb of thinking ("it may be regarded as"). "It may be said / argued /
#: objected that" introduces another's objection, not the writer's softening.
_MAY_PASSIVE_HEDGE = frozenset(
    {
        "thought", "supposed", "expected", "considered", "regarded", "seen", "described",
        "called", "termed", "doubted", "questioned",
    }
)  # fmt: skip
#: "might have seen", "could have known": what someone was able to do, a
#: counterfactual of ability (Coates 1983), not a softened claim.
_ABILITY_PARTICIPLES = frozenset(
    {"seen", "known", "heard", "perceived", "observed", "noticed", "found", "discovered",
     "foreseen", "learned", "learnt", "done", "made"}
)  # fmt: skip
#: "we may trace the causes": "may" meaning "can" with a verb of finding out.
_MAY_ABILITY_VERBS = frozenset(
    {"trace", "see", "observe", "find", "learn", "notice", "discover", "perceive", "gather",
     "infer", "add", "remark", "read", "behold", "distinguish", "collect", "judge"}
)  # fmt: skip
#: Cognition verbs: in a question ("Shall I believe ...?") they ask, not soften.
_COGNITION = frozenset(
    {"think", "believe", "feel", "felt", "suppose", "guess", "suspect", "doubt", "assume"}
)
_THINK_NOT_HEDGE = frozenset(
    {"of", "about", "how", "what", "why", "where", "who", "whom", "on", "upon", "over", "much"}
)
_WOULD_ANY_SUBJECT = frozenset({"seem", "appear", "suggest", "indicate"})
_WOULD_OPINION_SUBJECTS = frozenset({"i", "we", "one"})
_INVERTED_SUBJECTS = frozenset({"he", "she", "it", "they", "we", "i", "you", "thy", "his", "god"})
#: Hyland's verbs of supposing hedge only the writer's own claim.
_FIRST_PERSON_ONLY = frozenset(
    {"suppose", "supposes", "assume", "assumes", "assumed", "postulate", "postulates"}
)
_PURPOSE_BEFORE = frozenset(
    {"lest", "what", "whatever", "however", "howsoever", "whoever", "wherever", "whatsoever"}
)
_FREQUENCY_HEDGES = frozenset(
    {"often", "sometimes", "usually", "frequently", "generally", "typically", "mostly"}
)
_EPISTEMIC_ADJECTIVES = frozenset(
    {
        "possible", "plausible", "probable", "doubtful", "uncertain", "unclear", "likely",
        "unlikely", "apparent", "typical",
    }
)  # fmt: skip
#: "quite" intensifies as often as it softens ("quite futile"): not counted.
#: "indicate" reports evidence ("this acceptance indicates that"): it points
#: to a conclusion rather than withholding commitment from it.
_DROPPED_HEDGES = frozenset({"quite", "indicate", "indicates", "indicated"})


@once_per_paper
def hedge_spans(doc) -> list[tuple[int, int]]:
    """Softening words hedging_density counts. FEATURE_SET=3: the
    FEATURE_SET=2 spans less the uses above; otherwise lexicon_v2's spans."""
    if not _ff.text_v3():
        return _v2.hedge_spans(doc)
    text = doc.clean
    toks = _tokens_by_offset(doc)
    listed = _v2.hedge_spans(doc)
    out = [(a, b) for a, b in listed if _hedge_here(text, a, b, toks)]
    if toks is not None:  # "may at first appear strange": appear + adjective (Hyland)
        taken = {a for a, _ in out}
        for tok in doc.spacy_doc:
            if (
                tok.lower_ in _v2._APPEAR
                and tok.idx not in taken
                and tok.i + 1 < len(tok.doc)
                and tok.doc[tok.i + 1].pos_ == "ADJ"
            ):
                out.append((tok.idx, tok.idx + len(tok.text)))
    # Fifth round: "some" loosening a number ("some fifty years"), an
    # approximator (Hyland 2005; decision 1 of 2026-12-08).
    taken = {a for a, _ in out}
    out += [(a, b) for a, b in _stance3.approximator_spans(text) if a not in taken]
    out += [(a, b) for a, b in _stance3.compromiser_spans(text, toks) if a not in taken]
    out += [(a, b) for a, b in _stance3.not_sure_spans(text) if a not in taken]
    # "Luther seemed to be winning": the writer's own softening in an essay; in
    # a story it is how someone looked.
    seemed = [
        (a, b)
        for a, b in listed
        if text[a:b].lower() == "seemed"
        and re.match(r"\s+to\s+(?!(?:me|us|him|her|them|myself|the|a|an)\b)[a-z]", text[b:])
        and not any(a == x for x, _ in out)
    ]
    if (
        toks is not None
        and seemed
        and not _src3.reads_as_a_story(doc)
        and not _told_in_first_person(doc)
    ):
        out += seemed
    # Third round (features/stance_v3.py): senses that are not epistemic.
    out = [(a, b) for a, b in out if not _stance3.hedge_rejected(text, a, b, toks)]
    return sorted(out + _misspelled_hedges(text, toks))


def _misspelled_hedges(text: str, toks) -> list[tuple[int, int]]:
    """ "probally", "mabey", "I belive": judged by the same rules, spelled right."""
    out = []
    for spelled, a, b, word in _spell.each_respelled(text, _v2.HEDGE_ADVERBS_V2 | {"believe"}):
        fixed, there = spelled.text, spelled.tokens(toks)
        # The parser cannot tell what a misspelled word is: an adverb is one.
        if (
            _v2._is_hedge(fixed, a, b, word, {a: ("RB", "ADV")})
            and _hedge_here(fixed, a, b, there)
            and not _stance3.hedge_rejected(fixed, a, b, there)
        ):
            out.append(spelled.back(a, b))
    return out


#: What happens to someone unasked: "may be hurt" cannot be a permission.
_HARMED = frozenset(
    {"hurt", "harmed", "damaged", "killed", "injured", "lost", "destroyed", "forgotten",
     "misunderstood", "missed", "affected", "confused", "threatened", "disappointed",
     "surprised", "fooled", "bitten", "stolen", "caused"}
)  # fmt: skip


#: "I made myself worse, that I might not be blamed": after a pause or a
#: thing named, "that" with a pronoun and "may" says what it was for.
_PURPOSE_THAT = re.compile(
    r"([\w'\u2019]+)?([,;:?]?)\s+(that),?\s+(?:(?:i|we|you|ye|he|she|it|they|the\s+next)\s+)$",
    re.IGNORECASE,
)


def _that_for_a_purpose(text: str, a: int, toks) -> bool:
    """ "..., that it may praise Thee": purpose, not doubt (Quirk et al. 1985,
    15.48), unless a verb or adjective before "that" reports a claim."""
    m = _PURPOSE_THAT.search(text[max(0, a - 80) : a])
    if m is None:
        return False
    if m.group(2):
        return True
    before = toks.get(max(0, a - 80) + m.start(1)) if toks is not None and m.group(1) else None
    return before is not None and before.pos_ in {"NOUN", "PROPN", "PRON"}


def _that_governs(tok) -> bool:
    """A "that" shortly before the modal ``tok`` opens its clause. "That might
    not have happened", "in that room, the tragedy might": it does not.
    True without a parse, as the plain word rule has it."""
    if tok is None:
        return True
    for t in tok.doc[max(tok.sent.start, tok.i - 8) : tok.i]:
        if t.lower_ == "that" and not (
            t.dep_ == "det" or (t.tag_ == "DT" and t.dep_ in _SUBJECT_DEPS and t.head == tok.head)
        ):
            return True
    return False


#: "may perhaps", "may, possibly,": the word beside it says it is a doubt.
_MAY_DOUBTED = re.compile(r",?\s+(?:not\s+)?(?:perhaps|possibly|conceivably)\b", re.IGNORECASE)

_DOUBT_BEFORE = re.compile(r"\b(?:perhaps|possibly|conceivably),?\s+$", re.IGNORECASE)


#: Subjects a student gives a clause, with or without the apostrophe.
_CLAUSE_PRONOUNS = frozenset(
    {"i", "we", "you", "he", "she", "it", "they", "there", "this", "these", "those", "im", "its",
     "thats", "theyre", "youre", "theres", "ive", "i'm", "it's", "that's", "they're", "you're",
     "there's", "he's", "she's", "we're", "i've", "we've", "everyone", "everybody", "people",
     "i\u2019m", "it\u2019s", "that\u2019s", "they\u2019re", "you\u2019re", "there\u2019s",
     "he\u2019s", "she\u2019s", "we\u2019re", "i\u2019ve", "we\u2019ve"}
)  # fmt: skip


def _own_subject_after(verb, tok) -> bool:
    """``verb`` heads a clause after ``tok`` with a subject of its own."""
    return any(c.dep_ in _SUBJECT_DEPS and c.i > tok.i for c in verb.children)


def _hedge_here(text: str, a: int, b: int, toks) -> bool:
    w = text[a:b].lower().replace("’", "'")
    tok = toks.get(a) if toks is not None else None
    if " " in w:
        if w == "in general" and tok is not None and tok.head.pos_ in {"NOUN", "PRON"}:
            return False  # "human activity in general": as a whole
        return True  # Hyland's phrases ("in my view", "it is possible that")
    before = _words_before(text, a, 3)
    after = _words_after(text, b, 3)
    if w in {"could", "might", "may"} and after[:1] == ["of"]:
        after = ["have", *after[1:]]  # "that could of been a boat"
    prev = before[-1] if before else ""
    nxt = after[0] if after else ""
    if w in _DROPPED_HEDGES:
        return False
    if w in {"could", "couldn't"}:
        if w == "couldn't" or nxt in {"not", "never", "hardly", "scarcely"}:
            return False  # "could not": inability
        if _sentence_is_question(text, b) or "than" in before[-2:] or "as" in before[-2:]:
            return False
        rest = [x for x in after if not x.endswith("ly") and x not in {"well", "also"}]
        if rest[:1] == ["have"] and prev in {"it", "this", "that"}:
            return True  # "it could have come from the jar": a possible cause
        if len(rest) >= 2 and rest[0] == "have" and rest[1] != "been":
            return False  # "could have mastered me": was able to, not softening
        if tok is not None and _is_passive_participle(tok.head):
            return tok.head.lower_ in _MAY_PASSIVE_HEDGE  # "could be obtained": ability
        return bool(rest) and rest[0] in _COULD_EPISTEMIC
    if w in {"would", "wouldn't"}:
        if nxt in _WOULD_ANY_SUBJECT:
            return True  # "it would seem"
        return prev in _WOULD_OPINION_SUBJECTS  # "I would argue", not "they would say"
    if w in {"may", "might"}:
        if _v2._at_sentence_start(text, a) or _sentence_is_question(text, b):
            return False  # "May He stir us": a wish; "May I ...?": a request
        if re.search(r"\bhow\b", re.split(r"[,;:.!?]", text[max(0, a - 160) : a])[-1], re.I):
            return False  # "how much richer it might have been": exclamation
        if len(after) >= 2 and after[0] == "have" and after[1] in _ABILITY_PARTICIPLES:
            return False  # "any one might have seen": could have, not softening
        if w == "may" and prev in {"we", "i", "you", "ye"} and nxt in _MAY_ABILITY_VERBS:
            return False  # "we may trace some of the causes": we can
        if w == "may" and prev in {"you", "ye", "thou"}:
            return False  # "You may bury the frail tenement ..., but": permission, concession
        if re.search(
            r"\b(?:through|by|in|into|with|from|to)\s+(?:which|whom)\b",
            text[max(0, a - 80) : a].split(",")[-1],
            re.I,
        ):
            return False  # "a gateway through which the peoples may pass": can
        if (
            tok is not None
            and tok.head.dep_ == "advcl"
            and any(c.dep_ == "mark" and c.lower_ in {"that", "lest"} for c in tok.head.children)
        ):
            return False  # "that the name of saint may be synonymous": purpose
        nxt_raw = text[b:].lstrip()
        if w == "may" and (nxt in _INVERTED_SUBJECTS or nxt_raw[:1].isupper()):
            return False  # "And may He stir us": a wish, subject after the modal
        # Inside this sentence only: a "that" ending the one before ("... a clue
        # that seems impossible. Some readers might say") says nothing here.
        start = max(text.rfind(end, 0, a) + 1 for end in (". ", "! ", "? ", "\n"))
        wider = _words_before(text[start:], a - start, 5)
        if _stance3.CONTENT_NOUN_THAT.search(text[start:a]):
            return True  # "the fact that there may not be life out there"
        if w == "may" and tok is not None and tok.head.lower_ in _HARMED:
            return True  # "They may be hurt by oil": a possibility, not a permission
        reported = not _that_for_a_purpose(text, a, toks) and (
            _stance3.reported_claim(tok) or not _that_governs(tok)
        )  # "These results suggest that it may help"
        if (
            any(x in _PURPOSE_BEFORE for x in wider)
            or ("that" in wider and not reported)
            or "as" in before[-2:]
        ):
            return False  # purpose, wish or concession: "that all the world may see",
            # "however disgraceful it may be", "as we may think proper"
        if w == "may" and re.match(r"\s*,?\s+(?:at any time|from time to time)\b", text[b:], re.I):
            return False  # "he may at any time convene them": permission
        if w == "may" and (
            _MAY_DOUBTED.match(text, b) or _DOUBT_BEFORE.search(text[max(0, a - 20) : a])
        ):
            return True  # "It may perhaps be asked": in doubt, not allowed
        if w == "may":
            if tok is not None:
                head = tok.head
                if _is_passive_participle(head):
                    return head.text.lower() in _MAY_PASSIVE_HEDGE
            else:
                m = re.match(r"\s+(?:\w+ly\s+)*be\s+(?:\w+ly\s+)*(\w+(?:ed|en))\b", text[b:])
                if m:
                    return m.group(1).lower() in _MAY_PASSIVE_HEDGE
        return True
    if w in _FREQUENCY_HEDGES:
        if prev in _DEGREE_BEFORE:
            return False  # "very often": emphasis
        if tok is not None and _past_clause(tok):
            return False  # "we sometimes faltered": what happened, not a claim
        if tok is not None and _first_person_clause(tok):
            return False  # "My heart has often melted": the writer's own life
        if tok is None and prev in {"i", "we"}:
            return False
        return True
    if w in {"almost", "nearly"}:
        if tok is not None and tok.head.i > tok.i and tok.head.tag_ in {"VBD", "VBN"}:
            return False  # "I almost agreed with him", "having nearly reached": it happened
        if tok is None and nxt.endswith("ed"):
            return False
        return nxt not in _PREPOSITIONS  # "almost in the very moments": emphasis
    if w == "possible" and prev == "if":
        return False  # "endeavour, if possible, to find": a condition, not a softened claim
    if w == "possibly":
        return prev not in _MODALS and prev not in {"not", "can't", "couldn't", "cannot"}
    if w in _EPISTEMIC_ADJECTIVES:
        if tok is not None and tok.pos_ == "ADV":
            return True  # "will likely"
        return nxt in {"that", "to", "whether", "if"}  # "it is possible that"
    if w in {"feel", "felt"}:
        if nxt == "like" and len(after) > 1:
            # "I feel like we should": as "I feel that"; not "felt like a king"
            return after[1] in _CLAUSE_PRONOUNS or any(
                c.dep_ in {"ccomp", "advcl"} and c.i > tok.i + 1 and _own_subject_after(c, tok)
                for c in (tok.children if tok is not None else ())
            )
        if tok is not None:  # Hyland: "I feel that ...": a clause follows
            if nxt == "that":
                return True
            follows = tok.doc[tok.i + 1] if tok.i + 1 < len(tok.doc) else None
            if follows is not None and follows.dep_ in {"acomp", "advmod"} | (
                {"oprd"} if follows.pos_ == "ADJ" else set()
            ):
                return False  # "I feel very sad, and I told her": how someone is
            if follows is not None and follows.pos_ == "ADV" and nxt in _DEGREE_BEFORE | {"really"}:
                return False
            return any(c.dep_ == "ccomp" for c in tok.children)
        return nxt == "that"  # not "I felt a degree of freedom", "I felt cold"
    if w == "rather":  # Hyland: "rather" softens only a following adjective or adverb
        return (
            tok is not None
            and tok.i + 1 < len(tok.doc)
            and tok.doc[tok.i + 1].pos_ in {"ADJ", "ADV"}
        )
    if w in _v2._APPEAR | {"seem", "seems", "seemed"}:
        if before[-2:] and before[-1] in {"may", "might"} and "as" in before:
            return False  # "Strange as it may seem": a concession
        if after[:2] in (["to", "him"], ["to", "her"], ["to", "them"]):
            return False  # "did the institution seem to him": a character's view
    if w in {"seemed", "appeared"}:
        return prev in {"it", "there", "this", "that"}  # not a character's look in a story
    if w in _COGNITION and _sentence_is_question(text, b):
        return False  # "Shall I believe that ...?": a question, not a softened claim
    if w in {"suggested", "indicated"} and nxt == "by":
        return False  # "the lessons suggested by the passages": prompted
    if w in _v2.HEDGE_VERBS_V2 and tok is not None and _is_passive_participle(tok):
        return False  # "reasons have been suggested": proposed, not softened
    if w in _FIRST_PERSON_ONLY:
        return prev in {"i", "we", "us", "one"}  # "which supposes that": not the writer
    if w == "think":
        return nxt not in _THINK_NOT_HEDGE  # "when I think how men go": consider
    if w == "doubt" and ("impossible" in before or prev in {"not", "cannot", "never"}):
        return False  # "It is impossible to doubt that": certainty
    if (
        w in {"believe", "think"}
        and prev == "i"
        and len(before) >= 2
        and before[-2] in {"what", "which"}
    ):
        return False  # "what I believe": the writer's conviction, not a softener
    if w == "doubt" and tok is not None:
        return tok.pos_ == "VERB"
    return True


# ── Boosters (Hyland 2005) ───────────────────────────────────────────────────
# Hyland's boosters signal the writer's certainty in a proposition. "must"
# counts only in its epistemic sense (Hyland: "must (possibility)"; Coates
# 1983: a conclusion drawn, typically "must have been", "there must be", or a
# stative verb), never as duty ("we must pray", "must be read in"). A degree
# word ("absolutely false") is not a booster, and a manner adverb ("defines it
# clearly", "so clearly as") says how something is done, not how sure the
# writer is.


@once_per_paper
def assertion_spans(doc) -> list[tuple[int, int]]:
    """Confident-statement words assertion_density counts. FEATURE_SET=3: the
    rules above; otherwise lexicon_v2's spans."""
    if not _ff.text_v3():
        return _v2.assertion_spans(doc)
    # Eighth round (features/stance_v3.py): a whitelist of unmistakable forms.
    text, toks = doc.clean, _tokens_by_offset(doc)
    out = _stance3.booster_spans(text, toks)
    for spelled, a, b, _ in _spell.each_respelled(text, _stance3._STANCE_ADVERBS):
        # "definetly", "defintly": two letters more at most, so that the words
        # after it keep their places in the parse.
        if len(spelled.text) - len(text) <= 2 and _stance3.adverb_asserts(
            spelled.text, a, b, spelled.tokens(toks)
        ):
            out.append(spelled.back(a, b))
    return sorted(out)


def _epistemic_counts_v3(doc) -> tuple[int, int]:
    return len(hedge_spans(doc)), len(assertion_spans(doc))


# ── Claim and conclusion markers ─────────────────────────────────────────────
# Halliday & Hasan (1976, ch. 5) separate the causal conjunctive "thus" /
# "hence" ("as a result") from the same words meaning "in this way" or "from
# here", which do not link a conclusion to what came before.

_THUS_DEGREE = frozenset({"far", "much", "early", "long", "little", "soon", "late", "low"})


@once_per_paper
def claim_spans(doc) -> list[tuple[int, int]]:
    """Claim markers claim_density counts under FEATURE_SET=3."""
    spelled = _spell.respell(doc.clean)
    text = spelled.text
    toks = spelled.tokens(_tokens_by_offset(doc))
    out = [
        (a, b)
        for a, b, p in _v2._longest_first(text, CLAIM_MARKERS)
        if _claim_here(text, a, b, p, toks)
    ]

    quoted = _src3.quoted_ranges(doc.clean)

    def add(a: int, b: int) -> None:
        at = spelled.back(a, b)[0]
        if not any(a < d and c < b for c, d in out) and not any(c <= at < d for c, d in quoted):
            out.append((a, b))

    for m in _CLAIM_FRAME.finditer(text):
        a, b = m.span()
        if _introduces_clause(text, b, toks) and not _src3.imagined_or_quoted(
            doc.clean, spelled.back(a, b)[0], toks.get(a) if toks is not None else None
        ):
            add(a, b)
    for m in _CLOSING_CLAIM.finditer(text):
        add(*m.span(m.lastindex))
    for m in _TAKES_A_SIDE.finditer(text):
        a, b = m.span()
        if not _NOT_CLAIMED_BEFORE.search(text[max(0, a - 20) : a]) and not _sentence_is_question(
            text, b
        ):
            add(a, b)
    return sorted(spelled.back(a, b) for a, b in out)


#: "In conclusion the plan works", "That is why I agree", "The conclusion is
#: that ...", "That right there proves that ...", "This explains how ...": what
#: the paper has come to, with or without the comma.
_CLOSING_CLAIM = re.compile(
    r"(?:(?<=[.!?]\s)|(?<=[.!?][\"\u201d\x94]\s)|(?<=\n)|^)\s{0,4}(?:(?:so|and|but),?\s{1,4})?"
    r"((?:in\s+conclusion|to\s+conclude|all\s+in\s+all)(?!\s+(?:to|of)\b)"
    r"|for\s+(?:(?:all|both)\s+(?:of\s+)?)?these\s+reasons?"
    r"|(?:the|my)\s+conclusion\s+is(?!\s+(?:not|in|at|on)\b)"
    r"|that\s+(?:(?:right\s+there|alone|just|also|really|clearly)\s+)?(?:shows?|proves?|"
    r"demonstrates?|suggests?|means?)(?=\s+(?:that|how|why|you|we|they|it|there|the|i)\b)"
    r"|(?:this|that)\s+(?:(?:just|also|really|clearly)\s+)?(?:explains?|shows?|proves?)"
    r"(?=\s+(?:how|why)\b))(?![\w'\u2019])"
    r"|(?<![\w'\u2019])(?<!perhaps\s)(?<!maybe\s)(?<!probably\s)(?<!\bon\s)"
    r"((?:that\s+is|that['\u2019]?s|this\s+is)\s+why)(?=\s+[a-z])",
    re.IGNORECASE,
)
#: "I agree with the plan because ...", "I disagree": the writer takes a side.
#: "I think", "I believe" and "in my opinion" are left out: they are counted as
#: softening words, and the hand key reads them as opinion, not as claim markers
#: (validation/habit_answer_key, 2026-12-22).
_TAKES_A_SIDE = re.compile(
    r"(?<![\w'\u2019])i\s+(?:(?:strongly|completely|totally|fully|definitely|also|still|really|would|have\s+to|do|"
    r"do\s+not|don['\u2019]?t)\s+){0,2}(?:agree|disagree)"
    r"(?=\s+(?:with|that|because)\b|\s*[.,])",
    re.IGNORECASE,
)
#: Before "I agree": a question, a condition or a time, where no side is taken.
_NOT_CLAIMED_BEFORE = re.compile(
    r"\b(?:what|which|how|than|as|when|whenever|if|where|who|until|before|while|unless|whether|"
    r"do|did|should|would|can|things?|everything|anything|something)\s+$",
    re.IGNORECASE,
)


#: The same announcing frames as the marker list ("this shows", "the evidence
#: shows", "I argue"), with their nouns, numbers and verbs filled in: the
#: writer's own paper or the evidence just given, and a verb that draws a
#: conclusion from it. Hyland (2005) calls the first kind frame markers.
#: "The study shows" is left out: that study is usually someone else's.
_CONCLUDING = (
    "argues?|shows?|suggests?|indicates?|demonstrates?|proves?|implies|imply|means?|"
    "reveals?|confirms?|contends?|claims?|maintains?"
)
_CLAIM_FRAME = re.compile(
    r"(?<![\w'\u2019])(?:"
    r"(?:this|these|my|our)\s+(?:[a-z]+\s+)?"
    r"(?:paper|essay|article|report|thesis|analysis|stud(?:y|ies)|research|experiments?|"
    r"results?|findings?|data|evidence|figures|numbers|facts?|examples?|patterns?)"
    r"|the\s+(?:evidence|data|results|findings|facts|numbers|figures)"
    r"|this|these|all\s+of\s+this|(?<=,\s)which"
    r")\s+(?:(?:clearly|also|therefore|strongly|all|will|would|may|might)\s+)?"
    r"(?:" + _CONCLUDING + r")(?![\w'\u2019])"
    r"|(?:(?<=[.!?]\s)|(?<=\n)|^)(?:for\s+(?:this|that|these)\s+reasons?|in\s+conclusion|to\s+conclude|in\s+summary|to\s+sum\s+up|all\s+in\s+all)(?=\s*,)"
    r"|(?<![\w'\u2019])(?:i|we)\s+(?:(?:will|would|shall)\s+)?"
    r"(?:argue|contend|submit|maintain|conclude|claim)(?![\w'\u2019])",
    re.IGNORECASE,
)


def _introduces_clause(text: str, b: int, toks) -> bool:
    """A statement follows: "that ...", or a clause with its own verb."""
    if text[b : b + 1] == ",":
        return True  # "In conclusion, ..."
    after = _words_after(text, b, 1)
    if after[:1] == ["that"]:
        return True
    if toks is None:
        return False
    verb = next((toks[i] for i in range(b - 1, max(-1, b - 16), -1) if i in toks), None)
    return verb is not None and any(c.dep_ == "ccomp" and c.i > verb.i for c in verb.children)


def _claim_here(text: str, a: int, b: int, phrase: str, toks) -> bool:
    before = _words_before(text, a, 2)
    prev = before[-1] if before else ""
    after = _words_after(text, b, 1)
    nxt = after[0] if after else ""
    tight = text[b : b + 1]  # the character right after the marker
    if phrase == "thus":
        if tight in ".!?;:," and not _v2._at_sentence_start(text, a) and prev not in {"and", "but"}:
            return False  # "Let him rejoice even thus!", "When left thus,": in this way
        if nxt in _THUS_DEGREE:
            return False  # "thus far", "thus early"
        tok = toks.get(a) if toks is not None else None
        if tok is not None and _past_clause(tok) and not _v2._at_sentence_start(text, a):
            return False  # "and thus ended her life": by that means, in a narrative
        if tok is not None and tok.i + 1 < len(tok.doc):
            nt = tok.doc[tok.i + 1]
            if nt.tag_ == "VBN" or (nt.pos_ == "ADV" and nt.lower_.endswith("ly")):
                return False  # "thus recited", "thus unexpectedly"
            if nt.pos_ == "ADP" and not _v2._after_pause(text, a) and prev != "and":
                return False  # "honouring God's will thus in everything"
        elif tok is None and (nxt.endswith("ly") or nxt.endswith("ed")):
            return False
        return True
    if phrase == "hence":
        if tight in ".!?;:," and not _v2._at_sentence_start(text, a):
            return False  # "half a century hence.": from now
        return nxt not in {"from", "forth", "forward", "away"} and prev != "from"
    if phrase in {"this means", "which means"}:
        return prev not in {"by", "if", "what"}  # "by this means": by this method
    if phrase == "i submit":
        return nxt == "that" or tight == ","
    return True


# ── Appeals to an outside source ─────────────────────────────────────────────
# A reporting verb attributes a claim to a source only when its subject is a
# person, a named work or a source ("Aristotle observes", "the Confession
# states", "scholars argue"): Hyland (1999, "Academic attribution") and
# Swales (1990) on reporting verbs. "States" the noun, "It suggests", and
# "according to" meaning "in keeping with" ("administered according to the
# Gospel", "according to his kind") are not appeals.

_REPORTING_VERBS = frozenset(
    {
        "argues", "asserts", "claims", "contends", "maintains", "suggests", "notes",
        "observes", "states", "writes", "explains", "demonstrates", "says", "insists",
        "affirms", "teaches", "declares", "concludes", "acknowledges", "believes",
        "points",  # only in "points out"
    }
)  # fmt: skip
_REPORTING_PLURAL = frozenset(
    {
        "argue", "assert", "claim", "contend", "maintain", "suggest", "note", "observe",
        "state", "write", "explain", "demonstrate", "say", "insist", "affirm", "teach",
        "declare", "conclude", "acknowledge", "agree", "point",
    }
)  # fmt: skip
SOURCE_NOUNS = frozenset(
    {
        "author", "authors", "writer", "writers", "scholar", "scholars", "historian",
        "historians", "theologian", "theologians", "scientist", "scientists",
        "researcher", "researchers", "expert", "experts", "critic", "critics",
        "commentator", "commentators", "philosopher", "philosophers", "study",
        "studies", "research", "report", "article", "book", "text", "bible",
        "scripture", "scriptures", "gospel", "passage", "verse", "apostle", "prophet",
        "psalmist", "evangelist", "confession", "catechism", "creed", "council",
        "father", "fathers", "reformer", "reformers", "narrator", "poet", "essay",
        "letter", "epistle", "survey", "source", "document",
    }
)  # fmt: skip
_PERSON_PRONOUNS = frozenset({"he", "she"})
_POSSESSIVES = frozenset(
    {"his", "her", "its", "their", "thy", "thine", "my", "our", "your", "whose"}
)
_AUTHORITY_FIXED = (
    "as argued by", "as noted by", "as stated by", "as observed by", "as suggested by",
    "ibid", "op cit", "op. cit.", "see also",
)  # fmt: skip


def authority_opportunities(doc) -> int:
    """FEATURE_SET=3: the chances a paper gives appeal_to_authority_density,
    its words, or none at all when the paper reads as a story
    (``sources_v3.reads_as_a_story``): then the habit is not measured, and
    ``features/opportunity.py`` reports it unmeasured."""
    return 0 if _src3.reads_as_a_story(doc) else doc.word_count


@once_per_paper
def authority_spans(doc) -> list[tuple[int, int]]:
    """Appeals to an outside source appeal_to_authority_density counts under
    FEATURE_SET=3. A paper that reads as a story has none: its "X says" are
    its characters speaking (``sources_v3.reads_as_a_story``). Elsewhere a
    speaker inside the story the paper tells, or a character of the work it
    discusses, is left out here only (rules below); source_integration_style
    reads ``_authority_places`` unchanged."""
    if _src3.reads_as_a_story(doc):
        return []  # a story's characters speak; the habit is not measured here
    places = _authority_places(doc)
    toks = _tokens_by_offset(doc)
    if toks is None or not places:
        return [(a, b) for a, b, _ in places]
    text = doc.clean
    narrated: list[bool] = []  # computed once, when first needed
    characters: dict[str, bool] = {}
    n_tags, speakers = _src3.dialogue_speakers(text)
    story = n_tags >= _src3._MIN_DIALOGUE_TAGS
    out = []
    for a, b, _ in places:
        if story and _src3.in_a_turn_of_speech(text, a):
            continue  # "..., in the words of Aslan ...," Susan said: a character speaking
        tok = toks.get(a)
        subj = _src3.nearest_subject(tok) if tok is not None and tok.pos_ == "VERB" else None
        if subj is not None:
            if _thing_before_verb(subj, tok):
                continue  # "for Dinétah, the existence of capitalism ... suggests"
            if _bare_name(subj):
                if story and subj.text in speakers:
                    continue  # a speaker in the story's own dialogue ("..., said Tommen")
                if _dialogue_tag(text, b, tok, subj):
                    if not narrated:
                        narrated.append(_told_in_first_person(doc))
                    if narrated[0]:
                        continue  # "When I was fifty yards off, Jim says: “Dah you goes”"
                if subj.text not in characters:
                    characters[subj.text] = _character_of_the_work(doc.spacy_doc, subj.text)
                if characters[subj.text]:
                    continue  # "Chanticleer claims that “I am so ful of joy”"
        out.append((a, b))
    return out


# ── Speakers inside the work (appeal to authority only) ──────────────────────
# A citation brings in a source the writer uses as evidence (Swales 1990,
# ch. 7; Hyland 1999). A character speaking in the story a paper tells, or in
# the novel, poem or film a paper discusses, is part of what the paper is
# about, not a source. Three simple rules, precision first; each applies only
# to a subject that is a bare name: one capitalised name with no first name,
# title, hyphen or other name part ("Jim", "Chanticleer"; not "Mr. Wright",
# "Sainte-Beuve", "Elon Musk").
#  1. A dialogue tag in a story told in the first person: "says" or "said"
#     right next to a quotation, in a paper whose own narration (outside
#     quotation marks) has "I" as the subject of a past-tense verb at least
#     10 times per 1,000 words ("When I was fifty yards off, Jim says: “Dah
#     you goes”").
#  2. A character of the work under discussion: a bare name that nowhere in
#     the paper carries a first name or a title, and that somewhere is
#     joined by "and" to another name as the subject of a verb other than one
#     of reporting or research ("Chanticleer and Pertelote are distracted",
#     "Maggie and Kai are meant to become"; scholars are joined as
#     co-authors of a reporting verb, "Lin and Huang assert"), or carries an
#     adjective that describes a character ("young Wiglaf rejoins him").
#  3. A parse repair: when a comma sets a common noun phrase after the name
#     and that phrase runs up to the verb ("for Dinétah, the existence of
#     capitalism ... suggests"), the noun phrase is the subject, and it names
#     a thing, not a source.

#: Narration in the first person: "I" + past-tense verb per 1,000 words.
_FIRST_PERSON_PAST_RATE = 10.0
_SPEECH_TAGS = frozenset({"says", "say", "said"})
#: A quotation right after the tag: "says, kind of solemn: “He ain’t”",
#: "says: “Dah”", "says, “Water".
_QUOTE_AFTER = re.compile(r"^(?:\s*[,:]?\s*[\u201c\"]|[^.!?\u201c\"\n]{0,40}[,:]\s*[\u201c\"])")
#: A quotation right before the subject: "“Meddling with who?” Tom says".
_QUOTE_BEFORE = re.compile(r"[\u201d\"]\s*$")
#: A name joined by "and" to the writer ("between Violet and I", "me and
#: Violet") is someone in the writer's own story, not a source cited.
_FIRST_PERSON = frozenset({"i", "me", "we", "us"})
#: Adjectives that describe a character, not an author: "young Wiglaf".
_CHARACTER_ADJECTIVES = frozenset({"young", "little", "poor", "dear", "brave"})
#: Verbs whose pair of subjects are co-authors: "Kovner and Fink demonstrate".
_SCHOLARLY_VERBS = (
    _REPORTING_VERBS
    | _REPORTING_PLURAL
    | frozenset(
        {"believe", "believes", "find", "finds", "found", "show", "shows", "showed", "think",
         "thinks", "said", "wrote", "writes", "report", "reports", "reported", "study",
         "studied", "describe", "describes", "propose", "proposes", "highlight",
         "highlights", "discuss", "discusses", "examine", "examines", "argued", "noted"}
    )
)  # fmt: skip
_NAME_PARTS = frozenset({"compound", "flat", "appos", "det", "poss", "amod", "nmod"})
_TITLES = frozenset(
    {"mr", "mrs", "ms", "miss", "dr", "prof", "professor", "sir", "saint", "st", "rev"}
)


def _bare_name(subj) -> bool:
    """One capitalised proper name with no other name part, title, hyphen or
    determiner: "Jim", "Chanticleer"; not "Mr. Wright", "Sainte-Beuve"."""
    if subj.pos_ != "PROPN" or not subj.text[:1].isupper() or "-" in subj.text:
        return False
    doc = subj.doc
    if subj.i > 0 and (doc[subj.i - 1].text in {"-", "\u2010"} or doc[subj.i - 1].pos_ == "PROPN"):
        return False
    if subj.i + 1 < len(doc) and doc[subj.i + 1].text in {"-", "\u2010"}:
        return False
    return not any(c.dep_ in _NAME_PARTS for c in subj.children)


def _dialogue_tag(text: str, b: int, verb, subj) -> bool:
    if verb.lower_ not in _SPEECH_TAGS:
        return False
    return bool(_QUOTE_AFTER.match(text[b : b + 60]) or _QUOTE_BEFORE.search(text[: subj.idx]))


@once_per_paper
def _told_in_first_person(doc) -> bool:
    """The paper tells a story in the first person: "I" + a past-tense verb,
    outside quotation marks, at least 10 times per 1,000 words."""
    if doc.spacy_doc is None:
        return False
    quotes, _ = _src3.quotation_spans(doc.clean)
    starts = [a for a, _ in quotes]
    n = 0
    for t in doc.spacy_doc:
        if t.lower_ == "i" and t.dep_ == "nsubj" and t.head.tag_ == "VBD":
            k = bisect.bisect_right(starts, t.idx) - 1
            if k < 0 or t.idx >= quotes[k][1]:
                n += 1
    return doc.word_count > 0 and 1000 * n / doc.word_count >= _FIRST_PERSON_PAST_RATE


def _character_of_the_work(sp, name: str) -> bool:
    """Rule 2 above."""
    character = False
    for t in sp:
        if t.text != name:
            continue
        if any(
            c.dep_ == "compound" and c.pos_ == "PROPN" and not _across_a_stop(sp, c, t)
            for c in t.children
        ) or (
            t.dep_ == "compound" and t.head.pos_ == "PROPN" and not _across_a_stop(sp, t, t.head)
        ):
            return False  # "Friedrich Nietzsche": a full name somewhere
        if t.i > 0 and sp[t.i - 1].lower_.rstrip(".") in _TITLES:
            return False  # "Mr. Wright", "Dr. Pickering"
        if any(c.dep_ == "amod" and c.lower_ in _CHARACTER_ADJECTIVES for c in t.children):
            character = True  # "young Wiglaf rejoins him"
        if any(c.dep_ == "conj" and _first_person(c) for c in t.children) or (
            t.dep_ == "conj" and _first_person(t.head)
        ):
            character = True  # "between Violet and I", "me and Violet": the writer's own circle
        if t.dep_ in {"nsubj", "nsubjpass"}:
            partner = [c for c in t.children if c.dep_ == "conj" and c.pos_ in {"PROPN", "NOUN"}]
            if partner and t.head.lower_ not in _SCHOLARLY_VERBS:
                character = True  # "Chanticleer and Pertelote are distracted"
    return character


def _first_person(tok) -> bool:
    return tok.lower_.rstrip(".") in _FIRST_PERSON  # the parse may keep "I." whole


def _across_a_stop(sp, a, b) -> bool:
    """A sentence ends between the tokens ``a`` and ``b`` ("... there Al.
    Violet goes"): the parse joined two names that are not one name."""
    lo, hi = sorted((a.i, b.i))
    return any(sp[k].text in {".", "!", "?"} for k in range(lo, hi + 1))


def _thing_before_verb(subj, verb) -> bool:
    """The parse took a name for the subject, but a common noun phrase set
    after it by a comma runs up to the verb: that phrase is the subject."""
    return any(
        c.dep_ == "appos"
        and c.pos_ == "NOUN"
        and c.lower_ not in SOURCE_NOUNS
        and c.right_edge.i + 1 == verb.i
        for c in subj.children
    )


def _somebody_in_the_work(subj) -> bool:
    """A character of the book discussed, or somebody the writer knows."""
    return _acts_in_the_story(subj) or (
        _bare_name(subj) and _character_of_the_work(subj.doc, subj.text)
    )


_PRONOUN_FIRST = re.compile(r"(?:it|he|she|they)\b", re.IGNORECASE)


@once_per_paper
def _authority_places(doc) -> list[tuple[int, int, bool]]:
    """(start, end, named) for every appeal; ``named`` is True when the
    source is a named one (a person, a named work, a quoted page), which is
    what source_integration_style takes as bringing in a source."""
    text = doc.clean
    toks = _tokens_by_offset(doc)
    used = bytearray(len(text))
    out: list[tuple[int, int, bool]] = []

    def take(a: int, b: int, named: bool) -> None:
        if not any(used[a:b]):
            used[a:b] = b"\x01" * (b - a)
            out.append((a, b, named))

    for a, b, _ in _v2._longest_first(text, _AUTHORITY_FIXED):
        if _src3.internal_reference(text, b):  # "See also below": the same book
            continue
        by_tok = toks.get(b - 2) if toks is not None and text[a:b].endswith(" by") else None
        if by_tok is not None and _src3.not_a_source_agent(by_tok, SOURCE_NOUNS):
            continue  # "as suggested by the creation of groups": no one cited
        take(a, b, True)
    for m in re.finditer(r"(?<![\w'])(?:et al\b\.?|cf\.)", text):
        take(*m.span(), True)
    for m in _v2._pattern("according to").finditer(text):
        a, b = m.span()
        if not (_v2._at_sentence_start(text, a) or _v2._after_pause(text, a)):
            continue  # "administered according to the Gospel": in keeping with
        if _text3.of_my_class(text, b):
            continue
        source = _according_source(text, b, toks)
        if source:
            take(a, b, source == "named")  # "according to Dr. Pickering"
    for m in _v2._pattern("in the words of").finditer(text):
        a, b = m.span()
        nxt = text[b:].lstrip()[:1]
        if nxt.isupper() or _words_after(text, b, 1)[:1] in (["the"], ["one"]):
            take(a, b, nxt.isupper())  # not "the words of institution"
    for m in _WORD_RE.finditer(text):
        a, b = m.span()
        w = m.group(0)
        if w[0].isupper():
            continue  # a capital "States" is the noun
        if w.lower() in {"points", "point", "pointed"}:
            out_word = re.match(r"\s+out\b", text[b:])
            if out_word is None:
                continue
            b += out_word.end()  # "points out that"
        if w.lower() in _REPORTING_PAST:
            how = _reported_in_past(doc, a, b, w.lower(), toks)
        elif w.lower() in _REPORTING_VERBS | _REPORTING_PLURAL:
            how = _reports_source(text, a, b, w.lower(), toks)
        else:
            continue
        if how:
            take(a, b, how == "named")
    # school writing: "the author claims", "in paragraph 5 it says", "NASA said"
    a_story = _src3.reads_as_a_story(doc) or _told_in_first_person(doc)
    for a, b, named in _text3.phrases(doc, toks, a_story, _somebody_in_the_work):
        same = [i for i, (x, y, _) in enumerate(out) if x < b and a < y]
        if not same:
            take(a, b, named)
        elif named:  # "the author stated": the text the paper is on, so named
            x, y, _ = out[same[0]]
            if len(same) == 1 and a < x and y <= b and _PRONOUN_FIRST.match(text, a):
                x = a  # "He also states": the author, known from the words before
            out[same[0]] = (x, y, True)
    # "says Emma", a friend of the writer's, however her name was read
    nobody = _text3.uncited(doc, toks)
    return sorted(p for p in out if not any(x < p[1] and p[0] < y for x, y in nobody))


# "according to" names a source only when what follows is one: a person or a
# named work ("according to Dr. Pickering", "according to the new
# Constitution", "according to the scriptures"). In keeping with a standard,
# a plan or a manner ("according to the best of his conscience", "according to
# the terms", "according to time and opportunity", "according to which") it
# appeals to no one (OED "according to", sense 1 vs. sense 2; Hyland 1999 on
# attribution).
#: Capitalised words after "according to" that are not sources: the
#: theological "according to the flesh / the Spirit" (Rom. 1:3-4).
_ACCORDING_NOT_SOURCE = frozenset({"spirit", "flesh"})
#: Common nouns naming a source only as a body of authoritative writing.
_ACCORDING_SOURCE_NOUNS = frozenset(
    SOURCE_NOUNS
    - {"text", "passage", "verse", "letter", "essay", "survey", "source", "document",
       "research", "report", "father", "book"}
)  # fmt: skip
_DETERMINERS = frozenset({"the", "a", "an", "this", "that", "these", "those"})


def _according_source(text: str, b: int, toks) -> str:
    """ "named", "unnamed" or "" for the object of "according to" at ``b``."""
    if _words_after(text, b, 1)[:1] and _words_after(text, b, 1)[0] in _POSSESSIVES:
        return ""  # "according to his kind"
    to_tok = toks.get(b - 2) if toks is not None else None
    if to_tok is not None and to_tok.lower_ == "to":
        obj = next((c for c in to_tok.children if c.dep_ == "pobj"), None)
        if obj is None or obj.lower_ in _ACCORDING_NOT_SOURCE:
            return ""
        if obj.pos_ == "PROPN" and obj.text[:1].isupper():
            if any(c.lower_ in {"this", "these", "that", "those"} for c in obj.children):
                return ""
            if _src3.people_or_doctrine(obj):
                return "unnamed"  # "according to Christianity": no one named
            return "named"
        if obj.pos_ == "NOUN" and any(
            c.dep_ == "compound" and c.pos_ == "PROPN" and c.text[:1].isupper()
            for c in obj.children
        ):
            return "named"  # "according to the Harbor Bay website"
        if obj.lower_ in _ACCORDING_SOURCE_NOUNS:
            return "unnamed"  # "according to the scriptures": a source, not named
        return ""
    # without a parse: the first word after an article must be capitalised
    m = re.match(
        r"\s*(?:(?:the|a|an)\s+)?(?:(?:new|old|holy|late|learned)\s+)?([A-Za-z]+)", text[b:]
    )
    if not m:
        return ""
    word = m.group(1)
    if word.lower() in _ACCORDING_NOT_SOURCE or word.lower() in _DETERMINERS:
        return ""
    if word[:1].isupper():
        return "unnamed" if _src3.doctrine_word(word) else "named"
    return "unnamed" if word.lower() in _ACCORDING_SOURCE_NOUNS else ""


_THEN_QUOTES = re.compile('[^.!?;:"\u201c\u201d]{1,60}[:,]\\s*["\u201c' + _text_rules.GAP + "]")


def _introduces_report(text: str, b: int) -> bool:
    """What follows a reporting verb introduces the reported words: "that",
    a quotation, a colon or comma, or "in"/"of" ("Paul says in Romans 5 that")."""
    rest = text[b:].lstrip()
    if rest[:1] in {_text_rules.GAP, ",", ":", '"', "\u201c", "\u2018", "'", "\u2014", "-"}:
        return True
    nxt = _words_after(text, b, 1)
    if text[:b].endswith(("believes", "believed")):
        return bool(nxt) and nxt[0] == "that"  # not "believes in newspapers"
    if nxt and nxt[0] in {"that", "in", "of", "so"}:
        return True
    if re.match(r"as (?:if|though)\b", rest):
        return True  # "writes as if work is everything": a view given
    # "explains the problem simply: “Tired brains cannot learn.”"
    return bool(_THEN_QUOTES.match(text, b))


#: Singular source nouns that pick out one known source ("Scripture
#: teaches", "the Confession states"); "a study argues" names no one.
_UNIQUE_SOURCES = frozenset(
    {
        "scripture", "bible", "gospel", "confession", "catechism", "creed", "apostle",
        "psalmist", "prophet", "evangelist", "narrator", "former", "latter",
    }
)  # fmt: skip


#: The person addressed ("Thou didst maintain, also, that ..."): in a dialogue
#: the writer reminds the listener what the listener said; no one is cited.
_ADDRESSEES = frozenset({"thou", "ye", "you"})


def _reports_source(text: str, a: int, b: int, w: str, toks) -> str:
    """ "named" / "unnamed" when the reporting verb at text[a:b] attributes a
    claim to a source ("Aristotle observes", "critics argue"), else ""."""
    tok = toks.get(a) if toks is not None else None
    if _src3.imagined_or_quoted(text, a, tok):
        return ""  # "if the Antiquarian says", a verb inside a quotation
    if tok is None:  # without a parse: only after a source noun ("scholars argue")
        prev = _words_before(text, a, 1)
        if not prev or prev[0] not in SOURCE_NOUNS:
            return ""
        if (w in _REPORTING_VERBS) != (not prev[0].endswith("s") or prev[0] in {"its"}):
            return ""
        return "named" if prev[0] in _UNIQUE_SOURCES else "unnamed"
    if tok.pos_ != "VERB" or tok.tag_ not in {"VBZ", "VBP"}:
        return ""
    if _src3.in_a_scene(text, _src3.sentence_start(text, a, tok), a):
        return ""  # "a moment in The Stranger where ... he explains": a character
    if not _introduces_report(text, b):
        return ""  # "God declares the sinner righteous": an act, not a report
    if (tok.tag_ == "VBZ") != (w in _REPORTING_VERBS):
        return ""
    if _src3.relative_on_a_thing(tok) or _src3.shown_by_doing(tok):
        return ""  # "the things Trump says"; "In sending ..., X demonstrates"
    subj = _titled_name(_src3.nearest_subject(tok))
    if subj is None or subj.lower_ in _ADDRESSEES:
        return ""  # "Thou didst maintain": the listener, not a cited source
    if _own_paper(subj):
        return ""  # "This essay argues": the writer's own claim
    if subj.lower_ in _src3.WORK_VOICES:
        return ""  # "the narrator says": a voice inside the work analysed
    # a lower-case word the parser took for a name ("gender schema") is a
    # common noun: a concept, judged by the common-noun rules below
    if subj.pos_ == "PROPN" and subj.text[:1].isupper():
        if subj.lower_ in {"states"} or _src3.type_of_person(subj, _UNIQUE_SOURCES):
            return ""  # "the Evolutionist says": a kind of person, not a source
        return "unnamed" if _src3.people_or_doctrine(subj) else "named"
    if _src3.type_of_person(subj, _UNIQUE_SOURCES) and subj.lower_ not in SOURCE_NOUNS:
        return ""  # "the man of science says"
    if subj.lower_ in SOURCE_NOUNS:
        if subj.lower_ in _UNIQUE_SOURCES or any(
            c.pos_ == "PROPN" and c.dep_ in {"compound", "poss"} for c in subj.children
        ):
            return "named"
        return "unnamed"  # "critics argue": a source, but no one in particular
    if tok.tag_ == "VBP":
        return ""  # plural: only "scholars argue", "critics contend" (above)
    if subj.lower_ in _PERSON_PRONOUNS:
        if _src3.pronoun_unidentified(subj):
            return ""  # "a physician may tell you ... He distinctly says"
        if _src3.speaks_of_self(tok, subj):
            return ""  # "She states that she does not visit": no source cited
        return "named" if w != "says" else ""  # "he says": usually a speech tag
    return ""


#: Past forms of the reporting verbs. In the past tense the same words also
#: tell a story ("Dad said that we could go"), so they need a sign that a
#: source is meant (``_reported_in_past``).
_REPORTING_PAST = frozenset(
    {
        "argued", "asserted", "claimed", "contended", "maintained", "suggested", "noted",
        "observed", "stated", "wrote", "explained", "demonstrated", "said", "insisted",
        "affirmed", "taught", "declared", "concluded", "acknowledged", "found", "reported",
        "believed", "told", "pointed",
    }
)  # fmt: skip
#: A page given in brackets after the words taken: "(44)", "(p. 44)", "(pp. 3-5)".
#: At most three digits: "(1801)" is a year.
_PAGE_IN_BRACKETS = re.compile(
    r"\((?:[A-Z][\w.'\u2019-]+(?:\s+(?:and|&)\s+[A-Z][\w'\u2019-]+)?,?\s+)?(?:pp?\.\s*)?"
    r"\d{1,3}(?:\s*[-\u2013]\s*\d{1,3})?(?:;[^()]{1,60})?\)"
)
_SCHOLAR_TITLES = frozenset({"dr", "prof", "professor"})
_EXPERTS = frozenset({"professor", "doctor", "director", "expert", "engineer", "journalist"})


def _titled_name(subj):
    """ "My teacher Mrs. Alvarez says": the name after the noun is the speaker."""
    if subj is not None and subj.pos_ == "NOUN":
        for c in subj.children:
            if c.dep_ == "appos" and c.pos_ == "PROPN" and c.text[:1].isupper():
                return c
    return subj


def _own_paper(subj) -> bool:
    """ "This essay argues", "our study found": the writer, not a source."""
    return subj.lower_ in _OWN_WORKS and any(
        c.lower_ in {"this", "my", "our", "present"} for c in subj.children
    )


_OWN_WORKS = frozenset(
    {"paper", "essay", "report", "article", "study", "thesis", "research", "letter", "survey"}
)


#: "Whitcombe and Sato (2019) noted": the year after the name marks a source.
_YEAR_AFTER_NAME = re.compile(r"[A-Z][\w'\u2019-]+\s+\((?:1[6-9]|20)\d\d[a-z]?\)\s*$")


def _cited_by_year(text: str, subj) -> bool:
    """The paper gives this name with a year somewhere ("Hill and Barr (2020)
    found ... Hill and Barr reported a similar pattern")."""
    if subj.pos_ != "PROPN" or not subj.text[:1].isupper():
        return False
    return bool(
        re.search(
            r"\b"
            + re.escape(subj.text)
            + r"(?:\s+(?:and|&)\s+[A-Z][\w'\u2019-]+|\s+et\s+al\.)?\s+\((?:1[6-9]|20)\d\d",
            text,
        )
    )


_TOLD_ME = re.compile(r"\s+(?:me|us)\s+(?:that\s+)?[\u201c\"]")


def _reported_in_past(doc, a: int, b: int, w: str, toks) -> str:
    """ "named" / "unnamed" when a past-tense reporting verb brings in a source.

    Style guides differ on the tense of citing verbs (APA asks for the past,
    MLA for the present), so tense alone decides nothing. One of these must
    show that a source is meant: a citation in the same sentence (a page or
    an author and year in brackets), a quotation the paper attributes to the
    speaker, a speaker who is a source by name ("researchers found that") or
    one presented as an expert ("Dr. Ortiz said that", "Ortiz, a sleep
    researcher, said that")."""
    text = doc.clean
    tok = toks.get(a) if toks is not None else None
    if tok is None or tok.tag_ not in {"VBD", "VBN"} or tok.pos_ != "VERB":
        return ""
    if any(
        c.dep_ == "auxpass" or (c.dep_ == "aux" and c.lower_ not in {"has", "have"})
        for c in tok.children
    ):
        return ""  # "was argued", "had said"; "has argued that" cites
    if _src3.imagined_or_quoted(text, a, tok):
        return ""
    if _src3.relative_on_a_thing(tok):
        return ""
    subj = _titled_name(_src3.nearest_subject(tok))
    if subj is None or subj.lower_ in _src3.WORK_VOICES | _ADDRESSEES or _own_paper(subj):
        return ""
    if w == "told" and not _TOLD_ME.match(text, b):
        return ""  # "When your father told you that bees stung": a story
    if (
        not _introduces_report(text, b)
        and not any(c.dep_ == "ccomp" for c in tok.children)
        and not (w in {"reported", "found"} and _cited_by_year(text, subj))
    ):
        return ""
    # The parse stops a sentence where a quotation was removed; the paper's own
    # sentence, page in brackets included, runs on to its full stop.
    lo, hi = next(
        (w for w in _sentence_offsets(doc) if w and w[0] <= a < w[1]),
        (tok.sent.start_char, tok.sent.end_char),
    )
    cited = (
        a in doc.quoted_frames
        or any(lo <= c < hi for c in doc.citation_cuts)
        or bool(_PAGE_IN_BRACKETS.search(text, lo, hi))
        or bool(_YEAR_AFTER_NAME.search(text, lo, a))
        or _cited_by_year(text, subj)
        # "She also told me that \u201cSaturday is our busiest day.\u201d", outside a story
        or (
            w == "told"
            and _TOLD_ME.match(text, b) is not None
            # and only in a paper that brings in sources elsewhere
            and (doc.citation_cuts or "according to" in text.lower())
            and not _src3.reads_as_a_story(doc)
            and not _told_in_first_person(doc)
        )
    )
    if subj.lower_ in SOURCE_NOUNS:
        named = any(c.pos_ == "PROPN" and c.dep_ in {"compound", "poss"} for c in subj.children)
        return "named" if named or cited else "unnamed"
    if subj.pos_ == "PROPN" and subj.text[:1].isupper():
        expert = any(c.lower_.rstrip(".") in _SCHOLAR_TITLES for c in subj.children) or any(
            c.dep_ == "appos"
            and (c.lower_ in SOURCE_NOUNS | _EXPERTS or c.lower_.endswith(("ist", "ian")))
            for c in subj.children
        )
        view = (
            w == "believed"
            and any(c.dep_ == "ccomp" for c in tok.children)
            and not _src3.reads_as_a_story(doc)
            and not _told_in_first_person(doc)
        )  # "Luther believed that faith was the key": a named person's view
        if (cited or expert or view) and not _src3.people_or_doctrine(subj):
            return "named"
        return ""
    if subj.lower_ in _PERSON_PRONOUNS | {"they"} and cited:
        return "" if _src3.pronoun_unidentified(subj) else "named"
    return ""


# ── Sources followed by the writer's own comment ─────────────────────────────
# A source is a quotation or a citation (the definition shown to teachers):
# an appeal to a source (above), a scripture reference by book, chapter and
# verse, or a quotation of three or more words introduced by a present-tense
# reporting verb ("The former provides, that “the Senate ...”"). A
# capitalised word before a number ("July 1863") is not a citation, and a
# quoted phrase with no source is not one either.

_BIBLE_BOOKS = (
    "Genesis|Gen|Exodus|Exod|Ex|Leviticus|Lev|Numbers|Num|Deuteronomy|Deut|Joshua|Josh|"
    "Judges|Judg|Ruth|Samuel|Sam|Kings|Kgs|Chronicles|Chron|Chr|Ezra|Nehemiah|Neh|Esther|"
    "Esth|Job|Psalms|Psalm|Pss|Ps|Proverbs|Prov|Ecclesiastes|Eccl|Song|Isaiah|Isa|"
    "Jeremiah|Jer|Lamentations|Lam|Ezekiel|Ezek|Daniel|Dan|Hosea|Hos|Joel|Amos|Obadiah|"
    "Obad|Jonah|Micah|Mic|Nahum|Nah|Habakkuk|Hab|Zephaniah|Zeph|Haggai|Hag|Zechariah|"
    "Zech|Malachi|Mal|Matthew|Matt|Mt|Mark|Mk|Luke|Lk|John|Jn|Acts|Romans|Rom|"
    "Corinthians|Cor|Galatians|Gal|Ephesians|Eph|Philippians|Phil|Colossians|Col|"
    "Thessalonians|Thess|Timothy|Tim|Titus|Philemon|Phlm|Hebrews|Heb|James|Jas|Peter|"
    "Pet|Jude|Revelation|Rev"
)
_SCRIPTURE_REF = re.compile(r"\b(?:[1-3]\s?)?(?:" + _BIBLE_BOOKS + r")\.?\s+\d+:\d+")
_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_QUOTE_FRAMES = frozenset(
    _REPORTING_VERBS
    | {"provides", "reads", "puts", "defines", "describes", "adds", "remarks",
       "records", "tells", "warns", "speaks", "prays", "commands", "enjoins", "directs"}
)  # fmt: skip
_AMBIGUOUS_FRAMES = frozenset({"states", "claims", "notes", "calls", "reads", "puts", "records"})


def _sentence_offsets(doc) -> list[tuple[int, int] | None]:
    """Where each of doc.sentences sits in doc.clean (None if not found)."""
    out: list[tuple[int, int] | None] = []
    cursor = 0
    for s in doc.sentences:
        i = doc.clean.find(s, cursor)
        if i == -1:
            out.append(None)
            continue
        out.append((i, i + len(s)))
        cursor = i + len(s)
    return out


#: A sentence the splitter left joined to the next ("political.--In the
#: first"): quoting it would show two sentences as one.
_JOINED_SENTENCES = re.compile(r"[a-z][.!?](?:--|\u2014)\s*[A-Z]")
#: "(\u201cMoving Harwick\u201d 12)": a source known by its title, with the page.
_TITLE_AND_PAGE = re.compile(
    r"\([\"\u201c][^\"\u201d()]{2,60},?[\"\u201d],?\s*(?:pp?\.\s*)?\d{1,3}(?:\s*[-\u2013]\s*\d{1,3})?\)"
)
_PAREN_REF = re.compile(
    r"\(\s*(?:see\s+|cf\.\s+)?(?:[1-3]\s?)?(?:" + _BIBLE_BOOKS + r")\.?\s+\d+[:.]\d+"
)


#: "[7] Peter Lansing, ...": the note itself, not a sentence of the paper.
_NOTE_NUMBER_FIRST = re.compile(r"\[\d{1,3}\]")
#: A quotation announced by where it comes from: "a line from Samuel Beckett:".
_LINE_FROM = re.compile(
    r"\b(?:line|lines|words|saying|quote|quotation|verse|sentence|passage)\s+(?:from|by|of)\s+"
    r"(?:the\s+)?[A-Z][\w.'\u2019-]*(?:\s+[A-Z][\w.'\u2019-]*){0,3}\s*[,:]\s*[\"\u201c]"
)


@once_per_paper
def _citing_sentences_v3(doc) -> list[int]:
    """Sentences that bring in a source. Under FEATURE_SET=3 the source must be
    named or quoted (the definition shown to teachers): a named appeal
    ("Aristotle observes", "according to Dr. Pickering"), a quotation framed by
    a named speaker, or a scripture reference given with the words quoted or in
    parentheses. A bare reference line ("Dan. 12:3."), a lead-in whose
    quotation is missing ("As Whittier says-- ..."), unnamed critics and
    "according to" meaning "in keeping with" bring in no source."""
    text = doc.clean
    toks = _tokens_by_offset(doc)
    appeals = [(a, b) for a, b, named in _authority_places(doc) if named]
    story = _src3.reads_as_a_story(doc)
    talk = _src3.dialogue_speakers(text)[0] >= _src3._MIN_DIALOGUE_TAGS
    essay = bool(
        not story
        and (doc.source_marks or (appeals and not talk))
        and not _told_in_first_person(doc)
    )
    citing = []
    ranges = _sentence_offsets(doc)
    # school writing: "..." (Source 1), or the words of the text it is on
    of_the_text: set[int] = set()
    if not story:
        nobody = None if _told_in_first_person(doc) else _somebody_in_the_work
        about = _text3.on_a_text(doc, toks, nobody)
        of_the_text = _text3.sentences(doc, ranges, about)
    # a friend's words, or words denied, with no source beside them
    uncited = [] if story else [a for a, _ in _text3.uncited(doc, toks)]
    for i, (sent, where) in enumerate(zip(doc.sentences, ranges, strict=True)):
        # A removed quote may leave only "Smith says." The reporting
        # verb survives, and the existing named-speaker checks still apply.
        frames = doc.quoted_frames
        position = bisect.bisect_left(frames, where[0]) if where else len(frames)
        attributed = bool(where and position < len(frames) and frames[position] < where[1])
        cited = bool(where and any(where[0] <= m < where[1] for m in doc.source_marks))
        in_brackets = bool(where and any(where[0] <= c <= where[1] for c in doc.citation_cuts))
        if (
            (not attributed and not cited and len(_WORD_RE.findall(sent)) < 5)
            # "Smith writes: "Home."": a word or two quoted, and nothing else
            or (
                cited
                and not in_brackets
                and len(_WORD_RE.findall(sent)) < 5
                and _QUOTED.search(sent)
            )
            or _JOINED_SENTENCES.search(sent)
            or _NOTE_NUMBER_FIRST.match(sent)
            or _src3.broken_sentence(sent)
        ):
            continue
        if (
            where
            and not in_brackets
            and any(where[0] <= a < where[1] for a in uncited)
            and not any(where[0] <= a < where[1] for a, _ in appeals)
        ):
            continue
        if i in of_the_text:
            citing.append(i)
            continue
        quoted = attributed or any(len(q.split()) >= 3 for q in _QUOTED.findall(sent))
        if not quoted and _ff.text_v3():
            # a quotation that opens here and closes in a later sentence
            spans, still_open = _src3.quotation_spans(sent)
            quoted = still_open and len(sent[spans[-1][0] :].split()) >= 3
        if (
            cited
            and not in_brackets
            and not _PAGE_IN_BRACKETS.search(sent)
            and _a_character_speaks(text, *where, toks)
        ):
            continue
        if cited:
            citing.append(i)  # "(Rivera, 2019)" or a note number stood here
            continue
        if quoted and _PAGE_IN_BRACKETS.search(sent):
            citing.append(i)  # a quotation with its page, "(56)" or "(Shelley 78)"
            continue
        if (
            _TITLE_AND_PAGE.search(sent)
            or _PAREN_REF.search(sent)
            or (quoted and _SCRIPTURE_REF.search(sent))
        ):
            citing.append(i)
            continue
        if re.search(r"\bcf\.\s+[A-Z]", sent):
            citing.append(i)
            continue
        if where is None:
            continue
        a, b = where
        if any(a <= s < b and _brings_in(text, a, s, quoted, toks) for s, _ in appeals):
            citing.append(i)
            continue
        if quoted and _LINE_FROM.search(sent):
            citing.append(i)  # "a line from Samuel Beckett: “I can't go on.”"
            continue
        if (
            quoted
            and _has_quote_frame(text, a, b, toks)
            or (not story and _NAMED_PLACE_SAYS.search(sent))
            or (quoted and essay and _said_by_name(text, a, b, toks))
        ):
            citing.append(i)
    return citing


#: "a website called Wild Explorers and it said", "In the article \"Wake Up
#: Call\" by Dana Reese it says": a work named and what it says.
_PLACE = (
    r"(?:website|site|webpage|page|blog|article|book|textbook|encyclopedia|documentary|"
    r"magazine|newspaper|report|pamphlet|video)"
)
_PLACE_SAYS = (
    r"(?:also\s+)?(?:says?|said|states?|stated|explains?|explained|tells?|told|reports|reported)\b"
)
_NAMED_PLACE_SAYS = re.compile(
    r"\b" + _PLACE + r"\b(?:[^.!?\"\u201c]|\.(?=\w)){0,40}"
    r"(?:[\"\u201c][^\"\u201d]{2,80}[\"\u201d]|\b[A-Z][\w'\u2019-]+|"
    r"(?<![\w-])[\w-]{1,60}\.(?:com|org|net|edu|gov)\b)"
    r"[^.!?]{0,40}?\bit\s+"
    + _PLACE_SAYS
    # "The San Diego Zoo website says", "Our textbook says"
    + r"|(?<![\w'\u2019-])(?:(?!(?:If|When|What|How|Why|Does|Did|My|This|That|The)\b)"
    r"[A-Z][\w'\u2019-]{1,40}\s+(?:\w+\s+)?"
    + _PLACE
    + r"|\b(?:[Oo]ur|[Mm]y|[Tt]he)\s+(?:\w+\s+)?textbook)\s+"
    + _PLACE_SAYS
    # "a page on the Khan Academy site explained that"
    + r"|\b"
    + _PLACE
    + r"\s+(?:on|from|by|in)\s+(?:the\s+)?[A-Z][^.!?,;]{2,40}\s"
    + _PLACE_SAYS
    + r"(?=\s+that\b)"
)
#: Past and present verbs that frame someone's quoted words.
_SPOKEN_FRAMES = _QUOTE_FRAMES | frozenset(
    "said says saying called calls wrote writes writing told described describes added explained "
    "admitted admits asked asks answered replied recalled remembered warned stated argued noted "
    "complained joked declared testified insisted".split()
)


def _said_by_name(text: str, a: int, b: int, toks) -> bool:
    """text[a:b] quotes a speaker it names ("Councilman Rick Dombrowski told
    residents that the branch \u201ccosts us ...\u201d", "\u201c...,\u201d said Horacio de la
    Iglesia"). Only asked of a paper that is no story and cites a source
    elsewhere: there a name with a quotation is a source, not a character."""
    if toks is None:
        return False
    for m in _WORD_RE.finditer(text, a, b):
        if m.group(0) not in _SPOKEN_FRAMES:
            continue
        tok = toks.get(m.start())
        if tok is None or tok.pos_ != "VERB" or _src3.imagined_or_quoted(text, m.start(), tok):
            continue
        verb, subj = tok, _src3.nearest_subject(tok)
        while subj is None and verb.dep_ in {"pcomp", "prep", "advcl", "xcomp", "conj", "ccomp"}:
            verb = verb.head  # "Jesus ends the parable by saying"
            subj = _src3.nearest_subject(verb)
        subj = _titled_name(subj)
        if subj is not None and subj.lower_ in _PERSON_PRONOUNS:
            subj = _named_in_sentence(subj)  # "A reporter named Shepherd ... he described"
        if (
            subj is not None
            and subj.pos_ == "PROPN"
            and subj.text[:1].isupper()
            and not _src3.people_or_doctrine(subj)
            and not _acts_in_the_story(subj)
        ):
            return True
    return False


#: Speakers in Scripture: they act in the story told and are cited all the same.
_SCRIPTURE_SPEAKERS = frozenset(
    {"jesus", "christ", "god", "paul", "james", "john", "peter", "moses", "isaiah", "david"}
)


def _acts_in_the_story(subj) -> bool:
    """A first name alone that somewhere in the paper does something other than
    speak ("Maya finds a brass lantern ... \u201cThe lantern knows,\u201d Maya said"):
    a character of the book under discussion, whose words cite no one."""
    if not _bare_name(subj) or subj.lower_ in _SCRIPTURE_SPEAKERS:
        return False
    same = [t for t in subj.doc if t.text == subj.text]
    if not all(_bare_name(t) for t in same):
        return False  # "Frances Perkins" is named in full somewhere
    return any(
        t.dep_ == "nsubj"
        and t.head.pos_ == "VERB"
        and t.head.lower_ not in _SCHOLARLY_VERBS | _SPOKEN_FRAMES
        for t in same
    )


def _a_character_speaks(text: str, a: int, b: int, toks) -> bool:
    """text[a:b] reports the words of a character of the book discussed."""
    for m in _WORD_RE.finditer(text, a, b):
        tok = toks.get(m.start()) if toks is not None and m.group(0) in _SPOKEN_FRAMES else None
        subj = _src3.nearest_subject(tok) if tok is not None and tok.pos_ == "VERB" else None
        if subj is not None and _acts_in_the_story(subj):
            return True
    return False


def _named_in_sentence(pron):
    """The person named earlier in the pronoun's own sentence as a subject, or
    None: "James is even more direct when he writes that"."""
    for t in reversed(pron.sent[: max(0, pron.i - pron.sent.start)]):
        if t.dep_ not in {"nsubj", "nsubjpass"}:
            continue
        if t.pos_ == "PROPN" and t.text[:1].isupper():
            return t
        if t.pos_ == "NOUN":  # "A reporter named William Shepherd"
            return next(
                (d for d in t.subtree if d.pos_ == "PROPN" and d.dep_ in {"oprd", "appos"}), None
            )
    return None


#: "..., as Dante says, ...": a name dropped in passing inside the writer's
#: own sentence; "All that Shakspeare says of the king", "what she says":
#: the source's words as a whole, not one claim brought in.
_IN_PASSING = re.compile(r"[,;(\u2014-]\s*as\s+(?:[A-Z][\w.'\u2019-]*\s+){1,4}$")
_ALL_HE_SAYS = re.compile(
    r"\b(?i:what|all\s+that|whatever|everything\s+that)\s+(?:[A-Z][\w.'\u2019-]*\s+){0,3}"
    r"(?:(?:he|she|they)\s+)?$"
)


#: "Thou didst maintain": in a dialogue, the writer reminds the listener what
#: the listener said; no source is named.
_ADDRESSED = re.compile(r"\b(?:thou|ye|you)\s+(?:\w+\s+){0,2}$", re.IGNORECASE)


def _allusion(text: str, a: int, s: int) -> bool:
    """The appeal at ``s`` (in a sentence starting at ``a`` that quotes
    nothing) only alludes to a source. Owner decision 2026-12-08
    (labelling_brief.md, decision 5): an allusion with no quotation is not a
    place. Swales (1990, ch. 7) counts a citation where a source is brought
    in as the origin of a claim; a name in passing brings in none."""
    before = text[max(a, s - 80) : s]
    return bool(
        _IN_PASSING.search(before) or _ALL_HE_SAYS.search(before) or _ADDRESSED.search(before)
    )


def _brings_in(text: str, a: int, s: int, quoted: bool, toks) -> bool:
    """The named appeal at ``s`` (in a sentence starting at ``a``) brings a
    source into the sentence. Not: an allusion with no quotation (above); a
    source known only as "he"/"she" with no quotation, since the sentence
    then names no one and quotes nothing ("He argues that many people will
    buy insurance": decision 5, a sentence with no named or quoted source
    is not a place); a source that reports the writer's own experience
    ("According to Jane, we were visibly shaking")."""
    if not quoted and _allusion(text, a, s):
        return False
    tok = toks.get(s) if toks is not None else None
    if tok is None:
        return True
    if not quoted and tok.pos_ == "VERB" and _src3.pronoun_speaker(tok):
        if _named_in_sentence(_src3.nearest_subject(tok)) is None:
            return False
    return not _src3.reports_the_writer(tok)


def _has_quote_frame(text: str, a: int, b: int, toks) -> bool:
    """A present-tense reporting verb in text[a:b] with a named speaker ("The
    former provides", "says Lotze"); "the soul says" frames no source."""
    for m in _WORD_RE.finditer(text, a, b):
        w = m.group(0).lower()
        if w not in _QUOTE_FRAMES:
            continue
        tok = toks.get(m.start()) if toks is not None else None
        if _src3.imagined_or_quoted(text, m.start(), tok):
            continue  # "If Cinderella says", "It is possible that God says"
        if tok is None:
            prev = _words_before(text, m.start(), 1)
            before = text[max(a, m.start() - 40) : m.start()].split()
            if w not in _AMBIGUOUS_FRAMES and (
                (prev and prev[0] in _PERSON_PRONOUNS)
                or (before and before[-1][:1].isupper() and len(before) > 1)
            ):
                return True
        elif tok.tag_ == "VBZ":
            subj = _src3.nearest_subject(tok)
            if subj is None:  # "Augsburg Confession Article II defines": misparsed name
                subj = next(
                    (c for c in tok.lefts if c.dep_ == "compound" and c.pos_ == "PROPN"), None
                )
            if subj is None:
                continue
            if subj.pos_ == "PROPN" and not (
                _src3.type_of_person(subj, _UNIQUE_SOURCES) or _src3.people_or_doctrine(subj)
            ):
                return True
            if subj.lower_ in _PERSON_PRONOUNS and not _src3.pronoun_unidentified(subj):
                return True
            if subj.lower_ in _UNIQUE_SOURCES:
                return True
    return False


def quotes_and_cites_share_v3(doc) -> float:
    """source_integration_style under FEATURE_SET=3: the share of sentences
    that quote or name a source (``_citing_sentences_v3``).

    Owner decision 2026-12-10: the habit is renamed "quotes and cites
    sources" and counts what it counts well. The strict reading (a source
    followed by the writer's own comment on it, decision of 2026-12-08) did
    not reach 72% on new papers in three rounds; finding the citing sentence
    itself is the part the rules do reliably. A paper with no sentences reads
    0.0, as a paper that cites nothing does."""
    sents = doc.sentences
    if not sents:
        return 0.0
    return len(_source_integration_parts_v3(doc)[0]) / len(sents)


@once_per_paper
def _source_integration_parts_v3(doc) -> tuple[list[int], list[int]]:
    """_source_integration_parts under FEATURE_SET=3: citing sentences by the
    rule above, and of those the ones the writer then comments on (see
    source_integration_places_v3). A story told with dialogue
    (``sources_v3.reads_as_a_story``) has none: its quoted speakers are
    characters, not sources, as for appeal_to_authority_density (both
    labellers, items_fs3_quotes: every place marked in a novel was a
    character speaking)."""
    if _src3.reads_as_a_story(doc):
        return [], []
    places = source_integration_places_v3(doc)
    return _citing_sentences_v3(doc), [first for first, _ in places]


# ── The writer's own comment after a source ──────────────────────────────────
# Owner decision 2026-12-08 (labelling_brief.md, decision 5): a place counts
# only where the writer brings a source in AND then comments on it in their
# own words. Research basis, in plain words:
# * Petric (2007) and Swales (1990, ch. 7): integrating a source means the
#   writer does something with it after citing it (explains it, applies it,
#   agrees or disagrees, draws a conclusion), not just reports it.
# * Hyland (1999, "Academic attribution"): a reporting verb whose subject is
#   the cited author ("he says", "he gives", "he proceeds") hands the floor to
#   the source, so a clause opening that way is still the source talking.
# * Hyland (2005, "Metadiscourse"): the writer's own voice shows in self
#   mention (I, we, our), attitude and booster words (surely, mistaken, true),
#   and in pointers back to what was cited (this, such, "his words").
#   Halliday & Hasan (1976): "this"/"such" and "so"/"thus"/"therefore" tie
#   a sentence back to the one before, which is how a comment attaches.
# A comment sits after the source: either in the same sentence, after the
# quotation or after a semicolon ("Christ says, “...”; and our business
# is just to lift up Christ"), or in the next sentence. Words inside a
# quotation are the source's, never the writer's comment.

#: Verbs that report what a source says or does with words (Hyland 1999),
#: with the continuing ones ("he proceeds", "he goes on", "he dwells upon").
_SOURCE_REPORTS_V3 = frozenset(
    _QUOTE_FRAMES
    | {
        "say", "said", "thinks", "thought", "gives", "gave", "added", "continues",
        "continued", "proceeds", "proceeded", "goes", "went", "told", "wrote", "stated",
        "declared", "observed", "remarked", "maintained", "insisted", "described", "spoke",
        "holds", "held", "believes", "believed", "taught", "affirmed", "noted", "asserted",
        "claimed", "suggested", "argued", "explained", "points", "pointed", "dwells",
        "dwelt", "mentions", "mentioned", "quotes", "quoted", "cites", "cited", "called",
        "replies", "replied", "answers", "answered", "asks", "asked", "urges", "urged",
        "warned", "concluded", "shows", "showed", "demonstrated", "provided", "directed",
        "defined", "recorded", "informs", "informed", "assures", "assured", "reminds",
        "reminded", "exhorts", "exhorted", "begins", "began", "ends", "ended", "repeats",
        "repeated", "lays", "laid", "considers", "considered", "regards", "regarded",
        "reckons", "supposes", "supposed", "allows", "allowed", "admits", "admitted",
        "denies", "denied", "grants", "granted", "represents", "represented", "compares",
        "compared", "ascribes", "attributes", "traces", "relates", "related", "narrates",
        "recounts", "notices", "noticed", "touches", "touched",
        # what a study or a book does with its claims ("Sinfield's history makes
        # the further distinction", "the report found")
        "makes", "made", "draws", "drew", "offers", "offered", "presents", "presented",
        "proposes", "proposed", "posits", "posited", "finds", "found", "reports", "reported",
    }
)  # fmt: skip
#: Words that may come before the subject of a clause that still reports the
#: source ("and accordingly he thinks", "then he explains").
_REPORT_LEADS_V3 = (
    r"(?:(?:and|but|or|then|so|thus|accordingly|again|further|also|now|later|elsewhere"
    r"|afterwards|moreover|furthermore|here|there|finally|lastly"
    r"|therefore|hence|consequently|similarly|likewise|however|additionally|in\s+addition"
    r"|(?:after|in|on|of|at|from|with|for|to)\s+(?:this|that|these|those|it|which|another"
    r"\s+\w+|the\s+\w+|his\s+\w+|her\s+\w+|their\s+\w+))\s*,?\s+)*"
)
_SOURCE_NOUN_SUBJECT = (
    r"the\s+(?:author|apostle|prophet|psalmist|poet|evangelist"
    r"|preacher|speaker|text|passage|verse|book|confession|catechism|creed|scripture"
    r"|bible|gospel|saint|doctor|professor|investigator|traveller|traveler|historian"
    r"|philosopher|lord)"
    # a study or a report the writer cites, also pointed back to ("This report
    # went on to say"); "This verse shows" stays the writer reading the verse
    r"|(?:the|this|that|these|those)\s+(?:report|reports|article|study|studies|survey"
    r"|researchers?|scholars?|critics?|authors|organi[sz]ation|website)"
)
#: A clause opening on the source as subject with a reporting verb, up to three
#: words apart ("he distinctly says", "the apostle then adds").
_SOURCE_REPORT_OPENING = re.compile(
    r"^(?i:" + _REPORT_LEADS_V3 + r")(?P<subj>(?i:he|she|they|it|" + _SOURCE_NOUN_SUBJECT
    + r")|[A-Z][\w.'\u2019-]*(?:\s+[A-Z][\w.'\u2019-]*){0,3})"
    r"(?P<mid>(?:\s+[a-z]+){0,3}?)\s+(?P<verb>"
    + "|".join(sorted(_SOURCE_REPORTS_V3, key=len, reverse=True))
    + r")\b"
)  # fmt: skip
#: A clause that carries on the source's indirect speech ("Bunyan says that it
#: is steep; but that it is fruitful") or opens on the verb ("adds he").
_REPORT_CONTINUES = re.compile(r"^(?:(?:and|but|or)\s+)?that\b", re.IGNORECASE)
#: "as he maintains" inside a clause: the clause is the source's view.
_AS_HE_SAYS = re.compile(
    r"\bas\s+(?:he|she|they|[A-Z][\w.'\u2019-]*(?:\s+[A-Z][\w.'\u2019-]*){0,2})"
    r"(?:\s+[a-z]+)?\s+([a-z]+)\b"
)
#: Capitalised words that cannot be the source's name as a subject.
_NOT_A_NAME = frozenset(
    {"this", "these", "that", "those", "such", "here", "there", "it", "i", "we", "the",
     "a", "an", "thus", "so", "but", "and", "or", "yet", "then", "later", "now", "what",
     "which", "who", "how", "why", "when", "where", "our", "my", "you", "one", "all",
     "no", "not", "if", "in", "on", "at", "of", "to", "for", "by", "with", "as"}
)  # fmt: skip
#: Self mention (Hyland 2005): the writer speaking. "I" only in capitals.
#: "us" only in lower case or as "Us": "the US" is the country.
_SELF_MENTION = re.compile(r"\bI\b|\b(?i:we|our|ours|ourselves|me|my|mine|myself)\b|\b(?:us|Us)\b")
#: A pointer back to what was cited (Halliday & Hasan 1976 reference and
#: conjunction): "this", "these", "such", "here", "thus", "therefore", "hence",
#: and "so" only where it opens a clause ("so depressed that" is degree).
_BACK_REFERENCE = re.compile(
    r"^\W*(?:this|these|such)\b"
    r"|\b(?:this|these|such)\s+(?!(?:is|are|was|were|be|been|being|has|have|had|may|might"
    r"|can|could|will|would|shall|should|must|do|does|did|that|as)\b)[a-z]"
    r"|\b(?:here|thus|therefore|hence|consequently|because|in other words"
    r"|that is to say|that is why|which is why|i\.\s?e\.)\b"
    r"|(?:^|[;:,]\s*)(?:and\s+)?so\b",
    re.IGNORECASE,
)
#: The cited words named as such ("his observations", "the words").
_CITED_WORDS = re.compile(
    r"\b(?:his|her|their|its|the|this|that|these|those|such)\s+(?:\w+\s+)?"
    r"(?:words?|views?|point|observations?|arguments?|claims?|meaning|remarks?|statements?"
    r"|sayings?|teaching|doctrine|position|account|testimony|language|phrase|definition"
    r"|thought|idea|principle|maxim|advice|counsel|answer|reply|description|conclusions?"
    r"|sentence|expression|metaphor|image|lesson|verdict|opinion|judgment|judgement)\b",
    re.IGNORECASE,
)
#: Attitude markers and boosters (Hyland 2005): the writer judging.
_WRITER_JUDGES = re.compile(
    r"\b(?:surely|obviously|plainly|clearly|evidently|certainly|indeed|of course|true|truly"
    r"|false|falsely|wrong|wrongly|rightly|mistaken|mistake|error|misstatement"
    r"|contradiction|absurd|absurdity|nonsense|wise|wisely|foolish|important|significant"
    r"|remarkable|striking|admirable|excellent|profound|valid|correct|incorrect|fair|unfair"
    r"|strange|curious|interesting|unfortunately|fortunately|justly|confirms?|confirmed"
    r"|agree|agrees|disagree|doubt|doubtless|undoubtedly)\b",
    re.IGNORECASE,
)


#: Where one clause of the writer's ends and the next begins: a semicolon, a
#: colon or a long dash.
_CLAUSE_BREAK = re.compile(r"\s*(?:[;:]|\u2014|--)\s*")


def _writer_voice(clause: str) -> bool:
    """The clause shows the writer speaking: self mention, a pointer back to
    the source, the cited words named, or a judgment (Hyland 2005)."""
    return bool(
        _SELF_MENTION.search(clause)
        or _BACK_REFERENCE.search(clause)
        or _CITED_WORDS.search(clause)
        or _WRITER_JUDGES.search(clause)
    )


def _reports_the_source(clause: str, names: frozenset) -> bool:
    """The clause is the source still talking: its subject is the source
    (he, she, they, the author, a name from the citing sentence) with a
    reporting verb (Hyland 1999), or it carries on the source's "that" clause."""
    s = clause.lstrip(" \t\n,;:.!?)]}\u2014-\u2013\"'“”‘’")
    s = re.sub(r"^\(?\d{1,3}\)\s*", "", s)  # a note number left after a quotation: "(14) And he"
    if _REPORT_CONTINUES.match(s):
        return True
    first = _WORD_RE.match(s)
    if first and first.group(0).lower() in _SOURCE_REPORTS_V3:
        return True  # "adds he", "says the apostle"
    m = _SOURCE_REPORT_OPENING.match(s)
    if not m:
        return False
    subj = m.group("subj")
    if subj[:1].isupper() and subj.split()[0].lower() not in {"he", "she", "they", "it"}:
        if not re.match(r"(?i)(?:the|this|that|these|those)\s", subj):
            # "Sinfield's history": the name with its possessive ending
            words = [re.sub(r"['\u2019]s$", "", w) for w in subj.split()]
            bare = {re.sub(r"['\u2019]s$", "", n) for n in names}
            if words[0].lower() in _NOT_A_NAME or not any(w in bare for w in words):
                return False  # "This shows", "Later botanists confirm"
    return not any(w in {"i", "we"} for w in m.group("mid").lower().split())


def _content_words(text: str) -> int:
    return sum(1 for w in _tokenize(text) if w.lower() not in STOP_WORDS and len(w) > 3)


#: A lead-in to the next quotation ("Let me quote from some typical cases"):
#: the writer brings in another source rather than commenting on this one.
_ANNOUNCES_QUOTE = re.compile(
    r"\b(?:let\s+(?:me|us)|I\s+(?:will|shall|now|may))\s+(?:quote|cite|give|read|turn)\b"
    r"|\bas\s+follows\b",
    re.IGNORECASE,
)


_PRONOUNS_3 = frozenset({"he", "she", "they", "it"})


def _another_source(clause: str) -> bool:
    """The clause opens on a named source of its own with a reporting verb
    ("York aptly offers a missiological understanding"): the writer has
    moved on to another source, so the clause is that source's report."""
    s = clause.lstrip(" \t\n,;:.!?)]}\u2014-\u2013\"'“”‘’")
    m = _SOURCE_REPORT_OPENING.match(s)
    if not m:
        return False
    first = m.group("subj").split()[0]
    # a name, not a capitalised opening word ("While it may be said")
    return first[:1].isupper() and first.lower() not in _NOT_A_NAME | STOP_WORDS | _PRONOUNS_3


def _writer_comment(text: str, names: frozenset, min_words: int, source: str = "") -> bool:
    """``text`` (quotations already removed) holds a clause that is the
    writer's own comment: not the source still talking, not another source,
    not a lead-in to the next quotation, with ``min_words`` content words, and
    with a plain sign of the writer's own voice (round 6: accepted only on
    such a sign, ``sources_v3.plain_writer_voice``). ``source`` is the citing
    sentence."""
    for clause in re.split(_CLAUSE_BREAK, text):
        if _content_words(clause) < min_words or _reports_the_source(clause, names):
            continue
        if _ANNOUNCES_QUOTE.search(clause) or _another_source(clause):
            continue
        if _src3.plain_writer_voice(clause, source) or _src3.reading_here(
            clause, _SOURCE_REPORTS_V3
        ):
            return True
    return False


def _without_quotations(text: str, spans: list[tuple[int, int]]) -> list[str]:
    """The pieces of ``text`` outside its quotations, in order."""
    out, cursor = [], 0
    for a, b in spans:
        out.append(text[cursor:a])
        cursor = b
    out.append(text[cursor:])
    return out


def _is_frame(piece: str) -> bool:
    """A piece between two quotations that only says who is speaking
    (", says Saint Teresa,", ", he says elsewhere,")."""
    words = _WORD_RE.findall(piece)
    return (
        0 < len(words) <= 8
        and ";" not in piece
        and any(w.lower() in _SOURCE_REPORTS_V3 for w in words)
    )


def _source_names(sentence: str) -> frozenset:
    """Capitalised words of the citing sentence: the source's name, if named."""
    return frozenset(
        w for w in re.findall(r"[A-Z][\w'’-]*", sentence) if w.lower() not in _NOT_A_NAME
    )


#: A clause that brings the source in: a reporting verb or "according to".
_BRINGS_SOURCE = re.compile(
    r"\b(?i:according\s+to|as\s+\w+\s+by)\b|\b(?:"
    + "|".join(sorted(_SOURCE_REPORTS_V3, key=len, reverse=True))
    + r")\b"
)


def _comment_in_sentence(sentence: str, names: frozenset) -> bool:
    """The writer comments on the source in the citing sentence itself, after
    it: after a quotation ("..., “All chairs are quite different,” he
    utters not merely a misstatement"), or, with no quotation, after a
    semicolon or colon ("Marcus Aurelius insists upon small things; it is
    because he has not hate or love enough")."""
    if _src3.attribution_at_end(sentence):
        return False  # "..., according to the Foundation.": all the source's
    spans, _ = _src3.quotation_spans(sentence)
    spans = [(a, b) for a, b in spans if len(sentence[a:b].split()) >= 1]
    if spans:
        pieces = _without_quotations(sentence, spans)[1:]  # after the first quotation
        tail = " ".join(p for p in pieces if not _is_frame(p))
        # the source is what runs up to the end of its last quotation
        return _writer_comment(tail, names, 2, sentence[: spans[-1][1]])
    # with no quotation: the clauses after the one that brings the source in,
    # past a semicolon, a colon or a dash ("His tendency to rely on memory, a
    # dash, Ignazio notes that ..., a dash, make it difficult for him to admit
    # that he might be wrong")
    clauses = re.split(_CLAUSE_BREAK, sentence)
    for i, clause in enumerate(clauses[:-1]):
        if _BRINGS_SOURCE.search(clause):
            source = " ".join(clauses[: i + 1])
            return _writer_comment(" ; ".join(clauses[i + 1 :]), names, 3, source)
    return False


def _comment_in_next(sentence: str, nxt: str, names: frozenset) -> bool:
    """The next sentence is the writer's own comment on the source: not the
    source's words (a quotation still open, or a sentence that opens on a
    quotation mark), not the source still talking, and in the writer's voice."""
    if _src3.quotation_spans(sentence)[1]:
        return False  # the quotation runs on: the next sentence is still the source's
    if nxt.lstrip()[:1] in "\"“‘'":
        return False
    spans, _ = _src3.quotation_spans(nxt)
    own = " ".join(_without_quotations(nxt, spans))
    first = re.split(_CLAUSE_BREAK, own, maxsplit=1)[0]
    if _reports_the_source(first, names) or _src3.pronoun_for_the_source(first):
        return False  # "And he gives a large number of examples"; "It pushes us"
    return _content_words(own) >= 4 and _writer_comment(own, names, 2, sentence)


_CONCESSIVE_MARKS = frozenset({"although", "though", "while", "whereas"})


def _comment_after_concession(doc, where, toks) -> bool:
    """ "Although, according to Fanon, violence is the key to decolonization,
    its true importance is questionable": the source sits in a concessive
    clause and the writer's own main clause answers it (Halliday & Hasan
    1976, concessive conjunction; Hyland 2005 on the writer conceding a
    source's point before taking a position). The main clause after the
    concessive one is judged as a comment."""
    if toks is None or where is None:
        return False
    a, b = where
    first = toks.get(a)
    if first is None:
        return False
    mark = first
    if first.lower_ == "even" and first.i + 1 < len(first.doc):
        mark = first.doc[first.i + 1]
    if mark.lower_ not in _CONCESSIVE_MARKS or mark.dep_ != "mark" or mark.head.dep_ != "advcl":
        return False
    sub = list(mark.head.subtree)
    end = sub[-1].idx + len(sub[-1].text)
    if end >= b or not _BRINGS_SOURCE.search(doc.clean[a:end]):
        return False
    tail = doc.clean[end:b]
    return _writer_comment(tail, _source_names(doc.clean[a:end]), 3, doc.clean[a:b])


#: How many sentences a quotation may run on past the citing sentence before
#: the run is taken as an unclosed mark rather than a block quotation.
_QUOTATION_RUNS_ON_MAX = 8


@once_per_paper
def source_integration_places_v3(doc) -> list[tuple[int, int]]:
    """(citing sentence, last sentence of its comment) for each source the
    writer comments on, as sentence indices. The source runs on to the
    sentence where its quotation closes (a block quotation of several
    sentences is one source); the comment is either in that sentence after
    the quotation, or the sentence after it. A teacher shown a place should
    see both the source and the comment, so the place covers both."""
    sents = doc.sentences
    citing_list = _citing_sentences_v3(doc)
    citing = set(citing_list)
    offsets = _sentence_offsets(doc)
    toks = _tokens_by_offset(doc)
    places = []
    for idx in citing_list:
        if _src3.unmarked_block_quote(sents[idx], _SOURCE_REPORTS_V3):
            continue  # "Grossman writes: Grendal fights ...": unmarked words
        names = _source_names(sents[idx])
        last, source = idx, sents[idx]
        while (
            _src3.quotation_spans(source)[1]
            and last + 1 < len(sents)
            and last - idx < _QUOTATION_RUNS_ON_MAX
            and (last + 1) not in citing
        ):
            last += 1
            source = source + " " + sents[last]
        if _comment_in_sentence(source, names) or (
            last == idx and _comment_after_concession(doc, offsets[idx], toks)
        ):
            places.append((idx, last))
        elif (
            last + 1 < len(sents)
            and (last + 1) not in citing
            and _comment_in_next(source, sents[last + 1], names)
        ):
            places.append((idx, last + 1))
    return places


# ── Contrast and concession at the opening of a sentence ─────────────────────
# Halliday & Hasan (1976, ch. 5) adversative and concessive conjunction links a
# sentence to what came before, so the word must open the sentence (or be set
# off by commas near its start: "It should be noted, however, that ..."). A
# "but" inside a sentence ("not regulations but descriptions") contrasts two
# phrases, and an enumerating "But lastly", a temporal "while a slave" and
# "yet" meaning "still" or "once more" set up no contrast.

_CONTRAST_START = (
    "however", "nevertheless", "nonetheless", "yet", "but", "although", "though",
    "even though", "while", "whilst", "whereas", "despite", "in spite of", "granted",
    "admittedly", "notwithstanding", "on the other hand", "in contrast", "by contrast",
    "conversely", "on the contrary", "even so", "all the same", "then again",
)  # fmt: skip
_CONTRAST_START_RE = re.compile(
    r"^(?:and\s*,?\s+)?("
    + "|".join(
        re.escape(p).replace(r"\ ", r"\s+") for p in sorted(_CONTRAST_START, key=len, reverse=True)
    )
    + r"|still(?=\s*,)|instead(?=\s*,|\s+(?:i|we|you|he|she|it|they|there)\s))(?![\w'])",
    re.IGNORECASE,
)
_CONTRAST_SET_OFF = re.compile(
    r",\s*(however|nevertheless|nonetheless|though|notwithstanding|admittedly|"
    r"on\s+the\s+other\s+hand|(?:in|by)\s+contrast|on\s+the\s+contrary)\s*[,;]",
    re.IGNORECASE,
)
_OBJECTION_FRAMES = (
    "it might be objected", "one might argue", "some would argue", "critics contend",
    "it could be said", "one could argue", "it may be objected", "some may argue",
)  # fmt: skip
_BUT_ENUMERATING = frozenset(
    {"lastly", "first", "firstly", "secondly", "thirdly", "finally", "further",
     "furthermore", "moreover", "besides", "again", "also"}
)  # fmt: skip
_YET_NOT_CONTRAST = frozenset({"once", "again", "more", "another", "further", "also"})
_WHILE_TEMPORAL = frozenset(
    {"a", "an", "yet", "still", "young", "here", "there", "in", "at", "on", "with", "under"}
)
_CONCESSION_CUES = re.compile(
    r"\b(may|might|could be|of course|certainly|to be sure|it is true|no doubt|admittedly"
    r"|granted)\b",
    re.IGNORECASE,
)


#: "Whilst the Parliaments existed", "While thus engaged": time, not contrast.
_WHILE_PAST_STATE = frozenset(
    {"was", "were", "existed", "lived", "remained", "stayed", "continued", "lasted", "thus", "so"}
)


#: Someone else's view, brought in to be answered (Swales 1990; Hyland 2005 on
#: engaging the reader's objections). With "may / might / could" the frame alone
#: says so; without it ("many people believe") only a contrast after it does.
_OTHERS = (
    r"(?:(?:some|many|most|other|a\s+lot\s+of|lots\s+of|several|certain|these|those|the\s+other)"
    r"\s+(?:\w+\s+)?(?:people|students?|kids|teachers?|parents|readers?|citizens|voters|drivers|"
    r"scientists|critics|opponents|individuals|americans|others|adults|teens|teenagers|folks|ones)"
    r"|some|many|others|people|critics|opponents|skeptics|someone|somebody|one|you)"
    r"(?:\s+(?:out\s+there|who\s+\w+(?:\s+\w+){0,4}))?"
)
_SAY_OR_THINK = (
    r"(?:say|think|argue|believe|claim|disagree|feel|object|complain|wonder|suggest|point\s+out|"
    r"assume|not\s+(?:agree|think|like|believe)|oppose|state|contend|thing)"
)
_LEAD = r"^(?:(?:now|so|and|also|first(?:ly)?|well|of\s+course|sure|yes)\s*,?\s+)?"
_OBJECTION_MODAL = re.compile(
    _LEAD
    + _OTHERS
    + r"\s+(?:(?:may|might|could|would|will)\s+(?:(?:also|even|still|then|just|try\s+to)\s+)?)"
    + _SAY_OR_THINK
    + r"\b(?!\s+(?:of|about\s+how|to\s+(?:your|him|her|them|my|the))\b)",
    re.IGNORECASE,
)
_OBJECTION_PLAIN = re.compile(
    _LEAD
    + r"(?:"
    + _OTHERS
    + r"\s+(?:(?:also|even|still|just|always|often|do)\s+)?"
    + r"(?:say|think|argue|believe|claim|disagree|feel|complain|assume|thing)"
    + r"|(?:we\s+(?:all\s+)?|i\s+(?:do\s+|can\s+|fully\s+|totally\s+)?|everyone\s+|you\s+may\s+)"
    + r"(?:know|understand|get|realize|see|admit|agree|relize)s?"
    + r"|(?:it|this|that|they)\s+(?:may|might)\s+(?:not\s+)?(?:sound|seem|look|be|appear|have)"
    + r"|it\s*(?:is|['\u2019]?s)\s+true|there\s+(?:may|might)\s+be|yes|sure"
    + r")\b",
    re.IGNORECASE,
)
#: The turn that answers it, later in the same sentence, with a clause after it.
_TURN = re.compile(
    r"[,;\s](?:but|however|yet)\s*,?\s+(?!(?:also|only|rather|not\s+only|for|to|of|in|a|an)\b)[a-z]",
    re.IGNORECASE,
)


def _concedes(s: str) -> bool:
    """The sentence opens with someone else's view or a point given up, then
    answers it: "Some might say it costs too much.", "I know it is hard, but we
    can do it."."""
    if _OBJECTION_MODAL.match(s):
        return not s.rstrip("\"'\u201d\u2019) ").endswith("?")
    m = _OBJECTION_PLAIN.match(s)
    if m is None:
        return False
    turn = _TURN.search(s, m.end())
    return turn is not None and not re.search(r"\bnot\s+(?:only|just)\b", s[: turn.start()], re.I)


def _opens_with_contrast_v3(sentence: str) -> bool:
    sentence = _spell.respell(sentence).text
    if not re.search(r"[.!?:;][\"'”’)\]_*]*\s*$", sentence) or _JOINED_SENTENCES.search(sentence):
        return False  # a fragment or two sentences joined: not one whole sentence
    s = sentence.lstrip(" \"'\u201c\u2018([\u2014-")
    m = _CONTRAST_START_RE.match(s)
    if m:
        word = re.sub(r"\s+", " ", m.group(1).lower())
        nxt = _words_after(s, m.end(), 1)
        nxt = nxt[0] if nxt else ""
        if word == "but" and nxt in _BUT_ENUMERATING:
            return False  # "But lastly": the next point in a list
        if word == "yet" and nxt in _YET_NOT_CONTRAST:
            return False  # "And yet once more"
        if word in {"while", "whilst"} and (nxt in _WHILE_TEMPORAL or nxt.endswith("ing")):
            return False  # "while a slave", "while walking": time
        if word in {"while", "whilst"}:
            clause = re.split(r"[,;:]", s[m.end() :], maxsplit=1)[0]
            cw = _WORD_RE.findall(clause.lower())
            if any(w in _WHILE_PAST_STATE for w in cw[:5]) and not ({"true", "not"} & set(cw)):
                return False  # "Whilst the Parliaments existed": while = during the time
        return True
    words = list(re.finditer(r"\S+", s))
    head = s[: words[min(len(words), 6) - 1].end()] if words else ""
    if _CONTRAST_SET_OFF.search(head):
        return True
    six = " ".join(_tokenize(s)[:6]).lower()
    if any(re.search(r"\b" + re.escape(p) + r"\b", six) for p in _OBJECTION_FRAMES):
        return True
    head10 = s[: words[min(len(words), 10) - 1].end()] if words else ""
    but = re.search(r",\s+but\b", head10, re.IGNORECASE)
    if but and _CONCESSION_CUES.search(s[: but.start()]):  # "X may be ..., but"
        return True
    return _concedes(s)


# ── Commands to the reader ───────────────────────────────────────────────────
# An imperative has a base-form verb and no subject (Biber et al. 1999,
# §3.13.3; Quirk et al. 1985, §11.24). Under FEATURE_SET=3 the verb is found by
# the spaCy parse, not a fixed list (habit audit 2026-12-10: the list missed
# "Start from liberty, and make the rule prove itself."): the sentence opens
# with a base-form verb (tag VB), optionally after "Please", "Do not",
# "Don't" or "Never", and that verb has no subject of its own and is not
# itself a subject or modifier ("Read more books is what he said" opens with
# a clause that is the subject; "Love is patient" opens with a noun). The verb
# heads the sentence (ROOT) or a clause the parser hung under a later one
# (advcl, ccomp: "Come, of course, if in your own judgment it is safe").
# "See Jowett, vol. iii., p. 448" is a citation, not a command.

#: Dependency roles an opening verb may hold and still head a command.
_IMPERATIVE_HEAD_DEPS = frozenset({"ROOT", "advcl", "ccomp"})
#: A subject of the opening verb: then it is not a command ("Be it so").
_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass", "csubj", "csubjpass", "expl"})
#: A finite verb or modal straight after the opening word: that word is its
#: subject, not a command ("Love is patient", "Swinburne himself might").
_FINITE_TAGS = frozenset({"MD", "VBZ", "VBD", "VBP"})
#: "Do not" / "Don't" before the verb of a negative command.
_NEGATIVE_OPENERS = frozenset({"not", "n't", "n\u2019t"})
#: "Let X ..., and we should be at peace": "let" meaning "if" (Quirk et al.
#: 1985, §15.30 on imperative-like conditions).
_LET_CONDITION = re.compile(
    r"[,;]\s*(?:and|then)\s+(?:we|you|it|they|he|she|i|there)\s+(?:should|would|shall|will|must|might)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _sentence_parse(nlp, sentence: str):
    """One parse for ``_opening_verb`` and ``_fronted_command``, which are
    asked about the same sentence one after the other."""
    return nlp(sentence)


@lru_cache(maxsize=4096)
def _opening_verb(sentence: str) -> tuple[bool, str]:
    """(the sentence opens with a command verb, the tag of its first word),
    by the spaCy parse of a sentence with its white space already collapsed
    (cached: the extractor and the evidence page ask about the same
    sentences). (False, "") without spaCy: prefer not counting."""
    from .tier5 import _get_nlp  # deferred, as in TextDoc.spacy_doc

    nlp = _get_nlp()
    if nlp == "unavailable":
        return False, ""
    toks = list(_sentence_parse(nlp, sentence))
    i = 0
    first = toks[0].lower_
    if first in {"please", "never"}:
        i = 1  # "Please read the notes.", "Never ban the game."
    elif first == "do" and len(toks) > 1 and toks[1].lower_ in _NEGATIVE_OPENERS:
        i = 2  # "Do not ban the game.", "Don't ban the game."
    verb = toks[min(i, len(toks) - 1)]
    if first == "please" and verb.tag_ == "VB" and verb.lower_ in {"come", "go"}:
        return True, toks[0].tag_  # "Please come visit us": the parser calls "come" a helper
    if verb.tag_ != "VB" or verb.dep_ not in _IMPERATIVE_HEAD_DEPS:
        return False, toks[0].tag_
    if not _is_verb_word(verb.lower_):
        return False, toks[0].tag_  # "NASAs plan ...": a word no list holds as a verb
    after = [t for t in toks[i + 1 : i + 3] if not t.is_punct]
    if after and after[0].lower_.endswith(("self", "selves")):
        after = after[1:]  # "Swinburne himself might ...": look past the reflexive
    if after and after[0].tag_ in _FINITE_TAGS:
        return False, toks[0].tag_  # "Love is patient": a noun subject and its verb
    # "Let us go", "Let the pamphlet be bought": spaCy can give "let" the
    # subject of the verb after it; the command is "let", so that is allowed.
    if verb.lower_ in _WISHES and after and after[0].lower_ == "to":
        return False, toks[0].tag_  # "Hope to see you there": the "I" is left out
    has_subject = any(c.dep_ in _SUBJECT_DEPS for c in verb.children)
    return verb.lower_ == "let" or not has_subject, toks[0].tag_


#: What may stand before the verb of a command: linking words, adverbs, a
#: phrase of time or place, a clause of condition or purpose ("So come and
#: see", "Finally, bring a friend", "If you are tired, go to bed").
_FRONTED_DEPS = frozenset(
    {"advmod", "cc", "prep", "advcl", "npadvmod", "intj", "punct", "aux", "neg", "dep"}
)


#: Before "to", a plain statement with its "I" left out, not a command.
_WISHES = frozenset({"hope", "want", "need", "wish"})


def _is_verb_word(word: str) -> bool:
    """A verb the word lists hold, or a misspelling of one ("beleive")."""
    from .prosodic import _base_words

    lists = _base_words()
    return lists is None or word in lists[0] or any(w in lists[0] for w in _misspelt.meant(word))


def _joined_to_condition(verb) -> bool:
    """ "If you like adventure then join us": right after "then" or the comma
    that closes an "if" or "when" clause, a plain verb with no subject of its
    own is a command, though the tagger calls it a present tense."""
    first, before = verb.doc[0], verb.doc[verb.i - 1]
    if first.lower_ not in {"if", "when"} and not (
        first.pos_ in {"ADV", "CCONJ"} and verb.doc[1].lower_ in {"if", "when"}
    ):
        return False
    return before.lower_ in {"then", ",", "please"} and any(
        c.dep_ == "advcl" and c.i < verb.i and any(g.dep_ in _SUBJECT_DEPS for g in c.children)
        for c in verb.children
    )


def _command_after_if(parsed) -> bool:
    """ "If you get bored, skip chapter nine": the tagger calls "skip" an
    adjective. A plain verb straight after the condition's comma, with a noun
    phrase and no verb of its own after it, is a command."""
    from .prosodic import _base_words

    if parsed[0].lower_ not in {"if", "when"}:
        return False
    comma = next((t for t in parsed if t.text == ","), None)
    if comma is None or comma.i + 2 >= len(parsed):
        return False
    verb, nxt = parsed[comma.i + 1], parsed[comma.i + 2]
    lists = _base_words()
    return (
        verb.tag_ in {"JJ", "NN"}
        and verb.dep_ == "ROOT"
        and lists is not None
        and verb.lower_ in lists[0]
        and nxt.pos_ in {"DET", "NOUN", "PROPN", "PRON"}
        and not any(t.tag_ in _FINITE_TAGS for t in parsed[comma.i + 2 :])
    )


@lru_cache(maxsize=4096)
def _fronted_command(sentence: str) -> bool:
    """A command whose verb is not the first word (Quirk et al. 1985, 11.24):
    the sentence's main verb is a base form with no subject and no helping
    verb except "do", and only fronted adjuncts come before it."""
    from .tier5 import _get_nlp  # deferred, as in _opening_verb

    nlp = _get_nlp()
    if nlp == "unavailable":
        return False
    parsed = _sentence_parse(nlp, sentence)
    roots = [t for t in parsed if t.dep_ == "ROOT"]
    if len(roots) != 1:
        return False
    verb = roots[0]
    if _command_after_if(parsed):
        return True
    # the tagger may call a subjectless plain form a present tense ("Finally,
    # thank the people who helped"): with no subject it is still a command
    if verb.tag_ not in {"VB", "VBP"} or verb.i == 0:
        return False
    if not _is_verb_word(verb.lower_):
        return False  # "When youvote for a senator ..."
    if verb.tag_ == "VBP" and (
        verb.pos_ == "AUX"
        or any(t.pos_ not in {"ADV", "CCONJ", "INTJ", "PUNCT"} for t in verb.doc[: verb.i])
        and not _joined_to_condition(verb)
    ):
        return False  # "Of this nature are all such causes": the subject follows
    if verb.i + 1 < len(verb.doc) and verb.doc[verb.i + 1].tag_ in _FINITE_TAGS:
        return False
    for c in verb.children:
        if c.dep_ in _SUBJECT_DEPS and verb.lower_ != "let":
            if c.i > verb.i and c.lower_.endswith("self"):
                continue  # "Always be yourself."
            return False
        if c.i < verb.i and c.tag_ == "WRB":
            return False  # "With that in mind, why ruin the air": a question
        if c.dep_ in {"aux", "auxpass"} and c.lower_ != "do":
            return False
        if c.i < verb.i and c.dep_ not in _FRONTED_DEPS:
            return False
    if verb.lower_ == "let" and verb.i + 1 < len(verb.doc) and verb.doc[verb.i + 1].lower_ == "me":
        return False  # "First, let me explain": announcing a move
    # a word straight before the verb that could be its subject was misread
    before = verb.doc[verb.i - 1]
    prior = next((t for t in reversed(verb.doc[: verb.i]) if t.pos_ not in {"ADV", "PUNCT"}), None)
    if prior is not None and prior.tag_ == "MD":
        return False  # "To argue the latter would, however, be vain"
    dont = next((c for c in verb.children if c.dep_ == "aux"), None)
    if dont is None and any(c.dep_ == "neg" and c.lower_ != "never" for c in verb.children):
        return False  # "Not be safer for boats."
    if dont is not None:
        # "So, these so called pilots sometimes don't land": they do have a subject
        lead = verb.doc[dont.i - 1] if dont.i else None
        while (
            lead is not None and lead.i > 0 and lead.pos_ in {"ADV", "PUNCT"} and lead.text != ","
        ):
            lead = verb.doc[lead.i - 1]
        if lead is not None and lead.pos_ in {"NOUN", "PROPN", "PRON", "NUM", "X"}:
            return False
    if before.is_alpha and before.pos_ == "ADV" and not _misspelt.is_known(before.lower_):
        return False  # "5 pepole choose": the subject, misspelled
    return before.pos_ not in {"NOUN", "PROPN", "PRON", "NUM", "DET"}


def _is_imperative_v3(sentence: str) -> bool:
    if not re.match(r"\s*[A-Za-z]", sentence):
        return False  # opens with a quotation mark, a number or a list marker
    s = sentence.strip()
    if re.search(r"\?[\"'”’)\]]*$", s):
        return False  # a question
    if not re.search(r"[.!;:][\"'”’)\]_*]*$", s):
        return False  # no closing mark: a heading or a list line
    words = re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)?", s)
    if re.search(r"[\"”’]\s*$", s) and not re.search(r"[“\"]", s[:-1].rstrip()):
        return False  # "Let me see you try it.”": the close of a character's speech
    first = words[0].lower()
    second = words[1].lower() if len(words) > 1 else ""
    if first == "let":
        if second == "me":
            return False  # "Let me begin by ...": the writer announcing a move
        if second != "us" and (
            "but" in [w.lower() for w in words[2:6]] or _LET_CONDITION.search(s)
        ):
            return False  # "Let the noble teachers but dissent, it is no matter"
    if first == "cf":
        return False  # "Cf. Miss Collet in ...": a pointer to a source
    if (
        first == "see"
        and second
        and re.search(r"\d", s)
        and (words[1][0].isupper() or second in {"also", "p", "pp", "vol", "ch"})
    ):
        return False  # "See Jowett, vol. iii., p. 448": a citation
    flat = " ".join(s.split())
    command, first_tag = _opening_verb(flat)
    if command:
        return True
    if _fronted_command(flat):
        return True
    if re.match(r"(?:Do not|Don['\u2019]t) [a-z]+\W", flat):
        return True  # "Don't rush.": the tagger misses it in so short a sentence
    # The tagger often reads a capitalised first word as a noun ("Follow law,
    # and ..." tagged as a noun), so a sentence it did not read as a command
    # is read again with that word in lower case, unless the word was read
    # as a name ("Baudelaire, like Flaubert, ..."), which lower case would
    # turn into a verb. A sentence set all in capitals ("LET US DEAL WITH
    # CAUSES.") is read in lower case throughout.
    if flat.isupper():
        return _opening_verb(flat.lower())[0]
    if first_tag in {"NNP", "NNPS"}:
        return False
    return _opening_verb(flat[0].lower() + flat[1:])[0]


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier3(doc: TextDoc) -> dict[str, float]:
    return {
        "epistemic_certainty_ratio": epistemic_certainty_ratio(doc),
        "hedging_density": hedging_density(doc),
        "assertion_density": assertion_density(doc),
        "source_integration_style": source_integration_style(doc),
        "counter_argument_ratio": counter_argument_ratio(doc),
        "claim_density": claim_density(doc),
        "question_ratio": question_ratio(doc),
        "imperative_density": imperative_density(doc),
        "first_person_ratio": first_person_ratio(doc),
        "appeal_to_authority_density": appeal_to_authority_density(doc),
        "conclusion_strategy_score": conclusion_strategy_score(doc),
        "theological_register_score": theological_register_score(doc),
    }
