"""Reference measurements for the source-use and distribution habits.

Written from each habit's plain name and teacher meaning, plus the published
definition cited in each function, without reading the engine's code.

Each entry: ``code: {"fn": text -> float | None, "same_units": bool}``.

Text handling, shared by every function (kept simple on purpose):

* Page markers (U+001F) are removed.
* Everything from a bibliography or notes heading on ("Works Cited",
  "References", "Bibliography", "Notes", "Endnotes", ...) is cut, but only
  when that heading sits past 40% of the paper's words, so a mid-paper
  "Notes" line in the first part is kept. ``ibid_usage_rate`` reads the
  whole text instead, since its notes live there.
* Paragraphs are blocks separated by blank lines. A paragraph that is one
  short line (12 words or fewer) not ending a sentence, or a line starting
  with ``#``, is a heading and is dropped. A paste with no blank lines but
  long lines has each line read as a paragraph.
* Sentences are split after ``.``, ``!`` or ``?`` (plus any closing quote or
  bracket) when followed by space and a capital letter, digit or opening
  quote. Abbreviations such as "Dr. Smith" can split wrongly; accepted.
* Page-bottom footnotes inside the body are not detected and stay as prose.
"""

from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

# ---------------------------------------------------------------- text handling

_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
_BIB_HEAD = re.compile(
    r"^\s*(?:#+\s*)?(works cited|works consulted|references|reference list|bibliography|"
    r"select bibliography|literature cited|sources|sources cited|notes|endnotes|footnotes)"
    r"\s*:?\s*$",
    re.IGNORECASE,
)
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"”’)\]]*\s+(?=[\"“‘(\[]?[A-Z0-9])")


def _words(s: str) -> list[str]:
    return _WORD.findall(s)


def _cut_back_matter(text: str) -> str:
    """Drop everything from a bibliography/notes heading placed past 40% of the words."""
    text = text.replace("\x1f", "")
    lines = text.split("\n")
    total = len(_words(text)) or 1
    seen = 0
    for i, line in enumerate(lines):
        if _BIB_HEAD.match(line) and seen >= 0.4 * total:
            return "\n".join(lines[:i])
        seen += len(_words(line))
    return text


def _is_heading(par: str) -> bool:
    lines = [ln for ln in par.split("\n") if ln.strip()]
    if not lines:
        return True
    if lines[0].lstrip().startswith("#"):
        return True
    if len(lines) == 1:
        s = lines[0].strip()
        return len(_words(s)) <= 12 and not re.search(r"[.!?:;\"”’)]$", s)
    return False


def _raw_paragraphs(text: str) -> list[str]:
    """Body paragraphs with their original line layout (indentation kept)."""
    body = _cut_back_matter(text)
    pars = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    if len(pars) == 1:
        lines = [ln for ln in pars[0].split("\n") if ln.strip()]
        if len(lines) > 1 and np.mean([len(_words(ln)) >= 25 for ln in lines]) >= 0.5:
            pars = lines
    return [p for p in pars if not _is_heading(p)]


def _paragraphs(text: str) -> list[str]:
    """Body paragraphs, each flattened to one line."""
    return [" ".join(p.split()) for p in _raw_paragraphs(text)]


def _sentences(par: str) -> list[str]:
    return [s for s in _SENT_SPLIT.split(par) if _words(s)]


def _body_sentences(text: str) -> list[str]:
    return [s for p in _paragraphs(text) for s in _sentences(p)]


# ---------------------------------------------------------------- citations

