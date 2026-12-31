/* read-together.js: a student's short papers read as one (READ_TOGETHER, staff only).
 *
 * The offer shows on Writing State only when the server sent evidence.class_reading.together,
 * which it does for a short paper with the switch on. The reading itself is
 * POST /students/{id}/read-together, which stores no paper and changes no score.
 * Words only: classmates are counted, never named, and no percentage is shown.
 *
 *   ReadTogether.offer(ev)               the offer {words, max_papers, min_words_each}, or null
 *   ReadTogether.earlier(entries, t, o)  papers analysed before in this browser, newest first
 *   ReadTogether.form(offer, papers, o)  the picker's inner HTML (o: {esc, who, date})
 *   ReadTogether.button(n)               the button's words for n papers in all
 *   ReadTogether.tooShort(words, offer)  the line for a pasted paper that is too short
 *   ReadTogether.named(text, titles)     the server's words with "Paper 2" as that paper's title
 *   ReadTogether.result(block, o)        the answer's inner HTML (o: {esc}) */
(function (root) {
  'use strict';
  var LIST_MAX = 6;
  var HEAD = { like: 'Reads like their past papers', cant_tell: 'Can’t tell', less_like: 'Reads less like their past papers' };

  function isObj(o) { return !!o && typeof o === 'object' && !Array.isArray(o); }
  function n(v) { return typeof v === 'number' && isFinite(v) ? v : null; }
  function count(t) { return String(t || '').split(/\s+/).filter(Boolean).length; }
  function same(t) { return String(t || '').replace(/\s+/g, ' ').trim(); }

  function offer(ev) {
    var t = isObj(ev) && isObj(ev.class_reading) ? ev.class_reading.together : null;
    return isObj(t) && n(t.words) != null && n(t.max_papers) != null && n(t.min_words_each) != null ? t : null;
  }

  function earlier(entries, text, o) {
    var seen = {}, out = [];
    seen[same(text)] = true;
    (Array.isArray(entries) ? entries : []).slice().reverse().forEach(function (e) {
      if (!isObj(e) || typeof e.text !== 'string' || out.length >= LIST_MAX) return;
      var key = same(e.text), words = count(e.text);
      if (seen[key] || words < o.min_words_each || words > (n(o.max_words_each) || Infinity)) return;
      seen[key] = true;
      out.push({ title: typeof e.assignment === 'string' && e.assignment ? e.assignment : 'Untitled paper', at: e.timestamp, words: words, text: e.text });
    });
    return out;
  }

  function form(t, papers, o) {
    var esc = o.esc, more = t.max_papers - 1;
    var list = papers.length
      ? '<fieldset class="rt-pick"><legend>Papers you already analysed</legend>' + papers.map(function (p, i) {
        return '<label class="rt-row"><input type="checkbox" data-i="' + i + '" /><span class="rt-t">' + esc(p.title) + '</span><span class="rt-w">' + p.words + ' words' + (o.date(p.at) ? ' · ' + esc(o.date(p.at)) : '') + '</span></label>';
      }).join('') + '</fieldset>'
      : '';
    return '<p class="rt-lede">This paper is ' + t.words + ' words. That is often too little to tell who wrote it. Add ' +
      (more === 1 ? 'another new paper' : 'one or ' + (more === 2 ? 'two' : more) + ' more new papers') + ' from ' + esc(o.who) + ', and Original reads them as one.</p>' + list +
      '<details class="rt-paste"' + (papers.length ? '' : ' open') + '><summary>Paste another paper</summary>' +
      '<label class="an-lbl" for="rt-text">Another new paper by ' + esc(o.who) + '</label>' +
      '<textarea class="an-field" id="rt-text" rows="5"></textarea>' +
      '<p class="rt-hint">At least ' + t.min_words_each + ' words. Don’t add one of their past papers.</p></details>' +
      '<div class="rt-go"><button class="an-btn btn-gold" id="rt-go" type="button">' + button(1) + '</button>' +
      '<span class="an-msg" id="rt-msg" role="status" aria-live="polite"></span></div><div id="rt-out" role="region" aria-label="The papers read together" tabindex="-1" hidden></div>';
  }

  function tooShort(words, t) { return 'The pasted paper has ' + words + ' words. It needs at least ' + t.min_words_each + '.'; }

  function named(text, titles) {
    return String(text).replace(/^Papers (\d) and (\d)\b/, function (m, a, b) { return titles[a - 1] && titles[b - 1] ? titles[a - 1] + ' and ' + titles[b - 1] : m; })
      .replace(/^Paper (\d)\b/, function (m, a) { return titles[a - 1] || m; });
  }

  function button(all) { return all > 1 ? 'Read ' + all + ' papers together' : 'Read papers together'; }

  function closer(v, of) {
    return v.closer === 0 ? 'their own past papers are the closest match in the class.'
      : v.closer + ' of ' + of + ' classmates’ past papers ' + (v.closer === 1 ? 'is' : 'are') + ' closer than their own.';
  }

  function result(b, o) {
    var esc = o.esc;
    if (!isObj(b)) return '';
    var note = typeof b.note === 'string' ? '<p class="rt-hint">' + esc(b.note) + '</p>' : '';
    if (b.status !== 'ready' || !HEAD[b.reading]) {
      return '<p class="rt-ans">Can’t tell yet</p><p class="rt-sum">' + esc(typeof b.reason === 'string' ? b.reason : 'There is not enough to compare yet.') + '</p>' + note;
    }
    var of = n(b.classmates) || 0;
    var views = (Array.isArray(b.views) ? b.views : []).filter(function (v) { return isObj(v) && n(v.closer) != null; });
    return '<p class="rt-ans" data-reading="' + esc(b.reading) + '">' + HEAD[b.reading] + '</p>' +
      '<p class="rt-sum">' + esc(b.summary) + '</p>' +
      '<p class="rt-hint">' + (n(b.papers) || 0) + ' papers, ' + (n(b.words) || 0) + ' words, set against ' + (n(b.past_papers) || 0) + ' past papers and ' + of + ' classmates.</p>' +
      (views.length ? '<details class="rt-why"><summary>What Original compared</summary><ul>' + views.map(function (v) {
        return '<li><b>' + esc(v.name) + ':</b> ' + esc(closer(v, of)) + '</li>';
      }).join('') + '</ul></details>' : '') + note;
  }

  var api = { offer: offer, earlier: earlier, form: form, button: button, result: result, count: count, tooShort: tooShort, named: named };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ReadTogether = api;
})(this);
