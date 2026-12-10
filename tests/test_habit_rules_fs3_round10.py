"""FEATURE_SET=3, tenth round: comma_splice_rate whitelist leaks.

The round-9 whitelist was judged on unread books (items_fs3_fresh10) at 17 of
22 right. The five wrong places, per both labellers, were three series of
clauses closed by ", and" ("A did x, B did y, and C did z"), one aside that
interrupts a sentence which then goes on ("Men were shaking hands, it did not
matter with whom, and bubbling over ..."), and one absolute phrase with no
finite verb ("..., her heart gripped by pain").

They leaked because the series check only looked at an ", and" hanging on one
of the two verbs and opening a noun phrase, while the parse hung it on a third
clause, on a noun, or opened the item with an adjective or a preposition. The
fix reads the words instead:

* a later ", and" / ", or" (before a semicolon, colon, dash or ", but") that
  opens a clause with its own subject and finite verb, or a verbless last
  item running to the end of the sentence, makes the commas a series;
* ", and" plus a predicate with no subject right after the right clause makes
  the right clause an aside;
* each verb must be finite by its form (VerbForm=Fin or a modal, or such an
  auxiliary), never a bare past participle, and a regular "-ed" form with a
  possessive noun subject, no object and "by" right after it is a participle
  with its agent, not a past tense.

", but" is deliberately not a series joiner: in fresh and fresh7 both
labellers read "A, B, but C" as a splice between A and B (five places).

The parse-shape tests build the spaCy parse by hand, so they pin the rule on
the very parse that leaked whatever the installed model makes of the words.

Under FEATURE_SET unset / 1 / 2 none of these rules is read.
"""

from __future__ import annotations

import pytest

from original.features import feature_flags as ff
from original.features import prosodic
from original.features.tier1 import TextDoc

HAS_SPACY = TextDoc("You may go.").spacy_doc is not None
needs_spacy = pytest.mark.skipif(not HAS_SPACY, reason="en_core_web_sm not installed")

_MORPH = {
    "VBD": "Tense=Past|VerbForm=Fin",
    "VBZ": "Tense=Pres|VerbForm=Fin",
    "VBP": "Tense=Pres|VerbForm=Fin",
    "VBN": "Aspect=Perf|Tense=Past|VerbForm=Part",
    "VBG": "Aspect=Prog|Tense=Pres|VerbForm=Part",
    "VB": "VerbForm=Inf",
}


def _found(text: str) -> list[str]:
    with ff.measuring("fs3"):
        doc = TextDoc(text)
        return [doc.clean[a:b] for a, b in prosodic.comma_splice_spans(doc)]


def _parse(rows: str):
    """A hand-built parse: one token per line, "word TAG POS dep head"."""
    import spacy
    from spacy.tokens import Doc

    words, tags, pos, deps, heads = [], [], [], [], []
    for line in rows.strip().splitlines():
        w, t, p, d, h = line.split()
        words.append(w)
        tags.append(t)
        pos.append(p)
        deps.append(d)
        heads.append(int(h))
    spaces = [i + 1 < len(words) and words[i + 1] not in (",", ".") for i in range(len(words))]
    morphs = [_MORPH.get(t, "") for t in tags]
    return Doc(
        spacy.blank("en").vocab,
        words=words,
        spaces=spaces,
        tags=tags,
        pos=pos,
        deps=deps,
        heads=heads,
        morphs=morphs,
    )


def _has_splice(rows: str) -> bool:
    with ff.measuring("fs3"):
        return prosodic._sentence_has_splice(list(_parse(rows)))


def _without_round10(monkeypatch):
    monkeypatch.setattr(prosodic, "_finite_by_form", lambda v: True)
    monkeypatch.setattr(prosodic, "_passive_past_form", lambda v, s: False)
    monkeypatch.setattr(prosodic, "_later_clause_joined", lambda r, h: False)


