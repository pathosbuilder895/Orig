"""Build ``pronunciations_v1.txt.gz`` from the CMU Pronouncing Dictionary 0.7b.

    python original/data/generate_pronunciations.py path/to/cmudict-0.7b

Input: revision 13083 (2015-07-15) of ``cmudict-0.7b``, SHA-256 in ``SOURCE``.
Output: a gzip file. First the dictionary's own licence and this note, each line
opening with ";;;" as in the original, then one line per word, sorted, UTF-8:

    word code[,code...]

One code for each listed pronunciation, in the dictionary's order, repeats
dropped. A code is one digit per vowel sound: +1 when it carries the word's main
stress, +2 when it is a long vowel (IY EY AY OW UW AW OY). "teacher" T IY1 CH ER0
is 30; "record" is 01 (re-CORD) and 10 (REC-ord). Where the dictionary
marks two main stresses the last is kept (the last strong syllable of an English
word is its main one), except for the words in CORRECTIONS; a pronunciation with
none has no 1.
"""

from __future__ import annotations

import gzip
import hashlib
import re
import sys
from pathlib import Path

SOURCE = "fd1a4a40bf612a45d9e207ed633bf8c0238873291f774557ef14771099775c88"
OUT = Path(__file__).with_name("pronunciations_v1.txt.gz")
LONG = frozenset({"IY", "EY", "AY", "OW", "UW", "AW", "OY"})

# Compounds stressed on the first part; the dictionary marks both parts alike.
CORRECTIONS = {"baseball": ["30"]}


def code(phones: list[str]) -> str:
    vowels = [p for p in phones if p[-1].isdigit()]
    main = max((i for i, p in enumerate(vowels) if p[-1] == "1"), default=None)
    return "".join(str((i == main) + 2 * (p[:-1] in LONG)) for i, p in enumerate(vowels))


def build(raw: bytes) -> bytes:
    head: list[str] = []
    words: dict[str, list[str]] = {}
    for line in raw.decode("latin-1").splitlines():
        if line.startswith(";;;"):
            if "NOTES" in line:
                head.append(";;; (the notes and change log are left out)")
            if not any("change log" in h for h in head):
                head.append(line.rstrip())
            continue
        if not line.strip():
            continue
        name, *phones = line.split()
        word = re.sub(r"\(\d+\)$", "", name).lower()
        c = code(phones)
        if not re.fullmatch(r"[a-z][a-z'.]*", word) or not c:
            continue
        if c not in words.setdefault(word, []):
            words[word].append(c)
    words.update(CORRECTIONS)
    head.append(";;; Reduced to main stress and long vowels: see generate_pronunciations.py")
    body = [f"{w} {','.join(cs)}" for w, cs in sorted(words.items())]
    return ("\n".join(head + body) + "\n").encode("utf-8")


if __name__ == "__main__":
    source = Path(sys.argv[1]).read_bytes()
    if hashlib.sha256(source).hexdigest() != SOURCE:
        sys.exit("not the pinned cmudict-0.7b")
    OUT.write_bytes(gzip.compress(build(source), 9, mtime=0))
