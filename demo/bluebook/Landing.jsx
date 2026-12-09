import React from 'react';
import { BB, BB_API, BtnGhost, BtnPrimary, GoldRule, Logotype, MetaLabel, Ornament, Seal, fontBody, fontDisplay, fontMono } from './components.jsx';
import { homeFor, LegalLinks, openStudentExam } from './Account.jsx';
import { resumeOrHome } from './resume-location.jsx';
import { staffHomeRedirect } from './deep-link.jsx';

// "Explore the demo" opens the mock dashboard. It belongs on the public demo
// deploy only; on a real deploy it would show a visitor fabricated data.
function useIsDemoDeploy() {
  const [demo, setDemo] = React.useState(false);
  React.useEffect(() => {
    let live = true;
    BB_API.environment().then(env => { if (live) setDemo(env === 'demo'); });
    return () => { live = false; };
  }, []);
  return demo;
}

// Signup links show only once the deploy confirms signup is open.
function useSignupOpen() {
  const [open, setOpen] = React.useState(false);
  React.useEffect(() => {
    let live = true;
    BB_API.signupOpen().then(v => { if (live) setOpen(v); });
    return () => { live = false; };
  }, []);
  return open;
}

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK — Landing & Login Screens
// ════════════════════════════════════════════════════════════════
const { useState: useLState } = React;

