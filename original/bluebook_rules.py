"""bluebook_rules.py — pure Bluebook self-serve rules (no I/O).

Kept free of FastAPI and the repository so each rule is testable on its own:
exam availability windows, free-tier caps, product-dependent response
shaping, warnings validation, and the CSV export.

See docs/superpowers/specs/2026-09-17-bluebook-standalone-backend-design.md
(Section 3 and the 2026-09-28 amendment).
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

# ── Free-tier caps (self-serve workspaces only) ───────────────────────────────
SELF_SERVE_PLAN = "self_serve"
MAX_ENROLLED_STUDENTS = 200
MAX_EXAMS = 50
MAX_SUBMISSIONS_PER_MONTH = 500

# ── Input bounds ──────────────────────────────────────────────────────────────
MAX_TEXT_CHARS = 200_000
MAX_WARNINGS = 500
MAX_ROSTER_BATCH = 500
MAX_QUESTIONS = 20
MAX_QUESTION_CHARS = 8000
MAX_MARK_CHARS = 20
MAX_FEEDBACK_CHARS = 5000
_WARNING_FIELD_CHARS = 40

# Fields only a tenant that bought Original may see: they are Original's
# stylometric and AI readings. Keys as the repository's submission dicts
# spell them.
SCORE_FIELDS = ("stylometric", "aiScore")


def is_self_serve(tenant: dict | None) -> bool:
    return bool(tenant) and (tenant.get("meta") or {}).get("plan") == SELF_SERVE_PLAN


# ── Time ──────────────────────────────────────────────────────────────────────


def now_utc() -> datetime:
    return datetime.now(UTC)


def parse_instant(value) -> datetime | None:
    """ISO-8601 string -> aware UTC datetime. Empty/None -> None. A naive
    value is taken as UTC. Raises ValueError on anything unparseable."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


# ── Exam availability ─────────────────────────────────────────────────────────

DRAFT, UPCOMING, OPEN, CLOSED = "draft", "upcoming", "open", "closed"


def exam_state(exam: dict, now: datetime) -> str:
    """draft | upcoming | open | closed.

    DRAFT status is never visible to students. A NULL ``opens_at`` means open
    as soon as the exam leaves DRAFT; a NULL ``closes_at`` means it never
    auto-closes. ``CLOSED``/``ARCHIVED`` status closes it regardless.
    """
    status = (exam.get("status") or "DRAFT").upper()
    if status == "DRAFT":
        return DRAFT
    if status in ("CLOSED", "ARCHIVED"):
        return CLOSED
    opens = parse_instant(exam.get("opens_at"))
    closes = parse_instant(exam.get("closes_at"))
    if opens is not None and now < opens:
        return UPCOMING
    if closes is not None and now >= closes:
        return CLOSED
    return OPEN


def session_seconds(exam: dict, now: datetime, default_minutes: int = 90) -> int | None:
    """Sitting length in seconds: the exam duration, clipped so the pinned
    deadline never passes ``closes_at``. Never below 60 seconds, matching
    the existing session route's floor.

    An untimed collection (``conditions.timed`` is False) has no duration:
    the sitting runs until ``closes_at`` (the deadline is the close time), or
    has no deadline at all (``None``) when the collection never closes. It is
    never given a large stand-in duration."""
    closes = parse_instant(exam.get("closes_at"))
    if not is_timed(exam):
        if closes is None:
            return None
        return max(60, int((closes - now).total_seconds()))
    try:
        minutes = int(exam.get("duration") or default_minutes)
    except (TypeError, ValueError):
        minutes = default_minutes
    seconds = max(60, minutes * 60)
    if closes is not None:
        seconds = min(seconds, int((closes - now).total_seconds()))
    return max(60, seconds)


# ── Collection options (Collections merge, 2026-10-20) ────────────────────────
# Every assignment is one collection; its options live in ``conditions`` so
# no column changes. Missing keys read as the behaviour before the merge:
# timed, in class, no size.

SMALLS_GREATS_CUTOFF = 1000  # words: Smalls are 1,000 and under; Greats are over 1,000
SIZES = ("small", "great")
SETTINGS = ("in_class", "take_home")
IN_CLASS, TAKE_HOME = SETTINGS


def _conditions(exam: dict) -> dict:
    c = exam.get("conditions")
    return c if isinstance(c, dict) else {}


def is_timed(exam: dict) -> bool:
    return _conditions(exam).get("timed") is not False


