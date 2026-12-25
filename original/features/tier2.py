"""
features/tier2.py — Tier 2: Discourse Analysis

Thirteen features that fingerprint how a writer organises information
on the page — largely genre-invariant, highly individual.

Approach: pure Python + regex. No dependency parser available in
offline deployment, so thematic progression uses sentence-level
subject-word overlap as a proxy for linear vs. constant-theme chaining.
"""

import functools
import math
import re
from collections import Counter

from ..constants import DISCOURSE_MARKERS, FUNCTION_WORDS, STOP_WORDS, TRANSITION_PHRASES
from . import feature_flags as _ff
from .rarefaction import expected_different_share
from .tier1 import TextDoc, _tokenize

# ── Helpers ──────────────────────────────────────────────────────────────────


def _content_words(sentence: str) -> list[str]:
    """Lower-cased non-stop alphabetic tokens in a sentence, deduplicated,
    in order of first appearance.  Order matters to callers that split a
    sentence's content words into a leading and trailing portion (e.g.
    theme/rheme position) — a set would discard that order and, since
    Python's string-hash iteration order varies per process, make such
    splits nondeterministic.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for w in re.findall(r"\b[a-zA-Z]{3,}\b", sentence):
        lw = w.lower()
        if lw in STOP_WORDS or lw in FUNCTION_WORDS:
            continue
        if lw not in seen:
            seen.add(lw)
            ordered.append(lw)
    return ordered


def _find_discourse_markers(text: str):
    """Return list of (marker, category) found in text (lower-cased)."""
    if _ff.lexicon_v2():
        from .lexicon_v2 import discourse_markers

        return discourse_markers(text)
    lower = text.lower()
    found = []
    for marker, cat in DISCOURSE_MARKERS.items():
        # Use word-boundary matching for single words, plain search for phrases
        if " " in marker:
            if marker in lower:
                found.append((marker, cat))
        else:
            if re.search(r"\b" + re.escape(marker) + r"\b", lower):
                found.append((marker, cat))
    return found


# ── Feature extractors ───────────────────────────────────────────────────────


def _share_parse(doc: TextDoc) -> None:
    """FEATURE_SET=3: hand the paper's own spaCy parse to the linking-word rules
    (``lexicon_v2._link_v3``), which read it by text, so it is not parsed twice."""
    if _ff.text_v3():
        from .lexicon_v2 import remember_parse

        remember_parse(doc.clean, doc.spacy_doc)


def discourse_marker_density(doc: TextDoc) -> float:
    """Total discourse markers per 100 words: each different marker once, or
    under FEATURE_SET=3 every linking use (``lexicon_v2.marker_uses_v3``)."""
    if not doc.word_count:
        return 0.0
    _share_parse(doc)
    markers = _find_discourse_markers(doc.clean)
    return len(markers) / doc.word_count * 100


def _marker_category_ratios(doc: TextDoc) -> dict[str, float]:
    """Fraction of all markers belonging to each category. Under
    FEATURE_SET=3 the markers are every linking use, so a family's share is
    its uses over all linking uses."""
    _share_parse(doc)
    markers = _find_discourse_markers(doc.clean)
    if not markers:
        return {"additive": 0.0, "adversative": 0.0, "causal": 0.0, "temporal": 0.0}
    cats = Counter(cat for _, cat in markers)
    total = len(markers)
    return {
        "additive": cats.get("additive", 0) / total,
        "adversative": cats.get("adversative", 0) / total,
        "causal": cats.get("causal", 0) / total,
        "temporal": cats.get("temporal", 0) / total,
    }


def additive_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["additive"]


def adversative_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["adversative"]


def causal_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["causal"]


def temporal_ratio(doc: TextDoc) -> float:
    return _marker_category_ratios(doc)["temporal"]


def thematic_progression_score(doc: TextDoc) -> float:
    """
    Proxy for linear vs. constant-theme progression.

    For each adjacent sentence pair (A, B):
    - 'linear'  if B's subject area (first third of B's content words)
                overlaps with A's rheme (last third of A's content words)
    - 'constant' if B's subject area overlaps with A's subject area (first third)

    score = linear_count / max(1, pair_count)
    Higher = more linear (new information chaining).
    """
    if _ff.text_v3():
        return _thematic_progression_v3(doc)
    sents = doc.sentences
    if len(sents) < 2:
        return 0.5  # indeterminate

    linear_count = 0
    constant_count = 0
    pairs = 0

    for i in range(1, len(sents)):
        cw_prev = _content_words(sents[i - 1])
        cw_curr = _content_words(sents[i])
        if not cw_prev or not cw_curr:
            continue

        n_prev = max(1, len(cw_prev))
        n_curr = max(1, len(cw_curr))

        # Rheme = last half of previous sentence's content words
        rheme_prev = set(cw_prev[n_prev // 2 :])
        # Theme = first half of previous sentence's content words
        theme_prev = set(cw_prev[: max(1, n_prev // 2)])
        # Theme of current sentence
        theme_curr = set(cw_curr[: max(1, n_curr // 2)])

        if theme_curr & rheme_prev:
            linear_count += 1
        if theme_curr & theme_prev:
            constant_count += 1
        pairs += 1

    if pairs == 0:
        return 0.5
    return linear_count / pairs


def pronoun_reference_density(doc: TextDoc) -> float:
    """Anaphoric pronouns (he/she/it/they/this/that/these/those) per sentence."""
    if _ff.text_v3():
        return _pronoun_reference_v3(doc)
    if not doc.sentence_count:
        return 0.0
    anaphoric = {
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "it",
        "its",
        "they",
        "them",
        "their",
        "this",
        "that",
        "these",
        "those",
        "such",
        "the former",
        "the latter",
    }
    count = sum(1 for w in doc.lower_words if w in anaphoric)
    return count / doc.sentence_count


def lexical_chain_density(doc: TextDoc) -> float:
    """
    Mean Jaccard similarity of content-word sets in adjacent sentences.
    High = student reuses vocabulary across sentence boundaries (cohesion).
    """
    if _ff.text_v3():
        return _lexical_chain_v3(doc)
    sents = doc.sentences
    if len(sents) < 2:
        return 0.0

    scores = []
    for i in range(1, len(sents)):
        a = set(_content_words(sents[i - 1]))
        b = set(_content_words(sents[i]))
        if not a or not b:
            continue
        intersection = len(a & b)
        union = len(a | b)
        if union > 0:  # pragma: no branch — unreachable: a and b are both
            # non-empty sets here (the `not a or not b` check above already
            # `continue`d otherwise), and the union of two non-empty sets
            # always has cardinality >= 1.
            scores.append(intersection / union)

    return sum(scores) / len(scores) if scores else 0.0


def paragraph_topic_position(doc: TextDoc) -> float:
    """
    Fraction of paragraphs where the first sentence has the highest
    lexical density (content words / total words) — a proxy for
    fronted topic sentences.
    """
    paras = doc.paragraphs
    if not paras:  # pragma: no cover — unreachable: TextDoc.paragraphs is
        # built by _split_paragraphs (tier1.py), which always falls back to
        # `[[text]]` when no paragraph survives splitting — it can never
        # return an empty list, even for empty/whitespace-only text.
        return 0.5

    if _ff.text_v3():
        flags = paragraph_topic_flags(doc)
        return paragraph_topic_share(sum(1 for f in flags if f), doc)
    fronted = sum(1 for para in paras if _paragraph_fronted(para))
    return fronted / len(paras)


# ── FEATURE_SET=3: which blocks are paragraphs ───────────────────────────────
#
# A topic sentence states the point the rest of its paragraph develops
# (Braddock 1974, "The frequency and placement of topic sentences in
# expository prose"). Only a paragraph of prose can have one, so blocks that
# are not prose paragraphs are left out of both counts: a salutation ("To the
# People of the State of New York:"), a signature or numeral ("PUBLIUS.",
# "II."), a line in capitals ("BE YE HOLY, FOR I AM HOLY."), a footnote ("[2]
# Idem, page 181."), a short exclamation ("Most holy God!") and a paragraph
# that opens with dialogue (a quotation, or "She said: \"..."), which is a
# turn in a story rather than a paragraph with a point, and a block that
# starts mid-sentence (lower case). Headings are already
# left out by ``text_rules.paragraphs_of``. Which sentence carries the point
# is read as before (``_paragraph_fronted``).

# Round 4: a note may be labelled by a letter as well as a number ("[F] This
# solves the third.", the editor's notes in a Gutenberg Boethius).
_FOOTNOTE_OPEN = re.compile(r"^\s*(?:\[(?:\d+|[A-Z])\]|\(\d+\)|\d+[.)]?\s)")
_QUOTE_OPEN = "\"'\u201c\u2018"
_SPEECH_OPEN = re.compile(
    r"\b(?:said|says|replied|asked|cried|answered|exclaimed)\b[^\"\u201c.!?]{0,30}?"
    r"(?:[,:]\s*|\s)[\"\u201c\u2018]",
    re.I,
)
#: A first sentence this short and in capitals, or ending in ":" or "!", is a
#: label or an address rather than prose (text_rules.HEADING_MAX_WORDS).
HEADING_LIKE_WORDS = 12
#: A one-sentence block shorter than this is a signature or numeral.
MIN_PROSE_WORDS = 4


# Round 2 (answer key on fs3 places). Three more kinds of block are left out:
# * a one-sentence block shorter than ``MIN_SINGLE_SENTENCE_WORDS`` words: a
#   line of a story ("He said he wouldn't like to do that."), a heading the
#   splitter kept ("Humility in the Teaching of Jesus."), an accounts line
#   ("To the growing interest ..., five lacs."). A one-sentence paragraph has
#   no rest to develop, so only a full-length one is read as a paragraph.
# * a narrative paragraph: its first sentence reports what a named person, or
#   "he" / "she", did, in the past tense ("Archie found Lord Seacliff seated
#   on his bed."). A narrative clause reports an event in a sequence (Labov &
#   Waletzky 1967) rather than stating a point for the paragraph to develop.
# * licence boilerplate added by a text archive ("Project Gutenberg"), and a
#   prayer addressed to God ("O my Father!"), which has no topic sentence.
MIN_SINGLE_SENTENCE_WORDS = 15
_NARRATIVE_PRONOUNS = frozenset({"he", "she"})
_VOCATIVE = re.compile(r"\bO\s+(?:my\s+|our\s+)?(?:God|Lord|Father|Jesus|Christ)\b")
_ARCHIVE_BOILERPLATE = re.compile(r"\bProject\s+Gutenberg\b", re.I)
_PAST_FALLBACK = re.compile(
    r"^(?:He|She|(?:Mr\.|Mrs\.|Miss|Lord|Lady)?\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+"
    r"(?:\w+ly\s+)?(?:was|were|had|did|said|found|went|came|saw|took|felt)\b"
)


# Round 3 (answer key on fs3 places, holdout misses read as kinds, tuned on
# the dev split only). Four more kinds of block are left out:
# * a one-sentence paragraph, whatever its length. A topic sentence states the
#   point the rest of its paragraph develops (Braddock 1974); a paragraph with
#   no rest cannot show the habit either way. On the dev papers the one-
#   sentence blocks the rule still counted were mostly list items ("1st,
#   Whether ..."), extract headers, lines of accounts, a line of verse and
#   lead-ins ending in "viz." or ":".
# * a first sentence of fewer than ``MIN_PROSE_WORDS`` words ("First.",
#   "Secondly."): an enumerator split off as a sentence.
# * a first sentence that is not a clause: no finite main verb ("Captain Silas
#   H. Stringharn, now on the retired list, for distinguished services in the
#   capture of Forts Hatteras and Clark."), or that ends with a colon or
#   "viz." (it introduces a list or quotation), or that ends at a scripture
#   or section reference ("The Apostle Paul writes in Rom. viii."), where the
#   sentence was cut at the reference.
# * more narrative openings (Labov & Waletzky 1967): the writer telling a
#   story in the first person ("Not long after, one Sunday night I saw another
#   man ..."), unless the verb is about the writer's own text ("I argued",
#   "we showed"); and a past-tense opening followed by a past-tense sentence
#   about "he" / "she" ("The valet seemed to disapprove of this levity. He
#   shook his head ...").
_LEAD_IN_END = re.compile(
    r"(?::|\bviz\.|\b[ivxlc]+\.|\b(?:[Cc]h|[Cc]hap|[Vv]er|[Vv]ol|pp?|[Ss]ect)\.(?:\s*\d+\.?)?)"
    r"[\"'\u201d\u2019)]*$"
)  # a lower-case numeral: "Rom. viii.", not "John Paul II."
#: Past-tense verbs by which a writer reports their own text, not a story
#: (Hyland 2005 on endophoric and frame markers).
_TEXT_VERBS = frozenset(
    {"argued", "showed", "shown", "noted", "observed", "mentioned", "stated",
     "suggested", "explained", "discussed", "considered", "remarked", "proposed",
     "endeavored", "endeavoured", "attempted", "promised", "assigned", "pointed",
     "concluded", "examined", "described", "defined"}
)  # fmt: skip


def _sentence_span(sentence: str, doc: TextDoc | None):
    """``sentence`` parsed on its own by the shared spaCy pipeline, or None
    (no ``doc``, or spaCy unavailable). On its own, because in the paper's
    parse a clause can hang from a word of the sentence before."""
    if doc is None or doc.spacy_doc is None:
        return None
    parsed = _parse_sentence(" ".join(sentence.split()))
    return parsed[:] if parsed is not None else None


@functools.lru_cache(maxsize=512)
def _parse_sentence(sentence: str):
    from .tier5 import _get_nlp  # deferred, as in tier1.TextDoc.spacy_doc

    nlp = _get_nlp()
    return None if nlp == "unavailable" else nlp(sentence)


def _finite_main_verb(parsed) -> bool:
    """The span has a finite verb outside a relative clause, or is a command
    ("Let each colony be divided ..."). Read from the tags rather than the
    tree alone: the small parser often hangs an old sentence's main verb from
    a noun, so a finite verb anywhere but a relative clause counts."""
    root = parsed.root
    if root.tag_ == "VB" and root.pos_ == "VERB" and root.i == parsed.start:
        return True  # a command
    for t in parsed:
        head = t if t.dep_ not in {"aux", "auxpass"} else t.head
        if head.dep_ == "relcl":
            continue
        if t.tag_ in {"VBD", "VBZ", "VBP", "MD"}:
            return True
        # A verb with its own subject that the tagger read as a participle or
        # a bare form ("a second opportunity offered", "the causes arise").
        if (
            t.pos_ in {"VERB", "AUX"}
            and t.tag_ in {"VBN", "VB"}
            and any(c.dep_ in {"nsubj", "nsubjpass"} for c in t.children)
            and not any(c.tag_ == "TO" for c in t.children)
        ):
            return True
    return False


def _past_about_he_she(parsed) -> bool:
    root = parsed.root
    tags = {root.tag_} | {c.tag_ for c in root.children if c.dep_ in {"aux", "auxpass"}}
    subj = [c for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
    return "VBD" in tags and bool(subj) and subj[0].lower_ in _NARRATIVE_PRONOUNS


def _not_a_clause_opening(para: list[str], doc: TextDoc | None) -> bool:
    """Round 3 (see the note above): the first sentence is an enumerator, a
    lead-in or a fragment, or the paragraph tells a story."""
    first = " ".join(para[0].split())
    if len(first.split()) < MIN_PROSE_WORDS or _LEAD_IN_END.search(first):
        return True
    parsed = _sentence_span(first, doc)
    if parsed is None:
        return False
    if not _finite_main_verb(parsed):
        return True
    root = parsed.root
    tags = {root.tag_} | {c.tag_ for c in root.children if c.dep_ in {"aux", "auxpass"}}
    if root.tag_ == "VBN" and not (tags - {"VBN"}):
        tags.add("VBD")
    if "VBD" not in tags:
        return False
    subj = [c for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
    if subj and subj[0].lower_ in {"i", "we"} and root.lower_ not in _TEXT_VERBS:
        return True  # "one Sunday night I saw another man ...": a story told
    if len(para) > 1:
        second = _sentence_span(para[1], doc)
        if second is not None and _past_about_he_she(second):
            return True  # "The valet seemed to disapprove. He shook his head."
    return False


def _narrative_opening(sentence: str, doc: TextDoc | None, alone: bool = False) -> bool:
    """The sentence reports a past event in a story (see the note above). With
    spaCy: the main verb (or its auxiliary) is in the past tense and its
    subject is a person's name, he / she, a person's possession ("Archie's
    voice"), or a character brought in with "a" ("A young man enlisted"); a
    paragraph that is one past-tense sentence (``alone``) is a line of a story
    whatever its subject, unless the writer speaks of their own work ("My last
    paper assigned ..."). Without spaCy, a
    short pattern for a name or he / she before a past-tense verb."""
    parsed = None
    if doc is not None:
        norm = " ".join(sentence.split())
        i = doc.clean.find(norm)
        spacy_doc = doc.spacy_doc if i != -1 else None
        if spacy_doc is not None:
            parsed = spacy_doc.char_span(i, i + len(norm), alignment_mode="expand")
    if parsed is None:
        return bool(_PAST_FALLBACK.match(sentence.strip()))
    root = parsed.root
    if root.pos_ not in {"VERB", "AUX"}:
        return False
    aux = [c.tag_ for c in root.children if c.dep_ in {"aux", "auxpass"}]
    tags = {root.tag_, *aux}
    if root.tag_ == "VBN" and not aux:
        tags.add("VBD")  # a finite past verb the tagger read as a participle
    if "VBD" not in tags:
        return False
    subj = [c for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
    first_person = {"i", "we", "my", "our"}
    if subj and (
        subj[0].lower_ in first_person or any(c.lower_ in first_person for c in subj[0].children)
    ):
        return False  # "My last paper assigned ...": the writer looking back, not a story
    if alone:
        return True
    if not subj:
        return False
    s = subj[0]
    if s.pos_ == "PROPN" and s.ent_type_ in {"PERSON", ""}:
        return True
    if s.lower_ in _NARRATIVE_PRONOUNS:
        return True
    return any(
        (c.dep_ == "det" and c.lower_ in {"a", "an"})  # "A young man enlisted"
        or (c.dep_ == "poss" and c.pos_ == "PROPN" and c.ent_type_ in {"PERSON", ""})
        for c in s.children
    )  # or "Archie's voice had trailed off"


def _not_a_prose_paragraph(para: list[str], doc: TextDoc | None = None) -> bool:
    """A block that is not a paragraph of prose (see the notes above)."""
    first = para[0].strip()
    words = first.split()
    if _FOOTNOTE_OPEN.match(first) or first[:1] in _QUOTE_OPEN or _SPEECH_OPEN.search(first):
        return True
    if first[:1].islower():
        return True  # starts mid-sentence: what came before was cut off as a heading
    if len(words) <= HEADING_LIKE_WORDS and first[-1:] in {":", "!"}:
        return True  # "To the People of the State of New York:", "Most holy God!"
    letters = [c for c in first if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        return True  # "BE YE HOLY, FOR I AM HOLY.", "PUBLIUS.", "II."
    if len(para) == 1 and len(words) < MIN_PROSE_WORDS:
        return True
    if len(para) == 1 and len(words) < MIN_SINGLE_SENTENCE_WORDS:
        return True
    if any(_ARCHIVE_BOILERPLATE.search(s) for s in para):
        return True
    if _VOCATIVE.search(first):
        return True  # "And hear my prayer, O my Father!": a prayer, addressed
    if len(para) == 1:
        return True  # round 3: a one-sentence paragraph has no rest to develop
    if _not_a_clause_opening(para, doc):
        return True
    return _narrative_opening(first, doc, alone=len(para) == 1)


# Round 4 (labelling brief, decision 4 of 2026-12-08). A topic sentence is an
# assertion: it states the point the rest of the paragraph develops (Braddock
# 1974). A paragraph that opens with a rhetorical question, an exclamation, an
# address to someone (apostrophe) or a prayer or plea, or a lament, opens with
# something that asserts nothing, so it does NOT open with its topic sentence.
# Such a paragraph is still a paragraph of prose with a point somewhere (later,
# or implied), as Braddock counted it, so it stays in the measure and counts as
# "not topic first" (False), rather than being left out (None) like the blocks
# above that are not prose paragraphs at all. The kinds, each a plain rule:
# * a question or an exclamation: the first sentence ends with "?" or "!"
#   (closing quotes, brackets and note marks such as "(1)" are looked past).
#   Sentence types by end mark follow Quirk et al. 1985 (questions and
#   exclamations, as against statements).
# * an opening interjection: "O", "Oh", "Ah", "Alas" or "Lo" at the start
#   ("O memorable time, ...", "O Thou, my hope ..."), the classic mark of
#   apostrophe and exclamation (Quirk et al. 1985 on interjections).
# * an address (vocative): a name for the one addressed ("Lord", "God",
#   "Father", "brethren", "children", "friends", "reader", "thou hellish
#   torrent") at the start or set off by commas ("Yet, Lord, to Thee ..."),
#   in a sentence that speaks to that person: it holds a second-person word
#   ("you", "thou", "thee", "thy") or opens with a command ("Permit me, Lord,
#   to seek further."). A vocative names the one spoken to and sits outside
#   the clause (Quirk et al. 1985); without the second-person check "In 1520,
#   God, according to Luther, ..." would read as an address.
# * a lament: "alas", "woe is me", "poor wretch" ("but I, poor wretch, foamed
#   like a troubled sea"). It voices grief rather than stating a point.
# * a "For" of reason: the first sentence opens with "For" joining a clause
#   ("For so doth pride imitate exaltedness", "For we know that ..."). Causal
#   "for" gives the ground of what was said before (Halliday & Hasan 1976 on
#   causal conjunction; Quirk et al. 1985), so the paragraph opens by
#   supporting an earlier point, not by stating its own. "For" before a noun
#   phrase ("For the Catholic pastor, ...", "For this reason ...") is a
#   preposition and is not matched.
_TRAILING_MARKS = re.compile(r"(?:\s|[\"'\u201d\u2019)\]]|\(\d+\)|\[\d+\])+$")
_INTERJECTION_OPEN = re.compile(
    r"^(?:(?:And|But|Yet|Now|Nay)\s*,?\s+)?(?:O|Oh|Ah|Alas|Lo)(?=[\s,!])"
)
_ADDRESS_HEAD = (
    r"(?:O\s+)?(?:(?:[Mm]y|[Oo]ur|[Dd]ear|[Gg]ood|[Hh]oly|[Bb]lessed|[Bb]eloved|[Mm]ost\s+\w+)\s+)*"
    r"(?:Lord|God|Father|Jesus|Christ|Saviou?r|Master|[Bb]rethren|[Bb]rothers|[Ss]isters"
    r"|[Cc]hildren|[Ff]riends|[Rr]eader|[Hh]earers|[Tt]hou(?:\s+[a-z]+){0,3})"
)
_ADDRESS = re.compile(
    r"(?:^(?:(?:And|But|Yet|Now|Nay)(?:\s+yet)?\s*,?\s+)?|,\s*)" + _ADDRESS_HEAD + r"\s*[,!]"
)
_SECOND_PERSON = re.compile(
    r"\b(?:you|your|yours|yourself|yourselves|ye|thou|thee|thy|thine|thyself)\b", re.I
)
#: Verbs of a plea or prayer, read as a command when spaCy is unavailable.
_PLEA_VERBS = frozenset(
    {"permit", "grant", "give", "let", "hear", "forgive", "help", "teach", "remember",
     "deliver", "save", "suffer", "behold", "look", "have", "bless", "keep", "show"}
)  # fmt: skip
_LAMENT = re.compile(
    r"\b(?:alas|woe\s+is\s+me|woe\s+(?:to|unto)\s+(?:me|us)|poor\s+wretch"
    r"|wretch(?:ed)?\s+(?:man\s+)?that\s+I)\b",
    re.I,
)
_CAUSAL_FOR = re.compile(
    r"^For\s+(?:so|if|as|though|although|when|since|it|we|he|she|they|I|thou|ye|you|there)"
    r"\b(?!,)"
)


def _opens_with_command(sentence: str, doc: TextDoc | None) -> bool:
    """The sentence opens with a verb in its base form ("Permit me, Lord")."""
    parsed = _sentence_span(sentence, doc)
    if parsed is not None and len(parsed):
        first = parsed[0]
        return first.tag_ == "VB" and first.pos_ == "VERB"
    word = re.match(r"[A-Za-z]+", sentence)
    return bool(word) and word.group(0).lower() in _PLEA_VERBS


def _not_a_statement_opening(sentence: str, doc: TextDoc | None) -> bool:
    """FEATURE_SET=3, round 4 (see the note above): the paragraph opens with a
    question, an exclamation, an address, a prayer or plea, a lament, or a
    "For" giving the reason for something said before."""
    first = " ".join(sentence.split())
    end = _TRAILING_MARKS.sub("", first)
    if end[-1:] in {"?", "!"}:
        return True
    if _INTERJECTION_OPEN.match(first) or _LAMENT.search(first) or _CAUSAL_FOR.match(first):
        return True
    if _ADDRESS.search(first):
        return bool(_SECOND_PERSON.search(first)) or _opens_with_command(first, doc)
    return False


def paragraph_topic_flags(doc: TextDoc) -> list[bool | None]:
    """FEATURE_SET=3, one entry per ``doc.paragraphs``: True when the paragraph
    opens with its topic sentence, False when not, None when it is left out
    (``_not_a_prose_paragraph``). original/evidence.py quotes the True ones."""
    flags: list[bool | None] = []
    for para in doc.paragraphs:
        if _not_a_prose_paragraph(para, doc):
            flags.append(None)
        elif _not_a_statement_opening(para[0], doc):
            flags.append(False)  # a prose paragraph that does not open with its point
        else:
            flags.append(_paragraph_fronted(para))
    return flags


def paragraph_topic_share(n: int, doc: TextDoc) -> float:
    """paragraph_topic_position from its count of opening sentences: over every
    paragraph, or under FEATURE_SET=3 over the paragraphs counted; 0.5 when
    there are none."""
    if _ff.text_v3():
        total = sum(1 for f in paragraph_topic_flags(doc) if f is not None)
    else:
        total = len(doc.paragraphs)
    return n / total if total else 0.5


def _paragraph_fronted(para: list[str]) -> bool:
    """paragraph_topic_position's rule for one paragraph: its first sentence has
    the highest share of content words (a one-sentence paragraph counts).
    Shared with original/evidence.py, which quotes those first sentences."""
    if len(para) < 2:
        return True  # single-sentence paragraph trivially fronted
    densities = []
    for sent in para:
        toks = _tokenize(sent)
        if not toks:
            densities.append(0.0)
            continue
        cw = [t for t in toks if t.lower() not in STOP_WORDS and t.isalpha()]
        densities.append(len(cw) / len(toks))
    return bool(densities) and densities[0] == max(densities)


def avg_paragraph_length(doc: TextDoc) -> float:
    """Mean sentences per paragraph."""
    if _ff.text_v3():
        return _avg_paragraph_length_v3(doc)
    paras = doc.paragraphs
    if not paras:  # pragma: no cover — unreachable: same guarantee as
        # paragraph_topic_position above — _split_paragraphs never returns [].
        return float(doc.sentence_count)
    return sum(len(p) for p in paras) / len(paras)


def sentence_opener_variety(doc: TextDoc) -> float:
    """
    Shannon entropy over the distribution of sentence-opening word classes.
    We approximate word class by pattern:
      - pronoun opener (I, We, He, She, They, It, This, That, These, Those)
      - conjunction opener (Although, While, Despite, Since, When, After, …)
      - adverbial opener (However, Furthermore, Therefore, Moreover, …)
      - nominal opener (The, A, An + noun)
      - verb opener (gerund or verb-first)
      - other

    Normalised by log2(6) so 1.0 = perfectly uniform distribution.
    """
    if _ff.text_v3():
        return _sentence_opener_variety_v3(doc)
    PRONOUN_OPENERS = {"i", "we", "he", "she", "they", "it", "this", "that", "these", "those"}
    CONJUNCTION_OPENERS = {
        "although",
        "while",
        "despite",
        "since",
        "when",
        "after",
        "before",
        "because",
        "if",
        "unless",
        "until",
        "though",
        "whereas",
    }
    ADVERBIAL_OPENERS = {
        "however",
        "furthermore",
        "therefore",
        "moreover",
        "consequently",
        "thus",
        "hence",
        "additionally",
        "nevertheless",
        "nonetheless",
        "first",
        "second",
        "third",
        "finally",
        "next",
        "then",
        "initially",
        "subsequently",
        "ultimately",
        "accordingly",
        "indeed",
        "clearly",
    }

    classes = []
    for sent in doc.sentences:
        first = re.match(r"\b(\w+)", sent)
        if not first:
            classes.append("other")
            continue
        w = first.group(1).lower()
        if w in PRONOUN_OPENERS:
            classes.append("pronoun")
        elif w in CONJUNCTION_OPENERS:
            classes.append("conjunction")
        elif w in ADVERBIAL_OPENERS:
            classes.append("adverbial")
        elif w in {"the", "a", "an"}:
            classes.append("nominal")
        elif sent.strip()[:1].islower():
            classes.append("continuation")
        else:
            classes.append("other")

    if not classes:
        return 0.0

    counts = Counter(classes)
    n = len(classes)
    entropy = -sum((c / n) * math.log2(c / n) for c in counts.values() if c > 0)
    max_entropy = math.log2(6)  # 6 categories
    return min(entropy / max_entropy, 1.0)


def cohesion_device_ratio(doc: TextDoc) -> float:
    """
    (pronoun_tokens + discourse_marker_tokens + repeated_content_noun_tokens)
    / total word tokens.
    """
    if _ff.text_v3():
        return _cohesion_device_ratio_v3(doc)
    if not doc.word_count:
        return 0.0

    # Pronouns
    all_pronouns = {
        "i",
        "me",
        "my",
        "mine",
        "myself",
        "we",
        "us",
        "our",
        "ours",
        "ourselves",
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "they",
        "them",
        "their",
        "it",
        "its",
        "this",
        "that",
        "these",
        "those",
        "such",
        "one",
    }
    pron_count = sum(1 for w in doc.lower_words if w in all_pronouns)

    # Discourse markers (token count)
    dm_count = len(_find_discourse_markers(doc.clean))

    # Repeated content nouns: words ≥4 chars, non-stop, appearing ≥2 times
    freq = Counter(doc.lower_words)
    repeated = sum(v for w, v in freq.items() if len(w) >= 4 and w not in STOP_WORDS and v >= 2)

    total_cohesive = pron_count + dm_count + repeated
    return min(total_cohesive / doc.word_count, 1.0)


def transition_density(doc: TextDoc) -> float:
    """Transition phrases per 100 words."""
    if not doc.word_count:
        return 0.0
    if _ff.lexicon_v2():
        from .lexicon_v2 import transition_spans

        return len(transition_spans(doc)) / doc.word_count * 100
    lower = doc.clean.lower()
    count = 0
    for phrase in TRANSITION_PHRASES:
        if " " in phrase:
            count += lower.count(phrase)
        else:
            count += len(re.findall(r"\b" + re.escape(phrase) + r"\b", lower))
    return count / doc.word_count * 100


# ── FEATURE_SET=3: structure habits (whole-paper numbers) ────────────────────
#
# The 2026-12-07 review of the whole-paper habits found these six counting
# something other than their names (/tmp review "structure" group). Under
# ``feature_flags.text_v3()`` each now counts what its name says, following a
# published definition named at its function. With FEATURE_SET unset, 1 or 2
# none of this runs. Word classes come from the paper's own spaCy parse
# (``TextDoc.spacy_doc``); without spaCy each falls back to its old rule.

#: Verbs too light to tie sentences together by repetition (Hoey 1991 leaves
#: grammatical and delexical words out of lexical repetition).
_LIGHT_VERBS = frozenset({"be", "have", "do", "say", "make", "go", "get"})
_CONTENT_POS = frozenset({"NOUN", "PROPN", "VERB", "ADJ"})
_lemmatizer = None


def _lemma(tok) -> str:
    """Lower-case base form. The shared pipeline runs without its lemmatizer,
    so its rule lemmatizer is asked directly (``rule_lemmatize`` returns the
    lemma and sets nothing on the token, so other habits reading the same
    parse see no difference). A plural that opens a sentence and was read as a
    name ("Dogs need walks. A dog ...") takes the form the paper uses in the
    middle of its sentences."""
    if tok.tag_ in {"NNP", "NNPS"} and tok.is_sent_start:
        common = _common_noun_elsewhere(tok)
        if common is not None:
            return common
    if tok.lemma_:
        return tok.lemma_.lower()
    global _lemmatizer
    if _lemmatizer is None:
        try:
            from .spacy_model import shared_nlp

            _lemmatizer = shared_nlp().get_pipe("lemmatizer")
        except Exception:  # pragma: no cover - no model: suffix-free fallback
            _lemmatizer = False
    if _lemmatizer:
        try:
            forms = _lemmatizer.rule_lemmatize(tok)
            if forms:
                return forms[0].lower()
        except Exception:  # pragma: no cover - defensive
            pass
    return tok.lower_


def _common_noun_elsewhere(tok) -> str | None:
    """The lemma of a sentence-opening "name" that the paper also uses as a
    common noun, in the same form ("dogs") or in the singular ("dog")."""
    low = tok.lower_
    singular = {low[:-1]} if low.endswith("s") and not low.endswith("ss") else set()
    if low.endswith("es"):
        singular.add(low[:-2])
    if low.endswith("ies"):
        singular.add(low[:-3] + "y")
    same_form, in_singular = _common_nouns(tok.doc)
    places = [in_singular[s] for s in singular if s in in_singular]
    if low in same_form:
        places.append(same_form[low])
    return _lemma(tok.doc[min(places)]) if places else None


def _common_nouns(parsed) -> tuple[dict[str, int], dict[str, int]]:
    """Where each small-letter common noun of the paper is first used: any form
    (NN or NNS), and the singular (NN). Made once for each parse and kept with
    it: a paper whose every sentence opens with a name asks this every time."""
    key = "original_common_nouns"
    if key not in parsed.user_data:
        same_form: dict[str, int] = {}
        in_singular: dict[str, int] = {}
        for t in parsed:
            if t.tag_ in {"NN", "NNS"} and t.text == t.lower_:
                same_form.setdefault(t.text, t.i)
                if t.tag_ == "NN":
                    in_singular.setdefault(t.text, t.i)
        parsed.user_data[key] = (same_form, in_singular)
    return parsed.user_data[key]


def _content_lemmas(span) -> set[str]:
    """Content words of a span (nouns, names, verbs, adjectives; not stop
    words or light verbs), by lemma, so "dogs" and "dog" are one word."""
    out = set()
    for t in span:
        if t.pos_ in _CONTENT_POS and t.is_alpha and not t.is_stop and len(t) > 1:
            lem = _lemma(t)
            if lem not in _LIGHT_VERBS and lem not in STOP_WORDS:
                out.add(lem)
    return out


def _sentence_spans(doc: TextDoc, sentences: list[str] | None = None) -> list:
    """The spaCy span of each sentence (``doc.sentences`` by default), found in
    ``doc.clean`` in order; None where one cannot be found."""
    sp = doc.spacy_doc
    out: list = []
    cursor = 0
    for s in doc.sentences if sentences is None else sentences:
        norm = " ".join(s.split())
        i = doc.clean.find(norm, cursor)
        if sp is None or i == -1:
            out.append(None)
            continue
        cursor = i + len(norm)
        out.append(sp.char_span(i, i + len(norm), alignment_mode="expand"))
    return out


def _paragraph_spans(doc: TextDoc) -> list[list]:
    """``doc.paragraphs`` as lists of sentence spans (see ``_sentence_spans``)."""
    flat = [s for para in doc.paragraphs for s in para]
    spans = _sentence_spans(doc, flat)
    out, k = [], 0
    for para in doc.paragraphs:
        out.append(spans[k : k + len(para)])
        k += len(para)
    return out


# Reference words (Halliday & Hasan 1976, Cohesion in English, ch. 2):
# personal reference in the third person and demonstrative reference.
_PERSONAL_REF = frozenset(
    "he him his himself she her hers herself it its itself"
    " they them their theirs themselves".split()
)
_DEMONSTRATIVES = frozenset({"this", "these", "that", "those"})
_EXPLETIVE_HEADS = frozenset({"be", "seem", "appear", "happen", "become", "remain", "take"})
_FORMER_LATTER = re.compile(r"\bthe\s+(?:former|latter)\b", re.I)


def _expletive_it(tok) -> bool:
    """A dummy "it" that points at nothing: "It is important to ...", "It
    seems that ...", "It was decided that ..." (Quirk et al. 1985, 18.23-18.36,
    anticipatory "it"), or weather "it" ("it rained")."""
    if tok.lower_ != "it":
        return False
    if tok.dep_ == "expl":
        return True
    if tok.dep_ not in {"nsubj", "nsubjpass"}:
        return False
    head = tok.head
    lem = _lemma(head)
    if lem in {"rain", "snow", "thunder"}:
        return True
    later = [t for t in head.subtree if t.i > head.i]
    if lem in _EXPLETIVE_HEADS or tok.dep_ == "nsubjpass":
        if any(c.dep_ in {"ccomp", "xcomp", "csubj"} and c.i > head.i for c in head.children):
            return True
        comp = [t for t in later if t.dep_ in {"acomp", "attr"}]
        if comp:
            after = [t for t in later if t.i > comp[0].i]
            if any(t.lower_ in {"to", "that"} or t.dep_ in {"xcomp", "ccomp"} for t in after):
                return True
    return False


def reference_tokens(doc: TextDoc) -> list:
    """Words that point back to something already said: third-person
    pronouns and possessives (he, it, they, their, themselves...), and
    this / these / that / those used as a pronoun or a determiner. Left out:
    "that" joining a clause ("I think that ...", a conjunction) or opening a
    relative clause ("the book that I read"), and a dummy "it" ("It is
    important to ..."). Shared by pronoun_reference_density and
    cohesion_device_ratio under FEATURE_SET=3."""
    sp = doc.spacy_doc
    if sp is None:
        return []
    out = []
    for t in sp:
        w = t.lower_
        if w in _PERSONAL_REF and t.pos_ in {"PRON", "DET"}:
            if not _expletive_it(t):
                out.append(t)
        elif w in _DEMONSTRATIVES and t.tag_ == "DT" and t.dep_ != "mark":
            out.append(t)
    return out


def _pronoun_reference_v3(doc: TextDoc) -> float:
    """Pointing-back words per 100 words (``reference_tokens``, plus "the
    former" / "the latter"). Halliday & Hasan 1976 ch. 2."""
    if not doc.word_count:
        return 0.0
    if doc.spacy_doc is None:
        return 0.0
    n = len(reference_tokens(doc)) + len(_FORMER_LATTER.findall(doc.clean))
    return n / doc.word_count * 100


def _lexical_chain_v3(doc: TextDoc) -> float:
    """Mean overlap of neighbouring sentences' content words, compared by
    lemma (Jaccard: shared / all different). Lexical cohesion by repetition
    (Halliday & Hasan 1976 ch. 6; Hoey 1991). 0.0 when no pair has content
    words."""
    spans = _sentence_spans(doc)
    if len(spans) < 2 or doc.spacy_doc is None:
        return 0.0
    sets = [_content_lemmas(s) if s is not None else set() for s in spans]
    vals = [len(a & b) / len(a | b) for a, b in zip(sets, sets[1:], strict=False) if a and b]
    return sum(vals) / len(vals) if vals else 0.0


#: Thematic progression is read only with this many sentence pairs.
MIN_THEMATIC_PAIRS = 5
_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass", "csubj", "csubjpass"})


_CLAUSE_SUBJECTS = _SUBJECT_DEPS | {"expl"}
_FINITE_TAGS = frozenset({"VBZ", "VBP", "VBD", "MD"})


def _full_clause(verb) -> bool:
    """A finite verb with its own subject before it, in a clause that no
    joining word opens ("because", "when", "which")."""
    before = [c for c in verb.children if c.i < verb.i]
    finite = verb.tag_ in _FINITE_TAGS or any(
        c.dep_ in {"aux", "auxpass"} and c.tag_ in _FINITE_TAGS for c in before
    )
    return (
        finite
        and any(c.dep_ in _CLAUSE_SUBJECTS for c in before)
        and not any(c.dep_ == "mark" or c.tag_ in {"WRB", "WDT", "WP"} for c in before)
    )


def _main_verb(sent):
    """The verb of the sentence's first main clause. The parser roots "This is
    not just a view; hiding it can do harm" at the later verb; the opening
    still ends at the first one. A parse rooted at a word that is not a verb
    takes the first full clause; a sentence with none (a fragment) keeps its
    root."""
    root = sent.root
    if root.pos_ in {"VERB", "AUX"}:
        best = root
        todo = [root]
        while todo:
            for c in todo.pop().children:
                if (
                    c.dep_ in {"ccomp", "parataxis", "conj"}
                    and sent.start <= c.i < best.i
                    # "Think about this; have you ever ..." opens on a command
                    and (_full_clause(c) or (c.i == sent.start and c.tag_ == "VB"))
                ):
                    best = c
                    todo.append(c)
        return best
    for t in sent:
        if t.pos_ in {"VERB", "AUX"} and _full_clause(t):
            return t
    # "The dog barked at us." read as "the dog (that was) barked"
    misread = [c for c in root.children if c.dep_ == "acl" and c.tag_ == "VBD" and c.i > root.i]
    return misread[0] if misread else root


def _subjects(verb) -> list:
    """The verb's subject (see ``_main_verb`` for the misread noun)."""
    if verb.dep_ == "acl" and verb.tag_ == "VBD":
        return [verb.head]
    return [c for c in verb.children if c.dep_ in _SUBJECT_DEPS]


def _cleft_end(sent, verb) -> int:
    """ "It is because of this law that prices fell": the words between "it
    is" and "that" are the opening (Halliday 1985's predicated theme). Returns
    where "that" stands, or the verb's own place when there is no such frame.
    "It is important that" (an adjective) and "It is said that" have none."""
    subj = [c for c in verb.children if c.dep_ in _CLAUSE_SUBJECTS and c.i < verb.i]
    if verb.lower_ not in {"is", "was", "'s", "\u2019s"} or not subj or subj[0].lower_ != "it":
        return verb.i
    k = verb.i + 1
    while k < sent.end and sent.doc[k].pos_ == "ADV":
        k += 1
    if k >= sent.end or sent.doc[k].pos_ not in {"SCONJ", "ADP", "DET", "NOUN", "PROPN"}:
        return verb.i
    for t in sent.doc[k + 1 : min(sent.end, k + 20)]:
        if t.lower_ == "that" and t.tag_ in {"IN", "WDT"}:
            return t.i
        if t.tag_ in _FINITE_TAGS or t.text in {",", ";", ":"}:
            break
    return verb.i


_AMOUNTS = frozenset({"lot", "lots", "number", "couple", "handful", "plenty", "most", "all",
                      "some", "many", "few", "several", "none", "both", "each"})  # fmt: skip


def _theme_tokens(sent) -> list:
    """The sentence's theme: everything before its main verb (a fronted
    phrase or clause and the subject, Halliday 1985's marked and unmarked
    theme), plus the whole subject when part of it follows the verb."""
    root = _main_verb(sent)
    end = _cleft_end(sent, root)
    if root.pos_ not in {"VERB", "AUX"}:
        end = root.i + 1  # a fragment ("My own view of winter.") opens on its noun
        if root.lower_ in _AMOUNTS and end + 1 < sent.end and sent.doc[end].lower_ == "of":
            end += 2  # "A lot of these": an amount opens on what it counts
    out = [t for t in sent if t.i < end]
    subj = _subjects(root)
    if subj:
        seen = {t.i for t in out}
        out += [t for t in subj[0].subtree if t.i not in seen]
    return out


def _rheme_tokens(sent) -> list:
    """The sentence's rheme: what comes after its main verb."""
    root = _main_verb(sent)
    return [t for t in sent if t.i > root.i]


def _plural(tok) -> bool:
    return tok.tag_ in {"NNS", "NNPS"}


#: "This morning", "these days", "at that time": a date, not the last sentence.
_TIME_NOUNS = frozenset(
    {"time", "moment", "day", "night", "morning", "afternoon", "evening", "week", "weekend",
     "month", "year", "semester", "season", "spring", "summer", "fall", "autumn", "winter",
     "decade", "century", "era", "period"}
)  # fmt: skip
#: "This essay argues": the writer's own paper.
_OWN_TEXT = frozenset({"essay", "paper", "report", "project", "assignment", "writing"})
#: Where a noun stands for a thing "it" can take up (not "first-time buyers").
_THING_DEPS = frozenset({"dobj", "pobj", "attr", "conj", "appos", "nsubj", "nsubjpass", "dative"})


def _inside_a_longer_subject(noun, verb) -> bool:
    """ "The use of this data": the noun only describes another one, and the
    sentence is about the use. "All of these things", "most of this work" are
    about the things."""
    cur = noun
    while cur.head.i != cur.i:
        cur = cur.head
        if cur.dep_ in _SUBJECT_DEPS and cur.head == verb:
            return cur.pos_ in {"NOUN", "PROPN"}
    return False


def _subject_names(verb) -> set[str]:
    """What a sentence is about: its subject's head noun, and in "several of
    these ideas" the ideas."""
    out = set()
    for s in _subjects(verb):
        out.add(_lemma(s))
        if s.pos_ not in {"NOUN", "PROPN"}:
            out |= {_lemma(o) for p in s.children if p.lower_ == "of" for o in p.children}
    return out


def _points_back(tok, verb, a_subject: set[str], a_rheme: set[str]) -> bool:
    """``tok`` (this, that, these, those, such) in a sentence's opening takes
    up what was just said: "In spite of this,", "For this reason,", "All of
    these things ...", "Such a view ..." (Francis 1994). Not a date ("this
    morning"), the writer's own paper, "those who", "such as", a noun already
    named in the same sentence, or the first sentence's own subject again."""
    nxt = tok.nbor(1) if tok.i + 1 < len(tok.doc) else None
    if tok.lower_ == "such":
        if tok.dep_ not in {"amod", "predet", "det"} or (nxt is not None and nxt.lower_ == "as"):
            return False
    elif tok.lower_ not in _DEMONSTRATIVES or tok.tag_ != "DT" or tok.dep_ == "mark":
        return False
    if tok.dep_ not in {"det", "predet", "amod"}:
        # "those who", "that of": points forward
        return not (
            tok.lower_ in {"those", "that"}
            and nxt is not None
            and (nxt.tag_ in {"WP", "WDT", "VBN", "VBG"} or nxt.lower_ in {"of", "in", "with"})
        )
    noun = tok.head
    lem = _lemma(noun)
    if tok.lower_ == "those" and any(c.dep_ == "relcl" for c in noun.children):
        return False  # "those students who study"
    if lem in _TIME_NOUNS or (lem in _OWN_TEXT and lem not in a_rheme):
        return False
    if any(_lemma(t) == lem for t in tok.doc[tok.sent.start : tok.i]):
        return False  # "While glass shows through the bars, those bars ..."
    if _inside_a_longer_subject(noun, verb):
        return False
    return lem not in a_subject or lem in a_rheme


#: Endings that make another form of the same word ("medicine" / "medical",
#: "argue" / "argument"), longest first. What is left must be five letters or
#: more, so short look-alikes ("general" / "generous" aside) stay apart.
_FORM_ENDINGS = (
    "ational", "ization", "ations", "ation", "ition", "ically", "ical", "ment", "ness", "ance",
    "ence", "able", "ible", "ity", "ial", "ion", "ive", "ful", "ist", "ism", "ine", "ing", "al",
    "ic", "ly", "er", "or", "ed", "e", "y",
)  # fmt: skip


def _word_forms(lemmas: set[str]) -> set[str]:
    """The lemmas cut to what their other forms share."""
    out = set()
    for w in lemmas:
        if w == "datum":
            w = "data"  # "data" is read as a plural in one place and not in another
        for end in _FORM_ENDINGS:
            if w.endswith(end) and len(w) - len(end) >= 5:
                w = w[: -len(end)]
                break
        out.add(w)
    return out


#: Word beginnings also written apart ("sub-groups", "sub groups", "subgroups").
_SPLIT_BEGINNINGS = frozenset({"sub", "non", "anti", "multi", "micro", "pre", "post", "co"})


def _joined_words(tokens) -> set[str]:
    """ "sub-groups" and "sub groups" written as the one word "subgroup"."""
    out = set()
    for t in tokens:
        if t.lower_ in _SPLIT_BEGINNINGS and t.i + 1 < len(t.doc):
            nxt = t.nbor(1)
            if nxt.text == "-" and t.i + 2 < len(t.doc):
                nxt = t.nbor(2)
            if nxt.is_alpha:
                word = t.lower_ + _lemma(nxt)
                out |= {word, word + "s"}  # "Subgroups" read as a name keeps its "s"
    return out


def _part_of_a_name(tok) -> bool:
    """A word inside a longer name ("Access" in "the Access Gateway"): the
    name is not about access."""
    return tok.pos_ == "PROPN" and tok.dep_ == "compound" and tok.head.pos_ == "PROPN"


def _points_forward(it) -> bool:
    """ "As strange as it sounds, ...": "it" is what the sentence goes on to say."""
    verb = it.head
    return verb.lower_ in {"sounds", "sounded", "seems", "seemed", "appears", "appeared"} and any(
        c.dep_ == "mark" and c.lower_ in {"as", "though"} for c in verb.children
    )


def _picks_up(a, b) -> bool:
    """Does sentence ``b`` start from what sentence ``a`` ended with (simple
    linear progression, Danes 1974)? Yes when ``b``'s theme
    * repeats a content word (in any form) of ``a``'s rheme; or
    * has a demonstrative summing ``a`` up, as its subject or inside an
      opening phrase or clause: "This ...", "For this reason, ...", "Such a
      view ..." (``_points_back``); or
    * opens on "it" (as its subject, or in "While it is ...") while ``a``'s
      subject cannot be what it points to and ``a``'s rheme holds a singular
      noun that can (a pronoun is read as the previous subject when it can be:
      Grosz, Joshi & Weinstein 1995).
    "he", "she" and "they" are read as keeping the same theme (a person or a
    group already being talked about), not as a pick-up."""
    theme = _theme_tokens(b)
    if not theme:
        return False
    rheme = _rheme_tokens(a)
    a_rheme = _content_lemmas(rheme)
    names = _content_lemmas([t for t in theme if _part_of_a_name(t)])
    names -= _content_lemmas([t for t in theme if not _part_of_a_name(t)])
    names -= _content_lemmas([t for t in rheme if t.pos_ == "PROPN"])
    opening = (_content_lemmas(theme) - names) | _joined_words(theme)
    if _word_forms(opening) & _word_forms(a_rheme | _joined_words(rheme)):
        return True
    verb = _main_verb(b)
    a_subj = _subjects(_main_verb(a))
    a_subject = _subject_names(_main_verb(a))
    if any(_points_back(t, verb, a_subject, a_rheme) for t in theme):
        return True
    named = [t for t in theme if t.pos_ in {"NOUN", "PROPN", "PRON"}]
    head = min(named, key=lambda t: t.i) if named else None
    if head is None or head.lower_ != "it" or head.dep_ not in _SUBJECT_DEPS:
        return False
    if _expletive_it(head) or _points_forward(head) or _cleft_end(b, head.head) != head.head.i:
        return False
    if a_subj and (
        (a_subj[0].pos_ in {"NOUN", "PROPN"} and not _plural(a_subj[0]))
        or a_subj[0].lower_ in {"it", "this", "that"}
    ):
        return False  # "it" is read as the previous subject
    return any(
        t.pos_ == "NOUN"
        and not _plural(t)
        and t.dep_ in _THING_DEPS
        and t.lower_ not in _TIME_NOUNS
        for t in rheme
    )


def thematic_pairs(doc: TextDoc) -> list[tuple]:
    """(sentence A, sentence B) spans, neighbours inside one paragraph."""
    pairs = []
    for para in _paragraph_spans(doc):
        for a, b in zip(para, para[1:], strict=False):
            if (
                a is not None
                and b is not None
                and any(t.is_alpha for t in a)
                and any(t.is_alpha for t in b)
            ):
                pairs.append((a, b))
    return pairs


def _thematic_progression_v3(doc: TextDoc) -> float:
    """Share of neighbouring sentence pairs (within a paragraph) in which the
    second sentence starts from what the first ended with (``_picks_up``).
    0.5 (no reading) with fewer than ``MIN_THEMATIC_PAIRS`` pairs."""
    if doc.spacy_doc is None:
        return 0.5
    pairs = thematic_pairs(doc)
    if len(pairs) < MIN_THEMATIC_PAIRS:
        return 0.5
    return sum(1 for a, b in pairs if _picks_up(a, b)) / len(pairs)


# avg_paragraph_length. A paragraph is a block between blank lines, or a run
# of lines started by a paragraph-length line break (the line before ends a
# sentence and is at least ``paragraphs.MIN_LINE_WORDS`` words, the shape of a
# Word paste) or by an indented line after a line that ends a sentence (when
# not every line is indented). Heading and title lines (short, no end
# punctuation) and list items are not paragraphs. The paragraph as the unit
# of composition: Bain 1866; sentences per paragraph is the plain unit.
_LIST_LINE = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-zA-Z][.)]|[-*•▪◦])\s+\S")
_INDENTED = re.compile(r"^[ \t]+\S")
_SENTENCE_END_LINE = re.compile("[.!?:][\"'”’)\\]]*\\s*$")