# The parse of "One received ..., another was placed ..., two others were
# appointed ..., and several medical men received ...": the closing ", and"
# hangs on the third clause, and its item opens with an adjective.
SERIES_THIRD_CLAUSE = """
One CD NUM nsubj 1
took VBD VERB ccomp 20
a DT DET det 3
post NN NOUN dobj 1
at IN ADP prep 3
Lima NNP PROPN pobj 4
, , PUNCT punct 9
another DT PRON nsubjpass 9
was VBD AUX auxpass 9
put VBN VERB conj 1
at IN ADP prep 9
the DT DET det 12
head NN NOUN pobj 10
of IN ADP prep 12
a DT DET det 15
college NN NOUN pobj 13
, , PUNCT punct 20
two CD NUM nummod 18
others NNS NOUN nsubjpass 20
were VBD AUX auxpass 20
made VBN VERB ROOT 20
teachers NNS NOUN oprd 20
at IN ADP prep 21
Quito NNP PROPN pobj 22
, , PUNCT punct 20
and CC CCONJ cc 20
several JJ ADJ amod 28
young JJ ADJ amod 28
doctors NNS NOUN nsubj 29
found VBD VERB conj 20
places NNS NOUN dobj 29
in IN ADP prep 29
the DT DET det 33
army NN NOUN pobj 31
. . PUNCT punct 20
"""

# "..., courtiers were such under Louis XIV, and ecclesiastics at Rome": the
# last item leaves its verb out and the parse hangs ", and" on a name.
SERIES_GAPPED = """
Learned JJ ADJ amod 1
lawyers NNS NOUN nsubj 2
were VBD AUX ccomp 8
nobles NNS NOUN attr 2
under IN ADP prep 3
Cromwell NNP PROPN pobj 4
, , PUNCT punct 8
soldiers NNS NOUN nsubj 8
were VBD AUX ROOT 8
such JJ ADJ acomp 8
under IN ADP prep 8
Charles NNP PROPN compound 12
Stuart NNP PROPN pobj 10
, , PUNCT punct 12
and CC CCONJ cc 12
bishops NNS NOUN conj 12
at IN ADP prep 15
Canterbury NNP PROPN pobj 16
. . PUNCT punct 8
"""

# "..., and with a ferocious snarl he bounded ...": the last clause opens on
# a preposition and the parse hangs its verb on the noun before it.
SERIES_PREPOSITION_FIRST = """
The DT DET det 1
fur NN NOUN nsubj 5
of IN ADP prep 1
his PRP$ PRON poss 4
back NN NOUN pobj 2
rose VBD VERB ROOT 5
slowly RB ADV advmod 5
and CC CCONJ cc 6
steadily RB ADV conj 6
, , PUNCT punct 15
the DT DET det 11
hair NN NOUN nsubj 15
on IN ADP prep 11
his PRP$ PRON poss 14
neck NN NOUN pobj 12
stood VBD VERB conj 5
on IN ADP prep 15
end NN NOUN pobj 16
, , PUNCT punct 15
and CC CCONJ cc 15
with IN ADP prep 15
a DT DET det 22
growl NN NOUN pobj 20
he PRP PRON nsubj 24
sprang VBD VERB relcl 22
into IN ADP prep 24
the DT DET det 27
yard NN NOUN pobj 25
. . PUNCT punct 5
"""

# A true splice with the same shape and no closing ", and": still counted.
PLAIN_SPLICE = """
The DT DET det 1
fur NN NOUN nsubj 2
rose VBD VERB ROOT 2
slowly RB ADV advmod 2
, , PUNCT punct 7
the DT DET det 6
hair NN NOUN nsubj 7
stood VBD VERB conj 2
on IN ADP prep 7
end NN NOUN pobj 8
. . PUNCT punct 2
"""

# "..., another placed at the head ...": a bare past participle with no
# auxiliary is not a finite verb.
BARE_PARTICIPLE = """
One CD NUM nsubj 1
took VBD VERB ROOT 1
a DT DET det 3
post NN NOUN dobj 1
at IN ADP prep 3
Lima NNP PROPN pobj 4
, , PUNCT punct 8
another DT PRON nsubj 8
put VBN VERB conj 1
at IN ADP prep 8
the DT DET det 11
head NN NOUN pobj 9
. . PUNCT punct 1
"""


# ── Parse shapes that leaked in fresh10, reworded ────────────────────────────


