"""Submission scoring for a student.

The Born-rule score endpoint and the sliding-window blend detector. Moved
verbatim from original/api.py; part of the /students* route group split out of
students.py for file size.
"""

from __future__ import annotations

import contextvars
import dataclasses
import logging
import os
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .. import measurement as _measurement
from .. import on_file as _on_file
from ..constants import ALL_FEATURE_CODES, FEATURE_DIM
from ..features import block_quotes as _bq
from ..features import feature_flags as _ff
from ..features import part_overrides as _po
from ..features.pipeline import extract_features, feature_vector
from ..principal import tenant_of
from ..quantum.scoring import ScoringConfig
from ..quantum.scoring import score as quantum_score
from ..schemas import (
    BlendDetectionRequest,
    BlendResultOut,
    Layer7OutputResponse,
    MeasurementOut,
    OnFilePaperOut,
    PastPaperExamplesResponse,
    ScoreSubmissionRequest,
    WindowScoreOut,
)
from ..tension_arc import analyze_tension_arc
from ._shared import (
    _api,
    _client_ip,
    _repo,
    _require_staff,
    _send_notification_email,
    _to_response,
)
from .language_guard import require_language_model

router = APIRouter()


# ── Score rate limit (T-19) ───────────────────────────────────────────────────
# Scoring is the heaviest request in the app (feature extraction, spaCy), so one
# caller looping it can starve the single-worker Starter instance. Each signed-in
# caller gets SCORE_RATE_LIMIT_PER_MINUTE scoring requests per rolling minute
# (0 turns the limit off). Real deploys only, like _shared._client_ip's proxy
# handling: off them every request runs as the one demo principal, which would
# share a single budget across the whole test suite and the zero-login demo.
# In-process memory, so it assumes the single-worker deploy (T-18).
_SCORE_LIMIT_PER_MINUTE = int(os.environ.get("SCORE_RATE_LIMIT_PER_MINUTE", "30"))
_score_calls: dict[str, list[float]] = {}


def _throttle_score(request: Request | None) -> None:
    """Raise 429 when this caller has used its scoring budget for the minute."""
    if request is None or _SCORE_LIMIT_PER_MINUTE <= 0 or not _api()._IS_REAL_DEPLOY:
        return
    p = getattr(request.state, "principal", None)
    key = f"{p.tenant_id}:{p.user_id}" if p is not None else f"ip:{_client_ip(request)}"
    now = time.monotonic()
    window = [t for t in _score_calls.get(key, []) if now - t < 60]
    if len(window) >= _SCORE_LIMIT_PER_MINUTE:
        _score_calls[key] = window
        raise HTTPException(
            status_code=429, detail="Too many scoring requests. Try again in a minute."
        )
    window.append(now)
    _score_calls[key] = window
    if len(_score_calls) > 10_000:  # bound memory under caller churn
        _score_calls.clear()


def _score_source(request: Request | None) -> str:
    """Where a scoring call came from, for shadow-soak lines only: a student's
    own practice check (/me/work, which passes no request), a student's exam
    seal, or staff. A soak should not mix practice traffic into its rates."""
    if request is None:
        return "practice"
    principal = getattr(getattr(request, "state", None), "principal", None)
    return "exam" if principal is not None and principal.role == "student" else "staff"


#: Feature code -> its position in the feature vector.
_CODE_INDEX = {code: i for i, code in enumerate(ALL_FEATURE_CODES)}


def _opportunity_count(result, mask) -> int:
    """How many features the opportunity mask itself left out ("on") or would
    leave out ("shadow"), for its audit line: the codes in
    ``unmeasured_features`` that the route's own mask marks. That list also
    names a feature the block-quote guard left out, which is no opportunity
    fault and has its own line (``block_quote_guard``). Whenever the guard
    did not apply this is ``len(unmeasured_features)``, as before the guard;
    when it did, a guarded feature the mask also marks was in the mask's own
    count anyway (score() leaves out the same compared features for both).
    0 for no mask or one of the wrong shape, which score() does not apply."""
    if mask is None or getattr(mask, "shape", None) != (FEATURE_DIM,):
        return 0
    return sum(1 for code in result.unmeasured_features or () if mask[_CODE_INDEX[code]])


def _refuse_student_session(request: Request | None) -> None:
    """Comparing a paper is for staff. The reply holds numbers a student must
    never see, and Collections no longer asks for it when an exam is sealed.
    A student's own page (``POST /me/work``) scores inside the server, with no
    request, and answers in words only."""
    principal = getattr(getattr(request, "state", None), "principal", None)
    if principal is not None and principal.role == "student":
        raise HTTPException(
            status_code=403, detail="Only staff can compare a paper with past writing."
        )


# ── Score submission ──────────────────────────────────────────────────────────


from ..approved_papers import count_approved, gate_sources, near_copy_groups  # noqa: E402
from ._shared import min_baseline_samples  # noqa: E402


def _state_to_compare(student_id: str, text: str) -> tuple[Any, _on_file.Others, int]:
    """The stored student, the past papers ``text`` may be compared with (a
    copy of ``text`` itself left out, ``original/on_file.py``) and how many of
    those are approved. 404 for no student, 422 for too few papers.

    How each past paper got in is read once here for the whole request (one
    audit and one past-papers read, none when nothing is unverified): the
    floor, the readiness report, the preliminary chip and the evidence all
    use ``Others.sources``."""
    state = _repo().get(student_id)
    if state is None:
        raise HTTPException(
            status_code=404, detail=f"Student '{student_id}' not found. Add baseline samples first."
        )
    if state.authenticated_count == 0:
        raise HTTPException(
            status_code=422,
            detail="No authenticated baseline samples found. "
            "Add at least one 'proctored' or 'verified' sample first.",
        )
    sources = gate_sources(student_id, state.samples)
    approved = _require_min_baseline(state, sources)
    others = _on_file.leave_out_copies(state, sources, text)
    if others.copies:
        # Asked again: the copy left out may be the one that stood for its set.
        others = dataclasses.replace(others, sources=gate_sources(student_id, others.state.samples))
        approved = count_approved(others.state.samples, others.sources)
        need = min_baseline_samples()
        if approved < need or others.state.authenticated_count == 0:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "already_on_file",
                    "message": _on_file.too_few_others(approved, need),
                    "required": need,
                    "have": approved,
                },
            )
    return state, others, approved


def _require_min_baseline(state, sources: list[str] | None) -> int:
    """Refuse with 422 below the floor; return the approved count otherwise.

    Counts approved papers only (rule B, original/approved_papers.py): a
    trusted provenance, or a shared paper / take-home sitting a teacher
    approved; only a student's own self-upload is left out. ``sources`` is
    the request's one lookup (``gate_sources``); ``None`` (the lookup failed)
    counts no ``unverified`` sample."""
    _min_baseline = min_baseline_samples()
    have = count_approved(state.samples, sources)
    if have < _min_baseline:
        # Too few approved papers to know this student's normal range: return
        # a clear "insufficient baseline" state instead of a number. With two
        # papers the false-flag rate roughly triples in simulation. A
        # student's own self-upload is on file but does not count here.
        raise HTTPException(
            status_code=422,
            detail={
                "code": "insufficient_baseline",
                "message": (
                    f"Original needs at least {_min_baseline} approved baseline papers "
                    f"before it can compare new writing; this student has {have}."
                ),
                "required": _min_baseline,
                "have": have,
            },
        )
    return have


@router.post("/students/{student_id}/score", response_model=Layer7OutputResponse)
def score_submission(
    student_id: str,
    req: ScoreSubmissionRequest,
    force: bool = False,
    request: Request = None,  # injected by FastAPI; None for in-process callers
):
    """Score one paper against the student's past papers.

    Runs in a copy of the current context so the measurement chosen for this
    score (original/measurement.py, a ContextVar) ends with it."""
    return contextvars.copy_context().run(_score_submission, student_id, req, force, request)


