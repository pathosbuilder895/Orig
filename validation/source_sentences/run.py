"""Does "quotes and cites sources" find the sentences readers marked?

    .venv/bin/python -m validation.source_sentences.run [--details]

Development papers are the citing papers of ``validation/habit_answer_key``;
testA to testD were written for this check. All have been used for repairs
now, so these are regression numbers, not fresh scores (README.md)."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
KEYS = HERE.parent / "habit_answer_key"
SETS = ("dev_1", "dev_2", "testA", "testB", "testC", "testD")


def _path(name: str, file: str) -> Path:
    if not name.startswith("dev"):
        return HERE / name / file
    folder, _, rest = file.partition("__")
    flat = KEYS / folder / rest
    return flat if flat.exists() else KEYS / folder / "papers" / rest


def places(path: Path, measurement: str = "fs3") -> list[tuple[int, int]]:
    from original import evidence as ev
    from original.features import feature_flags as ff

    with ff.measuring(measurement):
        reading = ev.read_paper(path.read_text(encoding="utf-8"), "source_integration_style")
    return [(p.start, p.end) for p in (reading.places if reading else None) or ()]


def compare(text: str, marked: dict, found: list[tuple[int, int]]) -> dict[str, list[str]]:
    """Which marked sentences were found or missed, and which marks fit none.
    A mark on a "carried_on" or "arguable" sentence is neither right nor wrong."""
    used: set[int] = set()

    def hit(sentence: str) -> bool:
        a = text.index(sentence)
        at = {i for i, (x, y) in enumerate(found) if x < a + len(sentence) - 2 and y > a + 2}
        used.update(at)
        return bool(at)

    out: dict[str, list[str]] = {"found": [], "missed": [], "wrong": []}
    for s in marked["yes"]:
        out["found" if hit(s) else "missed"].append(s)
    for s in marked["carried_on"] + [a["sentence"] for a in marked["arguable"]]:
        hit(s)
    out["wrong"] = [text[a:b] for i, (a, b) in enumerate(found) if i not in used]
    return out


def score(name: str) -> dict[str, list[tuple[str, str]]]:
    key = json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))
    paths = [_path(name, f) for f in key]
    total: dict[str, list[tuple[str, str]]] = {"found": [], "missed": [], "wrong": []}
    with ProcessPoolExecutor(4) as pool:
        for (file, marked), path, found in zip(
            key.items(), paths, pool.map(places, paths), strict=True
        ):
            result = compare(path.read_text(encoding="utf-8"), marked, found)
            for kind, sentences in result.items():
                total[kind] += [(file, s) for s in sentences]
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--details", action="store_true")
    args = ap.parse_args()
    for name in SETS:
        total = score(name)
        print(name, {k: len(v) for k, v in total.items()})
        if args.details:
            for kind in ("missed", "wrong"):
                for file, s in total[kind]:
                    print(f"  {kind:6} {file}: {' '.join(s.split())[:200]}")


if __name__ == "__main__":
    main()
