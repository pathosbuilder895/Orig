"""Harness: how well Original sets the parts of a paper aside, and how much the
parts it misses move a reading. Diagnostic only; nothing in ``original/`` and
no flag default changes.

For every record in ``cases.jsonl.xz`` (``make_cases.py``), with
``MATTER_SPLITTER_ENABLED`` off and on:

* segmentation: which characters ``features.preprocess.body_segments`` leaves
  out of the measured body, compared with the true labels: per part kind,
  the share of its characters set aside (recall), and the share of the true
  prose set aside (false set-aside). Non-whitespace characters only.
* reading: the paper scored through the live ``/students/{id}/score`` route
  (in-process ``TestClient``, the 2026-11-18 harness's pilot-like flags)
  against the author's four genuine past papers, minus the score of the same
  prose alone in the same input type; and whether the action band moved.

Past papers are added with ``UPLOAD_ALSO_MEASURE=matter`` so that with the
splitter on the score really compares like with like (ADR-014); every
flag-on row checks the response's ``measurement.used`` is ``matter``.

    .venv/bin/python validation/diagnostics/document_parts_v2/run.py            # dev split
    .venv/bin/python validation/diagnostics/document_parts_v2/run.py --split holdout   # once
    .venv/bin/python validation/diagnostics/document_parts_v2/run.py --after   # today's extractor

``--after`` reads ``cases_after.jsonl.xz`` (``make_cases.py --reextract``,
today's extractor: the old text plus page markers), and the segmentation
rows also count each part's characters listed as ``possible`` by
``matter.find_parts`` and the page markers in the text. Output goes to
``*_after`` files, so the "before" results stay as they were.

The hold-out run refuses to run again once ``summary_holdout.json`` exists.

Quotations (``--cases quotes``) read ``cases_quotes.jsonl.xz`` and write
``*_quotes`` files; with ``--after`` they read ``cases_quotes_after.jsonl.xz``
(``make_cases.py --quotes --reextract``) and write ``*_quotes_after`` files.
Each segmentation row also says, per true kind, how many characters the
engine did not measure (``measured_out``, which counts what the citation
cleaner removes as well as what the splitter sets aside) and how many lie in a
block quote that counts toward the habit (``counted``,
``block_quotes.counted_ranges``), and carries ``vector_sha256`` of the 109
measurements. An after-run's summary carries the README's ``criteria``: no
true prose in a counted quote, and every record that is not a .docx hashing
as before (``rows_<split>_quotes.json``, or the pinned
``hashes_<split>_quotes_before.json``). Hashes are made in pool workers set up
by ``_hash_init``, or inline set up the same way (``_as_worker``).

``--split fresh`` is the three fresh authors: it runs only with ``--after``
and without ``--segment-only`` or ``--no-guard``, writes
``summary_fresh_quotes_after.json`` once and refuses to run when that file
exists. ``--hashes-only`` writes only ``hashes_<split>_quotes_before.json``
(record id, flag, hash; no reading, only a count is printed), so the fresh
authors' "before" can be pinned unseen. ``--no-guard`` turns the block-quote
guard off in each worker and writes ``*_no_guard`` files.

``--transition`` (dev) scores each author's block_quote .docx, read today,
against four past papers that each carry a King James block quote as a plain
paragraph (the shape a .docx read before quote facts has), with the splitter
off, and on with the guard on and off: ``summary_dev_transition.json``.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime
import hashlib
import importlib.util
import json
import lzma
import multiprocessing as mp
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_cases():
    """make_cases.py, loaded by path (it loads content.py and labels.py the
    same way), so this folder never goes on sys.path: this file's name would
    shadow the repository's own ``run.py``."""
    key = "_document_parts_v2_make_cases"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, HERE / "make_cases.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return sys.modules[key]


MC = _make_cases()
L = MC.L

FLAGS = ("off", "on")
MEASUREMENT = {"off": "v1", "on": "matter"}
BAND = {"no_action": 0, "monitor": 1, "schedule_conversation": 2, "escalate": 3}
INPUTS = ("paste", "paste_word", "docx", "pdf")
PART_KINDS = [
    "title_page",
    "heading_block",
    "title",
    "abstract",
    "section_heading",
    "references",
    "notes",
    "footnote",
    "appendix",
    "page_header",
    "note_marker",
    "quotation",
]
PILOT_ENV = {
    "ORIGINAL_DB": ":memory:",
    "CONTEXT_MANIFEST_ENABLED": "0",
    "ADAPTIVE_WEIGHTS_ENABLED": "0",
    "NULL_MODEL": "none",
    "DRIFT_GATE": "advisory",
    "FEATURE_SET": "1",
    "UPLOAD_ALSO_MEASURE": "matter",
    "MATTER_SPLITTER_ENABLED": "0",
    # Report-only extras that cannot change the score or the action; off so a
    # run takes minutes, not hours (Rule D scans every student per request).
    "EVIDENCE_PASSAGES_ENABLED": "0",
    "RULE_D_OBSERVATION": "off",
    # Four workers on four cores: one BLAS thread each.
    "OMP_NUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
}
CACHE = HERE / "build" / "score_cache"


def load(split: str, cases: str = "cases.jsonl.xz") -> tuple[dict, list[dict]]:
    with lzma.open(HERE / cases, "rt", encoding="utf-8") as fh:
        lines = [json.loads(line) for line in fh]
    meta = lines[0]["_meta"]
    return meta, [r for r in lines[1:] if r["split"] == split]


# ── Segmentation ─────────────────────────────────────────────────────────────


def _runs(text: str, mask: list[bool], labels: list[str], want) -> list[str]:
    """Up to three snippets (first 90 characters) of runs where ``want``."""
    out, i = [], 0
    while i < len(text) and len(out) < 3:
        if want(i):
            j = i
            while j < len(text) and (want(j) or text[j].isspace()):
                j += 1
            snip = " ".join(text[i:j].split())
            if len(snip) > 2:
                out.append(snip[:90])
            i = j
        else:
            i += 1
    return out


def text_for(rec: dict, flag: str) -> tuple[str, list[list]]:
    """The text Original stores for this record. (An earlier draft of the
    extractor stored a PDF differently with the switch on, as ``text_on``;
    today's stores one text, and reflows a PDF only when measuring it.)"""
    if flag == "on" and "text_on" in rec:
        return rec["text_on"], rec["labels_on"]
    return rec["text"], rec["labels"]


