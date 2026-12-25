"""Score real writers' own and other trials on the pilot path, in-process.

    python -m validation.real_writers.run --corpus blogs --blogs-dir D --split dev \\
        --out PATH.json [--writers N] [--jobs J]
    python -m validation.real_writers.run --corpus rj --out PATH.json

Each trial gets a fresh ``demo:`` student holding only the claimed writer's past
papers (``provenance: "verified"``), then ``POST /students/{sid}/score`` with the
new paper, exactly as ``validation/calibration_gate.py`` ``_score_g9p_trials``
does, under the pilot settings (``PILOT``). Each worker process has its own app
and its own temporary SQLite file, so nothing touches a real database. The class
reading is computed separately for the same trial with the product's own
``original.class_reading.read`` and ``verdict``.

The output holds counts, rates and sha256-hashed writer ids only, never text.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import logging
import math
import multiprocessing as mp
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from .trials import Doc, Trial, build_trials, metrics

SEED = "rw90-v1"
PAST_MIN, PAST_MAX, CLASSMATES = 3, 5, 24
FLAGGED = {"schedule_conversation", "escalate"}

#: The pilot settings (plan Global Constraints), plus the two report-only experts
#: off for speed (they never move the action) and the two context switches the
#: pilot blueprint pins off (render.yaml), so a demo environment cannot leak in.
PILOT = {
    "FEATURE_SET": "3",
    "UPLOAD_ALSO_MEASURE": "fs3",
    "NULL_MODEL": "none",
    "DRIFT_GATE": "advisory",
    "TYPICALITY_SCORING": "0",
    "HABIT_WEIGHTS": "shadow",
    "PATTERN_DISTANCE": "shadow",
    "CLASS_READING": "off",
    "RULE_D_OBSERVATION": "off",
    "CONTEXT_MANIFEST_ENABLED": "0",
    "ADAPTIVE_WEIGHTS_ENABLED": "0",
}
#: Set by research or test environments; removed in workers so the product's own
#: defaults (three approved past papers, SQLite store) hold.
UNSET = ("MIN_BASELINE_SAMPLES", "REPO_BACKEND", "REPO_SHADOW", "ORIGINAL_ENV")


def hid(writer: str) -> str:
    return hashlib.sha256(writer.encode()).hexdigest()[:12]


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


@contextmanager
def pilot_env():
    """Set ``PILOT`` for one block and put back what was there, unset ones included."""
    saved = {k: os.environ.get(k) for k in PILOT}
    os.environ.update(PILOT)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _check_pilot() -> None:
    from original.features import feature_flags as ff

    wrong = {k: os.environ.get(k) for k, v in PILOT.items() if os.environ.get(k) != v}
    if wrong or ff.feature_set() != 3 or ff.upload_also_measure() != "fs3":
        raise RuntimeError(f"pilot settings did not hold: {sorted(wrong)}")


# ── worker side ──────────────────────────────────────────────────────────────

_CLIENT = None


def _init_worker(db_dir: str) -> None:
    """One app and one temporary SQLite file per process, set before any import."""
    global _CLIENT
    logging.disable(logging.INFO)  # one line per request otherwise
    for k in UNSET:
        os.environ.pop(k, None)
    os.environ["ORIGINAL_DB"] = str(Path(db_dir) / f"rw90_{os.getpid()}.db")
    from fastapi.testclient import TestClient

    import run as _run_module

    _CLIENT = TestClient(_run_module.load_legacy_demo_app())


def _score(job: tuple) -> dict:
    """job: (index, past texts, new text). Returns the route's part of a record."""
    i, past, new = job
    out = {"action": None, "deviation_score": None, "measurement_used": None, "error": None}
    try:
        with pilot_env():
            _check_pilot()
            sid = f"demo:rw90_{i}"
            for j, text in enumerate(past):
                r = _CLIENT.post(
                    f"/students/{sid}/baseline",
                    json={
                        "text": text,
                        "provenance": "verified",
                        "submitted_at": f"2026-01-{1 + j:02d}",
                    },
                )
                if r.status_code != 200:
                    out["error"] = r.status_code
                    return out
            r = _CLIENT.post(f"/students/{sid}/score", json={"text": new})
            if r.status_code != 200:
                out["error"] = r.status_code
                return out
            body = r.json()
    except Exception as exc:  # machinery, never a rate; no message (it may quote text)
        out["error"] = f"exception:{type(exc).__name__}"
        return out
    out["action"] = body["recommendation"]["action"]
    out["deviation_score"] = (body.get("authorship") or {}).get("deviation_score")
    out["measurement_used"] = (body.get("measurement") or {}).get("used", "v1")
    if out["measurement_used"] != "fs3":
        out["error"] = f"not_fs3:{out['measurement_used']}"
    return out


def _measure(item: tuple) -> tuple:
    """item: (doc id, text). The class reading's view of one paper, v1 counts."""
    from original.features.feature_flags import measuring
    from original.measurement import DEFAULT
    from original.rule_d.core import word_count
    from validation.class_reading.run import measure

    doc_id, text = item
    with measuring(DEFAULT):
        paper = measure(text)
    return doc_id, replace(paper, words=word_count(text))


# ── main side ────────────────────────────────────────────────────────────────


