"""FEATURE_SET=3: the paper's roster of sources, for the citation finder.

``tier16.citations_v3`` first gathers who the paper cites, then looks for every
mention of them. Three things used to go wrong before a mention was ever
reached, whatever the wording around it, and are settled here in one place:

* **Names the parser cannot read.** A web address, a court case, an
  organisation of five words, "Quintão-Hale" or "Đặng" is split up or taken for
  a common noun, so its reporting verb has no subject. ``Roster.read_as`` puts
  an ordinary surname in its place in the text that is parsed ("Harrington says
  that ...") and remembers whom it stands for.
* **Names of more than one word.** ``Roster.named`` finds them whole in a
  sentence, so the School Nurse Network and the State Parks Department are two
  sources, and a full name, its capitals ("WRI") and its web address
  ("asnn.example") are one.
* **Full stops inside a name.** ``Roster.protected`` are the places where no
  sentence ends ("Tinker v. Des Moines", "U.S. Const. amend. IV").

Nothing here is reached by the default measurement or FEATURE_SET=2.
"""

from __future__ import annotations

import re

from .text_rules import _OPENS_A_SENTENCE, LETTER, UPPER

_CAP = "[" + UPPER + r"][\w'\u2019&\-]*"
_SMALL = r"(?:of|for|the|and|on|in|to|&)"

# ── Web addresses ─────────────────────────────────────────────────────────────

#: A file name ("notes.txt") is no address.
_NOT_A_SITE = r"(?!(?:txt|pdf|docx?|jpe?g|png|gif|mp[34]|csv|xlsx?|pptx?|exe|zip|js|py|html?)\b)"
#: An address in running prose needs an ending the web uses: a full stop with
#: no space after it ("school.Then") is a slip, not a site.
WEB_IN_TEXT = re.compile(
    r"(?<![\w@./])(?:https?://)?(?:www\.)?(?P<site>[A-Za-z][\w\-]{1,60}(?:\.[\w\-]{1,60}){0,3}"
    r"\.(?:com|org|net|edu|gov|example|info|io|co\.uk|org\.uk|ac\.uk|ca|us|tv|news))\b(?:/[^\s()]*)?",
    re.IGNORECASE,
)

# ── Court cases and laws ──────────────────────────────────────────────────────

_CASE_V = re.compile(r"\s(?:v\.|vs\.)\s")
_PARTY_WORD = (
    r"(?:(?:[" + UPPER + r"]\.){2,}|[" + UPPER + r"][\w'\u2019\-]*|of|the|and|for|&|ex|rel\.|Bd\.)"
)
_PARTY_BEFORE = re.compile(
    r"(?:(?<![\w.])" + _PARTY_WORD + r"\s){0,8}(?<![\w.])" + _PARTY_WORD + "$"
)
_PARTY_AFTER = re.compile(_PARTY_WORD + r"(?:\s" + _PARTY_WORD + r"){0,8}")
#: A numbered place in a law: "U.S. Const. amend. IV", "20 U.S.C. § 1232g",
#: "Title IX". It stands to a law as chapter and verse to the Bible.
LAW = re.compile(
    r"(?:U\.?\s?S\.?\s+)?Const(?:\.|itution)?,?\s+(?:amend|art|pmbl|Amend|Art|amendment|article)\b.*"
    r"|(?:\d+\s+)?[" + UPPER + r"][\w.\s]{0,30}\u00a7+\s*\d.*"
    r"|\d+\s+(?:U\.\s?S\.\s?C\.|C\.\s?F\.\s?R\.)\s.*"
)
_LAW_STOPS = re.compile(r"\bU\.\s?S\.\s+Const\.(?:\s+(?:amend|art)\.)?|\bU\.\s?S\.\s?C\.|\bamend\.")
CONSTITUTION = "constitution"
#: Laws a sentence can name as its source.
LAW_NAME = re.compile(
    r"\b(?:(?:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|Thirteenth|"
    r"Fourteenth|Fifteenth|Nineteenth|[\w\-]{3,12}th)\s+Amendment|(?:U\.\s?S\.\s+)?Constitution)\b"
)

# ── Organisations ─────────────────────────────────────────────────────────────

ORG_NOUNS = frozenset(
    "academy administration agency alliance association authority bank board bureau "
    "center centers centre "
    "club coalition college commission committee congress corporation council court department "
    "district federation foundation fund gazette group hospital institute institution journal "
    "laboratory league library magazine ministry museum nations network news office organization "
    "organisation party post press program project report research review school schools "
    "service services "
    "society survey team times tribune trust union university watch weekly".split()
)
_RUN = re.compile(
    r"(?<![\w'\u2019])" + _CAP + r"(?:\s(?:" + _SMALL + r"\s){0,2}" + _CAP + r"){1,8}"
)
_ACRONYM = re.compile(r"[" + UPPER + r"]{2,7}")
#: "World Rivers Institute [WRI]", "the Food and Drug Administration (FDA)".
_WITH_ACRONYM = re.compile(
    r"(?P<name>"
    + _CAP
    + r"(?:\s(?:"
    + _SMALL
    + r"\s){0,2}"
    + _CAP
    + r"){1,8})\s*[\[(](?P<short>["
    + UPPER
    + r"]{2,8})(?=[\]),])"
)