def _split_block(block: str) -> list[str]:
    from .paragraphs import _paragraph_length  # the Word-paste line rule
    from .text_rules import _PROSE_END, HEADING_MAX_WORDS

    lines = [ln for ln in block.split("\n") if ln.strip()]
    # Leading title / heading lines glued to the block.
    while len(lines) > 1 and (
        len(lines[0].split()) <= HEADING_MAX_WORDS and not _PROSE_END.search(lines[0])
    ):
        lines.pop(0)
    indent_marks = 0 < sum(1 for ln in lines if _INDENTED.match(ln)) < len(lines)
    paras: list[list[str]] = []
    for i, ln in enumerate(lines):
        prev = lines[i - 1] if i else None
        new = (
            prev is None
            or _paragraph_length(prev)
            or (indent_marks and _INDENTED.match(ln) and _SENTENCE_END_LINE.search(prev))
            or bool(_LIST_LINE.match(ln))
            or bool(_LIST_LINE.match(prev))
        )
        if new:
            paras.append([ln])
        else:
            paras[-1].append(ln)
    return [" ".join(" ".join(p).split()) for p in paras if not _LIST_LINE.match(p[0])]


def paragraph_sentence_counts(doc: TextDoc) -> list[int]:
    """Sentences in each prose paragraph (see the note above)."""
    from .text_rules import blocks, split_sentences

    counts = []
    for block in blocks(doc.raw):
        for para in _split_block(block):
            n = len([s for s in split_sentences(para) if re.search(r"[A-Za-z]", s)])
            if n:
                counts.append(n)
    return counts


