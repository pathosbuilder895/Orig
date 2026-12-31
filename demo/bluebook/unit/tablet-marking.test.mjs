import test from 'node:test';
import assert from 'node:assert/strict';
import { markSaves, papersToSave, startingPlaces, summaryLine } from '../tablet-marking.mjs';

const pages = [
  { page: 1, submission_id: 'a' },
  { page: 2, submission_id: null, suggested: 'a' },
  { page: 10, submission_id: 'b' },
];

test('a page with no code waits for the teacher, even with a suggestion', () => {
  const places = startingPlaces({ pages, by_order: false });
  assert.deepEqual(places, { 1: 'a', 2: '', 10: 'b' });
  assert.deepEqual(papersToSave(places, {}), { a: [1], b: [10] });
});

test('page order is filled in only when the whole PDF lost its codes', () => {
  const lost = { by_order: true, pages: [{ page: 1, submission_id: null, suggested: 'a' }] };
  assert.deepEqual(startingPlaces(lost), { 1: 'a' });
  assert.match(summaryLine(lost), /Please check each student/);
});

test('pages left out and papers unticked are not saved', () => {
  assert.deepEqual(papersToSave({ 1: 'a', 2: 'out', 10: 'b', 9: 'b' }, { a: true }), { b: [9, 10] });
});

test('only changed marks of saved papers are sent', () => {
  const papers = [{ id: 'a', mark: 'B' }, { id: 'b', mark: null }, { id: 'c', mark: 'A' }, { id: 'd' }];
  const saving = { a: [1], b: [2], c: [3] };
  assert.deepEqual(markSaves(papers, { a: 'B', b: ' 18/20 ', c: '', d: 'F' }, saving),
    [{ id: 'b', mark: '18/20' }, { id: 'c', mark: '' }]);
});

test('the summary counts students, not only pages', () => {
  assert.equal(summaryLine({ pages }), '3 pages: 2 matched to 2 students, 1 needs you.');
  assert.equal(summaryLine({ pages: pages.slice(0, 1) }), '1 page, all matched to 1 student.');
});
