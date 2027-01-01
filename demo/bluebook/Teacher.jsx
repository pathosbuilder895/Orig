import React from 'react';
import { createPortal, flushSync } from 'react-dom';
import { BB_API, ORIGINAL_TESTING_NOTICE } from './components.jsx';
import {
  Badge, Btn, ErrorText, Field, LinkBtn, Notice, Page, Panel, Section, Select, Stat, Table, TextArea,
  absoluteLink, copyText, csvCell, downloadText, fromLocalInput, questionsOf, toLocalInput, when,
} from './forms.jsx';
import { ProctorScreen } from './ProctorTiles.jsx';
import { MAX_QUESTIONS, sizeOf } from './collection-options.jsx';
import { noteView, takeResumed } from './resume-location.jsx';
import { buildPreview, detectColumns, readClassList, recordsFromText } from './class-list.jsx';

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK — Teacher screens (inside TeacherFrame)
//  Collections · Manage collection (grading, release, export) · Courses ·
//  Roster & invitations · Students · Submissions · Proctor (live)
// ════════════════════════════════════════════════════════════════
const { useState, useEffect, useLayoutEffect, useRef } = React;

const WARNING_LABEL = {
  focus_lost: 'Left the window',
  tab_hidden: 'Hid the tab',
  fullscreen_exit: 'Left full-screen',
  print_or_save: 'Tried to print or save',
  paste_blocked: 'Tried to paste',
  other: 'Other',
};

// The session notes on one line: "Left the window × 2 · Tried to paste × 1".
function notesSummary(warnings) {
  const counts = {};
  (warnings || []).forEach(w => { const t = (w && w.type) || 'other'; counts[t] = (counts[t] || 0) + 1; });
  const parts = Object.entries(counts).map(([t, n]) => `${WARNING_LABEL[t] || t} × ${n}`);
  return parts.length ? parts.join(' · ') : 'none';
}

// "13 Oct 2026, 09:30 · 412 words · 47 min · after the deadline"
function submittedLine(sub) {
  return [
    sub.created_at ? when(sub.created_at) : null,
    sub.words != null ? `${sub.words} words` : null,
    sub.timeMin != null ? `${sub.timeMin} min` : null,
    sub.late ? 'after the deadline' : null,
  ].filter(Boolean).join(' · ');
}

// One sealed submission as plain text, for the reader's "Download as text".
// Only what the stored record holds and the reader shows: never a score.
export function submissionAsText(sub) {
  const s = sub || {};
  const lines = [s.exam || 'Collection', '', `Student: ${s.student || 'Student'}`];
  if (s.course) lines.push(`Course: ${s.course}`);
  const submitted = submittedLine(s);
  if (submitted) lines.push(`Submitted: ${submitted}`);
  lines.push(`Session notes: ${notesSummary(s.warnings)}`);
  if (s.mark) lines.push(`Mark: ${s.mark}`);
  if (s.feedback) lines.push(`Feedback: ${s.feedback}`);
  const answers = Array.isArray(s.answers) && s.answers.length ? s.answers : null;
  const questions = s.questions || [];
  if (answers) {
    answers.forEach((a, i) => {
      lines.push('', `Question ${i + 1}${questions[i] ? `: ${questions[i]}` : ''}`, a || '(No answer.)');
    });
  } else {
    lines.push('', s.text || 'The text of this submission is not available.');
  }
  return lines.join('\n') + '\n';
}

const fileSlug = v => String(v || '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);

export function submissionFilename(sub) {
  const s = sub || {};
  const parts = [fileSlug(s.exam), fileSlug(s.student) || (fileSlug(s.exam) ? 'submission' : '')].filter(Boolean);
  return (parts.join('-') || 'submission') + '.txt';
}

// The printed copy of the open submission. It lives outside the app root
// (a portal on <body>), so print CSS can show it alone: no navigation, no
// form fields, no dark page. It is on the page only while printing (see
// usePrinting), so the screen never holds a second copy of the text.
function PrintSheet({ sub }) {
  const [host] = useState(() => {
    const d = document.createElement('div');
    d.className = 'bb-print-root';
    return d;
  });
  // Layout effect: in place before the browser lays out the printed page.
  useLayoutEffect(() => {
    document.body.appendChild(host);
    document.body.classList.add('bb-has-print-sheet');
    return () => { host.remove(); document.body.classList.remove('bb-has-print-sheet'); };
  }, []);
  const answers = Array.isArray(sub.answers) && sub.answers.length ? sub.answers : null;
  const questions = sub.questions || [];
  return createPortal(
    <article className="bb-print-sheet">
      <p className="bb-print-kicker">Collections · sealed submission</p>
      <h1>{sub.exam || 'Collection'}</h1>
      <dl>
        <dt>Student</dt><dd>{sub.student || 'Student'}</dd>
        {sub.course && <><dt>Course</dt><dd>{sub.course}</dd></>}
        <dt>Submitted</dt><dd>{submittedLine(sub) || 'Not recorded'}</dd>
        <dt>Session notes</dt><dd>{notesSummary(sub.warnings)}</dd>
        {sub.mark && <><dt>Mark</dt><dd>{sub.mark}</dd></>}
        {sub.feedback && <><dt>Feedback</dt><dd className="bb-print-text">{sub.feedback}</dd></>}
      </dl>
      {answers ? answers.map((a, i) => (
        <section key={i}>
          <h2>Question {i + 1}</h2>
          {questions[i] && <p className="bb-print-q">{questions[i]}</p>}
          <div className="bb-print-text">{a || 'No answer.'}</div>
        </section>
      )) : <div className="bb-print-text">{sub.text || 'The text of this submission is not available.'}</div>}
      <p className="bb-print-foot">Session notes are context, not evidence.</p>
    </article>,
    host,
  );
}

export function examState(e) {
  const status = String(e.status || 'DRAFT').toUpperCase();
  if (status === 'DRAFT') return 'draft';
  if (status === 'CLOSED' || status === 'ARCHIVED') return 'closed';
  const now = Date.now();
  if (e.opens_at && now < Date.parse(e.opens_at)) return 'upcoming';
  if (e.closes_at && now >= Date.parse(e.closes_at)) return 'closed';
  return 'open';
}

export function openManageExam(examId, onNavigate) {
  window.BB_MANAGE_EXAM = examId;
  onNavigate('manage-exam');
}

export function openRoster(course, onNavigate) {
  window.BB_ROSTER_COURSE = course;
  onNavigate('roster');
}

// Professor-approved writing baselines (plan Phase 7). Only a workspace that
// holds Original sees these controls; a sealed exam enters a student's
// baseline only when a professor adds it here or in bulk.
const BASELINE_MESSAGE = {
  added: name => `Added to ${name}'s baseline.`,
  already_in_baseline: () => 'Already in the baseline.',
  removed: name => `Removed from ${name}'s baseline.`,
  not_in_baseline: () => 'It was not in the baseline.',
};

// An unknown future status must not throw inside a handler.
const baselineMessage = (status, name) => (BASELINE_MESSAGE[status] ? BASELINE_MESSAGE[status](name) : 'Done.');

export function baselineSummary(r) {
  const parts = [
    `${r.added} added`,
    `${r.already_in_baseline} already in baseline`,
    `${r.held} not added (differ strongly from earlier samples)`,
  ];
  if (r.needs_review) parts.push(`${r.needs_review} set aside for your review (late or with lockdown warnings)`);
  if (r.near_copy) parts.push(`${r.near_copy} almost the same as a paper on file`);
  if (r.nothing_written) parts.push(`${r.nothing_written} with nothing written`);
  if (r.errors) parts.push(`${r.errors} could not be added`);
  const rows = r.results || [];
  const held = rows.filter(x => x.status === 'held').map(x => x.student).filter(Boolean);
  const setAside = rows.filter(x => x.status === 'needs_review')
    .map(x => `${x.student || 'Candidate'} (${x.detail})`);
  let text = parts.join(' · ') + '.';
  if (held.length) text += ` Not added: ${held.join(', ')}.`;
  if (setAside.length) text += ` Set aside: ${setAside.join(', ')}.`;
  // "Not added" is Original's comparison with earlier samples, so it carries
  // the testing-phase label wherever a teacher sees it (NORTH_STAR rule 10).
  if (r.held) text += ` ${ORIGINAL_TESTING_NOTICE}`;
  return text;
}

// The sealed exam opened in Original's Writing State against the student's
// baseline (the teacher still presses Analyse there). Only for staff in a
// workspace with Original, only for a submission tied to a student, and only
// when the server says this exam may be compared (can_compare: its writing
// consistency switch was on, so its students were told).
export function analyseInOriginalHref(sub, { hasOriginal, staff }) {
  if (!hasOriginal || !staff || !sub || !sub.id || !sub.student_id || !sub.can_compare) return null;
  return `/original/writing-state.html?student=${encodeURIComponent(sub.student_id)}&submission=${encodeURIComponent(sub.id)}`;
}

function viewerIsStaff() {
  return !BB_API.isStudentLaunch() && !BB_API.isStudentAccount() && BB_API.identity().role !== 'student';
}

export function compareHref(sub) {
  return analyseInOriginalHref(sub, { hasOriginal: BB_API.hasOriginal(), staff: viewerIsStaff() });
}

export function CompareLink({ sub }) {
  const href = compareHref(sub);
  return href ? <a className="bb-link" href={href} aria-label={`Compare with past writing: ${sub.student || 'this student'}`}>Compare with past writing</a> : null;
}

// Until 2026-12-22 the seal stored a mark from an Original number (a FLAGGED
// or INCONCLUSIVE status, or the number itself). The stored row is left as it
// is; no screen shows the mark.
export function hadOldMark(sub) {
  if (!sub) return false;
  return ['FLAGGED', 'INCONCLUSIVE'].includes(String(sub.status || '').toUpperCase()) || sub.aiScore != null;
}

export function OldMarkNote({ sub }) {
  if (!hadOldMark(sub)) return null;
  return (
    <p className="bb-hint" style={{ margin: '.8rem 0' }}>
      An older version of Original may have marked this exam. We no longer use that mark.{compareHref(sub) ? ' Choose Compare with past writing for a new reading.' : ''}
    </p>
  );
}

function BaselineControl({ sub }) {
  const [inBaseline, setInBaseline] = useState(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  // After a held result the Add button stays hidden until the reader is
  // reopened: approval cannot override the check, and every retry would
  // only advance the drift counter.
  const [held, setHeld] = useState(false);
  const name = sub.student || 'the student';

  // `isLive` lets the effect drop a late answer after unmount; Try again
  // always applies its own result.
  function loadStatus(isLive = () => true) {
    setLoadFailed(false); setError('');
    return BB_API.examBaselineStatus(sub.exam_id).then(d => {
      if (!isLive()) return;
      const row = (d.submissions || []).find(r => r.submission_id === sub.id);
      setInBaseline(row ? !!row.in_baseline : false);
    }).catch(err => {
      if (!isLive()) return;
      setLoadFailed(true);
      setError(err.message || 'Could not load the baseline status.');
    });
  }

  useEffect(() => {
    let live = true;
    setHeld(false); setMessage('');
    if (!sub.exam_id) return undefined;
    loadStatus(() => live);
    return () => { live = false; };
  }, [sub.id, sub.exam_id]);

  async function add() {
    setBusy(true); setError(''); setMessage('');
    try {
      const r = await BB_API.addToBaseline(sub.id);
      if (r.status === 'held') { setHeld(true); setMessage(`${r.detail} ${ORIGINAL_TESTING_NOTICE}`); }
      else if (r.status === 'near_copy') setMessage(r.detail);
      else {
        if (r.status === 'added' || r.status === 'already_in_baseline') setInBaseline(true);
        setMessage(baselineMessage(r.status, name));
      }
    } catch (err) { setError(err.message || 'Could not add to the baseline.'); }
    setBusy(false);
  }

  async function remove() {
    if (!confirm(`Remove this booklet from ${name}'s baseline? Their profile is recomputed from the remaining samples.`)) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const r = await BB_API.removeFromBaseline(sub.id);
      if (r.status === 'removed' || r.status === 'not_in_baseline') setInBaseline(false);
      setMessage(baselineMessage(r.status, name));
    } catch (err) { setError(err.message || 'Could not remove from the baseline.'); }
    setBusy(false);
  }

  if (!sub.exam_id) return null;
  return (
    <div className="bb-baseline" style={{ margin: '1rem 0' }}>
      <p style={{ margin: '0 0 .4rem' }}>
        <strong>Writing baseline:</strong>{' '}
        {loadFailed ? 'unavailable' : inBaseline === null ? 'checking…' : inBaseline ? 'In baseline' : 'Not in baseline'}
      </p>
      <p className="bb-hint" style={{ margin: '0 0 .6rem' }}>
        The baseline is {name}'s own reference writing. Sealed booklets join it only when you add them.
      </p>
      {loadFailed && <Btn onClick={() => loadStatus()}>Try again</Btn>}
      {inBaseline === true && <Btn onClick={remove} disabled={busy}>Remove from baseline</Btn>}
      {inBaseline === false && !held && <Btn onClick={add} disabled={busy}>Add to baseline</Btn>}
      <Notice>{message}</Notice>
      <ErrorText>{error}</ErrorText>
    </div>
  );
}

// ─── Reading one submission (with grading) ───────────────────────────────────
// Whether the page is being printed. The browser's own Print fires
// beforeprint, and the change is flushed at once so the sheet is in place
// before the page is laid out for printing; print() asks the same way.
function usePrinting() {
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, []);
  const print = () => {
    flushSync(() => setPrinting(true));
    try { window.print(); } finally { setPrinting(false); }
  };
  return [printing, print];
}

