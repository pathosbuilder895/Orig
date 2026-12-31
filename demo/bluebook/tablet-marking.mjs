// tablet-marking.mjs: the decisions behind "Mark on a tablet", with no screen
// in them, so they can be tested alone (unit/tablet-marking.test.mjs).

export function plural(n, word) { return `${n} ${word}${n === 1 ? '' : 's'}`; }

// Where each page starts: with its own code's student. A page with no code
// starts undecided, except when no page had a code and the PDF has exactly the
// pages we sent, when the page order is filled in for the teacher to confirm.
export function startingPlaces(found) {
  return Object.fromEntries(found.pages.map(p =>
    [p.page, p.submission_id || (found.by_order ? p.suggested : '') || '']));
}

// {paper id: [pages]} for what will be saved.
export function papersToSave(places, skip) {
  const out = {};
  for (const page of Object.keys(places).map(Number).sort((a, b) => a - b)) {
    const id = places[page];
    if (!id || id === 'out' || skip[id]) continue;
    (out[id] = out[id] || []).push(page);
  }
  return out;
}

// Marks the teacher changed, for papers being saved only.
export function markSaves(papers, marks, saving) {
  return papers
    .filter(p => saving[p.id] && (marks[p.id] || '').trim() !== (p.mark || ''))
    .map(p => ({ id: p.id, mark: (marks[p.id] || '').trim() }));
}

export function summaryLine(found) {
  const total = plural(found.pages.length, 'page');
  if (found.by_order) {
    return `${total}, but we could not read the page codes in this PDF. It has exactly the pages we sent, so we put them in the same order. Please check each student.`;
  }
  const matched = found.pages.filter(p => p.submission_id);
  const people = plural(new Set(matched.map(p => p.submission_id)).size, 'student');
  if (matched.length === found.pages.length) return `${total}, all matched to ${people}.`;
  const need = found.pages.length - matched.length;
  return `${total}: ${matched.length} matched to ${people}, ${need} ${need === 1 ? 'needs' : 'need'} you.`;
}
