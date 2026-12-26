"""Today's flag against CLASS_READING_ACTION=on, from one pelic_run result file.

    python -m validation.real_writers.pelic_compare PATH.json

Prints JSON: both readings' rates on all trials and on trials with 8 or more
classmates, the gain in other writers caught and the change in own papers left
alone with 95% intervals resampling students (paired: each resample takes a
student's trials under both readings), the AUC of the class total and of today's
deviation score, and the "better than today" verdict fixed in README_pelic.md.
"""

from __future__ import annotations

import collections
import json
import sys

import numpy as np

from .trials import RESAMPLES, metrics

MAX_OWN_DROP = 0.05


def _rates(rows, key):
    own = [not r[key] for r in rows if r["kind"] == "own" and r[key] is not None]
    oth = [r[key] for r in rows if r["kind"] == "other" and r[key] is not None]
    return np.mean(own) if own else np.nan, np.mean(oth) if oth else np.nan


def paired(rows):
    """95% intervals of (switch - today) for own left alone and other caught."""
    by = collections.defaultdict(list)
    for r in rows:
        by[r["claimed"]].append(r)
    students = sorted(by)
    rng = np.random.default_rng(0)
    d_own, d_oth = [], []
    for _ in range(RESAMPLES):
        pick = [r for i in rng.integers(len(students), size=len(students)) for r in by[students[i]]]
        to, tt = _rates(pick, "flagged")
        so, st = _rates(pick, "switch_flagged")
        d_own.append(so - to)
        d_oth.append(st - tt)
    to, tt = _rates(rows, "flagged")
    so, st = _rates(rows, "switch_flagged")

    def iv(x):
        x = np.array(x)
        x = x[~np.isnan(x)]
        return [float(v) for v in np.percentile(x, [2.5, 97.5])]

    return {
        "own_left_alone_change": float(so - to),
        "own_left_alone_change_interval": iv(d_own),
        "other_caught_gain": float(st - tt),
        "other_caught_gain_interval": iv(d_oth),
    }


def auc(rows, score):
    pos = [score(r) for r in rows if r["kind"] == "other" and score(r) is not None]
    neg = [score(r) for r in rows if r["kind"] == "own" and score(r) is not None]
    if not pos or not neg:
        return None
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def compare(records):
    out = {}
    for name, rows in (
        ("all", records),
        ("classmates_8_or_more", [r for r in records if r["classmates"] >= 8]),
    ):
        sw = [{**r, "flagged": r["switch_flagged"]} for r in rows]
        today, switch = metrics(rows), metrics(sw)
        gain = paired(rows)
        out[name] = {
            "today": {k: today[k] for k in ("own", "other")},
            "switch": {k: switch[k] for k in ("own", "other")},
            "switch_meets_90_90": switch["meets_goal"],
            **gain,
            "better_than_today": bool(
                gain["other_caught_gain_interval"][0] > 0
                and gain["own_left_alone_change"] >= -MAX_OWN_DROP
            ),
            "auc_class_total": auc(
                rows, lambda r: None if r["class_total"] is None else -r["class_total"]
            ),
            "auc_today_deviation": auc(rows, lambda r: r["deviation_score"]),
        }
    return out


if __name__ == "__main__":
    report = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps(compare(report["records"]), indent=1))
