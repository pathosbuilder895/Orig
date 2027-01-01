import React from 'react';
import { BB, BB_API, BtnPrimary, TextSettingsButton, fontBody } from './components.jsx';
import {
  AuthShell, Badge, Btn, ErrorText, Field, LinkBtn, Notice, Page, Panel, Section, SubmitButton, Table, TextArea, when,
} from './forms.jsx';
import { examToConfig, takeSittingToResume } from './Exam.jsx';
import { clearFormDraft, loadFormDraft, saveFormDraft } from './form-drafts.jsx';
import { AppBar, MenuIcon, ORIGINAL_NAV_LABEL, avatarInitials } from './AppBar.jsx';
import { resumeOrHome } from './resume-location.jsx';

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK — Self-serve accounts
//  Teacher sign-up · Invite (set password) · Forgot password ·
//  Student home · Student submission · Account
// ════════════════════════════════════════════════════════════════
const { useState, useEffect } = React;

const MIN_PASSWORD = 8;
// Bumped whenever demo/legal/terms.html or privacy.html change materially;
// the server records the version a teacher accepted at signup or invitation.
export const TERMS_VERSION = '2026-10-01-draft';
// The server's refusal when an invited professor has not accepted the terms
// (original/routers/auth.py, _TERMS_REQUIRED).
const TERMS_REFUSAL = 'Please accept the terms of service and privacy policy.';

function passwordProblem(pw, confirm) {
  if (pw.length < MIN_PASSWORD) return `Use at least ${MIN_PASSWORD} characters.`;
  if (confirm !== undefined && pw !== confirm) return 'The two passwords do not match.';
  return '';
}

// Where a freshly signed-in account belongs.
export function homeFor(data) {
  return data && data.role === 'student' ? 'student-home' : 'dashboard';
}

const legalLink = { color: 'var(--gold-2)' };

export function LegalLinks() {
  return (
    <p style={{ textAlign: 'center', marginTop: 18, fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--dim)' }}>
      <a href="../legal/terms.html" target="_blank" rel="noopener" style={legalLink}>Terms</a>
      {' · '}
      <a href="../legal/privacy.html" target="_blank" rel="noopener" style={legalLink}>Privacy</a>
      {' · '}
      <a href="../legal/student-notice.html" target="_blank" rel="noopener" style={legalLink}>Student notice</a>
    </p>
  );
}

// The terms checkbox a teacher ticks at signup, and an invited professor
// ticks when setting their first password. A student's invitation asks them
// to read the student notice as well (`student`).
function TermsCheckbox({ id, checked, onChange, student = false }) {
  return (
    <label className="bb-check" style={{ marginBottom: 16 }}>
      <input id={id} type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} />
      {student ? (
        <span>I have read the <a href="../legal/student-notice.html" target="_blank" rel="noopener" style={legalLink}>student notice</a> and
          agree to the <a href="../legal/terms.html" target="_blank" rel="noopener" style={legalLink}>terms of service</a> and
          {' '}<a href="../legal/privacy.html" target="_blank" rel="noopener" style={legalLink}>privacy policy</a>.</span>
      ) : (
        <span>I agree to the <a href="../legal/terms.html" target="_blank" rel="noopener" style={legalLink}>terms of service</a> and
          {' '}<a href="../legal/privacy.html" target="_blank" rel="noopener" style={legalLink}>privacy policy</a>.</span>
      )}
    </label>
  );
}

