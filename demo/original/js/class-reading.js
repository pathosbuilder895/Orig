/* The paper set against this student's past papers and the class's (CLASS_READING).
 *
 * Renders the server's evidence.class_reading block (original/class_reading.py)
 * for the side-by-side page. Staff only; the block is never sent to a student.
 * Counts classmates, never names them, and shows no percentage (NORTH_STAR rule 2).
 *
 *   window.ClassReading.has(ev)        -> true when the block was sent
 *   window.ClassReading.html(ev, opts) -> the section's inner HTML (opts: {esc})
 */
(function () {
  'use strict';
  var KEY = 'class_reading';

  function isObj(o) { return !!o && typeof o === 'object' && !Array.isArray(o); }
  function n(v) { return typeof v === 'number' && isFinite(v) ? v : null; }

  function has(ev) { return isObj(ev) && isObj(ev[KEY]) && typeof ev[KEY].status === 'string'; }

  function closerLine(closer, of) {
    if (closer === 0) return 'This student’s own past papers are the closest match in the class.';
    return closer + ' of ' + of + ' classmates’ past papers ' + (closer === 1 ? 'is' : 'are') +
      ' closer to this paper than the student’s own.';
  }

  function html(ev, o) {
    var esc = o.esc, b = ev[KEY];
    var note = typeof b.note === 'string' ? '<p class="prov-note" id="cr-note">' + esc(b.note) + '</p>' : '';
    if (b.status !== 'ready') {
      return '<p class="none-line" id="cr-inconclusive"><b>Can’t tell yet.</b> ' +
        esc(typeof b.reason === 'string' ? b.reason : 'Not enough classmates yet.') + '</p>' + note;
    }
    var of = n(b.classmates) || 0, same = n(b.same_assignment_used) || 0;
    var out = '<p class="sec-lede">Original takes out what the whole class shares, then asks whose past papers this paper is closest to: ' +
      'this student’s, or one of ' + of + ' classmates’.</p>' +
      '<p class="rd-sum" id="cr-summary"><b>' + esc(b.summary) + '</b></p>';
    var views = (Array.isArray(b.views) ? b.views : []).filter(function (v) { return isObj(v) && n(v.closer) != null; });
    if (views.length) {
      out += '<ul class="rd-list" id="cr-views">' + views.map(function (v) {
        return '<li data-view="' + esc(v.key) + '"><b>' + esc(v.name) + ':</b> ' + esc(closerLine(v.closer, of)) + '</li>';
      }).join('') + '</ul>';
    }
    var c = b.assignment_check;
    if (isObj(c) && n(c.classmates) && n(c.unlike_themselves) != null) {
      out += '<p class="rd-sum" id="cr-assignment">Same check on the class: ' + c.unlike_themselves + ' of ' + c.classmates +
        ' classmates’ own papers on this assignment read unlike their past papers' +
        (c.moved_class === true ? '. That many means the assignment itself changed how people write.' : ', so the assignment did not change how the class writes.') + '</p>';
    }
    out += '<p class="prov-note" id="cr-class">' + (same
      ? 'What the class shares was taken from ' + same + ' classmates’ papers on this same assignment.'
      : 'What the class shares was taken from their past papers. When five or more classmates have a paper on this same assignment on file, those are used instead.') + '</p>';
    // A second opinion (WRITER_FINGERPRINT), sent only when it is switched on.
    var f = b.fingerprint;
    if (isObj(f) && typeof f.summary === 'string') {
      out += '<p class="rd-sum" id="cr-fingerprint">' + esc(f.summary) + '</p>' +
        (typeof f.note === 'string' ? '<p class="prov-note" id="cr-fingerprint-note">' + esc(f.note) + '</p>' : '');
    }
    return out + note;
  }

  window.ClassReading = { has: has, html: html };
})();
