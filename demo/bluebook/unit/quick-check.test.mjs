import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

// The 30-second check on Writing State (demo/original/js/quick-check.js).
const require = createRequire(import.meta.url);
const QC = require('../../original/js/quick-check.js');
const EV = require('../../original/js/evidence-view.js');

const words = (n, w = 'word') => Array.from({ length: n }, (_, i) => w + i).join(' ');
const CODES = ['mean_sentence_length', 'comma_rate', 'parenthetical_rate', 'dash_rate', 'contraction_rate', 'question_ratio', 'semicolon_colon_rate'];
const habit = (code, outside, now = 2, difference = 0.2, extra = {}) => ({
  code, kind: 'located', engine_scale: { outside_past_range: outside, difference }, plain: { this_paper: now }, ...extra,
});
const PAST = [
  { paper: 'past paper 1', submitted_at: '2026-09-01', kind: 'proctored' },
  { paper: 'past paper 2', submitted_at: '2026-10-01', kind: 'proctored' },
  { paper: 'past paper 3', submitted_at: '2026-12-01', kind: 'unverified' },
];
const TEXT = `My Essay\n\n${words(60)}.\n\nShort one here. The dog that I found was hiding behind the old red barn. End.`;
const opts = (o = {}) => ({ text: TEXT, pastText: (l) => `${l} says ${words(50, 'past')}`, kindOf: (p) => p.kind, ...o });
const ev = (o = {}) => ({ all_features: CODES.map((c, i) => habit(c, i % 2 === 0)), baseline_papers: PAST, ...o });
const show = { esc: String, who: 'Sam', pastName: 'A long past paper title here · Oct 1, 2026' };

test('it reads the newest paper written in class, not the newest upload', () => {
  const m = QC.build(ev(), opts());
  assert.equal(m.past.paper, 'past paper 2');
  assert.equal(m.inClass, true);
  assert.match(QC.html(m, show), /Written in class/);
});

test('with nothing written in class it uses the newest paper and says so', () => {
  const m = QC.build(ev({ baseline_papers: PAST.map((p) => ({ ...p, kind: 'verified' })) }), opts());
  assert.equal(m.past.paper, 'past paper 3');
  const h = QC.html(m, show);
  assert.doesNotMatch(h, />Written in class</);
  assert.match(h, /No past paper here was written in class/);
});

test('passages are the first words of each paper, a title line passed over', () => {
  const m = QC.build(ev(), opts());
  assert.ok(m.here.startsWith('word0 word1 '));
  assert.ok(m.here.endsWith(' …'));
  assert.ok(m.there.startsWith('past paper 2 says past0'));
});

test('both sides are always shown, at most three each, and they follow the server flag', () => {
  const m = QC.build(ev(), opts());
  assert.deepEqual(m.changed.map((h) => h.code), ['mean_sentence_length', 'parenthetical_rate', 'contraction_rate']);
  assert.deepEqual(m.same.map((h) => h.code), ['comma_rate', 'dash_rate', 'question_ratio']);
  const none = QC.html(QC.build(ev({ all_features: [habit('comma_rate', true, 1, -0.3)] }), opts()), show);
  assert.match(none, /Same as before<\/span><span class="qc-none">None/);
  assert.match(none, /Commas: <b>fewer/);
});

test('a habit the paper never uses is not called the same, and gone reads "none here"', () => {
  const m = QC.build(ev({ all_features: [habit('dash_rate', false, 0), habit('comma_rate', true, 0, -0.4)] }), opts());
  assert.deepEqual(m.same, []);
  assert.equal(m.changed[0].how, 'none here');
});

test('habits with nothing to measure, switched off or without numbers are left out', () => {
  const m = QC.build(ev({ all_features: [
    habit('comma_rate', true, 1, 0.2, { unmeasured: { this_paper: true } }), habit('dash_rate', true, 1, 0.2, { kind: 'off' }),
    habit('question_ratio', true, null), habit('mean_sentence_length', false), null] }), opts());
  assert.deepEqual([m.same.length, m.changed.length], [1, 0]);
});

test('nothing is shown without a fair pair; a past text still loading is named', () => {
  assert.equal(QC.build(null, opts()), null);
  assert.equal(QC.build(ev({ baseline_papers: [] }), opts()), null);
  assert.equal(QC.build(ev({ all_features: [] }), opts()), null);
  assert.equal(QC.build(ev(), opts({ text: 'Too short.' })), null);
  assert.deepEqual(QC.build(ev(), opts({ pastText: () => '' })), { waiting: 'past paper 2' });
});

