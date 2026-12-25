"""Compare the source counter with ``key.json`` for the six papers here.

    PYTHONPATH=. .venv/bin/python -m validation.habit_answer_key.cited_own_check.run

The key marks citations and reporting verbs only, by paragraph and source.
"""

from __future__ import annotations

import json
from pathlib import Path

from validation.habit_answer_key.cited_blind.run import differences

HERE = Path(__file__).parent
KEYS = json.loads((HERE / "key.json").read_text())


def main() -> None:
    marked = missed = added = 0
    for name, key in KEYS.items():
        diff = differences(name, HERE, KEYS)
        marked += len(key["citations"])
        missed += len(diff["missed"])
        added += len(diff["added"])
        print(f"\n{name}: {len(key['citations'])} marked, {diff['found']} found")
        for label in ("missed", "added", "verbs_missed", "verbs_added"):
            print(f"    {label.replace('_', ' ')}: {diff[label]}")
    print(f"\n{marked} marked: {missed} missed, {added} added")


if __name__ == "__main__":
    main()