def _vector_sha256(text: str) -> str:
    """SHA-256 of the 109 measurements of ``text`` as float64 bytes, under the
    measurement in force."""
    from original.features.pipeline import feature_vector

    return hashlib.sha256(feature_vector(text).astype("float64").tobytes()).hexdigest()


def segment(rec: dict, flag: str, with_hash: bool = False) -> dict:
    from original import evidence
    from original.features import feature_flags as ff
    from original.features import matter
    from original.features.preprocess import body_segments

    text, runs = text_for(rec, flag)
    labels = L.unrle(runs)
    with ff.measuring(MEASUREMENT[flag]):
        kept = body_segments(text)
        # What the engine measured, as the staff evidence page sees it: this
        # also drops what the citation cleaner removes after the splitter.
        measured = evidence._kept_cached(text)
        vector_sha = _vector_sha256(text) if with_hash else None
        # The block quotes that count toward the habit (criterion 1 of the
        # fresh-author run reads the true prose inside them).
        counted_ranges = _counted_ranges(text) if with_hash else None
    aside = [True] * len(text)
    for a, b in kept:
        aside[a:b] = [False] * (b - a)
    product = ["kept" if not x else "cut_to_end" for x in aside]
    maybe = [False] * len(text)
    if flag == "on":
        parts = (
            matter.find_parts(text)
            if hasattr(matter, "find_parts")
            else matter.Parts(matter.find_matter(text), [])  # before step 3
        )
        for r in parts.set_aside:
            for i in range(r.start, min(r.end, len(text))):
                product[i] = r.kind
        for r in parts.possible:
            maybe[r.start : r.end] = [True] * (min(r.end, len(text)) - r.start)
    total: dict[str, int] = {}
    out: dict[str, int] = {}
    measured_out: dict[str, int] = {}
    possible: dict[str, int] = {}
    confusion: dict[str, dict[str, int]] = {}
    for i, (ch, k, x, pk, mb) in enumerate(zip(text, labels, aside, product, maybe, strict=True)):
        if ch.isspace():
            continue
        total[k] = total.get(k, 0) + 1
        if not measured[i]:
            measured_out[k] = measured_out.get(k, 0) + 1
        if x:
            out[k] = out.get(k, 0) + 1
        elif mb:
            possible[k] = possible.get(k, 0) + 1
        confusion.setdefault(k, {})
        confusion[k][pk] = confusion[k].get(pk, 0) + 1
    row = {
        "case_id": rec["case_id"],
        "author": rec["author"],
        "variant": rec["variant"],
        "format": rec["format"],
        "input": rec["input"],
        "flag": flag,
        "chars": total,
        "set_aside": out,
        "measured_out": measured_out,
        "possible": possible,
        "page_breaks": len(MC.PAGE_BREAK.findall(text)),
        "product_kind": confusion,
        "prose_set_aside_examples": _runs(
            text, aside, labels, lambda i: aside[i] and labels[i] == "prose"
        ),
        "part_kept_examples": _runs(
            text, aside, labels, lambda i: not aside[i] and labels[i] in PART_KINDS
        ),
    }
    if vector_sha is not None:
        row["vector_sha256"] = vector_sha
    if counted_ranges is not None:
        inside = [False] * len(text)
        for a, b in counted_ranges:
            inside[a:b] = [True] * (min(b, len(text)) - a)
        counted: dict[str, int] = {}
        for ch, k, x in zip(text, labels, inside, strict=True):
            if x and not ch.isspace():
                counted[k] = counted.get(k, 0) + 1
        row["counted"] = counted
    return row


def _counted_ranges(text: str) -> list[tuple[int, int]]:
    """``block_quotes.counted_ranges`` under the measurement in force: the
    stored-text ranges of the block quotes that leave the measured prose and
    count toward the block-quote habit (always none with the splitter off, and
    for any text not read from a .docx with facts)."""
    from original.features import block_quotes

    return block_quotes.counted_ranges(text)


# ── Quotation helpers (workers) ──────────────────────────────────────────────

NO_GUARD = [False]


def _set_guard(no_guard: bool) -> None:
    """``--no-guard``: switch the block-quote transition guard off in this
    process. A no-op until ``original.features.block_quotes`` exists."""
    NO_GUARD[0] = no_guard
    if not no_guard:
        return
    try:
        from original.features import block_quotes
    except ImportError:
        return
    block_quotes.GUARD = False


def _hash_init(no_guard: bool) -> None:
    sys.modules["sentence_transformers"] = None  # the pilot lockfile has none
    os.environ.update(PILOT_ENV)
    logging_quiet()
    _set_guard(no_guard)


@contextlib.contextmanager
def _as_worker(no_guard: bool):
    """This process set up as a pool worker is (``_hash_init``: ``PILOT_ENV``,
    no ``sentence_transformers``, quiet logging, the guard switch), and put
    back as it was afterwards. So a measurement made inline (``--workers 1``)
    is made under the same environment as one made in the pool, and a vector
    hash from either can be compared with the other."""
    import logging

    env = dict(os.environ)
    missing = object()
    st = sys.modules.get("sentence_transformers", missing)
    level = logging.root.manager.disable
    # Nothing of ``original`` is imported here before ``_hash_init``, as in a
    # fresh pool worker; the guard module, if already loaded, gets its switch
    # back (a module loaded only now starts with it on).
    bq = sys.modules.get("original.features.block_quotes")
    guard = bq.GUARD if bq is not None else True
    _hash_init(no_guard)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(env)
        if st is missing:
            sys.modules.pop("sentence_transformers", None)
        else:
            sys.modules["sentence_transformers"] = st
        logging.disable(level)
        bq = sys.modules.get("original.features.block_quotes")
        if bq is not None:
            bq.GUARD = guard


def _map(fn, items: list, workers: int) -> list:
    """``fn`` over ``items``, in order; in a pool of ``workers`` processes when
    there are several (a run of ``run.py`` as a script), else inline, set up
    as a pool worker is (``_as_worker``)."""
    if workers <= 1 or len(items) <= 1:
        with _as_worker(NO_GUARD[0]):
            return [fn(i) for i in items]
    with mp.get_context("spawn").Pool(
        workers, initializer=_hash_init, initargs=(NO_GUARD[0],)
    ) as pool:
        return pool.map(fn, items, chunksize=4)


def _segment_task(args: tuple) -> dict:
    rec, flag, with_hash = args
    return segment(rec, flag, with_hash=with_hash)


