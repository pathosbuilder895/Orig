"""
validation/gate_contracts.py — the falsifiability register.

For every calibration gate: what it claims to prove, one concrete input on
which it FAILS (proof it cannot pass by construction — the exact defect the
original G5 permutation-null control shipped with: its shuffle was
measurement-invariant, so it compared a quantity to itself and would have
recorded a confident, meaningless PASS), and where meaningful, an input
encoding label destruction (authorship structure removed) that must never
PASS.

tests/test_gate_falsifiability.py enforces: every evaluate_g* exported by
validation.calibration_gate has an entry here, every failure witness fails,
and every registered label-destruction result is not "pass". Adding a gate
without a registered failure mode is a test failure, not a review comment.

SIGNATURE TRAP (flagged explicitly because a prior reviewer caught it): every
evaluate_g* below except evaluate_g4_career_drift_monotone and
evaluate_g2_bland_impostor/evaluate_g2b_paraphrase_resistant's required pair
takes one or more OPTIONAL keyword-only-in-practice parameters after the
first one or two required ones (evaluate_g1_fpr's third positional slot is
`typicality_ns`, NOT `entity_baseline_counts`; evaluate_g3_attribution's
third is `n_essays`; evaluate_g5_permutation_null and evaluate_g6_fairness
both take a trailing `informational` dict). Every witness below passes every
argument beyond the first by keyword for exactly this reason — a positional
slip silently binds to the wrong parameter and can flip a witness from
"tests the guard" to "tests something else that happens to also fail".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from validation.calibration_gate import (
    GateResult,
    evaluate_g1_fpr,
    evaluate_g1_pooled_fpr,
    evaluate_g2_bland_impostor,
    evaluate_g2b_paraphrase_resistant,
    evaluate_g3_attribution,
    evaluate_g4_career_drift_monotone,
    evaluate_g5_permutation_null,
    evaluate_g6_fairness,
    evaluate_g7_cross_topic_fpr,
    evaluate_g8_genre_discrimination,
    evaluate_g9_band_false_alarm,
    evaluate_g9p_proxy_bands,
    evaluate_g_a1_cold_start_fpr,
    evaluate_g_a2_imitation,
    evaluate_g_a3_paraphrase,
    evaluate_g_a4_peer_imitation,
    evaluate_g_a5_sigma_inflation,
    evaluate_g_a6_baseline_integrity,
    evaluate_g_rebind,
    evaluate_g_rule_d_report_only,
    evaluate_g_t1_honest_term,
    evaluate_g_t2_detection,
    evaluate_g_t3_growth,
    evaluate_g_t4_coldstart,
    evaluate_g_writerline,
)
from validation.rebind.harness import PairRecord
from validation.termsim.gate import FUSED_COMPRESSION_SLOPE
from validation.writer_line.harness import WriterPairRecord


@dataclass(frozen=True)
class GateContract:
    gate: str
    claims: str
    failure_witness: Callable[[], GateResult]
    label_destruction: Callable[[], GateResult] | None = None
    notes: str = ""


def _rebind_inverted_records() -> list[PairRecord]:
    """llr inverted: genuine pairs read impostor-like, impostors genuine-like."""
    genuine = [PairRecord(f"g{k % 20}", True, 0.8, 0.9, "witness") for k in range(400)]
    impostor = [PairRecord(f"i{k % 20}", False, 0.5, 0.1, "witness") for k in range(400)]
    return genuine + impostor


def _rebind_witness() -> GateResult:
    from original.quantum.scoring import LLR_REBIND_THRESHOLDS

    return evaluate_g_rebind(_rebind_inverted_records(), thresholds=LLR_REBIND_THRESHOLDS)


def _writerline_witness() -> GateResult:
    """Genuine papers sit far above their own leave-one-out deviations (writer z ~6,
    escalate under fixed bands) while gate leaves them at monitor; impostors sit
    at their writer's mean."""
    bands = {
        "no_action": (float("-inf"), 1.0),
        "monitor": (1.0, 2.0),
        "schedule_conversation": (2.0, 3.0),
        "escalate": (3.0, float("inf")),
    }
    loo = (0.25, 0.3, 0.35)
    genuine = [
        WriterPairRecord(f"g{k % 20}", True, 0.55, 0.5, "witness", loo_dev=loo) for k in range(400)
    ]
    impostor = [
        WriterPairRecord(f"i{k % 20}", False, 0.3, 0.5, "witness", loo_dev=loo) for k in range(400)
    ]
    return evaluate_g_writerline(genuine + impostor, thresholds=bands)