// ─── Teacher sign-up ─────────────────────────────────────────────────────────
export function SignupScreen({ onNavigate }) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [pw, setPw] = useState('');
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    const problem = passwordProblem(pw);
    if (problem) { setError(problem); return; }
    if (!agree) { setError('Please accept the terms and privacy policy to create a workspace.'); return; }
    setError('');
    setBusy(true);
    try {
      const data = await BB_API.signup(name.trim(), email.trim(), pw, true);
      onNavigate(homeFor(data));
    } catch (err) {
      setError(err.message || 'Could not create the workspace.');
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Create a free workspace" onBack={() => onNavigate('landing')}
      footer={<>
        <p style={{ textAlign: 'center', marginTop: 20, fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)' }}>
          Already have an account? <LinkBtn onClick={() => onNavigate('login')}>Sign in</LinkBtn>
        </p>
        <LegalLinks />
      </>}>
      <form onSubmit={submit}>
        <Field id="bbSignupName" label="Your name" value={name} onChange={setName}
          placeholder="Dr. Ada Lovelace" autoComplete="name" required={false} />
        <Field id="bbSignupEmail" label="Email" type="email" value={email} onChange={setEmail}
          placeholder="you@school.edu" autoComplete="email" />
        <Field id="bbSignupPass" label="Password" type="password" value={pw} onChange={setPw}
          autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters.`} />
        <TermsCheckbox id="bbSignupTerms" checked={agree} onChange={setAgree} />
        <ErrorText>{error}</ErrorText>
        <SubmitButton busy={busy} busyLabel="Creating…">Create workspace</SubmitButton>
      </form>
      <p className="bb-hint" style={{ marginTop: 18 }}>
        Your workspace is private to you. You add your own students, and only you see their work.
      </p>
    </AuthShell>
  );
}

// ─── Invite / reset: set a password ──────────────────────────────────────────
function inviteTokenFromUrl() {
  try {
    const q = new URLSearchParams(window.location.search);
    return q.get('invite') || q.get('reset') || '';
  } catch (e) { return ''; }
}

// A professor's invitation link ends in &terms=1 (original/onboarding.py).
function inviteNeedsTermsFromUrl() {
  try { return new URLSearchParams(window.location.search).get('terms') === '1'; } catch (e) { return false; }
}

// What kind of link opened the set-password screen: a professor's invitation
// ('teacher', it ends in &terms=1), a password reset from the reset email
// ('reset', ?reset=), or a student's invitation from a course roster
// ('student', every other ?invite= link).
export function inviteKind(search) {
  try {
    const q = new URLSearchParams(search || '');
    if (q.get('terms') === '1') return 'teacher';
    if (q.has('reset') && !q.has('invite')) return 'reset';
    return 'student';
  } catch (e) { return 'student'; }
}

// The server gives one answer for every link it will not take (unknown,
// expired, voided or already used), so the route cannot be used to probe
// tokens (original/routers/auth.py). The screen says what to do next instead.
const LINK_REFUSED = /invalid, expired, or already used/i;
// No lifetime is quoted: an invite lasts 14 days (or until replaced, with
// INVITE_NO_EXPIRY), a password reset link a day (original/invites.py).
export const INVITE_LINK_USED = 'This link has already been used, or it has expired. Each link works only once. '
  + 'If you have already set your password, sign in with your email and password. If not, ask your teacher for a new link.';
// A teacher's own invitation or reset link was not sent by a teacher.
export const INVITE_LINK_USED_STAFF = 'This link has already been used, or it has expired. Each link works only once. '
  + 'If you have already set your password, sign in with your email and password. If not, use “Forgot your password?” on the sign-in page, '
  + 'or ask the person who invited you for a new link.';
export const INVITE_LINK_MISSING = 'This link is incomplete, so it cannot be used. Please open the whole link from your invitation, '
  + 'or ask your teacher for a new one. If you have already set your password, sign in instead.';

// What the set-password screen says when the server refuses a link of this kind.
export function inviteErrorText(message, kind = 'student') {
  if (LINK_REFUSED.test(String(message || ''))) return kind === 'student' ? INVITE_LINK_USED : INVITE_LINK_USED_STAFF;
  return message || 'This link could not be used. Ask your teacher for a new one, or use “Forgot your password?” on the sign-in page.';
}

function clearInviteFromUrl() {
  try {
    const url = new URL(window.location.href);
    url.searchParams.delete('invite');
    url.searchParams.delete('reset');
    url.searchParams.delete('terms');
    window.history.replaceState(null, '', url.pathname + (url.search || '') + url.hash);
  } catch (e) {}
}

// Leave the set-password screen for the sign-in page, dropping the link's
// code from the address bar so the sign-in page does not reopen this one.
function toSignIn(onNavigate) {
  clearInviteFromUrl();
  onNavigate('login');
}

export function InviteScreen({ onNavigate }) {
  const [token] = useState(inviteTokenFromUrl);
  const [kind] = useState(() => inviteKind(window.location.search));
  const [pw, setPw] = useState('');
  const [confirm, setConfirm] = useState('');
  // Shown for a professor's invitation, or once the server asks for it (a
  // link that lost its terms=1, or a reset link before the first password).
  const [needTerms, setNeedTerms] = useState(inviteNeedsTermsFromUrl);
  // A student's invitation asks them to read the student notice and accept
  // the terms before their first sign-in. The server records a teacher's
  // acceptance (original/routers/auth.py); for a student this step is the
  // screen's own, and the request carries accept_terms like a teacher's.
  const studentTerms = kind === 'student' && !needTerms;
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // The link itself cannot be used (no code, or the server refused it): the
  // form gives way to what to do next.
  const [linkDead, setLinkDead] = useState(!token);

  async function submit(e) {
    e.preventDefault();
    if (busy || !token) return;
    const problem = passwordProblem(pw, confirm);
    if (problem) { setError(problem); return; }
    if ((needTerms || studentTerms) && !agree) {
      setError(studentTerms
        ? 'Please tick the box to say you have read the student notice and accept the terms.'
        : 'Please accept the terms and privacy policy to continue.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      const data = await BB_API.redeemInvite(token, pw, (needTerms || studentTerms) && agree);
      // The link's code leaves the address bar before anything is saved.
      clearInviteFromUrl();
      await resumeOrHome(onNavigate, homeFor(data), { openExam: openStudentExam });
    } catch (err) {
      if (err.message === TERMS_REFUSAL) setNeedTerms(true);
      if (LINK_REFUSED.test(err.message || '')) setLinkDead(true);
      setError(inviteErrorText(err.message, kind));
      setBusy(false);
    }
  }

  const title = kind === 'reset' ? 'Choose a new password' : 'Set your password';
  const signInLine = (
    <p style={{ textAlign: 'center', marginTop: 20, fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)' }}>
      Already set your password? <LinkBtn onClick={() => toSignIn(onNavigate)}>Sign in</LinkBtn>
    </p>
  );

  if (linkDead) {
    return (
      <AuthShell title={title} footer={<LegalLinks />}>
        <p role="alert" className="bb-error" style={{ marginTop: 0 }}>{token ? (error || INVITE_LINK_USED) : INVITE_LINK_MISSING}</p>
        <BtnPrimary full onClick={() => toSignIn(onNavigate)} style={{ padding: '14px 0', fontSize: '1.0625rem' }}>Go to sign in</BtnPrimary>
        <p className="bb-hint" style={{ marginTop: 16 }}>
          {kind === 'student'
            ? 'Forgot your password? Use “Forgot your password?” on the sign-in page, or ask your teacher for a new link.'
            : 'Forgot your password? Use “Forgot your password?” on the sign-in page.'}
        </p>
      </AuthShell>
    );
  }

  // A teacher opening a student's link in their own browser (alpha bug
  // 2026-10-20): setting the password signs the teacher out of this browser,
  // in every tab. Say so before they do it.
  const staffHere = kind === 'student' && BB_API.isAuthed();
  return (
    <AuthShell title={title} footer={<>{signInLine}<LegalLinks /></>}>
      {staffHere && (
        <p role="note" data-testid="invite-signs-out-teacher" className="bb-error" style={{ marginTop: 0 }}>
          This browser is signed in as {BB_API.identity().email || 'a teacher'}. Setting this student's password signs that account out here, in every tab.
          To try the student side yourself, open this link in a private (incognito) window or a different browser.
        </p>
      )}
      <p style={{ fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)', margin: '0 0 20px', lineHeight: 1.55 }}>
        {kind === 'reset'
          ? 'Choose a new password for your Collections account. Your old password stops working once you save.'
          : 'Choose a password for your Collections account. You will use it with your email address to sign in from now on.'}
      </p>
      <form onSubmit={submit}>
        <Field id="bbInvitePass" label="New password" type="password" value={pw} onChange={setPw}
          autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters.`} />
        <Field id="bbInviteConfirm" label="Confirm password" type="password" value={confirm}
          onChange={setConfirm} autoComplete="new-password" />
        {(needTerms || studentTerms) && (
          <TermsCheckbox id="bbInviteTerms" checked={agree} onChange={setAgree} student={studentTerms} />
        )}
        <ErrorText>{error}</ErrorText>
        <SubmitButton busy={busy} busyLabel="Saving…">Save and continue</SubmitButton>
      </form>
    </AuthShell>
  );
}

