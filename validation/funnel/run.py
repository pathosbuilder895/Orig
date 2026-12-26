"""The writer funnel, scored (design and rules in README.md, fixed first).

    .venv/bin/python -m validation.funnel.run build   # choices.json, build writers only
    .venv/bin/python -m validation.funnel.run check   # report.json, needs choices.json committed

Not student writing.
"""

from __future__ import annotations

import hashlib
import json
import math
import pickle
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from original.constants import ALL_FEATURE_CODES as CODES
from original.constants import FEATURE_TIER
from original.rule_d.textprofile import FUNCTION_WORDS
from validation.funnel.extract import HERE, OUT, ROOT
from validation.scoring_variants.run import PILOT_ENV, env, wilson

CHOICES, REPORT = HERE / "choices.json", HERE / "report.json"
SEED, BOOT = 20261222, 2000
N_NEW, N_CLASS = 6, 24
CHANNELS = (
    "letters",
    "shapes",
    "small_words",
    "habits",
    "surface",
    "discourse",
    "rhetoric",
)
PATTERN_SIDE = ("letters", "shapes", "small_words")
COMBOS = {
    "letters+shapes+habits": ("letters", "shapes", "habits"),
    "letters+shapes+small_words+habits": ("letters", "shapes", "small_words", "habits"),
    "letters+shapes": ("letters", "shapes"),
    "letters+shapes+small_words": ("letters", "shapes", "small_words"),
}
READINGS = ("raw", "class", "grid")
FAMILY = {
    "surface": {1, 4, 5, 6, 11, 14, 15},
    "discourse": {2, 8, 9, 12, 13},
    "rhetoric": {3, 7, 10, 16},
}
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")


def h(s: str) -> int:
    return int(hashlib.sha256(s.encode()).hexdigest(), 16)


def pick(items, n: int, tag: str) -> list:
    return sorted(items, key=lambda i: h(f"{tag}:{i}"))[:n]


# ------------------------------------------------------------ likeness --
def unit(a: np.ndarray) -> np.ndarray:
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def gram(profiles: list[dict]) -> np.ndarray:
    from scipy.sparse import csr_matrix

    r, c, v = [], [], []
    for i, p in enumerate(profiles):
        r += [i] * len(p)
        c += list(p)
        v += list(p.values())
    m = csr_matrix((v, (r, c)), shape=(len(profiles), max(c) + 1))
    return np.asarray((m @ m.T).todense())


def content_gram(texts: list[str]) -> np.ndarray:
    fw = set(FUNCTION_WORDS)
    docs = [Counter(w for w in WORD.findall(t.lower()) if w not in fw) for t in texts]
    df = Counter(w for d in docs for w in d)
    vocab = {w: i for i, w in enumerate(sorted(df))}
    n = len(docs)
    prof = []
    for d in docs:
        p = {
            vocab[w]: (1 + math.log(k)) * (math.log((1 + n) / (1 + df[w])) + 1)
            for w, k in d.items()
        }
        s = math.sqrt(sum(x * x for x in p.values()))
        prof.append({k: x / s for k, x in p.items()})
    return gram(prof)


def small_word_rates(text: str) -> np.ndarray:
    ws = WORD.findall(text.lower())
    c = Counter(ws)
    return np.array([c[w] / max(len(ws), 1) for w in FUNCTION_WORDS])


def habit_weights() -> np.ndarray:
    from original.constants import TIER_WEIGHTS
    from original.evidence import feature_info
    from original.steady_habits import steadiness_factor

    info = feature_info()
    keep = np.array([info[c]["kind"] == "measured" for c in CODES], float)
    tw = np.array([float(TIER_WEIGHTS.get(FEATURE_TIER[c], 1.0)) for c in CODES])
    return keep * tw * np.asarray(steadiness_factor(), float)


