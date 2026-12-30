"""A writer fingerprint as a second opinion beside the class reading (``WRITER_FINGERPRINT``).

Off by default, report-only and staff-only. Never changes ``deviation_score``, the
recommended action, or the class reading's own answer.

Plain version: a small language model, trained by its authors to put two texts by one
person close together, turns a paper into 512 numbers. Those numbers go through the
same comparison as the class reading's other three views (``class_reading.read_view``).
It separates writers better than the habits do, but nobody can say what any of the 512
numbers means, so it is never shown as a reason and never blended into an answer that
has reasons. Whether it may ever count is the owner's decision.

The model (LUAR, Rivera-Soto et al. 2021, trained on Reddit posts) is not in the repo:
``scripts/build_writer_fingerprint.py`` makes an 8-bit copy in a folder that
``WRITER_FINGERPRINT_DIR`` names. No folder, a missing package (``onnxruntime``,
``tokenizers``: ``requirements-fingerprint.txt``) or a model that does not give the
recorded numbers for a fixed sentence: nothing is computed and today's reading stands.

Evidence and limits: ``docs/research/2026-12-30-writer-fingerprint.md``.
Not validated on student writing.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

FLAG = "WRITER_FINGERPRINT"
DIR = "WRITER_FINGERPRINT_DIR"
MODES = ("off", "shadow", "on")
KEY = "fingerprint"  # in a stored rule D profile and in the staff evidence block
SPEC = Path(__file__).resolve().parent / "data" / "writer_fingerprint_v1.json"

PIECE = 32  # tokens per piece, as measured in the study
MAX_PIECES = 160  # about 4,000 words; bounds the time one paper can take
BATCH = 8
MAX_NEW = 24  # past papers read in one request; the rest wait for the next one
BOS, PAD, EOS = 0, 1, 2

_WHO = "Second opinion, from a computer model: "
SUMMARIES = {
    "like": _WHO + "this paper reads like this student’s past papers.",
    "cant_tell": _WHO + "it can’t tell.",
    "less_like": _WHO + "this paper reads less like this student’s past papers than their "
    "own work usually does.",
    "held": _WHO + "this assignment changed how much of the class writes, so it can’t tell.",
}
NOTE = "The model can’t give reasons, so it never changes the reading above."


def mode() -> str:
    """``WRITER_FINGERPRINT``; unset, or any word but shadow and on, is ``off``."""
    raw = os.environ.get(FLAG, "off").strip().lower()
    return raw if raw in MODES else "off"


@lru_cache(maxsize=1)
def spec() -> dict[str, Any]:
    """Weights, lines and the model's check numbers (set by the study, no paper text)."""
    return json.loads(SPEC.read_text(encoding="utf-8"))


class Model:
    """The 8-bit model in a folder. One processor thread; not kept in a memory arena."""

    def __init__(self, folder: Path) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        self._tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tok.no_truncation()
        self._tok.no_padding()
        self._net = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        with np.load(folder / "head.npz") as head:  # plain arrays, no pickle
            self._weight, self._bias = head["weight"], head["bias"]

    def __call__(self, text: str) -> np.ndarray:
        ids = self._tok.encode(text, add_special_tokens=False).ids[: PIECE * MAX_PIECES]
        pieces = [ids[a : a + PIECE] for a in range(0, len(ids), PIECE)] or [[]]
        if len(pieces) > 1 and len(pieces[-1]) < PIECE // 2:
            pieces.pop()
        tokens = np.full((len(pieces), PIECE + 2), PAD, dtype=np.int64)
        mask = np.zeros_like(tokens)
        for row, on, piece in zip(tokens, mask, pieces, strict=True):
            row[: len(piece) + 2] = [BOS, *piece, EOS]
            on[: len(piece) + 2] = 1
        means = np.concatenate(
            [
                self._net.run(
                    None,
                    {"input_ids": tokens[a : a + BATCH], "attention_mask": mask[a : a + BATCH]},
                )[0]
                for a in range(0, len(tokens), BATCH)
            ]
        )
        # The model's own last step: pieces attend to each other, then the largest
        # value of each column, then one linear layer.
        pull = means @ means.T / np.sqrt(means.shape[1])
        pull = np.exp(pull - pull.max(axis=1, keepdims=True))
        pull /= pull.sum(axis=1, keepdims=True)
        out = self._weight @ (pull @ means).max(axis=0) + self._bias
        return out / max(float(np.linalg.norm(out)), 1e-9)


