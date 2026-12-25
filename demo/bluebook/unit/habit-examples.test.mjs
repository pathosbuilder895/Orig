import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

// The example of one habit (demo/original/js/evidence-cards.js exampleHTML):
// real passages with their counted parts marked, a made-up one where the
// writing has none, and never a habit with neither.
const require = createRequire(import.meta.url);
const EV = require('../../original/js/evidence-view.js');
const GUIDE = require('../../original/js/habit-guide.js');
const EC = require('../../original/js/evidence-cards.js')(EV, GUIDE);

const passage = (over = {}) => ({
  start: 3, end: 30, clipped_start: false, clipped_end: true, lead: 'From the start',
  parts: [{ t: 'We ' }, { t: 'quickly', k: 1 }, { t: ' <b>ran</b>' }, { n: '4 words' }], ...over,
});
const whole = (over = {}) => ({
  code: 'adverb_rate', name: 'Adverb frequency', kind: 'whole_text', description: 'Words that say how.',
  note: 'n', display: { style: 'unit', unit: 'per 100 words' }, engine_scale: {}, plain: null,
  illustration: {
    what: 'Marked: adverbs.', legend: ['one', 'two'],
    this_paper: { paper: 'this paper', passages: [passage()], reading: '1 of these 4 words is an adverb.' },
    past_paper: { paper: 'past paper 1', passages: [], none: 'This paper has no adverbs.' },
  }, ...over,
});
const papers = [{ paper: 'past paper 1', assignment: 'The Ferry' }];

test('a passage shows its place, its marks and its note, with student text escaped', () => {
  const html = EC.exampleHTML(whole(), { papers });
  assert.match(html, /<span class="hx-w">From the start<\/span>We <mark class="k1">quickly<\/mark> &lt;b&gt;ran&lt;\/b&gt; \u2026<span class="hx-n">4 words<\/span>/);
  assert.match(html, /1 of these 4 words is an adverb\./);
  assert.match(html, /<div class="ex-lbl base">The Ferry<\/div><p class="none-line">This paper has no adverbs\.<\/p>/);
  assert.match(html, /<mark class="k1">one<\/mark> <mark class="k2">two<\/mark>/);
  assert.doesNotMatch(html, /Made-up/);
});

test('with no passage in either paper, or no example at all, a labelled made-up one stands in', () => {
  const none = { paper: 'p', passages: [], none: 'None here.' };
  const f = whole();
  f.illustration = { what: 'x', this_paper: none, past_paper: null };
  assert.match(EC.exampleHTML(f, { papers }), /None here\.[\s\S]*Made-up example/);
  assert.match(EC.exampleHTML(whole({ illustration: undefined }), {}), /^<div class="hx hx-made"[^>]*>[\s\S]*Made-up example/);
  assert.equal(EC.exampleHTML(null), '');
});

test('the card explains the habit, and its notes no longer say there is nothing to show', () => {
  const html = EC.card(whole(), { papers });
  assert.match(html, /<span class="ex-about">Words that say how\.<\/span>/);
  assert.doesNotMatch(EC.card(whole(), { papers, noHead: true }), /ex-about/);
  const list = EC.otherList([whole({ note: 'No single sentence shows it.' })], { papers });
  assert.match(list, /ex-other-desc/);
  assert.doesNotMatch(list, /No single sentence/);
});

test('without the guide the page still works', () => {
  const bare = require('../../original/js/evidence-cards.js')(EV);
  assert.equal(bare.madeUp('comma_rate'), '');
  assert.equal(bare.about('typing_speed_cv'), '');
  assert.match(EC.about('typing_speed_cv'), /typing speed/);
});
