import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

// Writing State's three columns (2026-12-05): an example inside its paragraph,
// the paper opened at it, marks that never stop inside a word, and the two
// "Habits to look at" lists. demo/original/js/paper-reader.js, tier-panel.js.
const require = createRequire(import.meta.url);
const PR = require('../../original/js/paper-reader.js');
const TP = require('../../original/js/tier-panel.js');
const EV = require('../../original/js/evidence-view.js');

const TEXT = 'First paragraph here. It has two sentences.\n\nA time came when men thought it a necessity of nature that their governors should rule. Then more.\n\nLast one.';
const quote = (sentence, match) => {
  const ps = TEXT.indexOf(sentence), ms = TEXT.indexOf(match, ps);
  return { paper: 'past paper 1', passage: sentence, passage_start: ps, passage_end: ps + sentence.length, match, match_start: ms, match_end: ms + match.length };
};

test('paragraphs split on blank lines, else on single line breaks', () => {
  assert.equal(PR.paragraphs(TEXT).length, 3);
  assert.equal(PR.paragraphs('one\ntwo\nthree').length, 3);
  assert.equal(PR.paragraphs('one\ntwo\n\nthree').length, 2);
});

test('an example is shown inside its own paragraph, the counted part an exact slice', () => {
  const s = 'A time came when men thought it a necessity of nature that their governors should rule.';
  const c = PR.contextHTML(TEXT, quote(s, 'nature that the'));
  assert.equal(c.paragraph, 2);
  assert.equal(c.of, 3);
  assert.match(c.html, /<mark>nature that the<\/mark><span class="mk-cont">ir<\/span>/);
  assert.match(c.html, /class="ctx">\s*Then more\./);
});

test('offsets that do not name the passage give nothing, so the page keeps the passage alone', () => {
  const q = quote('It has two sentences.', 'two');
  assert.equal(PR.contextHTML(TEXT, { ...q, passage_start: q.passage_start + 1 }), null);
  assert.equal(PR.contextHTML('', q), null);
});

test('the reader marks the example paragraph and numbers every paragraph', () => {
  const r = PR.readerHTML(TEXT, quote('Last one.', 'Last'));
  assert.equal(r.paragraph, 3);
  assert.equal((r.html.match(/class="rd-p/g) || []).length, 3);
  assert.match(r.html, /rd-p cur" id="rd-p-3"/);
});

test('word span grows a cut mark to whole words only', () => {
  const t = 'nature that their';
  assert.deepEqual(PR.wordSpan(t, 0, 15), [0, 17]);
  assert.deepEqual(PR.wordSpan(t, 0, 6), [0, 6]);
});

test('habits to look at: Original\'s list first, held-steady habits never repeat it', () => {
  const f = (code, extra) => ({ code, name: code, kind: 'whole_text', rank: 1, engine_scale: { past_papers: [{ value: 0.5 }], difference: 0.01, outside_past_range: false }, ...extra });
  const ev = { features: [{ code: 'a' }, { code: 'b' }], all_features: [f('a'), f('b'), f('c'), f('d', { engine_scale: { past_papers: [{ value: 0.5 }], difference: 0.2, outside_past_range: true } })] };
  const L = TP.lists(ev, EV, {});
  assert.deepEqual(L.diff.map((x) => x.code), ['a', 'b']);
  assert.ok(!L.alike.some((x) => x.code === 'a' || x.code === 'b' || x.code === 'd'));
  const byCode = { a: { tier: 'tier1' }, b: { tier: 'tier1' } };
  assert.deepEqual(TP.countByTier(L.diff, byCode), { tier1: 2 });
  // A supplied steadiness reorders; without one the server's order stands.
  assert.deepEqual(TP.lists(ev, EV, { steadiness: (c) => ({ a: 1, b: 2 })[c] }).diff.map((x) => x.code), ['b', 'a']);
  const html = TP.rowsHTML(L.diff, 'diff', { esc: (s) => String(s), EV, byCode });
  assert.match(html, /<li class="gl-row" data-code="a" data-group="1" data-tier="tier1" data-rank="1"><a class="gl-link"/);
});