def _avg_paragraph_length_v3(doc: TextDoc) -> float:
    """Mean sentences per paragraph. A paper with one paragraph has nothing to
    average: its sentence count is returned, as before (needs the
    opportunity mask, count = paragraphs, floor 2)."""
    counts = paragraph_sentence_counts(doc)
    if not counts:
        return float(doc.sentence_count)
    return sum(counts) / len(counts)


# sentence_opener_variety: how many different words the writer starts sentences
# with. The number is the expected count of different first words among
# ``MIN_OPENER_SENTENCES`` sentences drawn at random from the paper, as a share
# of that many sentences (rarefaction, Hurlbert 1971). A plain "different first
# words / sentences" falls as a paper gets longer, because every long paper
# comes back to "The" and "I"; drawing the same number of sentences from every
# paper keeps short and long papers comparable. Until 2026-12-24 fs3 read the
# spread over the eleven kinds of opening below, which called ten sentences
# starting "The", "My", "Every", "A" the same opening and depended on the parser.
#
# ``opener_kind`` sorts one opening into the kinds a writing teacher names
# (Strong 1973; Christensen 1967). No habit is scored from it now.
OPENER_KINDS = (
    "article_noun",  # The dog ..., A man ..., My dog ..., Many people ...
    "pronoun",  # I ..., We ..., He ..., This is ...
    "name",  # Sam ..., Paul ...
    "prepositional",  # In the morning ..., Without a word ...
    "adverb",  # However ..., Yesterday ..., Then ..., Clearly ...
    "subordinate",  # When ..., Although ..., Because ..., If ...
    "coordinator",  # And ..., But ..., So ..., Or ...
    "verbal",  # Running fast, ... Excited, ... To win, ...
    "there_it",  # There was ..., It is ... that
    "question",  # Why ...?, Did ...?
    "verb",  # Consider ..., Remember ... (command)
)
#: Opening variety is read only with this many sentences, and is the expected
#: number of different first words among this many.
MIN_OPENER_SENTENCES = 8
_COORDINATORS = frozenset({"and", "but", "or", "nor", "yet", "so", "for"})
#: A word as typed: inner apostrophes and hyphens stay in it ("don't",
#: "well-known"); a number is a word ("20 students").
_FIRST_WORD = re.compile(r"[^\W_]+(?:['\u2019\-][^\W_]+)*")