// ─── Course sign-up link (?join=): make your own account ─────────────────────
// A teacher can turn on one forwardable link per course. Anyone who opens it
// creates their own student account here (name, email, password, and the
// student notice) and lands on that course. It never sets a password on an
// account that already has one: that person signs in and opens the link again.
// An email the teacher already added uses its personal invite link instead.
function joinTokenFromUrl() {
  try { return new URLSearchParams(window.location.search).get('join') || ''; } catch (e) { return ''; }
}

function clearJoinFromUrl() {
  try {
    const url = new URL(window.location.href);
    url.searchParams.delete('join');
    window.history.replaceState(null, '', url.pathname + (url.search || '') + url.hash);
  } catch (e) {}
}

export const JOIN_LINK_MISSING = 'This sign-up link is incomplete, so it cannot be used. Please open the whole link your teacher sent, or ask them for it again.';

export function JoinScreen({ onNavigate }) {
  const [token] = useState(joinTokenFromUrl);
  const [info, setInfo] = useState(null);
  const [dead, setDead] = useState(token ? '' : JOIN_LINK_MISSING);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [pw, setPw] = useState('');
  const [confirm, setConfirm] = useState('');
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // The email already has an account: sign in, then open the link again.
  const [hasAccount, setHasAccount] = useState(false);
  const signedInStudent = BB_API.isStudentAccount();
  const staffHere = !signedInStudent && BB_API.isAuthed();

  useEffect(() => {
    if (!token) return;
    BB_API.joinInfo(token).then(setInfo).catch(err => setDead(err.message || JOIN_LINK_MISSING));
  }, []);

  function toSignIn() { clearJoinFromUrl(); onNavigate('login'); }

  async function finish(data) {
    clearJoinFromUrl();
    await resumeOrHome(onNavigate, homeFor(data || { role: 'student' }), { openExam: openStudentExam });
  }

  async function joinSignedIn() {
    if (busy) return;
    setBusy(true); setError('');
    try { await BB_API.meJoin(token); await finish(); }
    catch (err) { setError(err.message || 'Could not join this course.'); setBusy(false); }
  }

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    if (!name.trim()) { setError('Please enter your name.'); return; }
    const problem = passwordProblem(pw, confirm);
    if (problem) { setError(problem); return; }
    if (!agree) { setError('Please tick the box to say you have read the student notice and accept the terms.'); return; }
    setError(''); setHasAccount(false);
    setBusy(true);
    try {
      const data = await BB_API.joinSignup(token, name.trim(), email.trim(), pw, true);
      await finish(data);
    } catch (err) {
      // Only an account with a password can sign in; an invited one uses its own invite link.
      if (err.status === 409 && /sign in/i.test(err.message || '')) setHasAccount(true);
      if (err.status === 400) setDead(err.message);
      setError(err.message || 'Could not create your account.');
      setBusy(false);
    }
  }

  const courseLine = info
    ? `${info.course_name || 'this course'}${info.course_code ? ` (${info.course_code})` : ''}${info.teacher_name ? `, with ${info.teacher_name}` : ''}`
    : '';

  if (dead) {
    return (
      <AuthShell title="Join a course" footer={<LegalLinks />}>
        <p role="alert" className="bb-error" style={{ marginTop: 0 }}>{dead}</p>
        <BtnPrimary full onClick={toSignIn} style={{ padding: '14px 0', fontSize: '1.0625rem' }}>Go to sign in</BtnPrimary>
      </AuthShell>
    );
  }
  if (!info) {
    return <AuthShell title="Join a course" footer={<LegalLinks />}><p className="bb-hint">Opening the sign-up link…</p></AuthShell>;
  }

  if (signedInStudent) {
    return (
      <AuthShell title="Join a course" footer={<LegalLinks />}>
        <p data-testid="join-course" style={{ fontFamily: fontBody, fontSize: '1.0625rem', margin: '0 0 12px', lineHeight: 1.55 }}>{courseLine}</p>
        <p style={{ fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)', margin: '0 0 20px', lineHeight: 1.55 }}>
          You are signed in as {BB_API.identity().email || 'a student'}. Join this course with that account?
        </p>
        <ErrorText>{error}</ErrorText>
        <BtnPrimary full onClick={joinSignedIn} disabled={busy} style={{ padding: '14px 0', fontSize: '1.0625rem' }}>{busy ? 'Joining…' : 'Join this course'}</BtnPrimary>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Join a course" footer={<>
      <p style={{ textAlign: 'center', marginTop: 20, fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)' }}>
        Already have an account? <LinkBtn onClick={toSignIn}>Sign in</LinkBtn>, then open this link again.
      </p>
      <LegalLinks />
    </>}>
      {staffHere && (
        <p role="note" data-testid="join-signs-out-teacher" className="bb-error" style={{ marginTop: 0 }}>
          This browser is signed in as {BB_API.identity().email || 'a teacher'}. Creating a student account here signs that account out, in every tab.
          To try the student side yourself, open this link in a private (incognito) window or a different browser.
        </p>
      )}
      <p data-testid="join-course" style={{ fontFamily: fontBody, fontSize: '1.0625rem', margin: '0 0 8px', lineHeight: 1.55 }}>{courseLine}</p>
      <p style={{ fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)', margin: '0 0 20px', lineHeight: 1.55 }}>
        Create your Collections account to join this course. You will use your email and password to sign in from now on.
        Please read the student notice first: it says what Collections keeps and who sees your work.
      </p>
      <form onSubmit={submit}>
        <Field id="bbJoinName" label="Your name" value={name} onChange={setName} autoComplete="name" />
        <Field id="bbJoinEmail" label="Email" type="email" value={email} onChange={setEmail}
          placeholder="you@school.edu" autoComplete="email" />
        <Field id="bbJoinPass" label="Password" type="password" value={pw} onChange={setPw}
          autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters.`} />
        <Field id="bbJoinConfirm" label="Confirm password" type="password" value={confirm}
          onChange={setConfirm} autoComplete="new-password" />
        <TermsCheckbox id="bbJoinTerms" checked={agree} onChange={setAgree} student />
        <ErrorText>{error}</ErrorText>
        {hasAccount && (
          <BtnPrimary full onClick={toSignIn} style={{ padding: '12px 0', fontSize: '1rem', marginBottom: 12 }}>Go to sign in</BtnPrimary>
        )}
        <SubmitButton busy={busy} busyLabel="Creating…">Create account and join</SubmitButton>
      </form>
    </AuthShell>
  );
}

// ─── Join a course by class code ─────────────────────────────────────────────
// A course's class code link is /bluebook/?class=<code> (original/routers/
// course_join.py); the sign-in page's "join with a class code" opens this
// screen without one, and the student types it. A course sign-up link
// (?join=, JoinScreen above) is a separate way in and is unchanged.
export function classCodeFromUrl(search) {
  try { return new URLSearchParams(search || '').get('class') || ''; } catch (e) { return ''; }
}

function clearClassCodeFromUrl() {
  try {
    const url = new URL(window.location.href);
    url.searchParams.delete('class');
    window.history.replaceState(null, '', url.pathname + (url.search || '') + url.hash);
  } catch (e) {}
}

// What the screen says about a course, before the student types anything.
export function classCodeIntro(course) {
  const label = course.course_code ? `${course.course_name} (${course.course_code})` : course.course_name;
  return `Create your Original Collections account to join ${label}. `
    + 'Already have a Collections account? Use the same email and the password you already have.';
}
export const CLASS_CODE_APPROVAL_NOTE = 'Your teacher approves each new student. You can sign in straight away, '
  + 'and the course appears here once you are approved.';

export function ClassCodeScreen({ onNavigate }) {
  const [code, setCode] = useState(() => classCodeFromUrl(window.location.search));
  const [course, setCourse] = useState(null);   // what the code names, once checked
  const [checking, setChecking] = useState(() => !!classCodeFromUrl(window.location.search));
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [pw, setPw] = useState('');
  const [confirm, setConfirm] = useState('');
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function check(c) {
    setChecking(true); setError('');
    try { setCourse(await BB_API.classCodeInfo(String(c || '').trim())); }
    catch (err) { setCourse(null); setError(err.message || 'This join link or code isn’t working. Ask your teacher for a new link.'); }
    setChecking(false);
  }
  useEffect(() => { if (code) check(code); }, []);

  async function submit(e) {
    e.preventDefault();
    if (busy || !course) return;
    const problem = passwordProblem(pw, confirm);
    if (problem) { setError(problem); return; }
    const domain = course.allowed_domain;
    if (domain && !email.trim().toLowerCase().endsWith('@' + domain)) {
      setError(`This course only accepts email addresses ending in @${domain}.`);
      return;
    }
    if (!agree) { setError('Please tick the box to say you have read the student notice and accept the terms.'); return; }
    setError('');
    setBusy(true);
    try {
      await BB_API.classCodeJoin(course.code, name.trim(), email.trim(), pw, true);
      clearClassCodeFromUrl();
      onNavigate('student-home');
    } catch (err) {
      setError(err.message || 'We could not add you to the course. Please try again.');
      setBusy(false);
    }
  }

  const footer = (
    <>
      <p style={{ textAlign: 'center', marginTop: 20, fontFamily: fontBody, fontSize: 16, color: BB.fade }}>
        Already joined? <LinkBtn onClick={() => { clearClassCodeFromUrl(); onNavigate('login'); }}>Sign in</LinkBtn>
      </p>
      <LegalLinks />
    </>
  );

  if (!course) {
    return (
      <AuthShell title="Join a course" onBack={() => { clearClassCodeFromUrl(); onNavigate('login'); }} footer={footer}>
        <form onSubmit={e => { e.preventDefault(); if (!checking && code.trim()) check(code); }}>
          <p style={{ fontFamily: fontBody, fontSize: 16, color: BB.fade, margin: '0 0 20px', lineHeight: 1.55 }}>
            Enter the class code your teacher gave you. It has six letters and numbers.
          </p>
          <Field id="bbClassCodeEntry" label="Class code" value={code} onChange={setCode} placeholder="K7QW3X"
            autoComplete="off" autoCapitalize="characters" spellCheck={false} />
          <ErrorText>{error}</ErrorText>
          <SubmitButton busy={checking} busyLabel="Checking…">Continue</SubmitButton>
        </form>
      </AuthShell>
    );
  }

  // A teacher opening a join link in their own browser: joining signs the
  // teacher out of this browser, as setting a student's password does.
  const staffHere = BB_API.isAuthed();
  return (
    <AuthShell title={`Join ${course.course_name}`} footer={footer}>
      {staffHere && (
        <p role="note" data-testid="class-code-signs-out-teacher" className="bb-error" style={{ marginTop: 0 }}>
          This browser is signed in as {BB_API.identity().email || 'a teacher'}. Joining as a student signs that account out here, in every tab.
          To try the student side yourself, open this link in a private (incognito) window or a different browser.
        </p>
      )}
      <p style={{ fontFamily: fontBody, fontSize: 16, color: BB.fade, margin: '0 0 12px', lineHeight: 1.55 }}>{classCodeIntro(course)}</p>
      {course.require_approval && <p className="bb-hint" style={{ margin: '0 0 16px' }}>{CLASS_CODE_APPROVAL_NOTE}</p>}
      <form onSubmit={submit}>
        <Field id="bbClassCodeName" label="Your name" value={name} onChange={setName} autoComplete="name" />
        <Field id="bbClassCodeEmail" label="Email" type="email" value={email} onChange={setEmail} autoComplete="email"
          placeholder={course.allowed_domain ? `you@${course.allowed_domain}` : 'you@school.edu'}
          hint={course.allowed_domain ? `Use your @${course.allowed_domain} email address.` : undefined} />
        <Field id="bbClassCodePass" label="Password" type="password" value={pw} onChange={setPw}
          autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters. If you already have an account, your current password.`} />
        <Field id="bbClassCodeConfirm" label="Confirm password" type="password" value={confirm} onChange={setConfirm} autoComplete="new-password" />
        <TermsCheckbox id="bbClassCodeTerms" checked={agree} onChange={setAgree} student />
        <ErrorText>{error}</ErrorText>
        <SubmitButton busy={busy} busyLabel="Joining…">Join course</SubmitButton>
      </form>
      <p className="bb-hint" style={{ marginTop: 16 }}>
        Wrong course? <LinkBtn onClick={() => { setCourse(null); setError(''); }}>Use a different code</LinkBtn>
      </p>
    </AuthShell>
  );
}

// ─── Forgot password ─────────────────────────────────────────────────────────
export function ForgotPasswordScreen({ onNavigate }) {
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState('');
  const [error, setError] = useState('');

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setError('');
    try {
      const r = await BB_API.requestPasswordReset(email.trim());
      setDone(r && r.mail === false
        ? 'Password reset emails are not available here yet. Students: please ask your teacher for a new link. Teachers: please contact support.'
        : 'If that address has a Collections account, a reset link is on its way. Check your inbox and spam folder.');
    } catch (err) { setError(err.message || 'We could not send the reset email just now. Please try again in a few minutes.'); }
    setBusy(false);
  }

  return (
    <AuthShell title="Reset your password" onBack={() => onNavigate('login')} footer={<LegalLinks />}>
      {done ? <Notice>{done}</Notice> : (
        <form onSubmit={submit}>
          <Field id="bbForgotEmail" label="Email" type="email" value={email} onChange={setEmail}
            placeholder="you@school.edu" autoComplete="email" />
          <ErrorText>{error}</ErrorText>
          <SubmitButton busy={busy} busyLabel="Sending…">Email me a reset link</SubmitButton>
        </form>
      )}
      <p className="bb-hint" style={{ marginTop: 16 }}>Students can also ask their teacher for a new link.</p>
    </AuthShell>
  );
}