# Reporting verbs, grouped by Hyland (2002, "Activity and evaluation:
# reporting practices in academic writing"): factive verbs and the writer's
# positive non-factive verbs read as strong; tentative non-factive verbs as
# tentative; the rest neutral.
_STRONG = {
    "show": ("shows", "showed", "shown"),
    "demonstrate": ("demonstrates", "demonstrated"),
    "prove": ("proves", "proved", "proven"),
    "establish": ("establishes", "established"),
    "confirm": ("confirms", "confirmed"),
    "reveal": ("reveals", "revealed"),
    "find": ("finds", "found"),
    "conclude": ("concludes", "concluded"),
    "argue": ("argues", "argued"),
    "contend": ("contends", "contended"),
    "maintain": ("maintains", "maintained"),
    "assert": ("asserts", "asserted"),
    "insist": ("insists", "insisted"),
    "declare": ("declares", "declared"),
    "affirm": ("affirms", "affirmed"),
    "claim": ("claims", "claimed"),
    "emphasize": ("emphasizes", "emphasized", "emphasises", "emphasised"),
    "stress": ("stresses", "stressed"),
}
_TENTATIVE = {
    "suggest": ("suggests", "suggested"),
    "imply": ("implies", "implied"),
    "propose": ("proposes", "proposed"),
    "speculate": ("speculates", "speculated"),
    "hypothesize": ("hypothesizes", "hypothesized", "hypothesises", "hypothesised"),
    "believe": ("believes", "believed"),
    "think": ("thinks", "thought"),
    "assume": ("assumes", "assumed"),
    "posit": ("posits", "posited"),
    "wonder": ("wonders", "wondered"),
    "doubt": ("doubts", "doubted"),
    "question": ("questions", "questioned"),
}
_NEUTRAL = {
    "note": ("notes", "noted"),
    "observe": ("observes", "observed"),
    "state": ("states", "stated"),
    "say": ("says", "said"),
    "write": ("writes", "wrote", "written"),
    "describe": ("describes", "described"),
    "report": ("reports", "reported"),
    "explain": ("explains", "explained"),
    "comment": ("comments", "commented"),
    "remark": ("remarks", "remarked"),
    "identify": ("identifies", "identified"),
    "define": ("defines", "defined"),
    "acknowledge": ("acknowledges", "acknowledged"),
    "admit": ("admits", "admitted"),
    "concede": ("concedes", "conceded"),
    "recognize": ("recognizes", "recognized", "recognises", "recognised"),
    "point": ("points",),  # "points out"
    "add": ("adds", "added"),
}
_FORM_TO_LEMMA = {
    form: lemma
    for group in (_STRONG, _TENTATIVE, _NEUTRAL)
    for lemma, forms in group.items()
    for form in forms
}

# Capitalised words that open sentences but are not sources.
_NOT_NAMES = {
    "the", "this", "that", "these", "those", "it", "he", "she", "they", "we", "i",
    "you", "there", "here", "who", "which", "what", "one", "some", "many", "most",
    "a", "an", "if", "when", "but", "and", "or", "so", "as", "yet", "also", "his",
    "her", "their", "our", "my", "its", "no", "not", "all", "each", "every",
    "such", "then", "thus", "now", "god", "christ", "jesus", "lord",
}  # fmt: skip
_NAME = r"[A-Z][a-z]+(?:[-'’][A-Z]?[a-z]+)?"
_NARRATIVE = re.compile(
    rf"\b(?:[Aa]ccording to|[Aa]s)\s+(?P<n1>{_NAME})\b"
    rf"|\b(?P<n2>{_NAME})(?:\s+(?:and|&)\s+{_NAME})?(?:\s+et al\.?)?"
    rf"(?:\s+\(\d{{4}}[a-z]?\))?(?:,?\s+(?:also|further|rightly|similarly|famously))?"
    rf"\s+(?P<verb>[a-z]+)\b"
)
_PAREN = re.compile(r"\(([^()]{1,120})\)")
_MONTHS = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d", re.I
)
_PAREN_SKIP = {"p", "pp", "see", "cf", "ibid", "e", "i", "ed", "eds", "vol", "ch"}
_MARKER = re.compile(r"\[\d{1,3}\]|[¹²³⁰⁴-⁹]+")


def _paren_author(inner: str) -> str | None:
    """The source a parenthetical citation names, or None if it is not one.

    A citation in parentheses names a source and a place in it: a capitalised
    name plus a number ("Smith 2001, 45", "Rom. viii. 26"), or a bare page
    ("p. 45", "45"). Dates and long asides are not citations.
    """
    if len(_words(inner)) > 12 or _MONTHS.search(inner):
        return None
    if re.fullmatch(r"\s*(?:pp?\.\s*)?\d+(?:[-\u2013]\d+)?\s*", inner):
        return ""  # page-only: a citation of the source already named
    if not re.search(r"\d|n\.d\.", inner):
        return None
    for w in re.findall(r"[A-Z][A-Za-z'’-]*", inner):
        if w.lower() not in _PAREN_SKIP:
            return w.lower()
    return None