def first_words(doc: TextDoc) -> list[str]:
    """The first word of each sentence, lower case, quotation marks and other
    marks skipped. A sentence that opens with a removed quotation is left out:
    its first word is the source's, not the writer's."""
    from .text_rules import GAP

    out = []
    for s in doc.sentences:
        m = _FIRST_WORD.search(s)
        if m and GAP not in s[: m.start()]:
            out.append(m.group(0).lower().replace("\u2019", "'"))
    return out


def opener_opportunities(doc: TextDoc) -> int:
    """Sentences whose first word is read (opportunity mask; floor
    ``MIN_OPENER_SENTENCES``)."""
    return len(first_words(doc))


def _opens_time_phrase(t) -> bool:
    """``t`` starts a noun phrase used as an adverb: "Last May ...", "This
    morning ...", "One day ..." work as "Yesterday ..." does (Quirk et al.
    1985, 8.52)."""
    while t.dep_ in {"det", "amod", "nummod", "compound", "predet"} and t.head.i > t.i:
        t = t.head
    return t.dep_ == "npadvmod"


def _negative_command(t) -> bool:
    """ "Don't pave it!", "Do not run.": "do" opening a base verb with no subject."""
    return (
        t.lower_ == "do"
        and t.dep_ == "aux"
        and t.head.tag_ == "VB"
        and not any(c.dep_ in {"nsubj", "nsubjpass"} for c in t.head.children)
    )