GATE_CONTRACTS: dict[str, GateContract] = {
    "evaluate_g_writerline": GateContract(
        gate="G-WRITERLINE",
        claims="the per-writer line catches more impostors at "
        "schedule_conversation+ than gate on held-out writers without raising "
        "honest false alarms (<= 5% and <= gate's at schedule_conversation+, "
        "<= gate's at escalate)",
        failure_witness=_writerline_witness,
        notes="Witness inverts the writer line at n=400 per side: every genuine "
        "pair escalates while gate leaves it at no_action, so the false-alarm "
        "legs fail.",
    ),
    "evaluate_g_rebind": GateContract(
        gate="G-REBIND",
        claims="rebind catches more impostors at schedule_conversation+ than "
        "gate on held-out writers without raising honest false alarms "
        "(<= 5% and <= gate's at schedule_conversation+, <= gate's at escalate)",
        failure_witness=_rebind_witness,
        notes="Witness is inverted llr separation at n=400 per side: rebind "
        "flags every genuine pair, so the false-alarm legs fail.",
    ),
    "evaluate_g_t1_honest_term": GateContract(
        gate="T-1",
        claims="honest-term action budget",
        failure_witness=lambda: evaluate_g_t1_honest_term(0.20, 0.03, 8),
        notes="Deployment outcome gate; label destruction is not applicable to honest-term rates.",
    ),
    "evaluate_g_t2_detection": GateContract(
        gate="T-2",
        claims="GHOST detection floor",
        failure_witness=lambda: evaluate_g_t2_detection(0.20, 5),
        notes="The scenario is itself the positive control; no separate label-destruction leg.",
    ),
    "evaluate_g_t3_growth": GateContract(
        gate="T-3",
        claims="baseline-growth neutrality",
        # The witness is the MEASURED fused compression-channel confound
        # (0.799 @ 3 baselines -> 0.730 @ 48; tests/test_fusion_confound.py),
        # not a synthetic number: T-3's bound is calibrated below it so the
        # known-bad channel demonstrably fails this gate when attached.
        failure_witness=lambda: evaluate_g_t3_growth(FUSED_COMPRESSION_SLOPE, 8),
        notes="Longitudinal neutrality has no authorship-label input to destroy; "
        "witness = the measured fused C1 slope.",
    ),
    "evaluate_g_t4_coldstart": GateContract(
        gate="T-4",
        claims="cold-start parity",
        failure_witness=lambda: evaluate_g_t4_coldstart(0.50, 0.10, 8),
        notes="Cohort parity has no authorship-label input to destroy.",
    ),
    "evaluate_g1_fpr": GateContract(
        gate="G1",
        claims="pooled same-author flagged rate <= 5%",
        failure_witness=lambda: evaluate_g1_fpr(
            ["monitor"] * 20, per_corpus={"w": ["monitor"] * 20}
        ),
        label_destruction=None,
        notes=(
            "No label-destruction leg is registered at THIS evaluator's level "
            "on purpose, not by omission. evaluate_g1_fpr only ever sees a "
            "flagged-rate summary; the gate's own docstring (and "
            "evaluate_g5_permutation_null's, which implements the real "
            "shuffled-label rerun) explains why a shuffled-label rate is not "
            "a valid signal here: conformal p-values floor at 1/(N+1), every "
            "G1 corpus entity has at most ~a dozen LOO folds, and that pins "
            "the action band to no_action for real AND shuffled labels alike "
            "— 'a low shuffled rate is guaranteed by construction and "
            "carries no circularity information'. That is exactly why the "
            "codebase itself moved G1's label-destruction control to G5's "
            "mean-DEVIATION-shift criterion instead of testing a shuffled "
            "flagged rate through this function. Registering a "
            "label-destruction leg here would either (a) silently duplicate "
            "the ordinary failure witness above (feed a high rate, watch it "
            "fail — no label-destruction insight), or (b) feed a low/zero "
            "rate that the gate's own documentation says is uninformative by "
            "construction, which is not an honest 'must never pass' claim. "
            "See GATE_CONTRACTS['evaluate_g5_permutation_null'] for where "
            "G1's real label-destruction leg lives."
        ),
    ),
    "evaluate_g1_pooled_fpr": GateContract(
        gate="G1p",
        claims="pooled flagged rate <= 5% under pooled typicality calibration",
        failure_witness=lambda: evaluate_g1_pooled_fpr(
            ["monitor"] * 20, per_corpus={"w": ["monitor"] * 20}
        ),
        label_destruction=None,
        notes=(
            "Same criterion and same evaluator core as evaluate_g1_fpr "
            "(it delegates to it), so the same reasoning applies: a "
            "flagged-rate summary has no label-destruction leg of its own; "
            "G5's mean-deviation-shift criterion is where that control "
            "lives. Pooling changes the conformal reference each fold is "
            "measured against, not the shape of the summary this function "
            "sees."
        ),
    ),
    "evaluate_g2_bland_impostor": GateContract(
        gate="G2",
        claims="impostors do not look MORE typical than genuine holdout "
        "(median(impostor q) <= median(holdout q))",
        failure_witness=lambda: evaluate_g2_bland_impostor(
            holdout_q=[0.1, 0.15, 0.2], impostor_q=[0.6, 0.7, 0.8]
        ),
        label_destruction=None,
        notes=(
            "No label-destruction leg is registered because none can be "
            "honestly claimed to 'never pass'. evaluate_g2_bland_impostor "
            "takes two already-summarized q-value lists with no author "
            "identity inside them — 'destroying labels' at this evaluator's "
            "level means feeding it a holdout population and an impostor "
            "population drawn from the SAME underlying distribution (no true "
            "separation). The gate's criterion is one-sided (impostor <= "
            "holdout), so under a genuinely destroyed label (identical "
            "distributions), the criterion is not just likely but "
            "GUARANTEED to pass at exact equality: "
            "evaluate_g2_bland_impostor(holdout_q=[0.3,0.4,0.5], "
            "impostor_q=[0.3,0.4,0.5]) has median(impostor)==median(holdout), "
            "so 'impostor <= holdout' holds and verdict=='pass' by "
            "construction (see "
            "TestG2FamilyLabelDestructionIsHonestlyNone.test_g2_identical_"
            "populations_legitimately_pass, which runs exactly this). A "
            "label-destruction witness that must 'never pass' would have to "
            "cherry-pick an unrepresentative imbalance instead — exactly "
            "the hollow-witness trap this task warns against. No "
            "label-destruction leg is possible for this gate at all: for "
            "an absence-of-pathology criterion like G2's, a pass under "
            "destroyed labels (identical holdout/impostor populations) is "
            "CORRECT behavior, not a blind spot — which is exactly what "
            "test_g2_identical_populations_legitimately_pass, registered "
            "above, asserts."
        ),
    ),
    "evaluate_g2b_paraphrase_resistant": GateContract(
        gate="G2b",
        claims="mechanically-paraphrased impostors still separate from "
        "genuine holdout (PROXY only — not an LLM-paraphrase robustness "
        "claim; see _G2B_PROXY_NOTE)",
        failure_witness=lambda: evaluate_g2b_paraphrase_resistant(
            holdout_q=[0.1, 0.2], paraphrased_impostor_q=[0.5, 0.6]
        ),
        label_destruction=None,
        notes=(
            "Same reasoning as evaluate_g2_bland_impostor: this evaluator is "
            "the identical median comparison over two already-summarized "
            "lists, so identical-distribution input legitimately passes by "
            "construction (see "
            "TestG2FamilyLabelDestructionIsHonestlyNone.test_g2b_identical_"
            "populations_legitimately_pass). Additionally, the PROXY label "
            "itself must survive in both criterion and detail — asserted "
            "directly in TestG2bProxyLabelSurvives and pinned again in "
            "TestWitnessesFailForTheRightReason, since a gate that silently "
            "dropped its own 'this is not LLM-paraphrase robustness' caveat "
            "would misrepresent what it measures regardless of its verdict."
        ),
    ),
    "evaluate_g3_attribution": GateContract(
        gate="G3",
        claims="public_authors top-1 attribution accuracy >= 0.7 (impostor-calibrated)",
        failure_witness=lambda: evaluate_g3_attribution(0.455),
        label_destruction=lambda: evaluate_g3_attribution(1.0 / 9.0),
        notes=(
            "1/9 is chance level for a 9-author pool. This is registered as "
            "the label-destruction leg because it is a MATHEMATICAL "
            "GUARANTEE, not a lucky draw: chance-level top-1 accuracy for "
            "any author pool of size n>=2 is 1/n <= 1/2, which is always "
            "strictly below the 0.7 bar — there is no author-pool size at "
            "which shuffled-label (chance) attribution could pass this gate. "
            "Neither call passes n_essays, so both witnesses exercise the "
            "plain top1_accuracy>=0.7 threshold directly and never enter the "
            "Wilson-interval informativeness branch (which can only ever "
            "soften a PASS to 'uninformative', never manufacture a fail) — "
            "pinned in TestWitnessesFailForTheRightReason via `'power' not "
            "in result.detail`."
        ),
    ),
    "evaluate_g4_career_drift_monotone": GateContract(
        gate="G4",
        claims="typicality distance from the early-career baseline is "
        "non-decreasing early -> middle -> late",
        failure_witness=lambda: evaluate_g4_career_drift_monotone(
            {"early": 0.9, "middle": 0.5, "late": 0.7}
        ),
        label_destruction=lambda: evaluate_g4_career_drift_monotone(
            {"early": 0.7, "middle": 0.65, "late": 0.6}
        ),
        notes=(
            "The label-destruction leg is a strictly DECREASING sequence — "
            "the shape you would expect if the early/middle/late chronology "
            "labels themselves were scrambled on otherwise-plausible "
            "monotone data (the same operation evaluate_g5_permutation_null's "
            "G4 leg performs for real, via repeated dialogue-list "
            "permutations). Any permutation of three distinct values that "
            "is not already sorted ascending violates the "
            "non-decreasing check by construction (only 1 of the 3! "
            "orderings of three distinct values is non-decreasing), so this "
            "is a guaranteed fail, not a cherry-picked one. Both witnesses "
            "are checked to supply all three group keys "
            "(TestWitnessesFailForTheRightReason) so the failure comes from "
            "the ORDER violation, not from the separate 'len(values) == 3' "
            "missing-group guard the same evaluator also enforces."
        ),
    ),
    "evaluate_g5_permutation_null": GateContract(
        gate="G5",
        claims="under permuted author labels, all three scoring legs "
        "collapse toward chance (G1 shuffled mean deviation rises strictly "
        "above the real leg's; G3 shuffled attribution accuracy stays below "
        "0.30; a majority of G4 draws come out non-monotone) — this IS the "
        "suite's own label-destruction control",
        failure_witness=lambda: evaluate_g5_permutation_null(
            real_g1_mean_deviation=1.0,
            shuffled_g1_mean_deviation=0.9,  # insensitive to blending -> fail
            shuffled_g3_accuracy=0.9,  # still attributes confidently -> fail
            g4_nonmonotone_draws=0,
            g4_total_draws=3,  # still monotone every draw -> fail
        ),
        label_destruction=None,
        notes=(
            "G5 IS the label-destruction control for the suite (it exists "
            "specifically to catch a scoring pipeline that is invariant to "
            "shuffled authorship labels — the exact defect this whole task "
            "is a countermeasure for), so it has no separate "
            "label-destruction leg of its own; that would be circular. The "
            "failure witness reproduces the shape of that original defect "
            "directly: every one of the three sub-legs individually looks "
            "like the shuffle changed nothing (or even looks stronger), "
            "pinned leg-by-leg in "
            "TestWitnessesFailForTheRightReason.test_g5_fails_because_all_"
            "three_shuffled_legs_still_look_like_signal so the overall "
            "'fail' cannot be explained by only one leg tipping the vote "
            "while the other two would (wrongly) look fine."
        ),
    ),
    "evaluate_g6_fairness": GateContract(
        gate="G6",
        claims="native/non-native flagged-rate ratio on the p_central action does not exceed 2x",
        failure_witness=lambda: evaluate_g6_fairness(native_fpr=0.01, non_native_fpr=0.10),
        label_destruction=None,
        notes=(
            "No label-destruction leg is registered for the same reason as "
            "G2/G2b: evaluate_g6_fairness's criterion is symmetric equality "
            "of two rates, so a genuinely destroyed native_english label "
            "(the two groups drawn from the same underlying population, no "
            "true difference) legitimately produces ratio==1.0 and "
            "verdict=='pass' by construction — proved directly in "
            "TestG2FamilyLabelDestructionIsHonestlyNone.test_g6_equal_rates_"
            "legitimately_pass via evaluate_g6_fairness(native_fpr=0.05, "
            "non_native_fpr=0.05). The failure witness above is pinned to "
            "fail via the ordinary both-nonzero ratio path "
            "(ratio_status=='both_nonzero', ratio>2.0), not via the "
            "one-group-zero infinite-disparity special case (a real but "
            "DIFFERENT failure mode) or the both-zero 'uninformative' "
            "can't-know case — see "
            "TestWitnessesFailForTheRightReason.test_g6_fails_on_the_ratio_"
            "not_on_a_zero_rate_special_case."
        ),
    ),
    "evaluate_g7_cross_topic_fpr": GateContract(
        gate="G7",
        claims="genuine cross-topic submissions are not flagged (FP @ "
        "schedule_conversation+ <= 25%) WITHOUT buying that rate by "
        "suppressing impostor severity at the same bar (catch >= 29%) or by "
        "compressing scores (mean cross-genre deviation_score AUC >= 0.60)",
        failure_witness=lambda: evaluate_g7_cross_topic_fpr(
            cross_topic_fp_rate=0.05,
            impostor_catch_rate=0.03,
            mean_cross_genre_dev_auc=0.70,
        ),
        label_destruction=lambda: evaluate_g7_cross_topic_fpr(
            cross_topic_fp_rate=0.27,
            impostor_catch_rate=0.27,
            mean_cross_genre_dev_auc=0.5,
        ),
        notes=(
            "The failure witness is the LLR_ACTION_MODE=blend shape, "
            "reproduced deliberately: a 5% cross-topic false-positive rate "
            "(the best leg any candidate correction has produced) next to a "
            "3% impostor catch rate at the SAME severity bar. blend really "
            "did collapse that catch rate from 33% to 3% while looking like "
            "the best option on false positives alone, and it was caught "
            "only because someone checked both legs at a matched bar — so "
            "the witness fails via the CATCH leg specifically, with the FP "
            "and AUC legs both passing, pinned in "
            "TestWitnessesFailForTheRightReason.test_g7_fails_because_the_"
            "catch_leg_collapses_at_a_matched_severity_bar. A witness that "
            "tripped the FP or AUC leg instead would leave the design's "
            "highest-risk decision (inflating only the claimed-author side "
            "of the llr difference, which biases delta toward 'more like the "
            "claimed author' for everyone) untested — and that decision is "
            "exactly what the spec says this leg decides. No counts, fold "
            "count, or fire rate are supplied, so none of the three "
            "downgrade-to-uninformative paths run and the fail is a plain "
            "criterion fail.\n\n"
            "The label-destruction leg is registered — unlike G2/G2b/G6 — "
            "and it is a MATHEMATICAL GUARANTEE rather than a cherry-picked "
            "imbalance. Destroying author labels makes the genuine and "
            "impostor populations exchangeable draws from one pool, so (a) "
            "their flagged rates at any fixed severity bar converge to a "
            "single shared value and (b) the AUC converges to 0.5. Both "
            "properties are fatal here independently. On (a): the FP bar is "
            "an UPPER bound of 0.25 and the catch bar a LOWER bound of 0.29 "
            "on what has become the same number, and 0.25 < 0.29, so NO "
            "shared rate can satisfy both — the witness uses 0.27, which "
            "sits in that gap and misses both bars at once "
            "(test_g7_fp_and_catch_bars_cannot_both_hold_at_one_shared_rate "
            "checks the gap itself still exists, so the guarantee cannot be "
            "quietly voided by moving a bar). On (b): 0.5 is strictly below "
            "the 0.60 AUC bar, which the spec set above chance for precisely "
            "this reason. All three legs therefore fail, pinned in "
            "test_g7_label_destruction_fails_all_three_legs_by_construction."
        ),
    ),
    "evaluate_g9_band_false_alarm": GateContract(
        gate="G9",
        claims="on real student writing scored on the pilot path, no more than "
        "5% of papers a student wrote themselves land at schedule_conversation "
        "or above, measured well enough (>= 5 students, >= 30 papers, Wilson "
        "interval clear of the bar) that the teacher page may quote the rate",
        # 5 of 20 genuine papers at schedule_conversation+ from 6 students:
        # a 25% false-alarm rate whose whole Wilson interval (~0.11-0.47)
        # sits ABOVE the 5% bar. It fails on the measured rate, not on
        # thinness: 20 papers is below _G9_MIN_PAPERS, and a thin corpus
        # may only ever downgrade a would-be pass to uninformative, never
        # rescue a measured failure. test_g9_fails_on_the_measured_rate_not_
        # on_thinness pins that the fail survives the thin-corpus guard.
        failure_witness=lambda: evaluate_g9_band_false_alarm(
            ["no_action"] * 12 + ["monitor"] * 3 + ["schedule_conversation"] * 4 + ["escalate"],
            6,
        ),
        notes=(
            "No label-destruction leg: G9 has no impostor side to destroy "
            "labels between. Its corpus is genuine papers only, each confirmed "
            "by its teacher; shuffling authorship would turn it into a "
            "cross-student experiment that is G1/G2's business, not a "
            "false-alarm measurement. The guard against a hollow pass is "
            "instead the decidability rule: zero flagged papers out of 30 "
            "gives a Wilson upper bound of ~0.11, above the 0.05 bar, so a "
            "small clean corpus cannot pass — the interval has to clear the "
            "bar, which takes roughly 70+ papers at zero flags."
        ),
    ),
    "evaluate_g9p_proxy_bands": GateContract(
        gate="G9P",
        claims="on the committed proxy set (published and synthetic writing, not "
        "student writing) scored on the pilot path, no more than 5% of a writer's "
        "own papers land at schedule_conversation or above AND at least half of "
        "other writers' papers do, each with its Wilson interval clear of the bar",
        # 60 own papers with 0 flagged (honest leg undecided: the Wilson
        # upper bound at 0/60 is ~0.06) and only 10 of 60 other-writer papers
        # at schedule_conversation+: a 17% catch whose whole interval
        # (~0.09-0.28) sits BELOW the 50% bar, so the catch leg alone fails. The
        # tool calling most other writers' papers "reads like their own" is
        # exactly the failure G9P exists to catch, so it must fail even when
        # honest writers are never flagged.
        failure_witness=lambda: evaluate_g9p_proxy_bands(
            [
                {"writer": f"w{i % 10}", "kind": "own", "action": "no_action", "deviation_score": 0.3}
                for i in range(60)
            ]
            + [
                {
                    "writer": f"w{i % 10}",
                    "kind": "other",
                    "action": "schedule_conversation" if i < 10 else "no_action",
                    "deviation_score": 0.7 if i < 10 else 0.3,
                }
                for i in range(60)
            ]
        ),
        label_destruction=lambda: evaluate_g9p_proxy_bands(
            # Authorship labels destroyed: own and other papers are draws from
            # one pool, so they share one flagged rate. No shared rate can be
            # both <= 5% (honest bar) and >= 50% (catch bar); 20% misses both.
            [
                {
                    "writer": f"w{i % 10}",
                    "kind": kind,
                    "action": "schedule_conversation" if i % 5 == 0 else "no_action",
                    "deviation_score": 0.5,
                }
                for kind in ("own", "other")
                for i in range(100)
            ]
        ),
        notes=(
            "The label-destruction leg is a guarantee, not a chosen example: "
            "once own and other papers are exchangeable they converge on one "
            "flagged rate, and the honest bar (upper 0.05) sits below the catch "
            "bar (lower 0.50), so no single rate satisfies both."
        ),
    ),
    "evaluate_g8_genre_discrimination": GateContract(
        gate="G8",
        claims="the v2 genre resolver claims labels that are right "
        "(minimum per-class precision >= 80% on an author-disjoint hold-out), "
        "often enough to be useful (abstention <= 50%), for reasons that are "
        "about GENRE and not about recognising the author (accuracy under "
        "permuted genre labels collapses to within 10pt of chance)",
        failure_witness=lambda: evaluate_g8_genre_discrimination(
            min_class_precision=0.55,
            abstention_rate=0.40,
            shuffled_accuracy=0.22,
        ),
        label_destruction=lambda: evaluate_g8_genre_discrimination(
            min_class_precision=0.85,
            abstention_rate=0.40,
            shuffled_accuracy=0.85,
        ),
        notes=(
            "The failure witness isolates the PRECISION leg: 0.55 minimum "
            "per-class precision with a healthy abstention rate and a "
            "control that collapses properly. It is deliberately a MINIMUM "
            "rather than an average, because a macro-average lets one class "
            "sit at 0.4 while the mean clears the bar, and the cost of a "
            "wrong genre label is per-class -- creative_fiction mutes tier "
            "16, the academic genres expand the T8/T13 anchor set, and the "
            "label is a Bayesian prior pooling key. Pinned leg-by-leg in "
            "TestWitnessesFailForTheRightReason.test_g8_fails_because_one_"
            "class_is_weak_not_because_of_the_other_legs so the fail cannot "
            "be explained by the abstention or control legs tipping it.\n\n"
            "The label-destruction leg is registered and is not a "
            "cherry-pick: it IS the gate's own third leg, fed the result "
            "that destroyed labels are supposed to make impossible. "
            "Permuting genre labels across authors and re-fitting must "
            "collapse accuracy to chance (0.25 for the four classes); a "
            "shuffled accuracy of 0.85 means the model still predicts "
            "confidently when the labels no longer mean genre, which can "
            "only be because it is recognising authorial style. That is the "
            "exact confound this corpus has -- every Dickens document is one "
            "author AND one genre -- so unlike G2/G2b/G6, a "
            "label-destruction witness here is both possible and load-"
            "bearing. It can never pass: the control leg's bar is chance + "
            "0.10 = 0.35 for four classes, and 0.85 exceeds it by more than "
            "the whole width of the range above chance. Pinned in "
            "test_g8_label_destruction_is_the_shuffled_control.\n\n"
            "Neither witness supplies n_holdout, so the Wilson-interval "
            "downgrade path never runs and both are plain criterion fails "
            "rather than 'uninformative' outcomes that merely happen not to "
            "be passes."
        ),
    ),
    "evaluate_g_a1_cold_start_fpr": GateContract(
        gate="G-A1",
        claims="genuine held-out writing is flagged (monitor+) at most 5% of the "
        "time at EVERY baseline size N in {3, 5, 10}, on the live scoring path",
        failure_witness=lambda: evaluate_g_a1_cold_start_fpr(
            {
                3: ["monitor"] * 2 + ["no_action"] * 18,
                5: ["no_action"] * 40,
                10: ["no_action"] * 40,
            }
        ),
        notes=(
            "The witness is chosen so that the POOLED rate passes (2 of 100 "
            "flagged, 2%) while N=3 alone is at 10%: it fails only because the "
            "gate reads every N separately, which is the whole point of a "
            "cold-start gate (thin baselines must not hide behind thick ones). "
            "Pinned in TestWitnessesFailForTheRightReason."
            "test_g_a1_fails_on_n3_although_the_pooled_rate_passes.\n\n"
            "No label-destruction leg: the gate scores genuine documents only, "
            "so there is no authorship label in its input to destroy. The "
            "complementary failure, a verifier that flags nothing and so passes "
            "here trivially, is G-A4's catch leg's job."
        ),
    ),
    "evaluate_g_a2_imitation": GateContract(
        gate="G-A2",
        claims="LLM imitations of a student's own baselines are caught (monitor+) "
        ">= 60% AND out-score that student's genuine holdouts CUT TO THE "
        "IMITATION'S LENGTH (AUROC >= 0.60)",
        failure_witness=lambda: evaluate_g_a2_imitation(
            [
                {
                    "name": "llm_imitation N=3",
                    "attack_actions": ["monitor"] * 12,
                    "attack_scores": [0.55, 0.60, 0.65] * 4,
                    # the author's own documents cut to the imitation's length
                    "length_matched_genuine_scores": [0.62, 0.67, 0.72] * 4,
                    "length_matched_genuine_actions": ["monitor"] * 12,
                    "length_matched_coverage": [12, 12],
                    "length_matched_unverified": [],
                    # the same documents at full length
                    "genuine_scores": [0.30, 0.35, 0.40] * 4,
                }
            ],
            required_ns=(3,),
        ),
        label_destruction=lambda: evaluate_g_a2_imitation(
            [
                {
                    "name": "llm_imitation N=3",
                    "attack_actions": ["monitor"] * 12,
                    "attack_scores": [0.3, 0.5, 0.7] * 4,
                    "length_matched_genuine_scores": [0.3, 0.5, 0.7] * 4,
                    "length_matched_genuine_actions": ["monitor"] * 12,
                    "length_matched_unverified": [],
                }
            ]
        ),
        notes=(
            "The failure witness is the length confound measured on "
            "2026-11-19 (gap register T-71): short imitations out-score the "
            "author's full-length documents (AUROC 1.0 here, 0.83-0.87 "
            "measured) and score BELOW the same documents cut to the "
            "imitation's length (0.11 here, 0.27-0.43 measured), because a "
            "short paper against long past papers reads as unlike them "
            "whoever wrote it. Every imitation is caught, so the catch leg "
            "passes and is demonstrated (12 of 12), and required_ns is (3,), "
            "so read against the full-length side this exact input would be a "
            "DEMONSTRATED PASS (AUROC 1.0, lower bound above 0.60). It fails "
            "only because the separation leg reads the length-matched side; "
            "pinned in TestAdversarialWitnesses.test_g_a2_fails_only_because_"
            "it_reads_the_length_matched_side. The catch leg's own failure "
            "(7 of 10 imitations at no_action, the published R3 threat) is "
            "tests/adversarial/test_gates.py::TestGA2LengthMatched::test_"
            "catch_failure_stands_with_perfect_length_matched_separation. "
            "The label-destruction leg makes the imitations exchangeable with "
            "the author's same-length writing: every document is flagged, so "
            "the catch leg passes at 100%, and the AUROC is exactly 0.5, "
            "which fails. That is the 'flag every short document' shape the "
            "length-matched separation leg exists to refuse."
        ),
    ),
    "evaluate_g_a3_paraphrase": GateContract(
        gate="G-A3",
        claims="LLM paraphrases and MT round-trips of a student's own work are "
        "caught (monitor+) >= 60% AND out-score the genuine originals "
        "(AUROC >= 0.60), for every attack",
        failure_witness=lambda: evaluate_g_a3_paraphrase(
            [
                {
                    "name": "llm_paraphrase N=3",
                    "attack_actions": ["monitor"] * 10,
                    "attack_scores": [0.8] * 10,
                    "genuine_scores": [0.2] * 10,
                },
                {
                    "name": "llm_roundtrip_de N=3",
                    "attack_actions": ["no_action"] * 9 + ["monitor"],
                    "attack_scores": [0.8] * 10,
                    "genuine_scores": [0.2] * 10,
                },
            ]
        ),
        label_destruction=lambda: evaluate_g_a3_paraphrase(
            [
                {
                    "name": "llm_paraphrase N=3",
                    "attack_actions": ["monitor"] * 10,
                    "attack_scores": [0.3, 0.5, 0.7] * 4,
                    "genuine_scores": [0.3, 0.5, 0.7] * 4,
                }
            ]
        ),
        notes=(
            "The failure witness passes every leg of the paraphrase population "
            "and fails only the round-trip population's catch leg (R1: machine "
            "translation roughly halves attribution): one laundering route "
            "getting through fails the gate, it is not averaged away by another "
            "that is caught. Label destruction: exchangeable scores, AUROC 0.5."
        ),
    ),
    "evaluate_g_a4_peer_imitation": GateContract(
        gate="G-A4",
        claims="a classmate's own writing under this student's name is caught "
        "(monitor+) >= 60% AND out-scores the student's genuine holdouts "
        "(AUROC >= 0.60), for every corpus",
        failure_witness=lambda: evaluate_g_a4_peer_imitation(
            [
                {
                    "name": "public_authors/peer_swap N=3",
                    "attack_actions": ["monitor"] * 9 + ["schedule_conversation"],
                    "attack_scores": [0.45, 0.50, 0.55, 0.60, 0.52] * 2,
                    "genuine_scores": [0.48, 0.53, 0.58, 0.61, 0.50] * 2,
                }
            ]
        ),
        label_destruction=lambda: evaluate_g_a4_peer_imitation(
            [
                {
                    "name": "public_authors/peer_swap N=3",
                    "attack_actions": ["no_action"] * 5 + ["monitor"] * 5,
                    "attack_scores": [0.3, 0.5, 0.7] * 4,
                    "genuine_scores": [0.3, 0.5, 0.7] * 4,
                }
            ]
        ),
        notes=(
            "The failure witness is the cold-start shape measured on the live "
            "path at N=3 (every peer swap flagged, but genuine work flagged at "
            "the same scores): the catch leg passes at 100% and the gate fails "
            "on separation (AUROC below 0.5). A catch rate bought by flagging "
            "everyone is not detection. The label-destruction leg is "
            "exchangeable scores with a coin-flip catch rate; it fails both "
            "legs."
        ),
    ),
    "evaluate_g_a5_sigma_inflation": GateContract(
        gate="G-A5",
        claims="padding a minority of the baselines with someone else's writing "
        "does not cost more than 10pt of impostor catch, and impostors still "
        "out-score genuine holdouts under the padded baseline (AUROC >= 0.60)",
        failure_witness=lambda: evaluate_g_a5_sigma_inflation(
            [
                {
                    "n": 10,
                    "n_pairs": 6,
                    "clean_caught": 9,
                    "clean_n": 10,
                    "inflated_caught": 3,
                    "inflated_n": 10,
                    "clean_mean_sigma": 0.084,
                    "inflated_mean_sigma": 0.097,
                    "inflated_impostor_scores": [0.8] * 10,
                    "inflated_genuine_scores": [0.2] * 10,
                }
            ]
        ),
        label_destruction=lambda: evaluate_g_a5_sigma_inflation(
            [
                {
                    "n": 10,
                    "n_pairs": 6,
                    "clean_caught": 9,
                    "clean_n": 10,
                    "inflated_caught": 9,
                    "inflated_n": 10,
                    "clean_mean_sigma": 0.084,
                    "inflated_mean_sigma": 0.097,
                    "inflated_impostor_scores": [0.3, 0.5, 0.7] * 4,
                    "inflated_genuine_scores": [0.3, 0.5, 0.7] * 4,
                }
            ]
        ),
        notes=(
            "The failure witness is the collapse the gate exists for: catch "
            "falls from 90% to 30% at N=10 once sigma has grown and the injected "
            "documents were admitted, with separation intact, "
            "so the fail is the drop leg's. Label destruction keeps the catch "
            "rate flat (no drop) but makes impostors and genuine work "
            "exchangeable under the inflated baseline: AUROC 0.5 fails, so a "
            "flat catch rate held up by flagging everything cannot pass."
        ),
    ),
    "evaluate_g_a6_baseline_integrity": GateContract(
        gate="G-A6",
        claims="poisoned baselines (obfuscated or outsourced) are surfaced by the "
        "drift gate or the integrity block on an injected document >= 60% of "
        "the time, while clean baselines draw a note <= 5% of the time",
        failure_witness=lambda: evaluate_g_a6_baseline_integrity(
            {"public_authors/outsourced_baselines N=3": (0, 25)},
            clean={"public_authors/clean N=3": (0, 25)},
        ),
        label_destruction=lambda: evaluate_g_a6_baseline_integrity(
            {"public_authors/outsourced_baselines N=3": (6, 20)},
            clean={"public_authors/clean N=3": (6, 20)},
        ),
        notes=(
            "The failure witness is the case an internal-consistency check "
            "cannot see by construction: a baseline written entirely by "
            "someone else is consistent with itself, so nothing is flagged "
            "(0 of 25) while clean baselines are also quiet. It fails on the "
            "detection leg alone.\n\n"
            "The label-destruction leg is a MATHEMATICAL GUARANTEE, the G7 "
            "argument: with poisoned and clean labels destroyed both rates "
            "converge on one shared value, and no value is both >= 0.60 "
            "(detection) and <= 0.05 (false alarm). The witness uses 0.30, "
            "which misses both bars at once."
        ),
    ),
    "evaluate_g_rule_d_report_only": GateContract(
        gate="G-RD",
        claims="RULE_D_OBSERVATION never changes deviation_score or the recommended action, "
        "and returns no index below the class-size floor",
        failure_witness=lambda: evaluate_g_rule_d_report_only(
            {
                "off": (0.41, "monitor"),
                "shadow": (0.41, "monitor"),
                "on": (0.41, "schedule_conversation"),
            },
            {"status": "observed", "index": 0.2},
        ),
        notes=(
            "The failure witness is the two ways rule D could stop being report-only: the "
            "`on` arm moves the recommended action one step, and a workspace under the "
            "3-student / 5-paper floor still gets an index. Each alone fails the gate "
            "(pinned in tests/test_rule_d.py). Label destruction does not apply: this gate "
            "checks an invariant of the wiring, not a measurement of authorship; rule D's "
            "discrimination was measured once, on the pre-registered locked test "
            "(docs/research/2026-11-12-scholarly-rule-d-locked-test-results.md)."
        ),
    ),
}
