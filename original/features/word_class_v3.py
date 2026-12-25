"""Which words count as nouns, verbs, adjectives and adverbs (FEATURE_SET=3).

The small spaCy model tags each word from its neighbours and gets some wrong in
ways a reader sees at once: "This results in" as a noun, "notebook" as a verb,
"ritual" as an adjective, three adverbs in "as well as". The three word-class
habits (``tier5.adjective_rate``, ``adverb_rate``, ``noun_verb_ratio``) read
their words from here instead of from ``token.pos_``. The parse itself is never
changed, so every other habit that reads tags sees what it saw before.

A tag is changed only on one of these grounds:

* the word cannot be what the tag says: the word lists the model itself ships
  for its lemmatizer (WordNet's nouns, verbs, adjectives and adverbs) do not
  hold it under that class but do hold it under another;
* the place cannot: a singular pronoun before an -s form ("this results"), an
  article before a verb form ("its uses");
* the word is one piece of a fixed connective or preposition ("as well as",
  "even though", "according to"), a prefix cut off by its hyphen ("non-"), a
  form of "be", a pronoun, a number or a person's name.

Words the lists do not hold keep the model's tag. Without the word lists (no
model) only the last two grounds apply.
"""

from __future__ import annotations

import re
from collections import Counter

from ..constants import FUNCTION_WORDS
from . import misspelt_v3

NOUN, VERB, ADJ, ADV = "NOUN", "VERB", "ADJ", "ADV"
_CLASSES = (NOUN, VERB, ADJ, ADV)
_KEY = "word_classes_v3"

_BE = frozenset("am is are was were be been being m s ai".split())  # "I ' m", "ai n't"
#: Pronouns the model calls nouns, verbs or adjectives.
_PRONOUNS = frozenset(
    "others ours yours theirs hers none ye thou thee thine whoever whosoever whomsoever "
    "whatsoever oneself".split()
)
#: Prefixes the tokenizer cuts off at the hyphen ("non-violent"): not words.
_PREFIXES = frozenset(
    "non anti pre post pro re co semi multi sub inter ultra pseudo quasi neo ex un "
    "micro macro mini mega".split()
)
#: Fixed connectives and prepositions of several words (Quirk et al. 1985, 9.10
#: complex prepositions, 14.12 complex subordinators; Biber et al. 1999, 2.4.8
#: multi-word units). As a unit each joins or relates; no word in it is an
#: adverb or a describing word of its own.
_UNITS = tuple(
    tuple(u.split())
    for u in (
        "as well as|as long as|so long as|as soon as|as far as|so far as|in so far as|"
        "insofar as|even though|even if|rather than|other than|so that|now that|"
        "no matter|let alone|prior to|apart from|aside from|regardless of|irrespective of|"
        "as well|as such|as yet|as of|"
        # Prepositional phrases used whole: "at least", "of course".
        "of course|no doubt|at all|at least|at most|at best|at worst|at first|at last|"
        "at once|after all|above all|in general|in particular|in vain|in full|in short|"
        "in brief|in secret|in private|in public|in common|for sure|for certain|for good|"
        "for long|at large|of late|vice versa|"
        # More prepositions of two words (Quirk et al. 1985, 9.10-9.11).
        "instead of|because of|such as|due to|owing to|ahead of|outside of|inside of|"
        "along with|together with|next to|except for|thanks to"
    ).split("|")
)
_UNITS_BY_FIRST: dict[str, list[tuple[str, ...]]] = {}
for _u in sorted(_UNITS, key=len, reverse=True):
    _UNITS_BY_FIRST.setdefault(_u[0], []).append(_u)
#: Hedges whose "of" the model calls an adverb ("sort of", "kind of").
_FUNCTION_WORDS = frozenset({"of", "at", "unto", "to", "than"})

#: Verbs a describing word can follow ("felt ill", "was alone"), and those that
#: take an object and then one ("left them alone").
_LINKING_VERBS = frozenset(
    "am is are was were be been being 's 're 'm feel feels felt feeling seem seems seemed "
    "become becomes became look looks looked remain remains remained stay stays stayed "
    "fall falls fell".split()
)
_LEAVE = frozenset("leave leaves left leaving let lets letting".split())
_EITHER_WAY = frozenset({"alone", "ill", "well"})