// ─── Change password (any signed-in account) ─────────────────────────────────
export function PasswordForm() {
  const [current, setCurrent] = useState('');
  const [pw, setPw] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState('');

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    const problem = passwordProblem(pw, confirm);
    if (problem) { setError(problem); return; }
    setError(''); setDone(''); setBusy(true);
    try {
      await BB_API.changePassword(current, pw);
      setCurrent(''); setPw(''); setConfirm('');
      setDone('Password changed.');
    } catch (err) {
      setError(err.message || 'Your password was not changed. Please try again.');
    }
    setBusy(false);
  }

  return (
    <form onSubmit={submit} style={{ maxWidth: 420 }}>
      <Field id="bbPwCurrent" label="Current password" type="password" value={current}
        onChange={setCurrent} autoComplete="current-password" />
      <Field id="bbPwNew" label="New password" type="password" value={pw} onChange={setPw}
        autoComplete="new-password" hint={`At least ${MIN_PASSWORD} characters.`} />
      <Field id="bbPwConfirm" label="Confirm new password" type="password" value={confirm}
        onChange={setConfirm} autoComplete="new-password" />
      <ErrorText>{error}</ErrorText>
      <Notice>{done}</Notice>
      <Btn primary type="submit" disabled={busy}>{busy ? 'Saving…' : 'Change password'}</Btn>
    </form>
  );
}