def _hash_task(args: tuple) -> dict:
    from original.features import feature_flags as ff

    rec, flag = args
    with ff.measuring(MEASUREMENT[flag]):
        sha = _vector_sha256(text_for(rec, flag)[0])
    return {"case_id": rec["case_id"], "flag": flag, "vector_sha256": sha}


# ── Scoring (worker processes) ───────────────────────────────────────────────

_W: dict = {}


def _worker_init() -> None:
    sys.modules["sentence_transformers"] = None  # the pilot lockfile has none
    os.environ.update(PILOT_ENV)
    logging_quiet()
    from fastapi.testclient import TestClient

    from original import api

    _set_guard(NO_GUARD[0])
    _W["client"] = TestClient(api.app)
    _W["bases"] = {}
    _W["n"] = 0


def logging_quiet() -> None:
    import logging

    logging.disable(logging.WARNING)


def _base(author: str, baselines: list[str]) -> str:
    if author in _W["bases"]:
        return _W["bases"][author]
    c = _W["client"]
    sid = f"demo:v2base_{author}_{os.getpid()}"
    for i, t in enumerate(baselines):
        r = c.post(
            f"/students/{sid}/baseline",
            json={"text": t, "provenance": "verified", "submitted_at": f"2026-01-{i + 1:02d}"},
        )
        assert r.status_code == 200, (r.status_code, r.text[:300])
    _W["bases"][author] = sid
    return sid


def _clone(base_sid: str) -> str:
    """A fresh student holding the same past papers, so no score ever sees
    another score's history."""
    from original.routers._shared import _repo

    _W["n"] += 1
    sid = f"{base_sid}_c{_W['n']}"
    state = copy.deepcopy(_repo().get(base_sid))
    state.student_id = sid
    _repo().put(state)
    return sid


def _repo_delete(sid: str) -> None:
    from original.routers._shared import _repo

    _repo().delete_student(sid)


_CODE_HASH: list[str] = []


def code_hash() -> str:
    """A hash of every file under ``original/`` (path and bytes), so a cached
    score is never served after the engine or the splitter's rules changed."""
    if not _CODE_HASH:
        h = hashlib.sha256()
        src = ROOT / "original"
        for path in sorted(src.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            h.update(str(path.relative_to(src)).encode())
            h.update(b"\x00")
            h.update(path.read_bytes())
            h.update(b"\x00")
        _CODE_HASH.append(h.hexdigest())
    return _CODE_HASH[0]


def _task_key(task: tuple[str, list[str], list[dict]]) -> str:
    author, baselines, recs = task
    shas = [[r["sha256"], r.get("sha256_on")] for r in recs]
    key = [code_hash(), PILOT_ENV, baselines, shas]
    if NO_GUARD[0]:  # a --no-guard score is never served to a guarded run
        key.append("no_guard")
    h = hashlib.sha256(json.dumps(key).encode())
    return f"{author}_{recs[0]['input']}_{h.hexdigest()[:16]}"


def _cached_task(task: tuple[str, list[str], list[dict]]) -> list[dict]:
    """One task's rows, from build/score_cache when the same texts and flags
    were scored before (so a stopped run resumes where it stopped)."""
    path = CACHE / f"{_task_key(task)}.json"
    if path.exists():
        return json.loads(path.read_text())
    if "client" not in _W:
        _worker_init()
    rows = _score_task(task)
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))
    return rows


def _score_task(task: tuple[str, list[str], list[dict]]) -> list[dict]:
    author, baselines, recs = task
    base = _base(author, baselines)
    c = _W["client"]
    rows = []
    for rec in recs:
        for flag in FLAGS:
            os.environ["MATTER_SPLITTER_ENABLED"] = "1" if flag == "on" else "0"
            sid = _clone(base)
            text = text_for(rec, flag)[0]
            r = c.post(f"/students/{sid}/score", json={"text": text, "submission_id": f"{sid}_s"})
            assert r.status_code == 200, (rec["case_id"], r.status_code, r.text[:300])
            d = r.json()
            _repo_delete(sid)
            used = (d.get("measurement") or {}).get("used", "v1")
            assert used == MEASUREMENT[flag], (rec["case_id"], flag, d.get("measurement"))
            rows.append(
                {
                    "case_id": rec["case_id"],
                    "author": author,
                    "variant": rec["variant"],
                    "format": rec["format"],
                    "input": rec["input"],
                    "flag": flag,
                    "control": rec["control"],
                    "is_control": rec["is_control"],
                    "deviation": d["authorship"]["deviation_score"],
                    "action": d["recommendation"]["action"],
                    "measurement": used,
                    "words": len(text.split()),
                    # The block-quote habit left out of this comparison
                    # (present in the response only when true).
                    "quote_guard_applied": bool(d.get("quote_guard_applied", False)),
                }
            )
    os.environ["MATTER_SPLITTER_ENABLED"] = "0"
    return rows


def _determinism_check(baselines: dict, recs: list[dict]) -> dict:
    """The same text on two fresh clones must score identically."""
    _worker_init()
    rec = next(r for r in recs if r["variant"] == "prose" and r["input"] == "paste")
    a = _score_task((rec["author"], baselines[rec["author"]], [rec]))
    b = _score_task((rec["author"], baselines[rec["author"]], [rec]))
    same = [x["deviation"] for x in a] == [y["deviation"] for y in b]
    return {
        "case_id": rec["case_id"],
        "identical": same,
        "deviations": [x["deviation"] for x in a + b],
    }


# ── Transition scenario (``--transition``) ──────────────────────────────────

# The new papers scored against the transition past papers: the block_quote
# .docx read today (its quote counted), the same file as read before quote
# facts were kept (quote measured as prose), and the prose-only .docx read
# today (nothing counted, so the guard has nothing to do).
TRANSITION_NEW = (
    ("block_quote", "after"),
    ("block_quote", "before"),
    ("prose", "after"),
)
ARMS = ("guard", "no_guard")