@pytest.mark.parametrize(
    "rows",
    [SERIES_THIRD_CLAUSE, SERIES_GAPPED, SERIES_PREPOSITION_FIRST],
    ids=["third-clause", "gapped", "preposition-first"],
)
def test_leaked_shape_no_longer_counted(rows, monkeypatch):
    assert not _has_splice(rows)
    _without_round10(monkeypatch)
    assert _has_splice(rows)  # it was counted before this round


def test_plain_splice_shape_still_counted():
    assert _has_splice(PLAIN_SPLICE)


def test_finite_by_form():
    doc = _parse(SERIES_THIRD_CLAUSE)
    assert prosodic._finite_by_form(doc[1])  # took: VBD, VerbForm=Fin
    assert prosodic._finite_by_form(doc[9])  # was put: a finite auxiliary
    assert not prosodic._finite_by_form(_parse(BARE_PARTICIPLE)[8])  # put alone


NOUN_LIST = """
He PRP PRON nsubj 1
sold VBD VERB ROOT 1
pears NNS NOUN dobj 1
, , PUNCT punct 2
plums NNS NOUN conj 2
, , PUNCT punct 4
and CC CCONJ cc 4
figs NNS NOUN conj 4
. . PUNCT punct 1
"""


def test_noun_list_is_not_a_gapped_clause():
    """A closing ", and" after a list of three nouns ("pears, plums, and figs") is not
    the verbless last clause of a series; one name joined to one noun is."""
    assert prosodic._in_noun_list(_parse(NOUN_LIST)[6])
    assert not prosodic._in_noun_list(_parse(SERIES_GAPPED)[14])


# ── Whole sentences through the installed parser ─────────────────────────────

NOT_SPLICES = [
    # a series of clauses closed by ", and", the last opening on a preposition
    "The muscles of his arms tightened, the hair on his neck stood up, and with a growl "
    "he sprang into the yard.",
    # an aside interrupting a clause that goes on after ", and"
    "Boys were throwing hats, it did not matter at whom, and shouting loudly in the street.",
    "Women were waving flags, it did not matter at whom, and laughing aloud in the square.",
    # an absolute phrase: a possessive noun, an "-ed" participle and its agent
    "Anna listened with all her might, her soul gripped by dread.",
]


@needs_spacy
@pytest.mark.parametrize("text", NOT_SPLICES)
def test_reworded_not_counted(text, monkeypatch):
    assert _found(text) == []
    _without_round10(monkeypatch)
    assert len(_found(text)) == 1  # it was counted before this round


SPLICES = [
    "The dog barked, the cat ran.",
    "The gates opened, the passengers poured out.",
    # an "and" with no comma before it joins two predicates, not a third clause
    "The rain stopped, the children ran outside and played.",
    "The lamp went out, the room grew cold and dark.",
    # "by" after an "-ed" form with a plain noun subject is a place, not an agent
    "The man sat down, the boy walked by the river.",
    # ", but" closes the series, so the later ", and" adds nothing to it
    "Things are more or less divine, states of mind are more or less religious, reactions "
    "are more or less total, but the boundaries are always misty, and it is everywhere a "
    "question of amount and degree.",
]


@needs_spacy
@pytest.mark.parametrize("text", SPLICES)
def test_true_splices_still_counted(text):
    assert len(_found(text)) == 1


# ── v1 / fs2 untouched ───────────────────────────────────────────────────────


@pytest.mark.parametrize("measurement", ["v1", "fs2"])
def test_round10_rules_not_read_outside_fs3(monkeypatch, measurement):
    """v1 and fs2 measure splices without any round-10 rule: every round-10
    helper raises if called and the whole prosodic measurement still runs."""

    def boom(*_a, **_k):
        raise AssertionError("fs3-only rule read")

    for name in (
        "_finite_by_form",
        "_passive_past_form",
        "_later_clause_joined",
        "_in_noun_list",
        "_comma_count",
    ):
        monkeypatch.setattr(prosodic, name, boom)
    with ff.measuring(measurement):
        for text in [*NOT_SPLICES, *SPLICES]:
            prosodic.extract_prosodic(TextDoc(text))
