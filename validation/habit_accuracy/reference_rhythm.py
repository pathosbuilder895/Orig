"""Reference implementations for the "rhythm, sound, endings" habits.

Written from the settled definitions (2026-12-24) alone, without reading the
engine's code. Each entry: ``code: {"fn": text -> float | None,
"same_units": bool}``. ``None`` means "no reading": the paper is below the
habit's floor.

Shared choices (documented, the same for every habit here):

* Cleaning: control characters are dropped, accents and curly quotes made
  plain; everything from a line that is only "References", "Bibliography",
  "Works Cited", "Notes" or "Endnotes" to the end is cut when it falls past
  40% of the paper. Brackets of at most 8 words that hold a digit
  ("(Smith 2010)", "(John 3:16)", "[12]") and note numbers stuck to
  punctuation are cut, so a citation is never a sentence ending.
* Paragraphs: blocks separated by a blank line, their lines joined. When only
  one block of prose is left, it is hard-wrapped if most of its lines stop
  without end punctuation and are at most 120 characters wide: its lines are
  joined, and a new paragraph starts after a clearly short line that ends a
  sentence, or at an indented line. Otherwise every line is a paragraph.
* Headings (markdown "#", or at most 12 words without closing punctuation, or
  a short title-case question) are left out. So are block quotations: blocks
  marked ">" or indented as a whole in a paper most of whose blocks are not.
* Sentences end at . ! ? or an ellipsis followed by a capital or a digit, but
  not after titles, initials and common short forms, and always at the end of
  a paragraph.
* Sounds: ``original/data/pronunciations_v1.txt.gz`` (a data file), first
  listed pronunciation. It holds one digit per syllable: 1 is main stress and 2
  is a long vowel or diphthong, added together. It does not tell secondary
  stress from none, so secondary stress counts as UNSTRESSED here. Numbers are
  read aloud (1945 = nineteen forty-five). A word that is missing is
  read from its stem when it only carries an ending, else from its spelling.
* In running text a one-syllable word is stressed when it is a content word
  (numbers and interjections included), a particle, "so" or "not" (so also
  "don't"), and unstressed when it is a grammar word. Longer words always
  follow the dictionary, grammar words too ("into").
"""

from __future__ import annotations

import gzip
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

_NLP = None


def _nlp():
    global _NLP
    if _NLP is None:
        import spacy

        _NLP = spacy.load("en_core_web_sm")
        _NLP.max_length = 3_000_000
    return _NLP


# --------------------------------------------------------------------------
# Cleaning, paragraphs, sentences
# --------------------------------------------------------------------------