// Settings › Text: the same panel as the Aa button, kept on this account.
export function TextSettingsPanel() {
  return (
    <Panel>
      <h2>Text</h2>
      <p className="bb-meta" style={{ marginBottom: '.8rem' }}>Choose a font and text size. Every page changes at once, on this device and wherever you sign in. Your writing itself is never changed.</p>
      <TextSettingsButton />
    </Panel>
  );
}

export function AccountScreen() {
  const id = BB_API.identity();
  return (
    <Page eyebrow="Account" title={id.name || 'Your account'} meta={id.email}>
      <Panel><h2>Change password</h2><PasswordForm /></Panel>
      <TextSettingsPanel />
    </Page>
  );
}

// ─── Student shell ───────────────────────────────────────────────────────────
// The two Original pages a student can open: their own voice and a piece of
// their writing compared with it. They are offered only when the student's
// workspace holds Original (BB_API.hasOriginal: the products sign-in stored,
// refreshed by every student-home load), and a Bluebook-only workspace sees
// the shell it always had. The pages check the session themselves.
export const STUDENT_ORIGINAL_LINKS = [['../original/voice.html', 'My voice'], ['../original/my-work.html', 'My work']];
// Not offered to students in this pilot phase, even where the workspace holds
// Original: "My work" shows Original's reading of a pasted piece, and during
// the pilot a student never sees a comparison of their writing (NORTH_STAR
// "Not doing now" defers the "My Voice" pages). The pages themselves are
// unchanged; set this to true to offer them again.
export const SHOW_STUDENT_ORIGINAL_PAGES = false;

export function StudentShell({ onNavigate, active, children }) {
  const id = BB_API.identity();
  const studentOriginalLinks = SHOW_STUDENT_ORIGINAL_PAGES && BB_API.hasOriginal() ? STUDENT_ORIGINAL_LINKS : [];
  // The shared bar (AppBar.jsx): a student is offered the Original side of the
  // switch only where the shell used to offer Original's pages (none in the pilot).
  const original = studentOriginalLinks.length
    ? { href: studentOriginalLinks[0][0], label: ORIGINAL_NAV_LABEL, title: 'Original is in its testing phase and is not yet validated on real student writing.' }
    : null;
  return (
    <div className="bb-student">
      <AppBar
        sticky
        navLabel="Student navigation"
        pills={[{ key: 'student-home', label: 'My collections', current: active === 'student-home', icon: <MenuIcon name="book" />, onClick: () => onNavigate('student-home') }]}
        original={original}
        account={{ current: active === 'student-account', onClick: () => onNavigate('student-account') }}
        guideFor="student"
        onSignOut={() => { BB_API.logout(); onNavigate('landing'); }}
        name={id.name}
        sub="Student"
        initials={avatarInitials(id.name, 'S')}
      />
      <main className="bb-student-body">
        {id.name && <p className="sr-only" style={{ position: 'absolute', left: -9999 }}>Signed in as {id.name}</p>}
        {children}
      </main>
    </div>
  );
}

