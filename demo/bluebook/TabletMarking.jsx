import React from 'react';
import { BB_API } from './components.jsx';
import { Btn, ErrorText, Field, LinkBtn, Notice, Panel, Select, saveBlob } from './forms.jsx';
import { markSaves, papersToSave, plural, startingPlaces, summaryLine } from './tablet-marking.mjs';

// ════════════════════════════════════════════════════════════════
//  BLUEBOOK: marking on a tablet. The class goes out as one PDF, the teacher
//  writes on it, and the marked PDF comes back with each page matched to its
//  student. The server reads only the printed page codes, never handwriting.
// ════════════════════════════════════════════════════════════════
const { useState, useEffect, useRef } = React;

// The PDF reader is a separate file, fetched only when a page is shown.
let pdfjs = null;
function loadPdfjs() {
  if (!pdfjs) {
    const at = name => new URL(`vendor/${name}`, document.baseURI).toString();
    pdfjs = import(at('pdfjs.bundle.mjs')).then(lib => {
      lib.GlobalWorkerOptions.workerSrc = at('pdfjs-worker.bundle.mjs');
      return lib;
    });
    pdfjs.catch(() => { pdfjs = null; });   // a failed fetch can be tried again
  }
  return pdfjs;
}

// Open a PDF (Blob) for as long as the component is on screen.
function usePdf(blob) {
  const [state, setState] = useState({ doc: null, failed: false });
  useEffect(() => {
    if (!blob) return undefined;
    let live = true; let task = null;
    setState({ doc: null, failed: false });
    (async () => {
      const lib = await loadPdfjs();
      const data = new Uint8Array(await blob.arrayBuffer());
      if (!live) return;
      task = lib.getDocument({ data, isEvalSupported: false });
      const doc = await task.promise;
      if (live) setState({ doc, failed: false });
    })().catch(() => { if (live) setState({ doc: null, failed: true }); });
    return () => { live = false; if (task) task.destroy(); };
  }, [blob]);
  return state;
}

// One page as a picture. Drawn only once it is near the screen, so a class of
// thirty does not draw a hundred pages at once.
function PdfPage({ doc, n, width, label }) {
  const ref = useRef(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const watch = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) setNear(true); }, { rootMargin: '300px' });
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (!doc || !near) return undefined;
    let live = true; let task = null;
    (async () => {
      const page = await doc.getPage(n);
      if (!live || !ref.current) return;
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: (width * Math.min(window.devicePixelRatio || 1, 2)) / base.width });
      const canvas = ref.current;
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      task = page.render({ canvas, viewport });
      await task.promise;
      canvas.dataset.drawn = 'true';
    })().catch(() => {});
    return () => { live = false; if (task) task.cancel(); };
  }, [doc, n, width, near]);
  return <canvas ref={ref} className="bb-pdf-page" style={{ maxWidth: width }} width={3} height={4} role="img" aria-label={label} />;
}

// A small page that opens to reading size when pressed.
function Thumb({ doc, page }) {
  const [big, setBig] = useState(false);
  return (
    <button type="button" className={'bb-thumb' + (big ? ' big' : '')} aria-expanded={big}
      aria-label={`Page ${page} of the PDF, ${big ? 'make it small' : 'look closer'}`} onClick={() => setBig(b => !b)}>
      <PdfPage doc={doc} n={page} width={big ? 640 : 180} label={`Page ${page}`} />
      <span>Page {page}</span>
    </button>
  );
}

function paperName(p) { return `Paper ${p.number}, ${p.student || 'no name'}`; }