class Data:
    """All papers with everything needed to read a likeness fast."""

    def __init__(self) -> None:
        with OUT.open("rb") as f:
            self.P = pickle.load(f)
        P = self.P
        self.set = np.array([p["set"] for p in P])
        self.writer = np.array([p["writer"] for p in P])
        self.theme = [p["theme"] for p in P]
        self.G = {"letters": gram([p["char"] for p in P]), "shapes": gram([p["masked"] for p in P])}
        ref = json.loads((ROOT / "original/data/pattern_distance_v1.json").read_text("utf-8"))
        self.X = np.vstack([p["x"] for p in P])
        z = (self.X - np.array(ref["mean"])) / np.array(ref["sd"])
        w = habit_weights()
        tier = np.array([FEATURE_TIER[c] for c in CODES])
        self.Z = {"habits": z * w}
        for fam, ts in FAMILY.items():
            self.Z[fam] = z * w * np.isin(tier, list(ts))
        r = np.vstack([small_word_rates(p["text"]) for p in P])
        b = r[self.set == "build"]
        self.Z["small_words"] = (r - b.mean(0)) / np.maximum(b.std(0), 1e-4)
        self.topic = {}
        for s in ("build", "check"):
            ix = np.where(self.set == s)[0]
            self.topic[s] = (ix, content_gram([P[i]["text"] for i in ix]))
        self.by = defaultdict(list)
        for i, p in enumerate(P):
            self.by[(p["set"], p["writer"])].append(i)

    def like(self, ch: str, x: int, past: tuple) -> float:
        q = list(past)
        if ch in self.G:
            g = self.G[ch]
            cen = g[x, q].sum() / math.sqrt(max(g[np.ix_(q, q)].sum(), 1e-12))
            return float((cen + g[x, q].max()) / 2)
        z = self.Z[ch]
        return float(unit(z[x]) @ unit(z[q].mean(0)))


# -------------------------------------------------------------- trials --
def trials(D: Data, s: str) -> list[dict]:
    """One row per (claimed writer, new paper, theme cell)."""
    out = []
    if s in ("build", "check"):
        ix, tg = D.topic[s]
        pos = {i: k for k, i in enumerate(ix)}
        ws = [w for (q, w), v in D.by.items() if q == s and len(v) >= 5]

        def past(w, x, cell):
            c = [i for i in D.by[(s, w)] if i != x]
            c.sort(key=lambda i: tg[pos[x], pos[i]], reverse=cell == "same")
            return tuple(sorted(c[:3]))

        new = {w: pick(D.by[(s, w)], N_NEW, "new") for w in ws}
        cells = ("same", "other_theme")
    elif s == "prompt":
        ws = [w for (q, w) in D.by if q == "prompt" and len(_rj(D, w)) >= 3]
        new = {w: D.by[("prompt", w)] for w in ws}
        cells = ("other_theme",)

        def past(w, x, cell):
            return tuple(pick(_rj(D, w), 3, "past"))

    else:
        ws = [w for (q, w) in D.by if q == s]
        k = 2 if s == "fandom" else 3
        new = {w: pick(D.by[(s, w)], N_NEW, "new") for w in ws}
        cells = ("same", "other_theme")

        def past(w, x, cell):
            mine = D.by[(s, w)]
            if D.writer[x] == w:
                t = D.theme[x]
                c = [i for i in mine if i != x and (D.theme[i] == t) == (cell == "same")]
            else:  # another writer's paper shares no theme label; take one theme at random
                c = [i for i in mine]
            one = pick({D.theme[i] for i in c}, 1, f"{w}:{x}")[0]
            return tuple(pick([i for i in c if D.theme[i] == one], k, f"{w}:{x}"))

    for w in sorted(ws):
        others = pick([o for o in ws if o != w], N_NEW, f"other:{w}")
        if s == "prompt":
            others = [o for o in ws if o != w]
        for cell in cells:
            for x in new[w]:
                out.append(dict(w=w, x=x, by=w, kind="own", cell=cell, past=past(w, x, cell)))
            for o in others:
                x = pick(new[o], 1, f"{w}:{o}")[0]
                out.append(dict(w=w, x=x, by=o, kind="other", cell=cell, past=past(w, x, cell)))
    cls_past = {w: past_fixed(D, s, w) for w in ws}
    for t in out:
        pool = [o for o in ws if o not in (t["w"], t["by"])]
        t["outsider"] = pick(pool, N_CLASS, f"class:{t['w']}")
        inc = t["outsider"]
        if t["kind"] == "other":
            inc = ([t["by"]] + t["outsider"])[: max(len(t["outsider"]), 5)]
        t["insider"] = inc
    for t in out:
        for c in ("outsider", "insider"):
            t[c] = [
                (tuple(i for i in cls_past[o] if i != t["x"]), cls_new(D, s, o, cls_past[o]))
                for o in t[c]
            ]
    return out


