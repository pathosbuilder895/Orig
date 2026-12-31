"""Read a paper against the student's own past papers and the class (``CLASS_READING``).

Report-only and staff-only. Never changes ``deviation_score``, the recommended
action or any stored vector.

Plain version, for a teacher: today's score asks how far a paper sits from the
student's past papers. This reading asks a better question: does it sit closer
to this student's past papers than classmates' papers do? First it takes out
what the whole class shares (on this assignment, when enough classmates wrote
it), because that says nothing about who wrote the paper. Then it plays down
the ways classmates' writing changes from one of their own papers to the next,
because those changes are normal. What is left is compared.

Technical version. Three views of each paper, all already kept per approved
paper by ``original/rule_d/``: character n-grams, topic-masked n-grams, and the
habit vector (z-scores against ``pattern_distance_v1.json`` times the tier and
steadiness weights). In each view:

1. Class mean removed: past papers by the classmates' mean, the new paper by the
   mean of classmates' papers on the same assignment when at least
   ``MIN_SAME_ASSIGNMENT`` classmates have one, else the same class mean.
2. Within-writer damping: with R the classmates' papers (each scaled to length 1)
   minus their own writer's mean, similarities use (I + R'R / (DAMPING s2))^-1,
   s2 the mean squared row of R (a regularised within-class whitening, WCCN). Learned from the class
   itself; nothing about writers is shipped with the code.
3. Cosine of the new paper with the student's mean past paper, then z-scored both
   ways: against the same paper read with each classmate's past papers, and
   against classmates' papers read with this student's (S-norm).

The reading is the plain sum of the three views. When enough classmates wrote the
same assignment, each of their papers on it is read the same way against their own
past papers; if many read unlike their own writer, the assignment changed how
everyone writes, and "reads less like" becomes "can't tell".
 Everything runs on the papers'
inner products, and profiles are held packed, so a full class stays small in memory.

Classmates are counted, never named. Below the floors it says it cannot tell.
Evidence and limits: ``validation/class_reading/README.md``. Not validated on
student writing.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np

FLAG = "CLASS_READING"
MODES = ("off", "shadow", "on")
EVIDENCE_KEY = "class_reading"
VIEWS = ("char", "masked", "habits")
VIEW_NAMES = {
    "char": "Words and spelling",
    "masked": "Sentence shape, with topic words hidden",
    "habits": "Writing habits",
}

MIN_PAST_PAPERS = 3
MIN_CLASSMATES = 8
MIN_CLASSMATE_PAPERS = 2
MAX_CLASSMATES = 24
MAX_PAPERS = 8  # newest per writer, to bound the work
MIN_SAME_ASSIGNMENT = 5
MIN_NEW_WORDS = 300
# More of the class's own papers on an assignment reading unlike their writers than
# this, and a "less like" answer is held back (on ordinary papers it is about 6 in 100).
MOVED_SHARE = 0.2
DAMPING = 1.0
SPREAD_FLOOR = 0.03
STEP_CAP = 4.0
BLOCK = 4096  # columns held in full at once
# The two lines, by how many classmates were compared: below the first the paper
# reads less like the student, at or above the second it reads like them, and in
# between it can't tell. Set on build writers so that each clear answer was wrong
# for at most 5 papers in 100 (validation/class_reading/), never on check writers.
LINES = ((8, 2.98, 5.10), (12, 2.40, 4.46), (24, 1.90, 3.68))
# Those lines were set on 500-word papers. A longer paper reads closer to its own
# writer, so the lower line rises this much each time the length doubles, up to
# 4,000 words. The upper line stays: other writers' papers do not read closer with
# length. Set on openly licensed papers and checked once on 208 new authors.
LINE_RISE = 0.36
LINE_WORDS = (500, 4000)

# CLASS_READING_ACTION (off by default, exactly ``on`` turns it on): the reading may
# move the recommended action. "verdict" (the rule in use) reads the two lines above:
# "reads less like" flagged, "reads like" and "can't tell" not flagged; a "less like"
# held back because the assignment moved the class has no opinion. It has no fitted
# number: refitting a line or adding deviation_score did no better on PELIC writing
# classes (validation/real_writers/README_pelic.md). "line" (not used) flags a paper
# when total - ACTION_K * deviation_score is below ACTION_LINE, on the raw
# deviation_score scale (0 to 1). Tested on adult English learners' class writing only.
ACTION_FLAG = "CLASS_READING_ACTION"
ACTION_RULES = ("verdict", "line")
ACTION_RULE = "verdict"
ACTION_LINE: float | None = None
ACTION_K = 0.0


def check_rule(name: str) -> str:
    """The rule's name, or ValueError for one ``action_rule`` does not know."""
    if name not in ACTION_RULES:
        raise ValueError(f"unknown class reading action rule {name!r}")
    return name


