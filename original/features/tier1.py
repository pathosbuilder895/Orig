"""
features/tier1.py — Tier 1: Surface Stylometrics

Nine lexical and syntactic features computable with pure Python.
All functions accept a pre-processed TextDoc and return a raw value
in its natural unit. Normalization to [0,1] happens in pipeline.py.
"""

import re
import threading
from bisect import bisect_left
from functools import cached_property, lru_cache

from ..constants import FUNCTION_WORDS, MODAL_VERBS, PASSIVE_PATTERNS, STOP_WORDS
from . import feature_flags as _ff
from . import misspelt_v3 as _misspelt
from . import text_rules as _text_rules
from .once import once_per_paper

# ── TextDoc: lightweight NLP container ──────────────────────────────────────


_FIRST_PARSE = threading.Lock()


class TextDoc:
    """Pre-processed representation of a text sample."""

    def __init__(
        self,
        text: str,
        *,
        quoted_frames: tuple[int, ...] = (),
        quote_cuts: tuple[int, ...] = (),
        quotation_count: int | None = None,
        citation_cuts: tuple[int, ...] = (),
        source_marks: tuple[int, ...] = (),
    ):
        # Reporting verbs in clean whose quotations were removed before parsing.
        self.quoted_frames = quoted_frames
        # Places in clean where a removed quotation cut the writer's sentence.
        self.quote_cuts = quote_cuts
        # Quotations counted before any was removed; None: count the text itself.
        self.quotation_count = quotation_count
        # Places in clean where a citation in brackets was removed.
        self.citation_cuts = citation_cuts
        self.source_marks = source_marks
        self.raw = text
        self.text = text  # alias — used by tension_arc via pipeline
        self.clean = _clean(text)
        if _ff.text_v3():  # FEATURE_SET=3: corrected text handling
            self.sentences: list[str] = _text_rules.sentences_of(text)
            self.paragraphs: list[list[str]] = _text_rules.paragraphs_of(text)
            self.tokens: list[str] = _text_rules.tokenize(self.clean)
            # One spelling per word whichever apostrophe was typed ("don’t" is
            # "don't"), so word lists match either.
            self.words: list[str] = [
                _text_rules.straight(t) for t in self.tokens if _text_rules.is_word(t)
            ]
        else:
            self.sentences = _split_sentences(self.clean)
            self.paragraphs = _split_paragraphs(text)
            self.tokens = _tokenize(self.clean)
            self.words = [t for t in self.tokens if t.isalpha()]
        self.lower_words: list[str] = [w.lower() for w in self.words]
        self.word_count: int = len(self.words)
        self.sentence_count: int = len(self.sentences)
        # Answers already worked out about this paper (features/once.py).
        self._answers: dict = {}
        self._spacy_doc = None  # lazy cache — see `spacy_doc` property

    @classmethod
    def for_paper(cls, prose: str, citation_data) -> "TextDoc":
        """The measured prose together with what ``preprocess`` noted about the
        quotations it removed. Every reader of a whole paper builds this one."""
        return cls(
            prose,
            quoted_frames=citation_data.quoted_frames,
            quote_cuts=citation_data.quote_cuts,
            quotation_count=citation_data.quotation_count,
            citation_cuts=citation_data.citation_cuts,
            source_marks=citation_data.source_marks,
        )

    @cached_property
    def whole(self) -> list[bool]:
        """For each of ``sentences``: are all of the writer's words still there?
        False where a removed quotation cut the sentence ('Smith argues.' left
        of 'Smith argues, "Hope grows slowly."'), so habits of sentence length
        do not read what is left as a short sentence. Always True outside
        FEATURE_SET=3, where no cut is ever recorded."""
        if not self.quote_cuts:
            return [True] * len(self.sentences)
        out = []
        end = 0
        for s in self.sentences:
            start = self.clean.find(s, end)
            if start < 0:  # pragma: no cover - a sentence is a slice of clean
                out.append(True)
                continue
            end = start + len(s)
            i = bisect_left(self.quote_cuts, start)
            out.append(not (i < len(self.quote_cuts) and self.quote_cuts[i] <= end))
        return out

    @property
    def whole_sentences(self) -> list[str]:
        """The sentences no removed quotation cut (``whole``)."""
        return [s for s, ok in zip(self.sentences, self.whole, strict=True) if ok]

    def sent_words(self) -> list[list[str]]:
        """List of word lists, one per sentence."""
        return [_tokenize(s) for s in self.sentences]

    @property
    def spacy_doc(self):
        """Lazily parse `self.clean` with the shared spaCy pipeline and cache
        the resulting Doc for the lifetime of this TextDoc.

        Returns `None` if spaCy / en_core_web_sm is unavailable, mirroring
        the "unavailable" sentinel used by `tier5._get_nlp()` (graceful
        degradation — callers must handle `None` the same way they already
        handle a failed `nlp()` load).

        Scope note: this cache unifies ONLY the call sites that provably
        parse the byte-identical string — currently tier5.py's two internal
        `nlp(doc.clean)` calls (`_get_pos_tags` / `_get_dep_depths`).
        tier11.py parses `doc.raw` (not `doc.clean` — the two differ
        whenever the source text has multi-space runs, tabs, or paragraph
        breaks) and prosodic.py parses truncated/per-sentence substrings
        (`doc.clean[:4000]`, individual `sentence[:200]` chunks) via its own
        differently-configured spaCy pipeline (lemmatizer enabled, unlike
        tier5/tier11's). None of those are the same input as this property
        produces, so they intentionally do NOT use this cache — routing them
        through it would silently change their output, not just its speed.
        """
        if self._spacy_doc is None:
            from .tier5 import _get_nlp  # deferred: tier5 imports TextDoc from
            # this module at load time, so importing tier5 here at call time
            # (rather than at module scope) avoids a circular import.

            nlp = _get_nlp()
            if nlp == "unavailable":
                return None
            if _ff.text_v3() and _text_rules.GAP in self.clean:
                # The parser respects sentence boundaries set before parsing.
                # Keep offsets identical to clean, including the separator.
                doc = nlp.make_doc(self.clean)
                for token in doc:
                    if token.text == _text_rules.GAP:
                        token.is_sent_start = True
                        if token.i + 1 < len(doc):
                            doc[token.i + 1].is_sent_start = True
                parsed = nlp(doc)
            else:
                parsed = nlp(self.clean)
            # The model's working numbers for each word (384 bytes a word) are
            # read by no habit: not kept with the paper.
            if hasattr(parsed, "tensor"):
                parsed.tensor = parsed.tensor[:0].copy()
            # Two requests may read one shared paper: the first parse stays, so
            # tokens kept from it never meet tokens of another.
            with _FIRST_PARSE:
                if self._spacy_doc is None:
                    self._spacy_doc = parsed
        return self._spacy_doc


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_sentences(text: str) -> list[str]:
    """Regex sentence splitter — handles theological abbreviations."""
    # Protect common abbreviations from being split on
    text = re.sub(
        r"\b(Dr|Mr|Mrs|Ms|Prof|Rev|Gen|Col|Cor|Eph|Phil|Col|etc|vs|cf|ibid|op)\.", r"\1<DOT>", text
    )
    text = re.sub(r"\b([A-Z])\.", r"\1<DOT>", text)  # initials
    # Split
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\"\'(])", text)
    # Restore dots
    sentences = [s.replace("<DOT>", ".") for s in sentences]
    return [s.strip() for s in sentences if s.strip()]