def _part_choice(req: ScoreSubmissionRequest, request: Request | None):
    """The teacher's choice of parts for this paper (features/part_overrides.py),
    or None. ``exclude_ranges`` / ``include_ranges`` are a teacher's control:
    a student session that sends either gets 403. Empty or null is no choice.
    A choice is refused with 409 unless MATTER_SPLITTER_ENABLED and
    PAPER_PROFILE_ENABLED are both on, and with 422 when it does not fit the
    text. Nothing is scored on a refusal."""
    if req.exclude_ranges is None and req.include_ranges is None:
        return None
    principal = getattr(getattr(request, "state", None), "principal", None)
    if principal is not None and principal.role == "student":
        raise HTTPException(
            status_code=403, detail="Only staff can choose which parts of a paper are measured."
        )
    if not req.exclude_ranges and not req.include_ranges:
        return None
    if not _po.switches_on():
        raise HTTPException(
            status_code=409,
            detail="Choosing the parts of a paper is turned off on this deployment.",
        )
    try:
        return _po.validate(req.text, req.exclude_ranges, req.include_ranges)
    except _po.OverrideError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _score_submission(student_id: str, req: ScoreSubmissionRequest, force: bool, request):
    require_language_model()
    _refuse_student_session(request)
    _throttle_score(request)
    _choice = _part_choice(req, request)
    # ``stored`` is only for the student's own records (the default paper name,
    # Rule D's rows). Everything compared below comes from ``others``.
    stored, others, approved = _state_to_compare(student_id, req.text)
    state, sources = others.state, others.sources
    gate_state = state  # the state ``sources`` describe, one entry per sample

    # ── Versioned measurements (original/measurement.py) ──────────────────────
    # Default (both measurement switches off): plan.used == "v1", the state is
    # unchanged and nothing is stamped. Otherwise the requested measurement is
    # used only when every past paper has it, and everything below (this
    # paper, evidence re-reads, peer texts) is measured the same way.
    plan = _measurement.plan_for(state)
    state = plan.state
    _ff.set_measurement(plan.used)
    # This paper's text as it is measured: carrying the teacher's choice of
    # parts from this request, if any (features/part_overrides.py). Past
    # papers carry their own stored choices (part_overrides.text_of); a choice
    # applies only to the splitter's measurement with both switches on.
    _text = _po.chosen(req.text, _choice)
    _n_tokens = len(req.text.split())
    if _ff.is_text_v3(plan.used):
        # Match the denominator used by the FS3 extractors, including a
        # teacher's local exclusions. A long quotation cannot supply support.
        from ..features.preprocess import preprocess
        from ..features.tier1 import TextDoc

        body = TextDoc(preprocess(_text)[0])
        _n_tokens = body.word_count
        if not _n_tokens or not body.sentence_count:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "insufficient_prose",
                    "message": "Not enough body prose to compare. Check the excluded passages.",
                },
            )

    # Results are recomputed on every request. Keep the legacy `force` query
    # parameter for client compatibility; there is no persisted result cache.
    submission_id = req.submission_id or f"{student_id}_submission_{stored.sample_count}"

    # ── Phase 5: adaptive-context orchestrator (env-flag gated) ───────────────
    # When both CONTEXT_MANIFEST_ENABLED and ADAPTIVE_WEIGHTS_ENABLED are
    # unset, the orchestrator short-circuits to plain extract_features +
    # feature_vector, preserving Phase 1 byte-identical behaviour.
    enable_manifest = os.environ.get("CONTEXT_MANIFEST_ENABLED") == "1"
    enable_adaptive = os.environ.get("ADAPTIVE_WEIGHTS_ENABLED") == "1"
    # 2026-08 cross-genre study (validation/genre_crossgenre_2026-08/) — off
    # by default and NOT yet validated against real student submissions; see
    # weighting.GENRE_MISMATCH_ATTENUATE_TIERS for what this does and why.
    enable_genre_invariant = os.environ.get("GENRE_INVARIANT_WEIGHTS_ENABLED") == "1"

    try:
        from ..context.pipeline import run_adaptive_pipeline

        adaptive = run_adaptive_pipeline(
            text=_text,
            state=state,
            submission_id=submission_id,
            keystroke_data=req.keystroke_data,
            enable_manifest=enable_manifest,
            enable_adaptive_weights=enable_adaptive,
            enable_genre_invariant_weights=enable_genre_invariant,
        )
        feat_dict = adaptive.feat_dict
        vec = adaptive.vector
        manifest = adaptive.manifest
        adaptive_weights = adaptive.adaptive_weights
    except Exception as e:
        # Catastrophic orchestrator failure → fall through to the legacy path.
        # This guarantees that nothing in the new context layer can take down
        # the scoring endpoint, no matter how broken a resolver gets.
        logging.getLogger(__name__).warning(
            "Adaptive pipeline failed for %s: %s — falling back to Phase 1",
            submission_id,
            e,
        )
        feat_dict = extract_features(_text, keystroke_data=req.keystroke_data)
        vec = feature_vector(_text, keystroke_data=req.keystroke_data)
        manifest = None
        adaptive_weights = None

    manifest_dict = manifest.to_dict() if manifest is not None else None

    # ── Shared all_states() lookup (I3, 2026-08 fix pass) ─────────────────────
    # store.all_states() does a full-table select and JSON-deserializes every
    # student, including all sample texts. Three signals below each want the
    # full cohort (impostor pool, style-authorship, fused score); calling
    # _repo().all_states() separately at each site tripled that cost on every
    # submission. Computed at most once, lazily — most scoring calls have at
    # least one of the three consumers off, and a request with all three off
    # should not pay for the query at all.
    #
    # Scoped to the claimed student's own tenant (Phase 3 perf fix, 2026-09):
    # all three consumers (build_impostor_stats, fusion peer selection,
    # style-authorship) immediately discard any state outside
    # tenant_of(student_id) — see their own tenant_of() filters — so pulling
    # every OTHER tenant's rows and text off disk just to throw them away was
    # pure waste, and grows linearly with total tenant count on a multi-
    # tenant deployment. Filtering at the SQL layer instead is transparent to
    # every caller here: identical results, less work.
    _stored_states_cache: list | None = None
    _all_states_cache: list | None = None

    def _stored_states() -> list:
        """The workspace's students as stored, for the readings that always use the
        v1 counts: a classmate not yet measured the way this score is still counts."""
        nonlocal _stored_states_cache
        if _stored_states_cache is None:
            _stored_states_cache = _repo().all_states(tenant_id=tenant_of(student_id))
        return _stored_states_cache

    def _all_states() -> list:
        nonlocal _all_states_cache
        if _all_states_cache is None:
            _all_states_cache = _stored_states()
            if plan.used != _measurement.DEFAULT:
                _all_states_cache = _measurement.states_measured_as(_all_states_cache, plan.used)
        return _all_states_cache

    # Rule D and the class reading read v1 counts whatever the score uses; the new
    # paper is then counted that way once, for both.
    _standard_vec: Any = vec if plan.used == _measurement.DEFAULT else None

    def _standard_vector() -> Any:
        nonlocal _standard_vec
        if _standard_vec is None:
            with _ff.measuring(_measurement.DEFAULT):
                _standard_vec = feature_vector(req.text)
        return _standard_vec

    # ── Explicit null model (rank-and-null work, production wiring) ───────────
    # NULL_MODEL=impostor: pool authenticated baseline vectors from the
    # claimed student's same-tenant peers into a diagonal-Gaussian impostor
    # cohort (original/quantum/null_pool.py); quantum_score() then attaches
    # llr_deviation_score — "fits this student vs fits a typical classmate".
    # None below the cold-start floors (3 peers / 5 vectors) and on any
    # failure. As of 2026-08, ScoringConfig.llr_action_mode defaults to
    # "gate" — a real llr_deviation_score CAN now downgrade the recommended
    # action one severity step (never deviation_score itself, never upgrade);
    # see ScoringConfig.llr_action_mode's docstring in quantum/scoring.py.
    _scoring_config_env = ScoringConfig.from_env()

    # CHARACTERISTIC_WEIGHTS also needs the peer pool — its factor is
    # sigma_null / baseline_std — and abstains to identity without one. Build
    # it for that flag too, or the mechanism would be silently inert on any
    # deployment that hasn't also set NULL_MODEL=impostor (demo mode does;
    # a bare production deploy does not). Handing impostor_stats to score()
    # cannot by itself change anything else: _llr_deviation stays gated on
    # null_model == "impostor" independently.
    _impostor_stats = None
    if (
        _scoring_config_env.null_model == "impostor"
        or _scoring_config_env.characteristic_weights != "off"
    ):
        try:
            from ..quantum.null_pool import build_impostor_stats

            if (
                _scoring_config_env.characteristic_weights == "shadow"
                and _scoring_config_env.null_model != "impostor"
            ):
                # Shadow is report-only, but all_states() is a full table scan
                # plus JSON deserialization. Amortise that soak-only cost for
                # a few seconds; baseline writes bust the tenant entry in
                # _shared._persist_state_or_503. Enabled/on semantics and the
                # action-capable null model always use a fresh cohort.
                from ..quantum import impostor_cache

                _hit, _impostor_stats = impostor_cache.get(student_id)
                if not _hit:
                    _impostor_stats = build_impostor_stats(student_id, _all_states())
                    impostor_cache.put(student_id, _impostor_stats)
            else:
                _impostor_stats = build_impostor_stats(student_id, _all_states())
        except Exception:
            logging.getLogger(__name__).exception(
                # Two consumers now depend on this pool, and which ones are
                # live depends on the flags — naming only the llr route here
                # is actively misleading during the one incident where
                # anyone reads this line.
                "impostor pool build failed for %s — dependent signals skipped "
                "(null_model=%s characteristic_weights=%s)",
                student_id,
                _scoring_config_env.null_model,
                _scoring_config_env.characteristic_weights,
            )

    # ── ScoringConfig persistence lookups (WS-7 step 1) ───────────────────────
    # scoring.py no longer reaches into store directly — resolve the same two
    # lookups here, gated behind the same flags scoring.py used to check
    # internally, and pass the results through.
    _authentic_fidelities = None
    if _scoring_config_env.amplitude_scoring_enabled:
        _authentic_fidelities = _repo().get_authentic_fidelities(student_id)
    # Admin calibration-lab "Apply thresholds" result. Unlike the two lookups
    # above, this isn't gated behind a feature flag: it's a single indexed-
    # order row read (not a full-table scan like build_impostor_stats), and
    # it's self-gating — None (no tuned set ever applied, the state of every
    # deployment today) reproduces the static ACTION_THRESHOLDS bands inside
    # _recommend() exactly, so fetching it unconditionally is byte-identical
    # to before on every existing deployment.
    _tuned_action_thresholds = _repo().get_active_tuned_thresholds()
    _genre_stats = None
    if _scoring_config_env.bayesian_prior_enabled and state.sample_count < 10:
        _genre = (
            state.samples[-1].genre
            if state.samples and getattr(state.samples[-1], "genre", None)
            else None
        )
        if _genre:
            # Tenant-scoped: the cold-start prior pools only same-tenant
            # baselines, mirroring build_impostor_stats above. Returns None
            # more often than the old cross-tenant pool did — that's the
            # documented fallback to the student-only baseline, not an error.
            # student_id is excluded from its own prior: a population the
            # student is part of is partly a blend toward themselves, which
            # damps the correction the prior exists to make (same reason
            # build_impostor_stats drops claimed_student_id).
            _prior_tenant = tenant_of(student_id)
            _genre_stats = _repo().get_genre_stats(_genre, _prior_tenant, student_id)
            # How often that fallback actually fires was never measured:
            # scripts/measure_genre_prior_scope.py found no reachable dataset
            # with genre-labelled authenticated samples (2026-07-29), so the
            # coverage cost of tenant-scoping is still unknown. This line lets
            # the first tenant to enable the flag measure it in situ — count
            # outcome=miss against outcome=hit for the per-(tenant, genre)
            # None rate. Tenant slug and genre label only: never a student id.
            # n_students is logged alongside n_prior because it drives the
            # blend weight (scoring.py damps the prior by cohort size): the
            # pair is what a later analysis needs to check whether the damping
            # curve was set sensibly against real pools.
            logging.getLogger(__name__).info(
                "bayesian_prior outcome=%s genre=%s tenant=%s n_prior=%d n_students=%d",
                "hit" if _genre_stats is not None else "miss",
                _genre,
                _prior_tenant,
                _genre_stats["n_samples"] if _genre_stats is not None else 0,
                _genre_stats["n_students"] if _genre_stats is not None else 0,
            )
            # Cohort fallback: when no same-genre prior exists yet, fall back
            # to the genre-AGNOSTIC prior over the same tenant, with the same
            # exclusion of the student being scored. Gated separately
            # (COHORT_PRIOR_FALLBACK, default off) so the genre-keyed
            # behaviour above is byte-identical unless explicitly enabled,
            # and logged on its own line so the outcome=hit/miss coverage
            # measurement for the genre prior stays uncontaminated.
            #
            # Inside the `if _genre:` block on purpose: scoring.score() only
            # applies the prior when the submission carries a genre at all
            # (`if _genre and _prior is not None`), so resolving a cohort
            # prior for a genre-less submission would pay a full-store scan
            # for a value that is then discarded.
            if _genre_stats is None and os.environ.get("COHORT_PRIOR_FALLBACK") == "1":
                _genre_stats = _repo().get_cohort_stats(_prior_tenant, student_id)
                logging.getLogger(__name__).info(
                    "bayesian_prior_cohort_fallback outcome=%s tenant=%s n_prior=%d n_students=%d",
                    "hit" if _genre_stats is not None else "miss",
                    _prior_tenant,
                    _genre_stats["n_samples"] if _genre_stats is not None else 0,
                    _genre_stats["n_students"] if _genre_stats is not None else 0,
                )
    _scoring_config = dataclasses.replace(
        _scoring_config_env,
        authentic_fidelities=_authentic_fidelities,
        genre_stats=_genre_stats,
        tuned_action_thresholds=_tuned_action_thresholds,
        # The measurement actually used: under an fs3 id the action is read
        # against FS3_ACTION_THRESHOLDS (quantum/fs3_thresholds.py).
        measurement=plan.used,
    )

    # ── Opportunity mask (OPPORTUNITY_MASK, default off) ──────────────────────
    # Which share-type measurements this paper gave no chance to occur
    # (features/opportunity.py). Computed only when the flag is not "off": it
    # re-runs a handful of the extractors' own counts over the text. A failure
    # here leaves the mask None, which score() treats exactly as flag-off.
    #
    # Under a FEATURE_SET=3 measurement (plan.used is an fs3 id) the mask is
    # always applied, as if OPPORTUNITY_MASK=on, whatever the flag says: the
    # fs3 extractor puts the bounds midpoint in place of every habit below its
    # opportunity floor, and that fixed value must never count as a
    # difference. Past papers' own unmeasured habits are left out of the mean
    # and spread by the measurement view (original/measurement.py). v1 and
    # fs2 scores are untouched.
    _opportunity_mode = _scoring_config_env.opportunity_mask
    if _ff.is_text_v3(plan.used):
        _opportunity_mode = "on"
        _scoring_config = dataclasses.replace(_scoring_config, opportunity_mask="on")
    _unmeasured_mask = None
    if _opportunity_mode != "off":
        try:
            from ..features.opportunity import unmeasured_mask

            _unmeasured_mask = unmeasured_mask(_text)
        except Exception as exc:
            if _ff.is_text_v3(plan.used):
                raise HTTPException(
                    status_code=503,
                    detail="Comparison unavailable because habit eligibility could not be checked.",
                ) from exc
            logging.getLogger(__name__).exception("opportunity mask failed: scored without it")

    # ── Block-quote transition guard (features/block_quotes.py) ───────────────
    # With the splitter's measurement in force, a .docx block quote read by
    # the new reader leaves the measured prose and counts toward
    # block_quote_rate; past papers read before that, pastes and PDFs cannot
    # show one. When this comparison mixes the two, the habit is left out of
    # it (score(leave_out=...): the past-paper mean stands in, as under
    # OPPORTUNITY_MASK=on). Each past paper is read with its own stored
    # choice of parts. Nothing is computed when the measurement in force does
    # not use the splitter. A failure here leaves the mask None, which
    # score() treats exactly as no guard.
    _leave_out = None
    if _ff.matter_splitter_enabled():
        try:
            if _bq.guard_needed(_text, [_po.text_of(s) for s in state.samples]):
                _leave_out = _bq.guard_mask()
        except Exception:
            logging.getLogger(__name__).exception("block-quote guard failed: scored without it")

    # ── Length-matched reference (LENGTH_MATCHED_BASELINE, default off) ───────
    # When past papers are at least twice the length of this one, re-measure
    # them in pieces of this paper's length (quantum/length_match.py). Built
    # only when the flag is not "off": it costs one feature extraction per
    # piece, up to LENGTH_MATCH_MAX_PIECES. Pieces are measured the way past
    # papers are (feature_vector on plain text). A failure here leaves the
    # state None, which score() treats exactly as flag-off.
    # The paper's length here is its BODY, counted as past papers are cut
    # (body_word_count). Only FS3 uses eligible prose for _n_tokens.
    _length_state = None
    _body_words = 0
    if _scoring_config_env.length_matched_baseline != "off":
        try:
            from ..quantum.length_match import body_word_count, build_length_matched_state

            _body_words = body_word_count(_text)
            _length_state = build_length_matched_state(state, _body_words, feature_vector)
        except Exception:
            logging.getLogger(__name__).exception("length match failed: scored without it")

    # ── Length-matched submission (LENGTH_MATCHED_SUBMISSION, default off) ────
    # The mirror case: when this paper's body is at least twice the median
    # past-paper body, measure it in consecutive pieces of about that length
    # and compare their mean (quantum/length_match.py). One feature
    # extraction and one opportunity count per piece, up to
    # LENGTH_MATCH_SUBMISSION_MAX_PIECES. Abstains (None) whenever a past
    # paper is twice this one's length, the length-matched baseline's case,
    # whatever that flag says. A failure here leaves it None, which score()
    # treats exactly as flag-off.
    _length_submission = None
    _sub_body_words = 0
    if _scoring_config_env.length_matched_submission != "off":
        try:
            from ..quantum.length_match import body_word_count, build_length_matched_submission

            _sub_body_words = body_word_count(_text)
            _length_submission = build_length_matched_submission(state, _text, vec, feature_vector)
        except Exception:
            logging.getLogger(__name__).exception(
                "length-matched submission failed: scored without it"
            )

    result = quantum_score(
        state=state,
        submission_vector=vec,
        feature_dict=feat_dict,
        submission_id=submission_id,
        adaptive_weights=adaptive_weights,
        manifest=manifest_dict,
        n_tokens=_n_tokens,
        impostor_stats=_impostor_stats,
        scoring_config=_scoring_config,
        unmeasured_mask=_unmeasured_mask,
        length_matched_state=_length_state,
        leave_out=_leave_out,
        length_matched_submission=_length_submission,
    )

    # ── Class reading action (CLASS_READING_ACTION, default off) ──────────────
    # Under "on" only: the paper set against the class may move the action, so it is
    # read here, before any line, row, notice or response carries the action. Off:
    # nothing is read here and nothing changes.
    _class_pre = _class_reading_action(
        result,
        request,
        req,
        lambda: _measurement.standard_view(state),
        sources,
        _standard_vector,
        others.copies,
        _stored_states,
    )

    # ── Habit weights audit line ──────────────────────────────────────────────
    # One INFO line per scoring call whenever HABIT_WEIGHTS is not "off": the
    # live and "on" deviation and action, and where the paper sits on the
    # best-separating habits. No student id.
    if _scoring_config_env.habit_weights != "off":
        _hr = result.habit_reference or {}
        logging.getLogger(__name__).info(
            "habit_weights mode=%s applied=%d deviation=%.4f action=%s "
            "deviation_preview=%s action_preview=%s nearest=%s",
            _scoring_config_env.habit_weights,
            int(result.habit_weights_applied),
            result.authorship.deviation_score,
            result.recommendation.action,
            result.habit_weights_deviation_preview,
            result.habit_weights_action_preview,
            ",".join(f"{k}:{v}" for k, v in (_hr.get("nearest_counts") or {}).items()) or "none",
        )

    # ── Pattern distance audit line ───────────────────────────────────────────
    # One INFO line per scoring call whenever PATTERN_DISTANCE is not "off".
    # distance=None means the reading abstained (another measurement, a
    # length match, or fewer than 3 past papers). No student id.
    if _scoring_config_env.pattern_distance != "off":
        logging.getLogger(__name__).info(
            "pattern_distance mode=%s applied=%d distance=%s deviation=%.4f action=%s "
            "deviation_preview=%s action_preview=%s",
            _scoring_config_env.pattern_distance,
            int(result.pattern_distance_applied),
            None if result.pattern_distance is None else round(result.pattern_distance, 4),
            result.authorship.deviation_score,
            result.recommendation.action,
            result.pattern_deviation_preview,
            result.pattern_action_preview,
        )

    # ── Length-match audit line ───────────────────────────────────────────────
    # One INFO line per scoring call whenever LENGTH_MATCHED_BASELINE is not
    # "off". pieces=0 means no past paper was twice this paper's length, so
    # the flag was inert for it. No student id, counts only.
    if _scoring_config_env.length_matched_baseline != "off":
        logging.getLogger(__name__).info(
            "length_match mode=%s source=%s pieces=%d papers_cut=%d n_tokens=%d body_words=%d "
            "deviation=%.4f action=%s deviation_preview=%s action_preview=%s",
            _scoring_config_env.length_matched_baseline,
            _score_source(request),
            result.length_match_pieces or 0,
            _length_state.papers_cut if _length_state is not None else 0,
            _n_tokens,
            _body_words,
            result.authorship.deviation_score,
            result.recommendation.action,
            result.length_match_deviation_preview,
            result.length_match_action_preview,
        )

    # ── Length-matched submission audit line ──────────────────────────────────
    # One INFO line per scoring call whenever LENGTH_MATCHED_SUBMISSION is not
    # "off". pieces=0 means this paper was not cut (not twice the median past
    # paper, or a past paper twice its length), so the flag was inert for it.
    # No student id, counts only.
    if _scoring_config_env.length_matched_submission != "off":
        logging.getLogger(__name__).info(
            "length_match_submission mode=%s source=%s pieces=%d piece_words=%d n_tokens=%d "
            "body_words=%d deviation=%.4f action=%s deviation_preview=%s action_preview=%s",
            _scoring_config_env.length_matched_submission,
            _score_source(request),
            result.length_match_submission_pieces or 0,
            _length_submission.piece_words if _length_submission is not None else 0,
            _n_tokens,
            _sub_body_words,
            result.authorship.deviation_score,
            result.recommendation.action,
            result.length_match_submission_deviation_preview,
            result.length_match_submission_action_preview,
        )

    # ── Opportunity mask audit line ───────────────────────────────────────────
    # One INFO line per scoring call whenever OPPORTUNITY_MASK is not "off".
    # n_unmeasured=0 means the paper measured everything the student is
    # compared on, so the flag was inert for it: a soak that returns mostly
    # zeros says the fault is rare in real traffic, whatever a corpus shows.
    # Same privacy rule as the lines below: no student id, counts only. The
    # count is the opportunity mask's own: a feature only the block-quote
    # guard left out is not counted here (it has the line below).
    if _opportunity_mode != "off":
        logging.getLogger(__name__).info(
            "opportunity_mask mode=%s n_unmeasured=%d n_tokens=%d deviation=%.4f "
            "deviation_preview=%s",
            _opportunity_mode,
            _opportunity_count(result, _unmeasured_mask),
            _n_tokens,
            result.authorship.deviation_score,
            result.opportunity_deviation_preview,
        )

    # ── Block-quote guard audit line ──────────────────────────────────────────
    # One INFO line per scoring call on which the transition guard left the
    # block-quote habit out of the comparison (features/block_quotes.py), so
    # how often it fires can be read from the log apart from the opportunity
    # mask's count. Nothing when it did not apply. No student id, no text.
    if result.quote_guard_applied:
        logging.getLogger(__name__).info(
            "block_quote_guard applied=1 measurement=%s source=%s n_tokens=%d deviation=%.4f",
            plan.used,
            _score_source(request),
            _n_tokens,
            result.authorship.deviation_score,
        )

    # ── Topic-adaptive variance inflation audit line ───────────────────────────
    # One INFO line per scoring call whenever TOPIC_VARIANCE_INFLATION is not
    # "off" (i.e. "on" or "shadow"), so the pilot's d-distribution and
    # inflation strength are measurable from the log alone even before
    # anyone queries the manifest audit table -- this is what makes
    # CLAUDE.md's "run shadow first" rollout guidance actually executable;
    # previously shadow's entire output was reachable only from unit tests.
    # Follows the bayesian_prior outcome=hit|miss precedent above: no
    # student id in the line, only the aggregate numbers.
    if _scoring_config_env.topic_variance_inflation != "off":
        logging.getLogger(__name__).info(
            "topic_inflation mode=%s d=%s mean_inflation=%s deviation=%.4f deviation_inflated=%s",
            _scoring_config_env.topic_variance_inflation,
            result.topic_distance,
            result.topic_mean_inflation,
            result.authorship.deviation_score,
            result.deviation_score_inflated,
        )

    # ── Characteristic per-student weighting audit line ───────────────────────
    # One INFO line per scoring call whenever CHARACTERISTIC_WEIGHTS is not
    # "off". dispersion=None means the mechanism ABSTAINED (no peer pool, or
    # a baseline under 2 contributing samples) and a dispersion at or near 0
    # means it fired with a trivial factor — either way the flag is inert on
    # this submission, which is exactly what a shadow soak has to be able to
    # count. GENRE_INVARIANT_WEIGHTS_ENABLED is the cautionary precedent: a
    # fully built, fully tested weighting mechanism that turned out to fire
    # in 1 of 6 folds, and that once was classifier noise. Same privacy rule
    # as the bayesian_prior / topic_inflation lines above: no student id,
    # aggregate numbers only.
    if _scoring_config_env.characteristic_weights != "off":
        logging.getLogger(__name__).info(
            "characteristic_weights mode=%s outcome=%s dispersion=%s deviation=%.4f "
            "deviation_preview=%s",
            _scoring_config_env.characteristic_weights,
            "abstain" if result.characteristic_mode is None else "applied",
            result.characteristic_factor_dispersion,
            result.authorship.deviation_score,
            result.characteristic_deviation_preview,
        )

    # ── Per-writer line audit line ─────────────────────────────────────────────
    # One INFO line per scoring call whenever WRITER_LINE is not "off". Same
    # privacy rule as the lines above: no student id, aggregate numbers only.
    if _scoring_config_env.writer_line != "off":
        if result.writer_line_action is None:
            _wl_outcome = "abstain"
        elif _scoring_config_env.writer_line == "on":
            _wl_outcome = "applied"
        else:
            _wl_outcome = "shadow"
        logging.getLogger(__name__).info(
            "writer_line mode=%s outcome=%s would=%s z=%s",
            _scoring_config_env.writer_line,
            _wl_outcome,
            result.writer_line_action,
            None if result.writer_line_z is None else round(result.writer_line_z, 4),
        )

    # Default-off, report-only longitudinal signal. The probe is never added
    # to the fitted history and this cannot change the primary score/action.
    from ..quantum.longitudinal import (
        LongitudinalConfig,
        analyze_longitudinal_drift,
        trend_aware_typicality,
    )

    _longitudinal_config = LongitudinalConfig.from_env()
    _longitudinal_genre = None
    if _longitudinal_config.enabled:
        try:
            from ..context.resolvers import resolve_genre

            _longitudinal_genre = (resolve_genre(req.text) or {}).get("primary")
        except Exception:
            logging.getLogger(__name__).debug(
                "longitudinal genre resolution failed for %s",
                submission_id,
                exc_info=True,
            )
    result.drift_analysis = analyze_longitudinal_drift(
        state,
        vec,
        submitted_at=req.submitted_at,
        submission_genre=_longitudinal_genre,
        config=_longitudinal_config,
    )
    result.trend_aware_typicality = trend_aware_typicality(
        state,
        vec,
        submitted_at=req.submitted_at,
        submission_genre=_longitudinal_genre,
        config=_longitudinal_config,
    )

    # ── AI-likelihood (corpus-level second scoring mode, report-only) ─────────
    # Two modes, one persistence call site:
    #   AI_LIKELIHOOD_SHADOW=1  → compute + persist ONLY. result.ai_likelihood
    #     stays None, so narrative/explainer/response can never see it —
    #     silent real-world FPR measurement (scripts/shadow_report.py).
    #   AI_LIKELIHOOD_ENABLED=1 → attach to the result AND persist (strict
    #     superset: enablement is one env flip with unbroken data continuity).
    # Attached before report/narrative assembly so downstream explanation
    # layers can see it when enabled. Scores the same `vec` — no second
    # extraction. predict_ai_likelihood never raises; None when unavailable.
    _ai_enabled = os.environ.get("AI_LIKELIHOOD_ENABLED") == "1"
    _ai_shadow = os.environ.get("AI_LIKELIHOOD_SHADOW") == "1"
    if _ai_enabled or _ai_shadow:
        from ..ai_likelihood import predict_ai_likelihood

        _ai_res = predict_ai_likelihood(vec)
        if _ai_enabled:
            result.ai_likelihood = _ai_res
        if _ai_res is not None:
            # Deliberately outside the quantum_fidelity > 0 gate below —
            # shadow rows must persist for every scored submission.
            try:
                _repo().put_ai_likelihood_score(
                    submission_id=submission_id,
                    student_id=student_id,
                    probability=_ai_res.probability,
                    band=_ai_res.band,
                    model_version=_ai_res.model_version,
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "ai_likelihood persistence failed for %s", submission_id
                )

    # Default-off peer-aligned expert; report-only and action-blind.
    if os.environ.get("STYLE_AUTHORSHIP_ENABLED") == "1":
        try:
            from ..style_authorship import predict_style_authorship

            result.style_authorship = predict_style_authorship(
                req.text,
                state,
                _all_states(),
            )
        except Exception:
            logging.getLogger(__name__).exception(
                "style-authorship inference failed for %s — signal skipped",
                submission_id,
            )

    # ── Fused stylometric score (report-only, two modes) ──────────────────────
    #   FUSED_SCORE_SHADOW=1  → compute + persist ONLY; result.fused_score stays
    #     None, so narrative/explainer/response never see it. This is how the
    #     pilot false-alarm rate gets measured before the score is trusted.
    #   FUSED_SCORE_ENABLED=1 → attach AND persist (strict superset).
    # Never touches deviation_score, quantum_fidelity, or the recommendation;
    # tests/fusion/test_wiring.py holds that invariant.
    _fused_enabled = os.environ.get("FUSED_SCORE_ENABLED") == "1"
    _fused_shadow = os.environ.get("FUSED_SCORE_SHADOW") == "1"
    if _fused_enabled or _fused_shadow:
        _fused = None
        _fused_reason = "router_exception"
        _fused_n_peers = 0
        _fused_n_baselines = 0
        try:
            from ..fusion import predict_fused_score_with_reason

            # `vec` is the probe's already-extracted feature vector; passing it
            # keeps this signal from re-running the most expensive step in scoring.
            _fused, _fused_reason, _fused_n_peers, _fused_n_baselines = (
                predict_fused_score_with_reason(req.text, state, _all_states(), probe_vector=vec)
            )
        except Exception:
            logging.getLogger(__name__).exception(
                "fused score inference failed for %s — signal skipped", submission_id
            )
            _fused = None
        # I2, 2026-08 fix pass: one INFO line per scoring call so an operator
        # running shadow mode can count hit vs abstain and see the dominant
        # abstain reason, instead of every abstain landing at DEBUG and the
        # success path logging nothing at all. No student ids.
        logging.getLogger(__name__).info(
            "fused_score outcome=%s reason=%s n_peers=%d n_baselines=%d",
            "hit" if _fused is not None else "abstain",
            _fused_reason,
            _fused_n_peers,
            _fused_n_baselines,
        )
        if _fused is not None:
            if _fused_enabled:
                result.fused_score = _fused
            try:
                _repo().put_fused_score(
                    submission_id=submission_id,
                    student_id=student_id,
                    fused_log_odds=_fused.fused_log_odds,
                    probability=_fused.probability_different_author,
                    band=_fused.band,
                    channels=_fused.all_channels,
                    model_version=_fused.model_version,
                    baseline_samples=_fused.baseline_samples,
                    reference_profiles=_fused.reference_profiles,
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "fused score persistence failed for %s", submission_id
                )

    # ── Persist quantum fidelity for conformal calibration ───────────────────
    # Stores every scored fidelity so get_authentic_fidelities() can build
    # a calibration set for the conformal p-value on future submissions.
    # "Authentic" is approximated as action == no_action here; the instructor
    # corrections flow (put_correction + is_correct=True) should override
    # this for any verdict the professor marks as wrong.
    #
    # Skip the write entirely when topic inflation was applied: quantum_
    # fidelity itself is computed under the inflated sigma (baseline_std_
    # override in _amplitude_score), so persisting it would enter an
    # inflated-regime value into the SAME per-student calibration set as
    # ordinary un-inflated fidelities. A later same-topic submission (no
    # inflation) would then be scored against a contaminated set, and
    # turning TOPIC_VARIANCE_INFLATION off again would not undo it -- the
    # contamination lives in the database. Mirrors the fidelity_conformal_
    # pvalue suppression in quantum/scoring.py exactly: both read
    # topic_inflation_applied (set from the same _sigma_was_inflated there),
    # so this can only skip on the "on" path -- shadow never sets it and
    # stays byte-identical.
    #
    # The opportunity mask has the same hazard: under "on", a paper with
    # unmeasured features has its fidelity encoded over fewer features than
    # every stored one. scoring.py withholds the p-value for that paper; the
    # write is skipped here so the value cannot contaminate later papers
    # either. "on" only: shadow never sets opportunity_mask_applied. The
    # block-quote guard leaves a feature out the same way, so the same rule.
    if (
        result.authorship.quantum_fidelity > 0
        and not result.topic_inflation_applied
        and not result.opportunity_mask_applied
        and not result.quote_guard_applied
        # Length matching: the fidelity was encoded against a different mean
        # and spread from every stored one. "on" only, as above.
        and not result.length_match_applied
        # Habit weights: the fidelity was encoded with different weights.
        and not result.habit_weights_applied
        # Nor a mean of this paper's pieces. "on" only, as above.
        and not result.length_match_submission_applied
    ):
        try:
            _repo().put_fidelity_score(
                submission_id=submission_id,
                student_id=student_id,
                fidelity=result.authorship.quantum_fidelity,
                is_authentic=(result.recommendation.action == "no_action"),
            )
        except Exception as _e:
            logging.getLogger(__name__).debug(
                "put_fidelity_score skipped for %s: %s",
                submission_id,
                _e,
            )

    # ── Persist manifest to audit log when one was built ──────────────────────
    if manifest is not None:
        try:
            _repo().put_manifest(
                submission_id=submission_id,
                student_id=student_id,
                manifest=manifest,
                divergence_score=result.authorship.deviation_score,
                action=result.recommendation.action,
            )
        except Exception as e:
            logging.getLogger(__name__).warning(
                "Manifest audit-log write failed for %s: %s",
                submission_id,
                e,
            )

    # ── Phase 6: human-readable audit report (only when manifest exists) ──────
    # Built from the same triplet that drove the score: Layer7Output (math),
    # ContextManifest (directives), StudentState (sample provenance). When
    # there is no manifest (flag off), no report is produced — response stays
    # byte-identical to Phase 1.
    report = None
    if manifest is not None:
        try:
            from ..context.report import build_report

            report = build_report(result, manifest, state, n_tokens=_n_tokens)
        except Exception as e:
            logging.getLogger(__name__).warning(
                "Report assembly failed for %s: %s",
                submission_id,
                e,
            )

    # ── Tension Arc (runs alongside quantum score, independent signal) ────────
    arc = analyze_tension_arc(req.text, baseline_kappa=state.baseline_kappa)

    # ── Email notification stub for escalate/schedule_conversation actions ────
    action = result.recommendation.action
    overall_score = result.authorship.authorship_probability
    if action in ("escalate", "schedule_conversation"):
        _send_notification_email(student_name=student_id, action=action, score=overall_score)

    # ── Audit log — best-effort, never raises ─────────────────────────────────
    try:
        _repo().log_audit(
            action="score",
            student_id=student_id,
            details={
                "submission_id": submission_id,
                "deviation_score": round(result.authorship.deviation_score, 4),
                "recommendation": action,
                "sample_count": state.sample_count,
            },
        )
    except Exception:
        pass

    # Rule D (RULE_D_OBSERVATION, report-only, on by default while testing). Computed
    # after the score and action are final and from separate inputs, so it cannot change
    # either. Only for staff HTTP callers: not computed at all for ``/me/work``
    # (request=None) or a student principal, who could never be shown it.
    from ..rule_d import mode as _rule_d_mode

    _rd_mode = _rule_d_mode()
    _rule_d_obs = None
    _rd_principal = getattr(getattr(request, "state", None), "principal", None)
    _rd_staff = request is not None and getattr(_rd_principal, "role", None) != "student"
    if _rd_mode != "off" and _rd_staff:
        try:
            from ..rule_d.service import observe_for

            _rule_d_repo = _repo()
            if others.copies:
                _rule_d_repo = _on_file.KeepProfiles(_rule_d_repo, student_id)
            with _ff.measuring(_measurement.DEFAULT):
                _rule_d_obs = observe_for(
                    _rule_d_repo,
                    _measurement.standard_view(state),
                    _stored_states(),
                    req.text,
                    _standard_vector,
                    feature_vector,
                )
            logging.getLogger(__name__).info(
                "rule_d_observation mode=%s status=%s configuration=%s reads_less_like=%s classmates=%d",
                _rd_mode,
                _rule_d_obs.status,
                _rule_d_obs.configuration,
                _rule_d_obs.reads_less_like_student,
                _rule_d_obs.classmates,
            )
        except Exception:
            logging.getLogger(__name__).exception("rule_d observation failed; omitted")
            _rule_d_obs = None

    response = _to_response(result, arc, report=report, sources=sources, state=gate_state)
    stamp = plan.stamp()
    if stamp is not None:
        response.measurement = MeasurementOut(**stamp)
    if others.copies and request is not None:  # not on the student's own /me/work
        response.already_on_file = [OnFilePaperOut(**c) for c in others.copies]
    _attach_staff_explainability(
        response,
        request,
        _text,
        state,
        result,
        student_id,
        approved=approved,
        sources=sources,
        manifest=manifest,
        composition={
            "mode": getattr(req, "how_made", ""),
            "matches_past": getattr(req, "how_made_matches_past", False),
        }
        if getattr(req, "how_made", "") not in ("", "typed")
        else None,
    )
    # CLASSMATE_COMPARISON (report-only, staff-only, off by default): which of this
    # paper's differences classmates on the same assignment share. Stored vectors only;
    # evidence is attached for staff HTTP callers only, so a student never gets it.
    _attach_classmates(response, request, req, student_id, state, sources, vec, _all_states)
    # CLASS_READING (report-only, staff-only, on by default): the paper against this
    # student's past papers and the class's. The score and the action are final here
    # (under CLASS_READING_ACTION=on the class was read above and may have moved it).
    _attach_class_reading(
        response,
        request,
        req,
        _measurement.standard_view(state),
        sources,
        _standard_vector,
        others.copies,
        _stored_states,
        pre=_class_pre,
    )
    # The habit reference reading is for staff only, like rule D.
    _hr_principal = getattr(getattr(request, "state", None), "principal", None)
    if request is None or getattr(_hr_principal, "role", None) == "student":
        response.habit_reference = None
        # Pattern distance diagnostics too (PATTERN_DISTANCE).
        response.pattern_distance = None
        response.pattern_deviation_preview = None
        response.pattern_action_preview = None
    if _rd_mode == "on" and _rule_d_obs is not None:
        try:
            _attach_rule_d(response, request, _rule_d_obs)
        except Exception:  # a report-only field must never fail a score request
            logging.getLogger(__name__).exception("rule_d attach failed; omitted")
            response.rule_d = None
    return response


