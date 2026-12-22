"""Pause Original, and only Original, when the language model did not load.

Without ``en_core_web_sm`` the counters fall back to stand-in values: six of
ten honest papers read further from their own writer (2026-12-22). Every route
that measures calls :func:`require_language_model` before it measures or
stores anything. Collections routes that only save student work never do.

The check costs nothing once the model is loaded; after a failed load it does
not try again on every request (``features/spacy_model.py``).
"""

from __future__ import annotations

from fastapi import HTTPException

from ..features.spacy_model import language_model_ready

#: What a teacher reads.
PAUSED = (
    "Original is paused. Part of it did not load, so it cannot read papers right now. "
    "Nothing was saved or changed. Collections still works. "
    "Please try again later or contact support."
)

#: What a student reads (the practice check, ``/me/work``).
PAUSED_STUDENT = "This check is not available right now. Your work is safe."


def require_language_model(*, student: bool = False) -> None:
    """503 before anything is measured or stored, unless the model is loaded."""
    if not language_model_ready():
        raise HTTPException(status_code=503, detail=PAUSED_STUDENT if student else PAUSED)
