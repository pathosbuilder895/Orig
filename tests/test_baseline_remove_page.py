"""Voice baseline's Remove button and what it says after an add (R5, T5).

The page's own script runs under node against stubbed endpoints, reusing the
Voice Baseline harness's DOM stubs.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.test_original_suite_static import BASELINE_HARNESS, SUITE, _baseline_page, needs_node

CHECK = (
    "Original cannot tell if a paper belongs to someone else. Please check the name and the "
    "first lines before you add it. A wrong paper makes every later reading less useful."
)
DIFFERENT = (
    "This paper looks quite different from the others on file. It was added. "
    "Please check that it is this student\u2019s work."
)

_ROUTES = r"""
  if (path === '/bluebook/past-papers' && sc.shared) return [200, { papers: [{ paper_id: 'p1', student_id: 's1', title: 'Shared', text: WORDS, word_count: 80, status: 'pending', created_at: '2026-01-02' }] }];
  if (path === '/bluebook/past-papers/p1/approve') return answers.length ? answers.shift() : [200, { paper_id: 'p1', status: 'approved' }];
  if (path === '/students/s1/samples/1' && method === 'DELETE') {
    if (sc.refuse) return [sc.refuse, { detail: sc.detail }];
    papers = papers.filter((p) => p.text_sha256 !== 'b'.repeat(64));
    return [200, { removed: 1, message: 'Removed. Earlier readings used this paper.' }];
  }
  if (method === 'POST' && path === '/students/s1/baseline/upload-batch') return answers.length ? answers.shift() : [200, sc.batch];
  return [404, {}];
}
const answers = sc.answers || [];
let papers = ['Bees', '<b>Rivers</b>', 'Pears'].map((t, i) => ({ index: i, assignment: t, provenance: 'verified', submitted_at: '2026-01-01', auth_weight: 1, text_sha256: 'abc'[i].repeat(64) }));
"""

_MAIN = r"""
(async () => {
  const list = el('timeline');
  const press = async (attrs) => {
    const btn = { disabled: false, hasAttribute: (k) => k in attrs, getAttribute: (k) => attrs[k], classList: { contains: () => false } };
    for (const fn of list.handlers.click || []) fn({ target: { closest: () => btn } });
    await sleep(120);
  };
  for (let i = 0; i < 300 && !list.innerHTML.includes('data-remove='); i++) await sleep(10);
  for (let i = 0; i < 300 && !el('sealed-list').innerHTML.includes('data-act="approve"'); i++) await sleep(10);
  const near = async (word) => {
    const btn = made.filter((b) => b.attrs['data-near'] === word).pop();
    for (const fn of btn.handlers.click) fn();
    await sleep(300);
  };
  // The button of a drawn list: the exams and the shared papers.
  const tap = async (box, attr, act, id) => {
    const btn = { disabled: false, getAttribute: (k) => ({ [attr]: act, 'data-id': id })[k] };
    for (const fn of el(box).handlers.click || []) fn({ target: { closest: () => btn } });
    await sleep(300);
  };
  const out = { first: list.innerHTML, readiness: driftText() };
  if (sc.batch) {
    el('file-in').handlers.change[0]({ target: { files: [{ name: 'a.txt' }, { name: 'b.txt' }], value: '' } });
    click('files-go');
    await sleep(400);
    out.lines = addMsg.lines;
  } else if (sc.paste) {
    el('paste-text').value = WORDS;
    click('paste-go');
    await sleep(400);
    out.lines = addMsg.lines;
  } else if (sc.exam) {
    await tap('sealed-list', 'data-act', 'approve', 'x1');
    out.asked = el('sealed-list').innerHTML;
    await tap('sealed-list', 'data-act', 'near-' + sc.exam, 'x1');
    out.after = el('sealed-list').innerHTML;
  } else if (sc.shared) {
    await sleep(100);
    await tap('shared-list', 'data-sact', 'approve', 'p1');
    out.asked = el('shared-list').innerHTML;
    await tap('shared-list', 'data-sact', 'near-' + sc.shared, 'p1');
    out.after = el('shared-list').innerHTML;
  } else {
    await press({ 'data-remove': 'b'.repeat(64) });
    out.asked = list.innerHTML;
    if (sc.keep) await press({ 'data-remove-no': '1' });
    else await press({ 'data-remove-yes': '1' });
    await sleep(300);
    out.after = list.innerHTML;
    out.message = el('from-msg').textContent;
    out.kind = el('from-msg').className;
  }
  if (sc.press) {
    out.buttons = made.filter((b) => b.attrs['data-near']).map((b) => b.textContent);
    await near(sc.press);
    out.lines = addMsg.lines;
  }
  out.note = [el('copy-note').hidden, el('copy-note').textContent];
  out.counters = [el('counter-note').hidden, el('counter-note').textContent];
  out.minimum = el('s-min-sub').textContent;
  out.bodies = bodies;
  out.sent = sent;
  process.stdout.write(JSON.stringify(out));
  process.exit(0);
})();
"""


# Keeps what was put in it, and reads as a real FormData to live.js.
_FORM = r"""
globalThis.FormData = class {
  sent = [];
  append(k, v) { this.sent.push([k, (v && v.name) || v]); }
  get [Symbol.toStringTag]() { return 'FormData'; }
};
"""


def _run(**scenario) -> dict:
    head, sep, _ = BASELINE_HARNESS.partition("(async () => {")
    assert sep

    def swap(old, new):
        nonlocal head
        assert old in head, old
        head = head.replace(old, new, 1)

    swap("  return [404, {}];\n}\n", _ROUTES)
    # The student's papers come from the list above, so a removal shows.
    head, n = re.subn(
        r"    const samples = Array\.from\(\{ length: sample \}.*\n",
        "    const samples = papers.map((p, index) => ({ ...p, index }));\n",
        head,
        count=1,
    )
    assert n == 1
    swap(
        "return [200, { sample_index: sample - 1, provenance: 'verified' }]",
        "return [200, { sample_index: 2, provenance: 'verified', words: 80, drift: sc.drift }]",
    )
    swap("recommendations: [", "drift_gate: sc.gate, recommendations: [")
    swap(
        "  calls.push(method",
        "  sent.push(method + ' ' + href.replace(/^https?:..[^/]+/, ''));\n  calls.push(method",
    )
    swap(
        "const calls = [];",
        "const calls = [];\nconst sent = [];\nconst bodies = [];\nconst made = [];",
    )
    swap(
        "createElement() { return makeEl(); }",
        "createElement() { const e = makeEl(); made.push(e); return e; }",
    )
    swap(
        "  const [status, body] = route(",
        "  if (init && init.body) bodies.push(init.body);\n  const [status, body] = route(",
    )
    # The first answer of an add (or an exam's approval) comes from the scenario.
    for old in (
        "{ sample += 1; wrote = true; return",
        "/x1/baseline') { sample += 1; return",
    ):
        swap(
            old, old.replace("{ sample", "{ if (answers.length) return answers.shift(); sample", 1)
        )
    swap("samples }];", "samples, near_copy_groups: sc.groups, measured_by: sc.measured }];")
    swap(
        "querySelectorAll() { return []; }, addEventListener() {},\n};",
        "querySelectorAll(q) { return q === '[data-drift]' ? [exam, add] : []; }, addEventListener() {},\n};\n"
        "const exam = { dataset: { drift: 'exam' }, textContent: 'held' };\n"
        "const add = { dataset: { drift: 'add' }, textContent: 'held' };\n"
        "const driftText = () => [exam.textContent, add.textContent];",
    )
    run = subprocess.run(
        [
            shutil.which("node"),
            "-e",
            _FORM + head + _MAIN,
        ],
        input=json.dumps(
            {
                "live": str(SUITE / "live.js"),
                "page": str(SUITE / "baseline.html"),
                "features": str(SUITE / "js" / "feature-data.js"),
                "gate": "advisory",
                **scenario,
            }
        ),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout, "the page never finished loading"
    return json.loads(run.stdout)


@needs_node
def test_a_paper_is_removed_only_after_the_teacher_confirms_it_by_name():
    out = _run()
    assert out["first"].count("data-remove=") == 3 and "data-remove-yes" not in out["first"]
    asked = out["asked"]
    assert "Take \u201c&lt;b&gt;Rivers&lt;/b&gt;\u201d out of this baseline?" in asked
    assert "2 papers will be left; Original needs 3." in asked and "<b>Rivers" not in asked
    [sent] = [c for c in out["sent"] if c.startswith("DELETE")]
    assert sent == "DELETE /students/s1/samples/1?text_sha256=" + "b" * 64
    assert out["after"].count("data-remove=") == 2 and "Rivers" not in out["after"]
    assert out["message"] == "Removed. Earlier readings used this paper." and "ok" in out["kind"]


@needs_node
def test_keeping_the_paper_sends_nothing():
    out = _run(keep=True)
    assert not [c for c in out["sent"] if c.startswith("DELETE")]
    assert "data-remove-yes" not in out["after"] and out["after"].count("data-remove=") == 3


PAUSED = "Original is paused. Part of it did not load."


@needs_node
@pytest.mark.parametrize(
    "status,detail,shown",
    [
        (409, "This student's papers changed.", "This student's papers changed."),
        (401, "", "Your sign-in has ended. Sign in again, then try once more."),
        (503, PAUSED, PAUSED),
        (503, "storage temporarily unavailable", "The server did not confirm the save"),
        (404, "", "That did not go through, so nothing was removed."),
    ],
)
def test_a_refused_removal_says_why_and_leaves_the_paper(status, detail, shown):
    out = _run(refuse=status, detail=detail)
    assert out["message"].startswith(shown) and "err" in out["kind"]
    assert out["after"].count("data-remove=") == 3


@needs_node
def test_after_adding_the_page_shows_what_it_read_and_offers_to_take_it_out():
    out = _run(paste=True, drift={"recommendation": "accept"})
    assert out["lines"][1] == (
        "Added: 80 words, starting \u201cword0 word1 word2 word3 word4 word5 word6 word7...\u201d. "
        "Not the right paper? "
    )
    assert DIFFERENT not in out["lines"]
    assert DIFFERENT in _run(paste=True, drift={"recommendation": "flag_for_review"})["lines"]


def _added(name, index, words, starts):
    return {
        "filename": name,
        "sample_index": index,
        "words": words,
        "starts": starts,
        "text_sha256": str(index) * 64,
    }


@needs_node
def test_a_batch_names_each_paper_and_the_one_that_looks_different():
    batch = {
        "imported": 2,
        "skipped_duplicates": 0,
        "errors": [],
        "drift_holds": [],
        "added": [_added("a.txt", 3, 612, "The summer"), _added("b.txt", 4, 300, ""), None],
        "drift_notes": [{"filename": "b.txt", "drift": {"recommendation": "rebaseline"}}],
        "provenance": "verified",
    }
    lines = _run(batch=batch)["lines"]
    assert (
        lines[1]
        == "Added a.txt: 612 words, starting \u201cThe summer...\u201d. Not the right paper? "
    )
    assert lines[2:4] == ["Added b.txt: 300 words. Not the right paper? ", DIFFERENT]


@needs_node
def test_the_page_promises_only_what_the_check_can_do():
    assert _run(keep=True)["readiness"] == [CHECK, CHECK]
    # DRIFT_GATE=hold really holds a paper back, so its own sentence stays.
    assert _run(keep=True, gate="hold")["readiness"] == ["held", "held"]
    assert "Original says so" not in _baseline_page()


# ── A paper almost the same as one on file (R1) ──────────────────────────────

SAME = "This looks like a paper already on file (<i>Bees</i>). It was not added."
ASK = "Part of this paper matches a paper already on file (Bees). It was not added."


def _near(band, share=0.82, papers=1):
    return {
        "band": band,
        "papers": [
            {"title": "Bees", "date": "", "share": share, "text_sha256": "abc"[i] * 64}
            for i in range(papers)
        ],
        "choices": ["keep", "replace" if band == "same" else "add"],
    }


@needs_node
@pytest.mark.parametrize(
    "band,papers,buttons,choice",
    [
        (
            "same",
            1,
            ["Replace it with this one", "Keep the one on file"],
            {"near_copy": "replace", "replace_text_sha256": ["a" * 64]},
        ),
        (
            "same",
            2,
            ["Replace them with this one", "Keep the one on file"],
            {"near_copy": "replace", "replace_text_sha256": ["a" * 64, "b" * 64]},
        ),
        ("ask", 1, ["Add it anyway", "Do not add it"], {"near_copy": "add"}),
    ],
)
def test_a_pasted_near_copy_waits_for_the_teachers_answer(band, papers, buttons, choice):
    said = SAME if band == "same" else ASK
    answers = [[409, {"detail": said, "near_copy": _near(band, papers=papers)}]]
    out = _run(paste=True, answers=answers, press="yes")
    assert out["buttons"] == buttons
    first, second = map(json.loads, out["bodies"])
    assert "near_copy" not in first
    assert {k: second[k] for k in choice} == choice and second["text"] == first["text"]
    assert out["lines"][0].startswith("Added as sample")

    kept = _run(paste=True, answers=answers, press="no")
    assert len(kept["bodies"]) == 1 and kept["lines"] == ["Nothing was changed."]
    waiting = _run(paste=True, answers=answers)
    assert waiting["lines"] == [said + " About 82% the same."]


@needs_node
def test_a_near_copy_among_files_is_sent_again_alone_with_the_answer():
    empty = {
        "skipped_duplicates": 0,
        "errors": [],
        "drift_holds": [],
        "added": [],
        "drift_notes": [],
    }
    row = {"filename": "b.txt", "message": ASK, **_near("ask", 0.41)}
    first = {**empty, "imported": 1, "near_copies": [row], "provenance": "verified"}
    last = {**empty, "imported": 1, "near_copies": [], "provenance": "verified"}
    out = _run(batch=last, answers=[[200, first]])
    assert "left out 1 almost the same as a paper on file" in out["lines"][0]
    assert f"b.txt: {ASK} About 41% the same." in out["lines"]
    out = _run(batch=last, answers=[[200, first]], press="yes")
    one, two = (body["sent"] for body in out["bodies"])
    assert [v for k, v in one if k == "files"] == ["a.txt", "b.txt"]
    assert [v for k, v in two if k == "files"] == ["b.txt"] and ["near_copy", "add"] in two


@needs_node
@pytest.mark.parametrize("where", ["exam", "shared"])
def test_an_exam_or_shared_paper_that_is_a_near_copy_asks_too(where):
    near = {"detail": SAME, "near_copy": _near("same")}
    answer = [200, {"status": "near_copy", **near}] if where == "exam" else [409, near]
    out = _run(**{where: "yes"}, answers=[answer])
    assert "Replace it with this one" in out["asked"] and "Keep the one on file" in out["asked"]
    assert "About 82% the same." in out["asked"] and "<i>Bees" not in out["asked"]
    path = "submissions/x1/baseline" if where == "exam" else "past-papers/p1/approve"
    posts = [c for c in out["sent"] if c.startswith("POST")]
    assert posts == [
        f"POST /bluebook/{path}",
        f"POST /bluebook/{path}?near_copy=replace&replace_text_sha256=" + "a" * 64,
    ]
    kept = _run(**{where: "no"}, answers=[answer])
    assert len([c for c in kept["sent"] if c.startswith("POST")]) == 1
    assert "Nothing was changed." in kept["after"] and "near-yes" not in kept["after"]


@needs_node
def test_copies_on_file_are_named_and_count_once_toward_the_minimum():
    out = _run(keep=True, groups=[[0, 2]])
    assert out["note"] == [
        False,
        "Two of these papers are almost the same, so they count as one: Bees, Pears. "
        "Remove the ones you do not need.",
    ]
    plain = _run(keep=True)
    assert out["minimum"].startswith("4 of 3 papers") and plain["minimum"].startswith("5 of")
    assert plain["note"] == [True, ""]


@needs_node
def test_the_page_says_what_was_not_read_and_which_papers_older_counters_measured():
    report = {"words_read": 580, "words_in_file": 612, "notes": ["A table was <b>left out</b>.", 7]}
    batch = {
        "imported": 2,
        "errors": [],
        "drift_holds": [],
        "added": [
            {**_added("a.txt", 3, 580, "The"), "read_report": report},
            {**_added("b.txt", 4, 300, "One"), "read_report": {"words_read": 300, "notes": []}},
        ],
        "provenance": "verified",
    }
    out = _run(batch=batch, measured={"current": 2, "older": 1, "unknown": 1})
    assert out["lines"][2:4] == [
        "Original read 580 of the 612 words in this file.",
        "A table was <b>left out</b>.",  # drawn with textContent
    ]
    assert out["lines"][4].startswith("Added b.txt") and "Original read 300" not in str(out)
    assert out["counters"] == [
        False,
        "2 of 4 papers were measured by an older version of Original, "
        "so small differences from new papers can come from that.",
    ]
    assert _run(keep=True, measured={"current": 3})["counters"] == [True, ""]
