import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

// Writing State's habit lists (demo/original/js/tier-panel.js, habit-families.js)
// and the words for habits that cannot be compared (evidence-view.js): a habit
// with too few cases on a side says "Not enough to compare" and is in no list
// of differences or likenesses; a counted habit with none anywhere is not
// "still like them"; a family of habits that move with sentence length takes
// one place. Display only: no value is changed.
const require = createRequire(import.meta.url);
const EV = require('../../original/js/evidence-view.js');
const HF = require('../../original/js/habit-families.js');
const TP = require('../../original/js/tier-panel.js');

const past = (values) => values.map((value, i) => ({ paper: `past paper ${i + 1}`, value }));
function entry(code, over = {}) {
  const [t, p] = over.values || [0.5, [0.4, 0.5, 0.6]];
  const lo = Math.min(...p), hi = Math.max(...p);
  const out = t < lo - 1e-9 || t > hi + 1e-9;
  const base = {
    code, name: over.name || code, kind: 'whole_text', in_top_list: false, rank: over.rank || 1,
    display: { style: 'compare' },
    engine_scale: {
      this_paper: t, past_papers: past(p), past_range: [lo, hi], difference: t - (lo + hi) / 2,
      outside_past_range: out,
    },
    unmeasured: { this_paper: false, past_papers: p.map(() => false) },
    none_anywhere: false,
  };
  const { values, ...rest } = over;
  return { ...base, ...rest };
}
const ESC = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');

test('too few cases on this paper or on every past paper: not enough to compare', () => {
  const thisSide = entry('a', { unmeasured: { this_paper: true, past_papers: [false, false, false] } });
  const allPast = entry('b', { unmeasured: { this_paper: false, past_papers: [true, true, true] } });
  const onePast = entry('c', { unmeasured: { this_paper: false, past_papers: [true, false, false] } });
  assert.equal(EV.isUnmeasured(thisSide), true);
  assert.equal(EV.isUnmeasured(allPast), true);
  assert.equal(EV.isUnmeasured(onePast), false);
  assert.equal(EV.isUnmeasured(entry('d', { unmeasured: { this_paper: false, past_papers: [] } })), false);
  assert.equal(EV.isUnmeasured(entry('e', { unmeasured: [] })), false);
  assert.equal(EV.isUnmeasured(null), false);
  for (const f of [thisSide, allPast]) {
    assert.equal(EV.statusWords(f), 'Not enough to compare');
    assert.equal(EV.statusLine(f), EV.NOT_ENOUGH_LINE);
    assert.equal(EV.isComparable(f), false);
    assert.equal(EV.compareWords(f), '');
    assert.equal(EV.differenceLine(f), '');
    assert.equal(EV.oneLine(f), EV.NOT_ENOUGH_LINE);
    assert.equal(EV.noteFor(f, []), EV.NOT_ENOUGH_LINE);
    assert.equal(EV.noticeFor(f), EV.NOT_ENOUGH_LINE);
  }
  assert.match(EV.NOT_ENOUGH_LINE, /^Too few cases in this paper or the past papers to compare\./);
  assert.equal(EV.isClean(EV.NOT_ENOUGH_LINE), true);
});

test('a past paper with nothing to measure is left out of the comparison', () => {
  const f = entry('c', { values: [0.9, [0.95, 0.2, 0.3]], unmeasured: { this_paper: false, past_papers: [true, false, false] } });
  assert.equal(EV.compareWords(f), 'higher than both past papers');
  assert.equal(EV.compareWords(entry('c', { values: [0.9, [0.95, 0.2, 0.3]] })), 'higher than 2 of 3 past papers');
});

test('none in any paper: its own words, never a likeness', () => {
  const none = entry('dash_rate', { kind: 'located', values: [0, [0, 0, 0]], none_anywhere: true });
  assert.equal(EV.isNoneAnywhere(none), true);
  assert.equal(EV.statusWords(none), 'None in any paper');
  assert.match(EV.statusLine(none), /^None in this paper and none in any past paper/);
  assert.equal(EV.differenceLine(none), EV.statusLine(none));
  assert.equal(EV.oneLine(none), EV.statusLine(none));
  assert.equal(EV.noteFor(none, []), EV.statusLine(none));
  assert.equal(EV.noticeFor(none), EV.statusLine(none));
  // Too few cases wins over none anywhere.
  const both = { ...none, unmeasured: { this_paper: true, past_papers: [false, false, false] } };
  assert.equal(EV.isNoneAnywhere(both), false);
  assert.equal(EV.statusWords(both), 'Not enough to compare');
  const ev = { all_features: [none, entry('x', { values: [0.5, [0.4, 0.5, 0.6]], kind: 'whole_text' })] };
  assert.deepEqual(EV.steady(ev, 4, 2).map((f) => f.code), ['x']);
});

