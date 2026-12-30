"""Read the pilot's shadow lines: HABIT_WEIGHTS, PATTERN_DISTANCE, WRITING_MIXES.

Plain version: with a switch in ``shadow`` the pilot keeps scoring as today
and writes one log line per analysis saying what the switch *would* have
said. This counts, for each switch, how many analyses there were, how many
times the switch could run (it steps aside on some papers), and how often
its answer would differ from today's, step by step (for example "monitor ->
no_action"). It reads lines only; no student is named in them.

Usage::

    render logs --tail 100000 | .venv/bin/python -m validation.pilot_shadow.read_shadow_log

Prints "never on" for a switch with no lines at all, so a switch that was
not set is not mistaken for one that never changed anything.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Iterable

SWITCHES = ("habit_weights", "pattern_distance", "writing_mixes")
_FIELD = re.compile(r"(\w+)=(\S+)")


def parse(lines: Iterable[str]) -> dict[str, dict]:
    out: dict[str, dict] = {
        s: {"lines": 0, "shadow": 0, "previewed": 0, "changed": Counter()} for s in SWITCHES
    }
    for line in lines:
        for s in SWITCHES:
            marker = f"{s} mode="
            i = line.find(marker)
            if i < 0:
                continue
            f = dict(_FIELD.findall(line[i + len(s) :]))
            st = out[s]
            st["lines"] += 1
            if f.get("mode") != "shadow":
                continue
            st["shadow"] += 1
            now, would = f.get("action"), f.get("action_preview")
            if not would or would == "None":
                continue
            st["previewed"] += 1
            if would != now:
                st["changed"][f"{now} -> {would}"] += 1
    return out


def report(stats: dict[str, dict]) -> str:
    rows = []
    for s in SWITCHES:
        st = stats[s]
        if not st["lines"]:
            rows.append(f"{s}: never on (no lines)")
            continue
        changed = sum(st["changed"].values())
        rows.append(
            f"{s}: {st['lines']} lines, {st['shadow']} in shadow, "
            f"{st['previewed']} with a preview, {changed} would change the action"
        )
        rows += [f"  {k}: {v}" for k, v in st["changed"].most_common()]
    return "\n".join(rows)


def main() -> int:  # pragma: no cover - thin CLI
    print(report(parse(sys.stdin)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