def _staff_http(request) -> bool:
    """A staff HTTP caller: never a student session, never in-process (``/me/work``)."""
    if request is None:
        return False
    principal = getattr(getattr(request, "state", None), "principal", None)
    return getattr(principal, "role", None) != "student"


def _read_class(mode, req, state, sources, vector, copies, all_states):
    """(block, total, words) from ``class_reading.observe``, logged once; None on failure.
    ``state``, ``vector`` (called once needed) and ``all_states()`` are the v1 counts."""
    from .. import class_reading

    try:
        from ..approved_papers import gate_sources

        repo = _on_file.KeepProfiles(_repo(), state.student_id) if copies else _repo()
        block, total, words = class_reading.observe(
            repo=repo,
            state=state,
            sources=sources,
            text=req.text,
            vector=vector,
            assignment=req.assignment,
            measurement=_measurement.DEFAULT,
            peer_states=all_states(),
            sources_of=gate_sources,
            feature_fn=feature_vector,
        )
        logging.getLogger(__name__).info(
            "class_reading mode=%s status=%s classmates=%d same_assignment=%s total=%s reading=%s",
            mode,
            block["status"],
            block["classmates"],
            block.get("same_assignment_used", "-"),
            "-" if total is None else round(total, 3),
            block.get("reading", "-"),
        )
        return block, total, words
    except Exception:
        logging.getLogger(__name__).exception("class reading failed; omitted")
        return None


