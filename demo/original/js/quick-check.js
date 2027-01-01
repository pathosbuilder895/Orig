/* quick-check.js: the 30-second check on Writing State, shown when a paper
   reads "Different from their past writing".

   With a class to compare against, it shows the server's five signs of a false
   flag (original/flag_signs.py): lit or not, each with what it saw, and whether
   together they make the pattern a false flag usually shows. The server decides;
   this file only shows it. Study: docs/research/2026-12-30-signs-of-a-false-flag.md.

   Without enough classmates the signs can't be read, so it falls back to the
   side-by-side version below. That one puts the start of this paper
   beside the start of one of the student's own past papers (writing done in
   class first), names the few easy-to-see habits that stayed and that changed,
   and says what the class shows, so a teacher can decide what to do next.

   It never says who wrote the paper, and it always shows both sides: in a test
   on 140 adult writers (docs/research/2026-12-30-quick-check.md) 74% of a
   writer's own papers kept 4 or more of these 7 habits, and so did 42% of
   papers by somebody else. The counts alone can't clear a paper.

   Rules that keep it fair and short:
   - Passages are the first words of each paper, never picked because they match.
   - Habits are listed in one fixed order, the ones that told writers apart best
     in that test first, at most three a side.
   - Everything shown before a button is pressed is at most MAX_WORDS words:
     30 seconds at 238 words a minute (Brysbaert 2019, adults reading silently).

   Presentation only: it reads the staff evidence the server already sent.
   window.QuickCheck on the page; node's unit tests load it through require(). */
