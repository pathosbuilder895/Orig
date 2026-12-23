import React from 'react';
import { BB_API, COMPARE_NOTE, ORIGINAL_TESTING_NOTICE, rowKeyDown } from './components.jsx';
import { Badge, Btn, Page, Stat } from './forms.jsx';
import { AllSubmissionsScreen, CompareLink, ExportByExam, OldMarkNote, compareHref, openManageExam } from './Teacher.jsx';

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK: Results screen (a workspace that holds Original)
//  Sealed submissions and their session facts. No score is shown
//  here, so no correction form is either: Original's analysis
//  belongs in Original, where it carries its testing-phase label.
// ════════════════════════════════════════════════════════════════
const { useState: useResState } = React;

const MOCK_RESULTS = [
  { id:'r1', student:'James Thornton',   candidateId:'00042', exam:'Ethics in the Modern World',           course:'PHIL 301A', words:847,  timeMin:72,  status:'SUBMITTED' },
  { id:'r2', student:'Amelia Osei',      candidateId:'00043', exam:'Ethics in the Modern World',           course:'PHIL 301A', words:612,  timeMin:81,  status:'SUBMITTED' },
  { id:'r3', student:'Oliver Mackenzie', candidateId:'00044', exam:'Foundations of Political Thought',     course:'POLS 204',  words:1034, timeMin:58,  status:'SUBMITTED', graded_at:'2026-01-12T10:00:00Z' },
  { id:'r4', student:'Priya Nair',       candidateId:'00045', exam:'Foundations of Political Thought',     course:'POLS 204',  words:923,  timeMin:55,  status:'SUBMITTED', graded_at:'2026-01-12T11:30:00Z' },
  { id:'r5', student:'Samuel Adeyemi',   candidateId:'00046', exam:'Constitutional Principles',            course:'LAW 101',   words:788,  timeMin:88,  status:'SUBMITTED' },
  { id:'r6', student:'Catherine Wolff',  candidateId:'00047', exam:'Metaphysics and Epistemology',         course:'PHIL 590',  words:1156, timeMin:114, status:'SUBMITTED' },
  { id:'r7', student:'Hiroshi Tanaka',   candidateId:'00048', exam:'History of Economic Thought',          course:'ECON 203',  words:702,  timeMin:71,  status:'SUBMITTED' },
  { id:'r8', student:'Sofia Lindqvist',  candidateId:'00049', exam:'Ethics in the Modern World',           course:'PHIL 301A', words:941,  timeMin:68,  status:'SUBMITTED' },
];

// An exam is submitted, or reviewed once the teacher has graded it (graded_at
// is set), the same rule the Original suite uses for "awaiting review". The
// stored status is not read: exams sealed before 2026-12-22 can hold FLAGGED or
// INCONCLUSIVE, a mark Original no longer makes (see OldMarkNote in Teacher.jsx).
const isReviewed = r => !!r.graded_at;

function StatusPill({ result }) {
  return <Badge tone="ok">{isReviewed(result) ? 'reviewed' : 'submitted'}</Badge>;
}

// The rows each filter shows, and the counts above it, by one rule.
const FILTERS = {
  all:       () => true,
  SUBMITTED: r => !isReviewed(r),
  REVIEWED:  isReviewed,
};

// The Examiner's Correction form asks whether Original's verdict on a sealed exam
// was right. This screen no longer shows that verdict (Original's reading belongs in
// Original, where it carries the testing-phase label), so there is nothing here to
// mark correct or incorrect and the form is not rendered. Corrections are still filed
// from the classic Analysis page. Bring the form back when stored results return
// (docs/adr/012-ui-design-port.md, open item 4); BB_API.fileCorrection and
// BB_API.listCorrections are kept for it.
function CorrectionNote() {
  return <p className="bb-hint">Corrections to Original's reading are not available on this screen for now.</p>;
}

