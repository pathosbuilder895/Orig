"""Check key.json against the papers. Standard library only; uses no counter.

It confirms that every marked piece of text really stands where the key says,
that no text of a paper is missing from the key, and that each value follows
from the marks (recomputed here with exact fractions, by listing the draws).
Run: python3 check_key.py
Same arithmetic as the earlier cited_blind set. Changed only for these papers:
curly quotation marks, notes written "[1] ...", op. cit. notes, the title list.
"""
import json
import re
import sys
from collections import Counter
from fractions import Fraction as Fr
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).parent
FORMATS = {"author-date", "author-page", "note", "scripture", "play", "signal"}
# Quotation marks round three words or more that are not a quotation (a title).
TITLES = {"Laughing Too Soon"}
problems = []


def flat(text):
    return " ".join(text.split())


def words(text):
    return sum(any(c.isalnum() for c in w) for w in text.split())


def quoted_three(text):
    return any(words(q) >= 3 and q.rstrip(",.") not in TITLES
               for q in re.findall(r'"([^"]+)"', re.sub("[\u201c\u201d]", '"', text)))


def share(hits, total, floor):
    return Fr(hits, total) if total >= floor else None


def work_out(k):
    cites, verbs, items = k["citations"], k["reporting_verbs"], k["list_items"]
    sents = {s["n"]: s for s in k["sentences"]}
    out = {}
    names = [v["verb"] for v in verbs]
    draws = [len(set(d)) for d in combinations(names, 5)]
    out["signal_verb_entropy"] = Fr(sum(draws), 5 * len(draws)) if draws else None
    out["signal_verb_assertiveness"] = (
        sum(Fr(v["level"]) for v in verbs) / len(verbs) if len(verbs) >= 5 else None)
    known = [c["source"] for c in cites if c["source"]]
    pairs = list(combinations(known, 2))
    out["source_loyalty_index"] = share(sum(a == b for a, b in pairs), len(pairs), 3)
    out["citation_position_pref"] = share(
        sum(c["named_in_sentence"] for c in cites), len(cites), 3)
    crediting = {c["sentence"] for c in cites}
    out["paraphrase_density"] = share(
        sum(not sents[n]["quotation_3_words"] for n in crediting), len(crediting), 3)
    markers = [c for c in cites if c["format"] != "signal"]
    top = max(Counter(c["format"] for c in markers).values(), default=0)
    out["citation_style_consistency"] = share(top, len(markers), 3)
    # Notes; or, in a paper that writes Ibid. in brackets, its bracketed citations.
    notes = [c for c in markers if c["format"] == "note"]
    if not notes and any(c["ibid"] for c in cites):
        notes = markers
    out["ibid_usage_rate"] = share(sum(c["ibid"] for c in notes), len(notes), 3)
    per = [sum(sents[c["sentence"]]["paragraph"] == p for c in cites)
           for p in range(1, k["paragraphs"] + 1)]
    if per != k["citations_per_paragraph"]:
        problems.append("citations_per_paragraph")
    mean = Fr(sum(per), len(per))
    spread = sum((x - mean) ** 2 for x in per) / len(per)
    out["citation_density_cv"] = (
        float(spread) ** 0.5 / float(mean) if len(per) > 1 and mean else None)
    out["block_quote_rate"] = Fr(
        1000 * sum(b["words"] for b in k["block_quotations"]), k["body_words"])
    out["list_marker_preference"] = share(
        sum(i["kind"] == "inline" for i in items), len(items), 2)
    return out


def check(name, k):
    def need(ok, what):
        if not ok:
            problems.append(f"{name}: {what}")

    raw = (HERE / f"{name}.txt").read_text(encoding="utf-8")
    text = flat(raw)
    need("\u2014" not in raw and "\u2015" not in raw, "long dash")
    # Sentences stand in order; what lies between them is only headings,
    # block quotations, notes and the list of sources.
    at, left = 0, []
    for s in k["sentences"]:
        here = text.find(flat(s["text"]), at)
        need(here >= 0, f"sentence {s['n']} not found in order")
        if here >= 0:
            left.append(text[at:here])
            at = here + len(flat(s["text"]))
    left.append(text[at:])
    rest = " ".join(left)
    others = [h for h in k["headings"]] + k["works_cited"]
    others += [f"[{n['number']}] {n['text']}" for n in k["notes"]]
    others += ["\n".join(b["lines"]) + " " + b["citation"] for b in k["block_quotations"]]
    for o in sorted(map(flat, others), key=len, reverse=True):
        need(o in rest, f"not found: {o[:50]}")
        rest = rest.replace(o, " ", 1)
    need(not rest.split(), f"text missing from the key: {flat(rest)[:80]}")

    sents = {s["n"]: s for s in k["sentences"]}
    blocks = {b["introduced_by_sentence"]: b for b in k["block_quotations"]}
    for s in k["sentences"]:
        seen = quoted_three(s["text"]) or s["n"] in blocks
        need(seen == s["quotation_3_words"], f"quotation mark-up, sentence {s['n']}")
    for c in k["citations"]:
        s = sents[c["sentence"]]
        where = blocks[s["n"]]["citation"] if c["on_block_quotation"] else s["text"]
        need(c["text"] in where, f"citation {c['text']}")
        need(c["format"] in FORMATS, f"format {c['format']}")
        need(c["named_in_sentence"] == bool(c["named_by"]), f"named {c['text']}")
        need(not c["named_by"] or c["named_by"] in s["text"], f"name {c['named_by']}")
        need(c["sentence_has_quotation"] == s["quotation_3_words"], f"quotation {c['text']}")
        if c["format"] == "note":
            note = next(n for n in k["notes"] if f"[{n['number']}]" == c["text"])
            need(bool(re.search(r"\b(ibid|idem|op\. cit|loc\. cit)", note["text"], re.I))
                 == c["ibid"],
                 f"ibid {c['text']}")
        else:
            need(("Ibid" in c["text"]) == c["ibid"], f"ibid {c['text']}")
    for v in k["reporting_verbs"]:
        need(re.search(rf"\b{v['text']}\b", sents[v["sentence"]]["text"]), f"verb {v['text']}")
        need(v["level"] in (0, 0.5, 1), f"level {v['text']}")
    for i in k["list_items"]:
        need(i["text"] in sents[i["sentence"]]["text"], f"list item {i['text']}")
        need(i["kind"] in ("inline", "set_out"), f"kind {i['text']}")
    for b in k["block_quotations"]:
        need(all(line in raw for line in b["lines"]), "block quotation lines")
        need(words(" ".join(b["lines"])) == b["words"], "block quotation words")
    body = sum(words(s["text"]) for s in k["sentences"])
    need(body + sum(b["words"] for b in k["block_quotations"]) == k["body_words"], "body words")
    for habit, value in work_out(k).items():
        given = k["values"][habit]
        same = given is None if value is None else (
            given is not None and abs(float(value) - given) < 0.0001)
        need(same, f"{habit}: key {given}, marks give {value}")


if __name__ == "__main__":
    key = json.loads((HERE / "key.json").read_text(encoding="utf-8"))
    if set(key) != {p.stem for p in HERE.glob("*.txt")}:
        problems.append("papers and key do not match")
    for name, k in key.items():
        check(name, k)
    print("\n".join(problems) or f"ok: {len(key)} papers")
    sys.exit(bool(problems))