(function (root) {
  'use strict';
  var MAX_WORDS = 119;
  var PASSAGE_WORDS = 24;
  var PER_SIDE = 3;

  // code, name, and the words for more and for less.
  var HABITS = [
    ['mean_sentence_length', 'Sentence length', 'longer', 'shorter'],
    ['comma_rate', 'Commas', 'more', 'fewer'],
    ['parenthetical_rate', 'Parentheses', 'more', 'fewer'],
    ['dash_rate', 'Dashes', 'more', 'fewer'],
    ['contraction_rate', 'Contractions', 'more', 'fewer'],
    ['question_ratio', 'Questions', 'more', 'fewer'],
    ['semicolon_colon_rate', 'Colons, semicolons', 'more', 'fewer']
  ];
  var NOTE = 'Other writers can share these habits too.';
  var SIGNS_NOTE = 'A pattern, not proof. Tested on adult writers, not on students yet.';
  var NOT_IN_CLASS = NOTE + ' No past paper here was written in class.';

  function isObj(o) { return !!o && typeof o === 'object' && !Array.isArray(o); }
  function num(v) { return typeof v === 'number' && isFinite(v) ? v : null; }
  function count(s) { return String(s || '').split(/\s+/).filter(function (w) { return /[A-Za-z0-9\u00c0-\u024f]/.test(w); }).length; }

  // The stored text without the invisible page and formatting marks an upload carries.
  function plainText(t) {
    return String(t == null ? '' : t).replace(/\r/g, '').replace(/[\u001f\u2007]+/g, ' ');
  }
  function paragraphs(t) {
    var s = plainText(t);
    return s.split(/\n[ \t]*\n/.test(s) ? /\n[ \t]*(?:\n[ \t]*)+/ : /\n+/)
      .map(function (p) { return p.replace(/\s+/g, ' ').trim(); }).filter(Boolean);
  }
  // The first words of the first real paragraph (a title or a name line is passed over).
  function opening(t) {
    var ps = paragraphs(t), p = ps.filter(function (x) { return count(x) >= 20; })[0] || '';
    if (!p) return '';
    var w = p.split(' ');
    return w.length <= PASSAGE_WORDS ? p : w.slice(0, PASSAGE_WORDS).join(' ') + ' \u2026';
  }
  // One sentence from the second half, for the student to explain. Not a quotation.
  function askSentence(t) {
    var all = [];
    paragraphs(t).forEach(function (p) {
      (p.match(/[^.!?]+[.!?]+(?=\s|$)/g) || []).forEach(function (s) { all.push(s.trim()); });
    });
    var ok = function (s) { var n = count(s); return n >= 8 && n <= 24 && !/["\u201c\u201d]/.test(s); };
    var late = all.slice(Math.floor(all.length / 2)).filter(ok);
    return late[0] || all.filter(ok)[0] || '';
  }

  // Inside or outside the student's own range, from the server's own flag.
  function habits(ev) {
    var by = {}, same = [], changed = [];
    (Array.isArray(ev.all_features) ? ev.all_features : []).forEach(function (f) { if (isObj(f)) by[f.code] = f; });
    HABITS.forEach(function (h) {
      var f = Object.prototype.hasOwnProperty.call(by, h[0]) ? by[h[0]] : null;
      var e = f && f.engine_scale, p = f && f.plain;
      if (!isObj(e) || !isObj(p) || f.kind === 'off' || f.kind === 'not_compared' || typeof e.outside_past_range !== 'boolean') return;
      if (isObj(f.unmeasured) && f.unmeasured.this_paper === true) return;
      var now = num(p.this_paper), d = num(e.difference);
      if (now == null || d == null) return;
      var row = { code: h[0], name: h[1] };
      if (!e.outside_past_range) {
        // A habit the paper never uses is not something it shares with the past papers.
        if (now > 0) same.push(row);
        return;
      }
      row.how = now === 0 ? 'none here' : d > 0 ? h[2] : h[3];
      changed.push(row);
    });
    return { same: same.slice(0, PER_SIDE), changed: changed.slice(0, PER_SIDE) };
  }

  // The past paper to read: the newest one written in class, else the newest.
  function pickPast(ev, kindOf) {
    var ps = (Array.isArray(ev.baseline_papers) ? ev.baseline_papers : []).filter(function (p) { return isObj(p) && p.paper; });
    var sorted = ps.map(function (p, i) { return { p: p, i: i, inClass: kindOf(p) === 'proctored', at: String(p.submitted_at || '') }; })
      .sort(function (a, b) { return (b.inClass - a.inClass) || (a.at < b.at ? 1 : a.at > b.at ? -1 : b.i - a.i); });
    return sorted[0] || null;
  }

  // What the class shows, in one line; '' when there is no class to compare with.
  function classLine(ev) {
    var b = ev.class_reading;
    if (!isObj(b) || b.status !== 'ready') return '';
    if (isObj(b.assignment_check) && b.assignment_check.moved_class === true) return 'This assignment changed how much of the class writes.';
    var n = num(b.classmates), beside = 'Next to ' + n + ' classmates, ';
    if (!n) return '';
    if (b.reading === 'like') return beside + 'it reads like this student.';
    if (b.reading === 'less_like') return beside + 'it reads less like this student.';
    return beside + 'Original can\u2019t tell.';
  }

  // The server's five signs, when the class was large enough to read them.
  function signsOf(ev) {
    var b = ev.class_reading, s = isObj(b) && b.status === 'ready' ? b.signs : null;
    if (!isObj(s) || !Array.isArray(s.signs) || !s.signs.length || num(s.lit) == null || typeof s.summary !== 'string') return null;
    return s;
  }
  var CLASS_ON = 'closer to this student than to classmates';
  var CLASS_OFF = 'not clearly closer to this student';
  function signLine(s) {
    if (s.key === 'class') return s.on ? CLASS_ON : CLASS_OFF;
    var saw = (Array.isArray(s.examples) ? s.examples : []).slice(0, PER_SIDE);
    if (s.key === 'phrases' || s.key === 'words') saw = saw.map(function (x) { return '\u201c' + x + '\u201d'; });
    if (s.on) return saw.length ? saw.join(', ') : 'match their past papers';
    var gone = (Array.isArray(s.changed) ? s.changed : []).slice(0, 2);
    return gone.length ? 'gone: ' + gone.join(', ') : 'no clear match';
  }
  function signsHtml(s, esc) {
    return '<p class="qc-q">Is this a false flag?</p>' +
      '<p class="qc-sum ' + esc(s.pattern) + '">' + esc(s.summary) + '</p>' +
      '<ul class="qc-signs">' + s.signs.map(function (x) {
        return '<li class="' + (x.on ? 'on' : 'off') + '" data-sign="' + esc(x.key) + '"><span class="qc-mark" role="img" aria-label="' + (x.on ? 'Yes' : 'No') + '">' + (x.on ? '\u2713' : '\u2013') + '</span>' +
          '<span><b>' + esc(x.name) + '</b> ' + esc(signLine(x)) + '</span></li>';
      }).join('') + '</ul>';
  }

  /* opts: { text: this paper, pastText: fn(label) -> string, kindOf: Live.sampleKind }
     Returns null when there is nothing fair to show side by side. */
  function build(ev, opts) {
    if (!isObj(ev) || !isObj(opts)) return null;
    var signs = signsOf(ev);
    if (signs) return { signs: signs, note: SIGNS_NOTE, ask: askSentence(opts.text) };
    var past = pickPast(ev, opts.kindOf), here = opening(opts.text);
    if (!past || !here) return null;
    var there = opening(opts.pastText(past.p.paper));
    if (!there) return { waiting: past.p.paper };
    var h = habits(ev);
    if (!h.same.length && !h.changed.length) return null;
    return {
      here: here, there: there, past: past.p, inClass: past.inClass,
      same: h.same, changed: h.changed,
      classLine: classLine(ev), note: past.inClass ? NOTE : NOT_IN_CLASS, ask: askSentence(opts.text)
    };
  }

  function passagesHtml(m, o, chips) {
    var esc = o.esc;
    return '<p class="qc-q">Do these sound like the same person?</p>' +
      '<div class="qc-two">' +
        '<div class="qc-p"><div class="qc-l">This paper</div><p>' + esc(m.here) + '</p></div>' +
        '<div class="qc-p past"><div class="qc-l">' + (m.inClass ? 'Written in class' : 'Past paper') + '</div><p>' + esc(m.there) + '</p>' +
          '<div class="qc-src">' + esc(o.pastName) + '</div></div>' +
      '</div>' +
      '<div class="qc-row"><span class="qc-k">Same as before</span>' + chips(m.same, 'None') + '</div>' +
      '<div class="qc-row ch"><span class="qc-k">Changed</span>' + chips(m.changed, 'None') + '</div>' +
      (m.classLine ? '<p class="qc-class">' + esc(m.classLine) + '</p>' : '');
  }

  // opts: { esc, who, pastName }
  function html(m, o) {
    var esc = o.esc;
    var chips = function (list, none) {
      return list.length ? list.map(function (h) {
        return '<button type="button" class="qc-h" data-code="' + esc(h.code) + '">' + esc(h.name) + (h.how ? ': <b>' + esc(h.how) + '</b>' : '') + '</button>';
      }).join('') : '<span class="qc-none">' + none + '</span>';
    };
    return '<h3 class="qc-t" id="qc-t">Quick check <span>about 30 seconds</span></h3>' +
      (m.signs ? signsHtml(m.signs, esc) : passagesHtml(m, o, chips)) +
      '<p class="qc-note">' + esc(m.note) + '</p>' +
      '<div class="qc-act"><button type="button" class="tri-btn ok" data-qc="fine">Looks fine</button>' +
        '<button type="button" class="tri-btn" data-qc="unsure" aria-expanded="false" aria-controls="qc-ask">Still not sure</button></div>' +
      '<div class="qc-ask" id="qc-ask" hidden><p><b>Ask ' + esc(o.who) + ':</b> ' +
        (m.ask ? '\u201cWhat did you mean here?\u201d Read this out:</p><blockquote>' + esc(m.ask) + '</blockquote>'
          : '\u201cTell me how you wrote this paper.\u201d</p>') +
        '<p class="qc-note">Students get nervous, so one weak answer proves nothing.</p>' +
        '<button type="button" class="tri-btn talk" data-qc="talk">Have a conversation</button> ' +
        '<a class="tri-btn to-collections" href="/bluebook/#followup">Set up a short follow-up in class</a></div>';
  }
  // The words a teacher reads before pressing anything.
  function wordsShown(markup) {
    return count(markup.replace(/<div class="qc-ask"[\s\S]*$/, '').replace(/<\/?b>/g, '').replace(/<[^>]+>/g, ' '));
  }

  var api = { MAX_WORDS: MAX_WORDS, build: build, html: html, wordsShown: wordsShown, opening: opening, askSentence: askSentence };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.QuickCheck = api;
})(this);