def _rj(D: Data, w: str) -> list[int]:
    return D.by.get(("build", w), []) + D.by.get(("check", w), [])


def past_fixed(D: Data, s: str, w: str) -> tuple:
    src = _rj(D, w) if s == "prompt" else D.by[(s, w)]
    return tuple(pick(src, 2 if s == "fandom" else 3, "past"))


def cls_new(D: Data, s: str, w: str, past: tuple) -> int:
    if s == "prompt":
        return D.by[("prompt", w)][0]
    return pick([i for i in D.by[(s, w)] if i not in past], 1, "cohort")[0]


# ------------------------------------------------------------- scoring --
def rel(v: float, o: np.ndarray) -> float:
    return float((v - o.mean()) / (o.std() + 1e-9))


def readings(D: Data, ch: str, x: int, past: tuple, cls: list, memo: dict) -> tuple:
    def lk(a, b):
        k = (ch, a, b)
        if k not in memo:
            memo[k] = D.like(ch, a, b)
        return memo[k]

    raw = lk(x, past)
    t = rel(raw, np.array([lk(x, c[0]) for c in cls]))
    z = rel(raw, np.array([lk(c[1], past) for c in cls if c[1] != x]))
    return raw, t, (t + z) / 2


def score_all(D: Data, T: list[dict]) -> None:
    memo: dict = {}
    for t in T:
        for who in ("outsider", "insider"):
            t[f"s_{who}"] = {
                ch: readings(D, ch, t["x"], t["past"], t[who], memo) for ch in CHANNELS
            }
        if len(t["past"]) >= 3:
            t["self"] = [
                {
                    ch: readings(
                        D, ch, p, tuple(q for q in t["past"] if q != p), t["outsider"], memo
                    )
                    for ch in CHANNELS
                }
                for p in t["past"]
            ]
    product(D, T)


def product(D: Data, T: list[dict]) -> None:
    """Today's deviation_score and the shipped pattern distance, from score()."""
    from original.quantum import scoring as qs
    from original.quantum.state import BaselineSample, StudentState

    with env(**{**PILOT_ENV, "PATTERN_DISTANCE": "shadow"}):
        cfg = qs.ScoringConfig.from_env()
        for k, t in enumerate(T):
            st = StudentState(student_id=f"funnel:{k}")
            for j, i in enumerate(t["past"]):
                st.add_sample(
                    BaselineSample(
                        text="",
                        vector=D.X[i],
                        provenance="verified",
                        auth_weight=1.0,
                        assignment=f"a{j}",
                    )
                )
            x = D.X[t["x"]]
            r = qs.score(
                state=st,
                submission_vector=x,
                feature_dict={c: float(v) for c, v in zip(CODES, x, strict=True)},
                n_tokens=len(D.P[t["x"]]["text"].split()),
                scoring_config=cfg,
            )
            t["today"] = -float(r.authorship.deviation_score)
            t["today_action"] = r.recommendation.action
            pd = getattr(r, "pattern_distance", None)
            t["pattern"] = None if pd is None else -float(pd)


def fused(s: dict, chans, reading: str, scale: dict) -> float:
    k = READINGS.index(reading)
    if reading == "raw":
        return float(np.mean([(s[c][0] - scale[c][0]) / scale[c][1] for c in chans]))
    return float(np.mean([s[c][k] for c in chans]))


# --------------------------------------------------------------- stats --
def auc(own, other) -> float:
    a, b = np.asarray(own)[:, None], np.asarray(other)[None, :]
    return float(((a > b).sum() + 0.5 * (a == b).sum()) / (a.size * b.size))


def boot(T: list[dict], fn, seed: int = SEED) -> list[float]:
    """95% interval of fn(rows), claimed writers resampled."""
    by = defaultdict(list)
    for t in T:
        by[t["w"]].append(t)
    ws = sorted(by)
    rng = np.random.default_rng(seed)
    v = [fn([t for i in rng.integers(0, len(ws), len(ws)) for t in by[ws[i]]]) for _ in range(BOOT)]
    return [round(float(np.percentile(v, q)), 3) for q in (2.5, 97.5)]


def auc_of(rows, get) -> float:
    return auc(
        [get(t) for t in rows if t["kind"] == "own"], [get(t) for t in rows if t["kind"] == "other"]
    )