def setting(exam: dict) -> str:
    return TAKE_HOME if _conditions(exam).get("setting") == TAKE_HOME else IN_CLASS


def size_class(exam: dict) -> str | None:
    """'small' | 'great' | None: the chosen size, else read off the range."""
    chosen = _conditions(exam).get("size")
    if chosen in SIZES:
        return chosen
    lo = int(exam.get("minWords") or 0)
    hi = int(exam.get("maxWords") or 0)
    if lo > SMALLS_GREATS_CUTOFF:
        return "great"
    if 0 < hi <= SMALLS_GREATS_CUTOFF:
        return "small"
    return None


def collection_options(conditions, min_words: int, max_words: int) -> tuple[dict, int, int]:
    """Check a collection's options and apply the size preset.

    Returns ``(conditions, min_words, max_words)``. A Small with no maximum
    gets ``CUTOFF``; a Great with no minimum gets ``CUTOFF + 1``. Raises
    ``ValueError`` (plain wording, shown to the teacher) when the options
    disagree with each other or with the word range."""
    cond = dict(conditions) if isinstance(conditions, dict) else {}
    lo, hi = int(min_words or 0), int(max_words or 0)
    if "timed" in cond and not isinstance(cond["timed"], bool):
        raise ValueError("timed must be true or false")
    if "phonePark" in cond and not isinstance(cond["phonePark"], bool):
        raise ValueError("phonePark must be true or false")
    if "setting" in cond and cond["setting"] not in SETTINGS:
        raise ValueError("setting must be in_class or take_home")
    size = cond.get("size")
    if size is None:
        return cond, lo, hi
    if size not in SIZES:
        raise ValueError("size must be small or great")
    if size == "small":
        if not hi:
            hi = SMALLS_GREATS_CUTOFF
        if hi > SMALLS_GREATS_CUTOFF:
            raise ValueError(
                f"A Small is {SMALLS_GREATS_CUTOFF:,} words or fewer; lower the maximum."
            )
    else:
        if not lo:
            lo = SMALLS_GREATS_CUTOFF + 1
        if lo <= SMALLS_GREATS_CUTOFF:
            raise ValueError(
                f"A Great is over {SMALLS_GREATS_CUTOFF:,} words; raise the minimum above "
                f"{SMALLS_GREATS_CUTOFF:,}."
            )
    if hi and lo > hi:
        raise ValueError("The minimum is above the maximum.")
    return cond, lo, hi


def phone_park_required(exam: dict | None) -> bool:
    """True when the teacher switched phone parking on for this collection.
    Off unless set: every existing collection behaves exactly as before."""
    cond = (exam or {}).get("conditions") or {}
    return isinstance(cond, dict) and cond.get("phonePark") is True


# ── Response shaping ──────────────────────────────────────────────────────────


def shape_for_products(rec: dict, products) -> dict:
    """Drop Original's readings from a submission when the tenant lacks it."""
    if "original" in products:
        return rec
    return {k: v for k, v in rec.items() if k not in SCORE_FIELDS}


# Whether a teacher is offered "Compare with past writing" only on exams whose
# writing-consistency switch was on. The student briefing says so only then, so
# the other students were not told. False offers it on every sealed exam.
COMPARE_NEEDS_SWITCH = True


def can_compare(exam: dict | None) -> bool:
    """Whether a sitting of this stored exam is offered for comparison."""
    if not COMPARE_NEEDS_SWITCH:
        return True
    conditions = (exam or {}).get("conditions")
    return isinstance(conditions, dict) and conditions.get("aiDetect") is True


GRADE_FIELDS = ("mark", "feedback", "graded_at")


def student_view(rec: dict, released: bool = False) -> dict:
    """A submission as its own author sees it: never any score, whatever the
    tenant bought (scores are for staff judgement, not a student display),
    never who graded it, and the mark and feedback only once the teacher has
    released results for the exam.

    ``status`` is dropped too: the seal stores Original's reading there
    (FLAGGED, INCONCLUSIVE), and a student's own data never carries a
    comparison, even where no screen shows it."""
    out = {k: v for k, v in rec.items() if k not in SCORE_FIELDS}
    out.pop("tenant_id", None)
    out.pop("graded_by", None)
    out.pop("status", None)
    # "Next time": the goal left with this paper, in the teacher's words only.
    # The one it was written with is added by the route (my_submission).
    goal = out.pop("next_goal", None)
    out.pop("goal_tried", None)
    out.pop("goal_answer", None)
    if released and goal:
        out["next_goal"] = goal["text"]
    out["results_released"] = bool(released)
    if not released:
        for k in GRADE_FIELDS:
            out.pop(k, None)
    return out