check_rule(ACTION_RULE)

SUMMARIES = {
    "like": "Set against the class, this paper reads like this student’s past papers.",
    "cant_tell": "Set against the class, this paper sits in between, so Original can’t tell.",
    "less_like": "Set against the class, this paper reads less like this student’s past papers "
    "than their own work usually does.",
    "held": "This assignment changed how much of the class writes, so Original can’t tell.",
}

# Added to a "can't tell" summary only while CLASS_READING_ACTION is on, where "can't
# tell" lowers schedule_conversation and so must not read as a clearance.
NOT_A_CLEARANCE = " That is not a sign the student wrote it."

TESTING_NOTE = (
    "Testing phase: not validated on student writing. Classmates are counted, never named. "
    "A reading is a reason to talk, not proof of who wrote a paper."
)


def mode() -> str:
    """``CLASS_READING``; unset means ``on`` (owner decision, 2026-12-24). A value
    someone typed is never read as on: anything but a known word is ``off``."""
    raw = os.environ.get(FLAG, "on").strip().lower()
    return raw if raw in MODES else "off"


# ── the pure core ────────────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def _habit_scale() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(mean, spread, weight) per habit; weight 0 leaves a habit out."""
    from .constants import ALL_FEATURE_CODES, FEATURE_TIER, TIER_WEIGHTS
    from .features.baseline_scope import NOT_COMPUTED_FOR_BASELINES_MASK
    from .quantum.pattern_distance import load_reference
    from .steady_habits import steadiness_factor

    ref = load_reference()
    steady = steadiness_factor()
    if ref is None or steady is None:
        raise RuntimeError("class reading: the habit reference is missing")
    mean = np.asarray(ref["mean"], dtype=float)
    sd = np.asarray(ref["sd"], dtype=float)
    tier = np.array([float(TIER_WEIGHTS.get(FEATURE_TIER[c], 1.0)) for c in ALL_FEATURE_CODES])
    # The reference floors a spread at 0.005: such a habit never moved there.
    keep = (sd > 0.005 + 1e-9) & ~np.asarray(NOT_COMPUTED_FOR_BASELINES_MASK, dtype=bool)
    return mean, sd, tier * np.asarray(steady, dtype=float) * keep


def habit_row(vector: Any) -> np.ndarray:
    mean, sd, weight = _habit_scale()
    z = np.clip((np.asarray(vector, dtype=float) - mean) / sd, -STEP_CAP, STEP_CAP)
    return z * weight


Packed = tuple[np.ndarray, np.ndarray]


def pack(profile: dict) -> Packed:
    """A sparse {index: weight} profile as two short arrays, indices in order. A
    class's profiles as plain dicts took over 400 MB, too much for the pilot server."""
    cols = np.fromiter((int(k) for k in profile), dtype=np.int32, count=len(profile))
    vals = np.fromiter(profile.values(), dtype=np.float32, count=len(profile))
    order = np.argsort(cols, kind="stable")
    return cols[order], vals[order]


def _sparse_gram(profiles: Sequence[Packed]) -> np.ndarray:
    """Inner products of packed profiles, a block of columns at a time."""
    n = len(profiles)
    gram = np.zeros((n, n))
    width = max((int(c[-1]) + 1 for c, _ in profiles if len(c)), default=0)
    for lo in range(0, width, BLOCK):
        block = np.zeros((n, BLOCK), dtype=np.float32)
        for row, (cols, vals) in zip(block, profiles, strict=True):
            a, b = np.searchsorted(cols, (lo, lo + BLOCK))
            row[cols[a:b] - lo] = vals[a:b]
        gram += block @ block.T
    return gram