def _class_reading_action(result, request, req, view, sources, vector, copies, all_states):
    """CLASS_READING_ACTION=on (and CLASS_READING not off): read the class before the
    action is stored, logged or sent, and move ``result.recommendation`` by
    ``class_reading.action_for``. ``view()`` gives the v1 state, built only once the
    switches say to read. Returns None when not read at all (switch off, a student
    session or an in-process caller), else ``{"read": ..., "record": ...}`` for
    ``_attach_class_reading`` and the response. A failure leaves the action alone."""
    from .. import class_reading

    mode = class_reading.mode()
    if class_reading.action_mode() != "on" or mode == "off" or not _staff_http(request):
        return None
    try:
        state = view()
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "class reading view failed (%s); action unchanged", type(exc).__name__
        )
        return None
    read = _read_class(mode, req, state, sources, vector, copies, all_states)
    record = None
    if read is not None:
        block, total, words = read
        try:
            record = class_reading.action_for(
                block,
                total,
                words,
                result.recommendation.action,
                result.authorship.deviation_score,
                bool(getattr(result, "catastrophic_drift", False)),
            )
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "class reading action failed (%s); action unchanged", type(exc).__name__
            )
            record = None
        if record is not None and record["applied"]:
            result.recommendation = dataclasses.replace(result.recommendation, action=record["to"])
    return {"read": read, "record": record}