// ─── Landing Screen ──────────────────────────────────────────────────────────
export function LandingScreen({ onNavigate }) {
  const signupOpen = useSignupOpen();
  return (
    <div className="bb-screen" style={{
      minHeight: '100vh', background: 'var(--navy)',
      display: 'flex', flexDirection: 'column',
      fontFamily: fontBody, color: 'var(--cream)',
    }}>
      {/* Nav */}
      <nav className="bb-land-nav" style={{
        position: 'fixed', top: 0, left: 0, right: 0, zIndex: 50,
        padding: '20px 48px',
        display: 'flex', alignItems: 'center', justifyContent: 'space-between',
        background: 'var(--navy)',
        borderBottom: '1px solid rgba(201,160,40,0.14)',
      }}>
        <Logotype size={22} />
        <div className="bb-land-navlinks" style={{ display: 'flex', alignItems: 'center', gap: 36 }}>
          <button onClick={() => onNavigate('login')} style={{
            fontFamily: fontBody, fontSize: '1rem', color: 'var(--dim)',
            background: 'none', border: 'none', cursor: 'pointer',
            letterSpacing: '0.03em', transition: 'color 0.3s',
          }}>Sign in</button>
          {signupOpen && (
            <button onClick={() => onNavigate('signup')} style={{
              fontFamily: fontBody, fontVariant: 'small-caps',
              letterSpacing: '0.12em', fontSize: '1rem',
              color: 'var(--gold-2)', background: 'none', border: 'none',
              borderBottom: '1px solid rgba(201,160,40,0.45)',
              paddingBottom: 2, cursor: 'pointer',
            }}>Start free →</button>
          )}
        </div>
      </nav>

      {/* Hero — bottom-anchored, title-page spirit */}
      <section className="bb-land-hero" style={{
        flex: 1, display: 'flex', flexDirection: 'column',
        justifyContent: 'flex-end', minHeight: '100vh',
        padding: '120px 48px 96px', position: 'relative',
      }}>
        <div className="bb-land-kicker" style={{ position: 'absolute', top: 80, left: 48, display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--gold-2)' }} />
          <MetaLabel>Written examinations, in the browser</MetaLabel>
        </div>
        <MetaLabel className="bb-land-folio" style={{ position: 'absolute', top: 80, right: 48 }}>01 / 04</MetaLabel>

        <div style={{ marginBottom: 48 }}>
          <h1 style={{
            fontFamily: fontDisplay, fontWeight: 300, fontStyle: 'normal',
            fontSize: 'clamp(3rem, 8vw, 7rem)', lineHeight: 0.9,
            color: 'var(--cream)', letterSpacing: '-0.01em', margin: 0,
          }}>Your own words,</h1>
          <h1 style={{
            fontFamily: fontDisplay, fontWeight: 300, fontStyle: 'italic',
            fontSize: 'clamp(3rem, 8vw, 7rem)', lineHeight: 0.9,
            color: 'var(--gold-2)', letterSpacing: '-0.01em', margin: 0,
          }}>kept safe.</h1>
        </div>

        <GoldRule />
        <div style={{
          paddingTop: 28, display: 'flex',
          justifyContent: 'space-between', alignItems: 'flex-end',
          gap: 32, flexWrap: 'wrap',
        }}>
          <p style={{
            fontFamily: fontBody, fontSize: '1.0625rem', color: 'var(--dim)',
            lineHeight: 1.65, maxWidth: 380, margin: 0,
          }}>
            The digital counterpart to the traditional examination notebook.
            Set a written exam, add your students, and read what they wrote —
            timed, full-screen, and in one place.
          </p>
          <div className="bb-land-ctas" style={{ display: 'flex', gap: 14, flexShrink: 0 }}>
            <BtnGhost onClick={() => onNavigate('login')} style={{ padding: '10px 28px', fontSize: '1rem' }}>
              Sign in
            </BtnGhost>
            {signupOpen && (
              <BtnPrimary onClick={() => onNavigate('signup')} style={{ padding: '10px 28px', fontSize: '1rem' }}>
                Create a free workspace
              </BtnPrimary>
            )}
          </div>
        </div>
      </section>

      {/* Features — table of contents */}
      <section className="bb-land-toc" style={{ borderTop: '1px solid rgba(201,160,40,0.2)', padding: '0 48px' }}>
        <div style={{ maxWidth: 860, margin: '0 auto' }}>
          <div style={{
            padding: '28px 0 10px', display: 'flex',
            justifyContent: 'space-between', alignItems: 'baseline',
          }}>
            <MetaLabel>Contents</MetaLabel>
            <MetaLabel>Section</MetaLabel>
          </div>
          <GoldRule faint />
          {[
            { num: 'I',   title: 'Timed Sittings',      desc: 'A clock that keeps time, even if the page reloads' },
            { num: 'II',  title: 'Full-Screen Mode',    desc: 'Leaving it or switching tabs leaves a short note for the teacher' },
            { num: 'III', title: 'Rosters & Invites',   desc: 'Add students by email; they set their own password' },
            { num: 'IV',  title: 'Read & Export',       desc: 'Every answer in one place, and as a spreadsheet' },
          ].map(({ num, title, desc }) => (
            <div key={num}>
              <div className="bb-land-row" style={{ padding: '16px 0', display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: '4px 20px' }}>
                <span style={{
                  fontFamily: fontMono, fontSize: '.75rem',
                  color: 'var(--dim)', letterSpacing: '0.18em',
                  width: 28, flexShrink: 0,
                }}>{num}</span>
                <span style={{
                  fontFamily: fontDisplay, fontSize: '1.375rem',
                  color: 'var(--cream)', fontWeight: 500,
                  letterSpacing: '0.02em', flex: '1 1 10rem', minWidth: 0,
                }}>{title}</span>
                <span className="bb-land-desc" style={{
                  fontFamily: fontBody, fontSize: '.9375rem', fontStyle: 'italic',
                  color: 'var(--dim)', letterSpacing: '0.03em', flex: '0 1 auto', minWidth: 0,
                }}>{desc}</span>
              </div>
              <GoldRule faint />
            </div>
          ))}
          <div style={{ padding: '28px 0 36px', display: 'flex', justifyContent: 'center' }}>
            <Seal size={26} verified />
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="bb-land-foot" style={{
        borderTop: '1px solid rgba(201,160,40,0.18)',
        padding: '18px 48px',
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
      }}>
        <Logotype size={17} />
        <MetaLabel>© MMXXVI · All rights reserved</MetaLabel>
        <div className="bb-land-footlinks" style={{ display: 'flex', gap: 28 }}>
          <button onClick={() => onNavigate('login')} style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--dim)',
            background: 'none', border: 'none', cursor: 'pointer',
          }}>Sign in</button>
          <a href="mailto:hello@originalvoice.io?subject=Collections%20support" style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--dim)',
            textDecoration: 'none',
          }}>Support</a>
          <a href="../legal/privacy.html" style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--dim)', textDecoration: 'none',
          }}>Privacy</a>
          <a href="../legal/terms.html" style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--dim)', textDecoration: 'none',
          }}>Terms</a>
          <a href="../legal/student-notice.html" style={{
            fontFamily: fontMono, fontSize: '.7812rem', letterSpacing: '0.14em',
            textTransform: 'uppercase', color: 'var(--dim)', textDecoration: 'none',
          }}>Student notice</a>
        </div>
      </footer>
    </div>
  );
}