def _rows_from_gram(gram: np.ndarray) -> np.ndarray:
    """One short row per paper with exactly these inner products."""
    e, v = np.linalg.eigh((gram + gram.T) / 2)
    keep = e > max(float(e[-1]), 1e-12) * 1e-10
    return v[:, keep] * np.sqrt(e[keep])


def _unit(a: np.ndarray) -> np.ndarray:
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-9)


def read_view(
    rows: np.ndarray, new: int, past: list[int], mates: list[list[int]], same: list[int]
) -> tuple[float, int]:
    """One view: (its value, how many classmates' past papers read closer to the new
    paper than the student's own). Every argument after ``rows`` is a row number.
    ``same``: classmates' papers on this assignment, empty when too few have one."""
    everyone = [i for m in mates for i in m]
    centre = rows[everyone].mean(0)
    on_task = same or everyone
    task_centre = rows[on_task].mean(0)
    own = [_unit(rows[m] - centre) for m in mates]
    r = np.vstack([m - m.mean(0) for m in own])
    scale = max(float((r * r).sum()) / len(r), 1e-12)
    # (I + R'R/c)^-1, through a solve as wide as the rows are long.
    damp = np.linalg.inv(np.eye(rows.shape[1]) + r.T @ r / (DAMPING * scale))
    chol = np.linalg.cholesky((damp + damp.T) / 2)

    def like(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return _unit(a @ chol) @ _unit(b @ chol)

    paper = rows[new] - task_centre
    student = _unit(rows[past] - centre).mean(0)
    likeness = float(like(student[None], paper)[0])
    by_mate = like(np.vstack([m.mean(0) for m in own]), paper)
    other_papers = like(rows[on_task] - task_centre, student)
    a = (likeness - by_mate.mean()) / (by_mate.std() + SPREAD_FLOOR)
    b = (likeness - other_papers.mean()) / (other_papers.std() + SPREAD_FLOOR)
    return float((a + b) / 2), int((by_mate > likeness).sum())


@dataclass(frozen=True)
class Paper:
    char: Packed
    masked: Packed
    vector: Any
    same_assignment: bool = False
    words: int = 0  # only used to place the lower line
    text: str = ""  # only read by flag_signs.py


@dataclass(frozen=True)
class Reading:
    values: dict[str, float]  # per view, higher = more like the student
    closer: dict[str, int]  # per view, classmates whose past papers read closer
    classmates: int
    same_assignment: int  # classmates whose paper on this assignment was used, else 0
    own_totals: tuple[float, ...] = ()  # those classmates' own papers, read the same way
    words: float = LINE_WORDS[0]  # the length the lower line is placed for

    @property
    def total(self) -> float:
        return float(sum(self.values.values()))


def read(new: Paper, past: Sequence[Paper], mates: Sequence[Sequence[Paper]]) -> Reading:
    papers = [new, *past, *(p for m in mates for p in m)]
    past_ix = list(range(1, 1 + len(past)))
    ix, at = [], 1 + len(past)
    for m in mates:
        ix.append(list(range(at, at + len(m))))
        at += len(m)
    on_task = sum(any(p.same_assignment for p in m) for m in mates)
    if on_task < MIN_SAME_ASSIGNMENT:
        on_task = 0
    same = [i for m in ix for i in m if on_task and papers[i].same_assignment]
    # The same reading of each classmate's own paper on this assignment, against that
    # classmate's other papers: does the assignment make honest papers read unlike?
    own = []
    for j, (m, i) in enumerate(zip(mates, ix, strict=True)):
        task = [n for n, p in zip(i, m, strict=True) if p.same_assignment]
        rest = [n for n, p in zip(i, m, strict=True) if not p.same_assignment]
        if on_task and task and len(rest) >= MIN_CLASSMATE_PAPERS:
            others = ix[:j] + ix[j + 1 :]
            left = {n for o in others for n in o}
            own.append((task[-1], rest, others, [n for n in same if n in left]))
    own_totals = [0.0] * len(own)
    values, closer = {}, {}
    for view in VIEWS:
        if view == "habits":
            rows = np.vstack([habit_row(p.vector) for p in papers])
        else:
            rows = _rows_from_gram(_sparse_gram([getattr(p, view) for p in papers]))
        values[view], closer[view] = read_view(rows, 0, past_ix, ix, same)
        for k, args in enumerate(own):
            own_totals[k] += read_view(rows, *args)[0]
    # The shorter side sets the length: a long paper against short ones is no easier.
    words = min(new.words, float(np.median([p.words for p in past])))
    return Reading(values, closer, len(mates), on_task, tuple(own_totals), words)


def lines_for(classmates: int, words: float = LINE_WORDS[0]) -> tuple[float, float]:
    """The two lines for this many classmates, straight lines in 1/n between the measured
    ones, the lower one raised for papers over 500 words."""
    n, low, high = (np.array(c, dtype=float) for c in zip(*LINES, strict=True))
    at = 1.0 / max(classmates, 1)
    x = (1.0 / n)[::-1]
    rise = LINE_RISE * float(np.log2(np.clip(words, *LINE_WORDS) / LINE_WORDS[0]))
    return float(np.interp(at, x, low[::-1])) + rise, float(np.interp(at, x, high[::-1]))


def verdict(total: float, classmates: int, words: float = LINE_WORDS[0]) -> str:
    low, high = lines_for(classmates, words)
    return "like" if total >= high else "less_like" if total < low else "cant_tell"


def action_mode() -> str:
    """``CLASS_READING_ACTION``: ``on`` only when set to exactly ``on``."""
    return "on" if os.environ.get(ACTION_FLAG) == "on" else "off"


def action_rule(total: float, classmates: int, words: float, deviation_score: float) -> bool | None:
    """True = flagged, False = not flagged, None = no opinion, by ``ACTION_RULE``."""
    if ACTION_RULE == "verdict":
        # "Can't tell" is not flagged: on PELIC writing classes (open half, one section
        # left out at a time) flagging only "reads less like" cleared 85% of own papers
        # and caught 86% of other writers' papers (validation/real_writers/README_pelic.md).
        return verdict(total, classmates, words) == "less_like"
    if ACTION_RULE == "line":
        if ACTION_LINE is None:
            return None
        return bool(total - ACTION_K * deviation_score < ACTION_LINE)
    raise ValueError(f"unknown class reading action rule {ACTION_RULE!r}")


def move_action(action: str, flagged: bool | None, catastrophic: bool) -> str:
    """Up to schedule_conversation from no_action or monitor when flagged, down to
    monitor from schedule_conversation when not; escalate and catastrophic drift stay."""
    if action == "escalate" or catastrophic:
        return action
    if flagged is True and action in ("no_action", "monitor"):
        return "schedule_conversation"
    if flagged is False and action == "schedule_conversation":
        return "monitor"
    return action


def action_for(
    block: dict[str, Any],
    total: float | None,
    words: float | None,
    action: str,
    deviation_score: float,
    catastrophic: bool,
) -> dict[str, Any] | None:
    """``recommendation.class_reading_action``, or None when there is no reading (a
    floor not met). A "less like" held back because the assignment moved the class
    has no opinion, so it never moves the action."""
    if block.get("status") != "ready" or total is None:
        return None
    held = str(block.get("summary", "")).startswith(SUMMARIES["held"])
    flagged = (
        None
        if held
        else action_rule(
            total, block["classmates"], LINE_WORDS[0] if words is None else words, deviation_score
        )
    )
    to = move_action(action, flagged, catastrophic)
    return {"rule": ACTION_RULE, "from": action, "to": to, "applied": to != action}


def assignment_moved_class(r: Reading) -> tuple[bool, int]:
    """(did it, how many classmates' own papers on it read less like their writer).
    When more than ``MOVED_SHARE`` of them do, "less like" says nothing about a student."""
    low, _ = lines_for(r.classmates, r.words)
    unlike = sum(t < low for t in r.own_totals)
    enough = len(r.own_totals) >= MIN_SAME_ASSIGNMENT
    return enough and unlike > MOVED_SHARE * len(r.own_totals), unlike


# ── the live-stack glue ──────────────────────────────────────────────────────


def inconclusive(reason: str, classmates: int = 0) -> dict[str, Any]:
    return {
        "status": "inconclusive",
        "reason": reason,
        "classmates": classmates,
        "min_classmates": MIN_CLASSMATES,
        "note": TESTING_NOTE,
    }


class _Puts:
    """The repository, remembering whose profiles were written during this reading."""

    def __init__(self, repo: Any) -> None:
        self._repo = repo
        self.wrote: set[str] = set()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)

    def put_rule_d_profile(self, student_id: str, sha: str, profile: dict) -> None:
        self.wrote.add(student_id)
        self._repo.put_rule_d_profile(student_id, sha, profile)

    def drop_erased(self) -> None:
        """Leave no row behind for a student erased while this ran."""
        for sid in self.wrote:
            if self._repo.get(sid) is None:
                self._repo.delete_rule_d_profiles(sid)


