/* evidence-cards.js: one habit, this paper beside the past papers, as the
   same card on all three staff pages (ADR-013): Writing State after an
   analysis, the side-by-side page (evidence.html) and the conversation packet
   (packet.html). One builder means the three show the same quotes, marks,
   labels and lines; the pages only style the classes.

   Every word is EvidenceView's (banned-wording checked); every quote is the
   server's verbatim slice, marked only where its offsets name exactly that
   slice (EvidenceView.markParts). Student text is escaped here, once.

   Loaded after evidence-view.js as window.EvidenceCards; node's unit tests
   load it through require() with EvidenceView passed in. */
(function (root) {
  'use strict';

  function make(EV, GUIDE) {
    var num = function (v) { return typeof v === 'number' && isFinite(v) ? v : null; };
    var isObj = function (v) { return !!v && typeof v === 'object' && !Array.isArray(v); };
    function esc(s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
      });
    }
    var quotes = function (block, key) {
      var list = isObj(block) && Array.isArray(block[key]) ? block[key] : [];
      return list.filter(function (q) { return isObj(q) && typeof q.passage === 'string' && q.passage; }).slice(0, 3);
    };

    // ctx.papers: evidence.baseline_papers; ctx.thisSource: this paper's source line.
    function sourceFor(q, ctx) {
      return q.paper === 'this paper' ? (ctx.thisSource || 'This paper') : EV.pastSource(q.paper, ctx.papers);
    }
    // A counted mark that is punctuation only (a dash, a comma): every copy of
    // it in the quoted sentence is counted too, so every copy is marked, not
    // just the one the server's offsets name.
    function markEvery(text, m) {
      return String(text).split(m).map(esc).join('<mark class="tiny">' + esc(m) + '</mark>');
    }
    function quoteHTML(q, side, ctx) {
      var parts = EV.markParts(q);
      var lead = q.clipped_start ? '… ' : '', tail = q.clipped_end ? ' …' : '';
      var body = parts.mark && parts.tiny && !/[A-Za-z0-9]/.test(parts.mark)
        ? markEvery(parts.before, parts.mark) + '<mark class="tiny">' + esc(parts.mark) + '</mark>' + markEvery(parts.after, parts.mark)
        : esc(parts.before) + (parts.mark ? '<mark' + (parts.tiny ? ' class="tiny"' : '') + '>' + esc(parts.mark) + '</mark>' : '') + esc(parts.after);
      // Character offsets stay out of the visible line; they are in the tooltip.
      var at = num(q.start) != null && num(q.end) != null ? ' title="' + esc('characters ' + q.start + ' to ' + q.end) + '"' : '';
      return '<div class="ex-q' + (side === 'base' ? ' base' : '') + (parts.mark ? '' : ' unmarked') + '" data-mark="' + esc(parts.mark) + '">' +
        esc(lead) + body + esc(tail) + '</div>' +
        '<div class="ex-src"' + at + '>' + esc(EV.quoteSource(q, sourceFor(q, ctx))) + '</div>';
    }
    // The column heading: one past paper's name when every quote is from it.
    function baseHeading(list, ctx) {
      var ps = [];
      list.forEach(function (q) { if (ps.indexOf(q.paper) < 0) ps.push(q.paper); });
      return ps.length === 1 ? EV.paperName(ps[0], ctx.papers) : 'Past papers';
    }
    // Why a side shows no counted quote: the server's note when it names that side.
    function noneWords(f, side) {
      var note = typeof f.note === 'string' ? f.note : '';
      var fits = note && (side === 'this' ? /this paper/i : /past papers/i).test(note);
      return EV.clean(fits ? note : '', '') || (side === 'this' ? 'None found in this paper.' : 'None found in the past papers.');
    }
    function sideHTML(f, side, ctx) {
      var block = side === 'this' ? f.this_paper : f.past_papers;
      var found = quotes(block, 'examples');
      if (found.length) return found.map(function (q) { return quoteHTML(q, side, ctx); }).join('');
      var none = '<p class="none-line">' + esc(noneWords(f, side)) + '</p>';
      var plain = quotes(block, 'unmarked');
      if (!plain.length) return none;
      return none + '<p class="um-lead">' + esc(EV.unmarkedLead(f, side)) + '</p>' +
        plain.map(function (q) { return quoteHTML(q, side, ctx); }).join('');
    }
    function textCols(f, ctx) {
      var pp = quotes(f.past_papers, 'examples');
      var heading = pp.length ? baseHeading(pp, ctx) : baseHeading(quotes(f.past_papers, 'unmarked'), ctx);
      return '<div class="ex-col"><div class="ex-lbl this">This paper</div>' + sideHTML(f, 'this', ctx) + '</div>' +
        '<div class="ex-col"><div class="ex-lbl base">' + esc(heading) + '</div>' + sideHTML(f, 'base', ctx) + '</div>';
    }
    // The numbers, as EvidenceView.readable writes them: a percent, a plain
    // unit or a kind; with no everyday unit, where this paper sits in words
    // (each past paper above, below or level with it), never the raw position.
    function numberCols(f, ctx) {
      var n = EV.numbersOf(f);
      var unit = n.mode === 'category' ? '' : n.unit;
      if (!n.plain) {
        var t = num((f.engine_scale || {}).this_paper);
        var cw = EV.compareWords(f);
        var rel = function (v) {
          if (t == null || num(v) == null) return '';
          return t > v + 1e-9 ? 'lower than this paper' : t < v - 1e-9 ? 'higher than this paper' : 'level with this paper';
        };
        var eng = f.engine_scale || {};
        var past = (Array.isArray(eng.past_papers) ? eng.past_papers : []).filter(function (p) { return isObj(p) && num(p.value) != null; });
        return '<div class="ex-col"><div class="ex-lbl this">This paper</div>' +
            '<p class="ex-rel">' + esc(cw ? EV.clean('This paper is ' + cw + '.', '') : 'No past papers to compare with.') + '</p></div>' +
          '<div class="ex-col"><div class="ex-lbl base">Past papers</div><ul class="ex-vals">' +
            past.map(function (p) { return '<li><span>' + esc(EV.pastSource(p.paper, ctx.papers)) + '</span><b class="rel">' + esc(rel(p.value)) + '</b></li>'; }).join('') +
            '</ul></div>';
      }
      return '<div class="ex-col"><div class="ex-lbl this">This paper</div><span class="ex-big">' + esc(n.show(n.thisValue)) + '</span>' +
          (unit ? '<div class="ex-unit">' + esc(unit) + '</div>' : '') + '</div>' +
        '<div class="ex-col"><div class="ex-lbl base">Past papers</div><ul class="ex-vals">' +
          n.past.map(function (p) { return '<li><span>' + esc(EV.pastSource(p.paper, ctx.papers)) + '</span><b>' + esc(n.show(p.value)) + '</b></li>'; }).join('') +
          '</ul>' + (unit ? '<div class="ex-unit">' + esc(unit) + '</div>' : '') + '</div>';
    }
    // A whole-paper habit's per-part values (original/evidence.py build_breakdown):
    // one row per paper, a column per part, "too short to measure" where the
    // extractor would record a stand-in; then the closing sentences it reads.
    function breakdownHTML(f, ctx) {
      var b = EV.breakdownOf(f);
      if (!b || !Array.isArray(b.parts)) return '';
      var c = ctx || {};
      var papers = Array.isArray(c.papers) ? c.papers : [];
      var show = b.style === 'percent' ? EV.pct : EV.unitNum;
      var parts = b.parts.map(String);
      var row = function (label, values) {
        var cells = Array.isArray(values)
          ? values.map(function (v) { return '<td>' + esc(show(v)) + '</td>'; }).join('')
          : '<td colspan="' + parts.length + '" class="ex-short">' + esc(EV.clean(b.too_short, 'Too short to measure.')) + '</td>';
        return '<tr><th scope="row">' + esc(label) + '</th>' + cells + '</tr>';
      };
      var rows = row('This paper', b.this_paper) + (Array.isArray(b.past_papers) ? b.past_papers : []).filter(isObj).map(function (p) {
        return row(EV.paperName(p.paper, papers), p.values);
      }).join('');
      var html = '<div class="ex-break"><p class="ex-break-h">' + esc(EV.clean(b.label, '')) + (b.unit ? ' <span>(' + esc(b.unit) + ')</span>' : '') + '</p>' +
        '<div class="ex-break-wrap"><table class="ex-break-t"><thead><tr><th scope="col"></th>' +
        parts.map(function (p) { return '<th scope="col">' + esc(p) + '</th>'; }).join('') + '</tr></thead><tbody>' + rows + '</tbody></table></div>';
      // The example above the table already shows the closing sentences.
      var cl = isObj(b.closing) && !isObj(f.illustration) ? b.closing : null;
      var q = function (list) { return (Array.isArray(list) ? list : []).filter(function (x) { return isObj(x) && typeof x.passage === 'string' && x.passage; }).slice(0, 3); };
      if (cl && (q(cl.this_paper).length || q(cl.past_papers).length)) {
        var side = function (list, base) {
          return q(list).map(function (x) {
            return '<div class="ex-q unmarked' + (base ? ' base' : '') + '">' + esc((x.clipped_start ? '… ' : '') + x.passage + (x.clipped_end ? ' …' : '')) + '</div>' +
              '<div class="ex-src">' + esc(EV.quoteSource(x, x.paper === 'this paper' ? (c.thisSource || 'This paper') : EV.pastSource(x.paper, papers))) + '</div>';
          }).join('') || '<p class="none-line">None to show.</p>';
        };
        html += '<p class="ex-break-h">Closing sentences</p><div class="ex-cols2"><div class="ex-col"><div class="ex-lbl this">This paper</div>' + side(cl.this_paper, false) +
          '</div><div class="ex-col"><div class="ex-lbl base">' + esc(q(cl.past_papers).length ? EV.paperName(q(cl.past_papers)[0].paper, papers) : 'Past papers') + '</div>' + side(cl.past_papers, true) + '</div></div>';
      }
      return html + '</div>';
    }
    // An example for a habit that no counted sentence shows (the server's
    // `illustration`, original/habit_examples.py): passages from this paper and
    // from its most typical past paper, the counted parts marked, and one line
    // that says what is in them.
    function passageHTML(x) {
      var parts = (Array.isArray(x.parts) ? x.parts : []).filter(isObj);
      var cut = x.clipped_end ? ' \u2026' : '';
      var body = parts.map(function (q, i) {
        var t = typeof q.t === 'string' ? esc(q.t) : '';
        if (t && (q.k === 1 || q.k === 2)) t = '<mark class="' + (q.k === 2 ? 'k2' : 'k1') + (/[A-Za-z0-9]/.test(q.t) ? '' : ' tiny') + '">' + t + '</mark>';
        // The cut mark belongs to the words, before the note about them.
        if (i === parts.length - 1) t += cut;
        return t + (typeof q.n === 'string' && q.n ? '<span class="hx-n">' + esc(q.n) + '</span>' : '');
      }).join('');
      var at = num(x.start) != null && num(x.end) != null ? ' title="' + esc('characters ' + x.start + ' to ' + x.end) + '"' : '';
      var where = typeof x.lead === 'string' && x.lead ? '<span class="hx-w">' + esc(x.lead) + '</span>' : '';
      return '<div class="hx-q' + (where ? ' led' : '') + '"' + at + '>' + where + (x.clipped_start ? '\u2026 ' : '') + body + '</div>';
    }
    // One paper's side of an example: its passages and the line under them, or
    // why it has none.
    function exampleSide(side, base) {
      if (!isObj(side)) return '<p class="none-line">No passage could be shown for this paper.</p>';
      var list = (Array.isArray(side.passages) ? side.passages : []).filter(isObj);
      if (!list.length) return '<p class="none-line">' + esc(EV.clean(side.none, 'No passage could be shown for this paper.')) + '</p>';
      return '<div class="hx-qs' + (base ? ' base' : '') + '">' + list.map(passageHTML).join('') + '</div>' +
        (side.reading ? '<p class="hx-r">' + esc(EV.clean(side.reading, '')) + '</p>' : '');
    }
    function exampleHead(what, legend) {
      var key = Array.isArray(legend) && legend.length
        ? ' <span class="hx-key">' + legend.slice(0, 2).map(function (w, i) { return '<mark class="k' + (i + 1) + '">' + esc(w) + '</mark>'; }).join(' ') + '</span>' : '';
      return '<p class="hx-h">Example <span>' + esc(EV.clean(what, '')) + '</span>' + key + '</p>';
    }
    // The made-up example (js/habit-guide.js) where the writing has none to show.
    function madeUp(code, lead) {
      return GUIDE && typeof GUIDE.sampleHTML === 'function' ? GUIDE.sampleHTML(code, lead) : '';
    }
    function about(code) {
      return GUIDE && typeof GUIDE.aboutOf === 'function' ? GUIDE.aboutOf(code) : '';
    }
    // The example block of one habit, whatever kind it is: '' only when the card
    // already quotes the habit's own sentences.
    function exampleHTML(f, ctx) {
      if (!isObj(f)) return '';
      if (hasQuotes(f)) return '';
      var x = isObj(f.illustration) ? f.illustration : null;
      if (!x) return madeUp(f.code);
      var papers = ctx && Array.isArray(ctx.papers) ? ctx.papers : [];
      var some = function (s) { return isObj(s) && Array.isArray(s.passages) && s.passages.length > 0; };
      var past = isObj(x.past_paper) && x.past_paper.paper ? EV.paperName(x.past_paper.paper, papers) : 'Past papers';
      return '<div class="hx">' + exampleHead(x.what, x.legend) + '<div class="hx-cols">' +
        '<div class="hx-col"><div class="ex-lbl this">This paper</div>' + exampleSide(x.this_paper, false) + '</div>' +
        '<div class="hx-col"><div class="ex-lbl base">' + esc(past) + '</div>' + exampleSide(x.past_paper, true) + '</div></div></div>' +
        (some(x.this_paper) || some(x.past_paper) ? '' : madeUp(f.code));
    }
    // A habit with too few places to compare: the places it did find, else its example.
    function fewHTML(f, ctx) {
      var c = { papers: ctx && Array.isArray(ctx.papers) ? ctx.papers : [], thisSource: (ctx && ctx.thisSource) || '' };
      return hasQuotes(f) ? '<div class="ex">' + textCols(f, c) + '</div>' : exampleHTML(f, c);
    }
    // The exact position behind a plain comparison, folded away (never a percent).
    function exactHTML(f) {
      if (EV.numbersOf(f).plain || EV.isNotCompared(f)) return '';
      var d = EV.positionDetail(f);
      return d ? '<details class="ex-exact"><summary>Exact position</summary><p>' + esc(d) + '</p></details>' : '';
    }
    var hasText = function (f) { return f.kind === 'located' && isObj(f.this_paper) && isObj(f.past_papers); };
    // "What to notice": the plain sentence, then the numbers line. `whole` is
    // the server's whole-text note, kept only when the plain sentence is silent.
    function noticeHTML(f, ctx) {
      var whole = f.kind === 'whole_text' && !isObj(f.illustration) ? EV.clean(f.note, '') : '';
      var plain = EV.noticeFor(f, ctx.papers);
      var keepWhole = whole && (!plain || EV.position(f) === 'none');
      // With no everyday unit the numbers line would only repeat the comparison
      // the card already says twice, so it is left out when there is a sentence.
      var repeat = plain && !EV.numbersOf(f).plain && !EV.isNotCompared(f);
      var numbers = repeat ? (keepWhole ? whole : '') : EV.noteFor(f, ctx.papers) + (keepWhole ? ' ' + whole : '');
      return (plain ? '<p><b>What to notice:</b> ' + esc(plain) + '</p>' : '') +
        (numbers ? '<p class="nums-line">' + (plain ? '' : '<b>What to notice:</b> ') + esc(numbers) + '</p>' : '') + exactHTML(f);
    }
    // One habit as a card. The line under its name says how this paper differs
    // in plain words (EvidenceView.differenceLine), else the two numbers.
    // ctx.noHead: a row that already shows the habit's name keeps only the line.
    function card(f, ctx) {
      if (!isObj(f)) return '';
      var c = ctx || {};
      var noHead = !!c.noHead;
      c = { papers: Array.isArray(c.papers) ? c.papers : [], thisSource: c.thisSource || '' };
      var line = EV.differenceLine(f) || EV.oneLine(f);
      var name = noHead ? '' : '<b>' + esc(EV.clean(f.name, f.code)) + '</b>';
      return '<div class="ex" data-code="' + esc(f.code) + '">' +
        '<div class="ex-h">' + name + '<span class="ex-diff">' + esc(line) + '</span>' +
          (!noHead && typeof f.description === 'string' && f.description ? '<span class="ex-about">' + esc(EV.clean(f.description, '')) + '</span>' : '') + '</div>' +
        (hasText(f) ? textCols(f, c) : numberCols(f, c)) + exampleHTML(f, c) +
        '<div class="ex-note">' + noticeHTML(f, c) + breakdownHTML(f, c) + '</div></div>';
    }
    // Original's own top list, each entry resolved to its full-list entry (the
    // one with plain numbers and quotes), in the server's order.
    // A habit the server marks hidden (display.style "hidden") is left out.
    function topList(ev) {
      if (!isObj(ev) || !Array.isArray(ev.features)) return [];
      var byCode = {};
      (Array.isArray(ev.all_features) ? ev.all_features : []).forEach(function (f) {
        if (isObj(f) && typeof f.code === 'string') byCode[f.code] = f;
      });
      return ev.features.filter(isObj).map(function (t) {
        return Object.prototype.hasOwnProperty.call(byCode, t.code) ? byCode[t.code] : t;
      }).filter(function (f) { return !EV.isHidden(f); });
    }
    // Lead with the writing: the top list's habits with sentences to quote,
    // then the rest (numbers or a whole-paper pattern) for "Other patterns".
    function splitTop(ev) {
      var top = topList(ev);
      return { quoted: top.filter(hasQuotes), other: top.filter(function (f) { return !hasQuotes(f); }) };
    }
    // "Other patterns": one compact row per habit, its plain line and why
    // there is no sentence to quote, the exact position folded away.
    function otherList(list, ctx) {
      var c = ctx || {};
      c = { papers: Array.isArray(c.papers) ? c.papers : [], thisSource: c.thisSource || '' };
      var rows = (list || []).filter(isObj).map(function (f) {
        var line = EV.differenceLine(f) || EV.oneLine(f);
        var why = f.kind === 'whole_text' && typeof f.note === 'string' ? EV.clean(f.note, '') : '';
        return '<li class="ex-other-row" data-code="' + esc(f.code) + '"><b>' + esc(EV.clean(f.name, f.code)) + '</b>' +
          (line ? '<span class="ex-other-line">' + esc(line) + '</span>' : '') +
          (typeof f.description === 'string' && f.description ? '<span class="ex-other-desc">' + esc(EV.clean(f.description, '')) + '</span>' : '') +
          (why && !isObj(f.illustration) ? '<span class="ex-other-why">' + esc(why) + '</span>' : '') + exampleHTML(f, c) + breakdownHTML(f, c) + exactHTML(f) + '</li>';
      });
      return rows.length ? '<ul class="ex-other">' + rows.join('') + '</ul>' : '';
    }
    // "Alike and different" at a glance: two short lists, each habit with its
    // plain line and a strip (the past papers' range shaded, one dot per past
    // paper, a diamond for this paper), linking to its card below.
    function stripSVG(s, name) {
      if (!s) return '';
      var W = 200, P = 8, x = function (a) { return (P + a * (W - 2 * P)).toFixed(1); };
      var band = '<rect x="' + x(s.lo) + '" y="7" width="' + Math.max(2, (s.hi - s.lo) * (W - 2 * P)).toFixed(1) + '" height="14" rx="3" class="gl-band"/>';
      var dots = s.pastAt.map(function (a) { return '<circle cx="' + x(a) + '" cy="14" r="4" class="gl-past"/>'; }).join('');
      var cx = Number(x(s.thisAt));
      var dia = '<path d="M' + cx + ' 5 L' + (cx + 7) + ' 14 L' + cx + ' 23 L' + (cx - 7) + ' 14 Z" class="gl-this' + (s.outside ? ' out' : '') + '"/>';
      return '<svg class="gl-strip" viewBox="0 0 ' + W + ' 28" width="' + W + '" height="28" aria-hidden="true" focusable="false">' +
        '<line x1="' + P + '" y1="14" x2="' + (W - P) + '" y2="14" class="gl-axis"/>' + band + dots + dia + '</svg>';
    }
    // Each row carries its habit code, its group (f.group, the tier) and its
    // place in the steadiness order (1 = steadiest in that list) as data-*
    // attributes, so another page can listen for clicks on .gl-link and filter
    // rows by group without parsing the text.
    function glanceRow(f, kind, i) {
      var line = kind === 'alike' ? EV.alikeLine(f) : (EV.differenceLine(f) || EV.oneLine(f));
      var grp = typeof f.group === 'number' ? ' data-group="' + f.group + '"' : '';
      return '<li class="gl-row" data-code="' + esc(f.code) + '"' + grp + ' data-rank="' + (i + 1) + '">' +
        '<a class="gl-link" href="#ex-' + esc(f.code) + '" data-code="' + esc(f.code) + '">' +
        '<span class="gl-name">' + esc(EV.clean(f.name, f.code)) + '</span>' +
        (line ? '<span class="gl-line">' + esc(line) + '</span>' : '') + '</a>' + stripSVG(EV.strip(f), f.name) + '</li>';
    }
    // opts.steady: window.HabitSteadiness; opts.words: this paper's word count;
    // opts.alikeTitle / opts.diffTitle: the two list headings.
    function glanceHTML(ev, opts) {
      var o = opts || {};
      var g = EV.glance(ev, 4, topList(ev), o.steady, o.words);
      if (!g.alike.length && !g.different.length) return '';
      var col = function (list, kind, title, sub, none) {
        return '<div class="gl-col ' + kind + '"><h3 class="gl-h">' + esc(title) + '</h3><p class="gl-sub">' + esc(sub) + '</p>' +
          (list.length ? '<ul class="gl-list">' + list.map(function (f, i) { return glanceRow(f, kind, i); }).join('') + '</ul>' : '<p class="none-line">' + esc(none) + '</p>') + '</div>';
      };
      var order = g.ordered
        ? '<p class="gl-order">Each list starts with the habits writers keep most steadily from paper to paper: the ones that are part of how a person writes, more than of what they write about. That order was measured on 8 published authors, not on students, and it does not say how hard a habit is to copy on purpose.</p>'
        : '';
      return '<div class="glance">' + order +
        col(g.alike, 'alike', o.alikeTitle || 'Like the past papers', g.ordered ? 'Steady habits where this paper sits with the student\u2019s own past writing.' : 'Habits where this paper sits with the student\u2019s own past writing.', 'No habit sits inside the past papers\u2019 range.') +
        col(g.different, 'diff', o.diffTitle || 'Different from the past papers', g.ordered ? 'Steady habits where this paper sits outside the student\u2019s past writing.' : 'Habits where this paper sits furthest from the past writing.', 'No habit sits outside the past papers\u2019 range.') +
        '<p class="gl-key"><span class="k-band"></span>range of the past papers <span class="k-dot"></span>one past paper <span class="k-dia"></span>this paper. Select a habit to see the sentences behind it.</p>' +
        '</div>';
    }
    function papersOf(ev) {
      return isObj(ev) && Array.isArray(ev.baseline_papers) ? ev.baseline_papers.filter(isObj) : [];
    }
    var hasQuotes = function (f) { return isObj(f) && f.kind === 'located' && (quotes(f.this_paper, 'examples').length > 0 || quotes(f.past_papers, 'examples').length > 0); };
    return { exampleHTML: exampleHTML, fewHTML: fewHTML, exampleSide: exampleSide, exampleHead: exampleHead, madeUp: madeUp, about: about, card: card, glanceHTML: glanceHTML, topList: topList, splitTop: splitTop, otherList: otherList, breakdownHTML: breakdownHTML, papersOf: papersOf, hasQuotes: hasQuotes, esc: esc };
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = make;
  else root.EvidenceCards = make(root.EvidenceView, root.HabitGuide);
})(this);