def catch_at_5(rows, get) -> float:
    """Descriptive: other papers below the value that 5% of these own papers sit below."""
    cut = np.quantile([get(t) for t in rows if t["kind"] == "own"], 0.05)
    return float(np.mean([get(t) < cut for t in rows if t["kind"] == "other"]))


# -------------------------------------------------------------- funnel --
def sides(s: dict, c: dict) -> tuple[float, float]:
    pats = [k for k in COMBOS[c["combo"]] if k in PATTERN_SIDE]
    return fused(s, pats, c["reading"], c["scale"]), fused(s, ("habits",), c["reading"], c["scale"])


def total(t: dict, c: dict, who: str = "outsider") -> float:
    return fused(t[f"s_{who}"], COMBOS[c["combo"]], c["reading"], c["scale"])


def self_check(t: dict, c: dict) -> float | None:
    if "self" not in t:
        return None
    return float(
        np.mean([fused(s, COMBOS[c["combo"]], c["reading"], c["scale"]) for s in t["self"]])
    )


def answer(t: dict, c: dict, who: str = "outsider") -> str:
    sc = self_check(t, c)
    if c["floor"] is not None and sc is not None and sc < c["floor"]:
        return "cant_tell"
    v = total(t, c, who)
    a, b = sides(t[f"s_{who}"], c)
    if v < c["cut_different"] and a < c["side_mean"][0] and b < c["side_mean"][1]:
        return "different"
    return "like" if v > c["cut_like"] else "cant_tell"


def set_cut(rows: list[dict], c: dict) -> None:
    """Cut points on the rows given (build, far cell), after steps 2 and 4."""
    own = [t for t in rows if t["kind"] == "own"]
    c["side_mean"] = [float(np.mean([sides(t["s_outsider"], c)[k] for t in own])) for k in (0, 1)]
    allowed = int(0.05 * len(own) + 1e-9)
    c["cut_like"] = float(np.quantile([total(t, c) for t in rows if t["kind"] == "other"], 0.90))
    vals = sorted(total(t, c) for t in own)
    c["cut_different"] = vals[0]
    for v in vals:
        c["cut_different"] = v
        if sum(answer(t, c) == "different" for t in own) > allowed:
            break
        good = v
    c["cut_different"] = good


def tally(rows: list[dict], c: dict, who: str = "outsider") -> dict:
    out = {}
    for kind in ("own", "other"):
        a = Counter(answer(t, c, who) for t in rows if t["kind"] == kind)
        n = sum(a.values())
        out[kind] = {"n": n} | {
            k: {"count": a[k], "rate": round(a[k] / n, 4), "wilson95": wilson(a[k], n)}
            for k in ("like", "cant_tell", "different")
        }
    return out


def describe(rows: list[dict], c: dict) -> dict:
    """Every channel and reading, the total and the product arms, on one cell."""
    out = {"writers": len({t["w"] for t in rows}), "channels": {}}
    for ch in CHANNELS:
        out["channels"][ch] = {
            r: round(auc_of(rows, lambda t, ch=ch, k=k: t["s_outsider"][ch][k]), 3)
            for k, r in enumerate(READINGS)
        }
    arms = {"funnel": lambda t: total(t, c), "today": lambda t: t["today"]}
    if all(t["pattern"] is not None for t in rows):
        arms["pattern"] = lambda t: t["pattern"]
    out["arms"] = {
        n: dict(
            auc=round(auc_of(rows, f), 3),
            auc95=boot(rows, lambda r, f=f: auc_of(r, f)),
            catch_at_5=round(catch_at_5(rows, f), 3),
        )
        for n, f in arms.items()
    }
    for n in ("today", "pattern"):
        if n in arms:
            f = arms[n]
            out[f"gain_over_{n}"] = dict(
                auc=round(auc_of(rows, arms["funnel"]) - auc_of(rows, f), 3),
                ci95=boot(rows, lambda r, f=f: auc_of(r, arms["funnel"]) - auc_of(r, f)),
            )
    act = {}
    for kind in ("own", "other"):
        v = [
            t["today_action"] in ("schedule_conversation", "escalate")
            for t in rows
            if t["kind"] == kind
        ]
        act[kind] = round(float(np.mean(v)), 4)
    out["today_flagged_at_product_cut"] = act
    out["funnel"] = tally(rows, c)
    out["funnel_author_in_class"] = tally(rows, c, "insider")
    return out


