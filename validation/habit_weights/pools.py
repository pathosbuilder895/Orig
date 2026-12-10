"""Which writers the habit-weight study reads, and nothing else.

Every list here is fixed in advance and declared to the calibration-set
thread (2026-12-10) so it can keep a held-out split this study never read:

* riddell_juola baselines: only the writers whose id has an even sha256
  (35 of 65). The other 30 are never opened here.
* Theology writers: seminary_01, 02, 04, 05, 06, 08, 09, 11 (the fs3 dev
  authors). seminary_03, 07, 10 are the fs3 hold-out and are never opened.
* AI-written: validation/corpus ai_001..ai_010 and llm_attacks imitation +
  paraphrase. ai_011..ai_020 are never opened.
* Published writers not in the calibration manifest: public_authors,
  genre_2026-08 corpus, and burke / douglass / paine / fed_hamilton from
  validation/corpus (lincoln and fed_madison are fs3 hold-out: not opened).

None of this is student writing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "validation"

MIN_WORDS = 300
MAX_WORDS = 2500  # long documents are cut at a paragraph break near here
MAX_DOCS = 12  # per writer, spread evenly through their documents


@dataclass(frozen=True)
class Doc:
    writer: str
    group: str  # "general" | "theology" | "ai"
    path: str  # relative to the repo root


def riddell_fit_ids() -> list[str]:
    base = V / "adversarial/corpus/riddell_juola/baselines"
    ids = sorted(p.name for p in base.iterdir() if p.is_dir())
    return [i for i in ids if int(hashlib.sha256(i.encode()).hexdigest(), 16) % 2 == 0]


THEOLOGY = ("seminary_01", "seminary_02", "seminary_04", "seminary_05",
            "seminary_06", "seminary_08", "seminary_09", "seminary_11")
CORPUS_GENERAL = ("burke", "douglass", "paine", "fed_hamilton")
AI_CORPUS = tuple(f"ai_{i:03d}" for i in range(1, 11))


def _spread(paths: list[Path], k: int = MAX_DOCS) -> list[Path]:
    paths = sorted(paths)
    if len(paths) <= k:
        return paths
    step = len(paths) / k
    return [paths[int(i * step)] for i in range(k)]


def _txts(d: Path) -> list[Path]:
    return [p for p in d.glob("*.txt") if not p.name.startswith("_")]


def all_docs() -> list[Doc]:
    docs: list[Doc] = []

    def add(writer: str, group: str, paths: list[Path], spread: bool = True) -> None:
        for p in (_spread(paths) if spread else sorted(paths)):
            docs.append(Doc(writer, group, str(p.relative_to(ROOT))))

    rj = V / "adversarial/corpus/riddell_juola/baselines"
    for i in riddell_fit_ids():
        add(f"rj_{i}", "general", _txts(rj / i))
    for root in (V / "public_authors/corpus", V / "genre_2026-08/corpus"):
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            add(f"{root.parent.name}:{d.name}", "general", _txts(d))
    corpus = V / "corpus"
    for a in CORPUS_GENERAL:
        add(a, "general", [p for p in corpus.glob(f"{a}_*.txt") if re.fullmatch(rf"{a}_\d+\.txt", p.name)])
    for s in THEOLOGY:
        add(s, "theology", list(corpus.glob(f"{s}_*.txt")))
    # AI: one class, not one writer; every document kept.
    add("ai", "ai", [corpus / f"{a}.txt" for a in AI_CORPUS], spread=False)
    llm = V / "adversarial/corpus/llm_attacks"
    for kind in ("imitation", "paraphrase"):
        add("ai", "ai", list((llm / kind).glob("*/*.txt")), spread=False)
    return docs


def read_text(doc: Doc) -> str:
    """The document, cut at a paragraph break once MAX_WORDS is reached."""
    text = (ROOT / doc.path).read_text(encoding="utf-8", errors="replace")
    paras = re.split(r"\n\s*\n", text)
    out, n = [], 0
    for p in paras:
        out.append(p)
        n += len(p.split())
        if n >= MAX_WORDS:
            break
    return "\n\n".join(out).strip()