def _approved_papers(state, sources, profiles_of, key: str, skip: str) -> list[Paper]:
    """The newest approved papers of one writer. ``skip``: the paper being analysed,
    when it is already among the student's own (never applied to a classmate, whose
    identical paper is exactly what a teacher needs to see)."""
    from .classmates import _approved_flags, _sha, assignment_key
    from .rule_d.core import word_count

    samples = list(getattr(state, "samples", []) or [])
    want: dict[str, tuple[bool, int, str]] = {}
    for s, ok in zip(samples, _approved_flags(samples, sources), strict=True):
        sha = _sha(getattr(s, "text", None))
        if ok and sha and sha != skip and s.text.strip():
            want.pop(sha, None)
            on_task = bool(key) and assignment_key(getattr(s, "assignment", "")) == key
            want[sha] = (on_task, word_count(s.text), s.text)
    if not want:
        return []
    keep = dict(list(want.items())[-MAX_PAPERS:])
    # A score made on another measurement hands over a view of the student; the
    # standard vectors travel with it, and this reading always uses those.
    vectors = getattr(state, "_standard_vectors", None)
    standard = {
        _sha(getattr(s, "text", None)): v for s, v in zip(samples, vectors or [], strict=False)
    }
    return [
        Paper(
            pack(p["char"]),
            pack(p["masked"]),
            standard.get(p["sha"], p["vector"]),
            *keep[p["sha"]],
        )
        for p in profiles_of(state)
        if p["sha"] in keep
    ]