def _split_paragraphs(text: str) -> list[list[str]]:
    """Return paragraphs as lists of sentences."""
    paras = re.split(r"\n\s*\n", text)
    result = []
    for p in paras:
        p = p.strip()
        if p:
            sents = _split_sentences(p)
            if sents:  # pragma: no branch — unreachable: p is non-empty after
                # .strip() (guarded by the `if p:` above) and _split_sentences
                # only removes matched interior whitespace, never characters,
                # so a non-empty, already-stripped input can never come back
                # as an empty sentence list (verified by brute-force search
                # over representative punctuation/whitespace combinations).
                result.append(sents)
    return result if result else [[text]]


def _tokenize(text: str) -> list[str]:
    """Simple word-boundary tokenizer that preserves apostrophes (under
    FEATURE_SET=3 a curly apostrophe too: features/text_rules.py)."""
    if _ff.text_v3():
        return _text_rules.tokenize(text)
    return re.findall(r"\b\w+(?:'\w+)?\b", text)


# ── Tier 1 feature extractors ────────────────────────────────────────────────


#: Window, in words, of the fs3 moving-average vocabulary measures. Plain
#: type-token ratio falls as a paper grows (rho -0.75 with word count on the
#: dev papers), so a 300-word paper compared with 1,200-word past papers read
#: as "wider vocabulary" by length alone. MATTR (Covington & McFall 2010)
#: averages the ratio over every window of this many consecutive words, which
#: does not depend on how long the paper is. 100 words keeps a short school
#: paper measurable with many windows.
MATTR_WINDOW = 100


