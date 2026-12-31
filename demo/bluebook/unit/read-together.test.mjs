import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

// Short papers read as one on Writing State (demo/original/js/read-together.js).
const require = createRequire(import.meta.url);
const RT = require('../../original/js/read-together.js');

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
const offer = { words: 412, short_under: 500, max_papers: 3, min_words_each: 200 };
const o = { esc, who: 'Ada <b>', date: () => 'Dec 2' };
const words = (w, n) => Array(n).fill(w).join(' ');

test('the offer is read only from a whole server block', () => {
  assert.equal(RT.offer({ class_reading: { together: offer } }), offer);
  for (const ev of [null, {}, { class_reading: {} }, { class_reading: { together: { words: 'x' } } }]) assert.equal(RT.offer(ev), null);
});

test('earlier papers: newest first, never this paper, a copy or a scrap', () => {
  const list = [
    { assignment: 'One', text: words('a', 250) }, { assignment: 'Scrap', text: words('b', 20) },
    { assignment: 'This', text: words('c', 412) }, { assignment: 'One again', text: words('a', 250) }, null, { text: 5 },
    { assignment: 'Two', text: words('d', 300) },
  ];
  assert.deepEqual(RT.earlier(list, words('c', 412) + ' ', offer).map((p) => [p.title, p.words]), [['Two', 300], ['One again', 250]]);
  assert.deepEqual(RT.earlier('odd', '', offer), []);
});

test('the picker escapes names and opens the paste box when nothing is on file', () => {
  const html = RT.form(offer, [{ title: '<i>x', at: '', words: 300 }], o);
  assert.match(html, /This paper is 412 words/);
  assert.ok(!html.includes('<i>') && !html.includes('Ada <b>'));
  assert.ok(!/<details class="rt-paste" open/.test(html));
  assert.match(RT.form(offer, [], o), /<details class="rt-paste" open/);
  assert.equal(RT.button(3), 'Read 3 papers together');
});

test('the answer is words, with no percentage and no guess when the server cannot tell', () => {
  const b = { status: 'ready', reading: 'like', summary: 'S', papers: 3, words: 1200, past_papers: 4, classmates: 9, note: 'N', views: [{ key: 'char', name: 'Words', closer: 0 }, { key: 'habits', name: 'Habits', closer: 1 }] };
  const html = RT.result(b, { esc });
  assert.match(html, /Reads like their past papers/);
  assert.match(html, /1 of 9 classmates’ past papers is closer/);
  assert.ok(!html.includes('%'));
  assert.match(RT.result({ status: 'inconclusive', reason: 'Not enough classmates.' }, { esc }), /Can’t tell yet.*Not enough classmates/);
  assert.match(RT.result({ status: 'ready', reading: 'odd' }, { esc }), /Can’t tell yet/);
  assert.equal(RT.result(null, { esc }), '');
});

test('a refusal names the paper by its title, and long papers are not offered', () => {
  const t = ['This paper', '“Essay 2”', 'The pasted paper'];
  assert.equal(RT.named('Paper 2 has 50 words. Paper 1 is fine.', t), '“Essay 2” has 50 words. Paper 1 is fine.');
  assert.equal(RT.named('Papers 1 and 3 are almost the same.', t), 'This paper and The pasted paper are almost the same.');
  assert.equal(RT.named('Papers 1 and 9 are almost the same.', t), 'Papers 1 and 9 are almost the same.');
  assert.deepEqual(RT.earlier([{ assignment: 'Long', text: words('x', 2001) }], '', { ...offer, max_words_each: 2000 }), []);
});
