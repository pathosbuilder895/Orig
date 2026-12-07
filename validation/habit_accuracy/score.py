"""Score marked places against the answer key: how many marks are right.

The answer key is a JSON Lines file, one label per line:
``{"id": ..., "label": "yes" | "no" | "unsure", "by": ..., "why": ...}``.
"yes" means the marked words really are the habit the teacher is told about.
When the key holds two labellers who disagree on an id, that id counts as
unresolved until a third label (``"by": "resolved"`` or Andrew) settles it.

A habit passes when at least 90% of its labelled marks are right, from at
least 30 labelled marks (the bar Andrew set on 2026-12-07). Fewer labels:
"too few", never a pass. The 95% Wilson interval is shown beside every rate.

    .venv/bin/python -m validation.habit_accuracy.score \\
        --items /tmp/items_v1_dev.jsonl --key validation/habit_accuracy/key.jsonl
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict

BAR = 0.90
MIN_LABELLED = 30
_DECIDERS = ("resolved", "andrew")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def load_key(path: str) -> dict[str, str]:
    """id -> "yes" / "no" / "unsure" / "split" (labellers disagree)."""
    labels: dict[str, dict[str, str]] = defaultdict(dict)
    with open(path) as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                labels[row["id"]][row.get("by", "?")] = row["label"]
    out = {}
    for item_id, by in labels.items():
        decided = [by[d] for d in _DECIDERS if d in by]
        if decided:
            out[item_id] = decided[0]
            continue
        values = set(by.values())
        out[item_id] = values.pop() if len(values) == 1 else "split"
    return out


def score(items: list[dict], key: dict[str, str]) -> list[dict]:
    rows = []
    for code in sorted({i["code"] for i in items}):
        mine = [i for i in items if i["code"] == code]
        labels = [key.get(i["id"]) for i in mine]
        right = labels.count("yes")
        wrong = labels.count("no")
        n = right + wrong
        low, high = wilson(right, n)
        if n < MIN_LABELLED:
            verdict = "too few"
        else:
            verdict = "pass" if right / n >= BAR else "fail"
        rows.append(
            {
                "code": code,
                "drawn": len(mine),
                "right": right,
                "wrong": wrong,
                "unsure": labels.count("unsure"),
                "split": labels.count("split"),
                "unlabelled": labels.count(None),
                "rate": right / n if n else None,
                "interval": [round(low, 3), round(high, 3)],
                "verdict": verdict,
                "wrong_examples": [
                    i["passage"] for i, lab in zip(mine, labels, strict=True) if lab == "no"
                ][:3],
            }
        )
    return rows


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--items", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--json", help="also write the rows here")
    args = ap.parse_args(argv)
    with open(args.items) as fh:
        items = [json.loads(line) for line in fh if line.strip()]
    rows = score(items, load_key(args.key))
    print(f"{'habit':34} {'right':>5} {'wrong':>5} {'rate':>6}  95% interval   verdict")
    for r in rows:
        rate = f"{r['rate']:.0%}" if r["rate"] is not None else "-"
        lo, hi = r["interval"]
        counts = f"{r['right']:5} {r['wrong']:5} {rate:>6}"
        print(f"{r['code']:34} {counts}  {lo:.0%}-{hi:.0%}   {r['verdict']}")
    passed = sum(r["verdict"] == "pass" for r in rows)
    print(f"\n{passed} of {len(rows)} habits pass the {BAR:.0%} bar")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(rows, fh, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
