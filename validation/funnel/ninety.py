"""How close can the funnel get to 9 in 10? Rules in NINETY.md. Not student writing.

    .venv/bin/python -m validation.funnel.ninety dev     # building writers: ninety_dev.json
    .venv/bin/python -m validation.funnel.ninety final   # book authors, once: ninety_final.json

The version is the funnel's own (run.py, choices.json): letters, shapes, small
words and habits, class grid, plain mean. Only the cut-off changes: it is set
from the *other* writers' own papers in the same situation (length, past-paper
count, theme case, papers judged together), never from the writer being judged.
"""

from __future__ import annotations

import json
import math
import pickle
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations

import numpy as np

from validation.funnel.extract import HERE, ROOT
from validation.funnel.run import (
    BOOT,
    SEED,
    auc,
    content_gram,
    gram,
    habit_weights,
    pick,
    rel,
    small_word_rates,
    unit,
    wilson,
)

CHANNELS = ("letters", "shapes", "small_words", "habits")
NO_LETTERS = CHANNELS[1:]
N_OTHER, N_CLASS, REPS, JUDGED = 6, 24, 2, 3
CELLS = ("same", "different", "mixed", "impostor")
DEV = [("rj", 500, 3), ("rj", 500, 5), ("rj", 500, 8), ("rj", 1000, 3)] + [
    ("books", n, k) for n in (500, 1000, 2000) for k in (3, 5)
]
FINAL = [("final", n, k) for n in (500, 1000, 2000) for k in (3, 5)]


class Papers:
    """Every paper of one set at one length, with its likeness to any past papers."""

    def __init__(self, P: list[dict]) -> None:
        self.w = [p["writer"] for p in P]
        self.group = [p["set"] for p in P]
        self.work = [p["work"] for p in P]
        self.G = {"letters": gram([p["char"] for p in P]), "shapes": gram([p["masked"] for p in P])}
        self.G["topic"] = content_gram([p["text"] for p in P])
        ref = json.loads((ROOT / "original/data/pattern_distance_v1.json").read_text("utf-8"))
        z = (np.vstack([p["x"] for p in P]) - np.array(ref["mean"])) / np.array(ref["sd"])
        r = np.vstack([small_word_rates(p["text"]) for p in P])
        self.Z = {
            "habits": z * habit_weights(),
            "small_words": (r - r.mean(0)) / np.maximum(r.std(0), 1e-4),
        }
        self.U = {k: unit(v) for k, v in self.Z.items()}
        self.by = defaultdict(list)
        for i, w in enumerate(self.w):
            self.by[w].append(i)
        self.memo: dict = {}

    def like(self, ch: str, x: int, past: tuple) -> float:
        key = (ch, x, past)
        if key not in self.memo:
            q = list(past)
            if ch in self.G:
                g = self.G[ch]
                c = g[x, q].sum() / math.sqrt(max(g[np.ix_(q, q)].sum(), 1e-12))
                v = (c + g[x, q].max()) / 2
            else:
                v = self.U[ch][x] @ unit(self.Z[ch][q].mean(0))
            self.memo[key] = float(v)
        return self.memo[key]


def pasts(D: Papers, w: str, k: int, cell: str, rep: int) -> tuple[tuple, tuple] | None:
    """(past papers, up to 3 new papers) by one writer in one theme case."""
    mine, tag = D.by[w], f"{w}:{rep}"
    works = sorted({D.work[i] for i in mine if D.work[i]})
    if works:
        big = [b for b in works if sum(D.work[i] == b for i in mine) >= k + 1]
        if cell == "same":
            if not big:
                return None
            c = [i for i in mine if D.work[i] == pick(big, 2, tag)[rep % min(len(big), 2)]]
            c = pick(c, len(c), tag)
            return tuple(sorted(c[JUDGED:][:k] if len(c) >= k + JUDGED else c[-k:])), tuple(
                c[: min(JUDGED, len(c) - k)]
            )
        if len(works) < 2:
            return None
        if cell == "different":
            big = [b for b in works if sum(D.work[i] == b for i in mine) >= k]
            if not big:
                return None
            a = pick(big, len(big), tag)[0]
            new = pick([i for i in mine if D.work[i] != a], JUDGED, tag)
            return tuple(sorted(pick([i for i in mine if D.work[i] == a], k, tag))), tuple(new)
    new = tuple(pick(mine, JUDGED, tag))
    rest = [i for i in mine if i not in new]
    if len(rest) < k:
        return None
    if works or cell == "mixed":
        return tuple(sorted(pick(rest, k, tag))), new
    rest.sort(key=lambda i: D.G["topic"][list(new), i].sum(), reverse=cell == "same")
    return tuple(sorted(rest[:k])), new