def _citations(sentence: str) -> list[tuple[float, str, str | None, str | None]]:
    """Citations in one sentence: (relative position 0-1, kind, author, verb lemma).

    Kinds follow Swales (1990): integral/narrative ("Smith argues",
    "According to Smith") and non-integral (a parenthetical or a note marker).
    """
    n = max(len(sentence), 1)
    out = []
    for m in _NARRATIVE.finditer(sentence):
        if m.group("n1"):
            name, verb = m.group("n1"), None
            if name.lower() in _NOT_NAMES:
                continue
        else:
            name, form = m.group("n2"), m.group("verb")
            if name.lower() in _NOT_NAMES or form not in _FORM_TO_LEMMA:
                continue
            verb = _FORM_TO_LEMMA[form]
            if verb == "point" and not sentence[m.end() :].lstrip().startswith("out"):
                continue
        out.append((m.start() / n, "narrative", name.lower(), verb))
    for m in _PAREN.finditer(sentence):
        a = _paren_author(m.group(1))
        if a is not None:
            out.append((m.start() / n, "parenthetical", a or None, None))
    for m in _MARKER.finditer(sentence):
        out.append((m.start() / n, "marker", None, None))
    return out


def _all_citations(text: str) -> list[tuple[float, str, str | None, str | None]]:
    return [c for s in _body_sentences(text) for c in _citations(s)]


def _entropy(counts) -> float:
    p = np.asarray(list(counts), float)
    p = p[p > 0] / p.sum()
    return float(-(p * np.log2(p)).sum())


# ---------------------------------------------------------------- habits


def paraphrase_density(text: str) -> float | None:
    """Credited paraphrases per 100 words: sentences that credit a source
    (signal phrase or parenthetical citation, not just a note marker) and
    contain no double quotation marks, i.e. the source's idea in the writer's
    own words. Source: the paraphrase/quotation distinction of the MLA
    Handbook and Swales (1990) integral vs non-integral citation."""
    sents = _body_sentences(text)
    n_words = sum(len(_words(s)) for s in sents)
    if not n_words:
        return None
    hits = sum(
        1
        for s in sents
        if not re.search('["“”]', s) and any(k != "marker" for _, k, _, _ in _citations(s))
    )
    return 100.0 * hits / n_words


def signal_verb_entropy(text: str) -> float | None:
    """Shannon entropy (bits) of the reporting verbs that introduce sources
    ("Smith argues", "Lee found"): 0 when one verb is used throughout, higher
    when varied. Source: Shannon (1948) over Hyland's (2002) reporting verbs.
    None with fewer than two signal verbs."""
    verbs = [v for _, k, _, v in _all_citations(text) if v]
    if len(verbs) < 2:
        return None
    return _entropy(Counter(verbs).values())


def citation_position_pref(text: str) -> float | None:
    """Mean position of citations within their sentences, 0 = first character,
    1 = last: low when sources are named up front ("Smith says..."), high
    when cited at the end ("... (Smith 45)."). Source: Swales (1990) integral
    vs non-integral citation. Direction is my reading (higher = later)."""
    pos = [p for p, _, _, _ in _all_citations(text)]
    return float(np.mean(pos)) if pos else None


def citation_density_cv(text: str) -> float | None:
    """Coefficient of variation (std / mean) of citations per 100 words across
    body paragraphs: 0 when every paragraph cites at the same rate, high when
    citations bunch in a few. Standard CV of a per-unit rate. None with no
    citations or fewer than two paragraphs."""
    rates = []
    for p in _paragraphs(text):
        w = len(_words(p))
        if w:
            rates.append(100.0 * sum(len(_citations(s)) for s in _sentences(p)) / w)
    if len(rates) < 2 or sum(rates) == 0:
        return None
    return float(np.std(rates) / np.mean(rates))


def signal_verb_assertiveness(text: str) -> float | None:
    """Share of strong citing verbs among strong + tentative ones (neutral
    verbs such as "notes", "says" left out): 1 when sources are always
    introduced with "shows"/"proves"/"argues", 0 when always with
    "suggests"/"implies". Source: Hyland (2002) factive and positive vs
    tentative non-factive reporting verbs."""
    verbs = [v for _, k, _, v in _all_citations(text) if v]
    strong = sum(v in _STRONG for v in verbs)
    tentative = sum(v in _TENTATIVE for v in verbs)
    return strong / (strong + tentative) if strong + tentative else None