// ─── Login Screen ─────────────────────────────────────────────────────────────
export function LoginScreen({ onNavigate }) {
  const [email,   setEmail]   = useLState('');
  const [pass,    setPass]    = useLState('');
  const [loading, setLoading] = useLState(false);
  const [error,   setError]   = useLState('');
  const demoDeploy = useIsDemoDeploy();
  const signupOpen = useSignupOpen();

  async function handleSubmit(e) {
    e.preventDefault();
    if (loading) return;
    setError('');
    setLoading(true);
    try {
      const data = await BB_API.login(email, pass);
      // Back to where this account last was, on any device, if it still may go there.
      // Where it would go home instead, a teacher whose workspace has Original goes
      // to Original (staffOriginalHome in deep-link.jsx); a followed link stays.
      const home = homeFor(data);
      const away = staffHomeRedirect(BB_API);
      const go = (next) => {
        if (away && next === home) { window.location.replace(away); return; }
        onNavigate(next);
      };
      await resumeOrHome(go, home, { openExam: openStudentExam });
    } catch (err) {
      setError(err && err.message ? err.message : 'We could not sign you in. Please try again.');
      setLoading(false);
    }
  }

  const inputStyle = {
    width: '100%', boxSizing: 'border-box',
    background: 'var(--navy-0)',
    border: '1px solid var(--line-soft)',
    borderBottom: '1px solid rgba(201,160,40,0.5)',
    borderRadius: 'var(--r-sm)',
    padding: '10px 14px',
    fontFamily: fontBody, fontSize: '1.0625rem',
    color: 'var(--cream)', outline: 'none',
    letterSpacing: '0.03em',
    transition: 'border-color 0.3s',
  };

  return (
    <div className="teacher-ui teacher-page bb-screen" style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      padding: 24,
    }}>
      <button onClick={() => onNavigate('landing')} style={{
        position: 'fixed', top: 28, left: 48,
        fontFamily: fontMono, fontSize: '.75rem', letterSpacing: '0.18em',
        textTransform: 'uppercase', color: 'var(--dim)',
        background: 'none', border: 'none', cursor: 'pointer',
      }}>← Back</button>

      <div style={{ width: '100%', maxWidth: 400 }}>
        <div style={{ textAlign: 'center', marginBottom: 36 }}>
          <Logotype size={28} onClick={() => onNavigate('landing')} />
          <GoldRule double style={{ margin: '18px 0 14px' }} />
          <p style={{
            fontFamily: fontDisplay, fontStyle: 'italic',
            fontSize: '1.1875rem', color: 'var(--dim)', letterSpacing: '0.04em', margin: 0,
          }}>Sign in</p>
        </div>

        <div className="bb-auth-card" style={{ padding: '32px 36px' }}>
          <form onSubmit={handleSubmit}>
            <div style={{ marginBottom: 22 }}>
              <MetaLabel htmlFor="bbLoginEmail" style={{ display: 'block', marginBottom: 8 }}>
                Email
              </MetaLabel>
              <input
                id="bbLoginEmail"
                type="email" value={email}
                onChange={e => setEmail(e.target.value)}
                placeholder="you@school.edu"
                style={inputStyle}
                required
              />
            </div>
            <div style={{ marginBottom: 30 }}>
              <MetaLabel htmlFor="bbLoginPass" style={{ display: 'block', marginBottom: 8 }}>
                Password
              </MetaLabel>
              <input
                id="bbLoginPass"
                type="password" value={pass} autoComplete="current-password"
                onChange={e => setPass(e.target.value)}
                placeholder="••••••••••"
                style={{ ...inputStyle, letterSpacing: '0.12em' }}
              />
            </div>
            {error && (
              <p role="alert" style={{
                fontFamily: fontBody, fontStyle: 'italic', fontSize: '.875rem',
                color: '#C47A6B', textAlign: 'center', letterSpacing: '0.02em',
                margin: '0 0 14px',
              }}>{error}</p>
            )}
            <BtnPrimary full style={{ padding: '14px 0', fontSize: '1.0625rem' }}>
              {loading ? 'Signing in…' : 'Sign in'}
            </BtnPrimary>
          </form>

          <Ornament char="·" py={18} />

          {signupOpen ? (
            <p style={{
              textAlign: 'center', fontFamily: fontBody, fontSize: '1rem',
              color: 'var(--dim)', letterSpacing: '0.02em', margin: '0 0 14px',
            }}>
              Teacher without an account?{' '}
              <button type="button" onClick={() => onNavigate('signup')} style={{
                fontFamily: fontBody, fontSize: '1rem', color: 'var(--gold-2)',
                textDecoration: 'underline', letterSpacing: '0.02em',
                background: 'none', border: 'none', padding: 0, cursor: 'pointer',
              }}>Create a free workspace</button>
            </p>
          ) : (
            <p style={{
              textAlign: 'center', fontFamily: fontBody, fontSize: '1rem',
              color: 'var(--dim)', letterSpacing: '0.02em', margin: '0 0 14px',
            }}>
              Teachers join Collections by invitation for now.
            </p>
          )}
          <p style={{
            textAlign: 'center', fontFamily: fontBody, fontSize: '.9375rem',
            color: 'var(--dim)', letterSpacing: '0.02em', margin: '0 0 14px',
          }}>
            <button type="button" onClick={() => onNavigate('forgot')} style={{
              fontFamily: fontBody, fontSize: '.9375rem', color: 'var(--gold-2)', textDecoration: 'underline',
              background: 'none', border: 'none', padding: 0, cursor: 'pointer',
            }}>Forgot your password?</button>
            {' '}Students joining a class: use the invite link from your teacher, or{' '}
            <button type="button" data-testid="join-with-code" onClick={() => onNavigate('class-code')} style={{
              fontFamily: fontBody, fontSize: '.9375rem', color: BB.gold, textDecoration: 'underline',
              background: 'none', border: 'none', padding: 0, cursor: 'pointer',
            }}>join with a class code</button>.
          </p>
          <p style={{
            textAlign: 'center', fontFamily: fontBody, fontSize: '.875rem',
            color: 'var(--dim)', letterSpacing: '0.02em', margin: '0',
          }}>
            <a href="/bluebook/?student=1" data-testid="student-signin-link" style={{
              fontFamily: fontBody, fontSize: '.875rem', color: 'var(--gold-2)', textDecoration: 'underline',
            }}>Signing in as a student?</a>
          </p>
          {demoDeploy && (
            <div style={{ textAlign: 'center' }}>
              <button onClick={() => { window.location.href = 'teacher-demo.html'; }} style={{
                fontFamily: fontMono, fontSize: '.75rem', letterSpacing: '0.18em',
                textTransform: 'uppercase', color: 'var(--dim)',
                background: 'none', border: 'none', cursor: 'pointer',
              }}>Explore the demo →</button>
            </div>
          )}
        </div>
        <LegalLinks />
      </div>
    </div>
  );
}