def opener_kind(sent) -> str | None:
    """The kind of opening of one sentence span (``OPENER_KINDS``)."""
    toks = [t for t in sent if not (t.is_punct or t.is_space)]
    if not toks:
        return None
    t = toks[0]
    w = t.lower_
    if sent.text.rstrip().rstrip("\"'”’)").endswith("?") and (
        t.tag_ in {"WDT", "WP", "WP$", "WRB"} or t.pos_ == "AUX"
    ):
        return "question"
    if w in _COORDINATORS and (t.pos_ == "CCONJ" or t.dep_ == "cc" or w in {"so", "yet"}):
        if w != "so" or t.dep_ in {"cc", "advmod"}:
            return "coordinator"
    if (
        t.dep_ == "mark"
        or t.pos_ == "SCONJ"
        or (t.tag_ == "WRB" and t.head.dep_ in {"advcl", "ccomp"})
    ):
        return "subordinate"
    if t.tag_ == "EX" or (w == "it" and _expletive_it(t)):
        return "there_it"
    if t.pos_ == "ADP" or (t.tag_ == "IN" and t.dep_ == "prep"):
        return "prepositional"
    if t.dep_ == "prep":
        return "prepositional"  # "According to Lee ...", "Regarding cost ..."
    if t.tag_ in {"VBG", "VBN"} or (t.tag_ == "TO" and len(toks) > 1 and toks[1].tag_ == "VB"):
        return "verbal"
    if (
        t.pos_ == "ADJ"
        and t.dep_ in {"advcl", "amod"}
        and len(toks) > 1
        and any(x.text == "," for x in toks[1:4])
    ):
        return "verbal"  # "Excited, we cheered."
    if t.pos_ == "ADV" or t.dep_ in {"npadvmod", "advmod"} or _opens_time_phrase(t):
        return "adverb"
    if (t.tag_ == "VB" and t.dep_ == "ROOT") or _negative_command(t):
        return "verb"
    if t.pos_ == "PRON" and t.tag_ != "PRP$":
        return "pronoun"
    if t.pos_ == "PROPN" and not (t.dep_ == "compound" and t.head.pos_ == "NOUN"):
        return "name"  # not "School gardens ...", which opens on a common noun
    return "article_noun"


