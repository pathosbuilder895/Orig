"""Longer papers, and writers no writer-recognition study here has read (NINETY.md).

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.funnel.books dev --jobs 4
    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.funnel.books final --jobs 4

Writes validation/funnel/{dev,final}.pkl (not committed). ``final`` holds the
book authors of validation/habit_accuracy/corpus_fresh8 to 12: measured here,
not read by ninety.py until its rules are committed. Not student writing.
"""

from __future__ import annotations

import argparse
import json
import pickle
import re
import unicodedata
from concurrent.futures import ProcessPoolExecutor

from validation.funnel.extract import HERE, MIN_WORDS, RJ, V, _one, first_words, is_check

LENGTHS = (500, 1000, 2000)
#: Folder names that are another book by an author already in the set.
SAME = {"babbitt_lewis": "lewis"}


def plain(text: str) -> str:
    """One way of typing everything, so an edition's house style cannot name the author."""
    t = text.translate(
        str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "_": "", "=": ""})
    )
    t = re.sub(r"\s*(?:\u2014|\u2013|--+)\s*", " -- ", t)
    t = re.sub(r"\[[^\]\n]{0,300}\]", "", t)  # page marks, side notes, illustrations
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    keep = [
        " ".join(b.split())
        for b in re.split(r"\n\s*\n", t)
        if len(b.split()) > 6  # chapter headings and page furniture
    ]
    return "\n\n".join(keep)


def dev_texts() -> list[dict]:
    out = []
    for d in sorted((RJ / "baselines").iterdir()):
        fs = [plain(f.read_text("utf-8")) for f in sorted(d.glob("*.txt"))]
        s = "check" if is_check(d.name) else "build"
        ok = [t for t in fs if len(t.split()) >= MIN_WORDS]
        for i, t in enumerate(ok):
            out.append(dict(set="rj", half=s, writer=d.name, work=None, n=500, id=i, text=t))
        for i in range(0, len(ok) - 1, 2):
            t = ok[i] + "\n\n" + ok[i + 1]
            out.append(dict(set="rj", half=s, writer=d.name, work=None, n=1000, id=i, text=t))
    src = []
    m = json.loads((V / "pan20_cross_fandom/manifest.json").read_text("utf-8"))
    for e in m["entries"]:
        p = V / "pan20_cross_fandom/corpus" / e["filename"]
        src.append(("fandom", e["author_id"], e["prompt"], p))
    m = json.loads((V / "public_authors/cross_work_manifest.json").read_text("utf-8"))
    for e in m["entries"]:
        if int(re.findall(r"(\d+)\.txt", e["filename"])[0]) % 2:
            p = V / "public_authors/cross_work_corpus" / e["filename"]
            src.append(("books", e["author_id"], e["work_id"], p))
    for p in sorted((V / "genre_2026-08/corpus").glob("*/*.txt")):
        src.append(("books", p.parent.name, p.stem.rsplit("_", 1)[0], p))
    return out + cut(src)


def final_texts() -> list[dict]:
    src = []
    for p in sorted((V / "habit_accuracy").glob("corpus_fresh*/*/*/*.txt")):
        work = p.parent.name
        w = SAME.get(work, re.sub(r"\d+$", "", work))
        src.append((p.parents[1].name, w, work, p))
    return cut(src)


def cut(src: list[tuple]) -> list[dict]:
    out = []
    for s, w, work, p in src:
        t = plain(p.read_text("utf-8"))
        for n in LENGTHS:
            if len(t.split()) >= 0.9 * n:
                out.append(
                    dict(
                        set=s,
                        writer=w,
                        work=work,
                        n=n,
                        id=f"{work}/{p.stem}",
                        text=first_words(t, n),
                    )
                )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=("dev", "final"))
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    P = dev_texts() if a.which == "dev" else final_texts()
    with ProcessPoolExecutor(a.jobs) as ex:
        for k, (p, r) in enumerate(
            zip(P, ex.map(_one, [p["text"] for p in P], chunksize=4), strict=True)
        ):
            p["x"], p["char"], p["masked"] = r
            if k % 100 == 0:
                print(f"{k}/{len(P)}", flush=True)
    with (HERE / f"{a.which}.pkl").open("wb") as f:
        pickle.dump(P, f)
    print("done", len(P))


if __name__ == "__main__":
    main()
