"""Score the counting on the twelve papers that were unread when first scored.

    .venv/bin/python -m validation.answer_key.unread.run            # totals
    .venv/bin/python -m validation.answer_key.unread.run --details  # every place

Each set was scored once before anyone looked at what it showed (README.md
has those first scores). The rules were repaired afterwards with the details
open, so today's totals say what is left to fix, not how the counting does on
new writing.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from original import evidence
from original.features import feature_flags as ff

HERE = Path(__file__).parent
SETS = ("set1", "set2", "set3")


def _span(text: str, quote: str, occurrence: int) -> tuple[int, int]:
    """Where the key's words stand: the nth whole-word match."""
    left = r"(?<!\w)" if quote[0].isalnum() else ""
    right = r"(?!\w)" if quote[-1].isalnum() else ""
    return list(re.finditer(left + re.escape(quote) + right, text))[occurrence - 1].span()


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def score(name: str) -> dict[str, dict[str, list[str]]]:
    """{habit: {"found", "missed", "wrong": passages}} under the current measurement."""
    out: dict[str, dict[str, list[str]]] = {}
    key = json.loads((HERE / name / "answer_key.json").read_text(encoding="utf-8"))
    for paper, habits in key.items():
        text = (HERE / name / f"{paper}.txt").read_text(encoding="utf-8")
        for code, marks in habits.items():
            reading = evidence.read_paper(text, code)
            places = reading.places if reading is not None else None
            free = [(p.start, p.end) for p in places or ()]
            row = out.setdefault(code, {"found": [], "missed": [], "wrong": []})
            for quote, occurrence, _why in marks["expected"]:
                want = _span(text, quote, occurrence)
                hit = next((p for p in free if _overlap(p, want)), None)
                if hit is not None:
                    free.remove(hit)
                row["missed" if hit is None else "found"].append(f"{paper}: {quote}")
            either_way = [_span(text, q, n) for q, n, _why in marks["arguable"]]
            row["wrong"] += [
                f"{paper}: {text[a:b]}"
                for a, b in free
                if not any(_overlap((a, b), other) for other in either_way)
            ]
    return out


def totals(rows: dict[str, dict[str, list[str]]]) -> dict[str, int]:
    out = {k: sum(len(r[k]) for r in rows.values()) for k in ("found", "missed", "wrong")}
    out["clean"] = sum(not r["missed"] and not r["wrong"] for r in rows.values())
    out["habits"] = len(rows)
    return out


def main(argv: list[str]) -> None:
    for name in SETS:
        for measurement in ("v1", "fs3"):
            with ff.measuring(measurement):
                rows = score(name)
            t = totals(rows)
            print(
                f"{name} {measurement}: {t['found']} found, {t['missed']} missed, "
                f"{t['wrong']} wrong, {t['clean']} of {t['habits']} habits clean"
            )
            if "--details" in argv and measurement == "fs3":
                for code, row in rows.items():
                    for kind in ("missed", "wrong"):
                        for passage in row[kind]:
                            print(f"   {kind} {code}  {passage}")


if __name__ == "__main__":
    main(sys.argv[1:])