def _sentence_opener_variety_v3(doc: TextDoc) -> float:
    """Expected number of different first words among ``MIN_OPENER_SENTENCES``
    sentences of the paper, divided by that number: 1.0 when every sentence
    starts with its own word, 1/8 when all start with the same one
    (``rarefaction``). 0.0 (no reading) under ``MIN_OPENER_SENTENCES``."""
    firsts, k = first_words(doc), MIN_OPENER_SENTENCES
    if len(firsts) < k:
        return 0.0
    return expected_different_share(firsts, k)


def linking_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Every linking word or phrase in a linking use, once: the four families'
    markers plus the transitions that belong to no family ("for example", "in
    fact", "in other words"), which Halliday & Hasan 1976 (5.4) also count as
    conjunction."""
    from .lexicon_v2 import marker_uses_v3, transition_spans_v3

    out = [span for _, _, span in marker_uses_v3(doc.clean)]
    for a, b in transition_spans_v3(doc):
        if not any(a < d and c < b for c, d in out):
            out.append((a, b))
    return sorted(out)


def _cohesion_device_ratio_v3(doc: TextDoc) -> float:
    """Cohesive ties (``cohesion_ties_v3``) per word, at most 1."""
    if not doc.word_count or doc.spacy_doc is None:
        return 0.0
    return min(len(cohesion_ties_v3(doc)) / doc.word_count, 1.0)


def cohesion_ties_v3(doc: TextDoc) -> list[tuple[int, int]]:
    """Where the cohesive ties are in ``doc.clean`` (Halliday & Hasan 1976): reference words
    (``reference_tokens``), linking words where they link, each use
    (``lexicon_v2`` FEATURE_SET=3 rule, ch. 5), and content words repeating
    one of the previous two sentences (by lemma; reiteration, ch. 6).
    Substitution and ellipsis are not counted. A linking phrase is one tie:
    the "this" of "because of this" and the "example" of "for example" are not
    counted a second time."""
    if doc.spacy_doc is None:
        return []
    _share_parse(doc)
    links = linking_spans(doc)
    linked = {i for a, b in links for i in range(a, b)}
    ties = list(links)
    ties += [(t.idx, t.idx + len(t)) for t in reference_tokens(doc) if t.idx not in linked]
    window: list[set[str]] = []
    for s in _sentence_spans(doc):
        if s is None:
            window = []
            continue
        prev = set().union(*window) if window else set()
        for t in s:
            if t.pos_ in _CONTENT_POS and t.is_alpha and not t.is_stop and len(t) > 1:
                lem = _lemma(t)
                if lem in prev and lem not in _LIGHT_VERBS and t.idx not in linked:
                    ties.append((t.idx, t.idx + len(t)))
        window = (window + [_content_lemmas(s)])[-2:]
    return ties


# ── Cache marker ratios to avoid re-computing ────────────────────────────────

_CACHED_RATIOS: dict[int, dict[str, float]] = {}


def extract_tier2(doc: TextDoc) -> dict[str, float]:
    ratios = _marker_category_ratios(doc)
    return {
        "discourse_marker_density": discourse_marker_density(doc),
        "additive_ratio": ratios["additive"],
        "adversative_ratio": ratios["adversative"],
        "causal_ratio": ratios["causal"],
        "temporal_ratio": ratios["temporal"],
        "thematic_progression_score": thematic_progression_score(doc),
        "pronoun_reference_density": pronoun_reference_density(doc),
        "lexical_chain_density": lexical_chain_density(doc),
        "paragraph_topic_position": paragraph_topic_position(doc),
        "avg_paragraph_length": avg_paragraph_length(doc),
        "sentence_opener_variety": sentence_opener_variety(doc),
        "cohesion_device_ratio": cohesion_device_ratio(doc),
        "transition_density": transition_density(doc),
    }