def theme_cost(T: list[dict], c: dict) -> dict:
    """Same-theme minus other-theme AUC inside each method."""
    arms = {"funnel": lambda t: total(t, c), "today": lambda t: t["today"]}
    if all(t["pattern"] is not None for t in T):
        arms["pattern"] = lambda t: t["pattern"]

    def d(rows, f):
        return auc_of([t for t in rows if t["cell"] == "same"], f) - auc_of(
            [t for t in rows if t["cell"] == "other_theme"], f
        )

    return {
        n: dict(auc=round(d(T, f), 3), ci95=boot(T, lambda r, f=f: d(r, f)))
        for n, f in arms.items()
    }


# -------------------------------------------------------------- phases --
def cell(T, name):
    return [t for t in T if t["cell"] == name]


def hard(T):
    """Worst case: the student's own paper is off theme, the other writer's is on theme."""
    return [t for t in T if (t["kind"] == "own") == (t["cell"] == "other_theme")]


def run_set(args: tuple[str, dict]) -> dict:
    s, c = args
    D = Data()
    T = trials(D, s)
    score_all(D, T)
    cells = sorted({t["cell"] for t in T})
    out = {n: describe(cell(T, n), c) for n in cells}
    if len(cells) == 2:
        out["theme_cost"] = theme_cost(T, c)
        out["hard"] = describe(hard(T), c)
    return out


def build() -> None:
    D = Data()
    T = trials(D, "build")
    score_all(D, T)
    far = cell(T, "other_theme")
    scale = {}
    for ch in CHANNELS:
        v = np.array([t["s_outsider"][ch][0] for t in far])
        scale[ch] = [float(v.mean()), float(v.std())]
    grid = {}
    for combo in COMBOS:
        for r in READINGS:
            c = dict(combo=combo, reading=r, scale=scale)
            grid[f"{combo} | {r}"] = round(auc_of(far, lambda t, c=c: total(t, c)), 4)
    best = max(grid, key=grid.get)
    combo, reading = best.split(" | ")
    base = dict(combo=combo, reading=reading, scale=scale)
    sc = [self_check(t, base) for t in far if t["kind"] == "own"]
    opts = {}
    for name, floor in (
        ("none", None),
        ("p10", float(np.quantile(sc, 0.10))),
        ("p20", float(np.quantile(sc, 0.20))),
    ):
        c = {**base, "floor": floor}
        set_cut(far, c)
        opts[name] = (tally(far, c)["other"]["different"]["rate"], c)
    pickf = max(opts, key=lambda k: opts[k][0])
    c = opts[pickf][1]
    out = dict(
        student_writing=False,
        writers="build",
        auc_grid=grid,
        floor_options={k: v[0] for k, v in opts.items()},
        floor_choice=pickf,
        choice=c,
        same=describe(cell(T, "same"), c),
        other_theme=describe(far, c),
        hard=describe(hard(T), c),
        theme_cost=theme_cost(T, c),
    )
    CHOICES.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("auc_grid", "floor_options")}, indent=1))


def check() -> None:
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "validation/funnel"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if dirty:
        raise SystemExit(f"commit the design, the code and choices.json first:\n{dirty}")
    c = json.loads(CHOICES.read_text(encoding="utf-8"))["choice"]
    names = ("check", "fandom", "works", "prompt")
    with ProcessPoolExecutor(4) as ex:
        res = ex.map(run_set, [(s, c) for s in names])
        out = dict(student_writing=False, choice=c, sets=dict(zip(names, res, strict=True)))
    far, near = out["sets"]["check"]["other_theme"], out["sets"]["check"]["same"]
    legs = {
        "own_at_most_5pct": far["funnel"]["own"]["different"]["rate"] <= 0.05,
        "other_at_least_50pct": far["funnel"]["other"]["different"]["rate"] >= 0.50,
        "beats_pattern": far["gain_over_pattern"]["ci95"][0] > 0,
        "near_cell_holds": near["funnel"]["own"]["different"]["rate"] <= 0.05
        and near["funnel"]["other"]["different"]["rate"] >= 0.50,
    }
    out["verdict"] = dict(legs=legs, passed=all(legs.values()))
    REPORT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out["verdict"], indent=1))


if __name__ == "__main__":
    {"build": build, "check": check}[sys.argv[1]]()