#: Singular subjects no plural noun can follow.
_SINGULAR_SUBJECTS = frozenset(
    "this it he she who everyone everybody someone somebody nobody everything something "
    "nothing anyone anybody".split()
)
_PLURAL_SUBJECTS = frozenset({"i", "you", "we", "they"})
_OBJECT_PRONOUNS = frozenset({"me", "him", "her", "us", "them"})
_FINITE_TAGS = frozenset({"VBD", "VBP", "VBZ", "MD"})
_ARGUMENTS = frozenset({"pobj", "dobj", "nsubj", "nsubjpass"})
_CLAUSE_HEADS = frozenset({"ROOT", "relcl", "ccomp", "advcl", "conj", "parataxis"})
_SUBJECTS = frozenset({"nsubj", "nsubjpass", "expl"})
_NOUN_PARTS = frozenset({"det", "amod", "poss", "nummod"})
#: Participles that serve as prepositions (Quirk et al. 1985, 9.8).
_PARTICIPLE_PREPOSITIONS = frozenset(
    "according including excluding regarding concerning following depending owing barring "
    "considering respecting touching".split()
)
#: Quantity words standing for a noun ("paying less", "a little", "the former").
_QUANTITY = frozenset(
    "more less most least much enough little few former latter first second last next".split()
)

#: Everyday describing words the lists hold only as nouns.
_ALSO_ADJECTIVES = frozenset({"fun", "fellow"})

#: "p.m.", "e.g."; a web address; a Roman numeral.
_NOT_WORDS = re.compile(
    r"(?:(?:[a-z]{1,3}\.)+[a-z]{1,3}\.?|[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?|(?=.*[vx])[ivxl]{2,})$",
    re.IGNORECASE,
)

_ADJ_ENDING = re.compile(
    r"(?:al|ous|ful|less|able|ible|ive|ish|ic|ary|ory|oid|ist|esque|like|ian|ean|ed|ing|ate|"
    r"ese|ble)$"
)
#: Of those, the endings that still mark a describing word when the lists hold
#: the word only as a noun ("humanoid robot", "absurdist views").
_ADJ_ENDING_OF_NOUN = re.compile(r"(?:oid|ist|ic|ary|ive|ous|ish|able|arian)$")


def _word_lists():
    """``(index, exceptions, rules)`` from the model's lemmatizer, or None. The
    index holds sets (``word_forms.word_tables``): the model's own are lists of
    up to 57,000 words, slow to search."""
    from .word_forms import word_tables

    tables = word_tables()
    if tables is None:
        return None
    exceptions, index, _, rules = tables
    return index, exceptions, rules


def _listed(word: str, lists, memo: dict[str, frozenset[str]]) -> frozenset[str]:
    """The classes the word lists hold ``word`` under, inflected forms included."""
    if lists is None:
        return frozenset()
    if word not in memo:
        index, exceptions, rules = lists
        found = set()
        for cls in _CLASSES:
            key = cls.lower()
            if (
                word in index[key]
                or word in exceptions[key]
                or any(
                    old and word.endswith(old) and word[: -len(old)] + new in index[key]
                    for old, new in (rules[key] if key in rules else ())
                )
            ):
                found.add(cls)
        if word in _ALSO_ADJECTIVES:
            found.add(ADJ)
        # "hateth", "passeth": the old third person.
        if not found and word.endswith("eth"):
            if word[:-3] in index["verb"] or word[:-2] in index["verb"]:
                found.add(VERB)
        if not found:
            # "intresting", "beutiful": the class of the word meant, when every
            # word one slip away has it.
            # An s too many is no slip of the pen ("their emotionals"): left alone.
            near = misspelt_v3.meant(word)
            near = near if word[:-1] not in near or word[-1] != "s" else ()
            offered = [_listed(w, lists, memo) for w in near]
            found.update(frozenset.intersection(*offered) if offered else ())
        memo[word] = frozenset(found)
    return memo[word]


def _bare(low: str) -> str:
    """A word without what the tokenizer left on it ("paper.[9", "true.--i")."""
    return re.split(r"[.\[\u2014]", low, maxsplit=1)[0] or low


