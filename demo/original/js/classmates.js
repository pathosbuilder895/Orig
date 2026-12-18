/* Compared with classmates on the same assignment (CLASSMATE_COMPARISON).
 *
 * Renders the server's evidence.same_assignment_classmates block
 * (original/classmates.py) for the side-by-side page. Staff only; the block
 * is never sent to a student. Counts classmates, never names them, and shows
 * a place in the class, never a percentage (NORTH_STAR rule 2).
 *
 *   window.Classmates.has(ev)                 -> true when the block was sent
 *   window.Classmates.html(ev, byCode, opts)  -> the section's inner HTML
 *
 * opts: {esc, habitName(f), isHidden(f)}. byCode maps a habit code to its
 * evidence.all_features entry, for the habit's plain name.
 */
(function () {
  'use strict';
  var KEY = 'same_assignment_classmates';

  function isObj(o) { return !!o && typeof o === 'object' && !Array.isArray(o); }
  function n(v) { return typeof v === 'number' && isFinite(v) ? v : null; }
  function plural(k, one, many) { return k + ' ' + (k === 1 ? one : (many || one + 's')); }

  function has(ev) { return isObj(ev) && isObj(ev[KEY]) && typeof ev[KEY].status === 'string'; }

  function quoteTitle(t, esc) { return '“' + esc(t) + '”'; }

  function habitLine(h, f, o) {
    var name = f ? o.habitName(f) : String(h.code || '').replace(/_/g, ' ');
    name = name.charAt(0).toUpperCase() + name.slice(1);
    var dir = h.direction === 'higher' ? 'higher' : 'lower';
    var same = n(h.same_way), of = n(h.compared);
    var count = same != null && of != null
      ? same + ' of ' + plural(of, 'classmate') + ' moved the same way.'
      : '';
    return '<li data-code="' + o.esc(h.code) + '"><b>' + o.esc(name) + '</b>: ' + dir +
      ' than this student’s past papers. ' + o.esc(count) + '</li>';
  }

  // A long list is cut to its furthest SHOW habits; the rest fold away.
  var SHOW = 8;
  function list(id, items, byCode, o) {
    var line = function (h) { return habitLine(h, byCode[h.code], o); };
    var out = '<ul class="rd-list" id="' + id + '">' + items.slice(0, SHOW).map(line).join('') + '</ul>';
    if (items.length > SHOW) {
      out += '<details class="cm-more"><summary>Show ' + plural(items.length - SHOW, 'more habit') + '</summary>' +
        '<ul class="rd-list">' + items.slice(SHOW).map(line).join('') + '</ul></details>';
    }
    return out;
  }

  function html(ev, byCode, o) {
    var esc = o.esc;
    var b = ev[KEY];
    var note = typeof b.note === 'string' ? '<p class="prov-note" id="cm-note">' + esc(b.note) + '</p>' : '';
    var title = typeof b.assignment === 'string' ? b.assignment : '';
    if (b.status !== 'ready') {
      return '<p class="none-line" id="cm-inconclusive"><b>Can’t tell yet.</b> ' +
        esc(typeof b.reason === 'string' ? b.reason : 'Not enough classmates yet.') + '</p>' + note;
    }
    var k = n(b.classmates) || 0;
    var rows = (Array.isArray(b.habits) ? b.habits : []).filter(function (h) {
      if (!isObj(h) || typeof h.code !== 'string') return false;
      var f = byCode[h.code];
      return !(f && o.isHidden(f));
    });
    var only = rows.filter(function (h) { return h.whole_class !== true; });
    var whole = rows.filter(function (h) { return h.whole_class === true; });
    var out = '<p class="sec-lede">An assignment can change how everyone writes: a new kind of writing, a new topic, a different length. ' +
      'Original looked at ' + plural(k, 'classmate') + ' who also wrote ' + quoteTitle(title, esc) +
      ' and have their own past papers on file. For each habit where this paper moved away from this student’s past papers, ' +
      'it counts how many of them moved the same way from their own past papers.</p>';
    if (!rows.length) {
      out += '<p class="none-line" id="cm-none">This paper did not move far from the student’s past papers on any habit, so there is nothing to set beside the class.</p>';
    } else {
      out += '<p class="rd-sum" id="cm-sum">Of the ' + plural(rows.length, 'habit') + ' where this paper moved away from the student’s past papers, ' +
        '<b>' + whole.length + '</b> moved the same way for most of the class, so the assignment likely explains ' +
        (whole.length === 1 ? 'it' : 'them') + '. <b>' + only.length + '</b> moved for this student only.</p>';
      out += '<p class="prov-note">Each list starts with the habit that moved furthest.</p>';
      out += '<h3 class="cm-h">Moved for this student only <span>worth a closer look</span></h3>';
      out += only.length
        ? list('cm-only', only, byCode, o)
        : '<p class="none-line" id="cm-only-none">None. Every habit that moved, moved for most of the class too.</p>';
      out += '<h3 class="cm-h">The class moved here too <span>likely the assignment</span></h3>';
      out += whole.length
        ? list('cm-whole', whole, byCode, o)
        : '<p class="none-line" id="cm-whole-none">None. The class did not move the same way on any of these habits.</p>';
    }
    var p = b.position;
    if (isObj(p) && n(p.place) != null && n(p.of) != null && typeof p.words === 'string') {
      out += '<p class="rd-sum" id="cm-place"><b>Change from their own past papers:</b> this paper is ' + esc(p.words) +
        ' papers on ' + quoteTitle(title, esc) + '. Each paper was measured only against its own writer’s past papers; the closest is the one that changed least.</p>';
    }
    return out + note;
  }

  window.Classmates = { has: has, html: html, KEY: KEY };
})();
