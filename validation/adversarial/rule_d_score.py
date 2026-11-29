"""Score rule D on the battery's cells and write rows in the battery's own schema."""
from __future__ import annotations

from original.rule_d import core
from validation.adversarial import report
from validation.adversarial.rule_d_classes import Classmate, ReadingPlan, sha
from validation.adversarial.rule_d_inputs import scored_texts

FLAG_ACTION = "monitor"
CLEAR_ACTION = "no_action"
# Design section 8: what each observation keeps. The prose (summary, explanation
# lists, notes, labels) is left out: it was about six sevenths of each saved
# observation, and the opening's JSON is meant to be committed.
OBS_FIELDS = (
    "status", "reason", "index", "threshold", "reads_less_like_student",
    "configuration", "components", "classmates", "classmate_papers",
)

_COPIED = (
    "corpus", "kind", "n", "victim_id", "injected_indices", "held_baseline_indices",
    "scoring_refused", "mean_baseline_std",
)


def floor_reason(new_text: str, claimed: list[dict], peers: dict[str, list[dict]]) -> str | None:
    """The reason `core.observe` would give for `inconclusive`, or None. Mirrors the three
    floor checks at the top of `observe`; a test pins the agreement."""
    peers = {k: v for k, v in peers.items() if v}
    n_papers = sum(len(v) for v in peers.values())
    words = core.word_count(new_text)
    if not claimed:
        return "this student has no approved past papers with text."
    if len(peers) < core.MIN_PEER_STUDENTS or n_papers < core.MIN_PEER_PAPERS:
        return (
            f"the class needs at least {core.MIN_PEER_STUDENTS} other students with "
            f"{core.MIN_PEER_PAPERS} approved papers between them "
            f"(it has {len(peers)} and {n_papers})."
        )
    if words < core.MIN_NEW_WORDS:
        return (
            f"the new paper has {words} words; rule D was only measured on papers of "
            f"300 words or more."
        )
    return None


def compact(obs) -> dict:
    """An observation as the study saves it: `OBS_FIELDS` only."""
    full = obs.as_dict()
    return {k: full.get(k) for k in OBS_FIELDS}


def _admit(admission, cls) -> dict[str, list[str]]:
    kept: dict[str, list[str]] = {}
    for m in cls:
        held = set(admission.held(list(m.papers)))
        papers = [p for i, p in enumerate(m.papers) if i not in held]
        if papers:
            kept[m.writer_id] = papers
    return kept


def score_cell(
    cell, existing_row: dict, plans: list[ReadingPlan], *, cache, admission, dry_run: bool
) -> list[dict]:
    with report.live_scoring_env():
        return [_score_plan(cell, existing_row, p, cache, admission, dry_run) for p in plans]