test('not compared and switched off have their own words; a compared habit has none', () => {
  const nc = entry('semantic_centroid_proximity', { kind: 'not_compared' });
  assert.equal(EV.statusWords(nc), 'Not compared');
  assert.equal(EV.statusLine(nc), EV.NOT_COMPARED_LINE);
  assert.equal(EV.compareWords(nc), '');
  const off = entry('typing_speed_cv', { kind: 'off' });
  assert.equal(EV.statusWords(off), 'Switched off');
  assert.match(EV.statusLine(off), /switched off/);
  const ok = entry('x');
  assert.equal(EV.statusWords(ok), '');
  assert.equal(EV.statusLine(ok), '');
  assert.equal(EV.statusWords(null), '');
  assert.ok(EV.NOT_COMPARED_CODES.includes('char_trigram_profile_divergence'));
  assert.equal(EV.NOT_COMPARED_CODES.length, 7);
});

test('the summary leaves habits with too few cases out of its counts and says so', () => {
  const ev = { all_features: [
    entry('a', { values: [0.9, [0.4, 0.5, 0.6]] }),
    entry('b', { unmeasured: { this_paper: true, past_papers: [false, false, false] } }),
    entry('c', { unmeasured: { this_paper: true, past_papers: [false, false, false] } }),
  ] };
  const sum = EV.summarize(ev);
  assert.equal(sum.active, 1);
  assert.equal(sum.notEnough, 2);
  const lines = EV.summarySentences(sum);
  assert.ok(lines.includes('2 measurements had too few cases in this paper or the past papers to compare, so they are left out of these counts.'));
  const one = EV.summarySentences({ ...sum, notEnough: 1 });
  assert.ok(one.includes('1 measurement had too few cases in this paper or the past papers to compare, so it is left out of these counts.'));
});

test('two different shares that round alike are shown one decimal finer', () => {
  const f = entry('function_word_ratio', {
    display: { style: 'percent', of: 'of words', engine_is_raw: true }, values: [0.4904, [0.4912, 0.5, 0.51]],
  });
  const n = EV.readable(f);
  assert.equal(n.show(n.thisValue), '49.0%');
  assert.equal(EV.rangeText(n), '49.1% to 51.0%');
  assert.equal(EV.pctFine(0), '0%');
  assert.equal(EV.pctFine(null), '–');
  const apart = EV.readable(entry('x', { display: { style: 'percent', of: 'of words', engine_is_raw: true }, values: [0.3, [0.4912, 0.5, 0.51]] }));
  assert.equal(apart.show(0.3), '30%');
  // A plain unit, too.
  const u = EV.readable(entry('x', { display: { style: 'unit', unit: 'per 100 words', engine_is_raw: true }, values: [2.04, [2.01, 3, 4]] }));
  assert.equal(u.show(2.04), '2.04');
  assert.equal(u.show(123.45), '123.5');
  assert.equal(u.show(0.12345), '0.123');
  assert.equal(u.show(0), '0');
  assert.equal(u.show(null), '–');
});

test('a kind names each past paper’s kind, never "x to y"', () => {
  const labels = { 0: 'no lists', 0.2: 'numbered lists', 1: 'lists inside sentences' };
  const f = entry('list_marker_preference', { display: { style: 'category', labels, engine_is_raw: true }, values: [0.2, [0, 0, 1]] });
  const n = EV.readable(f);
  assert.equal(EV.rangeText(n), 'no lists in 2 papers, lists inside sentences in 1 paper');
  const same = EV.readable(entry('list_marker_preference', { display: { style: 'category', labels, engine_is_raw: true }, values: [0.2, [0, 0, 0]] }));
  assert.equal(EV.rangeText(same), 'no lists');
});

test('one list of modal verbs, and first person names we, us and our', () => {
  assert.equal(EV.MODALS, 'can, may, might, must, should, would');
  assert.ok(EV.PHRASES.modal_verb_ratio.every((p) => p.includes('(can, may, might, must, should, would)')));
  assert.ok(EV.PHRASES.first_person_ratio.every((p) => p.includes('I, me, my, we, us, our')));
});