def _transition_task(task: tuple[str, list[str], list[tuple[str, str, str]]]) -> list[dict]:
    """One author: four past papers that each carry a King James block quote
    as a plain paragraph (``make_cases.transition_baselines``, the pre-facts
    shape), and each new paper scored with the splitter off, and on with the
    block-quote guard on and off (``block_quotes.GUARD``, switched here
    between scores). Each score on a fresh copy of the student, as in the
    main run; the first new paper is scored twice under the guard as a
    determinism check."""
    from original.features import block_quotes

    if "client" not in _W:
        _worker_init()
    author, past, news = task
    base = _base(f"transition_{author}", past)
    c = _W["client"]
    rows = []
    plan = [("off", "guard")] + [("on", arm) for arm in ARMS] + [("on", "guard")]
    for n, (variant, read, text) in enumerate(news):
        for k, (flag, arm) in enumerate(plan):
            if k == len(plan) - 1 and n:
                continue  # the repeat is for the first new paper only
            os.environ["MATTER_SPLITTER_ENABLED"] = "1" if flag == "on" else "0"
            block_quotes.GUARD = arm == "guard"
            sid = _clone(base)
            r = c.post(f"/students/{sid}/score", json={"text": text, "submission_id": f"{sid}_s"})
            assert r.status_code == 200, (author, variant, read, r.status_code, r.text[:300])
            d = r.json()
            _repo_delete(sid)
            used = (d.get("measurement") or {}).get("used", "v1")
            assert used == MEASUREMENT[flag], (author, variant, flag, d.get("measurement"))
            rows.append(
                {
                    "author": author,
                    "new": f"{variant}/docx/{read}",
                    "flag": flag,
                    "arm": arm,
                    "repeat": k == len(plan) - 1,
                    "deviation": d["authorship"]["deviation_score"],
                    "action": d["recommendation"]["action"],
                    "measurement": used,
                    "quote_guard_applied": bool(d.get("quote_guard_applied", False)),
                    "unmeasured_features": d.get("unmeasured_features"),
                    "block_quote_rate": d["feature_vector"].get("block_quote_rate"),
                    "past_block_quote_rate": d["baseline_vector"].get("block_quote_rate"),
                }
            )
    block_quotes.GUARD = True
    os.environ["MATTER_SPLITTER_ENABLED"] = "0"
    return rows


def transition_summary(rows: list[dict]) -> dict:
    """Per author and new paper: the deviation and action splitter off, and
    on with the guard on and off; the jump the guard prevents (off minus on);
    and for the counted-quote paper, today's reading against the same file
    read before quote facts were kept."""
    main = [r for r in rows if not r["repeat"]]
    by = {(r["author"], r["new"], r["flag"], r["arm"]): r for r in main}
    out: dict = {"per_author": {}, "by_new": {}}
    for a in sorted({r["author"] for r in main}):
        pa = out["per_author"].setdefault(a, {})
        for new in sorted({r["new"] for r in main}):
            off = by[(a, new, "off", "guard")]
            on, raw = (by[(a, new, "on", arm)] for arm in ARMS)
            pa[new] = {
                "off": round(off["deviation"], 4),
                "guard": round(on["deviation"], 4),
                "no_guard": round(raw["deviation"], 4),
                "jump": round(raw["deviation"] - on["deviation"], 4),
                "band_guard": on["action"],
                "band_no_guard": raw["action"],
                "band_step": BAND[raw["action"]] - BAND[on["action"]],
                "quote_guard_applied": on["quote_guard_applied"],
                "block_quote_rate": on["block_quote_rate"],
                "past_block_quote_rate": on["past_block_quote_rate"],
            }
    for new in sorted({r["new"] for r in main}):
        cells = [out["per_author"][a][new] for a in out["per_author"]]
        jumps = [c["jump"] for c in cells]
        out["by_new"][new] = {
            "n": len(cells),
            "mean_jump": round(statistics.mean(jumps), 4),
            "min_jump": min(jumps),
            "max_jump": max(jumps),
            "band_up_without_guard": sum(c["band_step"] > 0 for c in cells),
            "band_down_without_guard": sum(c["band_step"] < 0 for c in cells),
            "guard_applied": sum(c["quote_guard_applied"] for c in cells),
            "mean_guard": round(statistics.mean(c["guard"] for c in cells), 4),
            "mean_no_guard": round(statistics.mean(c["no_guard"] for c in cells), 4),
            "mean_off": round(statistics.mean(c["off"] for c in cells), 4),
        }
    after, before = "block_quote/docx/after", "block_quote/docx/before"
    if after in out["by_new"] and before in out["by_new"]:
        diffs = {
            a: round(pa[after]["guard"] - pa[before]["guard"], 4)
            for a, pa in out["per_author"].items()
        }
        out["after_minus_before_with_guard"] = {
            "per_author": diffs,
            "mean": round(statistics.mean(diffs.values()), 4),
        }
    repeats = [r for r in rows if r["repeat"]]
    out["determinism"] = {
        "repeats": len(repeats),
        "identical": all(
            r["deviation"] == by[(r["author"], r["new"], r["flag"], r["arm"])]["deviation"]
            for r in repeats
        ),
    }
    return out


def transition(workers: int) -> None:
    """``--transition``: the dev authors' block_quote .docx against past papers
    whose block quotes were read before quote facts were kept, the guard on
    and off. Writes ``summary_dev_transition.json``."""
    t0 = time.time()
    meta, after = load("dev", "cases_quotes_after.jsonl.xz")
    _, before = load("dev", "cases_quotes.jsonl.xz")
    texts = {("after", r["case_id"]): r["text"] for r in after}
    texts.update({("before", r["case_id"]): r["text"] for r in before})
    tasks = []
    for a in sorted({r["author"] for r in after}):
        news = [(v, read, texts[(read, f"{a}/{v}/docx")]) for v, read in TRANSITION_NEW]
        tasks.append((a, MC.transition_baselines(a), news))
    rows: list[dict] = []
    with mp.get_context("spawn").Pool(workers, initializer=_set_guard, initargs=(False,)) as pool:
        for k, part in enumerate(pool.imap_unordered(_transition_task, tasks), 1):
            rows += part
            print(f"scored {k}/{len(tasks)} authors ({time.time() - t0:.0f}s)", flush=True)
    rows.sort(key=lambda r: (r["author"], r["new"], r["flag"], r["arm"], r["repeat"]))
    summary = {
        "split": "dev",
        "authors": sorted({r["author"] for r in rows}),
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip(),
        "code_hash": code_hash(),
        "flags": {k: v for k, v in PILOT_ENV.items() if k != "ORIGINAL_DB"},
        "cases": ["cases_quotes_after.jsonl.xz", "cases_quotes.jsonl.xz"],
        "past_papers": "make_cases.transition_baselines: each of the four past papers "
        "carries a different King James block quote as a plain paragraph (no fact "
        "lines, no .docx tag)",
        **transition_summary(rows),
        "rows": rows,
        "runtime_seconds": round(time.time() - t0),
    }
    assert summary["determinism"]["identical"], summary["determinism"]
    (HERE / "summary_dev_transition.json").write_text(
        json.dumps(summary, indent=1, sort_keys=True) + "\n"
    )
    print(f"done in {time.time() - t0:.0f}s: summary_dev_transition.json", flush=True)