// The student's sealed writing, question by question when it was asked that way.
// `tried` marks the sentence the student chose for the goal they were given.
function SealedText({ sub, tried }) {
  const shown = (text, part) => (tried && tried.part === part
    ? <>{text.slice(0, tried.start)}<mark>{text.slice(tried.start, tried.end)}</mark>{text.slice(tried.end)}</> : text);
  const answers = (sub.answers && sub.answers.length) ? sub.answers : null;
  const questions = sub.questions || [];
  return (
    <div className="bb-paper" role="region" aria-label="The paper" tabIndex={0}>
      {answers ? answers.map((a, i) => (
        <div key={i} className="bb-answer">
          <h3>Question {i + 1}{questions[i] ? ` — ${questions[i].slice(0, 120)}${questions[i].length > 120 ? '…' : ''}` : ''}</h3>
          <div>{a ? shown(a, i) : <em>No answer.</em>}</div>
        </div>
      )) : (sub.text ? shown(sub.text, 0) : 'The text of this submission was not stored (it was sealed before text storage existed).')}
    </div>
  );
}

// An earlier paper opened on the spot: the mark and feedback being written
// for the new paper stay as they are.
function ReadEarlier({ id, title }) {
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState(null);
  const [error, setError] = useState('');
  function toggle() {
    setOpen(!open); setError('');
    if (!open && !sub) {
      BB_API.getSubmission(id).then(setSub).catch(err => setError(err.message || 'Could not load that paper.'));
    }
  }
  return (
    <>
      <LinkBtn onClick={toggle} aria-expanded={open} aria-label={`${open ? 'Hide' : 'Read'} that paper: ${title}`}>{open ? 'Hide that paper' : 'Read that paper'}</LinkBtn>
      {open && <div className="bb-earlier">
        <ErrorText>{error}</ErrorText>
        {sub ? <SealedText sub={sub} /> : !error && <p role="status" className="bb-meta">Loading that paper…</p>}
      </div>}
    </>
  );
}

// Only what the record shows: a release does not prove the student read it.
const SEEN = {
  in_time: 'Released to the student before they started this paper.',
  before_hand_in: 'Released to the student before they handed in this paper.',
  after: 'Released to the student after they started this paper.',
  saved_since: 'You or a colleague last saved this comment after they started this paper.',
  hidden: 'Not released to the student at the moment.',
};

function LastComment({ last }) {
  const title = last.exam || 'Collection';
  return (
    <aside className="bb-last" aria-labelledby={`last-${last.id}`}>
      <h3 id={`last-${last.id}`} className="bb-label">{last.yours ? 'Your last comment to this student' : 'Last comment to this student'}</h3>
      <blockquote>{last.feedback}</blockquote>
      <p className="bb-meta">On “{title}”, {when(last.created_at)}{last.mark ? `, marked ${last.mark}` : ''}. {SEEN[last.seen]}</p>
      <ReadEarlier id={last.id} title={title} />
    </aside>
  );
}

// "Next time": what this student was asked to try in this paper, where they
// say they tried it, and the teacher's own answer. Never a score.
const GOAL_ANSWERS = [['yes', 'Yes, it’s there'], ['partly', 'Partly'], ['not_yet', 'Not yet']];

function GoalCheck({ sub, goal, onAnswer, onAgain }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function choose(value) {
    setBusy(true); setError('');
    try { onAnswer((await BB_API.answerGoal(sub.id, goal.answer === value ? '' : value)).goal); }
    catch (err) { setError(err.message || 'Could not save your answer.'); }
    setBusy(false);
  }
  return (
    <aside className="bb-last" aria-labelledby={`goal-${sub.id}`}>
      <h3 id={`goal-${sub.id}`} className="bb-label">What you asked for last time</h3>
      <blockquote>{goal.text}</blockquote>
      <p className="bb-meta">From “{goal.exam || 'Collection'}”, {when(goal.created_at)}. {goal.tried
        ? 'The marked sentence is the one the student chose.' : 'The student has not marked a sentence. That is optional.'}</p>
      <div className="bb-goal-answer" role="group" aria-label="Did the student do it in this paper?">
        {GOAL_ANSWERS.map(([value, label]) => (
          <Btn key={value} aria-pressed={goal.answer === value} disabled={busy} onClick={() => choose(value)}>{label}</Btn>
        ))}
      </div>
      <ErrorText>{error}</ErrorText>
      <p role="status" className="bb-meta">{goal.answer ? 'Saved. The student sees this when you release results.' : ''}</p>
      {(goal.answer === 'partly' || goal.answer === 'not_yet') && <LinkBtn onClick={onAgain}>Ask for the same thing next time</LinkBtn>}
    </aside>
  );
}