test('a family of sentence-length habits takes one place; freed places go to the next habit outside the range', () => {
  const far = [0.95, [0.4, 0.5, 0.6]];
  const top = [
    entry('sentence_length_variance', { in_top_list: true, values: far, rank: 1 }),
    entry('pronoun_ambiguity_rate', { in_top_list: true, values: far, rank: 2 }),
    entry('clause_depth_mean', { in_top_list: true, values: far, rank: 3 }),
    entry('mean_sentence_length', { in_top_list: true, values: far, rank: 4 }),
    entry('error_topology_consistency', { in_top_list: true, values: far, rank: 5, unmeasured: { this_paper: true, past_papers: [false, false, false] } }),
  ];
  const pool = [
    ...top,
    entry('burstiness', { values: far, rank: 6 }),
    entry('comma_rate', { values: far, rank: 7 }),
    entry('dash_rate', { values: [0.5, [0.4, 0.5, 0.6]], rank: 8 }),
    entry('quote_rate', { values: far, rank: 9, none_anywhere: true }),
    entry('question_ratio', { values: far, rank: 10 }),
    entry('typing_speed_cv', { values: far, rank: 11, kind: 'off' }),
    entry('semicolon_colon_rate', { values: far, rank: 12 }),
    entry('passive_voice_ratio', { values: far, rank: 13 }),
    entry('latinate_ratio', { values: far, rank: 14 }),
  ];
  const ev = { features: top.map((f) => ({ code: f.code })), all_features: pool };
  const L = TP.lists(ev, EV, { families: HF });
  assert.deepEqual(L.diff.map((f) => f.code), ['sentence_length_variance', 'comma_rate', 'question_ratio', 'semicolon_colon_rate', 'latinate_ratio']);
  assert.deepEqual(L.diff[0].related.map((f) => f.code), ['pronoun_ambiguity_rate', 'clause_depth_mean', 'mean_sentence_length', 'burstiness', 'passive_voice_ratio']);
  assert.deepEqual(L.diff.map((f) => f.filled), [false, true, true, true, true]);
  assert.deepEqual(L.notEnough.map((f) => f.code), ['error_topology_consistency']);
  assert.deepEqual(L.notCompared, []);
  // Still like them: never a listed or related habit, never "none anywhere".
  assert.deepEqual(L.alike.map((f) => f.code), ['dash_rate']);
  const html = TP.rowsHTML(L.diff, 'diff', { esc: ESC, EV, byCode: {} });
  assert.match(html, /\+ related:<\/span> <button type="button" class="gl-rel gl-link" data-code="pronoun_ambiguity_rate"/);
  assert.match(html, /on Original’s list · outside past range/);
  assert.equal((html.match(/on Original’s list/g) || []).length, 1);
  const alike = TP.rowsHTML(L.alike, 'alike', { esc: ESC, EV, byCode: {} });
  assert.doesNotMatch(alike, /gl-tag|gl-rels/);
});

test('without a families file every top habit keeps its own place; only measured habits are listed', () => {
  const top = [entry('mean_sentence_length', { in_top_list: true }), entry('burstiness', { in_top_list: true, unmeasured: { this_paper: true, past_papers: [] } })];
  const ev = { features: top.map((f) => ({ code: f.code })), all_features: top };
  const L = TP.lists(ev, EV, {});
  assert.deepEqual(L.diff.map((f) => f.code), ['mean_sentence_length']);
  assert.deepEqual(HF.group(null, null, () => true, () => true), []);
  assert.equal(HF.familyOf('comma_rate'), null);
  assert.equal(HF.familyOf('burstiness'), 'sentence_length');
  // A page script without the evidence helpers still gets Original's list.
  const bare = TP.lists(ev, { isHidden: () => false }, {});
  assert.deepEqual(bare.diff.map((f) => f.code), ['mean_sentence_length', 'burstiness']);
  assert.deepEqual(bare.notEnough, []);
  assert.deepEqual(bare.alike, []);
});

test('habits that cannot be compared are named in a box with one plain reason', () => {
  const nc = entry('char_trigram_profile_divergence', { kind: 'not_compared', name: 'Drift in <letter> patterns' });
  const ev = { features: [], all_features: [nc, entry('x')] };
  const L = TP.lists(ev, EV, { families: HF });
  assert.deepEqual(L.notCompared.map((f) => f.code), ['char_trigram_profile_divergence']);
  const html = TP.namesHTML(L.notCompared, 'Past papers have no value for these.', { esc: ESC, EV, byCode: {} });
  assert.match(html, /^<div class="gl-nec"><button type="button" class="gl-nm-btn gl-link" data-code="char_trigram_profile_divergence">Drift in &lt;letter> patterns<\/button><span class="gl-why">Past papers have no value for these\.<\/span><\/div>$/);
  assert.equal(TP.namesHTML([], 'x', { esc: ESC, EV }), '');
  const two = TP.namesHTML([entry('a'), entry('b')], 'why', { esc: ESC, byCode: { a: { name: 'A' } } });
  assert.match(two, /data-code="a">a<\/button><span class="gl-dot" aria-hidden="true"> · <\/span><button/);
});

test('each tier counts its habits outside the past range, leaving out those it cannot compare', () => {
  const far = [0.95, [0.4, 0.5, 0.6]];
  const byCode = { a: { tier: 'tier1' }, b: { tier: 'tier1' }, c: { tier: 'tier2' }, d: { tier: 'tier2' }, e: { tier: 'tier3' } };
  const ev = { all_features: [
    entry('a', { values: far }), entry('b', { values: far }), entry('c'),
    entry('d', { values: far, unmeasured: { this_paper: true, past_papers: [false] } }),
    entry('e', { values: far, kind: 'not_compared' }), entry('zz', { values: far }), null,
  ] };
  assert.deepEqual(TP.outsideByTier(ev, EV, byCode), { tier1: 2, tier2: 0 });
  assert.deepEqual(TP.outsideByTier(null, EV, byCode), {});
});
