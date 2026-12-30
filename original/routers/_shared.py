"""Module-level helpers and state shared by the routers.

Moved verbatim out of ``original/api.py`` (WS-7.3 router split) so the router
modules can use them without importing ``original.api`` — api.py imports the
routers, so the reverse edge would be circular. ``original.api`` re-imports
every name defined here, which keeps ``original.api.<helper>`` resolving for
the scripts and tests that reach for it.

The deploy-mode flags (``ORIGINAL_ENV``, ``_IS_REAL_DEPLOY``,
``_GUARD_DESTRUCTIVE``, ``_MAINTENANCE_TOKEN``) deliberately did NOT move: see
``_api()`` below.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import sqlite3
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from .. import principal as principal_mod
from .. import student_auth
from ..constants import TRUSTED_PROVENANCE as _TRUSTED_PROVENANCE
from ..repository import get_repository
from ..schemas import (
    AiIndicatorOut,
    AiLikelihoodOut,
    AuthorshipSignalOut,
    BaselineConfidenceOut,
    BaselineIntegrityOut,
    ContextManifestOut,
    DomainSignalOut,
    DriftAnalysisOut,
    EntanglementAnomalyOut,
    FeatureContributionOut,
    FusedScoreOut,
    InterferenceDecompositionOut,
    Layer7OutputResponse,
    RecommendedActionOut,
    ScoringReportOut,
    StyleAuthorshipOut,
    TensionArcOut,
    TrajectoryConformanceOut,
    TrendAwareTypicalityOut,
)
from ..store import StudentRemovedError

if TYPE_CHECKING:
    from ..quantum.state import StudentState


def _api():
    """The ``original.api`` module, resolved at call time (never at import).

    ``ORIGINAL_ENV`` / ``_IS_REAL_DEPLOY`` / ``_GUARD_DESTRUCTIVE`` /
    ``_MAINTENANCE_TOKEN`` stay defined in ``original/api.py`` because tests
    monkeypatch them *there* on the loaded module —
    ``tests/test_pilot_lockdown.py``, ``tests/test_baseline_provenance_authz.py``
    and ``tests/test_bluebook_crud.py`` all flip the app into pilot behaviour
    that way. Code that moved out of api.py therefore reads those four values
    through this accessor instead of binding a copy at import time, which would
    silently freeze them at their boot values and change behaviour. Everything
    else the routers need is a function or a shared mutable object, whose
    identity survives a plain re-import.
    """
    from original import api

    return api


def _repo():
    """The persistence Repository (ADR-002 seam; backend from REPO_BACKEND)."""
    return get_repository()


# Staff roles allowed to touch instructor-only write surfaces that carry no
# student id in the path (so the tenant-isolation middleware can't scope them).
_STAFF_ROLES = frozenset({"professor", "admin", "operator", "super_admin"})


def _require_staff(request: Request) -> principal_mod.Principal:
    """Return the request's principal iff it is a staff account, else raise.

    Students are rejected in every environment. The anonymous demo principal is
    accepted only off real deploys (the zero-login sales sandbox); on a real
    deploy it is rejected — the same rule the tenant-isolation middleware
    applies to the staff-only paths. Callers that also need tenant scoping
    should follow this with ``principal_mod.assert_student_access``.
    """
    p = getattr(request.state, "principal", None)
    if p is None or p.role == "student":
        raise HTTPException(status_code=403, detail="Staff role required.")
    if p.is_demo and _api()._IS_REAL_DEPLOY:
        raise HTTPException(
            status_code=401,
            detail="Authentication required — sign in with a staff account.",
        )
    if p.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff role required.")
    return p


def _require_non_demo_staff(request: Request) -> principal_mod.Principal:
    """``_require_staff``, but the anonymous demo principal is rejected on
    every deploy, not just real ones.

    For routes that make a real outbound network call to a caller-supplied
    destination (Canvas live-import's ``canvas_url``/``access_token`` body
    fields) — not the harmless local-data operations the zero-login demo
    sandbox exists for. The demo principal's role is self-assignable via the
    unauthenticated ``X-Demo-Role`` header, so on the public demo deploy
    ``_require_staff`` alone would let any anonymous caller make the server
    issue arbitrary outbound requests (SSRF), since the demo *is* a public
    internet service, not just an internal sandbox.
    """
    p = _require_staff(request)
    if p.is_demo:
        raise HTTPException(
            status_code=401,
            detail="Authentication required — sign in with a staff account.",
        )
    return p


def _require_guard(request: Request, *, force: bool = False) -> None:
    """
    Raise 403 if GUARD_DESTRUCTIVE is on (or ``force`` is set) and the
    request lacks the correct X-Guard-Token header. Call at the top of any
    endpoint that should be protected in pilot/production but open in demo
    mode.

    ``force=True`` is for endpoints that have no OTHER auth gate at all on a
    real deploy — currently just ``auth_register`` (T-64): the tenant-
    isolation middleware's staff-only path list doesn't cover ``/auth/``, so
    for that endpoint GUARD_DESTRUCTIVE being opt-in (nothing sets it by
    default) meant a fresh pilot/production deploy let anyone anonymously
    self-provision a professor/admin/operator account for any tenant. Every
    other call site sits behind a path the middleware already staff-gates on
    a real deploy, so this is additive there, not a behavior change.

    Uses the module-level `_MAINTENANCE_TOKEN` (read once at startup) so
    the value is consistent across the request lifetime and avoids repeated
    os.environ lookups.
    """
    if not force and not _api()._GUARD_DESTRUCTIVE:
        return
    if not _api()._MAINTENANCE_TOKEN:
        raise HTTPException(
            status_code=503,
            detail=(
                "GUARD_DESTRUCTIVE=1 is set but MAINTENANCE_TOKEN is empty. "
                "Set MAINTENANCE_TOKEN to a strong secret to use guarded endpoints."
            ),
        )
    token = request.headers.get("X-Guard-Token", "")
    if not hmac.compare_digest(token.encode(), _api()._MAINTENANCE_TOKEN.encode()):
        raise HTTPException(
            status_code=403,
            detail="Destructive operation requires a valid X-Guard-Token header.",
        )


STUDENT_REMOVED = "This student was removed, so nothing was saved."


def _is_storage_error(exc: BaseException) -> bool:
    """A failure of the database itself, on either backend. sqlalchemy is only
    looked up when something has already imported it: the SQLite deployments do
    not install it."""
    if isinstance(exc, sqlite3.Error):
        return True
    sa = sys.modules.get("sqlalchemy.exc")
    return sa is not None and isinstance(exc, sa.SQLAlchemyError)


def _persist_or_503(student_id: str, change: Callable[[StudentState], object]) -> StudentState:
    """Change one stored student under the repository's lock (``update_state``).

    404 when the student was erased meanwhile (never re-created), 503 when the
    database failed; nothing was written in either case. ``change`` must be
    quick and must not call the repository; whatever it raises passes through.
    """
    try:
        state = _repo().update_state(student_id, change)
    except StudentRemovedError as exc:
        raise HTTPException(status_code=404, detail=STUDENT_REMOVED) from exc
    except Exception as exc:
        if not _is_storage_error(exc):
            raise
        raise HTTPException(
            status_code=503,
            detail="storage temporarily unavailable — change was not persisted, please retry",
        ) from exc
    # A baseline write changes the peer distribution used by the
    # CHARACTERISTIC_WEIGHTS=shadow cache. Invalidate the whole tenant so
    # both the writer and every peer get fresh report-only statistics.
    from ..quantum import impostor_cache

    impostor_cache.invalidate(student_id)
    return state


# ── Email notification: a documented no-op ────────────────────────────────────


def _send_notification_email(student_name: str, action: str, score: float) -> None:
    """Record that a notification *would* be sent. Sends nothing. By design.

    This is a **documented no-op**, not an unfinished function. It writes one
    INFO line and returns; it opens no socket, reads no credential, and has no
    failure mode. ``SENDGRID_API_KEY`` is accepted by the environment (see the
    flag table in CLAUDE.md) but nothing in this process reads it.

    Why it stays a no-op. Emailing a professor "this submission scored 0.71"
    is a FERPA-relevant disclosure of an academic-integrity signal, and the
    product's whole posture is that a score is a prompt for a pastoral
    conversation rather than an accusation delivered by robot. Which
    recipients, at which thresholds, with what wording and what opt-out, is a
    policy decision for the pilot institutions — not something to settle by
    wiring an SDK because the stub looked unfinished. Until that decision is
    made, sending nothing is the correct behaviour, and this docstring is the
    record of that being a choice.

    The one thing a no-op must not be is *silent to an operator who thinks it
    is live*: see ``log_email_sender_status()``, which says so at startup when
    ``SENDGRID_API_KEY`` is set.

    When the decision lands, the call site is
    ``routers/students_scoring.py`` (post-scoring, after the action is
    determined) and the shape is roughly::

        from sendgrid import SendGridAPIClient
        from sendgrid.helpers.mail import Mail
        SendGridAPIClient(os.environ["SENDGRID_API_KEY"]).send(
            Mail(from_email=..., to_emails=professor_email, ...)
        )

    Anything doing that also needs a real recipient lookup (there is no
    professor-email field on a student today), a per-tenant enable flag, and a
    delivery-failure path that cannot 500 the scoring request.
    """
    log = logging.getLogger(__name__)
    log.info(
        "EMAIL NOTIFICATION [no-op, nothing sent] → action=%s student=%s score=%.3f",
        action,
        student_name,
        score,
    )


def log_email_sender_status() -> None:
    """Say once, at startup, that ``SENDGRID_API_KEY`` is being ignored.

    Called from ``api.py``'s lifespan alongside the other boot-time flag
    lines. Setting a credential and getting silence is the failure mode worth
    closing here: an operator who exports the key has, reasonably, concluded
    that emails now go out, and nothing in the logs would have corrected them.
    One line at boot does — and at boot rather than per scored submission, so
    it stays a fact about the deployment instead of noise in the hot path.

    Says nothing when the key is unset: that operator has made no claim to
    contradict.
    """
    if not os.environ.get("SENDGRID_API_KEY", "").strip():
        return
    # Since 2026-10 the key IS used, but only for account email (Bluebook
    # invites and password resets, original/mailer.py). Scoring notifications
    # stay a documented no-op; say both so neither is assumed.
    logging.getLogger(__name__).warning(
        "SENDGRID_API_KEY is set: account email (invites, password resets) is sent via "
        "original/mailer.py%s. Scoring notifications are still a documented no-op "
        "(routers/_shared.py:_send_notification_email) and are logged, not delivered.",
        "" if os.environ.get("MAIL_FROM", "").strip() else " once MAIL_FROM is also set",
    )


# Login throttle: sliding-window per-IP limit so /auth/login is not freely
# brute-forceable in pilot deployments. In-memory (single-process uvicorn) and
# stdlib-only, matching the app's dependency posture. PBKDF2's ~100ms verify
# cost plus this window makes online guessing impractical.
#
# Overridable via env (defaults unchanged — same opt-in pattern as
# GUARD_DESTRUCTIVE/SECRET_KEY): a real E2E suite legitimately provisions many
# distinct tenants/staff logins per run (tenant-isolation coverage needs
# multiple real logins per test), which exceeds 10/300s at full-suite scale
# on a single shared IP — not brute-forcing, just parallel test fixtures.
# CI sets LOGIN_THROTTLE_MAX_ATTEMPTS higher for the e2e job only; pilot/
# production are untouched unless someone deliberately sets these.
_LOGIN_WINDOW_SEC = int(os.environ.get("LOGIN_THROTTLE_WINDOW_SEC", "300"))
_LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_THROTTLE_MAX_ATTEMPTS", "10"))
_login_attempts: dict = {}  # bucket key -> [monotonic timestamps of FAILED attempts]


def _client_ip(request: Request) -> str:
    """The caller's IP for throttling.

    On a real deploy the socket peer is Render's proxy, so every visitor would
    share one bucket and a class signing in together would lock the whole
    site out (T-20). There we read the first ``X-Forwarded-For`` hop, the
    client as the platform reports it. That hop is client-controlled, so
    ``_throttle_login`` also buckets failures per email: spoofing the header
    cannot buy more guesses against one account.
    """
    if _api()._IS_REAL_DEPLOY:
        first = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if first:
            return first
    return getattr(request.client, "host", "unknown") if request.client else "unknown"


def _throttle_keys(request: Request, email: str, scope: str = "login") -> list[str]:
    # ``scope`` keeps separate budgets per entry point (sign-in, signup,
    # invite redemption); the default preserves the original sign-in keys.
    prefix = "" if scope == "login" else f"{scope}:"
    keys = [f"{prefix}ip:{_client_ip(request)}"]
    e = (email or "").strip().lower()
    if e:
        keys.append(f"{prefix}email:{e}")
    return keys


def _throttle_login(
    request: Request, email: str = "", scope: str = "login", limit: int | None = None
) -> None:
    """Raise 429 when this IP, or this email, has too many recent failures.

    Only failures count (``_record_login_failure``): successful sign-ins no
    longer consume the budget, so a class of students signing in from one
    school network is not throttled by its own successes. ``limit`` replaces
    the attempt budget for a scope that needs a different one.
    """
    import time as _time

    now = _time.monotonic()
    budget = _LOGIN_MAX_ATTEMPTS if limit is None else limit
    for key in _throttle_keys(request, email, scope):
        window = [t for t in _login_attempts.get(key, []) if now - t < _LOGIN_WINDOW_SEC]
        _login_attempts[key] = window
        if len(window) >= budget:
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Try again in a few minutes.",
            )


def _record_login_failure(request: Request, email: str = "", scope: str = "login") -> None:
    """Count one failed attempt against this IP and this email."""
    import time as _time

    now = _time.monotonic()
    for key in _throttle_keys(request, email, scope):
        _login_attempts.setdefault(key, []).append(now)
    if len(_login_attempts) > 10_000:  # bound memory under address churn
        _login_attempts.clear()


# The launch page and its error page share one look. Named "Collections" only:
# a launch can come from a Collections-only workspace, which never shows
# Original's name.
_LAUNCH_BODY = (
    '<body style="font-family:Inter,system-ui;background:#001020;color:#C9A961;'
    'display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px">'
)
_LAUNCH_TEXT = "font-family:'Cormorant Garamond',Georgia,serif;font-size:1.3rem;max-width:32ch;text-align:center;line-height:1.5"


def _render_launch_error(message: str) -> HTMLResponse:
    """A launch link is opened by a browser, so a link that cannot be used
    gets a short page the student can read, not a JSON error body."""
    import html as _html

    page = (
        "<!doctype html><meta charset=utf-8>"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Collections</title>"
        f'{_LAUNCH_BODY}<main><p style="{_LAUNCH_TEXT}">{_html.escape(message)}</p></main></body>'
    )
    return HTMLResponse(page, status_code=400)


def _render_launch_localstorage(ls: dict, redirect: str) -> HTMLResponse:
    """Server-render a page that seeds ``ls`` into localStorage then redirects.

    Shared by the LTI launch and the Bluebook magic-link launch so the token is
    handed to the browser server-side (never left sitting in the destination
    URL) and the app boots with its session/binding already in place.
    """
    sets = "".join(f"localStorage.setItem({json.dumps(k)},{json.dumps(v)});" for k, v in ls.items())
    html = (
        "<!doctype html><meta charset=utf-8><title>Collections</title>"
        f'{_LAUNCH_BODY}<div style="{_LAUNCH_TEXT}">Opening your exam…</div>'
        f"<script>try{{{sets}}}catch(e){{}}"
        f"var u={json.dumps(redirect)};try{{window.top.location.replace(u);}}catch(e){{location.replace(u);}}"
        "</script></body>"
    )
    return HTMLResponse(html)


def _signup_open() -> bool:
    """Whether the public teacher signup is enabled on this deploy.

    ``SELF_SERVE_SIGNUP=0`` makes the pilot invitation-only: professors are
    then onboarded with ``scripts/invite_professor.py``. Read per request so an
    operator can flip it with a restart and tests can monkeypatch the env."""
    return os.environ.get("SELF_SERVE_SIGNUP", "1").strip() != "0"


def _launch_products(tenant_id: str) -> str:
    """The ``original_products`` localStorage value for a launch page.

    Sign-in responses carry the tenant's products; launch pages must too, or
    the SPA falls back to assuming Original and a Bluebook-only student's
    seal stalls on 403s from the Original routes."""
    return json.dumps(sorted(principal_mod.tenant_products(tenant_id or None)))


_MAGIC_SESSION_TTL = 12 * 3600  # a single exam-day sitting, not a week


def _exam_submissions(exam: dict) -> list[dict]:
    """The submissions that belong to ``exam``'s own workspace.

    A row can name an exam id from another workspace (a student or staff
    member who typed or was handed one). Such a row is that other workspace's
    data: it must never be listed, exported or written to a profile by the
    exam's owner. An exam with no tenant (a legacy row) has nothing to compare
    against, so all of its rows are returned.
    """
    subs = _repo().list_bluebook_submissions_for_exam(exam["id"])
    tenant = exam.get("tenant_id")
    if tenant is None:
        return subs
    return [s for s in subs if s.get("tenant_id") == tenant]


def _bluebook_tenant(request: Request) -> str:
    p = getattr(request.state, "principal", None)
    if p and not p.is_demo:
        return p.tenant_id
    return principal_mod.DEMO_TENANT


def _int_or(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _require_student_session(request: Request) -> dict:
    """Resolve the signed-in student from the session token, or 401."""
    auth = request.headers.get("Authorization", "")
    token = (
        auth[7:]
        if auth.lower().startswith("bearer ")
        else request.headers.get("X-Student-Token", "")
    )
    session = student_auth.verify_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="Not signed in.")
    return session


def _caller_is_trusted(request: Request) -> bool:
    """Whether the caller's own principal carries baseline-write trust:
    an authenticated staff role, or the anonymous demo principal off a real
    deploy (the zero-login sandbox). On a real deploy the anonymous
    principal is not authenticated and gets no trust — the same posture as
    ``_require_staff``. It carries a synthetic staff role ("operator" by
    default, see principal.py), so it is settled before the role check;
    otherwise dropping the Authorization header would buy *more* trust than
    sending a real student session."""
    p = getattr(request.state, "principal", None)
    if p is None:
        return False
    if p.is_demo:
        return not _api()._IS_REAL_DEPLOY
    return p.role in _STAFF_ROLES


def _authorize_provenance(
    request: Request | None, student_id: str, requested: str
) -> tuple[str, bool]:
    """Resolve the *effective* provenance for a baseline write.

    Trusted provenances must be attested; an unattested student write is
    downgraded (never rejected — the sample is still recorded, just at the
    self-upload trust level). Rules:

      • unverified / unknown        → unchanged.
      • in-process server call (request is None, e.g. seed scripts) → unchanged
                                       (server authority, no HTTP principal).
      • a trusted caller (``_caller_is_trusted``) → unchanged.
      • 'proctored' from a student with a valid proctor attestation
        (``X-Proctor-Attestation``, minted server-side at exam launch) for
        THIS student → unchanged. An attestation vouches for a proctored
        sitting only: it never buys 'verified' or 'canvas', which the
        single-use ledger (T-69) does not track.
      • otherwise → downgraded to 'unverified'.

    Returns ``(effective_provenance, was_downgraded)``.
    """
    if requested not in _TRUSTED_PROVENANCE or request is None:
        return requested, False
    if _caller_is_trusted(request):
        return requested, False
    attestation = request.headers.get("X-Proctor-Attestation", "")
    if (
        requested == "proctored"
        and attestation
        and student_auth.verify_proctor_attestation(attestation, student_id)
    ):
        return requested, False
    return "unverified", True


# ── Serialisation helper ──────────────────────────────────────────────────────


def _to_response(r, arc=None, report=None, sources=None, state=None) -> Layer7OutputResponse:
    """Convert internal dataclasses → Pydantic response model.

    ``sources`` is the score route's one lookup of how each past paper got in
    (``approved_papers.gate_sources``), so ``baseline_integrity`` counts
    approved papers under rule B without reading the records again. It is
    paired with ``state``, the stored state those sources were read from, so
    the labels always describe the samples they were made for; ``sources``
    without ``state`` is ignored. Other
    callers (the admin playground) pass none: no ``unverified`` sample counts."""
    from ..explainer import explain

    # Phase 6: ScoringReport → ScoringReportOut. Built upstream when a
    # manifest exists; None preserves Phase 1 byte-identical responses.
    report_out: ScoringReportOut | None = None
    if report is not None:
        report_out = ScoringReportOut(**report.to_dict())

    # Report-only baseline health diagnostic (T-70). No env flag gates this
    # — it never touches deviation_score, quantum_fidelity, or the
    # recommendation, only what gets reported alongside them — so it is
    # attempted on every response rather than behind a flag. `r`
    # (Layer7Output) carries no direct reference to the persisted state, so
    # it is re-fetched here by student id; that re-fetch and the build
    # itself are both wrapped defensively (mirroring build_baseline_
    # integrity's own internal abstain-to-None convention) so a persistence
    # hiccup or a malformed state can never break the primary score
    # response. Absent for unpersisted/synthetic states (e.g. the admin
    # playground's "__playground__" student), same as every other
    # signal that depends on repository-backed state.
    baseline_integrity_out: BaselineIntegrityOut | None = None
    try:
        from ..baseline_integrity import build_baseline_integrity

        # The state the route's sources were read from, when it passes one;
        # otherwise re-read (and count without sources). Never positional reuse
        # of sources against a different read: a remove plus an add between
        # the two would shift every label by one.
        _bi_state = state if state is not None else _repo().get(r.student_id)
        if _bi_state is not None:
            _bi = build_baseline_integrity(
                _bi_state,
                sources=sources if state is not None and sources is not None else None,
            )
            if _bi is not None:
                baseline_integrity_out = BaselineIntegrityOut(**_bi.__dict__)
    except Exception:
        logging.getLogger(__name__).exception(
            "baseline_integrity computation failed for %s — signal skipped", r.student_id
        )

    return Layer7OutputResponse(
        student_id=r.student_id,
        submission_id=r.submission_id,
        authorship=AuthorshipSignalOut(
            authorship_probability=r.authorship.authorship_probability,
            deviation_score=r.authorship.deviation_score,
            llr_deviation_score=r.authorship.llr_deviation_score,
        ),
        trajectory=TrajectoryConformanceOut(
            direction=r.trajectory.direction,
            alignment=r.trajectory.alignment,
            confidence=r.trajectory.confidence,
            adjustment_factor=r.trajectory.adjustment_factor,
        ),
        interference=InterferenceDecompositionOut(
            total_probability=r.interference.total_probability,
            constructive_features=[
                FeatureContributionOut(**fc.__dict__) for fc in r.interference.constructive_features
            ],
            destructive_features=[
                FeatureContributionOut(**fc.__dict__) for fc in r.interference.destructive_features
            ],
            broken_entanglements=[
                EntanglementAnomalyOut(
                    feature_a=e.feature_a,
                    feature_b=e.feature_b,
                    tier_a=e.tier_a,
                    tier_b=e.tier_b,
                    anomaly_score=e.anomaly_score,
                    label=e.label,
                )
                for e in r.interference.broken_entanglements
            ],
            tier_breakdown=r.interference.tier_breakdown,
        ),
        baseline_confidence=BaselineConfidenceOut(
            purity=r.baseline_confidence.purity,
            sample_count=r.baseline_confidence.sample_count,
            authenticated_count=r.baseline_confidence.authenticated_count,
            effective_sample_count=r.baseline_confidence.effective_sample_count,
            trajectory_confidence=r.baseline_confidence.trajectory_confidence,
            # Closes the WS-7 S9 completeness gap flagged on the schema field:
            # scoring.py has always computed this; it was dropped here.
            von_neumann_entropy=r.baseline_confidence.von_neumann_entropy,
        ),
        domain=DomainSignalOut(
            theological_register_score=r.domain.theological_register_score,
            register_anomaly=r.domain.register_anomaly,
            confessional_balance=r.domain.confessional_balance,
        ),
        recommendation=RecommendedActionOut(
            action=r.recommendation.action,
            confidence=r.recommendation.confidence,
            rationale=r.recommendation.rationale,
        ),
        tension_arc=TensionArcOut(
            catastrophe_index=arc.catastrophe_index,
            resolution_ratio_mean=arc.resolution_ratio_mean,
            resolution_ratio_std=arc.resolution_ratio_std,
            mean_tension=arc.mean_tension,
            max_tension=arc.max_tension,
            authenticity_signal=arc.authenticity_signal,
            arc_flag=arc.arc_flag,
            arc_flag_reason=arc.arc_flag_reason,
            tension_series=arc.tension_series,
        )
        if arc is not None
        else None,
        feature_vector=r.feature_vector,
        baseline_vector=r.baseline_vector,
        catastrophic_drift=getattr(r, "catastrophic_drift", False),
        catastrophic_drift_rms_z=getattr(r, "catastrophic_drift_rms_z", 0.0),
        typicality_p_far=getattr(r, "typicality_p_far", None),
        typicality_p_central=getattr(r, "typicality_p_central", None),
        typicality_band=getattr(r, "typicality_band", None),
        typicality_n=getattr(r, "typicality_n", 0),
        typicality_source=getattr(r, "typicality_source", None),
        typicality_calibration=getattr(r, "typicality_calibration", None),
        # Topic-adaptive variance inflation audit trail (TOPIC_VARIANCE_
        # INFLATION). Previously computed on Layer7Output but never copied
        # here, which made shadow mode's entire output unreachable outside
        # unit tests -- CLAUDE.md instructs operators to "run shadow first"
        # for Stage 1 of the rollout, and that requires these fields to
        # actually reach the response. Follows the same getattr(...,
        # default) pattern as the typicality_* fields immediately above.
        topic_inflation_applied=getattr(r, "topic_inflation_applied", False),
        topic_distance=getattr(r, "topic_distance", None),
        topic_mean_inflation=getattr(r, "topic_mean_inflation", None),
        deviation_score_inflated=getattr(r, "deviation_score_inflated", None),
        # Characteristic per-student weighting (CHARACTERISTIC_WEIGHTS). Same
        # reasoning as the topic block above: shadow mode's entire output is
        # unreachable outside unit tests unless these reach the response, and
        # a shadow soak is the whole point of the shadow mode.
        characteristic_weighting_applied=getattr(r, "characteristic_weighting_applied", False),
        characteristic_mode=getattr(r, "characteristic_mode", None),
        characteristic_factor_dispersion=getattr(r, "characteristic_factor_dispersion", None),
        characteristic_rms_z_preview=getattr(r, "characteristic_rms_z_preview", None),
        characteristic_deviation_preview=getattr(r, "characteristic_deviation_preview", None),
        writer_line_z=getattr(r, "writer_line_z", None),
        writer_line_action=getattr(r, "writer_line_action", None),
        # Opportunity mask (OPPORTUNITY_MASK). Same reasoning again: a shadow
        # soak can only be read if its preview reaches the response.
        opportunity_mask_applied=getattr(r, "opportunity_mask_applied", False),
        opportunity_mode=getattr(r, "opportunity_mode", None),
        unmeasured_features=getattr(r, "unmeasured_features", None),
        opportunity_deviation_preview=getattr(r, "opportunity_deviation_preview", None),
        # The block-quote transition guard: absent from the JSON unless true.
        quote_guard_applied=getattr(r, "quote_guard_applied", False),
        # Length-matched baseline (LENGTH_MATCHED_BASELINE): same reasoning.
        length_match_applied=getattr(r, "length_match_applied", False),
        length_match_mode=getattr(r, "length_match_mode", None),
        length_match_pieces=getattr(r, "length_match_pieces", None),
        length_match_deviation_preview=getattr(r, "length_match_deviation_preview", None),
        length_match_action_preview=getattr(r, "length_match_action_preview", None),
        # Habit weights (HABIT_WEIGHTS): same reasoning.
        habit_weights_applied=getattr(r, "habit_weights_applied", False),
        habit_weights_mode=getattr(r, "habit_weights_mode", None),
        habit_weights_deviation_preview=getattr(r, "habit_weights_deviation_preview", None),
        habit_weights_action_preview=getattr(r, "habit_weights_action_preview", None),
        habit_reference=getattr(r, "habit_reference", None),
        pattern_distance_applied=getattr(r, "pattern_distance_applied", False),
        pattern_distance_mode=getattr(r, "pattern_distance_mode", None),
        pattern_distance=getattr(r, "pattern_distance", None),
        pattern_deviation_preview=getattr(r, "pattern_deviation_preview", None),
        pattern_action_preview=getattr(r, "pattern_action_preview", None),
        # Writing mixes (WRITING_MIXES): absent from the JSON unless set.
        writing_mixes_applied=getattr(r, "writing_mixes_applied", False),
        writing_mixes_mode=getattr(r, "writing_mixes_mode", None),
        small_words_distance=getattr(r, "small_words_distance", None),
        grammar_pairs_distance=getattr(r, "grammar_pairs_distance", None),
        writing_mixes_deviation_preview=getattr(r, "writing_mixes_deviation_preview", None),
        writing_mixes_action_preview=getattr(r, "writing_mixes_action_preview", None),
        # Length-matched submission (LENGTH_MATCHED_SUBMISSION): absent from
        # the JSON unless set.
        length_match_submission_applied=getattr(r, "length_match_submission_applied", False),
        length_match_submission_mode=getattr(r, "length_match_submission_mode", None),
        length_match_submission_pieces=getattr(r, "length_match_submission_pieces", None),
        length_match_submission_deviation_preview=getattr(
            r, "length_match_submission_deviation_preview", None
        ),
        length_match_submission_action_preview=getattr(
            r, "length_match_submission_action_preview", None
        ),
        # Phase 3: ContextManifestOut when CONTEXT_MANIFEST_ENABLED=1, else None.
        context_manifest=(
            ContextManifestOut(**getattr(r, "context_manifest", None))
            if getattr(r, "context_manifest", None) is not None
            else None
        ),
        # Phase 6: ScoringReportOut when a manifest+report were built.
        report=report_out,
        # AI-likelihood: AiLikelihoodOut when AI_LIKELIHOOD_ENABLED=1 and the
        # detector produced a signal, else None (byte-identical when off).
        ai_likelihood=(
            AiLikelihoodOut(
                probability=r.ai_likelihood.probability,
                band=r.ai_likelihood.band,
                model_version=r.ai_likelihood.model_version,
                trained_on=r.ai_likelihood.trained_on,
                top_indicators=[
                    AiIndicatorOut(**ind.__dict__) for ind in r.ai_likelihood.top_indicators
                ],
            )
            if getattr(r, "ai_likelihood", None) is not None
            else None
        ),
        style_authorship=(
            StyleAuthorshipOut(**r.style_authorship.__dict__)
            if getattr(r, "style_authorship", None) is not None
            else None
        ),
        baseline_integrity=baseline_integrity_out,
        drift_analysis=(
            DriftAnalysisOut(**r.drift_analysis.to_dict())
            if getattr(r, "drift_analysis", None) is not None
            else None
        ),
        trend_aware_typicality=(
            TrendAwareTypicalityOut(**r.trend_aware_typicality.to_dict())
            if getattr(r, "trend_aware_typicality", None) is not None
            else None
        ),
        fused_score=(
            FusedScoreOut(**r.fused_score.__dict__)
            if getattr(r, "fused_score", None) is not None
            else None
        ),
        # Human-friendly explanation for professors/instructors
        human_explanation=explain(r),
    )


def _audit_maintenance_access(username: str, remote: str) -> None:
    """Write a warning-level log entry for every maintenance login."""
    import datetime

    log = logging.getLogger(__name__)
    log.warning(
        "MAINTENANCE ACCESS: user=%r remote=%s at %s",
        username,
        remote,
        datetime.datetime.utcnow().isoformat() + "Z",
    )


DEFAULT_MIN_BASELINE_SAMPLES = 3


def min_baseline_samples() -> int:
    """Approved baseline papers required before Original scores a student.

    Default 3. ``MIN_BASELINE_SAMPLES`` may raise it (or lower it for research
    harnesses); values below 1 fall back to 1."""
    raw = os.environ.get("MIN_BASELINE_SAMPLES", "").strip()
    try:
        return max(1, int(raw)) if raw else DEFAULT_MIN_BASELINE_SAMPLES
    except ValueError:
        return DEFAULT_MIN_BASELINE_SAMPLES


def drift_gate_advisory() -> bool:
    """``DRIFT_GATE=advisory``: the baseline drift check still runs and is
    reported, but never holds a teacher's paper out of the baseline.

    Default ``hold`` keeps the Phase 8 behaviour (202/409 on a single add, a
    per-file hold in a batch). The 2026-11 alpha builds each baseline from
    exactly three papers the teacher has vouched for, and a held paper has no
    override, so one outlier left a volunteer below the three-paper floor.
    ``advisory`` (also ``off``) admits the paper and keeps the drift reading
    on the response."""
    return os.environ.get("DRIFT_GATE", "hold").strip().lower() in {"advisory", "off"}
