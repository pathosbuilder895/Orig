/* habit-families.js: habits that move together, for Writing State's
   "Habits to look at" list. Several habits measure much the same thing in
   different ways: with short sentences, the variation in sentence length,
   the depth of sentence structure, subordinate clauses per sentence and
   pronouns after noun-heavy sentences all drop as well. On the list such a
   family takes one place, shown by its strongest member (the first in
   Original's order), with the others as "related" chips, so one difference
   is never counted as five. Display only: nothing here changes a score.

   Loaded by writing-state.html as window.HabitFamilies; node's unit tests
   load the same file through require(). */
(function (root) {
  'use strict';

  var FAMILIES = {
    sentence_length: {
      name: 'Sentence length',
      codes: [
        'mean_sentence_length', 'sentence_length_variance', 'burstiness', 'clause_depth_mean',
        'subordination_ratio', 'pronoun_ambiguity_rate', 'passive_voice_ratio',
      ],
    },
  };
  var BY_CODE = {};
  Object.keys(FAMILIES).forEach(function (key) {
    FAMILIES[key].codes.forEach(function (code) { BY_CODE[code] = key; });
  });

  function familyOf(code) {
    return Object.prototype.hasOwnProperty.call(BY_CODE, code) ? BY_CODE[code] : null;
  }

  // The list with each family in one place.
  //   top:   Original's own list, in its order (full entries);
  //   pool:  every entry, in the server's order (evidence.all_features);
  //   ok(f): whether an entry may be listed at all (measured on both sides);
  //   far(f): whether an entry really differs (outside the past range).
  // The list keeps as many places as Original's list had. A top habit that
  // may not be listed gives its place away; a family member after the first
  // becomes a related chip and gives its place away too. Freed places go to
  // the next entries of `pool` that are ok and far, in order. Returns
  // [{ f, related: [entry, ...], filled: bool }], `filled` true for a place
  // taken from `pool` (not on Original's list).
  function group(top, pool, ok, far) {
    var slots = (top || []).length;
    var out = [], lead = {}, used = {};
    function take(f, filled) {
      if (!f || typeof f.code !== 'string' || used[f.code]) return;
      var fam = familyOf(f.code);
      if (fam && lead[fam]) { used[f.code] = true; lead[fam].related.push(f); return; }
      if (out.length >= slots) return;
      used[f.code] = true;
      var row = { f: f, related: [], filled: filled };
      out.push(row);
      if (fam) lead[fam] = row;
    }
    (top || []).forEach(function (f) { if (ok(f)) take(f, false); });
    // A habit the score did not use never fills a place.
    (pool || []).forEach(function (f) { if (ok(f) && far(f) && f.used_in_score !== false) take(f, true); });
    return out;
  }

  var API = { FAMILIES: FAMILIES, familyOf: familyOf, group: group };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.HabitFamilies = API;
})(this);