def _signs(new: Paper, past: list[Paper], mates: list[list[Paper]], r: Reading) -> dict | None:
    """The five signs of a false flag (flag_signs.py); None if they can't be read, so a
    fault there never costs the class reading."""
    from . import flag_signs

    try:

        def marked(papers: Sequence[Paper]) -> list[flag_signs.Marks]:
            return [flag_signs.marks(p.text, p.vector) for p in papers[-flag_signs.PAPERS :]]

        return flag_signs.read(
            marked([new])[0],
            marked(past),
            [marked(m) for m in mates],
            r.total,
            lines_for(r.classmates, r.words),
        )
    except Exception:
        logging.getLogger(__name__).exception("signs of a false flag failed; omitted")
        return None


def observe_for(**kw: Any) -> tuple[dict[str, Any], float | None]:
    """(the block for the staff evidence, the total for the log line); see ``observe``."""
    block, total, _ = observe(**kw)
    return block, total


def observe(
    *,
    repo: Any,
    state: Any,
    sources: Sequence[str] | None,
    text: str,
    vector: Any,
    assignment: str,
    measurement: str,
    peer_states: Sequence[Any],
    sources_of: Callable[[str, Sequence[Any]], Sequence[str] | None],
    feature_fn: Callable[[str], np.ndarray],
) -> tuple[dict[str, Any], float | None, float | None]:
    """(the block for the staff evidence, the total for the log line, the length the
    lower line is placed for; both None without a reading).

    ``peer_states`` is the same workspace's students; the tenant is checked again
    here and the student is left out, as rule D and classmates.py do."""
    from .classmates import _approved_flags, _sha, assignment_key
    from .features.feature_flags import measuring
    from .measurement import DEFAULT as STANDARD
    from .principal import tenant_of
    from .rule_d import textprofile
    from .rule_d.core import word_count
    from .rule_d.service import sync_profiles

    if word_count(text) < MIN_NEW_WORDS:
        return inconclusive(f"The paper needs at least {MIN_NEW_WORDS} words."), None, None
    key, skip = assignment_key(assignment), _sha(text)
    tenant = tenant_of(state.student_id)

    def usable(samples, src, leave: str = "") -> int:
        ok = _approved_flags(samples, src)
        shas = {_sha(s.text) for s, o in zip(samples, ok, strict=True) if o and s.text}
        return len(shas - {leave})

    have = usable(state.samples, sources, skip)
    if have < MIN_PAST_PAPERS:
        return (
            inconclusive(
                f"This student needs at least {MIN_PAST_PAPERS} approved past papers "
                f"(they have {have})."
            ),
            None,
            None,
        )

    # Cheapest checks first: the approval lookup runs only until the class is full.
    def order(peer):
        held = [x for x in peer.samples if (x.auth_weight or 0) > 0]
        on_task = bool(key) and any(assignment_key(x.assignment) == key for x in held)
        return not on_task, -min(len(held), MAX_PAPERS), _sha(peer.student_id)

    found = []
    for peer in sorted(
        (
            p
            for p in peer_states
            if p.student_id != state.student_id
            and tenant_of(p.student_id) == tenant
            and len(p.samples) >= MIN_CLASSMATE_PAPERS
        ),
        key=order,
    ):
        src = sources_of(peer.student_id, peer.samples)
        if usable(peer.samples, src) >= MIN_CLASSMATE_PAPERS:
            found.append((peer, src))
        if len(found) == MAX_CLASSMATES:
            break
    if len(found) < MIN_CLASSMATES:
        return (
            inconclusive(
                f"Not enough classmates yet. This needs at least {MIN_CLASSMATES} classmates with "
                f"{MIN_CLASSMATE_PAPERS} approved papers each (found {len(found)}).",
                len(found),
            ),
            None,
            None,
        )

    rows = _Puts(repo)

    def profiles_of(who):
        return sync_profiles(rows, who, feature_fn)

    past = _approved_papers(state, sources, profiles_of, key, skip)
    mates = [_approved_papers(peer, src, profiles_of, key, "") for peer, src in found]
    rows.drop_erased()
    vecs = textprofile.vectorizers()
    if callable(vector):  # counted only once the floors are met
        vector = vector()
    if measurement != STANDARD:
        # The lines were set and checked on the standard habit counts, so the new
        # paper is counted that way here too, one extra time.
        with measuring(STANDARD):
            vector = feature_fn(text)
    new = Paper(
        pack(vecs["char"].profile(text)),
        pack(vecs["masked"].profile(text)),
        vector,
        words=word_count(text),
        text=text,
    )
    r = read(new, past, mates)
    reading = verdict(r.total, r.classmates, r.words)
    moved, unlike = assignment_moved_class(r)
    held = moved and reading == "less_like"
    if held:
        reading = "cant_tell"
    return (
        {
            "status": "ready",
            "reading": reading,
            "summary": SUMMARIES["held" if held else reading]
            + (NOT_A_CLEARANCE if reading == "cant_tell" and action_mode() == "on" else ""),
            "assignment_check": {
                "classmates": len(r.own_totals),
                "unlike_themselves": unlike,
                "moved_class": moved,
            }
            if r.own_totals
            else None,
            "classmates": r.classmates,
            "min_classmates": MIN_CLASSMATES,
            "past_papers": len(past),
            "same_assignment_used": r.same_assignment,
            "views": [{"key": v, "name": VIEW_NAMES[v], "closer": r.closer[v]} for v in VIEWS],
            "signs": _signs(new, past, mates, r),
            "note": TESTING_NOTE,
        },
        r.total,
        r.words,
    )