def trials(D: Papers, k: int) -> list[dict]:
    ws = sorted(w for w, v in D.by.items() if len(v) >= k + 2)
    T = []
    for w in ws:
        g = D.group[D.by[w][0]]
        near = [o for o in ws if o != w and D.group[D.by[o][0]] == g]
        for rep in range(REPS):
            got = {c: pasts(D, w, k, c, rep) for c in CELLS[:3]}
            for cell, pn in got.items():
                if pn is None:
                    continue
                T.append(dict(w=w, by=w, cell=cell, past=pn[0], new=pn[1]))
                for o in pick(near, N_OTHER, f"other:{w}:{rep}"):
                    x = tuple(pick(D.by[o], JUDGED, f"{w}:{o}"))
                    T.append(dict(w=w, by=o, cell=cell, past=pn[0], new=x))
            pn = got["different"] or got["same"]
            if pn is None:
                continue
            q = pn[0]  # the writers whose papers sit closest in subject to these past papers
            top = {
                o: tuple(
                    sorted(D.by[o], key=lambda i, q=q: -D.G["topic"][i, list(q)].sum())[:JUDGED]
                )
                for o in near
            }
            for o in sorted(near, key=lambda o, q=q: -D.G["topic"][top[o][0], list(q)].sum())[
                :N_OTHER
            ]:
                T.append(dict(w=w, by=o, cell="impostor", past=q, new=top[o]))
    cp = {w: tuple(pick(D.by[w], k, "past")) for w in ws}
    cn = {w: pick([i for i in D.by[w] if i not in cp[w]], 2, "cohort") for w in ws}
    for t in T:
        g = D.group[D.by[t["w"]][0]]
        pool = [o for o in ws if o not in (t["w"], t["by"]) and D.group[D.by[o][0]] == g]
        cls = pick(pool, N_CLASS, f"class:{t['w']}")
        t["f"] = []
        for x in t["new"]:
            f = {}
            for ch in CHANNELS:
                raw = D.like(ch, x, t["past"])
                a = [D.like(ch, x, tuple(i for i in cp[o] if i != x)) for o in cls]
                b = [D.like(ch, i, t["past"]) for o in cls for i in cn[o] if i != x]
                f[ch] = (rel(raw, np.array(a)) + rel(raw, np.array(b))) / 2
            t["f"].append(f)
    return T


def judged(T: list[dict], cell: str, m: int, chans: tuple) -> tuple[list, list]:
    """[(writer, value)] for own and other papers, m judged together (their mean)."""
    own, other = [], []
    src = "different" if cell == "impostor" else cell
    for t in T:
        mine = t["by"] == t["w"]
        if t["cell"] != (src if mine else cell):
            continue
        s = [float(np.mean([f[c] for c in chans])) for f in t["f"]]
        for c in combinations(s, m):
            (own if mine else other).append((t["w"], float(np.mean(c))))
    return own, other


def rates(own: list, other: list) -> dict:
    """Cut for each writer = 5th percentile of everyone else's own papers in this case."""
    ws = sorted({w for w, _ in own + other})
    cut = {w: float(np.quantile([v for o, v in own if o != w], 0.05)) for w in ws}
    A, B = defaultdict(list), defaultdict(list)
    for w, v in own:
        A[w].append(v < cut[w])
    for w, v in other:
        B[w].append(v < cut[w])
    rng = np.random.default_rng(SEED)

    def ci(d: dict) -> list[float]:
        k = sorted(d)
        s = np.array([[sum(d[w]), len(d[w])] for w in k], float)
        z = s[rng.integers(0, len(k), (BOOT, len(k)))].sum(1)
        return [round(float(q), 4) for q in np.percentile(z[:, 0] / z[:, 1], (2.5, 97.5))]

    na, nb = sum(sum(v) for v in A.values()), sum(sum(v) for v in B.values())
    return dict(
        own=[na, len(own)],
        own_rate=round(na / len(own), 4),
        own_ci=ci(A),
        own_wilson=wilson(na, len(own)),
        own_writers=len(A),
        other=[nb, len(other)],
        catch=round(nb / len(other), 4),
        catch_ci=ci(B),
        other_writers=len(B),
        auc=round(auc([v for _, v in own], [v for _, v in other]), 3),
    )


def one(a: tuple) -> tuple[str, dict]:
    name, n, k = a
    P = pickle.loads((HERE / ("final.pkl" if name == "final" else "dev.pkl")).read_bytes())
    P = [p for p in P if p["n"] == n and (name == "final" or p["set"] == name)]
    T = trials(Papers(P), k)
    out: dict = {}
    for cell in CELLS:
        for m in (1, 2, 3):
            for arm, chans in (("funnel", CHANNELS), ("no_letters", NO_LETTERS)):
                own, other = judged(T, cell, m, chans)
                if own and other and len({w for w, _ in own}) > 5:
                    out[f"{cell}|{m}|{arm}"] = rates(own, other)
    return f"{name}|{n}|{k}", out


def main() -> None:
    which = sys.argv[1]
    if which == "final":
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "validation/funnel"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if dirty or (HERE / "ninety_final.json").exists():
            sys.exit("Commit the rules first; the final check runs once.")
    with ProcessPoolExecutor(4) as ex:
        res = dict(ex.map(one, DEV if which == "dev" else FINAL))
    (HERE / f"ninety_{which}.json").write_text(
        json.dumps(dict(student_writing=False, results=res), indent=1) + "\n", "utf-8"
    )
    for c, r in res.items():
        for k, v in r.items():
            if k.endswith("funnel"):
                print(
                    f"{c:14s} {k:20s} own {v['own_rate']:.1%} {v['own_ci']}"
                    f" n={v['own'][1]}/{v['own_writers']}w"
                    f"  catch {v['catch']:.1%} {v['catch_ci']}  auc {v['auc']}"
                    f"  | no letters {r[k.replace('funnel', 'no_letters')]['catch']:.1%}"
                )


if __name__ == "__main__":
    main()