function examWindowText(e) {
  if (e.submitted) return e.results_released ? 'Results released' : 'Submitted';
  if (e.state === 'upcoming') return `Opens ${when(e.opens_at)}`;
  if (e.state === 'open' && e.closes_at) return `Closes ${when(e.closes_at)}`;
  if (e.state === 'closed' && e.closes_at) return `Closed ${when(e.closes_at)}`;
  return e.state === 'open' ? 'Open now' : '';
}

// Load the stored exam (questions, timing, conditions) into the shared slot
// the briefing and exam screens read, then enter the briefing.
export async function openStudentExam(examId, onNavigate) {
  const detail = await BB_API.myExam(examId);
  const id = BB_API.identity();
  // The signed-in student's own name and email label the sitting, so the
  // teacher sees who submitted it rather than "Candidate".
  window.BB_EXAM_CONFIG = examToConfig(detail, {
    viaDashboard: true,
    candidate: id.name || id.email || '',
    candidateEmail: id.email || '',
  });
  onNavigate('briefing');
}

// The order a student's exams are listed in: a sitting in progress first,
// then open, upcoming and closed exams, then what they have submitted. The
// server lists exams newest first; inside each group the oldest comes first,
// so the first exam a teacher set ("Practice prompt 1") sits above the next.
const EXAM_STATE_ORDER = { open: 0, upcoming: 1, closed: 2 };
export function sortStudentExams(exams) {
  const rank = e => [
    e.submitted ? 1 : 0,
    e.session && !e.submitted ? 0 : 1,
    EXAM_STATE_ORDER[e.state] ?? 3,
  ];
  return (exams || []).map((e, i) => ({ e, i })).sort((a, b) => {
    const ra = rank(a.e), rb = rank(b.e);
    for (let k = 0; k < ra.length; k++) if (ra[k] !== rb[k]) return ra[k] - rb[k];
    return b.i - a.i;
  }).map(x => x.e);
}

// What a student is told when one of their own requests fails: plain words
// for "not there" and "not yours", the fallback for anything the server did
// not explain, and never a bare "exam not found".
function bbStudentError(err, fallback) {
  const s = err && err.status;
  if (s === 404) return 'That is no longer available. Please check with your teacher.';
  if (s === 403) return 'That is not available to your account. Please check with your teacher.';
  if (s && s >= 500) return fallback;
  return (err && err.message) || fallback;
}