def _moving_average(words: list[str], window: int, hapax: bool) -> float:
    """Mean, over every run of ``window`` consecutive words, of the share of
    the run's words that are different words (``hapax=False``: MATTR) or
    that occur only once in the run (``hapax=True``). Fewer words than the
    window: the whole text is the one run."""
    n = len(words)
    if n <= window:
        counts: dict[str, int] = {}
        for w in words:
            counts[w] = counts.get(w, 0) + 1
        if hapax:
            return sum(1 for v in counts.values() if v == 1) / n
        return len(counts) / n
    counts = {}
    for w in words[:window]:
        counts[w] = counts.get(w, 0) + 1
    types = len(counts)
    once = sum(1 for v in counts.values() if v == 1)
    total = once if hapax else types
    for i in range(window, n):
        out, inc = words[i - window], words[i]
        if out != inc:
            c = counts[out]
            once += (c == 2) - (c == 1)
            types -= c == 1
            if c == 1:
                del counts[out]
            else:
                counts[out] = c - 1
            c = counts.get(inc, 0)
            once += (c == 0) - (c == 1)
            types += c == 0
            counts[inc] = c + 1
        total += once if hapax else types
    return total / (n - window + 1) / window


def type_token_ratio(doc: TextDoc) -> float:
    """Unique word types / total word tokens."""
    if not doc.lower_words:
        return 0.0
    if _ff.text_v3():  # FEATURE_SET=3: MATTR, length-robust (Covington & McFall 2010)
        return _moving_average(doc.lower_words, MATTR_WINDOW, hapax=False)
    return len(set(doc.lower_words)) / doc.word_count


def hapax_legomena_rate(doc: TextDoc) -> float:
    """Words appearing exactly once / total word tokens."""
    if not doc.lower_words:
        return 0.0
    if _ff.text_v3():
        # FEATURE_SET=3: the share of words used once, averaged over every
        # MATTR_WINDOW-word run (the MATTR moving window, Covington & McFall
        # 2010, applied to hapax legomena, Baayen 2001), so it no longer
        # mostly restates paper length.
        return _moving_average(doc.lower_words, MATTR_WINDOW, hapax=True)
    freq: dict[str, int] = {}
    for w in doc.lower_words:
        freq[w] = freq.get(w, 0) + 1
    hapax = sum(1 for v in freq.values() if v == 1)
    return hapax / doc.word_count


def mean_sentence_length(doc: TextDoc) -> float:
    """Mean words per sentence (sentences a removed quotation cut left out)."""
    sentences = doc.whole_sentences
    if not sentences:
        return 0.0
    lengths = [len(_tokenize(s)) for s in sentences]
    return sum(lengths) / len(lengths)


def sentence_length_variance(doc: TextDoc) -> float:
    """Variance of per-sentence word counts."""
    sentences = doc.whole_sentences
    if len(sentences) < 2:
        return 0.0
    lengths = [float(len(_tokenize(s))) for s in sentences]
    mean = sum(lengths) / len(lengths)
    return sum((l - mean) ** 2 for l in lengths) / len(lengths)


def function_word_ratio(doc: TextDoc) -> float:
    """Function words / total words."""
    if not doc.lower_words:
        return 0.0
    if _ff.text_v3():
        rate = _function_word_ratio_v3(doc)
        if rate is not None:
            return rate
        # Direct callers retain the word-list estimate. The comparison
        # pipeline masks this habit if the parser supplied no usable words.
    fn = sum(1 for w in doc.lower_words if w in FUNCTION_WORDS)
    return fn / doc.word_count


#: "were gone", "is come", "was born": participles of verbs nobody can do to
#: the subject, or a fixed way of stating a fact; no hidden doer is implied.
_STATE_PARTICIPLES = frozenset(
    {
        "gone",
        "come",
        "become",
        "risen",
        "arrived",
        "fallen",
        "born",
        "came",
        "went",
        "became",
        "been",
    }
)