# ── Summaries ────────────────────────────────────────────────────────────────


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def seg_summary(seg_rows: list[dict], key) -> dict:
    out: dict = {}
    for r in seg_rows:
        g = (
            out.setdefault(r["flag"], {})
            .setdefault(r["input"], {})
            .setdefault(
                key(r),
                {
                    "n_cases": 0,
                    "parts": {},
                    "prose": {
                        "chars": 0,
                        "set_aside": 0,
                        "possible": 0,
                        "cases_any": 0,
                        "per_case": [],
                    },
                },
            )
        )
        g["n_cases"] += 1
        pc = r["chars"].get("prose", 0)
        pa = r["set_aside"].get("prose", 0)
        g["prose"]["chars"] += pc
        g["prose"]["set_aside"] += pa
        g["prose"]["possible"] += r.get("possible", {}).get("prose", 0)
        g["prose"]["cases_any"] += int(pa > 0)
        g["prose"]["per_case"].append(_ratio(pa, pc))
        for k in PART_KINDS:
            n = r["chars"].get(k, 0)
            if not n:
                continue
            p = g["parts"].setdefault(
                k, {"n_cases": 0, "chars": 0, "set_aside": 0, "possible": 0, "per_case": []}
            )
            p["n_cases"] += 1
            p["possible"] += r.get("possible", {}).get(k, 0)
            p["chars"] += n
            p["set_aside"] += r["set_aside"].get(k, 0)
            p["per_case"].append(_ratio(r["set_aside"].get(k, 0), n))
    for flag in out.values():
        for inp in flag.values():
            for g in inp.values():
                pr = g["prose"]
                pr["pooled"] = _ratio(pr["set_aside"], pr["chars"])
                pr["max_case"] = max((x for x in pr.pop("per_case") if x is not None), default=None)
                for p in g["parts"].values():
                    pcs = [x for x in p.pop("per_case") if x is not None]
                    p["pooled"] = _ratio(p["set_aside"], p["chars"])
                    p["min_case"], p["max_case"] = min(pcs), max(pcs)
    return out


def reading_summary(score_rows: list[dict]) -> dict:
    by = {(r["author"], r["variant"], r["input"], r["flag"]): r for r in score_rows}
    out: dict = {}
    for r in score_rows:
        if r["is_control"]:
            continue
        ctl = by[(r["author"], r["control"], r["input"], r["flag"])]
        g = (
            out.setdefault(r["flag"], {})
            .setdefault(r["input"], {})
            .setdefault(r["variant"], {"compared_with": r["control"], "changes": {}, "band": {}})
        )
        g["changes"][r["author"]] = round(r["deviation"] - ctl["deviation"], 4)
        g["band"][r["author"]] = BAND[r["action"]] - BAND[ctl["action"]]
    for flag in out.values():
        for inp in flag.values():
            for g in inp.values():
                ch = list(g["changes"].values())
                g.update(
                    n=len(ch),
                    mean=round(statistics.mean(ch), 4),
                    min=min(ch),
                    max=max(ch),
                    within_001=sum(abs(x) <= 0.01 for x in ch),
                    band_up=sum(b > 0 for b in g["band"].values()),
                    band_down=sum(b < 0 for b in g["band"].values()),
                )
    return out


def extraction_summary(recs: list[dict], score_rows: list[dict]) -> dict:
    out: dict = {}
    on: dict = {}
    for r in recs:
        if "lost_on" in r:
            g = on.setdefault(r["input"], {"records": 0, "source": {}, "lost": {}})
            g["records"] += 1
            for k, n in r["source"].items():
                g["source"][k] = g["source"].get(k, 0) + n
            for k, n in r["lost_on"].items():
                g["lost"][k] = g["lost"].get(k, 0) + n
    for g in on.values():
        g["lost_share"] = {k: _ratio(g["lost"].get(k, 0), n) for k, n in g["source"].items()}
    for r in recs:
        g = out.setdefault(r["input"], {"records": 0, "source": {}, "lost": {}, "unattributed": 0})
        g["records"] += 1
        g["unattributed"] += r["unattributed"]
        for k, n in r["source"].items():
            g["source"][k] = g["source"].get(k, 0) + n
        for k, n in r["lost"].items():
            g["lost"][k] = g["lost"].get(k, 0) + n
    for g in out.values():
        g["lost_share"] = {k: _ratio(g["lost"].get(k, 0), n) for k, n in g["source"].items()}
    # What the input type alone does to a reading: prose only, vs pasted prose.
    by = {(r["author"], r["variant"], r["input"], r["flag"]): r for r in score_rows}
    effect: dict = {}
    for (a, v, inp, flag), r in by.items():
        if v != "prose" or inp == "paste":
            continue
        d = r["deviation"] - by[(a, v, "paste", flag)]["deviation"]
        effect.setdefault(flag, {}).setdefault(inp, {})[a] = round(d, 4)
    breaks = {}
    for r in recs:
        if "page_breaks" in r:
            b = breaks.setdefault(r["input"], {"records": 0, "with_breaks": 0, "breaks": 0})
            b["records"] += 1
            b["with_breaks"] += int(r["page_breaks"] > 0)
            b["breaks"] += r["page_breaks"]
    return {
        "per_input": out,
        "per_input_switch_on": on,
        "page_breaks": breaks,
        "prose_only_vs_paste": effect,
    }


# ── Report tables ────────────────────────────────────────────────────────────

COLS = [
    ("title page", ["title_page"]),
    ("heading block", ["heading_block"]),
    ("title", ["title"]),
    ("abstract", ["abstract"]),
    ("section headings", ["section_heading"]),
    ("references", ["references"]),
    ("notes", ["notes", "footnote"]),
    ("appendix", ["appendix"]),
    ("running head", ["page_header"]),
]


def _pct(x: float | None) -> str:
    return "" if x is None else f"{100 * x:.0f}%"


