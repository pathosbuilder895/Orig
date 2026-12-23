"""The second pair: a grade 5 story and a grade 10 essay, marked for the 36
habits that can be pointed to in the text (``answer_key.json``).

``verdicts.json`` says, for every place the repaired counting (``fs3``) and the
key disagree, who was right and why. Only a disagreement that is the program's
fault counts as missed or wrongly caught; the others are shown as arguable.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from original import evidence
from original.features import feature_flags as ff
from validation.answer_key.key import PLACES
from validation.answer_key.run import RIGHT, UNJUDGED, WRONG

HERE = Path(__file__).parent
PAPERS = {"a": "grade5_narrative", "b": "grade10_argument"}
FAULTS = {"original_missed", "original_overcounted"}
SENTENCES = {"mean_sentence_length", "sentence_length_variance"}


def load(name: str):
    return json.loads((HERE / name).read_text())


def text_of(paper: str) -> str:
    return (HERE / f"{paper}.txt").read_text()


def find(text: str, item: dict) -> tuple[int, int]:
    """The key's convention: case-sensitive whole words ("we" is in "we've" but
    not in "were"); a punctuation mark counts every appearance."""
    words = item["text"]
    left = r"(?<!\w)" if words[0].isalnum() else ""
    right = r"(?!\w)" if words[-1].isalnum() else ""
    hits = list(re.finditer(left + re.escape(words) + right, text))
    return hits[item.get("occurrence", 1) - 1].span()


def check(paper: str, code: str, key: dict) -> dict:
    """Spans found, missed and extra, and the text of every disagreement."""
    text = text_of(paper)
    want = [(*find(text, x), x) for x in key["expected"]]
    reading = evidence.read_paper(text, code)
    if reading is None or reading.places is None:
        return {"found": [], "missed": [w[:2] for w in want], "extra": [], "differs": ["*"]}
    free = [(p.start, p.end, p.words) for p in reading.places]
    places, found, missed, differs = list(free), [], [], []
    for a, b, item in want:
        hit = next((g for g in free if g[0] < b and a < g[1]), None)
        if hit is None:
            missed.append((a, b))
            differs.append(item["text"])
            continue
        free.remove(hit)
        found.append((a, b))
        if code in SENTENCES and hit[2] is not None and int(hit[2]) != item["words"]:
            differs.append("*")  # same sentence, another word count
    differs += [text[a:b] for a, b, _ in free]
    for item in key["not_expected"]:
        a, b = find(text, item)
        if code in SENTENCES:  # a place a sentence must not end ("Dr.")
            fell = any(a < end <= b for _, end, _ in places)
        else:
            fell = any(a < end and start < b for start, end, _ in places)
        if fell:
            differs.append(item["text"])
    return {"found": found, "missed": missed, "extra": [g[:2] for g in free], "differs": differs}


def readings(measurement: str) -> dict:
    key = load("answer_key.json")["papers"]
    with ff.measuring(measurement):
        return {
            (p, code): check(paper, code, key[paper][code])
            for p, paper in PAPERS.items()
            for code in evidence.LOCATABLE
        }


def grade(measurement: str) -> list[dict]:
    said = {(v["paper"], v["habit"], v["text"]): v for v in load("verdicts.json")["items"]}
    reviewed, got = readings("fs3"), readings(measurement)
    rows = []
    for code in evidence.LOCATABLE:
        row = {"code": code, "name": evidence.plain_name(code), "kind": "places", "papers": {}}
        notes = []
        for p, paper in PAPERS.items():
            text, r = text_of(paper), got[p, code]
            out = {"found": r["found"], "missed": [], "wrong": [], "arguable": []}
            if (PLACES.get(code) or {}).get("once"):  # a repeated linking word is no miss
                seen = {text[slice(*x)].lower() for x in r["found"]}
                again = [x for x in r["missed"] if text[slice(*x)].lower() in seen]
                out["found"] = sorted(r["found"] + again)
                r = r | {"missed": [x for x in r["missed"] if x not in again]}
            for how, bucket in (("missed", "missed"), ("extra", "wrong")):
                for span in r[how]:
                    # A verdict belongs to the exact place it was written about.
                    known = span in reviewed[p, code][how]
                    v = said.get((paper, code, text[slice(*span)])) if known else None
                    fault = v is None or v["verdict"] in FAULTS
                    out[bucket if fault else "arguable"].append(span)
                    if v:
                        notes.append(v["explain"])
            if "*" in r["differs"] and (v := said.get((paper, code, "*"))):
                notes.append(v["explain"])
            row["papers"][p] = {
                how: [{"at": list(s), "text": text[slice(*s)]} for s in spans]
                for how, spans in out.items()
            }
        row["notes"] = list(dict.fromkeys(notes))
        bad = any(q["missed"] or q["wrong"] for q in row["papers"].values())
        row["verdict"] = WRONG if bad else RIGHT
        if code == "pronoun_ambiguity_rate" and measurement == "v1":
            row["verdict"], row["papers"] = UNJUDGED, {}
            row["notes"] = ["Today's counting measures something else under this name."]
        rows.append(row)
    return rows