#: The helper of a passive is a form of "be" or "get" (Quirk et al. 1985,
#: 3.63-3.65). The parse sometimes calls another verb one ("which felt rushed").
_PASSIVE_HELPERS = frozenset(
    {"be", "is", "am", "are", "was", "were", "been", "being", "get", "gets", "got", "gotten"}
    | {"getting", "'s", "\u2019s", "'re", "\u2019re", "'m", "\u2019m", "s", "re", "m", "ai"}
)


def _finished_or_begun(aux) -> bool:
    """ "you are done" (finished) and "let's get started" (begin): the subject
    is the one who finishes or begins, so no one else acts on it."""
    verb = aux.head
    if any(c.dep_ in {"agent", "prep"} and c.lower_ == "by" for c in verb.children):
        return False
    if verb.lower_ == "started":
        return aux.lower_ in {"get", "gets", "got", "getting"}
    return verb.lower_ in {"done", "finished"} and any(
        c.dep_ == "nsubjpass" and c.lower_ in {"i", "you", "we", "he", "she", "they"}
        for c in verb.children
    )


#: How somebody feels or is ("I was bored", "he got scared"): a state, not
#: something done to them, unless the doer is named ("was scared by the dog").
#: The parse calls the same words now a verb, now an adjective.
_FEELINGS = frozenset(
    """
    amazed annoyed ashamed bored bummed concerned confused depressed disappointed
    embarrassed excited exhausted frustrated interested pleased satisfied scared
    shocked stressed surprised thrilled tired upset worried
    """.split()
)
#: Verbs whose participle is spelled like the plain verb ("was put", "got hit").
_SAME_FORM = frozenset(
    """
    beat beset bet bid broadcast burst cast cost cut fit forecast hit hurt knit let offset put quit
    read reread reset run rerun overrun set shed shut slit split spread sweat thrust upset
    """.split()
)
#: Verbs nothing can be the passive subject of (Quirk et al. 1985, 3.67).
_NO_PASSIVE = frozenset(
    """
    agree appear be become belong come consist depend die differ disagree exist fall go happen
    arrive have lack look matter occur remain resemble rise seem sleep stay suit
    """.split()
)
_BE_OR_GET_PLAIN = frozenset({"be", "been", "being", "get", "gets", "got", "getting"})
#: A word of degree before the participle makes it a describing word ("is so
#: advanced", "was more organized").
_DEGREE = frozenset({"very", "so", "too", "more", "most", "less", "least", "as", "well", "how"})


def one_slip(word: str, right: str) -> bool:
    """One letter missing, extra or changed, or two neighbours swapped."""
    if word[:1] != right[:1] or abs(len(word) - len(right)) > 1 or word == right:
        return False
    i = 0
    while i < min(len(word), len(right)) and word[i] == right[i]:
        i += 1
    a, b = word[i:], right[i:]
    return a[1:] == b or a == b[1:] or a[1:] == b[1:] or (a[:2] == b[:2][::-1] and a[2:] == b[2:])


def _swapped(word: str, right: str) -> bool:
    return sorted(word) == sorted(right)


@lru_cache(maxsize=1)
def _irregular_participles() -> tuple[str, ...]:
    """ "caught", "built", "hidden": past forms that do not end in -ed, long
    enough to know again when misspelled. Not those of verbs with no passive."""
    from .word_forms import word_tables

    tables = word_tables()
    if tables is None:
        return ()
    return tuple(
        w
        for w, bases in tables[0]["verb"].items()
        if len(w) >= 5
        and w.endswith(("t", "n", "d"))
        and not w.endswith("ed")
        and w not in _STATE_PARTICIPLES
        and not _NO_PASSIVE & set(bases)
    )


#: Short past forms written as they sound; too short for the letter-by-letter
#: comparison, which would also take "mant" for "meant".
_SOUNDED_OUT = frozenset({"bilt", "helt", "tolt", "solt", "lade", "payed", "tought"})


def _dropped_g_or_en(word: str) -> bool:
    """ "givin", "eatin", "takin": "given" or "giving", so only what stands
    around it can tell which."""
    if not word.endswith("in") or _misspelt.is_known(word):
        return False
    from .word_forms import word_tables

    tables = word_tables()
    return tables is not None and word[:-2] + "en" in tables[0]["verb"]