def _is_word(t) -> bool:
    text = t.text
    if not any(c.isalpha() for c in text) or text[0].isdigit() or _NOT_WORDS.match(text):
        return False
    return text[0] not in "'\u2019" and text.lower() not in ("n't", "n\u2019t")


def _child(t, deps) -> bool:
    return any(c.dep_ in deps for c in t.children)


def _unit_words(doc) -> set[int]:
    """Positions of the words inside a fixed connective or preposition."""
    lows = [t.lower_ for t in doc]
    out: set[int] = set()
    for i, w in enumerate(lows):
        if i in out:
            continue
        for unit in _UNITS_BY_FIRST.get(w, ()):
            end = i + len(unit)
            if tuple(lows[i:end]) != unit or lows[end : end + 1] == ["-"]:
                continue  # "as well-read as"
            # "in general terms", "at first sight", "no doubt remains about
            # it": the last word still belongs to what follows.
            last = doc[end - 1]
            loose = last.dep_ in ("amod", "compound") and last.head.i == end
            if len(unit) == 2 and (loose or last.dep_ in ("nsubj", "dobj")):
                continue
            out.update(range(i, end))
            break
    return out


_SO_STANDS_FOR_A_CLAUSE = frozenset(
    """
    do does did doing done think thinks thought say says said hope believe guess suppose if even
    and ever is are was were not
    """.split()
)


def _is_than(t) -> bool:
    """ "More important then everyone else's": "then" written for "than", straight
    after a comparative."""
    doc, i = t.doc, t.i
    if t.lower_ != "then" or i < 2 or i + 1 >= len(doc) or doc[i + 1].is_punct:
        return False
    before, further = doc[i - 1], doc[i - 2]
    if before.tag_ in ("JJR", "RBR") or before.lower_ in ("rather", "other"):
        return True
    return before.pos_ in (ADJ, ADV) and further.lower_ in ("more", "less")


def _joins_clauses(t) -> bool:
    """ "so" opening a clause ("so he left", "So, we went"): a conjunction, not
    the adverb of "so tall", "had so corrupted", "did so"."""
    if t.dep_ in ("mark", "cc"):
        return True
    doc, i = t.doc, t.i
    before = doc[i - 1] if i > t.sent.start else None
    opens = before is None or before.is_punct or before.pos_ == "CCONJ"
    if i + 1 >= len(doc):
        return False
    after = doc[i + 1]
    if not opens:
        # "took a copy of it so the scientist could look": after a whole clause,
        # a subject right after "so" starts the next one ("if you do so you ..."
        # and "I think so" stand for a clause and stay).
        starts = after.lower_ in _PLURAL_SUBJECTS | _SINGULAR_SUBJECTS or after.lower_ == "the"
        return starts and before.lower_ not in _SO_STANDS_FOR_A_CLAUSE
    if after.text == ",":
        return True
    return t.head.pos_ in ("VERB", "AUX") and t.head.i > i and after.i < t.head.i


def _names(doc) -> set[str]:
    """Capitalised words the model reads as a name most of the time here."""
    name: Counter[str] = Counter()
    other: Counter[str] = Counter()
    for t in doc:
        if t.text[:1].isupper():
            (name if t.pos_ == "PROPN" else other)[t.text] += 1
    return {w for w, n in name.items() if n > other[w]}