function EarlierPapers({ papers, besideComment }) {
  if (!papers.length) return null;
  return (
    <div className="bb-year">
      <h3>{besideComment ? 'Other earlier papers, same school year' : 'Earlier papers, same school year'}</h3>
      <ul>
        {papers.map(p => (
          <li key={p.id}>
            <p><strong>{p.exam || 'Collection'}</strong> <span className="bb-meta">{when(p.created_at)}{p.mark ? ` · marked ${p.mark}` : ''}</span></p>
            <p className={p.feedback ? 'said' : 'bb-meta'}>{p.feedback || 'No written feedback.'}</p>
            <ReadEarlier id={p.id} title={p.exam || 'Collection'} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SubmissionReader({ submissionId, onClose, onSaved }) {
  const [printing, print] = usePrinting();
  const [sub, setSub] = useState(null);
  const [earlier, setEarlier] = useState({});
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState(null);   // null: no failure
  const [attempt, setAttempt] = useState(0);
  const [mark, setMark] = useState('');
  const [feedback, setFeedback] = useState('');
  const [nextGoal, setNextGoal] = useState('');
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);

  useEffect(() => {
    let live = true;
    setSub(null); setError(''); setLoadError(null); setSaved('');
    // Together, so the page does not move once the teacher has begun reading.
    // Marking never depends on the earlier work: after four seconds it opens without.
    const failed = { failed: true };
    Promise.all([
      BB_API.getSubmission(submissionId),
      Promise.race([
        BB_API.getEarlierWork(submissionId).catch(() => failed),
        new Promise(done => setTimeout(() => done(failed), 4000)),
      ]),
    ]).then(([s, e]) => {
      if (!live) return;
      setEarlier(e); setSub(s); setMark(s.mark || ''); setFeedback(s.feedback || '');
      setNextGoal((s.next_goal && s.next_goal.text) || '');
      setTimeout(() => headingRef.current && headingRef.current.focus(), 0);
    }).catch(err => { if (live) setLoadError((err && err.message) || ''); });
    return () => { live = false; };
  }, [submissionId, attempt]);

  async function save(e) {
    e.preventDefault();
    setBusy(true); setError(''); setSaved('');
    try {
      const s = await BB_API.saveFeedback(submissionId, { mark, feedback, nextGoal });
      setSub(prev => ({ ...prev, ...s }));
      setSaved('Saved. Students see it once you release results for this collection.');
      onSaved && onSaved();
    } catch (err) { setError(err.message || 'Could not save.'); }
    setBusy(false);
  }

  const last = earlier.last_comment;
  const goal = earlier.goal;

  return (
    <Panel className="bb-reader">
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 ref={headingRef} tabIndex={-1}>{sub ? (sub.student || 'Candidate') : 'Submission'}</h2>
          {sub && <p className="bb-meta">{submittedLine(sub)}</p>}
        </div>
        <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'baseline' }}>
          <CompareLink sub={sub} />
          {sub && <LinkBtn onClick={print}>Print</LinkBtn>}
          {sub && <LinkBtn onClick={() => downloadText(submissionFilename(sub), submissionAsText(sub), 'text/plain')}>Download as text</LinkBtn>}
          <LinkBtn muted onClick={onClose}>Close</LinkBtn>
        </div>
      </div>
      {!sub && loadError === null && <p role="status" className="bb-meta">Loading the submission…</p>}
      {!sub && loadError !== null && (
        <div>
          <ErrorText>{`We could not load this submission. ${loadError}`.trim()}</ErrorText>
          <Btn onClick={() => setAttempt(n => n + 1)}>Try again</Btn>
        </div>
      )}
      <ErrorText>{error}</ErrorText>
      {sub && (
        <>
          {printing && <PrintSheet sub={sub} />}
          <OldMarkNote sub={sub} />
          <p style={{ margin: '1rem 0 .3rem' }}>
            <strong>Session notes ({(sub.warnings || []).length}):</strong>{' '}
            {(sub.warnings || []).length === 0 ? 'none.' : notesSummary(sub.warnings)}
          </p>
          <p className="bb-hint" style={{ marginBottom: '1rem' }}>Notes are context, not evidence. A student may leave full screen by accident.</p>
          <div className={last || goal ? 'bb-with-last' : undefined}>
            {(last || goal) && <div className="bb-beside">
              {goal && <GoalCheck sub={sub} goal={goal} onAnswer={g => setEarlier({ ...earlier, goal: g })}
                onAgain={() => { setNextGoal(goal.text); const box = document.getElementById(`goal-next-${submissionId}`); if (box) box.focus(); }} />}
              {last && <LastComment last={last} />}
            </div>}
            <SealedText sub={sub} tried={goal && goal.tried} />
            <div className="bb-marking">
              {BB_API.hasOriginal() && <BaselineControl sub={sub} />}
              <form onSubmit={save}>
                <div className="bb-grid cols-3">
                  <Field id={`mark-${submissionId}`} label="Mark (optional)" value={mark} onChange={setMark}
                    required={false} maxLength={20} placeholder="e.g. 18/20 or B+" />
                </div>
                <TextArea id={`feedback-${submissionId}`} label="Feedback for the student (optional)" value={feedback}
                  onChange={setFeedback} rows={4} maxLength={5000} />
                {sub.student_id && <TextArea id={`goal-next-${submissionId}`} label="One thing for next time (optional)" value={nextGoal}
                  onChange={setNextGoal} rows={2} maxLength={200} placeholder="e.g. Put a line from the text after each claim."
                  hint="The student sees this before their next collection in this class, once you release results." />}
                <Notice>{saved}</Notice>
                <Btn primary type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save mark and feedback'}</Btn>
              </form>
            </div>
          </div>
          {earlier.failed && <p className="bb-hint">This student’s earlier comments could not be loaded.</p>}
          <EarlierPapers papers={earlier.papers || []} besideComment={!!last} />
        </>
      )}
    </Panel>
  );
}

// ─── Submissions table (shared) ──────────────────────────────────────────────
export function SubmissionsTable({ subs, showExam = false, empty = 'No sealed booklets yet. They appear here as students submit them.', onChanged }) {
  const [open, setOpen] = useState('');
  const columns = [
    { key: 'student', label: 'Student', lead: true, render: s => <>{s.student}{s.late ? <> <Badge tone="bad">late</Badge></> : null}</> },
    showExam && { key: 'exam', label: 'Collection' },
    { key: 'created_at', label: 'Submitted', className: 'bb-date', render: s => when(s.created_at) },
    { key: 'words', label: 'Words', num: true },
    { key: 'warnings', label: 'Notes', num: true, render: s => (s.warnings || []).length },
    { key: 'mark', label: 'Mark', render: s => s.mark || '—' },
    { key: 'read', label: 'Read', actions: true, render: s => (
      <LinkBtn onClick={() => setOpen(open === s.id ? '' : s.id)} aria-expanded={open === s.id}>
        {open === s.id ? 'Hide' : 'Read & mark'}
      </LinkBtn>
    ) },
  ].filter(Boolean);
  // null: the list has not arrived yet, which is not the same as empty.
  if (subs === null) return <p role="status" className="bb-empty">Loading submissions…</p>;
  return (
    <>
      <Table columns={columns} rows={subs} rowKey={s => s.id} empty={empty} caption="Submissions" />
      {open && <div style={{ marginTop: '1rem' }}><SubmissionReader submissionId={open} onClose={() => setOpen('')} onSaved={onChanged} /></div>}
    </>
  );
}

// Export one examination's sealed submissions as a CSV, from the Submissions
// screen: the alpha runbook exports Exam A and Exam B separately from here.
// The same export is on each examination's own page. Only examinations with
// something submitted are offered; the oldest is chosen first.
export function ExportByExam() {
  const [exams, setExams] = useState(null);
  const [examId, setExamId] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    BB_API._json('GET', '/bluebook/exams').then(d => {
      if (!live) return;
      const list = (d.exams || []).filter(e => (Number(e.submissions) || 0) > 0);
      setExams(list);
      if (list.length) setExamId(list[list.length - 1].id);
    }).catch(() => { if (live) setExams([]); });
    return () => { live = false; };
  }, []);
  async function run() {
    const exam = (exams || []).find(e => e.id === examId);
    if (!exam) return;
    setBusy(true); setError('');
    try { await BB_API.downloadExport(exam.id, exam.title); }
    catch (err) { setError(err.message || 'The export did not go through. Please try again.'); }
    setBusy(false);
  }
  if (!exams || !exams.length) return null;
  return (
    <Panel className="bb-export" style={{ marginBottom: '1.5rem' }}>
      <div style={{ display: 'flex', gap: '1rem', alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <div style={{ flex: '1 1 16rem', minWidth: 0 }}>
          <Select id="exportExam" label="Export one collection's submissions (CSV)" value={examId} onChange={setExamId}>
            {exams.map(e => <option key={e.id} value={e.id}>{e.title} ({e.submissions} submitted)</option>)}
          </Select>
        </div>
        <Btn primary onClick={run} disabled={busy || !examId} style={{ marginBottom: '1rem' }}>{busy ? 'Exporting…' : 'Export CSV'}</Btn>
      </div>
      <ErrorText>{error}</ErrorText>
    </Panel>
  );
}

export function AllSubmissionsScreen() {
  const [subs, setSubs] = useState(null);
  const [error, setError] = useState('');
  const load = () => {
    setError('');
    return BB_API.listSubmissions().then(setSubs).catch(err => setError(err.message || 'Could not load submissions.'));
  };
  useEffect(() => { load(); }, []);
  return (
    <Page eyebrow="Your workspace" title="Submissions" meta={error ? 'Submissions unavailable' : subs === null ? 'Loading…' : `${subs.length} sealed`}>
      <ErrorText>{error}</ErrorText>
      {!error && <ExportByExam />}
      {error ? <Btn onClick={load}>Try again</Btn> : subs === null ? <p role="status">Loading submissions…</p> : <SubmissionsTable subs={subs} showExam onChanged={load} />}
    </Page>
  );
}

// What a collection's card says, and what the filters read: its size
// (Small / Great), timed or untimed, locked (paste blocked) or open, in class
// or take-home, and its state. Old rows read as timed, open, in class.
export function collectionFacts(e) {
  const c = (e && e.conditions) || {};
  return {
    size: sizeOf(e),
    timed: c.timed !== false,
    locked: !!c.blockCopy,
    setting: c.setting === 'take_home' ? 'take_home' : 'in_class',
    state: examState(e || {}),
  };
}

// "In class" / "Take-home", plus "Small" / "Great" when it has a size.
export function collectionType(e) {
  const f = collectionFacts(e);
  const where = f.setting === 'take_home' ? 'Take-home' : 'In class';
  const size = f.size === 'small' ? 'Small' : f.size === 'great' ? 'Great' : '';
  return size ? `${where} · ${size}` : where;
}

// The order cards are shown in: open first, then upcoming, drafts and
// closed ones; the server's order (newest first) inside each.
const STATE_ORDER = { open: 0, upcoming: 1, draft: 2, closed: 3 };
export function orderCollections(exams) {
  return (exams || []).map((e, i) => ({ e, i }))
    .sort((a, b) => ((STATE_ORDER[examState(a.e)] ?? 4) - (STATE_ORDER[examState(b.e)] ?? 4)) || (a.i - b.i))
    .map(x => x.e);
}

// The Collections list's filters. '' means any.
export const NO_FILTERS = Object.freeze({ q: '', status: '', size: '', timing: '', paste: '', setting: '' });
export function filterCollections(exams, filters = NO_FILTERS) {
  const f0 = { ...NO_FILTERS, ...(filters || {}) };
  const needle = String(f0.q || '').trim().toLowerCase();
  return (exams || []).filter(e => {
    const f = collectionFacts(e);
    if (needle && !`${e.title || ''} ${e.course || ''}`.toLowerCase().includes(needle)) return false;
    if (f0.status && f.state !== f0.status) return false;
    if (f0.size && f.size !== f0.size) return false;
    if (f0.timing && (f0.timing === 'timed') !== f.timed) return false;
    if (f0.paste && (f0.paste === 'locked') !== f.locked) return false;
    if (f0.setting && f.setting !== f0.setting) return false;
    return true;
  });
}

// One collection as a card. The title opens it; nothing else on the card does.
function CollectionCard({ exam: e, onOpen }) {
  const f = collectionFacts(e);
  const headId = `coll-${e.id}`;
  const n = Number(e.submissions) || 0;
  return (
    <article className="bb-card bb-coll" aria-labelledby={headId}>
      <div className="bb-coll-head">
        <h3 id={headId} className="bb-coll-title">
          <LinkBtn onClick={onOpen}>{e.title}</LinkBtn>
        </h3>
        <Badge>{f.state}</Badge>
      </div>
      <p className="bb-meta bb-coll-course">{e.course || 'No course'}</p>
      <ul className="bb-coll-tags" aria-label="Options">
        {f.size && <li>{f.size === 'small' ? 'Small' : 'Great'}</li>}
        <li>{f.timed ? `Timed · ${e.duration} min` : 'Untimed'}</li>
        <li>{f.locked ? 'Locked · no paste' : 'Open · paste allowed'}</li>
        <li>{f.setting === 'take_home' ? 'Take-home' : 'In class'}</li>
      </ul>
      <dl className="bb-coll-dates">
        <div><dt>Opens</dt><dd>{e.opens_at ? when(e.opens_at) : (f.state === 'draft' ? 'When published' : 'Now')}</dd></div>
        <div><dt>Closes</dt><dd>{e.closes_at ? when(e.closes_at) : 'No closing time'}</dd></div>
      </dl>
      <p className="bb-coll-foot">{n} submitted{e.results_released_at ? ' · results released' : ''}</p>
    </article>
  );
}

// ─── Collections list (the one list of every assignment) ──────────────────────
export function ExamsListScreen({ onNavigate }) {
  const [exams, setExams] = useState(null);
  const [error, setError] = useState('');
  const [filters, setFilters] = useState(NO_FILTERS);
  useEffect(() => {
    BB_API._json('GET', '/bluebook/exams').then(d => setExams(d.exams || []))
      .catch(err => { setError(err.message || 'Could not load your collections.'); });
  }, []);
  const set = key => value => setFilters(f => ({ ...f, [key]: value }));
  const shown = filterCollections(orderCollections(exams), filters);
  const filtering = Object.keys(NO_FILTERS).some(k => filters[k]);
  const total = (exams || []).length;
  return (
    <Page eyebrow="Your workspace" title="Collections"
      meta={error ? 'Collections unavailable' : exams === null ? 'Loading…'
        : filtering ? `${shown.length} of ${total} collection${total === 1 ? '' : 's'}` : `${total} collection${total === 1 ? '' : 's'}`}
      actions={<Btn primary onClick={() => onNavigate('new-exam')}>+ New collection</Btn>}>
      <ErrorText>{error}</ErrorText>
      {/* A failed load is an error, never "no collections" (alpha bug 2026-10-20). */}
      {error ? null : exams === null ? <p role="status">Loading collections…</p> : (
        <>
          {total > 0 && (
            <div className="bb-coll-filters" role="search" aria-label="Find a collection">
              <div className="bb-coll-search">
                <Field id="collSearch" label="Search by title or course" type="search" value={filters.q} onChange={set('q')} required={false} />
              </div>
              <Select id="collStatus" label="Status" value={filters.status} onChange={set('status')}>
                <option value="">Any</option>
                <option value="open">Open</option>
                <option value="upcoming">Upcoming</option>
                <option value="draft">Draft</option>
                <option value="closed">Closed</option>
              </Select>
              <Select id="collSize" label="Size" value={filters.size} onChange={set('size')}>
                <option value="">Any</option>
                <option value="small">Small (1,000 words or fewer)</option>
                <option value="great">Great (over 1,000 words)</option>
              </Select>
              <Select id="collTiming" label="Timing" value={filters.timing} onChange={set('timing')}>
                <option value="">Any</option>
                <option value="timed">Timed</option>
                <option value="untimed">Untimed</option>
              </Select>
              <Select id="collPaste" label="Paste" value={filters.paste} onChange={set('paste')}>
                <option value="">Any</option>
                <option value="locked">Locked (no paste)</option>
                <option value="open">Open (paste allowed)</option>
              </Select>
              <Select id="collSetting" label="Where" value={filters.setting} onChange={set('setting')}>
                <option value="">Any</option>
                <option value="in_class">In class</option>
                <option value="take_home">Take-home</option>
              </Select>
              {filtering && <LinkBtn onClick={() => setFilters(NO_FILTERS)}>Clear filters</LinkBtn>}
            </div>
          )}
          {total === 0
            ? <p className="bb-empty">No collections yet. Choose + New collection to set the first one.</p>
            : shown.length === 0
              ? <p role="status" className="bb-empty">No collections match these filters. <LinkBtn onClick={() => setFilters(NO_FILTERS)}>Clear filters</LinkBtn></p>
              : (
                <div className="bb-coll-grid">
                  {shown.map(e => <CollectionCard key={e.id} exam={e} onOpen={() => openManageExam(e.id, onNavigate)} />)}
                </div>
              )}
        </>
      )}
    </Page>
  );
}

// ─── Manage one exam ─────────────────────────────────────────────────────────
// ─── Phone parking for one collection (2026-10) ──────────────────────────────
// Who has parked a phone, who is still waiting, and a way to let a student
// without a phone begin. Letting someone begin is recorded (who and when) and
// says nothing about the student.
const PHONE_STATE_LABEL = {
  waiting: 'Waiting', parked: 'Parked', resumed: 'Parked', foreground_lost: 'Page hidden',
  dropped: 'Not heard from', overridden: 'Begin allowed without phone',
};

export function PhoneParkPanel({ examId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  async function load() {
    try { setData(await BB_API.examPhoneParks(examId)); setError(''); }
    catch (err) { setError(err.message || 'Could not load phones.'); }
  }
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [examId]);
  async function allow(s) {
    const note = prompt(`Let ${s.name || 'this student'} begin without a parked phone? You can add a short note (optional).`, '');
    if (note === null) return;
    setBusy(s.student_id);
    try { await BB_API.overridePhonePark(examId, s.student_id, note); await load(); }
    catch (err) { setError(err.message || 'Could not save.'); }
    setBusy('');
  }
  if (!data || !data.required) return error ? <ErrorText>{error}</ErrorText> : null;
  const rows = data.students || [];
  return (
    <Panel style={{ marginBottom: '1.5rem' }}>
      <h2 style={{ marginBottom: '.2rem' }}>Phone parking</h2>
      <p className="bb-meta">
        Each student scans their own code on the collection’s first page and parks their phone before beginning.
        This shows whether each phone page is open. It is a prompt to look up, never proof of anything.
      </p>
      <ErrorText>{error}</ErrorText>
      <Table
        rows={rows}
        rowKey={r => r.student_id}
        empty="No students on this collection’s roster yet."
        columns={[
          { key: 'name', label: 'Student', render: r => r.name || r.student_id },
          { key: 'state', label: 'Phone', render: r => PHONE_STATE_LABEL[r.state] || r.state },
          { key: 'when', label: 'Since', render: r => r.override_at ? `Allowed ${when(r.override_at)}${r.override_note ? ` · ${r.override_note}` : ''}` : (r.parked_at ? `Parked ${when(r.parked_at)}` : '') },
          { key: 'act', label: '', render: r => (!r.parked && !r.overridden)
            ? <Btn onClick={() => allow(r)} disabled={busy === r.student_id}>Let begin without phone</Btn>
            : null },
        ]}
      />
    </Panel>
  );
}

export function ManageExamScreen({ onNavigate, onPreview }) {
  const examId = window.BB_MANAGE_EXAM;
  const [exam, setExam] = useState(null);
  const [subs, setSubs] = useState(null);   // null until the list arrives
  const [courses, setCourses] = useState([]);
  const [form, setForm] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);

  async function load() {
    setError('');
    try {
      const [e, all, cs] = await Promise.all([
        BB_API.getExam(examId), BB_API.listSubmissions(), BB_API.listCourses(),
      ]);
      setExam(e);
      setSubs((all || []).filter(s => s.exam_id === examId));
      setCourses(cs || []);
      setForm({
        title: e.title || '', status: (e.status || 'DRAFT').toUpperCase(),
        duration: e.duration || 90, course_id: e.course_id || '',
        opens: toLocalInput(e.opens_at), closes: toLocalInput(e.closes_at),
        questions: questionsOf(e).length ? questionsOf(e) : [''],
      });
    } catch (err) { setError(err.message || 'Could not load the collection.'); }
  }
  useEffect(() => { if (!examId) onNavigate('exams'); else load(); }, []);

  const setField = (k) => (v) => setForm(f => ({ ...f, [k]: v }));
  const setQuestion = (i, v) => setForm(f => ({ ...f, questions: f.questions.map((q, j) => j === i ? v : q) }));

  async function save() {
    setBusy(true); setError(''); setNotice('');
    const course = courses.find(c => c.id === form.course_id);
    try {
      await BB_API.updateExam(examId, {
        title: form.title, status: form.status, duration: Number(form.duration) || 90,
        questions: form.questions.map(q => q.trim()).filter(Boolean),
        course_id: form.course_id || null, course: course ? (course.code || course.name) : (exam.course || ''),
        opens_at: fromLocalInput(form.opens), closes_at: fromLocalInput(form.closes),
      });
      setNotice('Saved.');
      await load();
    } catch (err) { setError(err.message || 'Could not save.'); }
    setBusy(false);
  }

  async function toggleRelease() {
    setError(''); setNotice('');
    try {
      if (exam.results_released_at) await BB_API.unreleaseResults(examId);
      else await BB_API.releaseResults(examId);
      setNotice(exam.results_released_at ? 'Results hidden from students again.' : 'Results released. Students can now see their marks and feedback.');
      await load();
    } catch (err) { setError(err.message || 'Could not change release.'); }
  }

  async function remove() {
    if (!confirm('Delete this collection? This cannot be undone.')) return;
    try { await BB_API.deleteExam(examId); onNavigate('exams'); }
    catch (err) { setError(err.message || 'Could not delete.'); }
  }

  async function exportCsv() {
    setError('');
    try { await BB_API.downloadExport(examId, exam && exam.title); }
    catch (err) { setError(err.message || 'Export failed.'); }
  }

  async function addAllToBaselines() {
    if (!confirm('Add every sealed submission of this collection to the students’ writing baselines? Late sittings and sittings with lockdown warnings are set aside for you to review one at a time, and exams that differ strongly from a student’s existing samples are not added.')) return;
    setBulkBusy(true); setError(''); setNotice('');
    try { setNotice(baselineSummary(await BB_API.addExamToBaselines(examId))); }
    catch (err) { setError(err.message || 'Could not add to baselines.'); }
    finally { setBulkBusy(false); }
  }

  const subList = subs || [];
  const graded = subList.filter(s => s.mark || s.feedback).length;
  return (
    <Page
      eyebrow="Collection"
      title={exam ? exam.title : 'Collection'}
      meta={exam ? [exam.course, subs === null ? null : `${subList.length} submission${subList.length === 1 ? '' : 's'}`, subs === null ? null : `${graded} marked`].filter(Boolean).join(' · ') : 'Loading…'}
      actions={exam && <>
        <Btn onClick={() => onNavigate('sessions')}>← Collections</Btn>
        <Btn onClick={() => { window.BB_PROCTOR_EXAM = examId; onNavigate('proctor'); }}>Watch live</Btn>
        <Btn onClick={() => onPreview(exam)}>Preview</Btn>
        <Btn onClick={exportCsv}>Export CSV</Btn>
        {BB_API.hasOriginal() && (
          <Btn onClick={addAllToBaselines} disabled={bulkBusy}>
            {bulkBusy ? 'Adding…' : 'Add all sealed submissions to baselines'}
          </Btn>
        )}
      </>}
    >
      <ErrorText>{error}</ErrorText>
      <Notice>{notice}</Notice>
      {exam && exam.conditions && exam.conditions.phonePark === true && <PhoneParkPanel examId={examId} />}
      {exam && (
        <Panel style={{ marginBottom: '1.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
          <div>
            <h2 style={{ marginBottom: '.2rem' }}>Results</h2>
            <p className="bb-meta">{exam.results_released_at
              ? `Released ${when(exam.results_released_at)}. Students see their marks and feedback.`
              : 'Hidden. Students cannot see marks or feedback until you release them.'}</p>
          </div>
          <Btn primary={!exam.results_released_at} onClick={toggleRelease}>
            {exam.results_released_at ? 'Hide results' : 'Release results'}
          </Btn>
        </Panel>
      )}
      <Section title="Submissions">
        {subs === null && error
          ? <Btn onClick={load}>Try again</Btn>
          : <SubmissionsTable subs={subs} onChanged={load} empty="Nobody has submitted yet. Sealed booklets appear here as students submit them." />}
      </Section>
      {form && (
        <Section title="Settings">
          <Panel>
            <div className="bb-grid cols-3">
              <Field id="meTitle" label="Title" value={form.title} onChange={setField('title')} />
              <Select id="meStatus" label="Status" value={form.status} onChange={setField('status')}>
                <option value="DRAFT">Draft (hidden from students)</option>
                <option value="ACTIVE">Published</option>
                <option value="CLOSED">Closed</option>
              </Select>
              <Field id="meDuration" label="Duration (minutes)" type="number" min="1" value={form.duration} onChange={setField('duration')} />
            </div>
            <div className="bb-grid cols-3">
              <Select id="meCourse" label="Course" value={form.course_id} onChange={setField('course_id')}>
                <option value="">Everyone in the workspace</option>
                {courses.map(c => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ${c.name}` : c.name}</option>)}
              </Select>
              <Field id="meOpens" label="Opens (your local time)" type="datetime-local" required={false} value={form.opens} onChange={setField('opens')} />
              <Field id="meCloses" label="Closes (your local time)" type="datetime-local" required={false} value={form.closes} onChange={setField('closes')} />
            </div>
            {form.questions.map((q, i) => (
              <div key={i}>
                <TextArea id={`meQuestion${i}`} label={`Question ${i + 1}`} value={q} onChange={v => setQuestion(i, v)} rows={3} maxLength={8000} />
                {form.questions.length > 1 && (
                  <LinkBtn danger onClick={() => setForm(f => ({ ...f, questions: f.questions.filter((_, j) => j !== i) }))}>Remove question {i + 1}</LinkBtn>
                )}
              </div>
            ))}
            {form.questions.length < MAX_QUESTIONS && (
              <LinkBtn onClick={() => setForm(f => ({ ...f, questions: [...f.questions, ''] }))}>+ Add a question</LinkBtn>
            )}
            {subList.length > 0 && <p className="bb-hint">Students have already submitted. Changing questions now changes what later students see, not earlier answers.</p>}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap', marginTop: '1rem' }}>
              <LinkBtn danger onClick={remove} disabled={subs === null || subList.length > 0}>
                {subList.length > 0 ? 'Has submissions: close it instead of deleting' : 'Delete collection'}
              </LinkBtn>
              <Btn primary onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</Btn>
            </div>
          </Panel>
        </Section>
      )}
    </Page>
  );
}

// ─── Courses ─────────────────────────────────────────────────────────────────
export function CoursesListScreen({ onNavigate }) {
  const [courses, setCourses] = useState(null);
  const [showNew, setShowNew] = useState(false);
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [term, setTerm] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // A failed load stays null: it is an error, never "no courses yet".
  const load = () => BB_API._json('GET', '/bluebook/courses').then(d => setCourses(d.courses || []))
    .catch(err => { setError(err.message || 'Could not load courses.'); });
  useEffect(() => { load(); }, []);

  async function create(e) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      const c = await BB_API.createCourse({ code: code.trim(), name: name.trim(), term: term.trim(), status: 'ACTIVE' });
      setCode(''); setName(''); setTerm(''); setShowNew(false);
      openRoster(c, onNavigate);
    } catch (err) { setError(`The course was not created. ${err.message || 'Please try again.'}`); }
    setBusy(false);
  }

  const columns = [
    { key: 'name', label: 'Course', lead: true, render: c => (
      <LinkBtn onClick={() => openRoster(c, onNavigate)} style={{ textAlign: 'left', padding: 0 }}>
        {c.code ? `${c.code} · ${c.name}` : c.name}
      </LinkBtn>
    ) },
    { key: 'term', label: 'Term', render: c => c.term || '—' },
    { key: 'students', label: 'Students', num: true },
    { key: 'exams', label: 'Collections', num: true },
    { key: 'status', label: 'Status', render: c => <Badge>{c.active ? 'active' : 'closed'}</Badge> },
    { key: 'open', label: '', actions: true, render: c => <LinkBtn onClick={() => openRoster(c, onNavigate)}>Students & invitations →</LinkBtn> },
  ];
  return (
    <Page eyebrow="Your workspace" title="Courses" meta={courses === null ? (error ? 'Courses unavailable' : 'Loading…') : `${courses.length} course${courses.length === 1 ? '' : 's'}`}
      actions={<Btn primary onClick={() => setShowNew(v => !v)} aria-expanded={showNew}>+ New course</Btn>}>
      <ErrorText>{error}</ErrorText>
      {showNew && (
        <Panel style={{ marginBottom: '1.5rem' }}>
          <form onSubmit={create}>
            <h2>New course</h2>
            <div className="bb-grid cols-3">
              <Field id="ncName" label="Course name" value={name} onChange={setName} placeholder="Introduction to Ethics" />
              <Field id="ncCode" label="Code (optional)" value={code} onChange={setCode} required={false} placeholder="ETH 101" />
              <Field id="ncTerm" label="Term (optional)" value={term} onChange={setTerm} required={false} placeholder="Fall 2026" />
            </div>
            <div className="bb-actions">
              <Btn primary type="submit" disabled={busy || !name.trim()}>{busy ? 'Creating…' : 'Create course'}</Btn>
              <LinkBtn muted onClick={() => setShowNew(false)}>Cancel</LinkBtn>
            </div>
          </form>
        </Panel>
      )}
      {courses === null ? (error ? null : <p role="status">Loading courses…</p>) : (
      <Table columns={columns} rows={courses} rowKey={c => c.id} caption="Courses"
        empty="No courses yet. Create one, then add your students to it." />)}
    </Page>
  );
}

// ─── Roster & invitations ────────────────────────────────────────────────────
// "Ada Lovelace, ada@x.edu" / "ada@x.edu, Ada" / "ada@x.edu" — one per line.
// Lines with several addresses separated by commas or semicolons are split.
export function parseRosterInput(text) {
  const out = [];
  const seen = new Set();
  (text || '').split(/\n/).forEach(line => {
    const parts = line.split(/[;,\t]/).map(p => p.trim()).filter(Boolean);
    const emails = parts.filter(p => p.includes('@'));
    const names = parts.filter(p => !p.includes('@'));
    emails.forEach(raw => {
      const email = raw.replace(/^<|>$/g, '').toLowerCase();
      if (seen.has(email)) return;
      seen.add(email);
      out.push({ email, name: emails.length === 1 ? (names[0] || '') : '' });
    });
  });
  return out;
}

// "Copy all invite links": one line per student, name, email and link,
// separated by tabs, so the list reads as three columns when it is pasted
// into a spreadsheet and as one line per person anywhere else.
// Sorted by name, then email ("Volunteer 2" before "Volunteer 10"), so the
// list reads like the roster whatever order the server made the links in.
const byNameThenEmail = (a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { numeric: true, sensitivity: 'base' })
  || String(a.email || '').localeCompare(String(b.email || ''));
const withLinks = rows => rows.filter(r => r.invite_path).slice().sort(byNameThenEmail);

export function linksAsText(rows) {
  return withLinks(rows)
    .map(r => `${r.name || ''}\t${r.email || ''}\t${absoluteLink(r.invite_path)}`).join('\n');
}

export function linksAsCsv(rows) {
  const lines = [['name', 'email', 'invite_link', 'expires'].join(',')];
  withLinks(rows).forEach(r => lines.push([
    csvCell(r.name), csvCell(r.email), csvCell(absoluteLink(r.invite_path)), csvCell(r.invite_expires_at),
  ].join(',')));
  return lines.join('\n') + '\n';
}

function InviteLink({ path, expires, emailed }) {
  const [copied, setCopied] = useState(false);
  const url = absoluteLink(path);
  return (
    <div style={{ minWidth: 0, flex: 1 }}>
      <div className="bb-linkrow">
        <input readOnly value={url} onFocus={e => e.target.select()} aria-label="Invite link" className="bb-input" style={{ minHeight: 36, padding: '.35rem .6rem' }} />
        <LinkBtn onClick={async () => { setCopied(await copyText(url)); setTimeout(() => setCopied(false), 1500); }}>{copied ? 'Copied' : 'Copy'}</LinkBtn>
      </div>
      <p className="bb-hint">{emailed ? 'Emailed. ' : ''}Works once{expires ? (new Date(expires).getUTCFullYear() >= 9999 ? ', until you replace it' : `, until ${new Date(expires).toLocaleDateString()}`) : ''}.</p>
    </div>
  );
}

// The course's forwardable sign-up link. One link for the whole course:
// anyone who opens it makes their own student account (with the student
// notice) and joins. Off until the teacher turns it on; it stays on until
// they turn it off or replace it.
export function SignupLinkPanel({ courseId }) {
  const [link, setLink] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    BB_API.joinLinkGet(courseId).then(setLink).catch(err => setError(err.message || 'Could not load the sign-up link.'));
  }, [courseId]);

  async function run(fn, ask) {
    if (ask && !confirm(ask)) return;
    setBusy(true); setError('');
    try { setLink(await fn(courseId)); }
    catch (err) { setError(err.message || 'Could not change the sign-up link.'); }
    setBusy(false);
  }

  const url = link && (link.join_url || (link.join_path ? absoluteLink(link.join_path) : ''));
  return (
    <Panel className="bb-signup-link" style={{ marginBottom: '1.5rem' }}>
      <h2>Sign-up link</h2>
      <p className="bb-meta" style={{ marginBottom: '.8rem' }}>
        One link for the whole course. Anyone who opens it can create their own student account and join this course,
        so it can be forwarded. Each person reads the student notice and ticks the consent box before their account is made.
      </p>
      <ErrorText>{error}</ErrorText>
      {link === null && !error && <p className="bb-hint">Loading…</p>}
      {link && !link.enabled && (
        <div className="bb-actions">
          <Btn primary disabled={busy} onClick={() => run(id => BB_API.joinLinkEnable(id))}>{busy ? 'Turning on…' : 'Turn on sign-up link'}</Btn>
        </div>
      )}
      {link && link.enabled && (
        <>
          {url ? (
            <div className="bb-linkrow" style={{ marginBottom: '.6rem' }}>
              <input readOnly value={url} onFocus={e => e.target.select()} aria-label="Sign-up link" className="bb-input" style={{ minHeight: 36, padding: '.35rem .6rem' }} />
              <LinkBtn onClick={async () => { setCopied(await copyText(url)); setTimeout(() => setCopied(false), 1500); }}>{copied ? 'Copied' : 'Copy'}</LinkBtn>
            </div>
          ) : (
            <p className="bb-error">This link can no longer be shown. Replace it to get a new one.</p>
          )}
          <div className="bb-actions">
            <Btn disabled={busy} onClick={() => run(id => BB_API.joinLinkRegenerate(id), 'Replace the sign-up link? The current link stops working at once. Accounts already made with it are kept.')}>Replace link</Btn>
            <LinkBtn muted disabled={busy} onClick={() => run(id => BB_API.joinLinkDisable(id), 'Turn off the sign-up link? Nobody new can join with it. Accounts already made with it are kept.')}>Turn off</LinkBtn>
          </div>
          <p className="bb-hint" style={{ marginTop: '.6rem' }}>On until you turn it off or replace it. Someone whose email already has an account is asked to sign in instead.</p>
        </>
      )}
    </Panel>
  );
}

// ─── Class code: a short code (and its link) for the whole class ───────────
// A second way in beside the sign-up link above (SignupLinkPanel): a code
// students can type, with an optional email domain limit and approval. Off
// until the teacher turns it on. The link is the code, so resetting the code
// kills every copy of the old link (original/routers/course_join.py).
export const CLASS_CODE_PANEL_INTRO = 'A short code students can type on the sign-in page, or open as a link. '
  + 'Use it instead of the sign-up link when you want to limit joining to your school’s email addresses, or approve each student first.';

export function ClassCodePanel({ courseId, onError }) {
  const [s, setS] = useState(null);   // the settings, from the server
  const [domain, setDomain] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState('');
  const [msg, setMsg] = useState('');

  function take(r) { setS(r); setDomain(r.allowed_domain || ''); }
  useEffect(() => {
    BB_API.classCodeSettings(courseId).then(take).catch(err => onError(err.message || 'Could not load the class code.'));
  }, []);

  async function save(fields, note) {
    setBusy(true); setMsg('');
    try { take(await BB_API.updateClassCode(courseId, fields)); setMsg(note || ''); }
    catch (err) { onError(err.message || 'Could not save the class code settings.'); }
    setBusy(false);
  }

  async function reset() {
    if (!confirm('Make a new code? The current link and code stop working straight away. Students already on the course stay on it.')) return;
    setBusy(true); setMsg('');
    try { take(await BB_API.resetClassCode(courseId)); setMsg('New code ready. The old code and its link no longer work.'); }
    catch (err) { onError(err.message || 'Could not make a new code.'); }
    setBusy(false);
  }

  async function copy(what, text) {
    if (await copyText(text)) { setCopied(what); setTimeout(() => setCopied(''), 1500); }
    else setMsg('Your browser did not allow copying. Select the text and copy it yourself.');
  }

  if (!s) {
    return <Panel style={{ marginBottom: '1.5rem' }}><h2>Class code</h2><p role="status" className="bb-meta">Loading…</p></Panel>;
  }
  const link = s.join_path ? absoluteLink(s.join_path) : '';
  const typed = domain.trim().toLowerCase().replace(/^@+/, '');
  return (
    <Panel className="bb-class-code" style={{ marginBottom: '1.5rem' }}>
      <h2>Class code</h2>
      <p className="bb-meta" style={{ marginBottom: '.8rem' }}>{CLASS_CODE_PANEL_INTRO}</p>
      <label className="bb-check">
        <input type="checkbox" data-testid="class-code-enabled" checked={s.enabled} disabled={busy}
          onChange={e => save({ enabled: e.target.checked }, e.target.checked ? 'The class code is on. Share the code or its link.' : 'The class code is off.')} />
        <span>Let students join this course with a class code</span>
      </label>
      {s.enabled && link && (
        <>
          <div className="bb-linkrow" style={{ marginTop: '.8rem' }}>
            <input readOnly value={link} onFocus={e => e.target.select()} aria-label="Class code link" className="bb-input" style={{ minHeight: 36, padding: '.35rem .6rem' }} />
            <LinkBtn onClick={() => copy('link', link)}>{copied === 'link' ? 'Copied' : 'Copy link'}</LinkBtn>
          </div>
          <p className="bb-meta" style={{ margin: '.6rem 0 0' }}>
            Class code: <strong data-testid="class-code" style={{ fontFamily: 'monospace', fontSize: '1.15em', letterSpacing: '.12em' }}>{s.code}</strong>{' '}
            <LinkBtn onClick={() => copy('code', s.code)}>{copied === 'code' ? 'Copied' : 'Copy code'}</LinkBtn>
            <LinkBtn muted onClick={reset} disabled={busy}>Reset code</LinkBtn>
          </p>
        </>
      )}
      {!s.enabled && s.code && <p className="bb-hint">The class code is off, so the code and its link do nothing until you turn it back on.</p>}
      <form style={{ marginTop: '1rem' }} onSubmit={e => {
        e.preventDefault();
        save({ allowed_domain: typed }, typed ? `Only @${typed} email addresses can join now.` : 'Any email address can join now.');
      }}>
        <div style={{ display: 'flex', gap: '.6rem', alignItems: 'flex-start', flexWrap: 'wrap' }}>
          <div style={{ flex: '1 1 240px' }}>
            <Field id="classCodeDomain" label="Only allow emails from (optional)" value={domain} onChange={setDomain} required={false}
              placeholder="school.edu" hint="For example school.edu. Leave empty to allow any email address." />
          </div>
          <Btn type="submit" disabled={busy || typed === (s.allowed_domain || '')} style={{ marginTop: '1.7rem' }}>Save</Btn>
        </div>
      </form>
      <label className="bb-check">
        <input type="checkbox" data-testid="class-code-approval" checked={s.require_approval} disabled={busy}
          onChange={e => save({ require_approval: e.target.checked }, e.target.checked ? 'New students now wait as Pending until you approve them.' : 'New students now join straight away.')} />
        <span>Approve each student before they join (they show as Pending below)</span>
      </label>
      <Notice>{msg}</Notice>
    </Panel>
  );
}

// ─── Upload class list: a Canvas gradebook export or any CSV ─────────────────
// The file is read in this browser only (class-list.jsx). What reaches the
// server is each new student's name and email, through the same "Add
// students" route as the paste box, so the links land in the Invite links
// panel the same way.
const columnLabel = (h, i) => (String(h || '').trim() || `Column ${i + 1}`);

function ColumnSelect({ id, label, value, headers, onChange }) {
  return (
    <Select id={id} label={label} value={String(value)} onChange={v => onChange(Number(v))}>
      <option value="-1">None</option>
      {headers.map((h, i) => <option key={i} value={String(i)}>{columnLabel(h, i)}</option>)}
    </Select>
  );
}

function PreviewList({ title, rows, render, open = false }) {
  if (!rows.length) return null;
  return (
    <details open={open} style={{ margin: '.4rem 0' }}>
      <summary>{title} ({rows.length})</summary>
      <ul style={{ margin: '.4rem 0 0', paddingLeft: '1.2rem' }}>{rows.map(r => <li key={r.row}>{render(r)}</li>)}</ul>
    </details>
  );
}

export function ClassListImport({ courseId, rosterEmails, sendEmail, onDone, onCancel }) {
  const [records, setRecords] = useState(null);
  const [fileName, setFileName] = useState('');
  const [map, setMap] = useState(null);
  const [mode, setMode] = useState('make');   // students with no email: 'make' one, or 'skip' them
  const [domain, setDomain] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function forget() { setRecords(null); setMap(null); setFileName(''); }

  async function pick(e) {
    const file = e.target.files && e.target.files[0];
    e.target.value = '';   // choosing the same file again reads it again
    if (!file) return;
    setError('');
    try {
      const recs = recordsFromText(await readClassList(file));
      if (recs.length < 2) { forget(); setError('That file has no student rows under its header.'); return; }
      setRecords(recs); setMap(detectColumns(recs[0], recs.slice(1))); setFileName(file.name);
    } catch (err) { forget(); setError(err.message || 'We could not read that file.'); }
  }

  const preview = records && map ? buildPreview(records, map, { domain: mode === 'make' ? domain : '', rosterEmails }) : null;
  const undecided = preview && mode === 'make' && preview.needsEmailFormat;

  async function importNow() {
    const students = preview.fresh.map(r => ({ email: r.email, name: r.name }));
    setBusy(true); setError('');
    const results = [];
    let failed = '';
    try {
      for (let i = 0; i < students.length; i += 500) {
        results.push(...await BB_API.rosterAdd(courseId, students.slice(i, i + 500), sendEmail));
      }
    } catch (err) { failed = err.message || 'Could not add every student.'; }
    forget();   // the file's contents are not kept once it is imported
    setBusy(false);
    onDone(results, failed);
  }

  const headers = (preview && preview.headers) || [];
  return (
    <Panel className="bb-class-list" style={{ marginBottom: '1.5rem' }}>
      <h2>Upload class list</h2>
      <p className="bb-meta" style={{ marginBottom: '.8rem' }}>
        A CSV exported from your Canvas gradebook, or any CSV with name and email columns.
        The file stays on this computer: only each new student’s name and email are sent, and the file is not kept.
      </p>
      <div className="bb-actions" style={{ marginBottom: '.6rem' }}>
        <label className="bb-btn" style={{ cursor: 'pointer' }}>
          {fileName ? 'Choose another file' : 'Choose a CSV file'}
          <input type="file" data-testid="class-list-file" accept=".csv,text/csv,.txt,text/plain" onChange={pick}
            style={{ position: 'absolute', width: 1, height: 1, opacity: 0 }} />
        </label>
        <LinkBtn muted onClick={() => { forget(); onCancel(); }}>Cancel</LinkBtn>
      </div>
      {fileName && <p className="bb-hint">{fileName}{preview && preview.canvas ? ' · Canvas gradebook export' : ''}</p>}
      <ErrorText>{error}</ErrorText>
      {preview && (
        <>
          <h3>Columns</h3>
          <p className="bb-hint">We matched these automatically. Change any that are wrong.</p>
          <div className="bb-grid cols-2">
            <ColumnSelect id="clName" label="Name" value={map.name} headers={headers} onChange={v => setMap({ ...map, name: v })} />
            <ColumnSelect id="clLast" label="Last name (if it has its own column)" value={map.last} headers={headers} onChange={v => setMap({ ...map, last: v })} />
            <ColumnSelect id="clEmail" label="Email" value={map.email} headers={headers} onChange={v => setMap({ ...map, email: v })} />
            <ColumnSelect id="clId" label="Login or ID (for students with no email)" value={map.idCol} headers={headers} onChange={v => setMap({ ...map, idCol: v })} />
          </div>
          {(preview.needsEmailFormat || mode === 'skip' || domain) && (
            <fieldset style={{ border: 0, padding: 0, margin: '.6rem 0' }}>
              <legend className="bb-meta">Some students in this file have no email address. What should we do?</legend>
              <label className="bb-check">
                <input type="radio" name="clMode" checked={mode === 'make'} onChange={() => setMode('make')} />
                <span>Make their email from their {map.idCol >= 0 ? columnLabel(headers[map.idCol], map.idCol) : 'login or ID'}, at this domain:</span>
              </label>
              <div style={{ maxWidth: 320, marginLeft: '1.6rem' }}>
                <Field id="clDomain" label="Email domain" value={domain} onChange={setDomain} required={false}
                  placeholder="school.edu" hint={`For example, login “jdoe” becomes jdoe@${domain.trim().replace(/^@+/, '') || 'school.edu'}.`} />
              </div>
              <label className="bb-check">
                <input type="radio" name="clMode" checked={mode === 'skip'} onChange={() => setMode('skip')} />
                <span>Skip students with no email address</span>
              </label>
            </fieldset>
          )}
          <h3>Before you import</h3>
          <p className="bb-meta" data-testid="class-list-summary">
            {preview.fresh.length} new · {preview.existing.length} already on the roster · {preview.problems.length} with problems
            {preview.skipped.length ? ` · ${preview.skipped.length} skipped` : ''}
          </p>
          <PreviewList title="New students" rows={preview.fresh} open
            render={r => <>{r.name || '(no name)'} · {r.email}{r.made ? ' (made from their login)' : ''}</>} />
          <PreviewList title="Already on the roster" rows={preview.existing} render={r => <>{r.name || '(no name)'} · {r.email}</>} />
          <PreviewList title="Rows with problems (not imported)" rows={preview.problems} open
            render={r => <>Row {r.row}{r.name ? `, ${r.name}` : ''}: {r.reason}</>} />
          <PreviewList title="Skipped" rows={preview.skipped} render={r => <>Row {r.row}: {r.reason}</>} />
          <div className="bb-actions" style={{ marginTop: '.8rem' }}>
            <Btn primary data-testid="class-list-import" onClick={importNow} disabled={busy || undecided || !preview.fresh.length}>
              {busy ? 'Adding…' : `Invite ${preview.fresh.length} new student${preview.fresh.length === 1 ? '' : 's'}`}
            </Btn>
          </div>
          {undecided && <p className="bb-hint">Enter an email domain, or choose to skip students with no email address.</p>}
        </>
      )}
    </Panel>
  );
}

export function RosterScreen({ onNavigate }) {
  const course = window.BB_ROSTER_COURSE;
  const [rows, setRows] = useState(null);
  const [text, setText] = useState('');
  const [links, setLinks] = useState({});   // student_id -> {invite_path, invite_expires_at, emailed, name, email}
  const [errors, setErrors] = useState([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [mail, setMail] = useState(false);
  const [sendEmail, setSendEmail] = useState(false);
  const [copied, setCopied] = useState(0);   // how many links the last copy put on the clipboard
  const [importing, setImporting] = useState(false);   // the Upload class list panel is open

  async function load() {
    try { setRows(await BB_API.rosterList(course.id)); }
    // A failed load stays null: it is an error, never "no students yet".
    catch (err) { setError(err.message || 'Could not load the roster.'); }
  }
  useEffect(() => {
    if (!course) { onNavigate('courses'); return; }
    load();
    BB_API.authMe().then(me => { setMail(!!me.mail); setSendEmail(!!me.mail); }).catch(() => {});
  }, []);

  function keepLinks(result) {
    const fresh = {};
    result.forEach(r => { if (r.invite_path) fresh[r.student_id] = r; });
    setLinks(l => ({ ...l, ...fresh }));
    const sent = result.filter(r => r.emailed).length;
    const made = result.filter(r => r.invite_path).length;
    if (made) setNotice(sent ? `${sent} invitation email${sent === 1 ? '' : 's'} sent. Links are also below.` : `${made} invite link${made === 1 ? '' : 's'} ready. Copy them below or download them as a CSV.`);
  }

  async function add(e) {
    e.preventDefault();
    const students = parseRosterInput(text);
    if (!students.length) { setError('Paste at least one email address.'); return; }
    setBusy(true); setError(''); setNotice('');
    try {
      const res = await BB_API.rosterAdd(course.id, students, sendEmail);
      setErrors(res.filter(r => r.error));
      keepLinks(res);
      setText('');
      await load();
    } catch (err) { setError(err.message || 'Could not add students.'); }
    setBusy(false);
  }

  // An uploaded class list was imported (ClassListImport): the same results
  // the paste box gets, so the links land in the Invite links panel.
  async function imported(res, failed) {
    setImporting(false);
    setErrors(res.filter(r => r.error));
    setNotice('');
    keepLinks(res);
    // keepLinks announces new links; students who were already set up get none.
    const added = res.filter(r => !r.error);
    if (failed) setError(failed);
    else if (added.length && !added.some(r => r.invite_path)) setNotice(`${added.length} student${added.length === 1 ? '' : 's'} added.`);
    await load();
  }

  async function approve(sid) {
    setError(''); setNotice('');
    try { await BB_API.approveJoin(course.id, sid); await load(); }
    catch (err) { setError(err.message || 'Could not approve.'); }
  }

  async function approveAll() {
    setError(''); setNotice('');
    try {
      const r = await BB_API.approveAllJoins(course.id);
      const n = (r.approved || []).length;
      setNotice(`${n} student${n === 1 ? '' : 's'} approved.`);
      await load();
    } catch (err) { setError(err.message || 'Could not approve.'); }
  }

  async function decline(sid, who) {
    if (!confirm(`Decline ${who}? They will not join this course. If they are on none of your other courses, their account is deleted.`)) return;
    setError(''); setNotice('');
    try { await BB_API.declineJoin(course.id, sid); await load(); }
    catch (err) { setError(err.message || 'Could not decline.'); }
  }

  async function reissueAll() {
    if (!confirm('Issue a fresh link to every student who has not set a password yet? Their earlier links stop working.')) return;
    setBusy(true); setError(''); setNotice('');
    try { keepLinks(await BB_API.reissuePending(course.id, sendEmail)); await load(); }
    catch (err) { setError(err.message || 'Could not issue links.'); }
    setBusy(false);
  }

  async function reissue(sid) {
    setError(''); setNotice('');
    try {
      const r = await BB_API.rosterReissue(course.id, sid, sendEmail);
      const row = (rows || []).find(x => x.student_id === sid) || {};
      keepLinks([{ ...row, ...r, student_id: sid }]);
    } catch (err) { setError(err.message || 'Could not issue a new link.'); }
  }

  async function remove(sid, who) {
    if (!confirm(`Remove ${who} from this course? Their account and past work are kept.`)) return;
    try { await BB_API.rosterRemove(course.id, sid); await load(); }
    catch (err) { setError(err.message || 'Could not remove.'); }
  }

  async function erase(sid, who) {
    if (!confirm(`Permanently delete ${who} and all their work? This erases their account, `
      + 'every collection they sat, and their place on every course. It cannot be undone.')) return;
    setError('');
    try { await BB_API.eraseStudent(sid); await load(); }
    catch (err) { setError(err.message || 'Could not delete the student.'); }
  }

  async function deleteCourse() {
    if (!confirm('Delete this course and its roster? Students keep their accounts and past work.')) return;
    try { await BB_API.deleteCourse(course.id); onNavigate('courses'); }
    catch (err) { setError(err.message || 'Could not delete the course.'); }
  }

  async function copyAll() {
    const n = linkRows.filter(r => r.invite_path).length;
    if (await copyText(linksAsText(linkRows))) {
      setCopied(n);
      setNotice(`${n} invite link${n === 1 ? '' : 's'} copied: one line per student with their name, email and link.`);
      setTimeout(() => setCopied(0), 2500);
    } else {
      setNotice('Your browser did not allow copying. Use “Download links (CSV)” instead, or copy each link from the table below.');
    }
  }

  if (!course) return null;
  const linkRows = Object.values(links);
  const invited = (rows || []).filter(r => r.state === 'invited').length;
  // Joined by link, waiting for approval: listed after the roster.
  const waiting = (rows || []).filter(r => r.state === 'pending');
  const onRoster = (rows || []).length - waiting.length;
  const columns = [
    { key: 'name', label: 'Student', lead: true, render: r => <>{r.name || '—'}<span className="sub">{r.email || 'joined by launch link'}</span></> },
    { key: 'state', label: 'Status', render: r => <Badge>{r.state}</Badge> },
    { key: 'link', label: 'Invite link', render: r => (r.state === 'pending'
      ? <span className="bb-hint">Asked to join by link{r.requested_at ? `, ${when(r.requested_at)}` : ''}</span>
      : links[r.student_id]
        ? <InviteLink path={links[r.student_id].invite_path} expires={links[r.student_id].invite_expires_at} emailed={links[r.student_id].emailed} />
        : (r.email ? <LinkBtn onClick={() => reissue(r.student_id)}>{r.state === 'active' ? 'Password reset link' : 'New invite link'}</LinkBtn> : '—')) },
    { key: 'actions', label: 'Actions', actions: true, render: r => {
      const who = r.name || r.email || 'this student';
      if (r.state === 'pending') {
        return <><LinkBtn onClick={() => approve(r.student_id)}>Approve</LinkBtn><LinkBtn danger onClick={() => decline(r.student_id, who)}>Decline</LinkBtn></>;
      }
      return <><LinkBtn muted onClick={() => remove(r.student_id, who)}>Remove</LinkBtn><LinkBtn danger onClick={() => erase(r.student_id, who)}>Delete student</LinkBtn></>;
    } },
  ];

  return (
    <Page eyebrow="Course roster" title={course.name}
      meta={[course.code, rows ? `${onRoster} student${onRoster === 1 ? '' : 's'}` : (error ? 'Roster unavailable' : 'Loading…'), invited ? `${invited} waiting to set a password` : null,
        waiting.length ? `${waiting.length} waiting for approval` : null].filter(Boolean).join(' · ')}
      actions={<Btn onClick={() => onNavigate('courses')}>← Courses</Btn>}>
      <ErrorText>{error}</ErrorText>
      <Notice>{notice}</Notice>
      <Panel style={{ marginBottom: '1.5rem' }}>
        <form onSubmit={add}>
          <TextArea id="rosterInput" label="Add students" value={text} onChange={setText} rows={4}
            placeholder={'ada@school.edu\nGrace Hopper, grace@school.edu'}
            hint="One per line, or paste a column from a spreadsheet. Each new student gets a one-time link to set a password." />
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
            <label className="bb-check">
              <input type="checkbox" checked={sendEmail} disabled={!mail} onChange={e => setSendEmail(e.target.checked)} />
              <span>{mail ? 'Email each student their invitation' : 'Email is not set up for this site yet, so copy or download the links instead'}</span>
            </label>
            <div className="bb-actions">
              <Btn onClick={() => setImporting(true)} disabled={importing} data-testid="open-class-list">Upload class list</Btn>
              <Btn primary type="submit" disabled={busy}>{busy ? 'Adding…' : 'Add students'}</Btn>
            </div>
          </div>
        </form>
        {errors.map(r => <ErrorText key={r.email}>{r.email}: {r.error}</ErrorText>)}
      </Panel>

      {importing && (
        <ClassListImport courseId={course.id} sendEmail={sendEmail}
          rosterEmails={(rows || []).filter(r => r.state !== 'pending').map(r => r.email).filter(Boolean)}
          onDone={imported} onCancel={() => setImporting(false)} />
      )}

      <SignupLinkPanel courseId={course.id} />

      <ClassCodePanel courseId={course.id} onError={setError} />

      {(linkRows.length > 0 || invited > 0) && (
        <Panel className="bb-invite-links" style={{ marginBottom: '1.5rem' }}>
          <h2>Invite links{linkRows.length > 0 ? ` (${linkRows.length})` : ''}</h2>
          {linkRows.length > 0 ? (
            <>
              <p className="bb-meta" style={{ marginBottom: '.8rem' }}>
                Each link works once and lasts 14 days. Links are shown only now, so copy or download them before you leave this page.
                Send each student their own link.
              </p>
              <div className="bb-actions">
                <Btn primary onClick={copyAll}>{copied ? `Copied ${copied} link${copied === 1 ? '' : 's'}` : 'Copy all invite links'}</Btn>
                <Btn onClick={() => downloadText(`${(course.code || course.name || 'course').replace(/[^A-Za-z0-9]+/g, '-')}-invites.csv`, linksAsCsv(linkRows))}>Download links (CSV)</Btn>
                {invited > 0 && <LinkBtn muted onClick={reissueAll} disabled={busy}>Fresh links for all {invited} waiting</LinkBtn>}
              </div>
              <p className="bb-hint" style={{ marginTop: '.6rem' }}>Copying gives one line per student: name, email and link, separated by tabs, so it also pastes into a spreadsheet as three columns.</p>
            </>
          ) : (
            <>
              <p className="bb-meta" style={{ marginBottom: '.8rem' }}>
                {invited} student{invited === 1 ? ' has' : 's have'} not set a password yet. Links are shown only once, when they are made, so
                to copy them all again, get fresh links. Each student’s earlier link then stops working.
              </p>
              <div className="bb-actions">
                <Btn primary onClick={reissueAll} disabled={busy}>{busy ? 'Making links…' : `Get fresh links for all ${invited} waiting`}</Btn>
              </div>
            </>
          )}
        </Panel>
      )}

      <Section title="Students" actions={waiting.length > 1 ? <Btn onClick={approveAll}>Approve all {waiting.length} waiting</Btn> : null}>
        {rows === null ? (error ? null : <p role="status">Loading the roster…</p>) : (
        <Table columns={columns} rows={rows} rowKey={r => r.student_id} caption="Course roster" empty="No students on this course yet." />)}
      </Section>
      <div style={{ textAlign: 'right' }}><LinkBtn danger onClick={deleteCourse}>Delete course</LinkBtn></div>
    </Page>
  );
}

// ─── All students in the workspace ───────────────────────────────────────────
export function StudentsScreen({ onNavigate }) {
  const [rows, setRows] = useState(null);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  // A teacher reads a student's sealed work from here (alpha bug 2026-10-20:
  // the Students page listed counts but offered no way to open the work).
  const [subs, setSubs] = useState(null);
  // Resumed on another device (resume-location.jsx): the student whose work was open.
  const [viewing, setViewing] = useState(() => takeResumed('student') || '');
  useEffect(() => { noteView({ student: viewing }); }, [viewing]);
  const load = () => {
    BB_API.listSubmissions().then(setSubs).catch(() => setSubs([]));
    setError('');
    return BB_API.listStudents().then(setRows).catch(err => { setError(err.message || 'Could not load students.'); });
  };
  useEffect(() => { load(); }, []);

  async function erase(r) {
    const who = r.name || r.email || 'this student';
    if (!confirm(`Permanently delete ${who} and all their work? This erases their account, every collection they sat, and their place on every course. It cannot be undone.`)) return;
    try { await BB_API.eraseStudent(r.student_id); await load(); }
    catch (err) { setError(err.message || 'Could not delete the student.'); }
  }

  const q = query.trim().toLowerCase();
  const shown = (rows || []).filter(r => !q || `${r.name} ${r.email}`.toLowerCase().includes(q));
  const columns = [
    { key: 'name', label: 'Student', lead: true, render: r => <>{r.name || '—'}<span className="sub">{r.email || 'joined by launch link'}</span></> },
    { key: 'courses', label: 'Courses', render: r => (r.courses || []).map(c => (
      <LinkBtn key={c.course_id} onClick={() => openRoster({ id: c.course_id, name: c.name, code: c.code }, onNavigate)} style={{ padding: '0 .4rem 0 0' }}>{c.code || c.name}</LinkBtn>
    )) },
    { key: 'state', label: 'Status', render: r => <Badge>{r.state}</Badge> },
    { key: 'submissions', label: 'Submitted', num: true },
    { key: 'last', label: 'Last submission', render: r => when(r.last_submitted_at) },
    { key: 'actions', label: 'Actions', actions: true, render: r => <>
      {r.submissions > 0 && <LinkBtn onClick={() => setViewing(viewing === r.student_id ? '' : r.student_id)} aria-expanded={viewing === r.student_id}>
        {viewing === r.student_id ? 'Hide work' : 'View work'}
      </LinkBtn>}
      <LinkBtn danger onClick={() => erase(r)}>Delete student</LinkBtn>
    </> },
  ];
  const viewed = (rows || []).find(r => r.student_id === viewing);
  const viewedSubs = (subs || []).filter(x => x.student_id === viewing);
  return (
    <Page eyebrow="Your workspace" title="Students"
      meta={error ? 'Students unavailable' : rows === null ? 'Loading…' : `${rows.length} student${rows.length === 1 ? '' : 's'} across your courses`}
      actions={<Btn onClick={() => onNavigate('courses')}>Add students via a course</Btn>}>
      <ErrorText>{error}</ErrorText>
      <div style={{ maxWidth: 420 }}>
        <Field id="studentSearch" label="Search by name or email" value={query} onChange={setQuery} required={false} type="search" />
      </div>
      {error ? <Btn onClick={load}>Try again</Btn> : rows === null ? <p role="status">Loading students…</p> : (
      <Table columns={columns} rows={shown} rowKey={r => r.student_id} caption="Students"
        empty={q ? 'Nobody matches that search.' : 'No students yet. Add them to a course to invite them.'} />)}
      {viewed && (
        <section aria-label={`Work by ${viewed.name || viewed.email || 'student'}`} data-resume-anchor={`work-${viewed.student_id}`} style={{ marginTop: '2rem' }}>
          <h2 className="bb-h2">Work by {viewed.name || viewed.email || 'this student'}</h2>
          {subs === null ? <p role="status">Loading submissions…</p>
            : <SubmissionsTable subs={viewedSubs} showExam onChanged={load} empty="Nothing sealed by this student yet." />}
        </section>
      )}
    </Page>
  );
}

// ─── Proctor: live view of one exam ──────────────────────────────────────────
const LIVE_STATUS = { not_started: 'not started', writing: 'writing', submitted: 'submitted', time_up: 'time up' };

// Which open exam the live view opens on when none was chosen: the one with
// the most students writing now, then the one with the most still to start
// (the next sitting, during a break), then the first one the teacher set.
// `candidates` are [{ id, counts }] in the server's order (newest first).
export function chooseLiveExam(candidates) {
  const list = (candidates || []).map((c, i) => ({ ...c, i }));
  if (!list.length) return '';
  const n = (c, k) => Number((c.counts || {})[k]) || 0;
  list.sort((a, b) => (n(b, 'writing') - n(a, 'writing')) || (n(b, 'not_started') - n(a, 'not_started')) || (b.i - a.i));
  return list[0].id;
}

export function ProctorLiveScreen() {
  const [exams, setExams] = useState(null);
  const [examId, setExamId] = useState(window.BB_PROCTOR_EXAM || '');
  const [live, setLive] = useState(null);
  const [tab, setTab] = useState(() => (takeResumed('tab') === 'phones' ? 'phones' : 'live'));
  const [error, setError] = useState('');

  // "Watch live" and a #live/<id> link name the exam once; the next visit
  // from the navigation chooses afresh (the exam being written now).
  useEffect(() => { window.BB_PROCTOR_EXAM = ''; }, []);
  // The exam and tab shown, for resuming on another device (resume-location.jsx).
  useEffect(() => { noteView({ exam: examId, tab }); }, [examId, tab]);
  const [tick, setTick] = useState(0);   // "Refresh now"
  // The tab, read by the exam choice below after its requests come back.
  const tabRef = useRef(tab);
  tabRef.current = tab;

  useEffect(() => {
    BB_API._json('GET', '/bluebook/exams').then(async d => {
      // Drafts are left out, except the exam this screen was opened for (a
      // deep link, deep-link.jsx), so the picker never shows another title.
      const list = (d.exams || []).filter(e => examState(e) !== 'draft' || e.id === examId);
      setExams(list);
      if (examId || !list.length) return;
      const open = list.filter(e => examState(e) === 'open').slice(0, 6);
      // At once, so the screen never waits on an exam: the first open one the
      // teacher set (or the newest exam when none is open).
      const first = open.length ? chooseLiveExam(open.map(e => ({ id: e.id }))) : list[0].id;
      setExamId(first);
      if (open.length < 2) return;
      // Several are open: look at each and move to the one being written, but
      // only if the teacher has not chosen an exam or opened the phone park
      // meanwhile (the park is kept per exam, so moving would close it).
      const counts = await Promise.all(open.map(e => BB_API.examLive(e.id).then(l => l.counts).catch(() => null)));
      const best = chooseLiveExam(open.map((e, i) => ({ id: e.id, counts: counts[i] })));
      setExamId(id => (id === first && tabRef.current === 'live' ? best : id));
    }).catch(err => { setError(err.message || 'Could not load your collections.'); setExams([]); });
  }, []);

  useEffect(() => {
    if (!examId) return undefined;
    let alive = true;
    const poll = () => BB_API.examLive(examId)
      .then(d => { if (alive) { setLive(d); setError(''); } })
      .catch(err => { if (alive) setError(err.message || 'Could not load the live view.'); });
    poll();
    const id = setInterval(poll, 15000);
    return () => { alive = false; clearInterval(id); };
  }, [examId, tick]);

  const counts = (live && live.counts) || {};
  const columns = [
    { key: 'name', label: 'Student', lead: true, render: r => <>{r.name || '—'}<span className="sub">{r.email || ''}</span></> },
    { key: 'status', label: 'Status', render: r => <Badge>{LIVE_STATUS[r.status] || r.status}</Badge> },
    { key: 'started', label: 'Started', render: r => r.started_at ? new Date(r.started_at).toLocaleTimeString() : '—' },
    { key: 'left', label: 'Minutes left', num: true, render: r => r.status === 'writing' ? r.minutes_left : '—' },
    { key: 'submitted', label: 'Submitted', render: r => r.submitted_at ? <>{new Date(r.submitted_at).toLocaleTimeString()}{r.late ? <> <Badge tone="bad">late</Badge></> : null}</> : '—' },
    { key: 'warnings', label: 'Warnings', num: true, render: r => r.status === 'submitted' ? r.warnings : '—' },
  ];
  if (tab === 'phones') window.BB_EXAM_CONFIG = { ...(window.BB_EXAM_CONFIG || {}), id: examId };
  return (
    <Page eyebrow="Proctor" title="Live sitting"
      meta={live ? `Updated ${new Date(live.now).toLocaleTimeString()} · refreshes every 15 seconds` : (examId ? 'Loading the live view…' : 'Choose a collection to watch.')}
      actions={examId && <Btn onClick={() => setTick(t => t + 1)}>Refresh now</Btn>}>
      <ErrorText>{error}</ErrorText>
      <div className="bb-grid cols-2" style={{ alignItems: 'end' }}>
        <Select id="proctorExam" label="Collection" value={examId} onChange={v => { setLive(null); setExamId(v); }}>
          {!examId && <option value="">Choose…</option>}
          {(exams || []).map(e => <option key={e.id} value={e.id}>{e.title} ({examState(e)})</option>)}
        </Select>
        <div className="bb-actions" role="tablist" aria-label="Proctor views" style={{ marginBottom: '1rem' }}>
          <Btn primary={tab === 'live'} role="tab" aria-selected={tab === 'live'} onClick={() => setTab('live')}>Students</Btn>
          <Btn primary={tab === 'phones'} role="tab" aria-selected={tab === 'phones'} onClick={() => setTab('phones')}>Phone park</Btn>
        </div>
      </div>
      {tab === 'live' ? (
        <>
          <div className="bb-grid cols-4" style={{ marginBottom: '1.5rem' }}>
            <Stat value={counts.enrolled ?? '—'} label="On the roster" />
            <Stat value={counts.writing ?? '—'} label="Writing now" />
            <Stat value={counts.submitted ?? '—'} label="Submitted" note={counts.late ? `${counts.late} late` : undefined} />
            <Stat value={counts.not_started ?? '—'} label="Not started" />
          </div>
          <Table columns={columns} rows={(live && live.students) || []} rowKey={r => r.student_id} caption="Live sitting"
            empty={examId ? 'Nobody on the roster for this collection yet.' : 'Choose a collection above.'} />
          <p className="bb-hint">Warnings arrive when a student seals their booklet, so they show for submitted students only.</p>
        </>
      ) : exams === null ? (
        // Not before the list: choosing a collection when it arrives changes
        // the key below, which would remount the panel and refill its box
        // over whatever the teacher had typed.
        <p role="status" className="bb-meta" style={{ marginTop: '1rem' }}>Loading your collections…</p>
      ) : (
        <div key={examId} style={{ marginTop: '1rem' }}><ProctorScreen /></div>
      )}
    </Page>
  );
}
