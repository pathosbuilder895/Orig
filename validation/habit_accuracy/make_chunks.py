"""Split a sample of marked places into chunk files for labellers.

Each chunk is JSON Lines in the form ``labelling_brief.md`` describes: a line
with "habit", "meaning" and "one_place_should_be" (from ``definitions.json``)
introduces a habit, and the lines after it are that habit's items, each with
only "id", "marked" and "passage". The paper, author and engine count are left
out, so a labeller judges the passage alone.

Habits are kept whole and in order; a new chunk starts when adding the next
habit would take the chunk past ``--max-items``. Two labellers get the same
chunk files and label them independently.

    .venv/bin/python -m validation.habit_accuracy.make_chunks \\
        --items validation/habit_accuracy/results/items_fs3_fresh3.jsonl \\
        --out-dir /tmp/fresh3_chunks --max-items 200
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFINITIONS = Path(__file__).resolve().parent / "definitions.json"


def chunk(items: list[dict], definitions: dict, max_items: int) -> list[list[dict]]:
    """Lines of each chunk: habit headers and their items, habits never split."""
    by_code: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for item in items:
        if item["id"] in seen:  # one place is labelled once
            continue
        seen.add(item["id"])
        by_code.setdefault(item["code"], []).append(item)
    chunks: list[list[dict]] = []
    lines: list[dict] = []
    count = 0
    for code in sorted(by_code):
        group = by_code[code]
        if lines and count + len(group) > max_items:
            chunks.append(lines)
            lines, count = [], 0
        spec = definitions[code]
        lines.append(
            {"habit": code, "meaning": spec["meaning"], "one_place_should_be": spec["one_place"]}
        )
        lines.extend({"id": i["id"], "marked": i["marked"], "passage": i["passage"]} for i in group)
        count += len(group)
    if lines:
        chunks.append(lines)
    return chunks


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--items", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--max-items", type=int, default=200)
    ap.add_argument("--definitions", default=str(DEFINITIONS))
    args = ap.parse_args(argv)
    with open(args.items) as fh:
        items = [json.loads(line) for line in fh if line.strip()]
    with open(args.definitions) as fh:
        definitions = json.load(fh)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for n, lines in enumerate(chunk(items, definitions, args.max_items)):
        path = out / f"chunk{n}.jsonl"
        with open(path, "w") as fh:
            for line in lines:
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
        habits = sum(1 for line in lines if "habit" in line)
        print(f"{path}: {len(lines) - habits} items, {habits} habits")


if __name__ == "__main__":
    main()