def _is_verb_place(t) -> bool:
    """An -s form tagged as a plural noun, standing where only a verb can."""
    doc, i = t.doc, t.i
    if i == t.sent.start:
        return False
    k = i - 1
    while k > t.sent.start and doc[k].pos_ == "ADV":
        k -= 1
    if doc[k].lower_ == "all" and k > t.sent.start:  # "this all results in"
        k -= 1
    if doc[k].lower_ == "this" and k > t.sent.start and doc[k - 1].pos_ == "ADP":
        return False  # "by this means"
    if doc[k].lower_ in _SINGULAR_SUBJECTS:
        return t.lower_.endswith("s")  # not "this people"
    if doc[i - 1].pos_ in ("AUX", VERB):  # "Amtrak has stops in Maine"
        return False
    subjects = [c for c in t.children if c.dep_ in _SUBJECTS and c.i < i]
    if any(c.lower_ in _OBJECT_PRONOUNS for c in subjects):
        return False  # "consider them martyrs"
    if subjects and not _child(t, _NOUN_PARTS):
        return t.dep_ in _CLAUSE_HEADS
    if i + 1 >= t.sent.end:
        return False
    # "The story centers on loss": no other verb in the sentence, or the
    # parser made this word its head. A heading has neither the article nor
    # the full stop ("Web updates to the site").
    before, after = doc[i - 1], doc[i + 1]
    if before.tag_ not in ("NN", "NNP") or t.sent[-1].text not in '.!?"\u201d':
        return False
    if t.dep_ != "ROOT" and (
        t.sent.root.pos_ == VERB or any(u.tag_ in _FINITE_TAGS for u in t.sent)
    ):
        return False  # "Put the cups in the closet" has its verb
    if any(c.dep_ in ("det", "nummod") and c.lower_ in ("these", "those") for c in t.children):
        return False
    if after.pos_ == "DET" or after.tag_ == "PRP$" or after.lower_.endswith("ly"):
        return True
    own_article = before.tag_ == "NNP" or any(
        u.pos_ == "DET" or u.tag_ == "PRP$" for u in doc[max(t.sent.start, i - 4) : i]
    )
    return own_article and after.pos_ in ("ADP", "PART") and after.lower_ != "of"


def _only_verb_of_short_sentence(t, lists, memo) -> bool:
    """ "My bunkmate snored.", "The lantern flickers.": the parser joins the two
    into one noun phrase and the sentence is left with no verb. The word is that
    verb when it can be one, closes the sentence (an -ly adverb may follow),
    comes straight after a singular noun with its article, and nothing else in
    the sentence is a finite verb. "The car crashes." may be a fragment, but a
    fragment that ends in a full stop is rarer than a short sentence."""
    doc, i, sent = t.doc, t.i, t.sent
    if t.dep_ != "ROOT" or i - sent.start < 2 or sent[-1].text not in (".", "!"):
        return False
    first = doc[sent.start]
    if not (first.pos_ == "DET" or first.tag_ == "PRP$") or i - sent.start > 4:
        return False
    after = [u for u in doc[i + 1 : sent.end] if not u.is_punct]
    if len(after) > 1 or (after and not after[0].lower_.endswith("ly")):
        return False
    if any(u.tag_ in _FINITE_TAGS or u.is_punct for u in doc[sent.start : i]):
        return False
    before = doc[i - 1]
    if before.tag_ in ("NNS", "NNPS") or before.pos_ not in ("NOUN", "ADJ"):
        return False
    return NOUN in _listed(before.lower_, lists, memo) or not _listed(before.lower_, lists, memo)


def _noun(t, listed) -> str | None:
    """The class of a word tagged NOUN."""
    low = t.lower_
    if VERB in listed:
        if t.tag_ == "NNS" and _is_verb_place(t):
            return VERB
        if NOUN not in listed and not low.endswith("ing"):
            # The lists have gaps ("overdose" only as a verb), so the place
            # must allow a verb too.
            before = t.doc[t.i - 1] if t.i > t.sent.start else None
            blocked = before is None or before.pos_ in ("ADP", "DET", "ADJ", "NUM", "VERB")
            if not blocked and t.dep_ not in ("attr", "compound"):
                if t.tag_ == "NNS" or not _child(t, _NOUN_PARTS | {"compound"}):
                    return VERB
        if t.tag_ == "NN" and not _child(t, _NOUN_PARTS):
            if _child(t, {"aux"}):
                return VERB
            subject = any(c.dep_ in _SUBJECTS and c.i < t.i for c in t.children)
            is_not = not any(c.pos_ == "AUX" for c in t.children)  # "it is face down"
            if t.dep_ in ("relcl", "advcl") and subject and is_not:
                return VERB
    if ADJ in listed and VERB in listed and NOUN not in listed and t.dep_ == "acomp":
        return ADJ  # "it is intresting"
    if listed and NOUN not in listed and VERB not in listed:
        if ADJ not in listed:
            return ADV
        if t.dep_ in ("amod", "compound"):
            return ADJ
        a_thing = any(c.dep_ == "det" and c.lower_ in ("a", "an") for c in t.children)
        return NOUN if low.endswith("er") or a_thing else ADJ  # "gave him a physical"
    return NOUN