@lru_cache(maxsize=4096)
def _slipped_participle(word: str) -> bool:
    """A misspelled word that can only be a participle: "cought" (caught),
    "ment" (meant), "coverd" (covered)."""
    from .word_forms import word_tables

    if len(word) < 4 or not word.isalpha() or _misspelt.is_known(word):
        return False
    if word.endswith("d") and word[-2] not in "aeiou":
        for verb in (word[:-1], word[:-1] + word[-2]):  # "coverd", "kild"
            if verb in word_tables()[1]["verb"]:
                return verb not in _NO_PASSIVE
    if word in _SOUNDED_OUT:
        return True
    near = [w for w in _irregular_participles() if one_slip(word, w)]
    if len(word) < 6:  # short words have many neighbours: "ment", not "mant", "bvest"
        near = [w for w in near if w[:2] == word[:2] and (len(w) > len(word) or _swapped(word, w))]
    return bool(near)


def _participle(word: str) -> bool:
    """``word`` can be the participle of a passive by its spelling: "written",
    "asked", "put", a past form used as one ("was broke"), or a misspelled word
    that may stand for one. Not a plain verb ("is make"), an -s or -ing form."""
    from .word_forms import word_tables

    tables = word_tables()
    if tables is None or word in _SAME_FORM:
        return True
    irregular, words = tables[0]["verb"], tables[1]["verb"]
    if word.endswith("ing"):
        return False
    if word in irregular:
        return not word.endswith("s")  # "does"
    if word.endswith("ed"):
        return word not in words  # "need", "proceed"
    offered = _misspelt.meant(word)
    if offered:
        return any(w.endswith("ed") or w in irregular or w in _SAME_FORM for w in offered)
    # Two slips or more: only an ending of a participle tells ("reffered",
    # not "is waht", "is goin", "am rght").
    return not _misspelt.is_known(word) and (
        word.endswith(("ed", "en")) or _slipped_participle(word)
    )


_DOUBLED = re.compile(r"(.)\1")


@lru_cache(maxsize=4096)
def _feeling(word: str) -> bool:
    if word in _FEELINGS or any(w in _FEELINGS for w in _misspelt.meant(word)):
        return True
    if not word.endswith("d") or _misspelt.is_known(word):
        return False
    # "dissapointed", "bumed", "embarresed": doubled letters are what goes wrong
    single = _DOUBLED.sub(r"\1", word)
    return any(
        single == right or (len(right) >= 8 and one_slip(single, right))
        for right in (_DOUBLED.sub(r"\1", w) for w in _FEELINGS)
    )


def _doer_named(verb) -> bool:
    return any(c.dep_ in {"agent", "prep"} and c.lower_ == "by" for c in verb.children)


def _was_given(aux, verb) -> bool:
    """ "was givin to the winner", "was eatin by the dog", "has been provin a few
    times": given, eaten, proven; not "was givin me a ride" or "was eatin in the
    kitchen"."""
    if verb.i + 1 >= len(verb.doc):
        return False
    after = verb.doc[verb.i + 1]
    if after.lower_ == "by" or (after.lower_ == "to" and verb.lower_ == "givin"):
        return True
    # To give and to prove take an object; with none after it, it is the subject.
    return (
        verb.lower_ in {"givin", "provin"}
        and aux.lower_ in {"be", "been"}
        and after.tag_[:2] not in {"NN", "PR", "DT", "IN", "WP", "WR"}
    )


def _is_passive(aux) -> bool:
    """The parse says ``aux`` + its head is a passive; the words must allow it.
    On broken grammar the parser says so of "something what is make them calm",
    "I would like to be agree" and "we got rid of it"."""
    verb = aux.head
    word = verb.lower_
    if word == "rid":
        return False
    if aux.doc[verb.i - 1].lower_ == "no" and word.removesuffix("ed") in _NO_PASSIVE:
        return False  # "what he did was no listened": did not look
    if _feeling(word) and not _doer_named(verb):
        return False
    if _dropped_g_or_en(word):
        return _was_given(aux, verb)
    if _participle(word):
        return True
    # "their faces to be modify", "it can be pick": the ending is missing.
    if aux.lower_ not in _BE_OR_GET_PLAIN or word in _NO_PASSIVE or word.endswith(("s", "ing")):
        return False
    return any(c.tag_ in {"MD", "TO"} and c.i < aux.i for c in verb.children) and not any(
        c.dep_ in {"dobj", "ccomp", "xcomp"} for c in verb.children
    )