// ─── Expanded row detail ──────────────────────────────────────────────────────
function ExpandedRow({ result, onClose, onNavigate }) {
  return (
    <div className="bb-rdetail">
      <div className="bb-rdetail-grid">
        {/* Left: the session's own facts */}
        <div>
          <span className="bb-label">Session details</span>
          <OldMarkNote sub={result} />
          <div className="bb-facts">
            {[
              { label:'Word count',  value:`${result.words.toLocaleString()} words` },
              { label:'Time spent',  value:`${result.timeMin} minutes` },
              { label:'Student no.', value:`No. ${result.candidateId}` },
            ].map(({ label, value }) => (
              <div key={label}>
                <span className="bb-label">{label}</span>
                <span className="bb-fact">{value}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Right: where corrections are made, and Close */}
        <div>
          <CorrectionNote />
          {/* The writing itself, with marking and feedback, is read in its collection. */}
          {result.exam_id && onNavigate && (
            <div style={{ marginTop: '.8rem' }}>
              <Btn primary onClick={() => openManageExam(result.exam_id, onNavigate)} style={{ width: '100%', justifyContent: 'center' }}>Read and mark in the collection →</Btn>
            </div>
          )}
          <div style={{ marginTop: '.8rem' }}>
            <Btn onClick={onClose} style={{ width: '100%', justifyContent: 'center' }}>Close</Btn>
          </div>
        </div>
      </div>
    </div>
  );
}

// ─── One submission ───────────────────────────────────────────────────────────
// The compare link sits beside the row, not in it: the row is itself a button.
export function ResultRow({ result, open, onToggle, canCompare, onNavigate }) {
  return (
    <div>
      <div className={canCompare ? 'bb-rline' : undefined}>
        <div
          className="bb-rgrid bb-rrow"
          role="button" tabIndex={0}
          aria-expanded={open}
          aria-label={`${result.student}, ${open ? 'hide' : 'show'} session details`}
          onClick={onToggle}
          onKeyDown={rowKeyDown(onToggle)}
        >
          <div>
            <p className="bb-rname">{result.student}</p>
            <span className="bb-rsub">No. {result.candidateId} · {result.course}</span>
          </div>
          <p className="bb-rexam">
            {result.exam.length > 28 ? result.exam.slice(0,26)+'…' : result.exam}
          </p>
          <span className="bb-rnum">{result.words.toLocaleString()}</span>
          <span className="bb-rnum">{result.timeMin}m</span>
          <span><StatusPill result={result} /></span>
        </div>
        {canCompare && <div className="bb-rcompare"><CompareLink sub={result} /></div>}
      </div>
      {open && <ExpandedRow result={result} onClose={onToggle} onNavigate={onNavigate} />}
    </div>
  );
}

// ─── Results Screen ───────────────────────────────────────────────────────────
export function ResultsScreen({ onNavigate }) {
  // A workspace without Original has no scores: show its submissions and
  // their text instead of an empty score dashboard.
  if (BB_API.isAuthed() && !BB_API.hasOriginal()) return <AllSubmissionsScreen />;
  return <ScoredResultsScreen onNavigate={onNavigate} />;
}

function ScoredResultsScreen({ onNavigate }) {
  const [expanded,  setExpanded]  = useResState(null);
  const [statusFilter, setFilter] = useResState('all');
  const [serverResults, setServerResults] = useResState(null);

  const [loadError, setLoadError] = useResState('');
  React.useEffect(() => {
    let live = true;
    BB_API.listSubmissions().then(list => { if (live) setServerResults(list || []); }).catch(err => { if (live) setLoadError(err.message); });
    return () => { live = false; };
  }, []);

  // Live submissions from Original, falling back to the demo set when empty.
  const results = (serverResults && serverResults.length) ? serverResults : (BB_API.isAuthed() ? [] : MOCK_RESULTS);

  const filtered = results.filter(FILTERS[statusFilter] || FILTERS.all);

  // The compare link needs a signed-in teacher, Original and a known student;
  // with no row to offer it on, its column and its note are left out.
  const canCompare = results.some(r => compareHref(r));

  const counts = {
    total:     results.length,
    submitted: results.filter(FILTERS.SUBMITTED).length,
    reviewed:  results.filter(FILTERS.REVIEWED).length,
  };

  const nSubs = `${counts.total} submission${counts.total === 1 ? '' : 's'}`;
  if (loadError) return <Page eyebrow="Your workspace" title="Submissions"><div role="alert" className="bb-error">{loadError}</div></Page>;
  return (
    <Page
      eyebrow="Your workspace"
      title="Submissions"
      meta={serverResults === null && BB_API.isAuthed() ? 'Loading…' : `${nSubs} · ${counts.reviewed} reviewed`}
    >
      <div className="bb-grid cols-2" style={{ marginBottom: '1.5rem' }}>
        <Stat value={counts.submitted} label="Submitted" />
        <Stat value={counts.reviewed} label="Reviewed" />
      </div>

      {BB_API.isAuthed() && <ExportByExam />}

      <div className="bb-filter" role="group" aria-label="Show submissions">
        {[['all','All'],['SUBMITTED','Submitted'],['REVIEWED','Reviewed']].map(([val,label]) => (
          <button key={val} type="button" className="btn-chip" aria-pressed={statusFilter === val} onClick={() => setFilter(val)}>{label}</button>
        ))}
      </div>

      <div className="bb-results">
        <div className={canCompare ? 'bb-rline bb-rhead' : 'bb-rhead'}>
          <div className="bb-rgrid">
            {['Student', 'Collection', 'Words', 'Time', 'Status'].map(h => (
              <span key={h}>{h}</span>
            ))}
          </div>
        </div>

        {filtered.length === 0 && (
          <p role="status" className="bb-empty" style={{ padding: '1rem' }}>
            {serverResults === null && BB_API.isAuthed() ? 'Loading submissions…'
              : results.length ? 'Nothing matches this filter.' : 'No sealed booklets yet. They appear here as students submit them.'}
          </p>
        )}
        {filtered.map(result => (
          <ResultRow
            key={result.id} result={result} canCompare={canCompare} onNavigate={onNavigate}
            open={expanded === result.id}
            onToggle={() => setExpanded(expanded === result.id ? null : result.id)}
          />
        ))}
      </div>
      {canCompare && <p className="bb-hint" style={{ margin: '.9rem 0 0' }}>{COMPARE_NOTE} {ORIGINAL_TESTING_NOTICE}</p>}
    </Page>
  );
}