def _verb(t, listed) -> str | None:
    """The class of a word tagged VERB."""
    doc, i = t.doc, t.i
    if t.dep_ == "prep" and t.lower_ in _PARTICIPLE_PREPOSITIONS:
        return None
    after = doc[i + 1] if i + 1 < len(doc) else None
    before = doc[i - 1] if i > t.sent.start else None
    if listed and VERB not in listed:
        # "to showcase these", "will dole out": used as a verb all the same.
        led = before is not None and (before.lower_ == "to" or before.tag_ in ("MD", "CC"))
        if led and after is not None and (after.pos_ in ("DET", "PRON") or after.dep_ == "prt"):
            return VERB
        if ADJ in listed:
            return VERB if t.tag_ == "VBD" else ADJ
        if ADV in listed:
            return ADV
        k = i - 1
        while k > t.sent.start and doc[k].pos_ == "ADV":
            k -= 1
        misspelt = k >= t.sent.start and doc[k].lower_ in _SINGULAR_SUBJECTS | _PLURAL_SUBJECTS
        return VERB if misspelt else NOUN  # "he quickly losses", "you git"
    if NOUN in listed and t.tag_ in ("VB", "VBP", "VBZ"):
        if before is not None and (
            before.lower_ in ("the", "a", "an")
            or before.tag_ == "PRP$"
            or (before.lower_ in ("these", "those") and t.tag_ == "VBZ")
        ):
            return NOUN
        if (
            t.dep_ == "pobj"
            and t.head.lower_ not in ("but", "than", "except")
            and not _child(t, _SUBJECTS)
            and (after is None or after.is_punct or after.pos_ in ("ADP", "CCONJ", "AUX"))
        ):
            return NOUN
    return VERB


def _adjective(t, listed) -> str | None:
    """The class of a word tagged ADJ."""
    low, doc, i = t.lower_, t.doc, t.i
    if low == "enough" or low in _QUANTITY and (t.dep_ in _ARGUMENTS or t.dep_ == "npadvmod"):
        return None
    if ADJ in listed:
        if NOUN not in listed or t.tag_ != "JJ" or t.dep_ not in _ARGUMENTS:
            return ADJ
        after = doc[i + 1] if i + 1 < len(doc) else t
        if after.lower_ in ("and", "or", "to", "enough") or doc[i - 1].lower_ == "those":
            return ADJ  # "moderate to severe", "commercial and independent", "those present"
        dets = {c.lower_ for c in t.children if c.dep_ in ("det", "poss") and i - c.i <= 2}
        dets.discard("her")  # "rendering her blind"
        if dets:  # "in a ritual", not "the rich"
            return NOUN if dets != {"the"} else ADJ
        if t.dep_ == "pobj" and t.head.lower_ not in ("than", "as", "like"):
            return NOUN  # "the evolution of ritual"
        return ADJ
    if not listed:
        if _ADJ_ENDING.search(low):
            return ADJ
        if t.text[:1].isupper() and low.endswith("an"):
            return ADJ  # "Moldovan"
        if t.text[:1].isupper() and t.i != t.sent.start:
            return None  # a name
        return NOUN if t.dep_ in _ARGUMENTS or t.dep_ in ("compound", "attr") else ADJ
    if listed == {ADV}:
        return ADV
    if low.endswith(("ing", "ed")) and t.dep_ not in _ARGUMENTS:
        return ADJ
    if NOUN in listed:
        if VERB in listed and t.dep_ in ("ROOT", "relcl", "ccomp", "advcl"):
            return VERB
        if t.dep_ == "amod" and (t.text[:1].isupper() or _ADJ_ENDING_OF_NOUN.search(low)):
            return ADJ  # "Arab men", "a humanoid robot"
        return NOUN
    if VERB in listed and not re.search(r"(?:ed|en|ing|n|t)$", low):
        return VERB
    return ADJ


