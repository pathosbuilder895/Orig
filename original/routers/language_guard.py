"""Pause Original, and only Original, when the language model did not load.

Without ``en_core_web_sm`` the counters fall back to stand-in values: six of
ten honest papers read further from their own writer (2026-12-22). Every route
that measures calls :func:`require_language_model` before it measures or
stores anything. Collections routes that only save student work never do.
"""

from __future__ import annotations

from fastapi import HTTPException

from ..features.spacy_model import language_model_ready

PAUSED = (
    "Original is paused. Part of it did not load, so it cannot read papers right now. "
    "Nothing was saved or changed. Collections still works. Please try again later."
)


def require_language_model() -> None:
    if not language_model_ready():
        raise HTTPException(status_code=503, detail=PAUSED)