def _score_plan(cell, existing, plan, cache, admission, dry_run) -> dict:
    baselines, holdouts, impostors = scored_texts(cell)
    row = {k: existing.get(k) for k in _COPIED}
    row["reading"] = plan.reading
    existing_leaks = set(existing.get("impostor_in_baseline") or [])
    n_imp = len(impostors)
    # Word counts (report._row writes them since 2026-11-20) let G-A2 check its
    # length match, so rule D's rows carry the same counts as the existing
    # scorer's: holdout counts follow the observed holdouts, as the holdout
    # actions and scores do; impostor counts keep every position, as the impostor
    # lists do. Rows written before then carry none, and neither do these.
    h_words_in = existing.get("holdout_words")
    i_words_in = existing.get("impostor_words")
    for name, counts, texts in (
        ("holdout_words", h_words_in, holdouts),
        ("impostor_words", i_words_in, impostors),
    ):
        if counts is not None and len(counts) != len(texts):
            raise ValueError(f"{name} has {len(counts)} counts for {len(texts)} documents")

    def words(holdout_counts):
        out = {}
        if h_words_in is not None:
            out["holdout_words"] = [] if dry_run else holdout_counts
        if i_words_in is not None:
            out["impostor_words"] = [] if dry_run else list(i_words_in)
        return out

    if existing.get("scoring_refused"):
        row.update({k: [] for k in words([])})  # nothing scored, so nothing counted
        row.update(
            holdout_obs=[{"status": "refused"} for _ in holdouts],
            impostor_obs=[{"status": "refused"} for _ in impostors],
            holdout_actions=[], holdout_scores=[], impostor_actions=[], impostor_scores=[],
            impostor_in_baseline=sorted(existing_leaks),
            leaked_positions=sorted(existing_leaks), inconclusive_positions=[],
            n_inconclusive=0, n_leak_dropped=0, class_size=0, class_ids=[],
            impostor_class_sizes=[0] * n_imp, claimed_in_class=0,
        )
        return row

    held = set(existing.get("held_baseline_indices") or [])
    claimed_texts = [t for i, t in enumerate(baselines) if i not in held]
    claimed = [cache.profile(t, f"claimed:{i}") for i, t in enumerate(claimed_texts)]
    claimed_shas = {sha(t) for t in claimed_texts}

    def peers_for(cls):
        kept = _admit(admission, cls)
        peers = {w: [cache.profile(t, f"{w}:{i}") for i, t in enumerate(ps)] for w, ps in kept.items()}
        shas = {sha(t) for ps in kept.values() for t in ps}
        return kept, peers, shas

    g_kept, g_peers, g_shas = peers_for(plan.genuine_class)

    def judge(text, peers, leak_shas, pre_leaked=False):
        if pre_leaked or sha(text) in claimed_shas or sha(text) in leak_shas:
            return {"status": "leaked"}, None
        reason = floor_reason(text, claimed, peers)
        if reason is not None:
            return {"status": "inconclusive", "reason": reason}, None
        if dry_run:
            # R20: extract what a real run would score, so an extraction failure
            # surfaces before the opening; no observation is computed.
            cache.vector(text)
            return {"status": "dry_run", "reason": None}, None
        obs = core.observe(text, cache.vector(text), claimed, peers)
        return compact(obs), obs

    def action(obs):
        return FLAG_ACTION if obs.reads_less_like_student else CLEAR_ACTION

    h_obs, h_actions, h_scores, h_words = [], [], [], []
    for i, text in enumerate(holdouts):
        d, obs = judge(text, g_peers, g_shas)
        h_obs.append(d)
        if obs is not None and obs.status == "observed":
            h_actions.append(action(obs))
            h_scores.append(obs.index)
            if h_words_in is not None:
                h_words.append(h_words_in[i])

    i_obs, i_actions, i_scores = [], [], []
    leaked, inconclusive, sizes = set(), set(), []
    for pos, text in enumerate(impostors):
        kept, peers, shas = peers_for(plan.impostor_classes[pos])
        sizes.append(len(kept))
        d, obs = judge(text, peers, shas, pre_leaked=pos in existing_leaks)
        i_obs.append(d)
        if d["status"] == "leaked":
            leaked.add(pos)
        elif d["status"] == "inconclusive" or (obs is not None and obs.status != "observed"):
            inconclusive.add(pos)
        if pos in leaked or pos in inconclusive:
            i_actions.append(CLEAR_ACTION)
            i_scores.append(None)
        elif obs is not None:
            i_actions.append(action(obs))
            i_scores.append(obs.index)
        else:  # dry run, clears the floor
            i_actions.append(CLEAR_ACTION)
            i_scores.append(None)

    if dry_run:
        in_baseline = leaked
        i_actions, i_scores = [], []
    else:
        in_baseline = leaked | inconclusive
    h_leaked = sum(o["status"] == "leaked" for o in h_obs)
    h_incon = sum(o["status"] == "inconclusive" for o in h_obs)
    row.update(
        holdout_obs=h_obs, impostor_obs=i_obs,
        holdout_actions=[] if dry_run else h_actions,
        holdout_scores=[] if dry_run else h_scores,
        impostor_actions=i_actions, impostor_scores=i_scores,
        impostor_in_baseline=sorted(in_baseline),
        leaked_positions=sorted(leaked), inconclusive_positions=sorted(inconclusive),
        n_inconclusive=h_incon + len(inconclusive),
        n_leak_dropped=h_leaked + len(leaked),
        class_size=len(g_kept), class_ids=list(g_kept), impostor_class_sizes=sizes,
        # R27: claimed papers a classmate of this reading's (admitted) genuine class
        # also has approved; sigma inflation at N=5/10 injects such papers.
        claimed_in_class=sum(sha(t) in g_shas for t in claimed_texts),
        **words(h_words),
    )
    return row
