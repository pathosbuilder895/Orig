"""Score PELIC writing classes on the pilot path, nothing tuned (README_pelic.md).

    python -m validation.real_writers.pelic_run --pelic-dir D --out PATH.json [--jobs J]

Three readings per trial, all from one scoring call and one class reading:
today's action, the action with CLASS_READING_ACTION=on under the coded
``verdict`` rule (the product's own ``action_rule`` and ``move_action``), and the
class reading's own three answers. Only half 0 of the sections is scored. The
output holds counts, rates and salted hashed ids only, never text.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import sys
import tempfile
import time
import warnings
from pathlib import Path

from . import pelic
from .run import (
    FLAGGED,
    PILOT,
    _commit,
    _indexed,
    _measure,
    _pool,
    _quiet_matmul,
    caller_env,
)
from .trials import metrics


def hid(x: str) -> str:
    return hashlib.sha256(f"{pelic.SALT}:id:{x}".encode()).hexdigest()[:12]


def reading(trial: pelic.PTrial, papers: dict) -> tuple:
    """(total, verdict, classmates, words) as the product reads it."""
    from original import class_reading as cr

    used = [trial.new, *trial.past, *(d for m in trial.mates for d in m)]
    failed = [papers[d] for d in used if isinstance(papers[d], str)]
    if failed:
        return None, failed[0], len(trial.mates), None
    new = papers[trial.new]
    past = [papers[d] for d in trial.past]
    mates = [[papers[d] for d in m] for m in trial.mates]
    with warnings.catch_warnings():
        _quiet_matmul()
        r = cr.read(new, past, mates)
    if not math.isfinite(r.total):
        return None, "not_finite", len(mates), r.words
    if (
        new.words < cr.MIN_NEW_WORDS
        or len(mates) < cr.MIN_CLASSMATES
        or len(past) < cr.MIN_PAST_PAPERS
    ):
        return r.total, "inconclusive", len(mates), r.words
    return r.total, cr.verdict(r.total, len(mates), r.words), len(mates), r.words


def switch_action(action, total, verdict, classmates, words, deviation, catastrophic):
    """CLASS_READING_ACTION=on: the route's ``action_for`` on a ready reading, else
    today's action. No assignment is named, so nothing is ever held back."""
    from original import class_reading as cr

    if action is None or total is None or verdict in ("inconclusive", None) or ":" in str(verdict):
        return action, False
    flagged = cr.action_rule(total, classmates, words, deviation or 0.0)
    to = cr.move_action(action, flagged, bool(catastrophic))
    return to, True


def score(trials, by_id, jobs, log=sys.stderr, choice=None) -> list[dict]:
    need = sorted({d for t in trials for d in (t.new, *t.past, *(x for m in t.mates for x in m))})
    jobs_in = [
        (i, [by_id[d].text for d in t.past], by_id[t.new].text, choice)
        for i, t in enumerate(trials)
    ]
    routed: list = [None] * len(trials)
    with tempfile.TemporaryDirectory(prefix="pelic-db-") as db_dir, _pool(jobs, db_dir) as pool:
        papers = dict(pool.imap_unordered(_measure, [(d, by_id[d].text) for d in need], 4))
        print(f"measured {len(papers)} papers for the class reading", file=log, flush=True)
        for n, (i, out) in enumerate(pool.imap_unordered(_indexed, jobs_in, chunksize=1), 1):
            routed[i] = out
            if n % 25 == 0 or n == len(trials):
                print(f"scored {n} of {len(trials)} trials", file=log, flush=True)
        pool.close()
        pool.join()
    records = []
    for t, out in zip(trials, routed, strict=True):
        try:
            total, verdict, n_mates, words = reading(t, papers)
        except Exception as exc:
            total, verdict, n_mates, words = (
                None,
                f"exception:{type(exc).__name__}",
                len(t.mates),
                None,
            )
        action, err = out["action"], out["error"]
        moved, ready = switch_action(
            action, total, verdict, n_mates, words, out["deviation_score"], out["catastrophic"]
        )
        records.append(
            {
                "claimed": hid(t.claimed),
                "true_writer": hid(t.true_writer),
                "kind": t.kind,
                "section": hid(t.section),
                "level": t.level,
                "same_question": t.same_question,
                "classmates": n_mates,
                "words": by_id[t.new].words,
                "action": action,
                "switch_action": moved if err is None else None,
                "switch_ready": ready,
                "flagged": None if err is not None else action in FLAGGED,
                "switch_flagged": None if err is not None else moved in FLAGGED,
                "deviation_score": out["deviation_score"],
                "catastrophic": out["catastrophic"],
                "measurement_used": out["measurement_used"],
                "class_total": total,
                "class_verdict": verdict,
                "class_words": words,
                "error": err,
            }
        )
    return records


