"""Do the two mixes add anything to a shorter list of habits?

    HF_HUB_OFFLINE=1 .venv/bin/python -m validation.writing_mixes.shorter_list

The habit-choosing thread found 41 lines (13 combined, 28 single) that tell
writers apart as well as all 79 habits compared under fs3. ``score()`` cannot
combine habits, so this reads that thread's own distance, not the product's:
each habit's move from the past-paper mean in units of the usual paper-to-paper
spread, combined habits averaged into one line, then the root mean square over
lines. The mixes are joined to it by run.py's formula, fitted on the other
half of the writers. Needs run.py's papers.pkl and counts.pkl. Report-only.
"""

from __future__ import annotations

import json
import pickle

import numpy as np

from original.constants import ALL_FEATURE_CODES as CODES
from original.features.norm_v3 import CALIBRATABLE
from original.features.opportunity import SET_ASIDE_V3
from original.quantum import writing_mixes as wm
from validation.writing_mixes import run as study

OUT = study.HERE / "shorter_list_v1.json"
COMBINED = [
    g.split()
    for g in (
        "mean_sentence_length clause_depth_mean subordination_ratio",
        "type_token_ratio hapax_legomena_rate char_trigram_entropy",
        "avg_word_length latinate_ratio nominalization_density perplexity_proxy",
        "function_word_ratio stop_word_ratio",
        "discourse_marker_density transition_density",
        "epistemic_certainty_ratio assertion_density hedging_density",
        "pos_bigram_entropy pos_trigram_entropy",
        "stress_entropy_unigram stress_entropy_bigram vowel_sonority_ratio",
        "clausulae_consistency clausula_shape_preference",
        "source_integration_style appeal_to_authority_density",
        "lexical_chain_density semantic_field_concentration cohesion_device_ratio",
        "counter_argument_ratio claim_density structural_centrist_penalty",
        "additive_ratio adversative_ratio causal_ratio temporal_ratio",
    )
]
DROPPED = set(
    "theological_register_score arc_resolution_score clausula_type_consistency ibid_usage_rate "
    "citation_style_consistency signal_verb_entropy signal_verb_assertiveness source_loyalty_index "
    "paraphrase_density citation_position_pref abbreviation_tendency comma_splice_rate "
    "paragraph_topic_position catastrophe_index polysyndeton_ratio".split()
)
# Set aside by that thread's newer counting rules (8), not yet by this branch's.
NEWER_SET_ASIDE = set(
    "article_omission_rate conclusion_strategy_score error_topology_consistency "
    "filler_hedge_cluster_rate".split()
)


def main() -> None:
    rows = pickle.loads(study.OUT.read_bytes())
    counts = pickle.loads(study.COUNTS.read_bytes())
    used = [c for c in CODES if c in CALIBRATABLE and c not in SET_ASIDE_V3 | NEWER_SET_ASIDE]
    pos = {c: CODES.index(c) for c in used}
    inside = {c for g in COMBINED for c in g}
    lists = {
        "all": [[c] for c in used],
        "shorter": COMBINED + [[c] for c in used if c not in inside | DROPPED],
    }
    x = np.array([r["fs3"] for r in rows], dtype=float)
    for i, r in enumerate(rows):
        x[i, [CODES.index(c) for c in r["unmeasured"]]] = np.nan
    ts = study.trials(rows)
    h = np.array([study.half(t["writer"]) for t in ts])
    own = np.array([t["own"] for t in ts])
    case = np.array([t["case"] for t in ts])
    who = np.array([t["writer"] for t in ts])
    human = [i for i, r in enumerate(rows) if r["group"] in ("general", "theology")]
    base = {k: np.zeros(len(ts)) for k in lists}
    joined = {k: np.zeros(len(ts)) for k in lists}
    with np.errstate(all="ignore"):
        import warnings

        warnings.simplefilter("ignore")
        for test in (0, 1):
            fit_rows = [i for i in human if study.half(rows[i]["writer"]) != test]
            d = x[fit_rows].copy()
            names = np.array([rows[i]["writer"] for i in fit_rows])
            for w in set(names):
                d[names == w] -= np.nanmean(d[names == w], axis=0)
            spread = np.maximum(np.sqrt(np.nanmean(d**2, axis=0)), 0.05)
            ref = study.fit_profiles([counts[rows[i]["text"]] for i in fit_rows])
            z = np.zeros((len(ts), x.shape[1]))
            for k, t in enumerate(ts):
                past = x[list(t["past"])]
                m = np.nanmean(past, axis=0)
                m[(~np.isnan(past)).sum(axis=0) < 2] = np.nan
                z[k] = (x[t["new"]] - m) / spread
            z = np.clip(z, -6, 6)
            mix = np.array([study._dist(rows, counts, t, ref) for t in ts])
            for name, lines in lists.items():
                per_line = np.array(
                    [np.nanmean(z[:, [pos[c] for c in g]] ** 2, axis=1) for g in lines]
                )
                dist = np.sqrt(np.nanmean(per_line, axis=0))
                fit = (h != test) & (case == "usual") & ~np.isnan(mix).any(axis=1)
                b = study.fit_base(np.column_stack([dist, mix])[fit], ~own[fit], who[fit])
                sel = h == test
                base[name][sel] = dist[sel]
                joined[name][sel] = [
                    wm.joined(dist[i], wm.MixDistances(*mix[i]), b) for i in np.where(sel)[0]
                ]
    out: dict = {
        "lines": {k: len(v) for k, v in lists.items()},
        "left_out_too_short": int(np.isnan(joined["all"]).sum()),
    }
    none = np.zeros(len(ts), dtype=bool)
    for c in ("usual", "short", "one_topic"):
        # A comparison with a paper too short for the mixes is left out of both sides.
        m = (case == c) & ~np.isnan(joined["all"])
        sub = [ts[i] for i in np.where(m)[0]]

        def read(v, m=m, sub=sub):
            return study.by_writer(sub, v[m], none[m])

        out[c] = {
            "shorter list instead of all": study.compare(read(base["all"]), read(base["shorter"])),
            "all, mixes added": study.compare(read(base["all"]), read(joined["all"])),
            "shorter list, mixes added": study.compare(
                read(base["shorter"]), read(joined["shorter"])
            ),
        }
        for v in out[c].values():
            del v["own_flagged"], v["other_flagged"]
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