# ── Questions and answers ─────────────────────────────────────────────────────


def clean_questions(raw) -> list[str]:
    """Validate an exam's question list: strings, at most MAX_QUESTIONS, each
    at most MAX_QUESTION_CHARS. Blank entries are dropped. Raises ValueError."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(q, str) for q in raw):
        raise ValueError("questions must be a list of text")
    out = [q.strip() for q in raw if q.strip()]
    if len(out) > MAX_QUESTIONS:
        raise ValueError(f"at most {MAX_QUESTIONS} questions")
    if any(len(q) > MAX_QUESTION_CHARS for q in out):
        raise ValueError(f"each question must be under {MAX_QUESTION_CHARS} characters")
    return out


def joined_prompt(questions: list[str]) -> str:
    """The single-prompt form older clients read: one question as-is, several
    numbered one per paragraph."""
    if len(questions) <= 1:
        return questions[0] if questions else ""
    return "\n\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions))


def clean_answers(raw) -> list[str]:
    """Validate a submission's answers: strings, at most MAX_QUESTIONS.
    Raises ValueError."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
        raise ValueError("answers must be a list of text")
    if len(raw) > MAX_QUESTIONS:
        raise ValueError(f"at most {MAX_QUESTIONS} answers")
    return list(raw)


def joined_answers(answers: list[str]) -> str:
    """The single-text form of a multi-answer submission (export, Original)."""
    if len(answers) <= 1:
        return answers[0] if answers else ""
    return "\n\n".join(f"Question {i + 1}.\n{a}" for i, a in enumerate(answers))


# ── Warnings ──────────────────────────────────────────────────────────────────


def clean_warnings(raw) -> list[dict]:
    """Validate the lockdown warnings a client reports with a seal.

    Each item must be an object with a ``type`` string; ``at`` is optional.
    Both are truncated. Anything else raises ValueError, as does a list
    longer than MAX_WARNINGS."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("warnings must be a list")
    if len(raw) > MAX_WARNINGS:
        raise ValueError(f"at most {MAX_WARNINGS} warnings")
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str):
            raise ValueError("each warning needs a string 'type'")
        entry = {"type": item["type"][:_WARNING_FIELD_CHARS]}
        if item.get("at") is not None:
            entry["at"] = str(item["at"])[:_WARNING_FIELD_CHARS]
        out.append(entry)
    return out


# ── Export ────────────────────────────────────────────────────────────────────

CSV_COLUMNS = (
    "submission_id",
    "student_id",
    "name",
    "email",
    "submitted_at",
    "word_count",
    "time_min",
    "late",
    "warning_count",
    "status",
    "mark",
    "feedback",
    "next_goal",
    "goal_answer",
    "text",
)


def _csv_safe(value) -> str:
    """Neutralise spreadsheet formula injection: a cell a student controls
    (their text, their name) must not start with = + - @ or a tab/CR."""
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def submissions_csv(submissions: list[dict], people: dict[str, dict]) -> str:
    """CSV of one exam's submissions. ``people`` maps student_id -> user.
    A multi-question exam also gets one ``answer_N`` column per question."""
    n_answers = max((len(s.get("answers") or []) for s in submissions), default=0)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(list(CSV_COLUMNS) + [f"answer_{i + 1}" for i in range(n_answers)])
    for sub in submissions:
        person = people.get(sub.get("student_id") or "") or {}
        answers = list(sub.get("answers") or [])
        writer.writerow(
            [
                _csv_safe(sub.get("id")),
                _csv_safe(sub.get("student_id")),
                _csv_safe(person.get("name") or sub.get("candidate")),
                _csv_safe(person.get("email")),
                _csv_safe(sub.get("created_at")),
                sub.get("words") or 0,
                sub.get("timeMin") or 0,
                int(bool(sub.get("late"))),
                len(sub.get("warnings") or []),
                _csv_safe(sub.get("status")),
                _csv_safe(sub.get("mark")),
                _csv_safe(sub.get("feedback")),
                _csv_safe((sub.get("next_goal") or {}).get("text")),
                _csv_safe((sub.get("goal_answer") or {}).get("answer")),
                _csv_safe(sub.get("text")),
            ]
            + [_csv_safe(a) for a in answers]
            + [""] * (n_answers - len(answers))
        )
    return buf.getvalue()