def source_loyalty_index(text: str) -> float | None:
    """Share of named citations that return to an author already cited:
    1 - distinct authors / named citations. 0 when every source is cited
    once, near 1 when the writer keeps going back to one or two. A
    repeat-rate reading (the complement of a type-token ratio over cited
    names). None with fewer than two named citations."""
    names = [a for _, _, a, _ in _all_citations(text) if a]
    if len(names) < 2:
        return None
    return 1.0 - len(set(names)) / len(names)


def block_quote_rate(text: str) -> float | None:
    """Share of body words inside block quotations: paragraphs set off by
    indentation (every line indented 4+ spaces or a tab) or by ``>``, or a
    paragraph of 40+ words wholly inside quotation marks. Source: APA 7
    (block quote = 40+ words) and MLA (set off, indented)."""
    pars = _raw_paragraphs(text)
    total = sum(len(_words(p)) for p in pars)
    if not total:
        return None
    block = 0
    for p in pars:
        lines = [ln for ln in p.split("\n") if ln.strip()]
        indented = all(re.match(r"(?: {4,}|\t|\s*>)", ln) for ln in lines)
        flat = " ".join(p.split())
        quoted = len(_words(flat)) >= 40 and flat[:1] in '"“' and flat.rstrip(".,;) ")[-1:] in '"”'
        if indented or quoted:
            block += len(_words(p))
    return block / total


_IBID = re.compile(r"\b(?:ibid|ibidem|op\.?\s*cit|loc\.?\s*cit)\b\.?", re.IGNORECASE)
_NOTE_LINE = re.compile(r"^\s*(?:\[\d{1,3}\]|\d{1,3}[.)]?|[¹²³⁰⁴-⁹]+)\s+\S")


def ibid_usage_rate(text: str) -> float | None:
    """Share of notes that use "Ibid." / "op. cit." / "loc. cit." instead of
    repeating the reference. Notes are lines of 60 words or fewer that start
    with a note number ("12.", "[12]", a superscript); every Ibid/op. cit.
    anywhere also counts as one note. Source: Chicago Manual of Style 14.34
    (17th ed.) on Ibid. None when the paper has no notes."""
    t = text.replace("\x1f", "")
    ibids = len(_IBID.findall(t))
    notes = sum(
        1
        for ln in t.split("\n")
        if _NOTE_LINE.match(ln) and len(_words(ln)) <= 60 and not _IBID.search(ln)
    )
    return ibids / (ibids + notes) if ibids + notes else None


# Hedges: Hyland (2005, Metadiscourse, appendix) list, the common single-word items.
_HEDGES = {
    "perhaps", "might", "may", "seems", "seem", "seemed", "somewhat", "possibly",
    "possible", "probably", "probable", "likely", "unlikely", "apparently",
    "appear", "appears", "appeared", "could", "suggest", "suggests", "presumably",
    "arguably", "relatively", "fairly", "rather", "quite", "almost", "about",
    "approximately", "roughly", "generally", "usually", "often", "sometimes",
    "maybe", "tend", "tends", "largely", "mostly", "partly", "somehow", "guess",
    "suppose", "supposed", "assume", "doubt", "unclear", "estimate",
}  # fmt: skip


def filler_hedge_cluster_rate(text: str) -> float | None:
    """Share of hedge words that share their sentence with another hedge:
    0 when hedges are spread out one per sentence, high when they come in
    bunches ("it might perhaps seem..."). Hedge list from Hyland (2005);
    "may" counted lower-case only (not the month). None with fewer than two
    hedges. "Cluster" read as same-sentence co-occurrence, my reading."""
    counts = [
        sum(1 for w in _words(s) if w.lower() in _HEDGES and w != "May")
        for s in _body_sentences(text)
    ]
    total = sum(counts)
    if total < 2:
        return None
    return sum(c for c in counts if c >= 2) / total


