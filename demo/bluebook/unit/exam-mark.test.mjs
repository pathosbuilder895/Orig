import { test } from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';

// Original no longer marks a sealed exam (approved 2026-12-22). An exam sealed
// before that can still hold FLAGGED or INCONCLUSIVE; the list shows it as
// submitted, says the old mark is not used, and links to a new reading.
const built = await build({
  stdin: {
    contents: `
      import React from 'react';
      import { renderToStaticMarkup } from 'react-dom/server';
      import { ResultRow } from './Results.jsx';
      export { hadOldMark } from './Teacher.jsx';
      export const row = (result, open) => renderToStaticMarkup(
        <ResultRow result={result} open={open} canCompare onToggle={() => {}} onNavigate={() => {}} />);
    `,
    loader: 'jsx', resolveDir: new URL('..', import.meta.url).pathname,
  },
  bundle: true, platform: 'node', format: 'cjs', write: false, jsx: 'automatic', logLevel: 'silent',
  loader: { '.css': 'empty' },
});
const store = new Map();
globalThis.window = globalThis;
globalThis.location = new URL('http://x.test/bluebook/');
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, String(v)); },
  removeItem: k => { store.delete(k); },
};
const mod = { exports: {} };
new Function('module', 'exports', 'require', built.outputFiles[0].text)(
  mod, mod.exports, (await import('node:module')).createRequire(import.meta.url));
const { row, hadOldMark } = mod.exports;

const signIn = (role = 'professor', products = ['original', 'bluebook']) => {
  store.clear();
  store.set('original_principal_token', 't');
  store.set('original_role', role);
  store.set('original_products', JSON.stringify(products));
};
const sealed = {
  id: 'sub 1', student: 'Ada Lovelace', candidateId: '00042', exam: 'Ethics', course: 'PHIL',
  words: 847, timeMin: 72, status: 'SUBMITTED', aiScore: null, student_id: 'school:abc', can_compare: true,
};
const HREF = '/original/writing-state.html?student=school%3Aabc&amp;submission=sub%201';
const OLD = /An older version of Original may have marked this booklet\. We no longer use that mark\./;

for (const [name, old] of [
  ['FLAGGED', { status: 'FLAGGED', aiScore: 43 }],
  ['INCONCLUSIVE', { status: 'INCONCLUSIVE' }],
  ['scored but not flagged', { aiScore: 88 }],
]) {
  test(`an old ${name} exam reads as submitted, with the compare link`, () => {
    signIn();
    const html = row({ ...sealed, ...old }, true);
    assert.match(html, />submitted</);
    assert.doesNotMatch(html, /worth a look|inconclusive|flagged|43|88/i);
    assert.ok(html.includes(`href="${HREF}"`), html);
    assert.match(html, />Compare with past writing</);
    assert.match(html, OLD);
    assert.match(html, /Choose Compare with past writing for a new reading\./);
  });
}

test('an exam sealed now says nothing about an old mark', () => {
  signIn();
  const html = row(sealed, true);
  assert.match(html, />submitted</);
  assert.doesNotMatch(html, OLD);
  assert.equal(hadOldMark(sealed), false);
  assert.equal(hadOldMark(null), false);
});

test('a graded exam reads as reviewed whatever is stored', () => {
  signIn();
  assert.match(row({ ...sealed, status: 'FLAGGED', graded_at: '2026-01-12T10:00:00Z' }), />reviewed</);
});

test('no link without Original, without a known student, or for a student', () => {
  const linked = r => /Compare with past writing/.test(row(r, false));
  signIn();
  assert.equal(linked(sealed), true);
  assert.equal(linked({ ...sealed, student_id: '' }), false);
  assert.equal(linked({ ...sealed, can_compare: false }), false); // its writing check was off
  // Nothing to choose, so the old-mark note does not point at a link that is not there.
  const noStudent = row({ ...sealed, student_id: '', status: 'FLAGGED' }, true);
  assert.match(noStudent, OLD);
  assert.doesNotMatch(noStudent, /Choose Compare/);
  signIn('professor', ['bluebook']);
  assert.equal(linked(sealed), false);
  signIn('student');
  assert.equal(linked(sealed), false);
});

test('the link is beside the row button, never inside it', () => {
  signIn();
  const html = row(sealed, false);
  assert.ok(html.indexOf('<a ') > html.indexOf('</div><div class="bb-rcompare">'));
});
