"""While fixing rules: does a measurement still mark the labelled places?

For every place already in the answer key, this asks the engine (under the
measurement named) whether it still marks exactly that place. A good fix keeps
the places labelled "yes" and drops the ones labelled "no". It is a guide for
development only: it cannot see the new places a changed rule starts to mark,
so the before/after report always draws and labels a fresh sample.

    .venv/bin/python -m validation.habit_accuracy.recheck --measurement fs3 \\
        --items validation/habit_accuracy/results/items_v1_dev.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict

from original import evidence as ev
from original.features import feature_flags as ff

from .sample import paper_path
from .score import load_key


def marked_places(measurement: str, papers: set[str], codes: set[str]) -> set[tuple]:
    out = set()
    with ff.measuring(measurement):
        for name in sorted(papers):
            text = paper_path(name).read_text()
            for code in codes:
                reading = ev.read_paper(text, code)
                for place in (reading.places or ()) if reading else ():
                    out.add((name, code, place.start, place.end))
    return out


def recheck(items: list[dict], key: dict[str, str], measurement: str) -> list[dict]:
    papers = {i["paper"] for i in items}
    codes = {i["code"] for i in items}
    marked = marked_places(measurement, papers, codes)
    tally: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for i in items:
        label = key.get(i["id"])
        if label not in ("yes", "no"):
            continue
        kept = (i["paper"], i["code"], i["start"], i["end"]) in marked
        tally[i["code"]][f"{label}_{'kept' if kept else 'dropped'}"] += 1
    rows = []
    for code in sorted(tally):
        t = tally[code]
        kept = t["yes_kept"] + t["no_kept"]
        rows.append(
            {
                "code": code,
                "yes_kept": t["yes_kept"],
                "yes_dropped": t["yes_dropped"],
                "no_kept": t["no_kept"],
                "no_dropped": t["no_dropped"],
                "rate_on_kept": t["yes_kept"] / kept if kept else None,
            }
        )
    return rows


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--measurement", required=True, choices=sorted(ff.MEASUREMENTS))
    ap.add_argument("--items", required=True)
    ap.add_argument("--key", default="validation/habit_accuracy/key.jsonl")
    ap.add_argument("--code", action="append")
    args = ap.parse_args(argv)
    with open(args.items) as fh:
        items = [json.loads(line) for line in fh if line.strip()]
    if args.code:
        items = [i for i in items if i["code"] in args.code]
    rows = recheck(items, load_key(args.key), args.measurement)
    print(f"{'habit':34} right kept/lost  wrong kept/dropped  right share of kept")
    for r in rows:
        rate = f"{r['rate_on_kept']:.0%}" if r["rate_on_kept"] is not None else "-"
        print(
            f"{r['code']:34} {r['yes_kept']:4}/{r['yes_dropped']:<4}"
            f"      {r['no_kept']:4}/{r['no_dropped']:<4}         {rate}"
        )


if __name__ == "__main__":
    main()