def _adverb(t, listed) -> str | None:
    """The class of a word tagged ADV."""
    low, doc, i = t.lower_, t.doc, t.i
    if low in _FUNCTION_WORDS or (low == "so" and _joins_clauses(t)) or _is_than(t):
        return None
    if not listed and misspelt_v3.meant(low) and misspelt_v3.meant(low) <= FUNCTION_WORDS:
        return None  # "becuase"
    if low in _QUANTITY and t.dep_ in _ARGUMENTS and i + 1 < len(doc):
        if doc[i + 1].lower_ in ("than", "of"):  # "involves more than reading"
            return None
    if low == "well" and i + 2 < len(doc) and doc[i + 1].text == "-":
        if doc[i + 2].lower_ == "being":
            return None
    if low in _EITHER_WAY:
        head = t.head.lower_.replace("\u2019", "'")
        follows = t.i > t.head.i and not (
            i + 1 < len(doc) and doc[i + 1].pos_ in ("ADJ", "VERB", "ADV")
        )
        if follows and (
            (head in _LINKING_VERBS and doc[i - 1].pos_ not in ("NOUN", "PROPN", "PRON"))
            or (head in _LEAVE and low == "alone")
        ):
            return ADJ
    if listed and ADV not in listed and low not in ("neither", "either", "every", "that"):
        if t.dep_ in ("advmod", "npadvmod"):
            return ADV  # "online", "upside down"
        return ADJ if ADJ in listed else NOUN if NOUN in listed else ADV
    return ADV


_BY_TAG = {NOUN: _noun, VERB: _verb, ADJ: _adjective, ADV: _adverb}


def word_classes(doc) -> list[str | None]:
    """For each token of a parsed text: NOUN (common nouns), VERB (lexical
    verbs), ADJ, ADV, or None for everything else. Kept on the parse, so the
    habits and anything that shows their words read one answer."""
    kept = doc.user_data.get(_KEY)
    if kept is not None:
        return kept
    lists = _word_lists()
    memo: dict[str, frozenset[str]] = {}
    units = _unit_words(doc)
    names = _names(doc)
    out: list[str | None] = [None] * len(doc)
    for t in doc:
        if t.pos_ not in _BY_TAG or not _is_word(t):
            continue
        low = t.lower_
        if (low in _PRONOUNS and t.pos_ != ADV) or (t.pos_ == VERB and low in _BE):
            continue
        if t.i in units and (t.pos_ in (ADV, ADJ) or low == "let"):
            continue
        if low in _PREFIXES and (
            low == "non" or (t.i + 1 < len(doc) and doc[t.i + 1].text == "-" and not t.whitespace_)
        ):
            continue
        listed = _listed(_bare(low), lists, memo)
        if t.text in names and (t.pos_ in (VERB, ADV) or t.pos_ not in listed):
            if t.pos_ != ADJ or not (_ADJ_ENDING.search(low) or low.endswith("an")):
                continue
        after_prefix = t.i > 1 and doc[t.i - 1].text == "-" and doc[t.i - 2].lower_ in _PREFIXES
        if lists is None or after_prefix:
            out[t.i] = t.pos_
        elif listed == {VERB} and low.endswith("eth"):
            out[t.i] = VERB
        elif (
            t.pos_ == NOUN
            and VERB in listed
            and (t.tag_ == "NNS" or low.endswith("ed"))
            and _only_verb_of_short_sentence(t, lists, memo)
        ):
            out[t.i] = VERB
        else:
            out[t.i] = _BY_TAG[t.pos_](t, listed)
    _join_verbs(doc, out, lists, memo)
    doc.user_data[_KEY] = out
    return out


def _join_verbs(doc, out, lists, memo) -> None:
    """ "thinks and acts": a verb joined straight to a verb is a verb."""
    for t in doc[2:]:
        if out[t.i] != NOUN or doc[t.i - 1].lower_ not in ("and", "or", "but"):
            continue
        if VERB not in _listed(t.lower_, lists, memo) or t.dep_ == "compound":
            continue
        if _child(t, _NOUN_PARTS):
            continue
        left = doc[t.i - 2]
        if out[left.i] != VERB:
            continue
        third_person = left.tag_ in ("VBZ", "NNS")
        if (t.tag_ == "NNS" and third_person) or (t.tag_ == "NN" and left.tag_ in ("VB", "VBP")):
            out[t.i] = VERB