def class_reading(trial: Trial, papers: dict, ordered: dict) -> tuple:
    """(total, verdict) as the product reads it; "inconclusive" below its floors."""
    from original import class_reading as cr

    past = [papers[d] for d in trial.past]
    mates = [[papers[d] for d in ordered[w][:PAST_MAX]] for w in trial.mates]
    r = cr.read(papers[trial.new], past, mates)
    if not math.isfinite(r.total):
        return None, "not_finite"
    if len(mates) < cr.MIN_CLASSMATES or len(past) < cr.MIN_PAST_PAPERS:
        return r.total, "inconclusive"
    return r.total, cr.verdict(r.total, len(mates), r.words)


def _pool(jobs: int, db_dir: str):
    return mp.get_context("spawn").Pool(jobs, initializer=_init_worker, initargs=(db_dir,))


def score_trials(docs: list[Doc], *, jobs: int = 4, seed: str = SEED, log=sys.stderr) -> list:
    by_id = {d.doc_id: d for d in docs}
    trials = build_trials(docs, seed=seed, past_min=PAST_MIN, past_max=PAST_MAX)
    ordered = collections.defaultdict(list)
    for d in sorted(docs, key=lambda d: _h(seed + d.doc_id)):
        ordered[d.writer].append(d.doc_id)
    need = sorted(
        {d for t in trials for d in (t.new, *t.past)}
        | {d for t in trials for w in t.mates for d in ordered[w][:PAST_MAX]}
    )
    jobs_in = [
        (i, [by_id[d].text for d in t.past], by_id[t.new].text) for i, t in enumerate(trials)
    ]
    routed: list = [None] * len(trials)
    with tempfile.TemporaryDirectory(prefix="rw90-db-") as db_dir, _pool(jobs, db_dir) as pool:
        papers = dict(pool.imap_unordered(_measure, [(d, by_id[d].text) for d in need], 4))
        print(f"measured {len(papers)} papers for the class reading", file=log, flush=True)
        for n, (i, out) in enumerate(pool.imap_unordered(_indexed, jobs_in, chunksize=1), start=1):
            routed[i] = out
            if n % 50 == 0 or n == len(trials):
                print(f"scored {n} of {len(trials)} trials", file=log, flush=True)
        pool.close()
        pool.join()
    records = []
    for t, out in zip(trials, routed, strict=True):
        try:
            total, verdict = class_reading(t, papers, ordered)
        except Exception as exc:
            total, verdict = None, f"exception:{type(exc).__name__}"
        action = out["action"]
        records.append(
            {
                "claimed": hid(t.claimed),
                "true_writer": hid(t.true_writer),
                "kind": t.kind,
                "group": t.group,
                "n_past": len(t.past),
                "words": len(by_id[t.new].text.split()),
                "action": action,
                "flagged": None if out["error"] is not None else action in FLAGGED,
                "deviation_score": out["deviation_score"],
                "measurement_used": out["measurement_used"],
                "class_total": total,
                "class_verdict": verdict,
                "error": out["error"],
            }
        )
    return records


def _indexed(job: tuple) -> tuple:
    return job[0], _score(job)


def summary(records: list[dict]) -> dict:
    """``trials.metrics`` plus error and class-reading counts per kind."""
    out = metrics(records)
    for kind in ("own", "other"):
        mine = [r for r in records if r["kind"] == kind]
        out[kind]["errors"] = dict(
            collections.Counter(str(r["error"]) for r in mine if r["error"] is not None)
        )
        out[kind]["class_verdicts"] = dict(collections.Counter(r["class_verdict"] for r in mine))
    return out


def _commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).resolve().parent,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def load(corpus: str, blogs_dir: str | None, split: str) -> list[Doc]:
    from .corpora import load_blogs, load_riddell_juola

    if corpus == "blogs":
        if not blogs_dir:
            raise SystemExit("--blogs-dir is required for --corpus blogs")
        return load_blogs(Path(blogs_dir), split)
    return load_riddell_juola()


def pick_writers(docs: list[Doc], n: int | None, seed: str = SEED) -> list[Doc]:
    """The first ``n`` writers in hash order, or all of them."""
    if not n:
        return docs
    keep = set(sorted({d.writer for d in docs}, key=lambda w: _h(seed + "w" + w))[:n])
    return [d for d in docs if d.writer in keep]


def main(argv: list[str] | None = None, *, docs: list[Doc] | None = None) -> dict:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--corpus", choices=("blogs", "rj"), required=True)
    p.add_argument("--blogs-dir")
    p.add_argument(
        "--split",
        choices=("dev", "holdout"),
        default="dev",
        help="blogs only; ignored for rj, which has no dev/holdout split "
        "(a regression check, never the headline)",
    )
    p.add_argument("--out", required=True)
    p.add_argument("--writers", type=int, help="use only the first N writers (hash order)")
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args(argv)

    start = time.monotonic()
    if docs is None:
        docs = load(args.corpus, args.blogs_dir, args.split)
    docs = pick_writers(docs, args.writers)
    records = score_trials(docs, jobs=args.jobs)
    report = {
        "settings": {**PILOT, "seed": SEED, "past_max": PAST_MAX, "classmates": CLASSMATES},
        "commit": _commit(),
        "split": args.split if args.corpus == "blogs" else None,
        "corpus": args.corpus,
        "metrics": summary(records),
        "records": records,
    }
    Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(
        f"{len(records)} trials in {time.monotonic() - start:.0f} s -> {args.out}",
        file=sys.stderr,
    )
    return report


if __name__ == "__main__":
    main()