def _passive_as_description(verb) -> bool:
    """ "The nation would be fractured": the parser calls the participle a
    describing word. It is a passive when a modal or "get" comes before it or
    "by" and the doer after it, and no word of degree marks a quality."""
    be = verb.head
    if verb.dep_ != "acomp" or be.lower_ not in _PASSIVE_HELPERS or not 0 < verb.i - be.i <= 3:
        return False
    word = verb.lower_
    if verb.tag_ != "VBN" or word in _STATE_PARTICIPLES or word == "rid" or _feeling(word):
        return False
    if not _participle(word) or any(c.lower_ in _DEGREE for c in verb.children):
        return False
    doc = verb.doc
    by = _doer_named(verb) or (verb.i + 1 < len(doc) and doc[verb.i + 1].lower_ == "by")
    return by or be.lower_[:3] in {"get", "got"} or any(c.tag_ == "MD" for c in be.children)


#: What can follow "should be allow" when the ending -ed is missing.
_AFTER_PARTICIPLE = frozenset(
    "to by for in into on with as at from because and or when if out".split()
)
#: Verbs whose plain form after "be" is another slip ("being socialize with
#: people": socializing), or whose participle tells how somebody is.
_NOT_LEFT_OFF = frozenset(
    """
    benefit communicate compete confuse determine graduate interact interest involve learn listen
    live mean participate please prepare satisfy socialize study think try wait want work worry
    """.split()
)
#: After "are" and "were" a plain verb is as often "are arriving" or "decided"
#: ("people are arrive at noon"); only with these is the passive the usual form.
_AFTER_ARE = frozenset(
    "suppose use allow ask force require expect assign encourage invite permit".split()
)
_PLAIN_HELPERS = frozenset({"are", "were", "be", "been", "being", "get", "gets", "got", "getting"})


def _ending_left_off(aux, verb) -> bool:
    """ "should be allow to paint it", "they are ask for money", "it can be use
    for art": the plain verb where only a participle fits. A verb that is also
    a noun needs "can be" before it or "by" after it."""
    from .word_forms import word_tables

    tables = word_tables()
    word, doc = verb.lower_, verb.doc
    if tables is None or word not in tables[1]["verb"] or verb.i + 1 >= len(doc):
        return False
    after = doc[verb.i + 1]
    if word in _NO_PASSIVE | _SAME_FORM | _NOT_LEFT_OFF or verb.tag_ not in {
        "VB",
        "VBP",
        "VBN",
        "VBD",
        "NN",
        "JJ",
    }:
        return False
    if word in tables[0]["verb"] or word.endswith(("s", "ing", "ed")):
        return False
    if aux.lower_ in {"are", "were"} and word not in _AFTER_ARE:
        return False
    if aux.i and doc[aux.i - 1].lower_ in {"there", "to"} and aux.lower_ in {"are", "were"}:
        return False
    if any(c.dep_ in {"dobj", "ccomp"} and c.i > verb.i for c in verb.children):
        return False
    if after.lower_ not in _AFTER_PARTICIPLE and not (after.is_punct and after.text in ".,!?;"):
        return False
    if word in tables[1]["adj"]:
        return False  # "be mean when"
    other = any(word in tables[1][kind] for kind in ("noun", "adv"))
    if not other:
        return aux.lower_ in _PLAIN_HELPERS and verb.tag_ != "NN"
    modal = aux.lower_ == "be" and any(doc[k].tag_ == "MD" for k in range(max(0, aux.i - 2), aux.i))
    there = any(doc[k].lower_ in {"there", "their", "it"} for k in range(max(0, aux.i - 4), aux.i))
    if after.lower_ == "by":
        return verb.tag_ in {"VB", "VBP"} and not there
    return modal and verb.tag_ == "VB" and not there


def _by_its_words(aux):
    """The participle after ``aux`` that the parse does not see, because it is
    misspelled ("was cought") or lost its ending ("should be allow to")."""
    if aux.lower_ not in _PASSIVE_HELPERS or aux.pos_ not in {"AUX", "VERB"}:
        return None
    if aux.lower_ in {"'s", "\u2019s", "s"}:
        return None  # "it's ruind people's lives": has
    doc, i = aux.doc, aux.i + 1
    while (
        i < len(doc)
        and i <= aux.i + 2
        and doc[i].tag_ == "RB"
        and _misspelt.is_known(doc[i].lower_)
    ):
        if doc[i].lower_ in _DEGREE:
            return None
        i += 1
    if i >= len(doc):
        return None
    verb = doc[i]
    if _feeling(verb.lower_) and not _doer_named(verb):
        return None
    if _dropped_g_or_en(verb.lower_):
        return verb if _was_given(aux, verb) else None
    if _slipped_participle(verb.lower_) or _ending_left_off(aux, verb):
        return verb
    return None