def _attach_class_reading(
    response, request, req, state, sources, vector, copies, all_states, pre=None
):
    """``evidence.class_reading`` (original/class_reading.py) under CLASS_READING.
    Off: nothing is read and nothing is added. ``shadow`` computes and logs only.
    Never for a student session or an in-process caller; a failure leaves it out.
    ``state``, ``vector`` (called once needed) and ``all_states()`` are the v1 counts, whatever the score used.
    ``pre`` is ``_class_reading_action``'s result: the class was read already, so it is
    not read again, and the action record joins ``recommendation``."""
    from .. import class_reading

    if pre is not None:
        if pre["record"] is not None:
            response.recommendation.class_reading_action = pre["record"]
        if (
            class_reading.mode() == "on"
            and pre["read"] is not None
            and isinstance(response.evidence, dict)
        ):
            response.evidence[class_reading.EVIDENCE_KEY] = pre["read"][0]
        return
    mode = class_reading.mode()
    if mode == "off" or request is None:
        return
    if mode == "on" and not isinstance(response.evidence, dict):
        return  # nowhere to show it
    if not _staff_http(request):
        return
    read = _read_class(mode, req, state, sources, vector, copies, all_states)
    if read is not None and mode == "on":
        response.evidence[class_reading.EVIDENCE_KEY] = read[0]


