import React from 'react';
import { BB_API, BtnGhost, BtnPrimary, GoldRule, MetaLabel, Seal, fontBody, fontDisplay, fontMono } from './components.jsx';
import { ErrorText, fromLocalInput } from './forms.jsx';
import { TeacherBar } from './TeacherWorkspace.jsx';
import { clearFormDraft, loadFormDraft, saveFormDraft } from './form-drafts.jsx';
import { MAX_QUESTIONS, SMALLS_GREATS_CUTOFF, applySizePreset, optionConditions, romanNumeral, settingDefaults } from './collection-options.jsx';

// Every non-empty question, in order. One question is saved as-is; several
// are numbered into the exam's single prompt, so none is silently dropped.
export function combinePrompts(prompts) {
  const qs = prompts.map(p => p.trim()).filter(Boolean);
  if (qs.length <= 1) return qs[0] || '';
  const roman = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];
  return qs.map((q, i) => `Question ${roman[i] || i + 1}.\n${q}`).join('\n\n');
}

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK — New Examination Screen
//  Create and configure a new examination
// ════════════════════════════════════════════════════════════════
const { useState: useNEState } = React;
export const NEW_COLLECTION_DRAFT = 'new-collection';
// A short in-class follow-up on the last paper (/bluebook/#followup, linked from
// Original). Everything can be edited. It keeps its own draft, so opening it never
// replaces a collection the teacher had started.
export const FOLLOW_UP_DRAFT = 'follow-up';
export const FOLLOW_UP = {
  title: 'Follow-up on your last paper',
  duration: 15,
  prompts: [
    'In your own words, what is the main point of your last paper? Write two or three sentences.',
    'Choose one example or source from your paper. What does it show, and why did you choose it?',
    'If you had one more day to work on your paper, what would you change or add, and why?',
  ],
};

// Demo fallback only. An unauthenticated visitor walking the demo still sees a
// populated picker; a signed-in professor never does — they get their own
// courses from GET /bluebook/courses. Same shape and same guard Courses.jsx
// uses for MOCK_COURSES_DATA, so a real tenant can never be shown fabricated
// course codes (professor-journey.spec.mjs's mock-leak guards pin that).
const MOCK_COURSES = [
  { code: 'PHIL 301A', name: 'Ethics in the Modern World' },
  { code: 'POLS 204',  name: 'Foundations of Political Thought' },
  { code: 'PHIL 590',  name: 'Metaphysics and Epistemology' },
  { code: 'LAW 101',   name: 'Constitutional Principles' },
  { code: 'ECON 203',  name: 'History of Economic Thought' },
];

// ─── Form Field Components ────────────────────────────────────────────────────
function FormField({ label, hint, children, id }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 7 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <MetaLabel htmlFor={id}>{label}</MetaLabel>
        {/* The hint sits at the shared dim strength, with no extra opacity on top: a
            faded dim failed WCAG AA at this size. */}
        {hint && <span style={{
          fontFamily: fontBody, fontStyle: 'italic',
          fontSize: '.8125rem', color: 'var(--dim)',
        }}>{hint}</span>}
      </div>
      {children}
    </div>
  );
}

const fieldBase = {
  width: '100%', boxSizing: 'border-box',
  background: 'transparent',
  border: 'none',
  borderBottom: '1px solid rgba(201,160,40,0.35)',
  padding: '8px 2px',
  fontFamily: fontBody, fontSize: '1.0625rem',
  color: 'var(--cream)', outline: 'none',
  letterSpacing: '0.02em',
  transition: 'border-color 0.3s',
};

function TextInput({ value, onChange, placeholder, type = 'text', id }) {
  const [focused, setFocused] = useNEState(false);
  return (
    <input
      id={id}
      type={type} value={value} onChange={e => onChange(e.target.value)}
      placeholder={placeholder}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={{
        ...fieldBase,
        borderBottomColor: focused ? 'rgba(201,160,40,0.75)' : 'rgba(201,160,40,0.35)',
        color: 'var(--cream)',
      }}
    />
  );
}