// "Share a past paper": a student sends their teacher writing they did
// before, as a file or pasted text. It waits for the teacher, who decides
// whether it is used as reference writing. The student sees titles and
// whether the teacher has reviewed them, never any reading of the paper.
export const PAST_PAPER_DRAFT = 'past-paper';
const PAPER_STATUS = { pending: 'waiting for review', approved: 'accepted', declined: 'not used' };
export function SharePastPaper() {
  const [enabled, setEnabled] = useState(false);
  const [papers, setPapers] = useState(null);
  const [file, setFile] = useState(null);
  // Typed text is kept on this browser for this student until it is sent
  // (form-drafts.jsx). A chosen file cannot be kept, only its fields.
  const [draft0] = useState(() => loadFormDraft(PAST_PAPER_DRAFT) || {});
  const [text, setText] = useState(draft0.text || '');
  const [title, setTitle] = useState(draft0.title || '');
  const [isSection, setIsSection] = useState(!!draft0.isSection);
  const [parent, setParent] = useState(draft0.parent || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const fileRef = React.useRef(null);

  useEffect(() => {
    let live = true;
    BB_API.myPapers().then(r => { if (live) { setEnabled(!!r.enabled); setPapers(r.papers || []); } })
      .catch(() => { if (live) setPapers([]); });
    return () => { live = false; };
  }, []);
  useEffect(() => {
    saveFormDraft(PAST_PAPER_DRAFT, { text, title, isSection, parent }, !text.trim() && !title.trim() && !parent.trim());
  }, [text, title, isSection, parent]);
  if (!enabled) return null;

  async function share(ev) {
    ev.preventDefault();
    setError(''); setNotice('');
    if (!file && !text.trim()) { setError('Choose a file or paste the text of your paper.'); return; }
    if (file && text.trim()) { setError('Choose a file or paste the text, not both.'); return; }
    if (isSection && !parent.trim()) { setError('Name the longer paper this section comes from.'); return; }
    const form = new FormData();
    if (file) form.append('file', file);
    if (text.trim()) form.append('text', text);
    form.append('title', title);
    if (isSection) { form.append('is_section', '1'); form.append('parent_title', parent); }
    setBusy(true);
    try {
      const r = await BB_API.sharePaper(form);
      setPapers(r.papers || []);
      setNotice(r.message || 'Received — your teacher will review it.');
      clearFormDraft(PAST_PAPER_DRAFT);
      setFile(null); setText(''); setTitle(''); setIsSection(false); setParent('');
      if (fileRef.current) fileRef.current.value = '';
    } catch (err) {
      setError(bbStudentError(err, 'We could not send that paper just now. Please try again.'));
    } finally { setBusy(false); }
  }

  const columns = [
    { key: 'title', label: 'Paper', lead: true, render: p => <>{p.title}{p.is_section && p.section_of ? <span className="sub">{`Section of ${p.section_of}`}</span> : null}</> },
    { key: 'shared_at', label: 'Shared', render: p => when(p.shared_at) },
    { key: 'status', label: 'Status', render: p => <Badge>{PAPER_STATUS[p.status] || PAPER_STATUS.pending}</Badge> },
  ];
  return (
    <Section title="Share a past paper">
      <Panel style={{ marginBottom: '1rem' }}>
        <p className="bb-meta" style={{ marginTop: 0 }}>
          Share writing you did yourself before this course, such as an old essay. Your teacher reviews each paper before it is used. Upload a PDF, Word (.docx) or text file, or paste the text.
        </p>
        <form onSubmit={share} aria-label="Share a past paper">
          <div className="bb-field">
            <label htmlFor="ppFile">File (PDF, DOCX or TXT)</label>
            <input id="ppFile" ref={fileRef} className="bb-input" type="file" accept=".pdf,.docx,.txt"
              onChange={e => setFile((e.target.files && e.target.files[0]) || null)} />
          </div>
          <TextArea id="ppText" label="Or paste the text" rows={6} value={text} onChange={setText} />
          <Field id="ppTitle" label="Title (optional)" value={title} onChange={setTitle} required={false} />
          <div className="bb-field">
            <label htmlFor="ppSection" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input id="ppSection" type="checkbox" checked={isSection} onChange={e => setIsSection(e.target.checked)} />
              This is a section of a longer paper
            </label>
          </div>
          {isSection && <Field id="ppParent" label="Title of the longer paper" value={parent} onChange={setParent} />}
          <ErrorText>{error}</ErrorText>
          <Notice>{notice}</Notice>
          <Btn primary type="submit" disabled={busy}>{busy ? 'Sending…' : 'Share paper'}</Btn>
        </form>
      </Panel>
      <Table columns={columns} rows={papers || []} rowKey={p => p.paper_id} caption="Papers you have shared"
        empty={papers === null ? 'Loading…' : 'No papers shared yet.'} />
    </Section>
  );
}

// What a student waiting for approval is told, or '' when they wait on nothing.
export function pendingNotice(pending) {
  const names = (pending || []).map(c => c.name || c.code).filter(Boolean);
  if (!names.length) return '';
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
  return `Waiting for your teacher to approve you for ${list}. `
    + `${names.length === 1 ? 'Its' : 'Their'} collections appear here once you are approved.`;
}

export function StudentHomeScreen({ onNavigate }) {
  const [me, setMe] = useState(null);
  const [exams, setExams] = useState(null);
  const [subs, setSubs] = useState([]);
  const [goals, setGoals] = useState([]);
  const [error, setError] = useState('');
  const [opening, setOpening] = useState('');

  useEffect(() => {
    let live = true;
    Promise.all([BB_API.me(), BB_API.myExams(), BB_API.myWork()])
      .then(([m, e, s]) => {
        if (!live) return;
        setMe(m); setExams(e); setSubs(s.submissions || []); setGoals(s.goals || []);
        const resume = takeSittingToResume(e);
        if (resume) open(resume);
      })
      .catch(err => {
        if (!live) return;
        if (err.status === 401 || /sign in|not authenticated/i.test(err.message || '')) {
          BB_API.logout(); onNavigate('login'); return;
        }
        setError(bbStudentError(err, 'We could not load your collections just now. Please refresh the page to try again.'));
        setExams([]);
      });
    return () => { live = false; };
  }, []);

  async function open(e) {
    setOpening(e.exam_id); setError('');
    try { await openStudentExam(e.exam_id, onNavigate); }
    catch (err) { setError(bbStudentError(err, 'We could not open that collection just now. Please try again.')); setOpening(''); }
  }

  const courses = (me && me.courses) || [];
  // Courses joined by link that wait for the teacher's approval.
  const pending = (me && me.pending_courses) || [];
  const waitingOnly = !courses.length && pending.length > 0;
  const loading = exams === null;
  const sorted = sortStudentExams(exams);

  const examColumns = [
    { key: 'title', label: 'Collection', lead: true, render: e => <>{e.title}<span className="sub">{[e.course, e.timed === false ? 'no time limit' : (e.duration ? `${e.duration} min` : null), e.setting === 'take_home' ? 'take-home' : null, e.questions_count > 1 ? `${e.questions_count} questions` : null].filter(Boolean).join(' · ')}</span></> },
    { key: 'state', label: 'Status', render: e => <Badge>{e.submitted ? 'submitted' : e.state}</Badge> },
    { key: 'when', label: 'When', render: e => examWindowText(e) || '—' },
    { key: 'go', label: 'Action', actions: true, render: e => {
      const canOpen = !e.submitted && (e.state === 'open' || e.session);
      return canOpen ? <Btn primary onClick={() => open(e)}>{opening === e.exam_id ? 'Opening…' : (e.session ? 'Resume' : 'Open')}</Btn> : null;
    } },
  ];
  const subColumns = [
    { key: 'exam', label: 'Collection', lead: true, render: s => s.exam || 'Collection' },
    { key: 'created_at', label: 'Submitted', render: s => when(s.created_at) },
    { key: 'words', label: 'Words', num: true },
    { key: 'mark', label: 'Mark', render: s => s.results_released ? (s.mark || 'Released') : 'Not yet released' },
    { key: 'read', label: 'Read', actions: true, render: s => <LinkBtn onClick={() => { window.BB_VIEW_SUBMISSION = s.id; onNavigate('student-submission'); }}>Read →</LinkBtn> },
  ];

  return (
    <StudentShell onNavigate={onNavigate} active="student-home">
      <Page eyebrow="Collections"
        title={me ? (me.name ? `Welcome, ${me.name}.` : 'Welcome.') : 'My collections'}
        meta={courses.length ? courses.map(c => c.code || c.name).join(' · ') : (loading ? 'Loading…' : (waitingOnly ? 'Waiting for your teacher to approve you.' : 'You are not in a course yet. Your teacher will add you.'))}>
        <ErrorText>{error}</ErrorText>
        <Notice>{pendingNotice(pending)}</Notice>
        <Section title="Collections">
          <Table columns={examColumns} rows={sorted} rowKey={e => e.exam_id} caption="Your collections"
            empty={loading ? 'Loading…' : (waitingOnly ? 'Your collections appear here once your teacher approves you.' : 'No collections yet. Your teacher will add them to your course.')} />
        </Section>
        <Section title="My submissions">
          <Table columns={subColumns} rows={subs} rowKey={s => s.id} caption="Your submissions" empty="Nothing submitted yet." />
        </Section>
        {goals.length > 0 && <Section title="What you’ve worked on this year">
          <ul className="bb-goals">
            {goals.map((g, i) => (
              <li key={i}>
                <p>{g.text}</p>
                <p className="bb-meta">{g.exam || 'Collection'}, {when(g.created_at)}. {g.answer ? `Your teacher said: ${GOAL_SAID[g.answer]}.` : 'Try it in your next collection.'}</p>
              </li>
            ))}
          </ul>
        </Section>}
        {!waitingOnly && <SharePastPaper />}
      </Page>
    </StudentShell>
  );
}

const GOAL_SAID = { yes: 'yes, it’s there', partly: 'partly', not_yet: 'not yet' };

// Each sentence with its place in the text, in the browser's own counting.
// Line breaks end a sentence too, so a heading or a poem's line is its own.
export function sentencesOf(text) {
  const out = [];
  const splitter = typeof Intl !== 'undefined' && Intl.Segmenter ? new Intl.Segmenter('en', { granularity: 'sentence' }) : null;
  for (const line of text.matchAll(/[^\n]+/g)) {
    const pieces = splitter ? [...splitter.segment(line[0])].map(s => [s.index, s.segment]) : [[0, line[0]]];
    for (const [at, piece] of pieces) {
      const words = piece.trim();
      if (!words) continue;
      const start = line.index + at + piece.indexOf(words);
      out.push({ start, end: start + words.length, text: words });
    }
  }
  return out;
}

// "Next time", after handing in: the student points at the sentence where
// they tried the one thing they were asked for. Optional; changes nothing sealed.
export function GoalTried({ sub, onSaved }) {
  const { goal } = sub;
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const parts = sub.answers && sub.answers.length ? sub.answers : [sub.text || ''];
  const chosen = goal.tried && (parts[goal.tried.part] || '').slice(goal.tried.start, goal.tried.end);
  async function save(where) {
    setBusy(true); setError('');
    try { onSaved(await BB_API.saveTried(sub.id, where)); setChoosing(false); }
    catch (err) { setError(bbStudentError(err, 'We could not save that just now. Please try again.')); }
    setBusy(false);
  }
  return (
    <Panel style={{ marginBottom: '1.5rem' }}>
      <h2>Your one thing to try</h2>
      <blockquote className="bb-goal">{goal.text}</blockquote>
      <p className="bb-meta">{goal.exam ? `Your teacher asked for this on “${goal.exam}”.` : 'Your teacher asked for this.'}</p>
      {chosen && <><p className="bb-goal-label">Where you tried it</p><p className="bb-chosen">{chosen}</p></>}
      {goal.answer && <p className="bb-goal-said">Your teacher said: {GOAL_SAID[goal.answer]}.</p>}
      <ErrorText>{error}</ErrorText>
      {goal.open && !choosing && (
        <div className="bb-goal-answer">
          <Btn primary={!chosen} onClick={() => setChoosing(true)}>{chosen ? 'Choose another sentence' : 'Show where you tried it'}</Btn>
          {chosen && <LinkBtn disabled={busy} onClick={() => save({})}>Take it back</LinkBtn>}
        </div>
      )}
      {goal.open && !chosen && !choosing && <p className="bb-hint" style={{ marginTop: '.7rem' }}>You can skip this. It doesn’t change your paper or your mark.</p>}
      {choosing && (
        <>
          <p id="bb-choose" className="bb-goal-label">Tap the sentence where you tried it.</p>
          <div className="bb-paper bb-sentences" role="group" aria-labelledby="bb-choose">
            {parts.map((text, part) => (
              <React.Fragment key={part}>
                {parts.length > 1 && <h3>Question {part + 1}</h3>}
                {sentencesOf(text).map(s => (
                  <button type="button" key={s.start} disabled={busy} onClick={() => save({ part, start: s.start, end: s.end })}>{s.text}</button>
                ))}
              </React.Fragment>
            ))}
          </div>
          <LinkBtn onClick={() => setChoosing(false)}>Not now</LinkBtn>
        </>
      )}
    </Panel>
  );
}

export function StudentSubmissionScreen({ onNavigate }) {
  const [sub, setSub] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const id = window.BB_VIEW_SUBMISSION;
    if (!id) { onNavigate('student-home'); return; }
    BB_API.mySubmission(id).then(setSub).catch(err => setError(bbStudentError(err, 'We could not load this submission just now. Please try again.')));
  }, []);
  const answers = sub && sub.answers && sub.answers.length ? sub.answers : null;
  return (
    <StudentShell onNavigate={onNavigate} active="student-home">
      <Page eyebrow="Your submission"
        title={sub ? (sub.exam || 'Submission') : 'Submission'}
        meta={sub ? `${when(sub.created_at)} · ${sub.words} words${sub.late ? ' · after the deadline' : ''}` : ''}
        actions={<Btn onClick={() => onNavigate('student-home')}>← My collections</Btn>}>
        <ErrorText>{error}</ErrorText>
        {sub && (
          <>
            <Panel style={{ marginBottom: '1.5rem' }}>
              <h2>Result</h2>
              {sub.results_released ? (
                <>
                  <p style={{ fontSize: '1.4rem', margin: '0 0 .5rem' }}>{sub.mark || 'No mark given'}</p>
                  {sub.feedback
                    ? <p style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{sub.feedback}</p>
                    : <p className="bb-meta">No written feedback.</p>}
                </>
              ) : <p className="bb-meta">Your teacher has not released results for this collection yet.</p>}
              {sub.next_goal && <><p className="bb-goal-label">One thing for next time</p><blockquote className="bb-goal">{sub.next_goal}</blockquote></>}
            </Panel>
            {sub.goal && <GoalTried sub={sub} onSaved={setSub} />}
            <div className="bb-paper" role="region" aria-label="Your paper" tabIndex={0}>
              {answers ? answers.map((a, i) => (
                <div key={i} className="bb-answer">
                  <h3>Question {i + 1}</h3>
                  <div>{a || <em>No answer.</em>}</div>
                </div>
              )) : (sub.text || 'The text of this submission is not available here.')}
            </div>
          </>
        )}
      </Page>
    </StudentShell>
  );
}

export function StudentAccountScreen({ onNavigate }) {
  const id = BB_API.identity();
  return (
    <StudentShell onNavigate={onNavigate} active="student-account">
      <Page eyebrow="Account" title={id.name || 'Your account'} meta={id.email}>
        <Panel><h2>Change password</h2><PasswordForm /></Panel>
        <TextSettingsPanel />
        <p className="bb-hint" style={{ marginTop: 20 }}>Forgot your password? Sign out and use “Forgot your password?” on the sign-in page, or ask your teacher for a new link.</p>
      </Page>
    </StudentShell>
  );
}