def initials(name: str) -> str:
    return "".join(w[0] for w in re.findall(r"[^\W\d_]+", name) if w[0].isupper()).lower()


def _short_for(short: str, name: str) -> bool:
    """CDC for Centers for Disease Control and Prevention: its first letters in
    order, one or two of them left out."""
    letters = iter(full := initials(name))
    return short[0] == full[:1] and all(c in letters for c in short) and len(full) - len(short) < 3


def is_organisation(name: str) -> bool:
    """A name that is not a person's: an address, or two words or more with a
    word for a body or a paper among them, or a small word inside."""
    words = name.split()
    if WEB_IN_TEXT.fullmatch(name):
        return True
    if len(words) < 2:
        return False
    return any(w.lower().strip(".,") in ORG_NOUNS for w in words) or any(
        w in ("of", "for", "the") for w in words[1:]
    )


def without_opener(name: str) -> str:
    """ "According to The Farm Office" and "In New Jersey" start one word late."""
    words = name.split()
    while len(words) > 1 and (words[0].lower() in _OPENS_A_SENTENCE or words[0] == "According"):
        words.pop(0)
    return " ".join(words)


# ── Court cases ───────────────────────────────────────────────────────────────


def case_key(first: str, second: str) -> str:
    """One key for the full and the short name of a case: "Tinker v. Des Moines
    Independent Community School District" is "Tinker v. Des Moines"."""
    return f"{first} v. {second.split()[0]}".lower()


def cases(text: str) -> list[tuple[int, int, str]]:
    """Court cases named in ``text`` as (start, end, key)."""
    out = []
    for m in _CASE_V.finditer(text):
        low = max(0, m.start() - 120)
        before = _PARTY_BEFORE.search(text[low : m.start()].replace("\n", " "))
        after = _PARTY_AFTER.match(text[m.end() : m.end() + 120].replace("\n", " "))
        if not (before and after):
            continue
        first = without_opener(before.group(0))
        second = re.sub(r"(?:\s(?:of|the|and|for|&))+$", "", after.group(0))
        if first[0].islower() or second[0].islower():
            continue
        start = m.start() - len(first)
        out.append((start, m.end() + len(second), case_key(first, second)))
    return out


# ── The roster ────────────────────────────────────────────────────────────────

#: Surnames the parser reads as names, to stand in the place of odd ones.
_STAND_INS = (
    "Harrington Whitfield Ellsworth Bradshaw Pemberton Lockhart Thornton Redmond Caldwell Winslow "
    "Prescott Hollister Kendrick Langley Sheffield Barrington Wentworth Davenport "
    "Hathaway Lancaster "
    "Middleton Pennington Remington Stanton Templeton Underwood Vaughn Wakefield Yates Ashford "
    "Blackwell Crawford Donovan Fitzgerald Gallagher Henderson Jefferson Kensington Livingston"
).split()
#: "Quintão-Hale", "Đặng": joined by a hyphen, or with a letter beyond A to Z.
_ODD_NAME = re.compile(
    "[" + UPPER + "][" + LETTER + r"'\u2019]*(?:-[" + UPPER + "][" + LETTER + r"'\u2019]*)*"
)
_NOT_A_NAME = re.compile(
    r"(?:Anti|Non|Pro|Pre|Post|Self|African|Anglo|Afro|Asian|Mexican|Native|Euro|Mid|Ex|Co|Semi|Sub|"
    r"Inter|Multi|Neo|Greco|Judeo|North|South|East|West)-|.*-(?:American|Century|Day|Up|Old|Year)s?$"
)


