"""Reference implementations, written from each habit's plain definition.

Each entry: ``code: {"fn": text -> float | None, "same_units": bool}``.
``same_units`` is True when the reference returns the engine's raw units
(e.g. letters per word), so closeness is reported as well as rank order.
"""

from __future__ import annotations

REFERENCES: dict = {}
