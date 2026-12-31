"""Load the writers for the real-writer accuracy test. Texts stay in memory only.

Blogs: the Blog Authorship Corpus, only bloggers no earlier study has opened
(``part_of`` says "unused"), split once by a hash into dev and holdout.
Riddell-Juola: already used in development, so only a regression check.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from validation.class_reading.run import part_of, usable_posts

from .trials import Doc

MIN_WORDS, MAX_WORDS, MIN_POSTS = 300, 600, 4
RIDDELL_JUOLA = Path(__file__).resolve().parents[1] / "adversarial/corpus/riddell_juola/baselines"
_CUT = re.compile(rf"\s*(?:\S+\s*){{0,{MAX_WORDS}}}")


def _cut(text: str) -> str:
    """The first MAX_WORDS words, line breaks kept."""
    return _CUT.match(text).group(0).strip()


def _split_of(writer: str) -> str:
    b = int(hashlib.sha256(f"rw90-v1:{writer}".encode()).hexdigest(), 16) % 100
    return "dev" if b < 50 else "holdout"


def load_blogs(blogs_dir: Path, split: str) -> list[Doc]:
    if split not in ("dev", "holdout"):
        raise ValueError(f"split must be 'dev' or 'holdout', not {split!r}")
    files = sorted(Path(blogs_dir).glob("*.xml"))
    if not files:
        raise FileNotFoundError(f"no *.xml files in {blogs_dir}")
    docs = []
    for path in files:
        name, _, age = path.name.split(".")[:3]
        writer = "b" + name
        if part_of(writer) != "unused" or _split_of(writer) != split:
            continue
        posts = usable_posts(path)
        if len(posts) < MIN_POSTS:
            continue
        group = "teen" if int(age) < 18 else "adult"
        docs += [Doc(writer, group, i, _cut(t)) for i, t in posts]
    return docs


def load_riddell_juola() -> list[Doc]:
    """One folder per writer, one .txt file per paper."""
    docs = []
    for path in sorted(RIDDELL_JUOLA.glob("*/*.txt")):
        text = _cut(path.read_text(encoding="utf-8"))
        if len(text.split()) >= MIN_WORDS:
            docs.append(Doc(path.parent.name, "adult", path.stem, text))
    return docs