def passive_spans(doc: TextDoc) -> list[tuple[int, int]]:
    """Every passive verb ("were written"), by the parse. Do not infer voice
    from spelling alone."""
    parsed = doc.spacy_doc
    if parsed is None:
        return []
    hits = []
    cursor = 0
    for sent in doc.sentences:
        start = doc.clean.find(sent, cursor)
        if start < 0:
            continue
        cursor = start + len(sent)
        # Something was taken out inside the sentence, so its grammar cannot be
        # trusted. A citation taken out before or after it does no harm.
        if _text_rules.GAP in sent.strip(_text_rules.GAP + " \n\t.,"):
            continue
        span = parsed.char_span(start, cursor, alignment_mode="contract")
        for t in span or ():
            lost = _by_its_words(t)
            if lost is not None and lost.idx < cursor:
                hits.append((t.idx, lost.idx + len(lost.text)))
                continue
            if _passive_as_description(t):
                hits.append((t.head.idx, t.idx + len(t.text)))
                continue
            if t.head.lower_ in _STATE_PARTICIPLES:
                continue
            # A dash can stay glued to the word: "our sloop—the Amanda—was passed".
            if t.lower_.strip("\u2014\u2013-") not in _PASSIVE_HELPERS:
                continue
            if t.dep_ in {"auxpass", "aux:pass"} and t.head.pos_ == "VERB":
                if _finished_or_begun(t) or not _is_passive(t):
                    continue
                if start <= t.idx < t.head.idx < cursor:
                    hits.append((t.idx, t.head.idx + len(t.head.text)))
    return sorted(set(hits))


def passive_voice_ratio(doc: TextDoc) -> float:
    """Passive constructions / sentence count (approximated by regex)."""
    if not doc.sentence_count:
        return 0.0
    if _ff.text_v3():
        return len(passive_spans(doc)) / doc.sentence_count
    count = 0
    for pattern in PASSIVE_PATTERNS:
        count += len(re.findall(pattern, doc.clean, re.IGNORECASE))
    # Deduplicate crudely: cap at 1 per sentence
    return min(count, doc.sentence_count) / doc.sentence_count


def modal_verb_ratio(doc: TextDoc) -> float:
    """Modal verb tokens / total word tokens."""
    if not doc.word_count:
        return 0.0
    if _ff.lexicon_v2():
        from .lexicon_v2 import modal_spans

        return len(modal_spans(doc)) / doc.word_count
    modals = sum(1 for w in doc.lower_words if w in MODAL_VERBS)
    return modals / doc.word_count


def stop_word_ratio(doc: TextDoc) -> float:
    """Stop words / total word tokens."""
    if not doc.lower_words:
        return 0.0
    if _ff.text_v3():
        return _stop_word_ratio_v3(doc)
    stops = sum(1 for w in doc.lower_words if w in STOP_WORDS)
    return stops / doc.word_count


def avg_word_length(doc: TextDoc) -> float:
    """Mean character length of alphabetic word tokens."""
    if not doc.words:
        return 0.0
    if _ff.text_v3():
        return _avg_word_length_v3(doc)
    return sum(len(w) for w in doc.words) / len(doc.words)


# ── FEATURE_SET=3 rules ──────────────────────────────────────────────────────

#: Closed grammatical classes (Biber et al. 1999, sec. 2.4): determiners,
#: prepositions, pronouns, conjunctions, auxiliary verbs and particles ("to",
#: "not"), as universal POS tags.
FUNCTION_POS = frozenset({"DET", "ADP", "PRON", "CCONJ", "SCONJ", "AUX", "PART"})


@once_per_paper
def _function_word_ratio_v3(doc: TextDoc) -> float | None:
    """Share of words that are grammar words, read from the word-class
    tagger rather than a fixed list: the list missed "not", "no", "every",
    "upon", "over", "himself" and counted the verb "need" and "following".
    None without spaCy (the caller then keeps the list)."""
    from .tier5 import _is_word

    spacy_doc = doc.spacy_doc
    if spacy_doc is None:
        return None
    words = [t for t in spacy_doc if _is_word(t)]
    if not words:
        return None
    return sum(1 for t in words if t.pos_ in FUNCTION_POS) / len(words)


