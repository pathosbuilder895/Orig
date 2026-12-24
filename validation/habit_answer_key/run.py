"""Answer-key check: does Original catch the places a careful reader would?

Two made-up student papers (``papers/``) were marked by hand, habit by habit,
from the teacher-facing definitions, without running Original
(``answer_key.json``). This script runs Original's own locator
(``evidence.read_paper``, the same code behind the teacher's "Side by side"
page) on each paper and compares, place by place:

- matched: a place the key expects and Original marked
- missed:  a place the key expects and Original did not mark
- extra:   a place Original marked that the key does not expect
- trap:    a place the key says should NOT count, and Original counted it

Only the habits Original can point to in the text are checked here (the
"located" ones). Whole-text measurements (word variety, rhythm and similar)
have no places to mark, so a hand key cannot check them this way.

Usage::

    FEATURE_SET=3 python -m validation.habit_answer_key.run          # report
    FEATURE_SET=3 python -m validation.habit_answer_key.run --json   # raw

Writes ``report.md`` and ``report.html`` next to this file. Reads nothing
from any database and changes nothing.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Sentence-length habits mark every sentence; the key gives each sentence
# with a hand word count, compared separately.
SENTENCE_LENGTH = {"mean_sentence_length", "sentence_length_variance"}


@dataclass
class HabitResult:
    code: str
    name: str
    marks: str
    expected: int = 0
    found: int = 0
    matched: list[str] = field(default_factory=list)
    missed: list[dict] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    traps: list[dict] = field(default_factory=list)
    word_count_diffs: list[dict] = field(default_factory=list)
    unplaced: str | None = None
    note: str | None = None
    key_note: str | None = None

    @property
    def agrees(self) -> bool:
        return (
            self.unplaced is None
            and not self.missed
            and not self.extra
            and not self.traps
            and not self.word_count_diffs
        )


def _find(text: str, needle: str, occurrence: int) -> tuple[int, int] | None:
    """The key's convention: case-sensitive, and a needle that starts or ends
    with a letter or digit matches whole words only ("we" is not in "were",
    but an apostrophe is a boundary, so "we" is in "we've");
    a punctuation mark counts every appearance."""
    import re

    pattern = re.escape(needle)
    if needle[:1].isalnum():
        pattern = r"(?<!\w)" + pattern
    if needle[-1:].isalnum():
        pattern = pattern + r"(?!\w)"
    matches = list(re.finditer(pattern, text))
    k = max(1, int(occurrence))
    if len(matches) < k:
        return None
    m = matches[k - 1]
    return m.start(), m.end()


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def check_habit(text: str, code: str, key: dict) -> HabitResult:
    from original import evidence

    spec = evidence.LOCATABLE[code]
    name, _ = evidence._name_and_description(code)
    res = HabitResult(code=code, name=name, marks=spec.what, key_note=key.get("note"))

    expected = []
    for item in key.get("expected", []):
        span = _find(text, item["text"], item.get("occurrence", 1))
        if span is None:
            res.note = f"key text not found in paper: {item['text'][:60]!r}"
            continue
        expected.append((span, item))
    res.expected = len(expected)

    reading = evidence.read_paper(text, code)
    if reading is None or reading.places is None:
        res.unplaced = (
            reading.unplaced if reading else None
        ) or "Original could not point to places"
        return res
    places = [(p.start, p.end, p.words) for p in reading.places]
    res.found = len(places)

    used = set()
    for span, item in expected:
        hit = next(
            (i for i, (a, b, _) in enumerate(places) if i not in used and _overlaps(span, (a, b))),
            None,
        )
        if hit is None:
            res.missed.append(item)
            continue
        used.add(hit)
        res.matched.append(item["text"])
        if code in SENTENCE_LENGTH and item.get("words") is not None:
            got = places[hit][2]
            if got is not None and int(got) != int(item["words"]):
                res.word_count_diffs.append(
                    {"sentence": item["text"], "key": int(item["words"]), "original": int(got)}
                )
    for i, (a, b, _) in enumerate(places):
        if i not in used:
            res.extra.append(text[a:b])

    for item in key.get("not_expected", []):
        span = _find(text, item["text"], item.get("occurrence", 1))
        if not span:
            continue
        if code in SENTENCE_LENGTH:
            # A trap here is a place a sentence must NOT end ("Dr.").
            hit = any(span[0] < b <= span[1] for _, b, _ in places)
        elif code == "quote_rate":
            # Original marks the whole quotation, so its place covers the closing
            # mark too; that mark is only counted if a place starts there.
            hit = any(a == span[0] for a, _, _ in places)
        else:
            hit = any(_overlaps(span, (a, b)) for a, b, _ in places)
        if hit:
            res.traps.append(item)
    return res


def run() -> dict:
    from original import evidence

    key = json.loads((HERE / "answer_key.json").read_text())
    out = {"feature_set": os.environ.get("FEATURE_SET", "(default)"), "papers": {}}
    vpath = HERE / "verdicts.json"
    out["verdicts"] = (
        json.loads(vpath.read_text()) if vpath.exists() else {"kinds": {}, "items": []}
    )
    out["held_out"] = key.get("held_out")
    for paper, habits in key["papers"].items():
        text = (HERE / "papers" / f"{paper}.txt").read_text()
        results = [check_habit(text, code, habits.get(code, {})) for code in evidence.LOCATABLE]
        out["papers"][paper] = {"words": len(text.split()), "results": results}
    return out


def _short(s: str, n: int = 90) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


KIND_ORDER = (
    "original_missed",
    "original_overcounted",
    "wording_out_of_date",
    "unclear",
    "key_was_wrong",
    "counting_convention",
)
KIND_TITLES = {
    "original_missed": "Original missed it",
    "original_overcounted": "Original counted too much",
    "wording_out_of_date": "Rule is fine, description is out of date",
    "unclear": "Could go either way",
    "key_was_wrong": "The hand key was wrong",
    "counting_convention": "Harmless counting difference",
}


def _verdicts_for(out: dict, paper: str, code: str) -> list[dict]:
    return [v for v in out["verdicts"]["items"] if v["paper"] == paper and v["habit"] == code]


def _after_review(out: dict, paper: str, r: HabitResult) -> bool:
    """Agrees once the differences reviewed as the key's mistake or a
    harmless counting difference are set aside (and every difference has a
    verdict)."""
    if r.agrees:
        return True
    if r.unplaced:
        return False
    vs = _verdicts_for(out, paper, r.code)
    texts = [m["text"] for m in r.missed] + r.extra + [t["text"] for t in r.traps]
    if r.word_count_diffs:
        texts.append("*")
    for t in texts:
        v = next((v for v in vs if v["text"] == t or v["text"] == "*" and t == "*"), None)
        if v is None or v["verdict"] not in ("key_was_wrong", "counting_convention"):
            return False
    return True


def _resolved(out: dict) -> list[str]:
    done = out["verdicts"].get("resolved")
    if not done:
        return []
    lines = [
        f"## Resolved ({len(done['items'])} differences, {done['date']})",
        "",
        "The first run (2026-12-22) found these differences. Each was fixed in Original or",
        "was the hand key's own mistake, corrected and listed under `corrections` in",
        "`answer_key.json`.",
        "",
    ]
    for v in done["items"]:
        lines.append(
            f"- *{v['paper'].replace('_', ' ')}, `{v['habit']}`, “{_short(v['text'], 50)}”:* "
            f"{v['resolution']}"
        )
    return lines + [""]


def _summary(out: dict) -> list[str]:
    items = out["verdicts"]["items"]
    if not items:
        return _resolved(out)
    lines = ["## What the differences mean", ""]
    for paper, data in out["papers"].items():
        rs = data["results"]
        lines.append(
            f"- **{paper.replace('_', ' ')}:** agrees on {sum(r.agrees for r in rs)} of {len(rs)} "
            f"habits as marked, {sum(_after_review(out, paper, r) for r in rs)} of {len(rs)} "
            "once the "
            "key's own mistakes and harmless counting differences are set aside."
        )
    lines.append("")
    for kind in KIND_ORDER:
        group = [v for v in items if v["verdict"] == kind]
        if not group:
            continue
        lines += [f"### {KIND_TITLES[kind]} ({len(group)})", ""]
        for v in group:
            lines.append(f"- *{v['paper'].replace('_', ' ')}, `{v['habit']}`:* {v['explain']}")
        lines.append("")
    return lines + _resolved(out)


def to_markdown(out: dict) -> str:
    lines = [
        "# Answer-key check: does Original catch what a careful reader would?",
        "",
        "Made-up papers were marked by hand, habit by habit, before Original was run on them.",
        "Then Original marked the same papers. This page lists where the two agree and where",
        "they don't.",
        f"Measurement setting: FEATURE_SET={out['feature_set']}.",
        "Only the habits Original can point to in the text are checked (36 of them); the",
        "others are properties of the whole paper with no single place to mark.",
        "",
    ]
    held = out.get("held_out")
    if held:
        first = held["first_run"]
        lines += [
            "## Held-out paper",
            "",
            f"`{held['paper']}` was written {held['written']}. On its first run it agreed on "
            f"{first['agrees']} of {first['of']} habits; the rules were not changed for it "
            "before that run. Its differences then:",
            "",
            *[f"- {d}" for d in first["differences"]],
            "",
        ]
    lines += _summary(out)
    for paper, data in out["papers"].items():
        rs = data["results"]
        agree = sum(r.agrees for r in rs)
        lines += [
            f"## {paper.replace('_', ' ')} ({data['words']} words)",
            "",
            f"**Agrees on {agree} of {len(rs)} habits.**",
            "",
            "| Habit | Hand key | Original | Missed | Extra | Counted a trap |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in rs:
            orig = "can't point" if r.unplaced else r.found
            lines.append(
                f"| {'✓' if r.agrees else '✗'} {r.name} | {r.expected} | {orig} | "
                f"{len(r.missed)} | {len(r.extra)} | {len(r.traps)} |"
            )
        lines.append("")
        for r in rs:
            if r.agrees:
                continue
            lines += [f"### {r.name} (`{r.code}`)", "", f"Marks: {r.marks}.", ""]
            if r.unplaced:
                lines.append(f"- Original gave no places: {r.unplaced}.")
            for m in r.missed:
                lines.append(
                    f"- **Missed:** “{_short(m['text'])}”. Key's reason: {m.get('why', '')}"
                )
            for e in r.extra:
                lines.append(f"- **Extra:** Original marked “{_short(e)}”, the key did not.")
            for t in r.traps:
                lines.append(
                    f"- **Trap counted:** “{_short(t['text'])}”. "
                    f"Should not count: {t.get('why', '')}"
                )
            for d in r.word_count_diffs:
                lines.append(
                    f"- **Word count:** “{_short(d['sentence'], 60)}” "
                    f"key {d['key']}, Original {d['original']}."
                )
            for v in _verdicts_for(out, paper, r.code):
                lines.append(
                    f"- **Verdict ({KIND_TITLES.get(v['verdict'], v['verdict'])}):** {v['explain']}"
                )
            if r.key_note:
                lines.append(f"- Key's note: {r.key_note}")
            if r.note:
                lines.append(f"- Check: {r.note}")
            lines.append("")
    return "\n".join(lines) + "\n"


def to_html(md: str) -> str:
    # Small, dependency-free rendering: tables and lists only.
    body, in_table, in_list = [], False, False
    for raw in md.splitlines():
        line = html.escape(raw)
        line = line.replace("**", "\x00")
        while "\x00" in line:
            line = line.replace("\x00", "<strong>", 1).replace("\x00", "</strong>", 1)
        if raw.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-:"):
                continue
            tag = "th" if not in_table else "td"
            if not in_table:
                body.append("<table>")
                in_table = True
            body.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>")
            in_table = False
        if raw.startswith("- "):
            if not in_list:
                body.append("<ul>")
                in_list = True
            body.append(f"<li>{line[2:]}</li>")
            continue
        if in_list:
            body.append("</ul>")
            in_list = False
        if raw.startswith("### "):
            body.append(f"<h3>{line[4:]}</h3>")
        elif raw.startswith("## "):
            body.append(f"<h2>{line[3:]}</h2>")
        elif raw.startswith("# "):
            body.append(f"<h1>{line[2:]}</h1>")
        elif raw.strip():
            body.append(f"<p>{line}</p>")
    if in_table:
        body.append("</table>")
    if in_list:
        body.append("</ul>")
    style = (
        "body{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;"
        "padding:0 1rem;color:#1f2933}"
        "table{border-collapse:collapse;width:100%;margin:1rem 0}"
        "th,td{border-bottom:1px solid #e4e7eb;padding:.4rem .6rem;text-align:left}"
        "td:nth-child(n+2),th:nth-child(n+2){text-align:right}"
        "h2{margin-top:2.5rem;border-top:2px solid #e4e7eb;padding-top:1rem}"
        "code{background:#f5f7fa;padding:0 .25rem;border-radius:3px}"
    )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Answer-key check</title>"
        f"<style>{style}</style></head><body>" + "\n".join(body) + "</body></html>\n"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true", help="print raw results as JSON")
    args = ap.parse_args(argv)
    out = run()
    if args.json:
        print(
            json.dumps(
                {
                    p: [r.__dict__ | {"agrees": r.agrees} for r in d["results"]]
                    for p, d in out["papers"].items()
                },
                indent=2,
            )
        )
        return 0
    md = to_markdown(out)
    (HERE / "report.md").write_text(md)
    (HERE / "report.html").write_text(to_html(md))
    for paper, d in out["papers"].items():
        rs = d["results"]
        print(f"{paper}: agrees on {sum(r.agrees for r in rs)} of {len(rs)} habits")
    print(f"wrote {HERE / 'report.md'} and report.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