# Function words: scikit-learn's ENGLISH_STOP_WORDS (Glasgow IR stop list).
try:
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS as _STOP
except ImportError:  # pragma: no cover
    _STOP = frozenset()


def _content_tokens(text: str) -> list[str]:
    toks = [w.lower().replace("’", "'") for p in _paragraphs(text) for w in _words(p)]
    return [w for w in toks if w not in _STOP and len(w) > 2]


def repetition_gap_entropy(text: str) -> float | None:
    """Shannon entropy (bits) of the gaps between repeats of the same content
    word, gaps measured in content words and binned by powers of two: low when
    repeats come at a steady spacing, high when some are bunched and others
    far apart. Source: Shannon (1948) over recurrence intervals (Ortuno et
    al. 2002 word-spacing statistics). None with fewer than 10 repeats."""
    last: dict[str, int] = {}
    gaps = []
    for i, w in enumerate(_content_tokens(text)):
        if w in last:
            gaps.append(i - last[w])
        last[w] = i
    if len(gaps) < 10:
        return None
    return _entropy(Counter(int(math.log2(g)) for g in gaps).values())


def burstiness(text: str) -> float | None:
    """Burstiness of sentence lengths in words, B = (sd - mean) / (sd + mean)
    (Goh and Barabasi 2008): -1 when every sentence is the same length,
    rising as short and long sentences are mixed. Monotone in the coefficient
    of variation. None with fewer than three sentences."""
    lens = [len(_words(s)) for s in _body_sentences(text)]
    if len(lens) < 3:
        return None
    m, sd = float(np.mean(lens)), float(np.std(lens))
    return (sd - m) / (sd + m) if sd + m else None


# Everyday English: function words above plus a hand list of very common
# content words, an approximation of Fry's (1980) Instant Words / West's (1953)
# General Service List first band, written from memory, NOT the published list.
_EVERYDAY = set(_STOP) | set(
    """
    say said says make made makes go went gone goes see saw seen look looked use
    used find found give gave given tell told work worked call called try tried
    ask asked need needed feel felt become became leave left put mean meant keep
    kept let begin began seem help show showed hear heard play run ran move live
    lived believe bring brought happen write wrote sit stand stood lose lost pay
    paid meet met include continue set learn change lead led understand watch
    follow stop create speak spoke read allow add spend grow open walk win offer
    remember love consider appear buy wait serve die send expect build stay fall
    cut reach kill remain suggest raise pass sell require report decide pull
    know knew known think thought take took taken come came want wanted get got
    like time year years people way day days man men woman women child children
    world life hand part place case week company system program question
    government number night point home water room mother father area money story
    fact month lot right study book books eye eyes job word words business issue
    side kind head house service friend power hour game line end member law car
    city community name president team minute idea kid body information back
    parent face others level office door health person art war history party
    result morning reason research girl guy moment air teacher force education
    foot feet boy age policy music market sense nation plan college interest death
    experience effect class control care field development role effort rate heart
    drug show leader light voice wife police mind price report decision son view
    relationship town road arm difference thing things land country state school
    family group problem church god lord heaven truth faith good new first last
    long great little own old big high different small large next early young
    important few public bad same able best better sure free true whole real full
    special clear hard human local late major possible black white red certain
    best low strong dark short open simple easy poor rich great just still even
    also well now never always often really ever away today far later yet ago
    soon less more most much many very already almost enough together quite
    """.split()
)


def perplexity_proxy(text: str) -> float | None:
    """Share of word tokens (letters only, lower-cased) that are NOT everyday
    English: not a function word and not in a short list of very common
    content words. Higher = rarer word choices. A frequency-band reading of
    lexical rarity (Laufer and Nation 1995, Lexical Frequency Profile); the
    everyday list is an approximation written from memory, since no
    frequency list is available offline. None with no words."""
    toks = [w.lower().replace("’", "'") for p in _paragraphs(text) for w in _words(p)]
    if not toks:
        return None
    return sum(1 for w in toks if w not in _EVERYDAY) / len(toks)