def _attach_classmates(response, request, req, student_id, state, sources, vector, all_states):
    """``evidence.same_assignment_classmates`` (original/classmates.py) under
    CLASSMATE_COMPARISON. Off: nothing is read and nothing is added. Never for a
    student session or an in-process caller; a failure leaves it out."""
    from .. import classmates

    if not classmates.enabled() or request is None or not isinstance(response.evidence, dict):
        return
    principal = getattr(getattr(request, "state", None), "principal", None)
    if principal is not None and principal.role == "student":
        return
    try:
        from ..approved_papers import gate_sources

        block = classmates.compare_for(
            student_id=student_id,
            samples=state.samples,
            sources=sources,
            text=req.text,
            vector=vector,
            assignment=req.assignment,
            peer_states=all_states(),
            sources_of=gate_sources,
        )
        response.evidence[classmates.EVIDENCE_KEY] = block
        logging.getLogger(__name__).info(
            "classmate_comparison status=%s classmates=%d habits_moved=%s whole_class=%s",
            block["status"],
            block["classmates"],
            block.get("habits_moved", "-"),
            block.get("whole_class_count", "-"),
        )
    except Exception:
        logging.getLogger(__name__).exception("classmate comparison failed; omitted")


def _attach_rule_d(response, request, obs) -> None:
    """Rule D is for staff only: never for a student session, never in-process."""
    if request is None:
        return
    principal = getattr(getattr(request, "state", None), "principal", None)
    if principal is not None and principal.role == "student":
        return
    from ..schemas import RuleDObservationOut

    response.rule_d = RuleDObservationOut(**obs.as_dict())