_lock = threading.Lock()
_loaded: dict[str, Model | None] = {}


def model() -> Model | None:
    """The model once per folder, or None (said once in the log) when it can't be used."""
    folder = os.environ.get(DIR, "").strip()
    with _lock:
        if folder not in _loaded:
            _loaded[folder] = _load(folder)
        return _loaded[folder]


def _load(folder: str) -> Model | None:
    if not folder:
        log.warning("writer_fingerprint: %s is not set; not computed", DIR)
        return None
    try:
        found = Model(Path(folder))
        check = spec()["check"]
        got = float(found(check["text"]) @ np.asarray(check["vector"], dtype=float))
    except Exception:  # a report-only extra must never fail a reading
        log.exception("writer_fingerprint: the model could not be loaded; not computed")
        return None
    if not got >= check["min_cosine"]:
        log.warning("writer_fingerprint: this is not the measured model (%.4f); not used", got)
        return None
    return found


def of_text(text: str, use: Model) -> list[float] | None:
    """The paper's 512 numbers, or None when the model fails on it: today's reading then
    goes on without the second opinion."""
    from .features.matter import without_page_breaks

    try:
        return [round(float(x), 5) for x in use(without_page_breaks(text))]
    except Exception:
        log.exception("writer_fingerprint: a paper could not be read; left out")
        return None


def stored(profile: dict) -> list[float] | None:
    """The fingerprint kept with a past paper, unless another model made it."""
    held = profile.get(KEY)
    if isinstance(held, dict) and held.get("model") == spec()["model"]:
        return held["values"]
    return None


def ensure(repo: Any, state: Any, profiles: list[dict], use: Model, limit: int = MAX_NEW) -> int:
    """Make and store the fingerprint of past papers that lack one, at most ``limit``
    (once per paper, in its rule D row, so it is removed with it). Returns how many were
    made. Never raises: a gap only means no second opinion this time."""
    from .rule_d.core import text_sha256

    texts = {text_sha256(s.text): s.text for s in state.samples if isinstance(s.text, str)}
    made = 0
    for profile in profiles:
        sha = profile["sha"]
        if made >= limit:
            break
        if stored(profile) is not None or sha not in texts:
            continue
        values = of_text(texts[sha], use)
        if values is None:
            break
        try:
            # Reading a paper takes a moment: one removed meanwhile keeps no row.
            if sha in repo.get_rule_d_profiles(state.student_id):
                kept = {**profile, KEY: {"model": spec()["model"], "values": values}}
                repo.put_rule_d_profile(state.student_id, sha, kept)
                profile[KEY] = kept[KEY]
                made += 1
        except Exception:
            log.exception("writer_fingerprint: a past paper's numbers could not be kept")
            break
    return made


def lines_for(classmates: int) -> tuple[float, float]:
    """The two lines for this many classmates, straight in 1/n between the measured ones."""
    n, low, high = (np.array(c, dtype=float) for c in zip(*spec()["lines"], strict=True))
    x, at = (1.0 / n)[::-1], 1.0 / max(classmates, 1)
    return float(np.interp(at, x, low[::-1])), float(np.interp(at, x, high[::-1]))


def total(values: dict[str, float]) -> float:
    """The four views together: ``values`` by view name, the fingerprint under ``KEY``."""
    return float(sum(w * values[v] for v, w in spec()["weights"].items()))


def block(
    values: dict[str, float], own: list[dict[str, float]], classmates: int, moved: Callable
) -> dict[str, Any]:
    """The staff block; ``total`` in it is for the log line only and is taken out before
    the block is sent (NORTH_STAR rule 2: no number as a verdict). ``own``: classmates'
    own papers on this assignment read the same way; ``moved``: the class reading's rule
    for how many of them may read unlike their writer before "less like" is held back."""
    low, high = lines_for(classmates)
    t = total(values)
    reading = "like" if t >= high else "less_like" if t < low else "cant_tell"
    held = reading == "less_like" and moved(sum(total(o) < low for o in own), len(own))
    if held:
        reading = "cant_tell"
    return {
        "reading": reading,
        "summary": SUMMARIES["held" if held else reading],
        "counts": False,
        "note": NOTE,
        "total": t,
    }