_BIB = re.compile(
    r"^\s*#*\s*(references|bibliography|works cited|notes|endnotes)\s*:?\s*$",
    re.I | re.M,
)
_PLAIN = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u00a0": " ",
        "\u2007": " ",
    }
)
_DASHES = r"\-" "\u2013\u2014\u2015"
_CLOSED = re.compile(r"[.!?:;,\"')\]" + _DASHES + r"]\s*$")
_ENDED = re.compile(r"[.!?][\"')\]]*\s*$")


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(_PLAIN)
    text = re.sub(r"[\x00-\x08\x0b-\x1f_]", "", text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\.(?: \.){2,}", "...", text)
    text = re.sub(r"(?<=\S) - (?=\S)", " -- ", text)
    text = re.sub(r"[ \t]*(--+|[\u2014\u2015])[ \t]*", r" \1 ", text)
    m = _BIB.search(text)
    if m and m.start() > len(text) * 0.4:
        text = text[: m.start()]
    text = re.sub(r"(?<=[a-z][.,;:!?\"])\d{1,3}(?=\s|$)", "", text)

    def bracket(b):
        return b.group() if len(b.group().split()) > 8 else ""

    return re.sub(r"\s*(?:\([^()]*\d[^()]*\)|\[[^\[\]]*\d[^\[\]]*\])", bracket, text)


def _is_heading(line: str) -> bool:
    s = line.strip()
    words = s.split()
    if s.startswith("#"):
        return True
    if len(words) > 12:
        return False
    if not _CLOSED.search(s):
        return True
    long_ = [w for w in words if len(w.strip("?\"'")) > 3]
    return s.endswith("?") and len(long_) >= 2 and all(w.lstrip("\"'")[0].isupper() for w in long_)


def _join(lines: list[str]) -> str:
    out = ""
    for line in lines:
        s = " ".join(line.split())
        broken = re.search(r"([A-Za-z]+)-$", out)
        head = re.match(r"[a-z]+", s)
        if broken and head and (broken.group(1) + head.group()).lower() in _sounds():
            out = out[:-1] + s
        else:
            out = f"{out} {s}" if out else s
    return out


def _indented(line: str) -> bool:
    return line.startswith(("\t", "    "))


def _split_lines(lines: list[str]) -> list[list[str]]:
    """Paragraphs of one block that has no blank lines."""
    if len(lines) < 2:
        return [lines]
    width = float(np.percentile([len(x) for x in lines], 90))
    unended = sum(not _ENDED.search(x) for x in lines[:-1]) / (len(lines) - 1)
    if width > 120 or unended <= 0.5:
        return [[x] for x in lines]
    out: list[list[str]] = []
    for line in lines:
        prev = out[-1][-1] if out else ""
        upper = line.lstrip(" \t\"'")[:1].isupper()
        new = (
            not out
            or (_ENDED.search(prev) and len(prev) < 0.8 * width)
            or (_indented(line) and not _indented(prev))
            or (len(out[-1]) == 1 and _is_heading(prev) and len(prev) < 0.6 * width and upper)
        )
        if new:
            out.append([line])
        else:
            out[-1].append(line)
    return out


def _paragraphs(clean: str) -> list[str]:
    raw = [[x.rstrip() for x in b.split("\n") if x.strip()] for b in re.split(r"\n[ \t]*\n", clean)]
    raw = [b for b in raw if b]
    inset = [all(_indented(x) for x in b) for b in raw]
    if sum(inset) * 2 < len(raw):
        raw = [b for b, i in zip(raw, inset, strict=True) if not i]
    raw = [b for b in raw if not all(x.lstrip().startswith(">") for x in b)]
    body = []
    for b in raw:
        # Heading lines sitting directly on top of a paragraph.
        widest = max(len(x) for x in b)
        while (
            len(b) > 1
            and _is_heading(b[0])
            and len(b[0]) < 0.6 * widest
            and b[1].lstrip(" \t\"'")[:1].isupper()
        ):
            b = b[1:]
        if len(b) > 1 or not _is_heading(b[0]):
            body.append(b)
    if len(body) == 1:
        body = [b for b in _split_lines(body[0]) if len(b) > 1 or not _is_heading(b[0])]
    return [_join(b) for b in body]


#: Never the end of a sentence.
_SHORT = set(
    "mr mrs ms messrs dr prof rev fr st ste col gen sgt capt lt maj hon gov sen rep pres "
    "cf vs viz v vv p pp vol vols ch chs ed eds trans fig e.g i.e ca approx".split()
)
#: The end of a sentence unless a number follows.
_SHORT_NUM = set(
    "no nos gen ex exod lev num deut josh judg sam kgs chr neh ps pss prov eccl isa jer lam ezek "
    "dan hos mic hab zech mal matt mk lk jn rom cor gal eph phil thess tim tit heb jas pet rev "
    "jan feb mar apr jun jul aug sept sep oct nov dec sec art".split()
)
#: The end of a sentence only when a usual first word follows.
_SHORT_MAYBE = {"jr", "sr", "inc", "ltd", "co", "bros"}
_STARTERS = set(
    "The He She It They We I This That These Those There In On At But And So A An His Her Its "
    "Their Our My When If As For What Who Why How Yet Still However".split()
)
_STOP = re.compile(r"[.!?]+[\"')\]]*(?=\s+[\"'(\[]*[A-Z0-9])")


def _split_sentences(par: str) -> list[str]:
    out, start = [], 0
    for m in _STOP.finditer(par):
        if m.group()[0] == "." and m.group().count(".") == 1:
            before = par[start : m.start()].split()
            word = before[-1].lstrip("\"'([") if before else ""
            after = par[m.end() :].split()[0].lstrip("\"'([")
            low = word.lower()
            if low in _SHORT or (low in _SHORT_NUM and after[0].isdigit()):
                continue
            if len(word) == 1 and word.isalpha():
                pronoun = word == "I" and len(before) > 1 and before[-2][0].islower()
                if not pronoun and after not in _STARTERS:
                    continue
            elif ("." in word or low in _SHORT_MAYBE) and after not in _STARTERS:
                continue
        out.append(par[start : m.end()].strip())
        start = m.end()
    out.append(par[start:].strip())
    return [s for s in out if re.search(r"[A-Za-z]", s)]


@lru_cache(maxsize=8)
def _paper(text: str) -> tuple[tuple[str, ...], ...]:
    """The paper as paragraphs of sentences."""
    pars = (tuple(_split_sentences(p)) for p in _paragraphs(_clean(text)))
    return tuple(p for p in pars if p)


@lru_cache(maxsize=8)
def _sentences(text: str):
    """(paragraph index, parsed sentence) in order."""
    flat = [(i, s) for i, p in enumerate(_paper(text)) for s in p]
    docs = _nlp().pipe([s for _, s in flat])
    return [(i, d) for (i, _), d in zip(flat, docs, strict=True)]


# --------------------------------------------------------------------------
# Syllables and stress
# --------------------------------------------------------------------------

_DATA = Path(__file__).resolve().parents[2] / "original/data/pronunciations_v1.txt.gz"


@lru_cache(maxsize=1)
def _sounds() -> dict[str, str]:
    out = {}
    with gzip.open(_DATA, "rt", encoding="utf-8") as f:
        for line in f:
            if not line.startswith(";;;") and line.strip():
                word, said = line.split()[:2]
                out[word] = said.split(",")[0]
    return out


_READ_AS = {"mr": "mister", "mrs": "misses", "dr": "doctor", "st": "saint", "vs": "versus"}
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _number_words(n: int) -> list[str]:
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        return [_TENS[n // 10]] + ([_ONES[n % 10]] if n % 10 else [])
    if 1100 <= n < 2000 and n % 1000:
        low = n % 100
        tail = ["hundred"] if not low else (["oh"] if low < 10 else []) + _number_words(low)
        return _number_words(n // 100) + tail
    for size, name in ((1_000_000, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = _number_words(n % size) if n % size else []
            return _number_words(n // size) + [name] + rest
    return []


_VOWELS = re.compile(r"[aeiouy]+")
# (endings, stressed syllable counted back from the end: 1 = last)
_SUFFIX_STRESS = [
    (("ee", "eer", "ese", "ique", "ette", "oon", "esque"), 1),
    (("tion", "sion", "cian", "ic", "ial", "ious", "eous", "ian", "ient"), 2),
    (("ity", "ical", "ify", "graphy", "logy", "ety", "ative"), 3),
]
_LONG_TEAMS = re.compile(r"ai|ay|ee|ea|ei|ey|ie|igh|oa|oe|ow|oo|ue|ew|ui|oi|oy|ou|au|aw")


def _spelled(w: str) -> str:
    """Sounds guessed from spelling: vowel groups are syllables, a silent -e
    is not; stress from the ending, else the first of two syllables or the
    last but two; long vowels are vowel teams, magic e and a final o or y."""
    groups = [m.span() for m in _VOWELS.finditer(w)]
    magic = False
    if len(groups) > 1 and re.search(r"[^aeiouyl]e$|[aeiouy]le$", w):
        groups.pop()
        magic = bool(re.search(r"[^aeiouy][aeiou][^aeiouy]e$", w))
    if not groups:
        return "1"
    n = len(groups)
    back = next((k for ends, k in _SUFFIX_STRESS if w.endswith(ends)), 2 if n == 2 else 3)
    out = []
    for i, (a, b) in enumerate(groups):
        last = i == n - 1
        long_ = _LONG_TEAMS.search(w[a:b]) or (last and (magic or w[a:] in ("o", "y")))
        out.append(str((i == max(n - back, 0)) + 2 * bool(long_)))
    return "".join(out)


@lru_cache(maxsize=100_000)
def _said(word: str) -> str:
    """One digit per syllable: 1 = main stress, 2 = long vowel, added."""
    w = word.lower().strip("'")
    known = _sounds()
    w = _READ_AS.get(w, w)
    if w in known:
        return known[w]
    if w.endswith("'s"):
        w = w[:-2]
        extra = "0" if re.search(r"(s|z|x|ch|sh|ce|ge|se|ze)$", w) else ""
        return _said(w) + extra
    if word.isupper() and 2 <= len(word) <= 5 and "'" not in word:
        # Spelled out letter by letter, the last letter stressed ("USA").
        return "".join(str(int(known.get(c, "3")[-1]) & 2) for c in w[:-1]) + known.get(w[-1], "3")
    for ending, extra in (("ness", "0"), ("less", "0"), ("ing", "0"), ("ly", "2"), ("ed", "")):
        if w.endswith(ending) and len(w) > len(ending) + 2:
            stem = w[: -len(ending)]
            for s in (stem, stem + "e", stem[:-1] if stem[-1] == stem[-2] else stem):
                if s in known:
                    said_t = ending == "ed" and s.rstrip("e")[-1] in "td"
                    return known[s] + ("0" if said_t else extra)
    if w.endswith("ies") and w[:-3] + "y" in known:
        return known[w[:-3] + "y"]
    if w.endswith("s"):
        if w[:-1] in known:
            return known[w[:-1]] + ("0" if re.search(r"(s|z|x|ch|sh|c|g)es$", w) else "")
        if w.endswith("es") and w[:-2] in known:
            return known[w[:-2]] + ("0" if re.search(r"(s|z|x|ch|sh)es$", w) else "")
    return _spelled(re.sub(r"[^a-z]", "", w))


_ALWAYS_GRAMMAR = set("a an the of to and or nor but as than that if such whether".split())
_HELPERS = set(
    "am is are was were be been being have has had having do does did done doing "
    "can could will would shall should may might must ought".split()
)


def _is_grammar(tok, word: str) -> bool:
    """Grammar word (article, pronoun, preposition, conjunction, form of
    be/have/do, modal)? Particles, "so" and "not" are not."""
    low = word.lower()
    if low in {"so", "not", "cannot"} or low.endswith("n't"):
        return False
    if tok.tag_ == "RP" or tok.dep_ == "prt":
        return False
    if low in _ALWAYS_GRAMMAR:
        return True
    if tok.pos_ in {"NOUN", "PROPN"}:
        return False
    if low in _HELPERS or tok.lower_ in _HELPERS and "'" in low:
        return True
    if tok.tag_ in {"WRB", "WP", "WP$", "WDT", "EX", "PDT"}:
        return True
    return tok.pos_ in {"ADP", "DET", "PRON", "CCONJ", "SCONJ", "AUX", "PART"}


_WORD = re.compile(r"\d+(?:,\d{3})+|\d+|[A-Za-z]+(?:'[A-Za-z]+)*")


def _spoken(doc) -> list[tuple[str, bool]]:
    """(sounds, is a grammar word) for each word of a sentence."""
    out = []
    for m in _WORD.finditer(doc.text):
        if m.group()[0].isdigit():
            n = int(m.group().replace(",", ""))
            if n < 1_000_000_000:
                out.extend((_said(w), False) for w in _number_words(n))
            continue
        if re.match(r"\d", doc.text[m.start() - 1 : m.start()]):
            continue  # the "th" of "19th"
        tok = next(t for t in doc if t.idx + len(t) > m.start())
        said, grammar = _said(m.group()), _is_grammar(tok, m.group())
        if len(said) == 1:
            said = str((int(said) & 2) + (not grammar))
        out.append((said, grammar))
    return out


def _beats(doc) -> list[int]:
    """1 for each stressed syllable of a sentence, 0 for each unstressed."""
    return [int(d) & 1 for said, _ in _spoken(doc) for d in said]


def _entropy(counts: Counter) -> float:
    total = sum(counts.values())
    return -sum(c / total * math.log2(c / total) for c in counts.values() if c)


def _cv(values) -> float | None:
    """Standard deviation (population) over mean."""
    a = np.asarray(values, float)
    if len(a) < 2 or a.mean() == 0:
        return None
    return float(a.std() / a.mean())


# --------------------------------------------------------------------------
# Sound
# --------------------------------------------------------------------------


def stress_entropy_unigram(text: str) -> float | None:
    """Entropy, in bits, of stressed against unstressed syllables over the
    paper (1.0 = half and half). Chosen floor: 20 syllables."""
    c = Counter(b for _, d in _sentences(text) for b in _beats(d))
    return _entropy(c) if sum(c.values()) >= 20 else None


def stress_entropy_bigram(text: str) -> float | None:
    """Entropy, in bits, of the next syllable's stress given the present one:
    H(next | present), 0 to 1. Pairs are taken inside a sentence, never across
    a sentence end. Chosen floor: 20 pairs."""
    pairs: Counter = Counter()
    for _, d in _sentences(text):
        b = _beats(d)
        pairs.update(zip(b, b[1:], strict=False))
    n = sum(pairs.values())
    if n < 20:
        return None
    return sum(
        (pairs[a, 0] + pairs[a, 1]) / n * _entropy(Counter({0: pairs[a, 0], 1: pairs[a, 1]}))
        for a in (0, 1)
        if pairs[a, 0] + pairs[a, 1]
    )


def vowel_sonority_ratio(text: str) -> float | None:
    """Of all vowel sounds, the share that are IY EY AY OW UW AW OY, in the
    first listed pronunciation of each word ("the" and "a" are therefore
    short). Chosen floor: 50 vowel sounds."""
    v = [int(x) & 2 for _, d in _sentences(text) for said, _ in _spoken(d) for x in said]
    return sum(x > 0 for x in v) / len(v) if len(v) >= 50 else None


def breath_group_variance(text: str) -> float | None:
    """Standard deviation (population) over mean of syllables per sentence.
    Chosen floor: 3 sentences."""
    n = [len(_beats(d)) for _, d in _sentences(text)]
    n = [x for x in n if x]
    return _cv(n) if len(n) >= 3 else None


def metric_flatness_score(text: str) -> float | None:
    """1 minus the unevenness between paragraphs of the share of stressed
    syllables, where unevenness = standard deviation (population) over mean
    of the paragraphs' shares, each paragraph counting once; not below 0.
    Chosen floors: a paragraph counts from 20 syllables on (a one-line reply
    has no stable share), and 3 such paragraphs."""
    per: dict[int, list[int]] = {}
    for i, d in _sentences(text):
        per.setdefault(i, []).extend(_beats(d))
    shares = [sum(b) / len(b) for b in per.values() if len(b) >= 20]
    cv = _cv(shares) if len(shares) >= 3 else None
    return None if cv is None else max(0.0, 1.0 - cv)


_PAUSE = re.compile(r"[,;:\u2014\u2013.!?]|\s-{1,2}\s|--")


def breath_group_regularity(text: str) -> float | None:
    """Even spacing between pauses: how alike the stretches of words between
    pause marks (comma, semicolon, colon, dash, sentence end) are.

    Value = 1 / (1 + coefficient of variation of words per stretch); 1 is
    perfectly even. Breath group as the stretch between punctuated pauses
    (Chafe 1994 intonation units, approximated by punctuation).
    """
    clean = " ".join(" ".join(p) for p in _paper(text))
    lens = [len(re.findall(r"[A-Za-z']+", seg)) for seg in _PAUSE.split(clean)]
    lens = [n for n in lens if n > 0]
    if len(lens) < 5:
        return None
    cv = _cv(lens)
    return None if cv is None else 1.0 / (1.0 + cv)


# --------------------------------------------------------------------------
# Endings
# --------------------------------------------------------------------------


def clausula_shape_preference(text: str) -> float | None:
    """Stressed syllables among each sentence's last four, as a share, over
    the sentences with at least four syllables. Floor: 8 such sentences."""
    ends = [b[-4:] for b in (_beats(d) for _, d in _sentences(text)) if len(b) >= 4]
    return sum(map(sum, ends)) / (4 * len(ends)) if len(ends) >= 8 else None


def clausulae_consistency(text: str) -> float | None:
    """Share of sentences whose last syllable is stressed. Floor: 8 sentences."""
    last = [b[-1] for b in (_beats(d) for _, d in _sentences(text)) if b]
    return sum(last) / len(last) if len(last) >= 8 else None


def clausula_type_consistency(text: str) -> float | None:
    """1 - entropy / 2 bits over the type of each sentence's last word: a
    grammar word of any length ("himself", "into"), or stressed on its last
    syllable, on the next to last, or earlier. Particles, "so" and "not" are
    not grammar words, as for stress. Floor: 8 sentences."""
    kinds: Counter = Counter()
    for _, d in _sentences(text):
        spoken = _spoken(d)
        if not spoken:
            continue
        said, grammar = spoken[-1]
        stressed = [i for i, x in enumerate(said) if int(x) & 1]
        back = len(said) - stressed[-1] if stressed else 1
        kinds["grammar" if grammar else min(back, 3)] += 1
    return 1 - _entropy(kinds) / 2 if sum(kinds.values()) >= 8 else None


def arc_resolution_score(text: str) -> float | None:
    """r = mean words per sentence in the last quarter of the sentences over
    the mean in the rest; value = 1 - r/2, clipped to 0..1. The quarter is n/4
    to the nearest whole number, halves up. A word is a run without spaces or
    dashes that holds a letter or digit; a hyphenated word is one word.
    Floor: 12 sentences."""
    lens = [
        sum(bool(re.search(r"[A-Za-z0-9]", w)) for w in re.split(r"\s+|--+|[\u2013-\u2015]", s))
        for p in _paper(text)
        for s in p
    ]
    if len(lens) < 12:
        return None
    k = int(len(lens) / 4 + 0.5)
    r = float(np.mean(lens[-k:]) / np.mean(lens[:-k]))
    return min(1.0, max(0.0, 1 - r / 2))


_TRAILS = re.compile(r"(\?[!?.]*|\.\.\.+|[" + _DASHES + r"])[\"')\]]*$")


def _opens_with_contrast(doc) -> bool:
    toks = [t for t in doc if t.is_alpha or t.text == ","]
    if len(toks) < 2:
        return False
    first, nxt = toks[0].lower_, toks[1]
    if first == "but":
        return nxt.lower_ != "for"
    if first == "yet":
        return nxt.lower_ not in {"another", "again", "more", "to"}
    if first == "however":
        return nxt.text == "," or nxt.pos_ not in {"ADJ", "ADV"}
    if first == "still":
        return nxt.text == "," or nxt.pos_ in {"PRON", "DET", "PROPN"}
    return False


def catastrophe_index(text: str) -> float | None:
    """Of the paragraphs with 2 or more sentences, the share ending open: the
    last sentence is a question, trails off (three dots or a dash), or opens
    with a contrast word. The list is closed: But, However, Yet, Still. Not
    contrast: "But for his help", "Yet another", "However hard he tried",
    "Still waters". Floor: 3 such paragraphs."""
    last: dict[int, list] = {}
    for i, d in _sentences(text):
        last.setdefault(i, []).append(d)
    ends = [s[-1] for s in last.values() if len(s) >= 2]
    if len(ends) < 3:
        return None
    return sum(bool(_TRAILS.search(d.text)) or _opens_with_contrast(d) for d in ends) / len(ends)


# --------------------------------------------------------------------------
# Missing articles
# --------------------------------------------------------------------------

_ROLES = set(
    "teacher student professor lawyer judge soldier farmer worker author writer reader "
    "speaker citizen customer friend neighbor neighbour stranger".split()
)
#: Nouns that are countable in nearly every use, so a bare singular is wrong
#: outside a fixed phrase.
_COUNT = _ROLES | set(
    "boy girl baby book novel poem essay paragraph newspaper magazine "
    "picture photograph painting movie idea problem solution machine computer telephone "
    "car truck bicycle boat airplane store shop restaurant library museum hotel garden kitchen "
    "window door roof wall chair desk lamp bottle box bag basket cup plate knife spoon shirt "
    "coat hat shoe key clock tree flower river mountain hill island village forest road street "
    "bridge dog cat bird cow horse animal city project mistake goal meeting result group "
    "job letter".split()
)
_FIXED = {("in", "store"), ("on", "horse")}
_BARE_PREPS = {"by", "per", "without", "via"}
_KINDS = set("kind sort type form species style brand".split())
_OFFICE = set("office title role position post rank name job profession duty work".split())
_DET_TAGS = {"DT", "PDT", "PRP$", "WDT", "WP$", "WP", "CD", "POS"}
_DET_WORDS = set(
    "such many little next last more less part half no any every each either neither another "
    "enough what which whose".split()
)


def _has_determiner(t) -> bool:
    doc, j = t.doc, t.i - 1
    while j >= 0:
        u = doc[j]
        if u.tag_ in _DET_TAGS or u.lower_ in _DET_WORDS:
            return True
        joins = u.text in {",", "-", "and"} and j > 0 and doc[j - 1].pos_ in {"ADJ", "ADV"}
        if not (u.pos_ in {"ADJ", "ADV", "NOUN", "PROPN"} or u.tag_ in {"VBN", "VBG"} or joins):
            break
        j -= 1
    return any(c.tag_ in _DET_TAGS or c.lower_ in _DET_WORDS for c in t.children if c.i < t.i)


def _fine_bare(t) -> bool:
    """A use in which correct English leaves the article out, or one where
    the parse gives no safe reading."""
    doc, i, lem = t.doc, t.i, t.lemma_.lower()
    nxt = doc[i + 1] if i + 1 < len(doc) else None
    prev = doc[i - 1] if i else None
    if t.dep_ not in {"nsubj", "nsubjpass", "dobj", "pobj", "attr"}:
        return True
    if t.is_upper or (t.is_title and i > 0):
        return True
    if nxt is not None and (
        nxt.pos_ in {"NOUN", "PROPN", "NUM"}
        or nxt.text in {'"', "'", "-"}
        or nxt.lower_ == "enough"
    ):
        return True
    if prev is not None and prev.text in {'"', "'", "-"}:
        return True
    # A name: "Philpot street"
    if prev is not None and prev.pos_ == "PROPN":
        return True
    # Calling someone: "Reader, I married him.", "you are right, old friend."
    j = i - 1
    while j >= 0 and doc[j].pos_ == "ADJ":
        j -= 1
    closes = nxt is None or nxt.is_punct
    if closes and (j < 0 or doc[j].is_punct):
        return True
    # "teacher and student", "friend or foe"
    if any(c.dep_ in {"conj", "cc", "preconj"} for c in t.children):
        return True
    # "hat in hand"
    if doc[i + 1 : i + 3].text.lower() in {"in hand", "in mouth", "in tow"}:
        return True
    # "door to door", "city after city"
    if any(u.lemma_.lower() == lem for u in doc[max(0, i - 2) : i + 3] if u.i != i):
        return True
    head = t.head
    if t.dep_ == "attr" and head.lemma_ == "turn":
        return True
    if t.dep_ == "pobj":
        prep = head.lower_
        if prep in _BARE_PREPS or (prep, lem) in _FIXED:
            return True
        if prep == "as" and lem in _ROLES:
            return True
        over = head.head.lemma_.lower()
        if prep == "of" and (over in _KINDS or (over in _OFFICE and lem in _ROLES)):
            return True
        # "from teacher to student"
        if prep == "from" and any(u.lower_ == "to" for u in doc[i + 1 : i + 2]):
            return True
        if prep == "to" and head.i >= 2 and doc[head.i - 2].lower_ == "from":
            return True
    return False


def article_omission_rate(text: str) -> float | None:
    """Of singular countable nouns heading a phrase, the share that need a, an,
    the or another determiner and have none ("I went to store").

    "Countable" is read strictly: a closed list of about 90 common nouns that
    are countable in nearly every use, both above and below the line, so a
    word that is fine bare in some sense ("school", "faith", "hand") is never
    judged. A use correct English leaves bare is counted below the line only:
    after by / without / per, pairs ("teacher and student"), "door to door",
    "as teacher", "kind of book", calling someone. Chosen
    floor: 10 such nouns."""
    seen = bare = 0
    for _, d in _sentences(text):
        for t in d:
            if t.tag_ != "NN" or t.lemma_.lower() not in _COUNT or t.dep_ in {"compound", "amod"}:
                continue
            seen += 1
            bare += not _has_determiner(t) and not _fine_bare(t)
    return bare / seen if seen >= 10 else None


# --------------------------------------------------------------------------
# Comma splices, mirrored pairs
# --------------------------------------------------------------------------

#: A sentence opening with one of these has a dependent clause first.
_DEPENDENT = set(
    "as if when though although because since while unless until after before once whereas "
    "should had were no".split()
)
_SUBJ = {"nsubj", "nsubjpass", "expl"}
_FINITE = {"VBD", "VBP", "VBZ", "MD"}
_SAY = set(
    "say write argue note claim think ask reply add believe suppose guess hope see seem "
    "tell acknowledge know confess repeat conceive remember imagine explain observe "
    "suggest admit answer".split()
)


def _is_clause(v) -> bool:
    """A finite clause with its own subject that can stand alone."""
    kids = list(v.children)
    if not any(c.dep_ in _SUBJ and c.tag_ not in {"WDT", "WP"} for c in kids):
        return False
    if any(c.dep_ in {"mark", "cc", "preconj"} and c.i < v.i for c in kids):
        return False
    if any(u.tag_ in {"WDT", "WP", "WP$", "WRB"} for u in v.doc[v.left_edge.i : v.i]):
        return False
    return v.tag_ in _FINITE or any(
        c.dep_ in {"aux", "auxpass"} and c.tag_ in _FINITE for c in kids
    )


def _splices(doc) -> int:
    """Comma splices in one sentence: two independent clauses with only a comma
    between them. Not counted: sentences holding quotation marks, "he says"
    and "I think" tags, tag questions, "the more ..., the more ...", and
    series of three or more clauses ("I came, I saw, I conquered")."""
    if '"' in doc.text or not any(t.text == "," for t in doc):
        return 0
    root = next(t for t in doc if t.head.i == t.i)
    if not _is_clause(root):
        return 0
    verbs, queue = [root], [root]
    while queue:
        for c in queue.pop().children:
            if c.dep_ in {"conj", "parataxis", "ccomp"} and any(
                k.dep_ in _SUBJ for k in c.children
            ):
                verbs.append(c)
                queue.append(c)
    verbs.sort(key=lambda t: t.i)
    if len(verbs) != 2:
        return 0
    left, right = verbs
    if not (_is_clause(left) and _is_clause(right)):
        return 0
    opening = [t for t in doc if not t.is_punct][0].lower_
    if opening in _DEPENDENT or re.match(r"however [^,]|\w+ as ", doc.text, re.I):
        return 0
    if any(c.dep_ == "cc" and c.i > left.i for v in verbs for c in v.children if c.i < right.i):
        return 0
    if any(v.head.lemma_.lower() in _SAY for v in verbs):
        return 0
    # "The truth is, nobody knows" (the second completes the first), and "This
    # is, it must be said, rare" (the first goes on after the second).
    if right.dep_ == "ccomp" or any(
        left.is_ancestor(t) and not t.is_punct for t in doc[right.right_edge.i + 1 :]
    ):
        return 0
    if left.lemma_.lower() in _SAY or (right.lemma_.lower() in _SAY and right is root):
        return 0
    if doc.text.rstrip("\"' ").endswith("?") and len(doc) - right.i <= 4:
        return 0
    if re.match(r"the (more|less|\w+er)\b", doc.text, re.I) and re.search(
        r", the (more|less|\w+er)\b", doc.text, re.I
    ):
        return 0
    # The right clause's first word: its left edge, but never inside the left
    # clause (when the parser hangs the left clause under the right one).
    subject = min(c.left_edge.i for c in right.children if c.dep_ in _SUBJ)
    if right is not root:
        subject = min(subject, right.left_edge.i)
    k = subject - 1
    while k > left.i and doc[k].pos_ in {"ADV", "INTJ"} and doc[k].tag_ != "WRB":
        k -= 1
    if doc[k].text != "," or k <= left.i:
        return 0
    # "..., it must be admitted, ..."
    if right.lemma_.lower() in _SAY and (len(doc) - right.i <= 2 or doc[right.i + 1].text == ","):
        return 0
    # "..., and, being tired, he left", "... of which, if he knew, he spoke"
    if any(
        doc[i].text == "," and (doc[i - 1].pos_ == "CCONJ" or doc[i - 1].tag_ in {"WDT", "WP"})
        for i in range(left.i + 1, k + 1)
    ):
        return 0
    if doc[k + 1].lower_ in {"as", "that"} and doc[k + 1].dep_ not in _SUBJ:
        return 0
    joined = {";", ":", "--", "\u2013", "\u2014", "\u2015"}
    if any(t.text in joined for t in doc[left.i : k]):
        return 0
    return int(doc[k + 1].lower_ not in {"yet", "so", "only", "nor", "or", "and", "but", "for"})


def error_topology_consistency(text: str) -> float | None:
    """Unevenness of comma splices across the start, middle and end of
    paragraphs: 1 - entropy(thirds) / log2(3), so 0 = spread evenly and 1 =
    all in one part. A sentence belongs to the third its midpoint falls in
    (4 sentences: start, middle, middle, end). Only paragraphs of 3 or more
    sentences. Floor: 4 splices. The parts are not corrected for how many
    sentences each holds."""
    per: dict[int, list] = {}
    for i, d in _sentences(text):
        per.setdefault(i, []).append(d)
    where: Counter = Counter()
    for sents in per.values():
        if len(sents) < 3:
            continue
        for j, d in enumerate(sents):
            where[int(3 * (j + 0.5) / len(sents))] += _splices(d)
    if sum(where.values()) < 4:
        return None
    return 1 - _entropy(where) / math.log2(3)


_PERSONS = {
    "i": "i", "me": "i", "you": "you", "he": "he", "him": "he", "she": "she", "we": "we",
    "us": "we", "they": "they", "them": "they",
}  # fmt: skip
_ARTICLES = {"a", "an", "the"}
_LINKS = set("and or but not than because nor if while yet so when for".split())
_BREAKS = {",", ";", ":", "--", "\u2013", "\u2014", "|"}


def _mirrors(docs) -> list[tuple[int, int]]:
    """(start, end) of each mirrored pair in one or two sentences."""
    toks: list = []
    for k, d in enumerate(docs):
        toks += (["|"] if k else []) + [t for t in d if not t.is_space]

    def text_of(t):
        return t if isinstance(t, str) else t.lower_

    def key(t):
        if isinstance(t, str) or not t.is_alpha:
            return None
        if t.pos_ == "PRON":
            return _PERSONS.get(t.lower_)
        if t.pos_ in {"NOUN", "PROPN", "VERB", "ADJ", "ADV"} and t.lower_ not in _HELPERS:
            return t.lemma_.lower()
        return None

    keys = [key(t) for t in toks]
    low = [text_of(t) for t in toks]
    seq = [i for i, k in enumerate(keys) if k]

    def same(i, j):
        return keys[i] == keys[j] or low[i] == low[j]

    def words(i, j):
        """Words strictly between two places, articles aside, as lemmas."""
        return [
            t if isinstance(t, str) else t.lemma_.lower()
            for t in toks[i + 1 : j]
            if text_of(t) not in _ARTICLES and (isinstance(t, str) or not t.is_punct)
        ]

    out = []
    for x, a1 in enumerate(seq):
        for y in range(x + 1, len(seq)):
            b1 = seq[y]
            if set(low[a1:b1]) & _BREAKS or len(words(a1, b1)) > 6:
                break
            # A person word pairs with a noun or adjective only.
            persons = [i for i in (a1, b1) if low[i] in _PERSONS]
            other = {toks[i].pos_ for i in (a1, b1) if i not in persons}
            if same(a1, b1) or len(persons) == 2 or (persons and "VERB" in other):
                continue
            for z in range(y + 1, len(seq)):
                b2 = seq[z]
                if len(words(b1, b2)) > 7:
                    break
                between = set(low[b1 + 1 : b2])
                if not same(b1, b2) or not between & (_BREAKS | _LINKS):
                    continue
                for a2 in seq[z + 1 :]:
                    if set(low[b2:a2]) & _BREAKS or len(words(b2, a2)) > 6:
                        break
                    if not same(a1, a2):
                        continue
                    one, two = words(a1, b1), words(b2, a2)
                    gap = [w for w in words(b1, b2) if w != "|"]
                    if (set(one) & set(two)) - {"that", "which"} or (
                        one and not two and len(gap) <= 1
                    ):
                        out.append((a1, a2))
    return out


def chiasmus_rate(text: str) -> float | None:
    """Mirrored pairs (A B ... B A) per 100 sentences, inside a sentence or
    across two adjoining sentences of a paragraph.

    A pair counts when two different words come back in the opposite order and
    the halves echo. A and B are content words, or one of them a personal
    pronoun (I = me) and the other a noun or adjective. A and B are at most 6
    words apart in each half, with no pause mark between them; a pause mark, a
    sentence end or a linking word (and, not, because, ...) parts the halves,
    at most 7 words apart. Echo: the two
    halves share a joining word other than an article, "that" or "which" ("eat TO live, not live
    TO eat"), or the second simply leaves it out ("beauty is truth, truth
    beauty"). At most one pair is counted per sentence or couple of
    sentences, and no sentence is used twice. Chosen floor: 10 sentences."""
    sents = _sentences(text)
    if len(sents) < 10:
        return None
    alone = [bool(_mirrors([d])) for _, d in sents]
    hits = sum(alone)
    used = list(alone)
    for k in range(len(sents) - 1):
        (i, one), (j, two) = sents[k], sents[k + 1]
        if i == j and not used[k] and not used[k + 1] and _mirrors([one, two]):
            hits += 1
            used[k + 1] = True
    return 100.0 * hits / len(sents)


def semantic_field_concentration(text: str) -> float | None:
    """How related the main nouns are: Simpson's (1949) concentration index
    over noun lemmas, sum n(n-1) / N(N-1): the chance two noun occurrences
    drawn at random are the same noun.

    Approximation: no word-meaning model is available, so relatedness is
    read as lexical repetition (Halliday & Hasan 1976 reiteration), not as
    meaning similarity (ship/wave/sailor count as different). Needs 20 nouns.
    """
    c = Counter(
        t.lemma_.lower() for _, s in _sentences(text) for t in s if t.pos_ == "NOUN" and t.is_alpha
    )
    n = sum(c.values())
    if n < 20:
        return None
    return sum(k * (k - 1) for k in c.values()) / (n * (n - 1))


REFERENCES: dict = {
    fn.__name__: {"fn": fn, "same_units": False}
    for fn in (
        metric_flatness_score,
        breath_group_regularity,
        arc_resolution_score,
        clausula_type_consistency,
        vowel_sonority_ratio,
        clausula_shape_preference,
        article_omission_rate,
        semantic_field_concentration,
        error_topology_consistency,
        chiasmus_rate,
        breath_group_variance,
        clausulae_consistency,
        stress_entropy_unigram,
        stress_entropy_bigram,
        catastrophe_index,
    )
}
