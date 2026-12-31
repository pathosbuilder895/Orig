"""Candidate rules for the class reading, on the PELIC open half only.

    python -m validation.real_writers.pelic_rules --pelic-dir D --records PATH.json --out PATH.json

Every line or weight is chosen with one whole section left out and applied to
that section (leave one section out). The objective on the training sections is
the smaller of the two rates (own papers not flagged, other writers' papers
flagged). Below the class reading's floors a trial keeps today's action. Texts
are read only to rebuild the trials and count diagnostics; nothing but counts,
rates and hashed ids is written.
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
from datetime import datetime
from pathlib import Path

import numpy as np

from original import class_reading as cr
from original.near_copies import ASK_TEACHER, shared_share, word_runs
from original.rule_d.core import word_count

from . import pelic
from .trials import metrics

KS = (0.0, 0.25, 0.5, 1.0)
SHIFTS = np.round(np.arange(-4.0, 4.0001, 0.05), 2)


def _rates(rs, flag):
    own = [not flag(r) for r in rs if r["kind"] == "own"]
    oth = [flag(r) for r in rs if r["kind"] == "other"]
    return (sum(own) / len(own) if own else 0.0), (sum(oth) / len(oth) if oth else 0.0)


def _best(rs, make, grid):
    best = None
    for g in grid:
        a, b = _rates(rs, make(g))
        key = (min(a, b), a + b)
        if best is None or key > best[0]:
            best = (key, g)
    return best[1]


def auc(rs, score):
    pos = [score(r) for r in rs if r["kind"] == "other"]
    neg = [score(r) for r in rs if r["kind"] == "own"]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def loso(rs, choose, apply):
    """Leave one section out: choose on the rest, flag the left-out section."""
    out = {}
    for sec in sorted({r["section"] for r in rs}):
        train = [r for r in rs if r["section"] != sec]
        g = choose(train)
        for r in rs:
            if r["section"] == sec:
                out[id(r)] = apply(r, g, train)
    return out


def _ready(r):
    return r["class_total"] is not None and r["class_verdict"] in ("like", "less_like", "cant_tell")


def run(records, words_for):
    today = {id(r): r["flagged"] for r in records}
    ready = [r for r in records if _ready(r)]
    for r in ready:
        r["_w"] = words_for[(r["kind"], r["claimed"], r["section"])]
    results = {}

    # a. the reading alone
    a = {id(r): r["class_verdict"] == "less_like" for r in ready}
    results["a"] = a

    # b. one shift of the lower line
    def low(r):
        return cr.lines_for(r["classmates"], r["_w"])[0]

    def make_b(s):
        return lambda r: bool(r["class_total"] < low(r) + s)

    b = loso(ready, lambda tr: _best(tr, make_b, SHIFTS), lambda r, s, tr: make_b(s)(r))
    results["b"] = b

    # c. total minus k times standardised deviation, one line
    def zdev(tr):
        d = [r["deviation_score"] for r in tr]
        return statistics.mean(d), statistics.pstdev(d) or 1.0

    for k in KS:

        def score_c(r, tr, k=k):
            m, sd = zdev(tr)
            return r["class_total"] - k * (r["deviation_score"] - m) / sd

        def choose(tr, k=k, score_c=score_c):
            vals = sorted({round(score_c(r, tr), 3) for r in tr})
            grid = [(x + y) / 2 for x, y in zip(vals, vals[1:], strict=False)]
            return _best(tr, lambda t: lambda r: bool(score_c(r, tr) < t), grid)

        results[f"c_k{k}"] = loso(ready, choose, lambda r, t, tr, sc=score_c: bool(sc(r, tr) < t))

    def report(flags, subset):
        rows = []
        for r in records:
            f = flags.get(id(r), today[id(r)]) if subset == "all" else flags.get(id(r))
            if subset == "ready" and id(r) not in flags:
                continue
            rows.append({**r, "flagged": f})
        m = metrics(rows)
        return {k: m[k] for k in ("own", "other", "meets_goal")}

    out = {name: {s: report(f, s) for s in ("ready", "all")} for name, f in results.items()}
    m, sd = (
        statistics.mean(r["deviation_score"] for r in ready),
        statistics.pstdev(r["deviation_score"] for r in ready),
    )
    out["auc_ready"] = {
        "class_total": auc(ready, lambda r: -r["class_total"]),
        "today_deviation": auc(ready, lambda r: r["deviation_score"]),
        **{
            f"c_k{k}": auc(
                ready, lambda r, k=k: -(r["class_total"] - k * (r["deviation_score"] - m) / sd)
            )
            for k in KS
        },
    }
    # d. "can't tell" kept as its own answer (rule a's three answers)
    ans = [r for r in ready if r["class_verdict"] != "cant_tell"]
    d_rows = [{**r, "flagged": r["class_verdict"] == "less_like"} for r in ans]
    md = metrics(d_rows)
    out["d_on_a"] = {
        "answered_own": sum(r["kind"] == "own" for r in ans),
        "answered_other": sum(r["kind"] == "other" for r in ans),
        "ready_own": sum(r["kind"] == "own" for r in ready),
        "ready_other": sum(r["kind"] == "other" for r in ready),
        "own": md["own"],
        "other": md["other"],
    }

    # d on b: both lines shifted by the training shift; between them, can't tell
    def three_b(r, s):
        lo, hi = cr.lines_for(r["classmates"], r["_w"])
        t = r["class_total"]
        return "less_like" if t < lo + s else "like" if t >= hi + s else "cant_tell"

    shift = loso(ready, lambda tr: _best(tr, make_b, SHIFTS), lambda r, s, tr: s)
    ans_b = [r for r in ready if three_b(r, shift[id(r)]) != "cant_tell"]
    mb = metrics([{**r, "flagged": bool(three_b(r, shift[id(r)]) == "less_like")} for r in ans_b])
    out["d_on_b"] = {
        "answered_own": sum(r["kind"] == "own" for r in ans_b),
        "answered_other": sum(r["kind"] == "other" for r in ans_b),
        "own": mb["own"],
        "other": mb["other"],
        "shifts_chosen": dict(collections.Counter(shift.values())),
    }
    return out


def diagnostics(records, texts, trials, question_stem, qtype):
    """Own papers the reading calls "less like" against the other ready own papers."""
    by_id = {t.answer_id: t for t in texts}
    sec_texts = collections.defaultdict(list)
    for t in texts:
        sec_texts[t.section].append(t)
    runs_of = {t.answer_id: word_runs(t.text) for t in texts}
    rows = []
    for r, tr in zip(records, trials, strict=True):
        if r["kind"] != "own" or not _ready(r):
            continue
        new = by_id[tr.new]
        past = [by_id[d] for d in tr.past]
        nr = runs_of[new.answer_id]
        stem = word_runs(question_stem.get(new.question, ""))
        others = [t for t in sec_texts[new.section] if t.student != new.student]
        count = collections.Counter(x for t in others for x in runs_of[t.answer_id])
        shared_many = sum(1 for x in nr if count[x] >= 3)
        in_stem = sum(1 for x in nr if x in stem)
        own4 = [*past, new]
        copied = sum(
            any(
                shared_share(runs_of[p.answer_id], runs_of[q.answer_id]) >= ASK_TEACHER
                for q in own4
                if q is not p
            )
            for p in past
        )
        types = [qtype.get(p.question) for p in past]
        rows.append(
            {
                "wrong": r["class_verdict"] == "less_like",
                "days": (_day(new.date) - _day(past[-1].date)).days,
                "same_type": qtype.get(new.question) in types,
                "prompt_share": (shared_many + in_stem) / max(len(nr), 1),
                "length_ratio": new.words / statistics.median(p.words for p in past),
                "past_near_copied": copied,
            }
        )

    def side(rs):
        if not rs:
            return {"n": 0}
        return {
            "n": len(rs),
            "days_median": statistics.median(x["days"] for x in rs),
            "days_over_60_share": sum(x["days"] > 60 for x in rs) / len(rs),
            "same_question_type_share": sum(x["same_type"] for x in rs) / len(rs),
            "prompt_or_shared_runs_median": round(
                statistics.median(x["prompt_share"] for x in rs), 3
            ),
            "prompt_or_shared_runs_over_10pct_share": sum(x["prompt_share"] > 0.10 for x in rs)
            / len(rs),
            "length_ratio_median": round(statistics.median(x["length_ratio"] for x in rs), 2),
            "new_shorter_by_half_share": sum(x["length_ratio"] < 0.67 for x in rs) / len(rs),
            "new_longer_by_half_share": sum(x["length_ratio"] > 1.5 for x in rs) / len(rs),
            "any_past_near_copied_share": sum(x["past_near_copied"] > 0 for x in rs) / len(rs),
            "past_near_copied_mean": round(statistics.mean(x["past_near_copied"] for x in rs), 2),
        }

    return {
        "less_like": side([x for x in rows if x["wrong"]]),
        "rest": side([x for x in rows if not x["wrong"]]),
        "course_level": "always the same: a class section has one level",
    }


def _day(s):
    return datetime.fromisoformat(s.strip()[:19].replace("/", "-"))


def more_past(base, more):
    """Same students, 3 past papers against 4 or 5: the two rates under rule a and today."""
    key = lambda r: (r["kind"], r["claimed"], r["section"])  # noqa: E731
    have = {key(r) for r in more}
    b = [r for r in base if key(r) in have]
    out = {}
    for name, rs in (("past3", b), ("more", more)):
        ra = [{**r, "flagged": r["class_verdict"] == "less_like"} for r in rs if _ready(r)]
        out[name] = {
            "today": {k: metrics(rs)[k] for k in ("own", "other")},
            "rule_a_ready": {k: metrics(ra)[k] for k in ("own", "other")},
            "class_reading": dict(
                collections.Counter((r["kind"], r["class_verdict"]) for r in rs).items()
            ),
        }
        out[name]["class_reading"] = {
            f"{k[0]}:{k[1]}": v for k, v in out[name]["class_reading"].items()
        }
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--pelic-dir", required=True)
    p.add_argument("--records", required=True)
    p.add_argument("--more", nargs="*", default=[])
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)
    folder = Path(args.pelic_dir)
    texts, _ = pelic.load_texts(folder)
    texts, _ = pelic.drop_near_copies(texts)
    trials, _ = pelic.build_trials(texts)
    records = json.loads(Path(args.records).read_text())["records"]
    if len(records) != len(trials):
        raise SystemExit("records do not match the rebuilt trials")
    by_id = {t.answer_id: t for t in texts}
    words_for = {}
    for r, t in zip(records, trials, strict=True):
        if pelic_run_hid(t.claimed) != r["claimed"]:
            raise SystemExit("records are in a different order from the rebuilt trials")
        new_w = word_count(by_id[t.new].text)
        past_w = float(np.median([word_count(by_id[d].text) for d in t.past]))
        words_for[(r["kind"], r["claimed"], r["section"])] = min(new_w, past_w)
    q = {row["question_id"]: row for row in pelic._rows(folder, "question")}
    stem = {k: v["stem"] for k, v in q.items()}
    qtype = {k: v["question_type_id"] for k, v in q.items()}
    report = {
        "source": args.records,
        "rules": run(records, words_for),
        "why_own_less_like": diagnostics(records, texts, trials, stem, qtype),
        "more_past_papers": {
            Path(m).name: more_past(records, json.loads(Path(m).read_text())["records"])
            for m in args.more
        },
    }
    for r in records:
        r.pop("_w", None)
    Path(args.out).write_text(json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8")
    return report


def pelic_run_hid(x):
    from .pelic_run import hid

    return hid(x)


if __name__ == "__main__":
    main()
