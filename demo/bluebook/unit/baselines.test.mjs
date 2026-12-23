import { test } from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';

const bundle = async (file) => {
  const built = await build({
    entryPoints: [new URL(file, import.meta.url).pathname],
    bundle: true, platform: 'node', format: 'esm', write: false, jsx: 'automatic', logLevel: 'silent',
    loader: { '.css': 'empty' },  // forms.jsx imports its stylesheet; node has no use for it
  });
  return import('data:text/javascript;base64,' + Buffer.from(built.outputFiles[0].text).toString('base64'));
};

globalThis.window = { BB_API_BASE: '' };
globalThis.localStorage = { getItem: () => 'test-session', setItem() {}, removeItem() {} };
const { BB_API, ORIGINAL_TESTING_NOTICE } = await bundle('../components.jsx');
const { baselineSummary, analyseInOriginalHref } = await bundle('../Teacher.jsx');

test('baseline API methods call the approval routes', async () => {
  const calls = [];
  globalThis.fetch = async (url, init) => { calls.push([init.method, url]); return new Response('{}'); };
  await BB_API.addToBaseline('s 1');
  await BB_API.removeFromBaseline('s 1');
  await BB_API.examBaselineStatus('e/1');
  await BB_API.addExamToBaselines('e/1');
  assert.deepEqual(calls, [
    ['POST', '/bluebook/submissions/s%201/baseline'],
    ['DELETE', '/bluebook/submissions/s%201/baseline'],
    ['GET', '/bluebook/exams/e%2F1/baseline'],
    ['POST', '/bluebook/exams/e%2F1/baseline'],
  ]);
});

test('the bulk summary counts every outcome and names students not added', () => {
  assert.equal(
    baselineSummary({ added: 2, already_in_baseline: 1, held: 1, nothing_written: 0, errors: 0,
      results: [{ status: 'held', student: 'Ana' }, { status: 'added', student: 'Ben' }] }),
    '2 added · 1 already in baseline · 1 not added (differ strongly from earlier samples). Not added: Ana. '
      + ORIGINAL_TESTING_NOTICE,
  );
  assert.equal(
    baselineSummary({ added: 0, already_in_baseline: 0, held: 0, nothing_written: 1, errors: 1, results: [] }),
    '0 added · 0 already in baseline · 0 not added (differ strongly from earlier samples) · 1 with nothing written · 1 could not be added.',
  );
});

test('the bulk summary never speaks of a review queue', () => {
  const text = baselineSummary({ added: 0, already_in_baseline: 0, held: 2, nothing_written: 0, errors: 0,
    results: [{ status: 'held', student: 'Ana' }, { status: 'held', student: 'Ben' }] });
  assert.doesNotMatch(text, /review|held/i);
  assert.match(text, /Not added: Ana, Ben\. Testing phase:/);
});

test('a "not added" result carries the testing-phase label, and only then', () => {
  // "Not added" is Original's comparison with earlier samples (NORTH_STAR rule 10).
  const held = baselineSummary({ added: 0, already_in_baseline: 0, held: 1, nothing_written: 0, errors: 0,
    results: [{ status: 'held', student: 'Ana' }] });
  assert.ok(held.endsWith(ORIGINAL_TESTING_NOTICE), held);
  const none = baselineSummary({ added: 1, already_in_baseline: 0, held: 0, nothing_written: 0, errors: 0,
    results: [{ status: 'added', student: 'Ana' }] });
  assert.ok(!none.includes(ORIGINAL_TESTING_NOTICE), none);
});

test('the bulk summary lists sittings set aside for review', () => {
  assert.equal(
    baselineSummary({ added: 1, already_in_baseline: 0, held: 0, needs_review: 2, nothing_written: 0, errors: 0,
      results: [
        { status: 'needs_review', student: 'Ana', detail: 'late' },
        { status: 'needs_review', student: 'Ben', detail: '2 lockdown warnings' },
        { status: 'added', student: 'Cy' },
      ] }),
    '1 added · 0 already in baseline · 0 not added (differ strongly from earlier samples) · '
      + '2 set aside for your review (late or with lockdown warnings). '
      + 'Set aside: Ana (late), Ben (2 lockdown warnings).',
  );
});

test('the reader links a sealed exam to Writing State for staff with Original only', () => {
  const sub = { id: 'sub/1', student_id: 't1:stu 1', can_compare: true };
  assert.equal(
    analyseInOriginalHref(sub, { hasOriginal: true, staff: true }),
    '/original/writing-state.html?student=t1%3Astu%201&submission=sub%2F1',
  );
  assert.equal(analyseInOriginalHref(sub, { hasOriginal: false, staff: true }), null);
  assert.equal(analyseInOriginalHref(sub, { hasOriginal: true, staff: false }), null);
  assert.equal(analyseInOriginalHref({ id: 'x', student_id: '' }, { hasOriginal: true, staff: true }), null);
  assert.equal(analyseInOriginalHref(null, { hasOriginal: true, staff: true }), null);
  // Its writing check was off: the students were not told.
  assert.equal(analyseInOriginalHref({ ...sub, can_compare: false }, { hasOriginal: true, staff: true }), null);
});