test('the class line repeats the class reading, whichever way it goes', () => {
  const line = (b) => QC.build(ev({ class_reading: { status: 'ready', classmates: 24, ...b } }), opts()).classLine;
  assert.match(line({ reading: 'like' }), /24 classmates, it reads like this student/);
  assert.match(line({ reading: 'less_like' }), /reads less like/);
  assert.match(line({ reading: 'cant_tell' }), /can’t tell/);
  assert.match(line({ reading: 'cant_tell', assignment_check: { moved_class: true } }), /assignment changed/);
  assert.equal(QC.build(ev({ class_reading: { status: 'inconclusive' } }), opts()).classLine, '');
});

test('the question reads out one sentence from the later half', () => {
  assert.equal(QC.askSentence(TEXT), 'The dog that I found was hiding behind the old red barn.');
  assert.equal(QC.askSentence('Hi.'), '');
});

test('it takes 30 seconds at most to read, at its longest', () => {
  for (const kind of ['proctored', 'verified']) {
    const m = QC.build(ev({ baseline_papers: PAST.map((p) => ({ ...p, kind })), class_reading: { status: 'ready', classmates: 24, reading: 'less_like' } }), opts());
    assert.equal(m.same.length + m.changed.length, 6);
    const n = QC.wordsShown(QC.html(m, show));
    assert.ok(n <= QC.MAX_WORDS, `${n} words`);
  }
});

test('its words pass the teacher-page wording check, never settle who wrote it, and student text is escaped', () => {
  const m = QC.build(ev(), opts({ text: `<img src=x> ${words(40)}` }));
  const h = QC.html(m, { ...show, esc: (s) => String(s).replace(/</g, '&lt;') });
  assert.ok(EV.isClean(h));
  assert.doesNotMatch(h, /<img/);
  assert.match(h, /Other writers can share these habits too/);
  assert.doesNotMatch(h, /\d+ ?%/);
});

// The five signs (original/flag_signs.py), shown when the class was large enough.
const sign = (key, on, examples = [], changed = []) => ({ key, name: `Name of ${key}`, on, examples, changed });
const signs = (o = {}) => ({
  lit: 3, of: 5, needed: 3, pattern: 'false_flag', summary: '3 of 5 signs point to a false flag.',
  signs: [sign('typing', true, ['comma before “but”', 'brackets']), sign('phrases', true, ['a bit of']), sign('habits', false, [], ['longer sentences']), sign('words', false), sign('class', true)], ...o,
});
const withSigns = (s) => ev({ class_reading: { status: 'ready', reading: 'like', classmates: 20, signs: s } });

test('the five signs replace the side-by-side passages, each lit or not with what it saw', () => {
  const h = QC.html(QC.build(withSigns(signs()), opts()), show);
  assert.match(h, /Is this a false flag\?/);
  assert.match(h, /3 of 5 signs point to a false flag\./);
  assert.equal((h.match(/<li class="on"/g) || []).length, 3);
  assert.match(h, /comma before “but”, brackets/);
  assert.match(h, /“a bit of”/);
  assert.match(h, /gone: longer sentences/);
  assert.match(h, /no clear match/);
  assert.match(h, /closer to this student than to classmates/);
  assert.match(h, /not proof/);
  assert.doesNotMatch(h, /qc-two|%/);
});

test('the signs stay inside 30 seconds of reading at their longest', () => {
  const long = ['no comma after an opening word', 'sentences that start with “But” or “And”', 'writes words out, no contractions'];
  const s = signs({ signs: ['typing', 'phrases', 'habits', 'words', 'class'].map((k) => sign(k, true, k === 'phrases' ? ['at the end of', 'one of the most', 'a lot of the'] : k === 'words' ? ['one', 'two', 'three'] : long)) });
  assert.ok(QC.wordsShown(QC.html(QC.build(withSigns(s), opts()), show)) <= QC.MAX_WORDS);
});

test('without signs it falls back to the passages, and sign text is escaped', () => {
  for (const s of [null, undefined, {}, signs({ signs: [] }), signs({ lit: null })]) assert.ok(QC.build(withSigns(s), opts()).here);
  const h = QC.html(QC.build(withSigns(signs({ signs: [sign('words', true, ['<img>'])] })), opts()), { ...show, esc: (x) => String(x).replace(/</g, '&lt;') });
  assert.doesNotMatch(h, /<img>/);
});

test('"Still not sure" offers a follow-up in class, outside the words a teacher reads first', () => {
  const h = QC.html(QC.build(ev(), opts()), show);
  assert.match(h, /<div class="qc-ask"[\s\S]*href="\/bluebook\/#followup"/);
  assert.ok(QC.wordsShown(h) <= QC.MAX_WORDS);
});

test('the limit beside "reads like them" says what it cannot rule out and accuses nobody', () => {
  const h = EV.copyLimitHtml();
  assert.match(h, /can write like them/);
  assert.match(h, /not a sign about this one/);
  assert.match(h, /href="\/bluebook\/#followup"/);
});
