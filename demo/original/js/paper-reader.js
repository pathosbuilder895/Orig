/* paper-reader.js: an example sentence inside its own paragraph, the whole
   paper with one sentence brought into view, and marks that never stop in the
   middle of a word. Presentation only: it reads the text the teacher sent (or
   a past paper's stored text) and the offsets the server already returned
   (original/evidence.py _quote: passage == text[passage_start:passage_end]).
   When the offsets do not name the passage in that text, every function here
   returns null and the page shows the passage alone, as before. */
(function (root) {
  'use strict';

  var PAGE_MARK = /\u001f/g; // an upload's page marker; the server shows it as a space
  var WORD = /[A-Za-z0-9À-ɏ'’]/;
  var CONTEXT_CHARS = 420;   // at most this much of the paragraph either side of the sentence

  function norm(t) { return String(t == null ? '' : t).replace(PAGE_MARK, ' '); }
  function num(v) { return typeof v === 'number' && isFinite(v) ? v : null; }
  function escDefault(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // Paragraphs as [{start, end}] offsets into the text: split on blank lines,
  // or on single line breaks when the text has no blank line at all.
  function paragraphs(text) {
    var t = norm(text), out = [], last = 0, m;
    var re = /\n[ \t]*\n/.test(t) ? /\n[ \t]*(?:\n[ \t]*)+/g : /\n+/g;
    function push(a, b) {
      while (a < b && /\s/.test(t.charAt(a))) a++;
      while (b > a && /\s/.test(t.charAt(b - 1))) b--;
      if (b > a) out.push({ start: a, end: b });
    }
    while ((m = re.exec(t))) { push(last, m.index); last = m.index + m[0].length; }
    push(last, t.length);
    return out;
  }

  function paragraphAt(paras, pos) {
    for (var i = 0; i < paras.length; i++) if (pos >= paras[i].start && pos < paras[i].end) return i;
    for (var j = paras.length - 1; j >= 0; j--) if (paras[j].start <= pos) return j;
    return paras.length ? 0 : -1;
  }

  // The server's offsets checked against this text: the passage, and the
  // counted part inside it when that also checks out.
  function locate(text, q) {
    if (!q || typeof q.passage !== 'string' || !q.passage) return null;
    var t = norm(text), ps = num(q.passage_start), pe = num(q.passage_end);
    if (ps == null) return null;
    if (pe == null) pe = ps + q.passage.length;
    if (ps < 0 || pe > t.length || pe <= ps || t.slice(ps, pe) !== q.passage) return null;
    var ms = num(q.match_start), me = num(q.match_end);
    var okMatch = ms != null && me != null && ms >= ps && me <= pe && me > ms &&
      (typeof q.match !== 'string' || t.slice(ms, me) === q.match);
    return { t: t, ps: ps, pe: pe, ms: okMatch ? ms : null, me: okMatch ? me : null };
  }

  // Where the word a mark cuts into begins and ends: [a, b) grown to whole words.
  function wordSpan(t, a, b) {
    var a2 = a, b2 = b;
    while (a2 > 0 && WORD.test(t.charAt(a2 - 1)) && WORD.test(t.charAt(a2))) a2--;
    while (b2 < t.length && WORD.test(t.charAt(b2 - 1)) && WORD.test(t.charAt(b2))) b2++;
    return [a2, b2];
  }

  // The counted part as the server named it, inside <mark> (its text stays the
  // API's exact slice), with any piece of a word it cuts shown beside it in
  // the same colour, so a mark never ends in the middle of a word.
  function markRun(t, ms, me, esc) {
    var w = wordSpan(t, ms, me);
    return (w[0] < ms ? '<span class="mk-cont">' + esc(t.slice(w[0], ms)) + '</span>' : '') +
      '<mark>' + esc(t.slice(ms, me)) + '</mark>' +
      (w[1] > me ? '<span class="mk-cont">' + esc(t.slice(me, w[1])) + '</span>' : '');
  }
  function grownStart(t, ms) { return wordSpan(t, ms, ms + 1)[0]; }

  function sentenceHTML(L, esc) {
    var t = L.t;
    if (L.ms == null) return esc(t.slice(L.ps, L.pe));
    var w = wordSpan(t, L.ms, L.me);
    var a = Math.max(L.ps, w[0]), b = Math.min(L.pe, w[1]);
    return esc(t.slice(L.ps, a)) +
      (a < L.ms ? '<span class="mk-cont">' + esc(t.slice(a, L.ms)) + '</span>' : '') +
      '<mark>' + esc(t.slice(L.ms, L.me)) + '</mark>' +
      (b > L.me ? '<span class="mk-cont">' + esc(t.slice(L.me, b)) + '</span>' : '') +
      esc(t.slice(b, L.pe));
  }

  // Trim context to about n characters, cutting at a space, with an ellipsis.
  function trimLeft(s, n) {
    if (s.length <= n) return s;
    var cut = s.slice(s.length - n), sp = cut.indexOf(' ');
    return '… ' + (sp >= 0 ? cut.slice(sp + 1) : cut);
  }
  function trimRight(s, n) {
    if (s.length <= n) return s;
    var cut = s.slice(0, n), sp = cut.lastIndexOf(' ');
    return (sp >= 0 ? cut.slice(0, sp) : cut) + ' …';
  }

  // The example inside its paragraph: { html, paragraph (1-based), of } or null.
  function contextHTML(text, q, esc) {
    esc = esc || escDefault;
    var L = locate(text, q);
    if (!L) return null;
    var paras = paragraphs(L.t), i = paragraphAt(paras, L.ps);
    if (i < 0) return null;
    var P = paras[i], a = Math.min(P.start, L.ps), b = Math.max(P.end, L.pe);
    var before = trimLeft(L.t.slice(a, L.ps), CONTEXT_CHARS);
    var after = trimRight(L.t.slice(L.pe, b), CONTEXT_CHARS);
    return {
      html: (before ? '<span class="ctx">' + esc(before) + '</span>' : '') +
        '<span class="sent">' + sentenceHTML(L, esc) + '</span>' +
        (after ? '<span class="ctx">' + esc(after) + '</span>' : ''),
      paragraph: i + 1,
      of: paras.length
    };
  }

  // The whole paper, paragraph by paragraph, with the example's sentence
  // highlighted in its paragraph. focus: a quote (as for contextHTML) or null.
  function readerHTML(text, q, esc) {
    esc = esc || escDefault;
    var t = norm(text), paras = paragraphs(t), L = q ? locate(text, q) : null;
    var at = L ? paragraphAt(paras, L.ps) : -1;
    var html = paras.map(function (P, i) {
      var body;
      if (i === at) {
        var a = Math.min(P.start, L.ps), b = Math.max(P.end, L.pe);
        body = esc(t.slice(a, L.ps)) + '<span class="sent">' + sentenceHTML(L, esc) + '</span>' + esc(t.slice(L.pe, b));
      } else body = esc(t.slice(P.start, P.end));
      return '<p class="rd-p' + (i === at ? ' cur' : '') + '" id="rd-p-' + (i + 1) + '"><span class="rd-n" aria-hidden="true">¶' + (i + 1) + '</span>' + body + '</p>';
    }).join('');
    return { html: html, paragraph: at + 1, of: paras.length, words: t.trim() ? t.trim().split(/\s+/).length : 0 };
  }

  // For marks another script already drew (Text by text cards): when a mark
  // ends or starts inside a word, show the rest of that word in the same
  // colour beside it. The mark's own text is never changed.
  function finishWords(rootEl) {
    if (!rootEl || !rootEl.querySelectorAll) return;
    var doc = rootEl.ownerDocument || document;
    rootEl.querySelectorAll('mark').forEach(function (m) {
      if (m.dataset && m.dataset.fw) return;
      if (m.dataset) m.dataset.fw = '1';
      var txt = m.textContent || '';
      var next = m.nextSibling, prev = m.previousSibling;
      if (txt && WORD.test(txt.charAt(txt.length - 1)) && next && next.nodeType === 3) {
        var s = next.nodeValue, k = 0;
        while (k < s.length && WORD.test(s.charAt(k))) k++;
        if (k) {
          var span = doc.createElement('span'); span.className = 'mk-cont'; span.textContent = s.slice(0, k);
          next.nodeValue = s.slice(k);
          m.parentNode.insertBefore(span, next);
        }
      }
      if (txt && WORD.test(txt.charAt(0)) && prev && prev.nodeType === 3) {
        var p = prev.nodeValue, j = p.length;
        while (j > 0 && WORD.test(p.charAt(j - 1))) j--;
        if (j < p.length) {
          var sp2 = doc.createElement('span'); sp2.className = 'mk-cont'; sp2.textContent = p.slice(j);
          prev.nodeValue = p.slice(0, j);
          m.parentNode.insertBefore(sp2, m);
        }
      }
    });
  }

  var API = {
    paragraphs: paragraphs, paragraphAt: paragraphAt, locate: locate, wordSpan: wordSpan,
    contextHTML: contextHTML, readerHTML: readerHTML, finishWords: finishWords, markRun: markRun,
    grownStart: grownStart
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.PaperReader = API;
})(this);