function SelectInput({ value, onChange, options, id }) {
  const [focused, setFocused] = useNEState(false);
  return (
    <select
      id={id}
      value={value} onChange={e => onChange(e.target.value)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={{
        ...fieldBase,
        borderBottomColor: focused ? 'rgba(201,160,40,0.75)' : 'rgba(201,160,40,0.35)',
        appearance: 'none',
        cursor: 'pointer',
        background: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M0 0l5 6 5-6z' fill='%23C9A961' opacity='.5'/%3E%3C/svg%3E") right 4px center no-repeat`,
      }}
    >
      {options.map(o => (
        <option key={o.value} value={o.value}
          style={{ background: 'var(--navy)', color: 'var(--cream)' }}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

function NumberInput({ value, onChange, placeholder, min = 0, id }) {
  const [focused, setFocused] = useNEState(false);
  return (
    <input
      id={id}
      type="number" value={value} min={min}
      onChange={e => onChange(e.target.value)}
      placeholder={placeholder}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={{
        ...fieldBase,
        borderBottomColor: focused ? 'rgba(201,160,40,0.75)' : 'rgba(201,160,40,0.35)',
        width: '100%',
        MozAppearance: 'textfield',
      }}
    />
  );
}

function ToggleRow({ label, desc, value, onChange }) {
  return (
    <div style={{
      display: 'flex', justifyContent: 'space-between', alignItems: 'center',
      padding: '13px 0',
    }}>
      <div>
        <p style={{ fontFamily: fontBody, fontSize: '1rem', color: 'var(--cream)', margin: '0 0 2px' }}>
          {label}
        </p>
        {desc && <p style={{ fontFamily: fontBody, fontStyle: 'italic', fontSize: '.875rem', color: 'var(--dim)', margin: 0 }}>
          {desc}
        </p>}
      </div>
      <button
        onClick={() => onChange(!value)}
        role="switch"
        aria-checked={value}
        aria-label={label}
        style={{
          width: 44, height: 24, borderRadius: 12, border: 'none',
          background: value ? 'var(--gold-2)' : 'rgba(245,239,224,0.2)',
          position: 'relative', cursor: 'pointer', flexShrink: 0,
          transition: 'background 0.3s',
        }}
      >
        <span style={{
          position: 'absolute', top: 3,
          left: value ? 23 : 3,
          width: 18, height: 18, borderRadius: '50%',
          background: value ? 'var(--navy-0)' : 'var(--dim)',
          transition: 'left 0.25s, background 0.3s',
        }} />
      </button>
    </div>
  );
}

// ─── New Exam Screen ──────────────────────────────────────────────────────────
export function NewExamScreen({ onNavigate }) {
  // An unsent form is kept on this browser for this teacher (form-drafts.jsx),
  // so closing the tab or a lapsed sign-in never loses what was typed.
  const [followUp] = useNEState(() => window.BB_FOLLOW_UP === true);
  React.useEffect(() => () => { window.BB_FOLLOW_UP = false; }, []);
  const draftName = followUp ? FOLLOW_UP_DRAFT : NEW_COLLECTION_DRAFT;
  const [draft0] = useNEState(() => loadFormDraft(draftName) || {});
  const start = followUp ? FOLLOW_UP : {};
  const pick = (k, dflt) => (draft0[k] !== undefined ? draft0[k] : start[k] !== undefined ? start[k] : dflt);
  const [title,     setTitle]     = useNEState(pick('title', ''));
  const [course,    setCourse]    = useNEState(pick('course', ''));
  const [duration,  setDuration]  = useNEState(pick('duration', 90));
  // Optional, so empty by default: a word minimum the teacher did not ask for
  // would hold back a student's submit button for the whole sitting.
  const [minWords,  setMinWords]  = useNEState(pick('minWords', ''));
  const [maxWords,  setMaxWords]  = useNEState(pick('maxWords', ''));
  const [prompts,   setPrompts]   = useNEState(pick('prompts', ['']));
  // ── Lockdown (default ON — the secure baseline) ──
  const [blockAI,    setBlockAI]    = useNEState(pick('blockAI', true));
  const [blockWeb,   setBlockWeb]   = useNEState(pick('blockWeb', true));
  const [blockCopy,  setBlockCopy]  = useNEState(pick('blockCopy', true));
  // ── Secondary conditions ──
  const [spellChk,  setSpellChk]  = useNEState(pick('spellChk', false));
  const [phoneBlk,  setPhoneBlk]  = useNEState(pick('phoneBlk', true));
  // Phone parking (2026-10): off unless the teacher switches it on.
  const [phonePark, setPhonePark] = useNEState(pick('phonePark', false));
  // Writing consistency is never restored from a draft: it starts off every time.
  const [aiDetect,  setAiDetect]  = useNEState(false);
  // ── Collection type (More options): in class + timed + no size by default,
  // which is how every collection before the merge reads.
  const [setting,   setSetting]   = useNEState(pick('setting', 'in_class'));
  const [timed,     setTimed]     = useNEState(pick('timed', true));
  const [size,      setSize]      = useNEState(pick('size', ''));
  const [saving,    setSaving]    = useNEState(false);
  const [saved,     setSaved]     = useNEState(false);
  const [saveError, setSaveError] = useNEState('');
  // Optional availability window (local time in the inputs, UTC on the wire).
  const [opensAt,   setOpensAt]   = useNEState(pick('opensAt', ''));
  const [closesAt,  setClosesAt]  = useNEState(pick('closesAt', ''));
  // ── Course picker (GET /bluebook/courses) ──
  // `null` means the first fetch has not answered yet, which is a third state
  // distinct from "answered, and you have none" — the screen says something
  // different for each. Courses.jsx collapses the two because it only has to
  // render a table; this screen has to decide what control to put under the
  // Course label, so it keeps them apart.
  const [serverCourses, setServerCourses] = useNEState(null);
  const [coursesFailed, setCoursesFailed] = useNEState(false);

  React.useEffect(() => {
    let live = true;
    // BB_API.listCourses() resolves to `null` when the request failed or came
    // back non-OK, and to an array (possibly empty) when it succeeded — the
    // only signal available to tell a broken call from an empty roster.
    BB_API.listCourses().then(list => {
      if (!live) return;
      if (list === null) { setCoursesFailed(true); setServerCourses([]); }
      else setServerCourses(list);
    });
    return () => { live = false; };
  }, []);

  const restoredDraft = Object.keys(draft0).length > 0;
  const draftValues = { title, course, duration, minWords, maxWords, prompts, blockAI, blockWeb, blockCopy, spellChk, phoneBlk, phonePark, aiDetect, setting, timed, size, opensAt, closesAt };
  React.useEffect(() => {
    if (saved) return;
    const empty = !title.trim() && !prompts.some(p => p.trim()) && !String(minWords).trim() && !String(maxWords).trim() && !opensAt && !closesAt;
    const untouched = followUp && title === FOLLOW_UP.title && duration === FOLLOW_UP.duration
      && JSON.stringify(prompts) === JSON.stringify(FOLLOW_UP.prompts) && !opensAt && !closesAt;
    saveFormDraft(draftName, draftValues, empty || untouched);
  }, [JSON.stringify(draftValues), saved]);

  const loadingCourses = serverCourses === null;
  const courses = (serverCourses && serverCourses.length)
    ? serverCourses : (BB_API.isAuthed() ? [] : MOCK_COURSES);
  // Default to the professor's first course until they pick another, without
  // an extra effect that would fight a deliberate choice. When there is no
  // list to pick from, the field is a typed code and `course` is it verbatim.
  // Real courses are picked by id (the exam links to it); the demo's mock
  // list has no ids, so it falls back to the code.
  const courseKey = c => c.id || c.code;
  const selectedCourse = courses.some(c => courseKey(c) === course)
    ? course : (courses.length ? courseKey(courses[0]) : course);
  const pickedCourse = courses.find(c => courseKey(c) === selectedCourse) || null;

  const canSubmit = title.trim() && (duration || !timed) && prompts.some(p => p.trim());

  function chooseSetting(next) {
    setSetting(next);
    const d = settingDefaults(next);
    setTimed(d.timed);
    setBlockWeb(d.blockWeb);
    if (d.blockCopy !== undefined) setBlockCopy(d.blockCopy);
  }
  function chooseSize(next) {
    setSize(next);
    const r = applySizePreset(next, minWords, maxWords);
    setMinWords(r.minWords);
    setMaxWords(r.maxWords);
  }

  function addPrompt() {
    setPrompts(ps => [...ps, '']);
  }

  function updatePrompt(i, val) {
    setPrompts(ps => ps.map((p, idx) => idx === i ? val : p));
  }

  function removePrompt(i) {
    setPrompts(ps => ps.filter((_, idx) => idx !== i));
  }

  async function handleSave(publish = false) {
    if (!canSubmit || saving) return;
    const conditions = { blockAI, blockWeb, blockCopy, spellChk, phoneBlk, phonePark: phonePark === true, aiDetect, ...optionConditions({ timed, setting, size }) };
    const courseCode = pickedCourse ? (pickedCourse.code || pickedCourse.name) : (selectedCourse || '').trim();
    const prompt = combinePrompts(prompts);
    const opensIso = fromLocalInput(opensAt);
    const closesIso = fromLocalInput(closesAt);
    if (opensIso && closesIso && new Date(closesIso) <= new Date(opensIso)) {
      setSaveError('The closing time must be after the opening time.');
      return;
    }
    setSaveError('');
    // Keep the live config so taking the exam immediately reflects these settings.
    window.BB_EXAM_CONFIG = {
      title:    title.trim(),
      course:   courseCode,
      courseTitle: courseCode,
      duration: Number(duration) || 90,
      minWords: Number(minWords) || 0,
      maxWords: Number(maxWords) || 0,
      prompt,
      questions: prompts.map(p => p.trim()).filter(Boolean),
      ...conditions,
    };
    setSaving(true);
    // Persist to Original (tenant-scoped). Demo still works if the call fails.
    try {
      const created = await BB_API.createExam({
        title:    title.trim(),
        course:   courseCode,
        duration: Number(duration) || 90,
        minWords: Number(minWords) || 0,
        maxWords: Number(maxWords) || 0,
        questions: prompts.map(p => p.trim()).filter(Boolean),
        conditions,
        status:   publish ? 'ACTIVE' : 'DRAFT',
        course_id: pickedCourse && pickedCourse.id ? pickedCourse.id : null,
        opens_at:  opensIso,
        closes_at: closesIso,
      });
      if (created && created.id) window.BB_EXAM_CONFIG.id = created.id;
    } catch (e) {
      // A signed-in teacher must never be told an exam exists when it does
      // not. The anonymous demo keeps its old behaviour: the exam is still
      // usable from the live config above.
      if (BB_API.isAuthed()) {
        setSaving(false);
        setSaveError(`The collection was not saved. ${(e && e.message) || 'Please try again.'}`);
        return;
      }
      console.warn('Collections exam persistence failed:', e && e.message);
    }
    clearFormDraft(draftName);
    setSaving(false);
    setSaved(true);
    setTimeout(() => onNavigate('sessions'), 900);
  }

  if (saved) return (
    <div className="teacher-ui teacher-page bb-screen" style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{ textAlign: 'center' }}>
        <Seal size={48} verified glow />
        <p style={{
          fontFamily: fontDisplay, fontSize: '1.75rem', color: 'var(--cream)',
          margin: '20px 0 8px', fontWeight: 400,
        }}>Collection Created</p>
        <p style={{ fontFamily: fontBody, fontStyle: 'italic', fontSize: '1.0625rem', color: 'var(--dim)' }}>
          Returning to Collections…
        </p>
      </div>
    </div>
  );

  return (
    <div className="teacher-ui teacher-page bb-screen" style={{ fontFamily: fontBody }}>
      {/* The shared top bar, over the full-width page: the same bar as every teacher screen. */}
      <TeacherBar sticky active="new-exam" onNavigate={onNavigate} />

      {/* Form */}
      <div style={{ maxWidth: 680, margin: '0 auto', padding: '28px 24px 80px' }}>

        <button onClick={() => onNavigate('sessions')} style={{
          fontFamily: fontMono, fontSize: '.75rem', letterSpacing: '0.18em',
          textTransform: 'uppercase', color: 'var(--dim)',
          background: 'none', border: 'none', cursor: 'pointer',
          padding: '0 0 20px', minHeight: 44,
          transition: 'color 0.25s',
        }}
          onMouseEnter={e => e.currentTarget.style.color = 'var(--gold-2)'}
          onMouseLeave={e => e.currentTarget.style.color = 'var(--dim)'}
        >← Collections</button>

        {/* Title */}
        <h1 style={{
          fontFamily: fontDisplay, fontSize: '2rem', fontWeight: 400,
          color: 'var(--cream)', letterSpacing: '0.01em',
          margin: '0 0 4px',
        }}>{followUp ? 'New Follow-up' : 'New Collection'}</h1>
        <p style={{ fontFamily: fontBody, fontStyle: 'italic', fontSize: '1.0625rem', color: 'var(--dim)', margin: '0 0 36px' }}>
          {followUp
            ? 'A short piece of writing in class about the paper your students just handed in. Change anything you like.'
            : 'Every assignment is a collection. Fill in the basics; open More options for timing windows, lockdown and other settings. Students see a published collection in their course.'}
        </p>
        {followUp && (
          <div data-testid="follow-up-tips" style={{ fontFamily: fontBody, fontSize: '1rem', lineHeight: 1.6, color: 'var(--cream)', margin: '0 0 24px' }}>
            <p style={{ margin: '0 0 6px' }}>To keep it fair:</p>
            <ul style={{ margin: 0, paddingLeft: '1.2rem' }}>
              <li>Set it for the whole class, and tell them it is coming.</li>
              <li>Give each student a printed copy of their paper to look at.</li>
              <li>Read the answers beside the paper. Honest students forget things too, so a weak answer is a reason to talk, never proof.</li>
            </ul>
          </div>
        )}
        {restoredDraft && (
          <p role="status" data-testid="draft-restored" style={{ fontFamily: fontBody, fontStyle: 'italic', fontSize: '.9375rem', color: 'var(--dim)', margin: '0 0 16px' }}>
            Your unsaved form was kept on this computer and has been restored.
          </p>
        )}

        <GoldRule double style={{ marginBottom: 40 }} />

        {/* ── Section I: Identity ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 20 }}>I. Identity</MetaLabel>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 28 }}>
            <FormField label="Collection Title" id="neTitle">
              <TextInput
                id="neTitle"
                value={title} onChange={setTitle}
                placeholder="e.g. Ethics in the Modern World — Final Examination"
              />
            </FormField>
            {/* Course — the professor's real courses (GET /bluebook/courses),
                read the same way Courses.jsx reads them. Three answers, three
                controls: a picker once the list is in, and a typed course code
                when there is nothing to pick from, so neither an empty roster
                nor a failed call can strand someone who came here to write an
                examination. `id="neCourse"` is on whichever control is live,
                and the <label> only claims it once one exists. */}
            <FormField label="Course" id={loadingCourses ? undefined : 'neCourse'}>
              {loadingCourses ? (
                <p role="status" style={{
                  fontFamily: fontBody, fontStyle: 'italic', fontSize: '.9375rem',
                  color: 'var(--dim)', margin: '8px 0 0',
                }}>Loading your courses…</p>
              ) : courses.length ? (
                <SelectInput
                  id="neCourse"
                  value={selectedCourse} onChange={setCourse}
                  options={courses.map(c => ({ value: courseKey(c), label: c.code ? `${c.code} · ${c.name}` : c.name }))}
                />
              ) : (
                <>
                  <TextInput
                    id="neCourse"
                    value={course} onChange={setCourse}
                    placeholder="PHIL 401"
                  />
                  <p role="status" style={{
                    fontFamily: fontBody, fontSize: '.9375rem',
                    color: 'var(--dim)', margin: '2px 0 0',
                  }}>
                    {coursesFailed
                      ? 'Your courses could not be loaded just now. Type the course code to carry on — the collection will still be saved.'
                      : 'No courses yet. Type a code to carry on, or '}
                    {!coursesFailed && (
                      <button onClick={() => onNavigate('courses')} style={{
                        fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--gold-2)',
                        background: 'none', border: 'none', padding: 0,
                        cursor: 'pointer', textDecoration: 'underline',
                      }}>add one on the Courses screen →</button>
                    )}
                  </p>
                </>
              )}
            </FormField>
          </div>
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── Section II: Constraints ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 20 }}>II. Time & Length</MetaLabel>
          <div className="bb-ne-grid" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 28 }}>
            <FormField label="Duration" hint={timed ? 'minutes' : 'untimed'} id="neDuration">
              {timed
                ? <NumberInput id="neDuration" value={duration} onChange={setDuration} placeholder="90" min={10} />
                : <p style={{ fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--dim)', margin: '8px 0 0' }}>No time limit</p>}
            </FormField>
            <FormField label="Minimum Words" hint="optional" id="neMinWords">
              <NumberInput id="neMinWords" value={minWords} onChange={setMinWords} placeholder="None" />
            </FormField>
            <FormField label="Maximum Words" hint="optional" id="neMaxWords">
              <NumberInput id="neMaxWords" value={maxWords} onChange={setMaxWords} placeholder="None" />
            </FormField>
          </div>
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── Section III: Prompts ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 20 }}>III. Prompts</MetaLabel>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
            {prompts.map((prompt, i) => (
              <div key={i}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 7 }}>
                  <MetaLabel htmlFor={`nePrompt${i}`}>Question {romanNumeral(i + 1)}</MetaLabel>
                  {prompts.length > 1 && (
                    <button onClick={() => removePrompt(i)} style={{
                      fontFamily: fontMono, fontSize: '.75rem', letterSpacing: '0.15em',
                      textTransform: 'uppercase', color: 'rgba(196,122,107,0.7)',
                      background: 'none', border: 'none', cursor: 'pointer',
                    }}>Remove</button>
                  )}
                </div>
                <textarea
                  id={`nePrompt${i}`}
                  value={prompt}
                  onChange={e => updatePrompt(i, e.target.value)}
                  placeholder="Write the question here…"
                  maxLength={8000}
                  rows={4}
                  style={{
                    ...fieldBase,
                    borderBottom: 'none',
                    border: '1px solid rgba(201,160,40,0.28)',
                    padding: '14px 16px',
                    resize: 'vertical',
                    lineHeight: 1.65,
                    minHeight: 100,
                  }}
                />
              </div>
            ))}
            {prompts.length < MAX_QUESTIONS && (
              <button onClick={addPrompt} style={{
                fontFamily: fontBody, fontStyle: 'italic', fontSize: '.9375rem',
                color: 'var(--gold-2)', background: 'none', border: 'none',
                cursor: 'pointer', textAlign: 'left', padding: '4px 0',
                letterSpacing: '0.02em',
                opacity: 0.75, transition: 'opacity 0.25s',
              }}
                onMouseEnter={e => e.currentTarget.style.opacity = 1}
                onMouseLeave={e => e.currentTarget.style.opacity = 0.75}
              >+ Add another question</button>
            )}
          </div>
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── More options: everything past the basics, closed by default so the
            short form is the whole setup for most collections. Nothing here is
            hidden from the server: the defaults below are what is saved. ── */}
        <details id="neMore" className="bb-ne-more" style={{ marginBottom: 40 }}>
          <summary style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--gold-2)', cursor: 'pointer',
            marginBottom: 24,
          }}>More options</summary>

        {/* ── Collection type ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 8 }}>Collection Type</MetaLabel>
          <div className="bb-ne-grid" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28, marginTop: 12 }}>
            <FormField label="Where it is written" id="neSetting">
              <SelectInput id="neSetting" value={setting} onChange={chooseSetting} options={[
                { value: 'in_class', label: 'In class' },
                { value: 'take_home', label: 'Take-home' },
              ]} />
            </FormField>
            <FormField label="Size" hint="optional" id="neSize">
              <SelectInput id="neSize" value={size} onChange={chooseSize} options={[
                { value: '', label: 'Any length' },
                { value: 'small', label: `Small (${SMALLS_GREATS_CUTOFF.toLocaleString()} words or fewer)` },
                { value: 'great', label: `Great (over ${SMALLS_GREATS_CUTOFF.toLocaleString()} words)` },
              ]} />
            </FormField>
          </div>
          <div style={{ marginTop: 12 }}>
            <ToggleRow label="Timed" desc="Off: no time limit; the sitting stays open until the collection closes" value={timed} onChange={setTimed} />
          </div>
          {setting === 'take_home' && (
            <p style={{ fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--dim)', margin: '8px 0 0' }}>
              Take-home work is not supervised. It never counts as an in-class sample; you can approve a paper one at a
              time to extend a student's existing reference writing, and only if it is close to what is already there.
            </p>
          )}
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── Availability window ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 8 }}>Window</MetaLabel>
          <div className="bb-ne-grid" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28, marginTop: 12 }}>
            <FormField label="Opens" hint="optional · your local time" id="neOpens">
              <TextInput id="neOpens" type="datetime-local" value={opensAt} onChange={setOpensAt} />
            </FormField>
            <FormField label="Closes" hint="optional · your local time" id="neCloses">
              <TextInput id="neCloses" type="datetime-local" value={closesAt} onChange={setClosesAt} />
            </FormField>
          </div>
          <p style={{ fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--dim)', margin: '12px 0 0' }}>
            Students can start only while the collection is open. A sitting that starts
            near the closing time is shortened so it ends when the collection closes.
          </p>
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── Section IV: Lockdown ── */}
        <div style={{ marginBottom: 40 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 8 }}>Secure Lockdown</MetaLabel>
          <p style={{ fontFamily: fontBody, fontStyle: 'italic', fontSize: '.9375rem', color: 'var(--dim)', margin: '0 0 16px' }}>
            The conditions you switch on apply for the whole sitting, and students are told
            about them before they begin.
          </p>
          <div style={{ border: '1px solid rgba(201,160,40,0.28)', padding: '4px 20px', background: 'var(--navy-1)' }}>
            <ToggleRow label="No AI assistants"          desc="Students are told AI tools are not permitted (a browser cannot block other apps)" value={blockAI}  onChange={setBlockAI} />
            <GoldRule faint />
            <ToggleRow label="Full-screen, tabs watched" desc="Runs full-screen; leaving it or switching tabs is recorded for you" value={blockWeb} onChange={setBlockWeb} />
            <GoldRule faint />
            <ToggleRow label="Block copy & paste"        desc="Disables copy and paste in the answer box" value={blockCopy} onChange={setBlockCopy} />
          </div>
        </div>

        <GoldRule faint style={{ marginBottom: 36 }} />

        {/* ── Section V: Additional conditions ── */}
        <div style={{ marginBottom: 48 }}>
          <MetaLabel style={{ display: 'block', marginBottom: 8 }}>Additional Conditions</MetaLabel>
          <div>
            <GoldRule faint />
            <ToggleRow label="Allow spell check"    desc="Browser spell-check is permitted" value={spellChk}  onChange={setSpellChk} />
            <GoldRule faint />
            <ToggleRow label="Phone blocker"        desc="Prompt students to silence devices" value={phoneBlk} onChange={setPhoneBlk} />
            <GoldRule faint />
            <ToggleRow label="Phone parking" desc="Before beginning, each student scans a code on their own screen with their phone and puts it where you ask. You can let a student without a phone begin." value={phonePark} onChange={setPhonePark} />
            <GoldRule faint />
            {BB_API.hasOriginal() && (
              <>
                <ToggleRow label="Writing consistency (in testing)" desc="Lets you compare each exam with the student's past writing after it is sealed. Exams under 300 words will read Can't tell." value={aiDetect} onChange={setAiDetect} />
                <GoldRule faint />
              </>
            )}
          </div>
        </div>

        </details>

        {/* ── Submit ── */}
        <GoldRule double style={{ marginBottom: 28 }} />
        <div style={{ textAlign: 'right' }}><ErrorText>{saveError}</ErrorText></div>
        <div className="bb-ne-actions" style={{ display: 'flex', gap: 14, justifyContent: 'flex-end' }}>
          <BtnGhost onClick={() => handleSave(false)} disabled={!canSubmit || saving} style={{ padding: '11px 32px' }}>
            {saving ? 'Saving…' : 'Save as Draft'}
          </BtnGhost>
          <BtnPrimary onClick={() => handleSave(true)} disabled={!canSubmit || saving} style={{ padding: '11px 36px' }}>
            {saving ? 'Creating…' : 'Publish Collection'}
          </BtnPrimary>
        </div>
        {/* The one thing on this screen that says why both buttons are dead,
            and it was the least legible thing on it: a 40% tint
            composited to about 2:1 at 10px, under half of WCAG AA's 4.5:1. The
            shared dim colour clears it, and the size goes to 12.5px,
            which is the product-wide readability floor MetaLabel already
            documents and sets (components.jsx). Nothing else moves: same
            copy, same right-aligned position, same mono/uppercase treatment
            that keeps it subordinate to the buttons above it. */}
        {!canSubmit && (
          <p style={{
            textAlign: 'right', marginTop: 10,
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            color: 'var(--dim)', textTransform: 'uppercase',
          }}>Title and at least one prompt are required</p>
        )}
      </div>
    </div>
  );
}
