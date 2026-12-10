/* tier-panel.js: the two side columns of Writing State after an analysis.
   Left: the tier profile's three families (Surface, Discourse, Rhetoric),
   each tier with how many of its habits are on Original's list. Right:
   "Habits to look at", the habits Original lists as furthest from the
   student's usual range (marked ?) and the habits that held steady
   (marked a tick), from the staff evidence the server already sent.
   Nothing here computes a new number: every count and value is one the
   server returned (evidence.features, evidence.all_features).

   Row shape matches EvidenceCards.glanceHTML (side-by-side thread) so that
   list can replace this one: <li class="gl-row" data-code data-group
   data-rank> holding <a class="gl-link" data-code>. */
(function (root) {
  'use strict';

  var KEY = 'ws.panel.';
  function isObj(o) { return !!o && typeof o === 'object' && !Array.isArray(o); }

  // Hide / show state of a side column, kept for this browser tab only.
  function hidden(side) {
    try { return root.sessionStorage && root.sessionStorage.getItem(KEY + side) === 'hidden'; } catch (e) { return false; }
  }
  function setHidden(side, on) {
    try { if (root.sessionStorage) root.sessionStorage.setItem(KEY + side, on ? 'hidden' : 'shown'); } catch (e) { /* private mode */ }
  }

  // Original's own top list, resolved to the full entries, in the server's
  // order, hidden habits left out (the same rule as EvidenceCards.topList).
  function topList(ev, EV) {
    if (!isObj(ev) || !Array.isArray(ev.features)) return [];
    var byCode = {};
    (Array.isArray(ev.all_features) ? ev.all_features : []).forEach(function (f) {
      if (isObj(f) && typeof f.code === 'string') byCode[f.code] = f;
    });
    return ev.features.filter(isObj).map(function (t) {
      return Object.prototype.hasOwnProperty.call(byCode, t.code) ? byCode[t.code] : t;
    }).filter(function (f) { return !(EV && EV.isHidden && EV.isHidden(f)); });
  }

  // Sorted by a measured steadiness when one is supplied (code -> number,
  // larger = writers keep it steadier), else kept in the server's order.
  function ordered(list, steadiness) {
    if (typeof steadiness !== 'function') return list.slice();
    return list.map(function (f, i) { return { f: f, i: i, s: steadiness(f.code) }; })
      .sort(function (a, b) {
        var sa = typeof a.s === 'number' && isFinite(a.s) ? a.s : -Infinity;
        var sb = typeof b.s === 'number' && isFinite(b.s) ? b.s : -Infinity;
        return sb - sa || a.i - b.i;
      }).map(function (x) { return x.f; });
  }

  // The column's lists. diff: Original's list with each habit family in one
  // place (HabitFamilies.group: the strongest member shown, the rest as
  // related chips) and only habits measured on both sides; a freed place goes
  // to the next habit outside the past papers' range. alike: habits that held
  // steady, never one listed above. notEnough: habits with too few cases to
  // compare; notCompared: habits past papers have no value for. Switched-off
  // and hidden habits are in none of them.
  function lists(ev, EV, opts) {
    var o = opts || {};
    var HF = o.families || root.HabitFamilies || null;
    var full = isObj(ev) && Array.isArray(ev.all_features) ? ev.all_features.filter(isObj) : [];
    var has = function (name) { return !!EV && typeof EV[name] === 'function'; };
    var ok = function (f) {
      return has('isComparable') ? EV.isComparable(f) && !(has('isNoneAnywhere') && EV.isNoneAnywhere(f)) : true;
    };
    var far = function (f) { return !!(isObj(f.engine_scale) && f.engine_scale.outside_past_range); };
    var top = topList(ev, EV);
    var rows = HF && typeof HF.group === 'function'
      ? HF.group(top, full, ok, far)
      : top.filter(ok).map(function (f) { return { f: f, related: [], filled: false }; });
    var diff = ordered(rows.map(function (r) {
      var copy = {};
      Object.keys(r.f).forEach(function (k) { copy[k] = r.f[k]; });
      copy.related = r.related;
      copy.filled = r.filled;
      return copy;
    }), o.steadiness);
    var seen = {};
    diff.forEach(function (f) {
      seen[f.code] = true;
      f.related.forEach(function (x) { seen[x.code] = true; });
    });
    var alike = has('steady') ? EV.steady(ev, 4, 2) : [];
    alike = ordered(alike.filter(function (f) { return isObj(f) && !seen[f.code]; }), o.steadiness);
    var shown = function (f) { return !(has('isHidden') && EV.isHidden(f)); };
    var notEnough = has('isUnmeasured')
      ? full.filter(function (f) { return EV.isActive(f) && shown(f) && EV.isUnmeasured(f); })
      : [];
    var notCompared = has('isNotCompared') ? full.filter(function (f) { return EV.isNotCompared(f) && shown(f); }) : [];
    return { diff: diff, alike: alike, notEnough: notEnough, notCompared: notCompared };
  }

  // How many habits outside the past papers' range each tier holds, from the
  // full list ({ tierKey: n }, every tier with a compared habit present).
  function outsideByTier(ev, EV, byCode) {
    var out = {};
    (isObj(ev) && Array.isArray(ev.all_features) ? ev.all_features : []).forEach(function (f) {
      var meta = isObj(f) && byCode && byCode[f.code];
      if (!meta || !EV.isComparable(f) || EV.isNoneAnywhere(f)) return;
      out[meta.tier] = (out[meta.tier] || 0) + (f.engine_scale && f.engine_scale.outside_past_range ? 1 : 0);
    });
    return out;
  }

  // tier key ("tier4", "tiercomp") as the number glanceHTML uses (4, 0).
  function tierNumber(key) {
    var m = /^tier(\d+)$/.exec(String(key || ''));
    return m ? Number(m[1]) : 0;
  }

  // How many listed habits each tier holds: { tierKey: n }.
  function countByTier(list, byCode) {
    var out = {};
    (list || []).forEach(function (f) {
      var meta = byCode && byCode[f.code];
      if (!meta) return;
      out[meta.tier] = (out[meta.tier] || 0) + 1;
    });
    return out;
  }

  // One short numbers line for a row, from the server's plain numbers only.
  function shortLine(f, EV) {
    if (!EV || typeof EV.numbersOf !== 'function') return '';
    var n = EV.numbersOf(f);
    if (!n || !n.plain || n.thisValue == null) return '';
    var range = EV.rangeText(n);
    if (!range) return '';
    var unit = n.unit && n.mode !== 'category' ? ' ' + n.unit : '';
    return 'this paper ' + n.show(n.thisValue) + ' · past ' + range + unit;
  }

  function rowsHTML(list, kind, ctx) {
    var c = ctx || {}, esc = c.esc, EV = c.EV, byCode = c.byCode || {}, tierWord = c.tierWord || function () { return ''; };
    var icon = kind === 'diff'
      ? '<span class="gl-ic q" aria-hidden="true">?</span>'
      : '<span class="gl-ic ok" aria-hidden="true">✓</span>';
    var what = kind === 'diff' ? 'Looks different: ' : 'Still like them: ';
    var nameOf = function (f) {
      var meta = byCode[f.code] || {};
      return EV && EV.clean ? EV.clean(f.name || meta.name, f.code) : (f.name || meta.name || f.code);
    };
    return '<ul class="gl-list">' + list.map(function (f, i) {
      var meta = byCode[f.code] || {};
      var name = nameOf(f);
      var line = shortLine(f, EV);
      var sub = [tierWord(meta.tier), line].filter(Boolean).join(' · ');
      // Why a habit is on the "looks different" list: Original's own list, or
      // a place freed by a family or an unmeasured habit (outside the range).
      var tags = [];
      if (kind === 'diff') {
        if (f.in_top_list && !f.filled) tags.push('on Original\u2019s list');
        if (f.engine_scale && f.engine_scale.outside_past_range) tags.push(Array.isArray(f.engine_scale.usual_range) ? 'outside usual range' : 'outside past range');
      }
      var related = kind === 'diff' && Array.isArray(f.related) && f.related.length
        ? '<span class="gl-rels"><span class="gl-rels-l">+ related:</span> ' + f.related.map(function (x) {
          return '<button type="button" class="gl-rel gl-link" data-code="' + esc(x.code) + '" aria-label="' + esc('Related: ' + nameOf(x)) + '">' + esc(nameOf(x)) + '</button>';
        }).join(' ') + '</span>'
        : '';
      return '<li class="gl-row" data-code="' + esc(f.code) + '" data-group="' + tierNumber(meta.tier) + '" data-tier="' + esc(meta.tier || '') + '" data-rank="' + (i + 1) + '">' +
        '<a class="gl-link" href="#ex-' + esc(f.code) + '" data-code="' + esc(f.code) + '" aria-label="' + esc(what + name) + '">' + icon +
        '<span class="gl-txt"><span class="gl-nm">' + esc(name) + '</span>' + (sub ? '<span class="gl-sub">' + esc(sub) + '</span>' : '') +
        (tags.length ? '<span class="gl-tag">' + esc(tags.join(' · ')) + '</span>' : '') + '</span></a>' + related + '</li>';
    }).join('') + '</ul>';
  }

  // A short box of habits that are not compared, each name opening its panel,
  // then one plain sentence saying why.
  function namesHTML(list, why, ctx) {
    var c = ctx || {}, esc = c.esc, EV = c.EV, byCode = c.byCode || {};
    if (!list.length) return '';
    return '<div class="gl-nec">' + list.map(function (f) {
      var meta = byCode[f.code] || {};
      var name = EV && EV.clean ? EV.clean(f.name || meta.name, f.code) : (f.name || meta.name || f.code);
      return '<button type="button" class="gl-nm-btn gl-link" data-code="' + esc(f.code) + '">' + esc(name) + '</button>';
    }).join('<span class="gl-dot" aria-hidden="true"> · </span>') + '<span class="gl-why">' + esc(why) + '</span></div>';
  }

  var API = {
    hidden: hidden, setHidden: setHidden, topList: topList, ordered: ordered, lists: lists,
    tierNumber: tierNumber, countByTier: countByTier, shortLine: shortLine, rowsHTML: rowsHTML,
    outsideByTier: outsideByTier, namesHTML: namesHTML
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.TierPanel = API;
})(this);