export function TabletMarkingPanel({ exam, onSaved, onClose }) {
  const [hideNames, setHideNames] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [file, setFile] = useState(null);
  const [found, setFound] = useState(null);     // what the check said
  const [places, setPlaces] = useState({});     // page -> paper id, 'out', or '' (not decided)
  const [marks, setMarks] = useState({});       // paper id -> typed mark
  const [skip, setSkip] = useState({});         // paper id -> true: leave this paper as it is
  const [looked, setLooked] = useState(false);  // page-order guess confirmed
  const checkRef = useRef(null);
  const topRef = useRef(null);
  const { doc, failed } = usePdf(found ? file : null);

  useEffect(() => { topRef.current && topRef.current.focus(); }, []);

  async function download() {
    setBusy('download'); setError(''); setNotice('');
    try {
      saveBlob(await BB_API.markingPdf(exam.id, !hideNames), `${exam.title || 'collection'}-to-mark`);
      setNotice('Downloaded. Send it to your tablet, write on it, then come back here with the marked PDF.');
    } catch (err) { setError(err.message || 'We could not make the PDF.'); }
    setBusy('');
  }

  async function pick(e) {
    const chosen = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!chosen) return;
    setBusy('check'); setError(''); setNotice(''); setFound(null); setLooked(false);
    try {
      const res = await BB_API.checkMarkedPapers(exam.id, chosen);
      setFile(chosen); setFound(res); setSkip({});
      setPlaces(startingPlaces(res));
      setMarks(Object.fromEntries(res.papers.map(p => [p.id, p.mark || ''])));
      setTimeout(() => checkRef.current && checkRef.current.focus(), 0);
    } catch (err) { setError(err.message || 'We could not read that file.'); }
    setBusy('');
  }

  const papers = (found && found.papers) || [];
  const saving = found ? papersToSave(places, skip) : {};
  const undecided = found ? found.pages.filter(p => !places[p.page]) : [];
  const unmatched = found && !found.by_order ? found.pages.filter(p => !p.submission_id) : [];
  const count = Object.keys(saving).length;
  const replacing = papers.filter(p => saving[p.id] && p.marked_pages).length;

  async function save() {
    setBusy('save'); setError(''); setNotice('');
    try {
      const res = await BB_API.saveMarkedPapers(exam.id, file, saving);
      const missed = [];
      for (const { id, mark } of markSaves(papers, marks, saving)) {
        try {
          // The written feedback is read again just before saving, so a
          // comment typed elsewhere in the meantime is kept.
          const now = await BB_API.getSubmission(id);
          await BB_API.saveFeedback(id, { mark, feedback: now.feedback || '' });
        } catch (err) { missed.push(papers.find(p => p.id === id)); }
      }
      setFound(null); setFile(null);
      setNotice(`Saved the marked pages of ${plural(res.saved, 'paper')}. ` + (res.released
        ? 'Results are released, so students can see them now.'
        : 'Students see them once you release results.'));
      if (missed.length) setError(`These marks were not saved, please type them again under Read & mark: ${missed.map(paperName).join('; ')}.`);
      setTimeout(() => topRef.current && topRef.current.focus(), 0);
      onSaved && onSaved();
    } catch (err) { setError(err.message || 'We could not save the marked pages.'); }
    setBusy('');
  }

  const whose = (p) => (
    <Select id={`tm-page-${p.page}`} label={`Whose is page ${p.page}?`} value={places[p.page] || ''}
      onChange={v => setPlaces(m => ({ ...m, [p.page]: v }))}>
      <option value="">Choose a student</option>
      {papers.map(s => <option key={s.id} value={s.id}>{paperName(s)}</option>)}
      <option value="out">Leave this page out</option>
    </Select>
  );

  return (
    <Panel className="bb-class-list bb-tablet" style={{ marginBottom: '1.5rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <h2 ref={topRef} tabIndex={-1}>Mark on a tablet</h2>
        <LinkBtn muted onClick={onClose}>Close</LinkBtn>
      </div>
      <p className="bb-meta">Write on the papers by hand, on a reMarkable or any tablet that lets you write on a PDF. Your marked pages come back here, sorted by student.</p>

      <h3>1. Get the papers</h3>
      <label className="bb-check">
        <input type="checkbox" checked={hideNames} onChange={e => setHideNames(e.target.checked)} />
        <span>Leave student names off the pages</span>
      </label>
      <p className="bb-hint" style={{ margin: '.4rem 0 .8rem' }}>
        Syncing the tablet copies these papers to the tablet maker’s own cloud. Check that your school allows this.
      </p>
      <Btn primary={!found} onClick={download} disabled={!!busy}>{busy === 'download' ? 'Making the PDF…' : 'Download the class PDF'}</Btn>

      <h3>2. Bring back the marked PDF</h3>
      <p className="bb-hint">Export it from your tablet as a PDF. Each page has a small code at the bottom that tells us whose it is, so please don’t cover it.</p>
      <label className="bb-btn btn-ghost" style={{ cursor: 'pointer' }}>
        {busy === 'check' ? 'Reading the pages…' : file ? 'Choose another marked PDF' : 'Choose the marked PDF'}
        <input type="file" data-testid="marked-pdf" accept=".pdf,application/pdf" onChange={pick} disabled={!!busy}
          style={{ position: 'absolute', width: 1, height: 1, opacity: 0 }} />
      </label>

      <div style={{ marginTop: '1rem' }}>
        <Notice>{notice}</Notice>
        <ErrorText>{error}</ErrorText>
      </div>

      {found && (
        <>
          <h3 ref={checkRef} tabIndex={-1}>3. Check, then save</h3>
          <p className="bb-meta" data-testid="marked-summary">{summaryLine(found)}</p>
          {found.other_codes > 0 && (
            <ErrorText>{`${plural(found.other_codes, 'page')} came from a different collection. Is this the right PDF?`}</ErrorText>
          )}
          {failed && <p className="bb-hint">We can’t show pictures of the pages in this browser, but you can still save them.</p>}

          {unmatched.length > 0 && (
            <>
              <p style={{ margin: '1rem 0 .5rem' }}><strong>These pages need you.</strong> We could not find a code on them. They may be pages you added.</p>
              <div className="bb-marked-list">
                {unmatched.map(p => (
                  <div key={p.page} className="bb-marked-row">
                    <Thumb doc={doc} page={p.page} />
                    <div>
                      {whose(p)}
                      {p.suggested && !places[p.page] && (
                        <Btn onClick={() => setPlaces(m => ({ ...m, [p.page]: p.suggested }))}>
                          Put with {paperName(papers.find(s => s.id === p.suggested))}
                        </Btn>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}

          <p className="bb-hint" style={{ margin: '1rem 0 .5rem' }}>Press a page to look closer. You type the mark: Collections does not try to read your handwriting.</p>
          <div className="bb-marked-list">
            {papers.map(p => {
              const pages = found.pages.filter(x => places[x.page] === p.id);
              if (!pages.length) return null;
              return (
                <div key={p.id} className="bb-marked-row">
                  <div className="bb-thumbs">{pages.map(x => <Thumb key={x.page} doc={doc} page={x.page} />)}</div>
                  <div>
                    <h4>{paperName(p)}</h4>
                    <Field id={`tm-mark-${p.id}`} label="Mark (optional)" value={marks[p.id] || ''} required={false} maxLength={20}
                      placeholder="e.g. 18/20 or B+" disabled={!!skip[p.id]} onChange={v => setMarks(m => ({ ...m, [p.id]: v }))} />
                    <label className="bb-check">
                      <input type="checkbox" checked={!skip[p.id]} onChange={e => setSkip(m => ({ ...m, [p.id]: !e.target.checked }))} />
                      <span>Save this paper{p.marked_pages ? ' (replaces the marked pages it has now)' : ''}</span>
                    </label>
                    {found.by_order && <details><summary>Wrong student?</summary>{pages.map(x => <React.Fragment key={x.page}>{whose(x)}</React.Fragment>)}</details>}
                  </div>
                </div>
              );
            })}
          </div>

          {found.by_order && (
            <label className="bb-check" style={{ marginTop: '1rem' }}>
              <input type="checkbox" checked={looked} onChange={e => setLooked(e.target.checked)} />
              <span>I looked at the pages and each one is with the right student</span>
            </label>
          )}
          <p className="bb-meta" style={{ margin: '1rem 0 .6rem' }}>
            {exam.results_released_at ? 'Results are released, so students will see these pages as soon as you save.' : 'Students see nothing until you release results.'}
            {replacing > 0 && ` ${plural(replacing, 'paper')} already ${replacing === 1 ? 'has' : 'have'} marked pages, which will be replaced.`}
          </p>
          <Btn primary onClick={save} disabled={!!busy || !count || undecided.length > 0 || (found.by_order && !looked)}>
            {busy === 'save' ? 'Saving…' : `Save ${plural(count, 'paper')}`}
          </Btn>
          {undecided.length > 0 && <p className="bb-hint" style={{ marginTop: '.5rem' }}>First choose a student for {undecided.length === 1 ? 'the page' : `the ${undecided.length} pages`} above, or leave {undecided.length === 1 ? 'it' : 'them'} out.</p>}
        </>
      )}
    </Panel>
  );
}

// The marked pages of one paper, for the teacher's reader and the student's
// result. `load` fetches the PDF; `onRemove` (teacher only) deletes it.
export function MarkedPages({ count, load, filename, onRemove, title = 'Marked pages', note }) {
  const [blob, setBlob] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const { doc, failed } = usePdf(blob);
  useEffect(() => {
    let live = true;
    setError('');
    load().then(b => { if (live) setBlob(b); }).catch(err => { if (live) setError(err.message || 'We could not load the marked pages.'); });
    return () => { live = false; };
  }, [attempt]);
  return (
    <section className="bb-marked">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
        <h3>{title}</h3>
        <div className="bb-actions">
          {blob && <LinkBtn onClick={() => saveBlob(blob, filename)}>Download marked pages</LinkBtn>}
          {onRemove && <LinkBtn danger onClick={onRemove}>Remove marked pages</LinkBtn>}
        </div>
      </div>
      {note && <p className="bb-hint">{note}</p>}
      <ErrorText>{error}</ErrorText>
      {error && <Btn onClick={() => setAttempt(n => n + 1)}>Try again</Btn>}
      {!error && !doc && !failed && <p role="status" className="bb-meta">Loading the marked pages…</p>}
      {failed && <p className="bb-meta">We can’t show the pages in this browser. Download them to read them.</p>}
      {doc && (
        <div className="bb-marked-pages" tabIndex={0} role="group" aria-label={title}>
          {Array.from({ length: count }, (_, i) => (
            <PdfPage key={i} doc={doc} n={i + 1} width={760} label={`Marked page ${i + 1} of ${count}`} />
          ))}
        </div>
      )}
    </section>
  );
}
