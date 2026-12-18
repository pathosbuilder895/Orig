"""Which writers and papers the steady-habits study reads (see README.md).

Never opened here: the G9P hold-out (riddell_juola ids with an odd sha256,
seminary_07 and seminary_10, ai_011..ai_020), the fs3 hold-out authors
(lincoln, fed_madison, seminary_03) and every AI-written paper. None of this
is student writing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "validation"
RJ = V / "adversarial/corpus/riddell_juola"
CW = V / "public_authors/cross_work_corpus"
PA = V / "public_authors/corpus"
GC = V / "genre_2026-08/corpus"
VC = V / "corpus"

PIECE_WORDS = 1500  # published and theology papers are cut to about this
MAX_PAPERS = 8  # per writer and genre, spread evenly
MIN_WORDS = 300
SHORT_LENGTHS = (250, 400)
SHORT_MIN_WHOLE = 1000  # a paper must be at least this long to be excerpted

# Never read, whatever a directory listing says.
FORBIDDEN = ("seminary_03", "seminary_07", "seminary_10", "lincoln", "fed_madison", "ai_")


@dataclass(frozen=True)
class Paper:
    writer: str
    genre: str  # the kind of writing
    home: bool  # the writer's home genre (used for telling writers apart)
    cohort: str  # one source and one kind of writing
    key: str  # a stable id: source paths and piece number
    text: str


def sha_even(s: str) -> bool:
    return int(hashlib.sha256(s.encode()).hexdigest(), 16) % 2 == 0


def half(writer: str) -> int:
    """0 = fit half, 1 = confirm half."""
    return int(hashlib.sha256(f"steady:{writer}".encode()).hexdigest(), 16) % 2


def riddell_ids() -> list[str]:
    ids = sorted(p.name for p in (RJ / "baselines").iterdir() if p.is_dir())
    return [i for i in ids if sha_even(i)]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def _paras(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def pieces(texts: list[str], size: int = PIECE_WORDS) -> list[str]:
    """Consecutive pieces of about ``size`` words, cut at paragraph breaks,
    from one work given as its files in order. A last piece under half the
    size is dropped. A single paragraph over twice the size is cut at a
    sentence end."""
    paras: list[str] = []
    for t in texts:
        for p in _paras(t):
            words = p.split()
            if len(words) > size:
                sents = re.split(r"(?<=[.!?])\s+", p)
                buf: list[str] = []
                for s in sents:
                    buf.append(s)
                    if sum(len(x.split()) for x in buf) >= size:
                        paras.append(" ".join(buf))
                        buf = []
                if buf:
                    paras.append(" ".join(buf))
            else:
                paras.append(p)
    out, cur, n = [], [], 0
    for p in paras:
        cur.append(p)
        n += len(p.split())
        if n >= size:
            out.append("\n\n".join(cur))
            cur, n = [], 0
    if cur and n >= size // 2:
        out.append("\n\n".join(cur))
    return out


def excerpt(text: str, n_words: int) -> str | None:
    """The opening ``n_words`` words in whole paragraphs, the last cut at the
    first sentence end after the count (at most 60 words more)."""
    out, n = [], 0
    for p in _paras(text):
        w = p.split()
        if n + len(w) < n_words:
            out.append(p)
            n += len(w)
            continue
        need = n_words - n
        head = " ".join(w[:need])
        rest = w[need : need + 60]
        tail = []
        for tok in rest:
            tail.append(tok)
            if re.search(r"[.!?][\"'”’)]*$", tok):
                break
        else:
            tail = []
        out.append((head + " " + " ".join(tail)).strip())
        return "\n\n".join(out)
    return None


def _spread(items: list, k: int = MAX_PAPERS) -> list:
    if len(items) <= k:
        return list(items)
    step = len(items) / k
    return [items[int(i * step)] for i in range(k)]


def _work_files(d: Path, pattern: str = r"(.+?)_(?:part_)?\d+\.txt") -> dict[str, list[Path]]:
    works: dict[str, list[Path]] = {}
    for p in sorted(d.glob("*.txt")):
        if p.name.startswith("_"):
            continue
        m = re.fullmatch(pattern, p.name)
        works.setdefault(m.group(1) if m else p.stem, []).append(p)
    return works


def _pieces_of(works: list[list[Path]]) -> list[tuple[str, str]]:
    out = []
    for files in works:
        for i, t in enumerate(pieces([_read(f) for f in files])):
            out.append((f"{files[0].relative_to(ROOT)}#{i}", t))
    return out


def _add(
    papers: list[Paper],
    writer: str,
    genre: str,
    home: bool,
    cohort: str,
    items: list[tuple[str, str]],
) -> None:
    for key, text in _spread(items):
        if len(text.split()) >= MIN_WORDS:
            papers.append(Paper(writer, genre, home, cohort, key, text))


def _douglass_corpus() -> tuple[list[Path], list[Path]]:
    """validation/corpus/douglass_*: the narrative chapters, and the speeches
    appended to *My Bondage and My Freedom* (149-154, 158-173; 155-157 are a
    letter and are left out, as are the title pages 001-002)."""
    files = sorted(VC.glob("douglass_*.txt"), key=lambda p: int(p.stem.split("_")[1]))
    nar = [p for p in files if 3 <= int(p.stem.split("_")[1]) <= 148]
    sp = [
        p
        for p in files
        if 149 <= int(p.stem.split("_")[1]) <= 154 or 158 <= int(p.stem.split("_")[1]) <= 173
    ]
    return nar, sp


def all_papers() -> list[Paper]:
    papers: list[Paper] = []
    # Crowd-sourced: academic papers (home) and the neighbourhood essay.
    for i in riddell_ids():
        files = sorted((RJ / "baselines" / i).glob("*.txt"))
        items = [(str(f.relative_to(ROOT)), _read(f)) for f in files]
        _add(papers, f"rj_{i}", "academic", True, "crowd_academic", items)
        ctl = RJ / "control" / f"{i}.txt"
        if ctl.exists():
            papers.append(
                Paper(
                    f"rj_{i}",
                    "descriptive",
                    False,
                    "crowd_descriptive",
                    str(ctl.relative_to(ROOT)),
                    _read(ctl),
                )
            )

    # Published writers with two genres.
    ch = _work_files(CW / "chesterton")
    _add(
        papers,
        "chesterton",
        "essay",
        True,
        "published_essay",
        _pieces_of([ch["heretics"], ch["orthodoxy"], ch["what_s_wrong_with_the_world"]]),
    )
    _add(
        papers,
        "chesterton",
        "novel",
        False,
        "published_narrative",
        _pieces_of([ch["the_man_who_was_thursday"]]),
    )
    nar, sp = _douglass_corpus()
    _add(papers, "douglass", "autobiography", True, "published_narrative", _pieces_of([nar]))
    _add(
        papers,
        "douglass",
        "speech",
        False,
        "published_essay",
        _pieces_of([sp, [PA / "douglass/what_to_the_slave_is_the_fourth_of_july.txt"]]),
    )
    th = _work_files(CW / "thoreau")
    essays = [[p] for p in sorted((PA / "thoreau").glob("*.txt")) if not p.name.startswith("_")]
    _add(
        papers,
        "thoreau",
        "essay",
        True,
        "published_essay",
        _pieces_of(essays + [th["walden_and_on_the_duty_of_civil_disobedience"]]),
    )
    _add(
        papers,
        "thoreau",
        "travel",
        False,
        "published_narrative",
        _pieces_of(
            [
                th["cape_cod"],
                th["the_maine_woods"],
                th["a_week_on_the_concord_and_merrimack_rivers"],
            ]
        ),
    )

    # Published writers in one genre (two or more works where available;
    # the work is kept in the key so work-to-work shifts can be reported).
    for name, cohort in (
        ("emerson", "published_essay"),
        ("mill", "published_essay"),
        ("dickens", "published_narrative"),
        ("christie", "published_narrative"),
    ):
        _add(
            papers,
            name,
            cohort.split("_")[1],
            True,
            cohort,
            _pieces_of(list(_work_files(CW / name).values())),
        )
    for d in sorted(p for p in GC.iterdir() if p.is_dir()):
        _add(
            papers,
            d.name,
            "narrative",
            True,
            "published_narrative",
            _pieces_of(list(_work_files(d).values())),
        )
    for name, cohort in (
        ("augustine", "published_narrative"),
        ("boethius", "published_essay"),
        ("james", "published_essay"),
        ("newman", "published_essay"),
        ("edwards", "theology"),
        ("kempis", "theology"),
    ):
        _add(
            papers,
            name,
            cohort.split("_")[-1],
            True,
            cohort,
            _pieces_of(list(_work_files(PA / name).values())),
        )
    for name in ("burke", "fed_hamilton"):
        files = sorted(
            (p for p in VC.glob(f"{name}_*.txt") if re.fullmatch(rf"{name}_\d+\.txt", p.name)),
            key=lambda p: int(p.stem.split("_")[-1]),
        )
        _add(papers, name, "essay", True, "published_essay", _pieces_of([files]))
    for s in ("seminary_06", "seminary_08", "seminary_09", "seminary_11"):
        files = sorted(VC.glob(f"{s}_*.txt"))
        _add(papers, s, "theology", True, "theology", _pieces_of([files]))

    for p in papers:
        assert not any(f in p.key for f in FORBIDDEN), p.key
    return papers


# Writers whose two works of one genre are reported as a work-to-work shift.
SAME_GENRE_WORKS = ("emerson", "mill", "dickens", "christie", "austen", "doyle", "twain")


def work_of(key: str) -> str:
    """The work a piece comes from, from its key."""
    path = key.split("#")[0]
    m = re.fullmatch(r".+/([^/]+?)_(?:part_)?\d+\.txt", path)
    return m.group(1) if m else path
