"""Run the 90 compared habits on the garden papers and mark them against key.py,
then the 36 habits that can be pointed to on the papers in ``school/``.

.venv/bin/python -m validation.answer_key.run            # today's and repaired counting
.venv/bin/python -m validation.answer_key.run --json out.json
.venv/bin/python -m validation.answer_key.run --page out.html   # the same, to read and click
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from original.constants import ALL_FEATURE_CODES
from original.evidence import plain_name, read_paper
from original.features import feature_flags as ff
from original.features.pipeline import extract_raw_and_unmeasured
from validation.answer_key import key as k

HERE = Path(__file__).parent
WORD = re.compile(r"[A-Za-z]+(?:[’'][a-z]+)?")


def load(paper: str):
    """(text as handed in, hand-split paragraphs of (start, sentence)). ``paper_x.lines``
    holds one sentence per line; the text joins them, so splits are the key's, not a program's."""
    src = (HERE / f"paper_{paper}.lines").read_text()
    if paper == "a":
        src = src.replace("'", "’")  # as a word processor types it
    text, paragraphs = "", []
    for i, block in enumerate(src.strip().split("\n\n")):
        lines = [x.removeprefix("# ") for x in block.split("\n")]
        text += "\n\n" if i else ""
        para = []
        for j, line in enumerate(lines):
            text += " " if j else ""
            para.append((len(text), line))
            text += line
        if i:  # block 0 is the title
            paragraphs.append(para)
    return text + "\n", paragraphs


def spots(entries, sentences):
    """Key entries as (start, end, sure, label)."""
    out = []
    for e in entries:
        sure, body = not e.startswith("?"), e.removeprefix("?")
        num, words = body.split(": ", 1)
        words, _, nth = words.partition("#")
        start, line = sentences[int(num) - 1]
        if words == "*":
            out.append((start, start + len(line), sure, line))
            continue
        found = [m.start() for m in re.finditer(re.escape(words), line)]
        if words[0].isalpha():
            end = len(words)
            around = [(i, line[max(i - 1, 0) : i] + line[i + end : i + end + 1]) for i in found]
            found = [i for i, edge in around if not any(c.isalpha() for c in edge)]
        a = start + found[int(nth or 1) - 1]
        out.append((a, a + len(words), sure, words))
    return out


def counts(paragraphs):
    """The numbers anyone can check with a pencil, from the hand-split sentences."""
    lines = [s for p in paragraphs for _, s in p]
    lengths = [len(WORD.findall(s)) for s in lines]
    words = [w.lower() for s in lines for w in WORD.findall(s)]
    mean = sum(lengths) / len(lengths)
    var = sum((x - mean) ** 2 for x in lengths) / len(lengths)
    return {
        "type_token_ratio": len(set(words)) / len(words),
        "hapax_legomena_rate": sum(words.count(w) == 1 for w in set(words)) / len(words),
        "mean_sentence_length": mean,
        "sentence_length_variance": var,
        "burstiness": var / mean,
        "avg_word_length": sum(sum(c.isalpha() for c in w) for w in words) / len(words),
        "avg_paragraph_length": len(lines) / len(paragraphs),
    }


def commas(sentences):
    """Every comma but one inside a number; one inside a citation may count or not."""
    out = []
    for start, line in sentences:
        cited = [m.span() for m in re.finditer(r"\([^)]*\d{4}\)", line)]
        for m in re.finditer(r",(?!\d)", line):
            sure = not any(a < m.start() < b for a, b in cited)
            out.append((start + m.start(), start + m.end(), sure, ","))
    return out


def match(expected, got, once):
    """(found, missed, wrong) spots, each ``(start, end)``; a caught spot matches
    the key when they overlap. A spot good readers could argue about is in none."""
    free, found, missed = list(got), [], []
    for a, b, sure, label in expected:
        hit = next((g for g in free if g[0] < b and a < g[1]), None)
        if hit:
            free.remove(hit)
        if sure:
            (found if hit else missed).append((a, b, label.lower()))
    if once:  # "each different linking word counts once" is the habit's own rule
        seen = {x[2] for x in found}
        found += [x for x in missed if x[2] in seen]
        missed = [x for x in missed if x[2] not in seen]
    return [x[:2] for x in found], [x[:2] for x in missed], free


RIGHT, WRONG, SAT_OUT, UNJUDGED = "right", "wrong", "sat out", "not judged"


def grade_places(code, papers, raw, row):
    spec, verdicts = k.PLACES.get(code), []
    for p in "ab":
        text, paras = papers[p]
        sentences = [s for q in paras for s in q]
        want = commas(sentences) if code == "comma_rate" else spots(spec[p], sentences)
        got = read_paper(text, code)
        if got is None or got.places is None or code in raw[p][1]:
            # "Nothing to compare" is the right answer when nothing is there.
            verdicts.append(SAT_OUT if any(w[2] for w in want) else RIGHT)
            expected = [{"at": [w[0], w[1]], "text": w[3]} for w in want if w[2]]
            row["papers"][p] = {"sat_out": True, "expected": expected}
            continue
        # The title is not prose: a word caught wholly inside it is ignored.
        body = sentences[0][0]
        spans = [(x.start, x.end) for x in got.places if x.end > body]
        found, missed, free = match(want, spans, (spec or {}).get("once"))
        unsure = [w[:2] for w in want if not w[2]]
        spans_ = {"found": found, "missed": missed, "wrong": free, "arguable": unsure}
        row["papers"][p] = {
            how: [{"at": [a, b], "text": text[a:b]} for a, b in spots_]
            for how, spots_ in spans_.items()
        }
        verdicts.append(WRONG if missed or free else RIGHT)
    return next((v for v in (WRONG, SAT_OUT) if v in verdicts), RIGHT)


def grade_number(code, papers, raw, row, v3):
    want = (k.NUMBERS_V3.get(code) if v3 else None) or k.NUMBERS.get(code) or {p: counts(papers[p][1])[code] for p in "ab"}
    row["why"] = want.get("why", "Counted from the hand-split sentences.")
    row["want"] = {p: want[p] for p in "ab"}
    engine = row["engine"]
    if v3 and code in k.OTHER_UNIT_V3:
        row["why"] += " (Another unit here, so only the order is checked.)"
        same = (engine["a"] > engine["b"]) == (want["a"] > want["b"])
        return RIGHT if same else WRONG
    verdicts = []
    for p in "ab":
        if want[p] is None:
            continue
        low, high = want[p] if isinstance(want[p], tuple) else (want[p], want[p])
        if code in raw[p][1]:
            verdicts.append(RIGHT if low in (0.0, 0.5) else SAT_OUT)
            continue
        slack = 0.0 if isinstance(want[p], tuple) else max(0.05 * high, 0.005)
        verdicts.append(RIGHT if low - slack <= engine[p] <= high + slack else WRONG)
    return next((v for v in (WRONG, SAT_OUT) if v in verdicts), RIGHT)


def grade_higher(code, papers, raw, row, refs):
    answers = {**k.HIGHER, **k.HIGHER_V3} if ff.text_v3() else k.HIGHER
    side, row["why"] = answers[code]
    if side == "ref":
        ref = {p: refs[code]["fn"](papers[p][0]) for p in "ab"}
        row["reference"] = ref
        if None in ref.values() or abs(ref["a"] - ref["b"]) <= 0.05 * max(map(abs, ref.values())):
            row["why"] = "The two papers are too alike on this to say which should be higher."
            return UNJUDGED
        side = "a" if ref["a"] > ref["b"] else "b"
        row["why"] = "Which is higher comes from a separate calculation."
    row["want"] = side
    if code in raw[side][1]:
        return SAT_OUT
    gap = row["engine"]["a"] - row["engine"]["b"]
    return RIGHT if (gap > 1e-9 if side == "a" else gap < -1e-9) else WRONG


def grade(measurement: str) -> list[dict]:
    from validation.habit_accuracy.whole_paper import references

    refs, rows = references(), []
    papers = {p: load(p) for p in "ab"}
    with ff.measuring(measurement):
        raw = {p: extract_raw_and_unmeasured(papers[p][0]) for p in "ab"}
        if not ff.text_v3():  # today's counting compares every habit, measured or not
            raw = {p: (values, frozenset()) for p, (values, _) in raw.items()}
        for code in codes():
            row = {"code": code, "name": plain_name(code), "papers": {}}
            row["engine"] = {p: float(raw[p][0][code]) for p in "ab"}
            row["set_aside"] = [p for p in "ab" if code in raw[p][1]]
            if code in k.PLACES or code == "comma_rate":
                row["kind"] = "places"
                row["verdict"] = grade_places(code, papers, raw, row)
            elif code in k.NO_ANSWER:
                row |= {"kind": "no answer", "verdict": UNJUDGED, "why": k.NO_ANSWER[code]}
            elif code in k.HIGHER:
                row["kind"] = "higher"
                row["verdict"] = grade_higher(code, papers, raw, row, refs)
            else:
                row["kind"] = "number"
                row["verdict"] = grade_number(code, papers, raw, row, ff.text_v3())
            rows.append(row)
    return rows


def codes() -> list[str]:
    known = set(k.PLACES) | set(k.NUMBERS) | set(k.HIGHER) | set(k.NO_ANSWER)
    known |= set(counts(load("a")[1])) | {"comma_rate"}
    return [c for c in ALL_FEATURE_CODES if c in known]


def tell(name: str, rows: list[dict]) -> None:
    print(f"\n== {name} ==")
    for kind in dict.fromkeys(r["kind"] for r in rows):
        print(f"{kind}: {dict(Counter(r['verdict'] for r in rows if r['kind'] == kind))}")
    papers = [q for r in rows for q in r["papers"].values()]
    n = {
        h: sum(len(q.get(h, [])) for q in papers) for h in ("found", "missed", "expected", "wrong")
    }
    print(
        f"places: {n['found']} found, {n['missed'] + n['expected']} missed, "
        f"{n['wrong']} wrongly caught"
    )
    for r in rows:
        if r["verdict"] != RIGHT:
            detail = {
                p: {
                    h: [x["text"][:60] for x in v]
                    for h, v in q.items()
                    if h in n and h != "found" and v
                }
                for p, q in r["papers"].items()
            } or (r.get("engine"), r.get("want"), r.get("reference"))
            print("  ", r["verdict"], r["code"], detail)


def main() -> None:
    from validation.answer_key.school import run as school

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--page", type=Path, help="write the results as one web page")
    args = ap.parse_args()
    sets = {
        "garden": {
            "papers": {p: load(p)[0] for p in "ab"},
            "today": grade("v1"),
            "repaired": grade("fs3"),
        },
        "school": {
            "papers": {p: school.text_of(name) for p, name in school.PAPERS.items()},
            "today": school.grade("v1"),
            "repaired": school.grade("fs3"),
        },
    }
    for name, one in sets.items():
        tell(f"{name} papers, today's counting (v1)", one["today"])
        tell(f"{name} papers, repaired counting (fs3)", one["repaired"])
    if args.json:
        args.json.write_text(json.dumps(sets, indent=1, ensure_ascii=False))
    if args.page:
        blob = json.dumps(sets, ensure_ascii=False).replace("<", "\\u003c")
        args.page.write_text((HERE / "page.html").read_text().replace("/*DATA*/null", blob))


if __name__ == "__main__":
    main()
