"""
validation/proxy_bands/build_manifest.py: build the labeled calibration set
that gate G9P scores.

It copies no text. Every trial names files that are already committed under
validation/ (their licences are in validation/proxy_bands/README.md), with
each file's sha256, so the manifest is small and a changed source file is
caught at load time.

Three kinds of trial, each one "a new paper scored against a writer's past
papers", exactly as a teacher's analysis is:

    own      a paper the writer really wrote, not among the past papers
    other    a paper by a different writer from the same pool (same genre
             for the theology pool: the "another student's paper read like
             their own" case)
    ai       an AI-written essay on the same subject area (theology pool only:
             the only AI papers in the repo are theology essays, and scoring
             them against modern everyday writing would test topic, not AI)

Each writer gets PAST_PAPERS past papers (3, the pilot's own floor: a
teacher sees a reading once 3 papers are approved), up to OWN_PER_WRITER own
papers, OTHER_PER_WRITER other-writer papers and, in the theology pool,
AI_PER_WRITER AI papers. Writers are also tagged derivation / holdout by a
hash of their id, so work that FITS anything on this set (habit weights, cut
points) can fit on derivation only and leave holdout for measurement.

Deterministic: same seed, same files, same manifest.

    .venv/bin/python -m validation.proxy_bands.build_manifest
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "manifest.json"

SEED = 20261210
PAST_PAPERS = 3
OWN_PER_WRITER = 3
OTHER_PER_WRITER = 3
AI_PER_WRITER = 10

RIDDELL_DIR = "validation/adversarial/corpus/riddell_juola/baselines"
CORPUS_DIR = "validation/corpus"
# Public-domain preachers (Project Gutenberg, see validation/manifest.json).
# seminary_01-05 are left out on purpose: they are synthetic, so an
# "own paper" there would not be a person's writing.
THEOLOGY_WRITERS = {
    "seminary_06": "D. L. Moody",
    "seminary_07": "R. A. Torrey",
    "seminary_08": "Andrew Murray",
    "seminary_09": "Henry Drummond",
    "seminary_10": "C. H. Spurgeon",
    "seminary_11": "Phillips Brooks",
}
AI_GLOB = "ai_*.txt"


def _sha(rel: str) -> str:
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


# Splits are shared with the habit-weights work (2026-12-10), which fits on
# derivation writers only: modern writers by the parity of sha256 of their
# bare Riddell-Juola id (even = derivation), theology writers by the fs3
# development list, AI essays ai_001-010 vs ai_011-020.
THEOLOGY_HOLDOUT = {"seminary_07", "seminary_10"}
AI_HOLDOUT_FROM = 11
# An "own" paper that shares this share of its 8-word runs with one of the
# writer's past papers is a draft or a revision of it, not a new paper.
MAX_SHINGLE_OVERLAP = 0.30


def _split(writer: str) -> str:
    if writer.startswith("rj_"):
        bare = writer[3:]
        return "holdout" if int(hashlib.sha256(bare.encode()).hexdigest(), 16) % 2 else "derivation"
    return "holdout" if writer in THEOLOGY_HOLDOUT else "derivation"


def _shingles(rel: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", (ROOT / rel).read_text(encoding="utf-8").lower())
    return {tuple(words[i : i + 8]) for i in range(len(words) - 7)}


def overlap(a: str, b: str) -> float:
    """Share of a's 8-word runs that also occur in b."""
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / len(sa) if sa else 0.0


def _num_key(p: Path) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p.name))


def _pools() -> dict[str, dict[str, list[str]]]:
    riddell: dict[str, list[str]] = {}
    for d in sorted((ROOT / RIDDELL_DIR).iterdir()):
        if d.is_dir():
            files = sorted(d.glob("*.txt"), key=_num_key)
            riddell[f"rj_{d.name}"] = [str(f.relative_to(ROOT)) for f in files]
    theology: dict[str, list[str]] = {}
    for wid in THEOLOGY_WRITERS:
        files = sorted((ROOT / CORPUS_DIR).glob(f"{wid}_*.txt"), key=_num_key)
        theology[wid] = [str(f.relative_to(ROOT)) for f in files]
    return {"modern_everyday": riddell, "theology": theology}


def build() -> dict:
    rng = random.Random(SEED)
    pools = _pools()
    ai_files = [
        str(f.relative_to(ROOT)) for f in sorted((ROOT / CORPUS_DIR).glob(AI_GLOB), key=_num_key)
    ]
    files: dict[str, str] = {}
    writers: dict[str, dict] = {}
    trials: list[dict] = []

    for pool, by_writer in pools.items():
        eligible = {w: fs for w, fs in by_writer.items() if len(fs) >= PAST_PAPERS + 1}
        # Each writer's past papers are its first PAST_PAPERS files in order
        # (the earliest pieces, as a teacher's baseline would be); the rest
        # are its own new papers.
        for w, fs in eligible.items():
            past = fs[:PAST_PAPERS]
            rest = fs[PAST_PAPERS:]
            writers[w] = {
                "pool": pool,
                "split": _split(w),
                "name": THEOLOGY_WRITERS.get(w),
                "past": past,
            }
            for rel in past:
                files[rel] = _sha(rel)
            fresh = [r for r in rest if all(overlap(r, p) <= MAX_SHINGLE_OVERLAP for p in past)]
            for rel in rng.sample(fresh, min(OWN_PER_WRITER, len(fresh))):
                trials.append({"writer": w, "kind": "own", "paper": rel, "by": w})
                files[rel] = _sha(rel)
        for w in eligible:
            others = [o for o in eligible if o != w and _split(o) == _split(w)]
            # Papers the other writers did not use as past papers, so the same
            # text is never both someone's baseline and a trial. One paper per
            # other writer where there are enough writers; otherwise (the
            # small theology hold-out) several papers from the few there are.
            if len(others) >= OTHER_PER_WRITER:
                picks = [
                    (o, rng.choice(eligible[o][PAST_PAPERS:]))
                    for o in rng.sample(others, OTHER_PER_WRITER)
                ]
            else:
                pooled = [(o, rel) for o in others for rel in eligible[o][PAST_PAPERS:]]
                picks = rng.sample(pooled, min(OTHER_PER_WRITER, len(pooled)))
            for o, rel in picks:
                trials.append({"writer": w, "kind": "other", "paper": rel, "by": o})
                files[rel] = _sha(rel)
            if pool == "theology":
                hold = writers[w]["split"] == "holdout"
                ai_pool = [
                    a
                    for a in ai_files
                    if (int(re.search(r"(\d+)", Path(a).name).group(1)) >= AI_HOLDOUT_FROM) == hold
                ]
                for rel in rng.sample(ai_pool, min(AI_PER_WRITER, len(ai_pool))):
                    trials.append({"writer": w, "kind": "ai", "paper": rel, "by": "ai_claude"})
                    files[rel] = _sha(rel)

    return {
        "corpus": "proxy_bands_v1",
        "kind": "proxy_published_and_synthetic",
        "student_writing": False,
        "built_by": "validation/proxy_bands/build_manifest.py",
        "seed": SEED,
        "past_papers": PAST_PAPERS,
        "writers": writers,
        "trials": trials,
        "sha256": dict(sorted(files.items())),
    }


def main() -> None:
    manifest = build()
    OUT.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    kinds: dict[str, int] = {}
    for t in manifest["trials"]:
        kinds[t["kind"]] = kinds.get(t["kind"], 0) + 1
    print(f"wrote {OUT.relative_to(ROOT)}: {len(manifest['writers'])} writers, {kinds}")


if __name__ == "__main__":
    main()