def _pooled(g: dict, kinds: list[str]) -> float | None:
    chars = sum(g["parts"].get(k, {}).get("chars", 0) for k in kinds)
    aside = sum(g["parts"].get(k, {}).get("set_aside", 0) for k in kinds)
    return _ratio(aside, chars)


def seg_table(seg: dict, keys: list[str], label: str) -> str:
    head = f"| {label} | Input | n | " + " | ".join(c for c, _ in COLS) + " | **prose set aside** |"
    lines = [head, "|" + "---|" * (len(COLS) + 4)]
    for key in keys:
        for inp in INPUTS:
            off, on = seg["off"][inp].get(key), seg["on"][inp].get(key)
            if not off:
                continue
            cells = []
            for _, kinds in COLS:
                a, b = _pooled(off, kinds), _pooled(on, kinds)
                cells.append("" if a is None else f"{_pct(a)} / {_pct(b)}")
            fa, fb = off["prose"]["pooled"], on["prose"]["pooled"]
            cells.append(f"**{_pct(fa)} / {_pct(fb)}**")
            lines.append(f"| {key} | {inp} | {off['n_cases']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def reading_table(rd: dict, variants: list[str]) -> str:
    lines = [
        "| Variant | Input | n | mean change off / on | range on | within 0.01 on "
        "| band up off / on |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in variants:
        for inp in INPUTS:
            off, on = rd["off"].get(inp, {}).get(v), rd["on"].get(inp, {}).get(v)
            if not off:
                continue
            lines.append(
                f"| {v} | {inp} | {on['n']} | {off['mean']:+.3f} / {on['mean']:+.3f} | "
                f"{on['min']:+.3f} to {on['max']:+.3f} | {on['within_001']} | "
                f"{off['band_up']} / {on['band_up']} |"
            )
    return "\n".join(lines)


def extraction_table(ex: dict) -> str:
    kinds = sorted({k for g in ex["per_input"].values() for k in g["source"]})
    lines = [
        "| Input | " + " | ".join(kinds) + " | unattributed chars |",
        "|" + "---|" * (len(kinds) + 2),
    ]
    for inp in INPUTS:
        g = ex["per_input"].get(inp)
        if not g:
            continue
        cells = [_pct(g["lost_share"].get(k)) if k in g["source"] else "" for k in kinds]
        lines.append(f"| {inp} | " + " | ".join(cells) + f" | {g['unattributed']} |")
    return "\n".join(lines)


def possible_table(seg: dict, keys: list[str]) -> str:
    lines = [
        "| Format | Input | n | " + " | ".join(c for c, _ in COLS) + " | prose |",
        "|" + "---|" * (len(COLS) + 4),
    ]
    for key in keys:
        for inp in INPUTS:
            g = seg["on"][inp].get(key)
            if not g:
                continue
            cells = []
            for _, kinds in COLS:
                chars = sum(g["parts"].get(k, {}).get("chars", 0) for k in kinds)
                maybe = sum(g["parts"].get(k, {}).get("possible", 0) for k in kinds)
                cells.append(_pct(_ratio(maybe, chars)))
            cells.append(_pct(_ratio(g["prose"]["possible"], g["prose"]["chars"])))
            lines.append(f"| {key} | {inp} | {g['n_cases']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def quotes_summary(seg_rows: list[dict]) -> dict:
    """Per flag, input and variant: characters of true ``quotation`` and of
    true ``prose`` that the engine did not measure (``measured_out``)."""
    out: dict = {}
    for r in seg_rows:
        g = (
            out.setdefault(r["flag"], {})
            .setdefault(r["input"], {})
            .setdefault(
                r["variant"],
                {
                    "n_cases": 0,
                    "quotation": {"chars": 0, "measured_out": 0},
                    "prose": {"chars": 0, "measured_out": 0},
                },
            )
        )
        g["n_cases"] += 1
        for k in ("quotation", "prose"):
            g[k]["chars"] += r["chars"].get(k, 0)
            g[k]["measured_out"] += r["measured_out"].get(k, 0)
            if "counted" in r:
                g[k]["counted"] = g[k].get("counted", 0) + r["counted"].get(k, 0)
    return out


def _before_hashes(split: str) -> tuple[str, dict] | None:
    """The "before" vector hashes of a quotation run, by (case_id, flag): the
    pinned ``hashes_<split>_quotes_before.json`` when it exists (the fresh
    authors), else the segmentation rows of ``rows_<split>_quotes.json`` (the
    dev "before" run). Both were made in pool workers (``_hash_init``)."""
    for name in (f"hashes_{split}_quotes_before.json", f"rows_{split}_quotes.json"):
        path = HERE / name
        if path.exists():
            data = json.loads(path.read_text())
            rows = data["rows"] if "rows" in data else data["segmentation"]
            return name, {(r["case_id"], r["flag"]): r["vector_sha256"] for r in rows}
    return None


def criteria(seg_rows: list[dict], split: str) -> dict:
    """The README's criteria for the quotation run, computed from the
    segmentation rows of an after-run (``--cases quotes --after``).

    1. No true-prose character (negative controls included) inside a block
       quote that counts (``block_quotes.counted_ranges``), in any record,
       either setting. Every record with a count above 0 is listed.
    2. Every record that is not a .docx has the same ``vector_sha256`` (all
       109 measurements) as before, both settings.

    Not criteria, reported beside them: .docx records with the splitter off
    against before (the switch-off identity), and per variant how many .docx
    records with the splitter on now measure exactly as their indented paste.
    """
    nonzero = [
        {"case_id": r["case_id"], "flag": r["flag"], "prose_chars": r["counted"]["prose"]}
        for r in seg_rows
        if r["counted"].get("prose", 0)
    ]
    out: dict = {
        "1_no_prose_in_counted_quotes": {
            "records": len(seg_rows),
            "nonzero": nonzero,
            "verdict": "fail" if nonzero else "pass",
        }
    }
    found = _before_hashes(split)
    if found is None:
        out["2_non_docx_unchanged"] = {"verdict": "not compared: no before hashes"}
        return out
    name, before = found
    differ, missing, compared = [], [], 0
    docx_off = {"compared": 0, "differ": []}
    for r in seg_rows:
        key = (r["case_id"], r["flag"])
        if r["input"] == "docx":
            if r["flag"] == "off" and key in before:
                docx_off["compared"] += 1
                if before[key] != r["vector_sha256"]:
                    docx_off["differ"].append(r["case_id"])
            continue
        if key not in before:
            missing.append({"case_id": r["case_id"], "flag": r["flag"]})
            continue
        compared += 1
        if before[key] != r["vector_sha256"]:
            differ.append({"case_id": r["case_id"], "flag": r["flag"]})
    out["2_non_docx_unchanged"] = {
        "before": name,
        "compared": compared,
        "differ": differ,
        "missing": missing,
        "verdict": "fail" if differ or missing or not compared else "pass",
    }
    out["docx_switch_off_unchanged"] = docx_off
    sha = {(r["author"], r["variant"], r["input"], r["flag"]): r["vector_sha256"] for r in seg_rows}
    like_paste: dict = {}
    for (a, v, inp, flag), x in sha.items():
        if inp == "docx" and flag == "on":
            g = like_paste.setdefault(v, {"n": 0, "same_as_paste": 0})
            g["n"] += 1
            g["same_as_paste"] += int(x == sha.get((a, v, "paste", "on")))
    out["docx_on_same_as_indented_paste"] = like_paste
    return out


def quotes_table(summary: dict) -> str:
    """Per variant and input: share of quotation and of prose measured out
    (off / on), and the mean reading change against the control (off / on)."""
    q, rd = summary["quotes"], summary.get("reading", {})
    # After the quote rules: also the share of the quotation counted toward
    # the habit, and the true-prose characters inside counted quotes (on).
    counted = any("counted" in g["prose"] for inp in q["on"].values() for g in inp.values())
    lines = [
        "| Variant | Input | n | quotation measured out off / on "
        "| prose measured out off / on | mean reading change off / on |"
        + (" quotation counted on | prose chars in counted quotes on |" if counted else ""),
        "|---|---|---|---|---|---|" + ("---|---|" if counted else ""),
    ]
    for v in sorted({v for inp in q["off"].values() for v in inp}):
        for inp in INPUTS:
            off, on = q["off"].get(inp, {}).get(v), q["on"].get(inp, {}).get(v)
            if not off:
                continue
            ro, rn = (rd.get(f, {}).get(inp, {}).get(v) for f in FLAGS)
            change = f"{ro['mean']:+.3f} / {rn['mean']:+.3f}" if ro and rn else ""
            extra = (
                f" {_share(on, 'quotation', 'counted')} | {on['prose'].get('counted', 0)} |"
                if counted
                else ""
            )
            lines.append(
                f"| {v} | {inp} | {off['n_cases']} "
                f"| {_pair(off, on, 'quotation')} | {_pair(off, on, 'prose')} | {change} |" + extra
            )
    return "\n".join(lines)


def _share(g: dict, k: str, what: str = "measured_out") -> str:
    """Share of kind ``k``'s characters in cell ``g`` that are ``what``."""
    return _pct(_ratio(g[k].get(what, 0), g[k]["chars"]))


def _pair(off: dict, on: dict, k: str) -> str:
    """The shares measured out as "off / on", or nothing when the kind is absent."""
    a, b = _share(off, k), _share(on, k)
    return f"{a} / {b}" if a or b else ""


def render_tables(summary: dict, variants: list[str]) -> str:
    seg_v, seg_f = summary["segmentation_by_variant"], summary["segmentation_by_format"]
    parts = [
        "Each cell: share of that part's characters set aside, splitter **off / on**; "
        "last column: share of the true prose set aside (false set-aside), off / on. "
        "Non-whitespace characters, pooled over the n papers in the row.",
        "",
        "#### By format",
        "",
        seg_table(seg_f, ["MLA", "APA", "Turabian", "prose only"], "Format"),
        "",
        "#### By variant",
        "",
        seg_table(seg_v, variants, "Variant"),
        "",
        "#### Reading change (deviation with the parts minus the same prose alone, "
        "same input type)",
        "",
        reading_table(summary["reading"], [v for v in variants if not v.startswith("prose")]),
        "",
        "#### Lost in extraction (share of each part's source characters not found "
        "in the extracted text)",
        "",
        extraction_table(summary["extraction"]),
    ]
    if any(
        p.get("possible") for inp in seg_f["on"].values() for g in inp.values()
        for p in [*g["parts"].values(), g["prose"]]
    ):
        parts += [
            "",
            "#### Listed as possible, splitter on (measured as prose, shown to the teacher)",
            "",
            "Share of each part's characters, and of the true prose, inside a `possible` "
            "range and not set aside.",
            "",
            possible_table(seg_f, ["MLA", "APA", "Turabian", "prose only"]),
        ]
    return "\n".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--split", choices=("dev", "holdout", "fresh"), default="dev")
    ap.add_argument(
        "--cases",
        choices=("main", "quotes"),
        default="main",
        help="quotes: read cases_quotes.jsonl.xz and write *_quotes files",
    )
    ap.add_argument(
        "--hashes-only",
        action="store_true",
        help="write only hashes_<split>_quotes_before.json (no readings, count printed)",
    )
    ap.add_argument(
        "--no-guard",
        action="store_true",
        help="set original.features.block_quotes.GUARD = False in each worker",
    )
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument(
        "--segment-only", action="store_true", help="skip scoring (seconds, not minutes)"
    )
    ap.add_argument(
        "--after",
        action="store_true",
        help="read cases_after.jsonl.xz (with --cases quotes: cases_quotes_after.jsonl.xz), "
        "today's extractor, and write *_after files",
    )
    ap.add_argument(
        "--transition",
        action="store_true",
        help="dev only: the block_quote .docx against past papers whose block quotes were "
        "read before quote facts, guard on and off; writes summary_dev_transition.json",
    )
    args = ap.parse_args()
    quotes = args.cases == "quotes"
    if args.transition:
        if args.split != "dev" or args.no_guard or args.hashes_only or args.segment_only:
            ap.error("--transition runs the dev split, both guard arms, and scores")
        transition(args.workers)
        return
    if args.hashes_only and not quotes:
        ap.error("--hashes-only needs --cases quotes")
    if args.split == "fresh" and not quotes:
        ap.error("--split fresh needs --cases quotes")
    NO_GUARD[0] = args.no_guard
    fresh_done = HERE / "summary_fresh_quotes_after.json"
    if args.split == "fresh" and not args.hashes_only and fresh_done.exists():
        sys.exit(
            f"{fresh_done.name} exists: the fresh authors have been run once already. "
            "Do not re-run it to tune against it; see README."
        )
    if args.split == "fresh" and not args.hashes_only:
        # One reading of the fresh authors, the full after-run, and no other:
        # not the cases read before the quote rules, not segmentation alone,
        # not the unguarded arm.
        if not args.after or args.segment_only or args.no_guard:
            ap.error(
                "--split fresh reads the fresh authors once, with --after and nothing that "
                "changes what it reads (no --segment-only, no --no-guard); see README"
            )
    pinned = HERE / f"hashes_{args.split}_quotes_before.json"
    if args.hashes_only and pinned.exists():
        sys.exit(f"{pinned.name} exists: the 'before' hashes are pinned once, before B.")
    held = HERE / f"summary_holdout{'_after' if args.after else ''}.json"
    if args.split == "holdout" and held.exists():
        sys.exit(
            f"{held.name} exists: the hold-out has been looked at once already. "
            "Do not re-run it to tune against it; see README."
        )

    t0 = time.time()
    cases_file = ("cases_quotes" if quotes else "cases") + ("_after" if args.after else "")
    cases_file += ".jsonl.xz"
    meta, recs = load(args.split, cases_file)
    CONTROLS, VARIANTS = MC.CONTROLS, MC.VARIANTS
    if quotes:
        CONTROLS = [*MC.CONTROLS, *MC.QUOTE_CONTROLS, "prose"]
        VARIANTS = [*MC.QUOTE_VARIANTS, "prose", *MC.QUOTE_CONTROLS]

    if args.hashes_only:
        rows = _map(_hash_task, [(r, f) for r in recs for f in FLAGS], args.workers)
        pinned.write_text(
            json.dumps(
                {
                    "split": args.split,
                    "commit": subprocess.run(
                        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
                    ).stdout.strip(),
                    "code_hash": code_hash(),
                    "rows": rows,
                },
                indent=0,
            )
            + "\n"
        )
        print(f"{len(rows)} hashes written to {pinned.name}")
        return

    seg_rows = _map(
        _segment_task, [(r, f, quotes) for r in recs for f in FLAGS], args.workers if quotes else 1
    )
    print(f"segmentation: {len(seg_rows)} rows in {time.time() - t0:.0f}s", flush=True)

    score_rows: list[dict] = []
    determinism = None
    if not args.segment_only:
        tasks = []
        for a in sorted({r["author"] for r in recs}):
            for pair in (("paste", "paste_word"), ("docx", "pdf")):
                tasks.append(
                    (
                        a,
                        meta["baselines"][a],
                        [r for r in recs if r["author"] == a and r["input"] in pair],
                    )
                )
        ctx = mp.get_context("spawn")
        with ctx.Pool(args.workers, initializer=_set_guard, initargs=(NO_GUARD[0],)) as pool:
            for k, rows in enumerate(pool.imap_unordered(_cached_task, tasks), 1):
                score_rows += rows
                print(f"scored {k}/{len(tasks)} tasks ({time.time() - t0:.0f}s)", flush=True)
        with ctx.Pool(1, initializer=_set_guard, initargs=(NO_GUARD[0],)) as pool:
            determinism = pool.apply(_determinism_check, (meta["baselines"], recs))
        score_rows.sort(key=lambda r: (r["case_id"], r["flag"]))
        # The main run's rows may come from build/score_cache; the check above
        # always scores fresh, so the two must agree (stale cache guard).
        main_run = [r["deviation"] for r in score_rows if r["case_id"] == determinism["case_id"]]
        determinism["main_run_deviations"] = main_run
        determinism["main_run_matches_fresh"] = main_run == determinism["deviations"][:2]
        assert determinism["main_run_matches_fresh"], determinism

    variants = [v for v in VARIANTS if any(r["variant"] == v for r in recs)]
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    summary = {
        "split": args.split,
        "authors": sorted({r["author"] for r in recs}),
        "commit": commit,
        "code_hash": code_hash(),
        "flags": {k: v for k, v in PILOT_ENV.items() if k != "ORIGINAL_DB"},
        "libreoffice": meta["libreoffice"],
        "n_records": len(recs),
        "segmentation_by_variant": seg_summary(seg_rows, lambda r: r["variant"]),
        "segmentation_by_format": seg_summary(
            seg_rows, lambda r: "prose only" if r["variant"] in CONTROLS else r["format"]
        ),
        "determinism": determinism,
        "runtime_seconds": round(time.time() - t0),
    }
    if score_rows:
        summary["reading"] = reading_summary(score_rows)
        summary["extraction"] = extraction_summary(recs, score_rows)
    if quotes:
        summary["quotes"] = quotes_summary(seg_rows)
        summary["cases"] = cases_file
        summary["guard"] = not NO_GUARD[0]
        if args.after:
            summary["criteria"] = criteria(seg_rows, args.split)
    if args.split == "holdout":
        summary["HOLDOUT_LOOKED_AT"] = {
            "at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "note": "Computed once and not reported. Any rule tuned after this date has "
            "seen these numbers only if someone opened this file; say so if you did.",
        }
    # A segmentation-only run has no reading or extraction sections, so it
    # never overwrites a full run's files.
    stem = args.split + ("_quotes" if quotes else "") + ("_after" if args.after else "")
    stem += "_no_guard" if args.no_guard else ""
    stem += "_segment_only" if args.segment_only else ""
    (HERE / f"rows_{stem}.json").write_text(
        json.dumps({"segmentation": seg_rows, "scores": score_rows}, indent=0) + "\n"
    )
    (HERE / f"summary_{stem}.json").write_text(
        json.dumps(summary, indent=1, sort_keys=True) + "\n"
    )
    if args.split == "dev" and score_rows:
        tables = render_tables(summary, variants) if not quotes else quotes_table(summary)
        tag = stem  # dev, dev_after, dev_quotes, dev_quotes_after (+ _no_guard)
        (HERE / f"tables_{tag}.md").write_text(tables + "\n")
        readme = HERE / "README.md"
        if readme.exists() and not quotes:
            txt = readme.read_text()
            new = re.sub(
                rf"(<!-- tables:{tag} -->\n).*?(<!-- /tables:{tag} -->)",
                lambda m: m.group(1) + tables + "\n" + m.group(2),
                txt,
                flags=re.S,
            )
            readme.write_text(new)
    for name, c in summary.get("criteria", {}).items():
        if "verdict" in c:
            print(f"criterion {name}: {c['verdict']}", flush=True)
    print(f"done in {time.time() - t0:.0f}s: summary_{stem}.json", flush=True)


if __name__ == "__main__":
    main()