def _three(records):
    out = {}
    for kind in ("own", "other"):
        c = collections.Counter(r["class_verdict"] for r in records if r["kind"] == kind)
        out[kind] = dict(c)
    return out


def _cut(records, key):
    groups = collections.defaultdict(list)
    for r in records:
        groups[key(r)].append(r)
    return {
        str(g): {
            "today": metrics(rs),
            "switch": metrics([{**r, "flagged": r["switch_flagged"]} for r in rs]),
            "class_reading": _three(rs),
        }
        for g, rs in sorted(groups.items(), key=lambda x: str(x[0]))
    }


def summary(records):
    sw = [{**r, "flagged": r["switch_flagged"]} for r in records]
    errors = collections.Counter(str(r["error"]) for r in records if r["error"] is not None)
    return {
        "today": metrics(records),
        "switch": {**metrics(sw), "pass": metrics(sw)["meets_goal"]},
        "class_reading": _three(records),
        "students": len({r["claimed"] for r in records}),
        "trials": len(records),
        "refusals": dict(errors),
        "trials_with_8_classmates": sum(r["classmates"] >= 8 for r in records),
        "switch_moved": sum(
            r["switch_action"] is not None and r["switch_action"] != r["action"] for r in records
        ),
        "by": {
            "same_question": _cut(records, lambda r: r["same_question"]),
            "classmates_8_or_more": _cut(records, lambda r: r["classmates"] >= 8),
            "new_paper_500_words_or_more": _cut(records, lambda r: r["words"] >= 500),
            "level": _cut(records, lambda r: r["level"]),
        },
    }


def main(argv=None) -> dict:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--pelic-dir", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--jobs", type=int, default=8)
    p.add_argument(
        "--half",
        type=int,
        choices=(0, 1),
        default=0,
        help="1 opens the closed half: run it once only (README_pelic.md)",
    )
    p.add_argument(
        "--past",
        type=int,
        default=pelic.N_PAST,
        help="past papers per student (students with at least one more text only)",
    )
    p.add_argument(
        "--teacher-adds",
        action="store_true",
        help='answer the near-copy question for past papers with "add", as a teacher would',
    )
    args = p.parse_args(argv)
    env, odd = caller_env()
    if odd:
        raise SystemExit(f"refusing: non-default product switches set: {', '.join(odd)}")
    start = time.monotonic()
    texts, load_counts = pelic.load_texts(Path(args.pelic_dir))
    texts, copy_counts = pelic.drop_near_copies(texts)
    trials, trial_counts = pelic.build_trials(texts, args.past, args.half)
    by_id = {t.answer_id: t for t in texts}
    records = score(trials, by_id, args.jobs, choice="add" if args.teacher_adds else None)
    report = {
        "settings": {
            **PILOT,
            "salt": pelic.SALT,
            "env": env,
            "near_copy_choice": "add" if args.teacher_adds else None,
            "past": args.past,
            "half": args.half,
        },
        "commit": _commit(),
        "counts": {
            **load_counts,
            **copy_counts,
            **trial_counts,
            "cross_section_students": pelic.cross_section_students(texts),
        },
        "metrics": summary(records),
        "records": records,
    }
    Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(
        f"{len(records)} trials in {time.monotonic() - start:.0f} s -> {args.out}", file=sys.stderr
    )
    return report


if __name__ == "__main__":
    main()