class Roster:
    """The names of a paper's sources that are more than a plain surname."""

    def __init__(self, body: str, src) -> None:
        self.src = src
        self.cases = cases(body)
        self.protected = [(a, b) for a, b, _ in self.cases]
        self.protected += [m.span() for m in _LAW_STOPS.finditer(body)]
        #: a name as written -> its source, for names of several words
        self.names: dict[str, str] = {}
        #: organisations and addresses the paper mentions but does not list
        self.others: dict[str, str] = {}
        self._orgs(body)
        for m in LAW_NAME.finditer(body):
            self.names[" ".join(m.group(0).split())] = CONSTITUTION
        for a, b, key in self.cases:
            self.names[" ".join(body[a:b].split())] = key
        self.stands_for: dict[str, str] = {}  # stand-in, lower case -> source
        self.loose: dict[str, str] = {}  # those of organisations no list has
        self.sites: set[str] = set()  # those of web addresses
        self.of_text: set[str] = set()  # those of them that are no person
        self._pool = [s for s in _STAND_INS if s not in body]
        self._given: dict[str, str] = {}
        alternatives = sorted({*self.names, *self.others}, key=len, reverse=True)[:400]
        self._names = (
            re.compile(
                r"(?<![\w.])(?:[Tt]he\s+)?(?P<name>"
                + "|".join(re.escape(n).replace(r"\ ", r"\s+") for n in alternatives)
                + r")(?![\w])"
            )
            if alternatives
            else None
        )

    def _orgs(self, body: str) -> None:
        src = self.src
        listed = dict(src.whole_names)
        for m in _WITH_ACRONYM.finditer(body):
            name, short = without_opener(m.group("name")), m.group("short").lower()
            if len(short) > 1 and _short_for(short, name):
                key = listed.get(name.lower(), src.authors.get(short, name.lower()))
                src.authors[short] = key
                listed.setdefault(name.lower(), key)
        for name, key in listed.items():
            src.authors.setdefault(initials(name) or name, key)
        for m in WEB_IN_TEXT.finditer(body):
            site = m.group("site")
            label = site.split(".")[0].lower()
            key = src.authors.get(site.lower()) or listed.get(site.lower())
            (self.names if key else self.others)[m.group(0)] = key or site.lower()
            if key and len(label) > 1:
                src.authors.setdefault(label, key)
        for m in _RUN.finditer(body):
            name = without_opener(m.group(0))
            low = " ".join(name.split()).lower()
            if low in listed:
                self.names[name] = listed[low]
            elif low.startswith("act of "):
                continue  # "according to Act of Congress" is a law, not a body
            elif low not in src.titles and any(w in ORG_NOUNS for w in low.split()):
                capitals = initials(name)
                key = src.authors.get(capitals) if len(capitals) > 2 else None
                if key:
                    self.names[name] = key
                else:
                    self.others[name] = low

    def key_of(self, name: str) -> str | None:
        """The source a bracket's name belongs to, when it is in the roster."""
        name = " ".join(name.split())
        found = cases(" " + name)
        if found:
            return found[0][2]
        return self.names.get(name) or self.src.whole_names.get(name.lower())

    def named(self, sentence: str) -> tuple[list[tuple[int, str]], str]:
        """The roster's longer names in a sentence as (place, source), and the
        sentence with them blanked out, so no part of one is read again."""
        out: list[tuple[int, str]] = []
        if self._names is None:
            return out, sentence
        for m in self._names.finditer(sentence):
            key = self.names.get(m.group("name")) or self.names.get(
                " ".join(m.group("name").split())
            )
            if key is None:
                continue
            out.append((m.start("name"), key))
            sentence = sentence[: m.start()] + " " * (m.end() - m.start()) + sentence[m.end() :]
        return out, sentence

    def source_of(self, author: str | None) -> str | None:
        """The source behind a stand-in the finder came back with."""
        if author not in self.stands_for:
            return author
        key = self.stands_for[author]
        return self.src.add_organisation(key) if author in self.of_text and " " in key else key

    def _stand_in(self, name: str, key: str, text: bool) -> str:
        if name not in self._given:
            if not self._pool:
                return name
            self._given[name] = self._pool.pop(0)
            self.stands_for[self._given[name].lower()] = key
            low = self._given[name].lower()
            if text:
                self.of_text.add(low)
            if WEB_IN_TEXT.fullmatch(name):
                self.sites.add(low)
            if text and name in self.others:
                self.loose[low] = key
            elif text or key in self.src.authors:
                self.src.authors[low] = key
        return self._given[name]

    def read_as(self, sentence: str) -> str:
        """The sentence as the parser should see it."""

        def whole(m: re.Match) -> str:
            name = " ".join(m.group("name").split())
            key = self.names.get(name) or self.others.get(name)
            return self._stand_in(name, key, True) if key else m.group(0)

        def odd(m: re.Match) -> str:
            word = m.group(0)
            bare = re.sub(r"['\u2019]s?$", "", word)
            plain = "-" not in bare and re.sub(r"['\u2019]", "", bare).isascii()
            if plain or len(bare) < 2 or _NOT_A_NAME.match(bare):
                return word
            low = bare.lower()
            return self._stand_in(bare, self.src.authors.get(low, low), False) + word[len(bare) :]

        if self._names is not None:
            sentence = self._names.sub(whole, sentence)
        return _ODD_NAME.sub(odd, sentence)