def _past_papers_of(state) -> tuple[list, list[tuple[str, str]]]:
    """The past papers the engine can show: samples that count toward the
    baseline and kept their text, labelled ``past paper 1…N`` in that order."""
    used = [s for s in state.samples if s.auth_weight > 0 and s.text]
    # Each past paper's text carries its own stored choice of parts, if any.
    return used, [(f"past paper {i + 1}", _po.text_of(s)) for i, s in enumerate(used)]


def _baseline_papers(
    state, used, baselines, student_id: str | None, sources: list[str] | None = None
) -> list[dict[str, Any]]:
    """How each past paper got into the baseline, read now (staff wording
    only), so an analysis kept for later still says what was true when it ran.
    No student id (in-process callers): no source. A failed lookup loses only
    `source`, never the side-by-side. No past paper to show: no lookup.
    ``sources`` is the score request's own lookup (``gate_sources``), so the
    records are not read twice; when it is ``None`` they are read here."""
    by_sample: dict[int, str] = {}
    if student_id and used:
        try:
            if sources is None:
                from ..approved_papers import sample_sources

                sources = sample_sources(student_id, state.samples)
            by_sample = {
                id(sample): src for sample, src in zip(state.samples, sources, strict=True)
            }
        except Exception:
            logging.getLogger(__name__).exception(
                "past paper sources failed; omitted from the evidence"
            )
            by_sample = {}
    return [
        {
            "paper": label,
            "assignment": getattr(s, "assignment", "") or None,
            "submitted_at": getattr(s, "submitted_at", "") or None,
            "provenance": getattr(s, "provenance", None),
            "word_count": getattr(s, "word_count", None),
            **({"source": by_sample[id(s)]} if id(s) in by_sample else {}),
        }
        for (label, _), s in zip(baselines, used, strict=True)
    ]


def _confident_genre_change(manifest, state) -> dict | None:
    """``{"paper", "past"}`` when the paper's genre is confidently one none of
    the counted past papers has, else None.

    Only under ``GENRE_RESOLVER_V2=on``: the default resolver (v1) puts most
    prose in one fall-through label and never abstains, so its labels are not
    a reliable signal; ``shadow`` leaves ``primary`` to v1. The rule is
    ``context.baseline_match.genre_covered_by_baseline`` over the counted
    past papers: an unknown genre on either side means do nothing."""
    import types as _types

    from ..constants import GENRE_UNKNOWN
    from ..context.baseline_match import genre_covered_by_baseline
    from ..context.genre_mode import resolve_mode

    if manifest is None or resolve_mode() != "on":
        return None
    counted = [s for s in state.samples if s.auth_weight > 0]
    if genre_covered_by_baseline(manifest, _types.SimpleNamespace(samples=counted)):
        return None
    genre = (
        manifest.get("genre") if isinstance(manifest, dict) else getattr(manifest, "genre", None)
    )
    paper = (genre or {}).get("primary")
    past = sorted(
        {
            s.genre
            for s in counted
            if getattr(s, "genre", None) is not None and s.genre != GENRE_UNKNOWN
        }
    )
    return {"paper": paper, "past": past}


def _reading_checks(text: str, state, sources) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """``(Can't-tell inputs, notices)`` read from the papers' own text: past
    papers that are copies of each other, missing capitals or end marks, and a
    lone heading line that cut the paper short. Display only."""
    from ..evidence import cut_off_note
    from ..missing_marks import missing_marks
    from ..quantum.length_match import _body

    samples = [s for s in state.samples if s.auth_weight > 0 and s.text]
    checks: dict[str, Any] = {
        "missing_marks": missing_marks(_body(text)),
        "past_marks": any(missing_marks(_body(s.text)) for s in samples),
    }
    notices = []
    groups = near_copy_groups(samples)
    if groups:
        # ``sources`` already counts each set of copies once (gate_sources).
        different = count_approved(state.samples, sources)
        sentence = _on_file.copies_sentence(groups)
        checks["near_copies"] = {"sentence": sentence, "different": different}
        if different >= min_baseline_samples():
            notices.append(
                {
                    "code": "near_copy",
                    "text": f"{sentence} That leaves {different} different papers.",
                }
            )
    cut = cut_off_note(text)
    if cut:
        notices.append({"code": "cut_off", "text": cut})
    return checks, notices