#: The stop list under fs3: constants.STOP_WORDS with the common grammar
#: words it missed (the review found "upon", "every", "over", "himself" never
#: counted) and without three words that are mostly content words in student
#: prose ("Students need time", "the following example", "dare"). spaCy's
#: published 326-word list was tried and put 48% of the dev papers above this
#: habit's NORM_BOUNDS ceiling of 0.60, so the project list is kept.
STOP_WORDS_V3 = (
    frozenset(STOP_WORDS)
    | frozenset(
        {
            "not", "no", "nor", "every", "each", "any", "all", "some", "both",
            "either", "neither", "upon", "over", "under", "off", "down", "up",
            "out", "toward", "towards", "like", "onto", "till", "until",
            "himself", "herself", "itself", "themselves", "myself", "yourself",
            "ourselves", "mine", "yours", "ours", "theirs", "hers", "being",
            "having", "whom", "whose",
        }
    )
) - frozenset({"need", "dare", "following"})  # fmt: skip


def _stop_word_ratio_v3(doc: TextDoc) -> float:
    """Share of words that are very common grammar words (STOP_WORDS_V3). A
    contraction counts when its first word does ("don't": "do"; "it's":
    "it"), whichever apostrophe was typed: under fs3 it is one word."""
    n = 0
    for w in doc.lower_words:
        if w in STOP_WORDS_V3 or _contraction_head(w) in STOP_WORDS_V3:
            n += 1
    return n / doc.word_count


_NT_HEADS = {"ca": "can", "wo": "will", "sha": "shall"}


def _contraction_head(word: str) -> str:
    """The first word of a contraction ("didn't": "did", "can't": "can",
    "won't": "will", "it's": "it"); the word itself when it has no
    apostrophe."""
    if word.endswith("n't"):
        head = word[:-3]
        return _NT_HEADS.get(head, head)
    return word.split("'", 1)[0]


#: A word for average word length: letters, with inner apostrophes and inner
#: hyphens kept inside the one word ("don't", "well-known"); never touching a
#: digit or another letter run ("21st" is not a word). Underscores and
#: asterisks around a word (markdown italics) are not part of it.
_LETTERS = r"[^\W\d_]"
_LENGTH_WORD = re.compile(rf"(?<![^\W_]){_LETTERS}+(?:['\u2019-]{_LETTERS}+)*(?![^\W_])")
#: Fragments of abbreviations, not words a writer chose: "e.g.", "i.e.",
#: and citation shorthand ("pp. 10", "cf.", "ch. 3", "vol.").
_ABBREVIATION_FRAGMENT = re.compile(
    r"\b(?:[A-Za-z]\.[A-Za-z]\.|(?:pp|p|cf|ch|chap|vol|vols|ibid|op|cit|ff)\.)",
    re.IGNORECASE,
)


def _avg_word_length_v3(doc: TextDoc) -> float:
    """Mean number of LETTERS per word (Mendenhall 1887): apostrophes and
    hyphens are not letters, a hyphenated compound is one word, and
    abbreviation pieces ("e.g.", "pp.") are not words."""
    text = _ABBREVIATION_FRAGMENT.sub(" ", doc.clean)
    lengths = [sum(1 for c in m.group() if c.isalpha()) for m in _LENGTH_WORD.finditer(text)]
    if not lengths:
        return 0.0
    return sum(lengths) / len(lengths)


# ── Public extraction function ───────────────────────────────────────────────


def extract_tier1(doc: TextDoc) -> dict[str, float]:
    return {
        "type_token_ratio": type_token_ratio(doc),
        "hapax_legomena_rate": hapax_legomena_rate(doc),
        "mean_sentence_length": mean_sentence_length(doc),
        "sentence_length_variance": sentence_length_variance(doc),
        "function_word_ratio": function_word_ratio(doc),
        "passive_voice_ratio": passive_voice_ratio(doc),
        "modal_verb_ratio": modal_verb_ratio(doc),
        "stop_word_ratio": stop_word_ratio(doc),
        "avg_word_length": avg_word_length(doc),
    }