def transition_predictability(text: str) -> float | None:
    """Mean Jaccard overlap of the content-word sets of neighbouring
    paragraphs: 0 when each paragraph starts a fresh vocabulary, higher when
    words carry over. Lexical cohesion across paragraph boundaries (Halliday
    and Hasan 1976, reiteration; adjacent-segment overlap as in Foltz,
    Kintsch and Landauer 1998). None with fewer than two paragraphs."""
    sets = [
        {w.lower() for w in _words(p) if w.lower() not in _STOP and len(w) > 2}
        for p in _paragraphs(text)
    ]
    sets = [s for s in sets if s]
    if len(sets) < 2:
        return None
    return float(np.mean([len(a & b) / len(a | b) for a, b in zip(sets, sets[1:], strict=False)]))


def vocabulary_introduction_rate(text: str) -> float | None:
    """Mean position (0 = start, 1 = end) at which each distinct word first
    appears: low when the vocabulary is mostly in place early, higher when new
    words keep arriving to the end. First-occurrence profile in the sense of
    Youmans (1991) vocabulary-management profile. None under 50 words."""
    toks = [w.lower().replace("’", "'") for p in _paragraphs(text) for w in _words(p)]
    if len(toks) < 50:
        return None
    first: dict[str, int] = {}
    for i, w in enumerate(toks):
        first.setdefault(w, i)
    return float(np.mean(list(first.values())) / (len(toks) - 1))


REFERENCES = {
    "paraphrase_density": {"fn": paraphrase_density, "same_units": False},
    "signal_verb_entropy": {"fn": signal_verb_entropy, "same_units": False},
    "citation_position_pref": {"fn": citation_position_pref, "same_units": False},
    "citation_density_cv": {"fn": citation_density_cv, "same_units": False},
    "signal_verb_assertiveness": {"fn": signal_verb_assertiveness, "same_units": False},
    "source_loyalty_index": {"fn": source_loyalty_index, "same_units": False},
    "block_quote_rate": {"fn": block_quote_rate, "same_units": False},
    "ibid_usage_rate": {"fn": ibid_usage_rate, "same_units": False},
    "filler_hedge_cluster_rate": {"fn": filler_hedge_cluster_rate, "same_units": False},
    "repetition_gap_entropy": {"fn": repetition_gap_entropy, "same_units": False},
    "burstiness": {"fn": burstiness, "same_units": False},
    "perplexity_proxy": {"fn": perplexity_proxy, "same_units": False},
    "transition_predictability": {"fn": transition_predictability, "same_units": False},
    "vocabulary_introduction_rate": {"fn": vocabulary_introduction_rate, "same_units": False},
}


# ── Length-robust form (added 2026-12-07 by the coordinating session) ───────
# The binned-gap entropy above rises with paper length (rho 0.74 with word
# count on the dev papers). Replaced, as the fixing brief allowed, by the
# published normalised-gap form: each gap divided by that word's mean spacing,
# the habit read as the spread of those gaps (Altmann, Pierrehumbert & Motter
# 2009; Ortuno et al. 2002): about 1 at random, above 1 bunched, below 1 even.


def repetition_gap_spread(text: str) -> float | None:
    """Coefficient of variation of normalised gaps between repeats of the same
    content word; None with fewer than 5 repeated words."""
    toks = [w.lower().replace("’", "'") for p in _paragraphs(text) for w in _words(p)]
    where: dict[str, list[int]] = {}
    for i, w in enumerate(toks):
        if w not in _STOP and len(w) > 2:
            where.setdefault(w, []).append(i)
    gaps: list[float] = []
    repeated = 0
    for pos in where.values():
        if len(pos) >= 2:
            repeated += 1
            mean_spacing = len(toks) / len(pos)
            gaps.extend((b - a) / mean_spacing for a, b in zip(pos, pos[1:], strict=False))
    if repeated < 5:
        return None
    arr = np.asarray(gaps, float)
    return float(arr.std() / arr.mean())


REFERENCES["repetition_gap_entropy"] = {"fn": repetition_gap_spread, "same_units": False}


def _vocabulary_earliness(text: str) -> float | None:
    """Direction fixed 2026-12-07: the habit's plain name is "how early new
    words appear", so higher must mean earlier. The function above returns the
    mean first-appearance position (higher = later); this is 1 minus it."""
    v = vocabulary_introduction_rate(text)
    return None if v is None else 1.0 - v


REFERENCES["vocabulary_introduction_rate"] = {"fn": _vocabulary_earliness, "same_units": False}