def _attach_staff_explainability(
    response,
    request,
    text: str,
    state,
    result,
    student_id: str | None = None,
    approved: int | None = None,
    sources: list[str] | None = None,
    manifest=None,
    composition: dict | None = None,
) -> None:
    """ADR-013: located evidence and the preliminary score, both on by default.

    Only for an HTTP caller that is not a student session. In-process callers
    (``/me/work`` scores a student's own piece with ``request=None``) never
    get either, and neither changes the score or the action. ``approved`` and
    ``sources`` are the score route's own count and lookup (rule B).
    ``composition`` is the teacher's answer to how the paper was made
    (``{"mode", "matches_past"}``, ``original/composition_mode.py``): report-only,
    it can add a Can't-tell reason and ``evidence.composition``.
    """
    from ..evidence import (
        baseline_intervals_enabled,
        build_evidence,
        evidence_enabled,
        load_band_rates,
        preliminary_enabled,
        preliminary_score,
        range_counts,
        range_detail,
        thin_baseline_block,
        too_few_cases,
    )
    from ..paper_profile import build_paper_profiles, paper_profile_enabled

    want_evidence, want_preliminary = evidence_enabled(), preliminary_enabled()
    if request is None or not (want_evidence or want_preliminary):
        return
    principal = getattr(getattr(request, "state", None), "principal", None)
    if principal is not None and principal.role == "student":
        return
    if want_preliminary:
        from ..schemas import PreliminaryScoreOut

        # The same floor the score route itself enforces (_require_min_baseline,
        # 3 approved papers by default, rule B). The alpha builds every baseline
        # from exactly three papers, so the old "ready" line (5 papers) made
        # every alpha reading inconclusive. Below the floor the route 422s
        # anyway. Without the route's count, no unverified sample counts.
        if approved is None:
            approved = count_approved(state.samples, None)
        ready = approved >= min_baseline_samples()
        # The counted samples' own vectors, the same ones the score compared
        # against; a count that cannot be made is simply absent.
        counted_vectors: list = []
        try:
            counted_vectors = [s.vector for s in state.samples if s.auth_weight > 0]
            # The three-way reading reads the lowest-to-highest range (its
            # chance rate is 2/(n+1)); the displayed counts follow
            # BASELINE_INTERVALS when it is on, and equal the reading's own
            # counts when it is off.
            rows = getattr(state, "_unmeasured_rows", None)
            if rows is not None:
                rows = rows[[i for i, s in enumerate(state.samples) if s.auth_weight > 0]]
            left_out = too_few_cases(text, rows)
            detail = range_detail(result.feature_vector, counted_vectors, left_out=left_out)
            outside, compared = range_counts(result.feature_vector, counted_vectors, left_out)
        except Exception:
            logging.getLogger(__name__).exception("range counts failed; omitted")
            detail = None
            outside = compared = None
        # The reading's Can't-tell inputs (evidence.cant_tell_triggers): the
        # body word counts of this paper and of the counted past papers that
        # still have their text, measured as length_match measures them, and
        # a genre change only when the resolver is confident. Display only.
        paper_words = past_words = genre = None
        try:
            from ..quantum.length_match import body_word_count

            paper_words = body_word_count(text)
            past_words = [
                body_word_count(s.text) for s in state.samples if s.auth_weight > 0 and s.text
            ]
        except Exception:
            logging.getLogger(__name__).exception("word counts for the reading failed; omitted")
        try:
            genre = _confident_genre_change(manifest, state)
        except Exception:
            logging.getLogger(__name__).exception("genre check for the reading failed; omitted")
        extra: dict[str, Any] = {}
        notices: list[dict[str, str]] = []
        try:
            extra, notices = _reading_checks(text, state, sources)
        except Exception:
            logging.getLogger(__name__).exception("copy and mark checks failed; omitted")
        pre = preliminary_score(
            result.authorship.deviation_score,
            result.recommendation.action,
            inconclusive=not ready,
            habits_outside=outside,
            habits_compared=compared,
            habits_used=(
                len(sizes)
                if (sizes := getattr(getattr(result, "interference", None), "score_sizes", None))
                is not None
                else None
            ),
            band_rates=load_band_rates(),
            range_info=detail,
            approved=approved,
            paper_words=paper_words,
            past_words=past_words,
            length_matched=bool(getattr(result, "length_match_applied", False)),
            genre=genre,
            composition=composition,
            **extra,
        )
        if getattr(response, "already_on_file", None):
            notices.insert(0, {"code": "already_on_file", "text": _on_file.ON_FILE_NOTE})
        if notices:
            pre["notices"] = notices
        if baseline_intervals_enabled() and len(counted_vectors) >= 2:
            # BASELINE_INTERVALS: the counts follow 90% prediction intervals;
            # report-only, absent when off (byte-identical).
            pre["range_rule"] = "interval"
            pre["thin_baseline"] = thin_baseline_block(len(counted_vectors), compared)
        response.preliminary = PreliminaryScoreOut(**pre)
    if want_evidence:
        try:
            used, baselines = _past_papers_of(state)
            # Every measurement, with the engine's own vectors and baseline
            # mean when every contributing sample has its text (otherwise the
            # mean would cover papers the page cannot show).
            complete = len(used) == sum(1 for s in state.samples if s.auth_weight > 0)
            response.evidence = build_evidence(
                [dataclasses.asdict(f) for f in result.interference.destructive_features],
                text,
                baselines,
                all_features=True,
                submission_vector=result.feature_vector,
                baseline_vectors=[s.vector for s in used],
                past_average=state.baseline_mean if complete else None,
                score_sizes=getattr(result.interference, "score_sizes", None),
            )
            response.evidence["baseline_papers"] = _baseline_papers(
                state, used, baselines, student_id, sources
            )
            if paper_profile_enabled():
                # Teacher-only description of each paper's headings, citations and
                # sources (original/paper_profile.py). Reads the stored texts only;
                # nothing it returns feeds the score. A failure leaves it out.
                try:
                    response.evidence["paper_profile"] = build_paper_profiles(text, baselines)
                except Exception:
                    logging.getLogger(__name__).exception(
                        "paper profile failed; omitted from the response"
                    )
            if getattr(response, "measurement", None) is not None:
                response.evidence["measurement"] = response.measurement.model_dump()
            if composition:
                # How the paper was made (original/composition_mode.py): which habits
                # the tool or translator set. Report-only; absent when typed.
                from ..composition_mode import evidence_block

                block = evidence_block(
                    composition.get("mode"), matches_past=bool(composition.get("matches_past"))
                )
                if block is not None:
                    response.evidence["composition"] = block
        except Exception:
            logging.getLogger(__name__).exception(
                "evidence passages failed; omitted from the response"
            )
            response.evidence = None


@router.get("/students/{student_id}/past-paper-examples", response_model=PastPaperExamplesResponse)
def past_paper_examples(
    student_id: str, request: Request, habit: str = "mean_sentence_length"
) -> PastPaperExamplesResponse:
    """ADR-013, staff only: real sentences from this student's past papers that
    show one habit and the family of habits around it. Read-only; changes no
    score. Off unless EVIDENCE_PASSAGES_ENABLED=1."""
    from .. import evidence

    if not evidence.evidence_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    _require_staff(request)
    state = _repo().get(student_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Student '{student_id}' not found")
    if not evidence.can_show(habit):
        raise HTTPException(status_code=422, detail="Unknown habit")
    try:
        used, baselines = _past_papers_of(state)
        examples = evidence.build_past_paper_examples(habit, baselines)
        body = {
            **examples,
            "baseline_papers": _baseline_papers(state, used, baselines, student_id),
        }
        return PastPaperExamplesResponse(**body)
    except Exception:
        logging.getLogger(__name__).exception("past paper examples failed")
        raise HTTPException(
            status_code=503, detail="Examples could not be shown just now."
        ) from None


# ── Score audit log (best-effort, never raises) ───────────────────────────────
# Wire audit logging after the return object is built so any exception here
# cannot corrupt the response. The try/except is intentional insurance.


# ── Phase 7: sliding-window blend detection ──────────────────────────────────


@router.post(
    "/students/{student_id}/score/blend",
    response_model=BlendResultOut,
)
def score_blend(student_id: str, req: BlendDetectionRequest, request: Request = None):
    """
    Detect mid-document fingerprint shifts (collaboration / AI insertion /
    advisor edits) by scoring overlapping token windows separately.

    Cost is N× the regular `/score` endpoint (one full feature extraction
    per window) — kept on a separate route so callers opt in explicitly.
    """
    return contextvars.copy_context().run(_score_blend, student_id, req, request)


def _score_blend(student_id: str, req: BlendDetectionRequest, request):
    require_language_model()
    _refuse_student_session(request)
    # A copy already on file is left out of the sections' comparison too.
    stored, others, _ = _state_to_compare(student_id, req.text)
    state = others.state

    # Same rule as /score: like with like, stamped when anything but the default
    # was asked for.
    plan = _measurement.plan_for(state)
    stamp = plan.stamp()
    used = plan.used
    if _ff.is_text_v3(used):
        # Short sections leave many repaired habits with nothing to measure, and the
        # section scores do not leave those out, so they would read as shifts.
        used = _measurement.DEFAULT
        stamp["used"] = used
        stamp["fallback"] = "sections of a paper are always compared the default way"
    else:
        state = plan.state
    _ff.set_measurement(used)

    from ..context.blend import detect_blend

    submission_id = req.submission_id or f"{student_id}_blend_{stored.sample_count}"
    result = detect_blend(
        text=req.text,
        state=state,
        window_tokens=req.window_tokens,
        overlap=req.overlap,
        submission_id=submission_id,
    )
    return BlendResultOut(
        blend_detected=result.blend_detected,
        blend_index=result.blend_index,
        shift_positions=list(result.shift_positions),
        per_section=[
            WindowScoreOut(
                start=w.start,
                end=w.end,
                score=w.score,
                confidence=w.confidence,
                # Report-only shadow field; None unless AI_LIKELIHOOD_SHADOW=1.
                ai_probability=w.ai_probability,
            )
            for w in result.per_section
        ],
        n_tokens=result.n_tokens,
        fallback_reason=result.fallback_reason,
        ai_window_max=result.ai_window_max,
        ai_window_mean=result.ai_window_mean,
        measurement=MeasurementOut(**stamp) if stamp is not None else None,
        already_on_file=[OnFilePaperOut(**c) for c in others.copies] or None,
    )
