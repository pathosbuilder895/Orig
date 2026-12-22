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
  if (path === '/students/s1/samples/1' && method === 'DELETE') {
    if (sc.refuse) return [sc.refuse, { detail: sc.detail }];
    papers = papers.filter((p) => p.text_sha256 !== 'b'.repeat(64));
    return [200, { removed: 1, message: 'Removed. Earlier readings used this paper.' }];
  }
  if (method === 'POST' && path === '/students/s1/baseline/upload-batch') return [200, sc.batch];
  return [404, {}];
}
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
  out.sent = sent;
  process.stdout.write(JSON.stringify(out));
  process.exit(0);
})();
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
    swap("const calls = [];", "const calls = [];\nconst sent = [];")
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
            "globalThis.FormData = class { append() {} };\n" + head + _MAIN,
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
