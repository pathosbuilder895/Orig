"""Branch tests for original/routers/students_baseline.py (part 2, task 1).

Covers the batch importer (POST /students/{id}/baseline/upload-batch), the
single-sample endpoint (POST /students/{id}/baseline), the Bbook
proctored-baseline request endpoint, and the remaining arms of the
``_existing_text_hashes`` dedup helper.
"""

from __future__ import annotations

import io

import pytest

BATCH = "/students/{sid}/baseline/upload-batch"
SINGLE = "/students/{sid}/baseline"
REQUEST_BASELINE = "/students/{sid}/request-baseline"

GOOD_TEXT = (
    "The doctrine of vocation, as articulated in the letters, situates daily labor "
    "within a larger account of providence. " * 30
)

# ── Stylistically-uniform baseline texts + a wildly different outlier ─────────
# Used to exercise the Phase 8 drift gate on both the single-add endpoint
# (202 flag_for_review / 409 rebaseline) and the batch endpoint's soft
# per-file drift_holds. Anchor tiers 4 (char/punctuation) and 6 (idiosyncratic)
# are what check_drift compares by default; the outlier leans hard on
# contractions, semicolons, dashes, and quotes to push those tiers past the
# 0.30 magnitude threshold (verified empirically against StudentState.check_drift).
U1 = (
    "The doctrine of vocation situates daily labor within a larger account of providence. "
    "Faithful work in an ordinary calling honors the same God who ordained the extraordinary. "
    "Scripture repeatedly affirms that diligence in one's station is itself a form of worship. "
) * 15
U2 = (
    "Systematic theology proceeds by careful attention to the whole counsel of Scripture. "
    "Each doctrine must be weighed against the entire canon rather than isolated proof texts. "
    "The task requires patience, humility, and a willingness to be corrected by the text. "
) * 15
U3 = (
    "Pastoral ministry demands both doctrinal precision and genuine compassion for the flock. "
    "A shepherd who neglects sound teaching fails his people as surely as one lacking mercy. "
    "The two callings, teaching and caring, are never rightly separated in faithful practice. "
) * 15
OUTLIER_TEXT = (
    'OMG!!! ur baseline thing is SOOO weird lol -- like, "whatever" (i guess); '
    "idk, u know?? c'mon -- don't u think so; totally, right?! "
    "e.g. this ain't gonna work; i.e. it's kinda broken -- (maybe) \"who knows\"; "
) * 15

# ── Text engineered to produce a non-zero tension-arc catastrophe index ───────
# analyze_tension_arc needs paragraph-to-paragraph variance in resolution ratio:
# one paragraph that raises tension (But/However/Although...) and never
# resolves it, another that raises tension and then explicitly resolves it
# (Therefore/Thus/In conclusion...). Verified empirically to yield
# catastrophe_index > 0 (kappa ~0.108) via original.tension_arc.analyze_tension_arc.
_ARC_UNRESOLVED = (
    "But the committee could not agree on the wording of the final clause. "
    "However the chair pressed forward without a vote, hoping consensus would emerge later. "
    "Although several members objected in the hallway afterward, no formal record was made. "
    "Yet the deadline loomed, and nobody wanted to be the one who delayed the report further. "
    "While some believed the omission was deliberate, others thought it simple oversight. "
    "Despite repeated requests, the missing appendix was never actually produced by anyone. "
)
_ARC_RESOLVED = (
    "But the initial data seemed to contradict the working hypothesis entirely. "
    "However repeated trials under controlled conditions told a different story. "
    "Therefore the team concluded the original anomaly was an instrument error. "
    "Thus the hypothesis was retained, and the paper was submitted for review. "
    "In conclusion the discrepancy resolved itself once the calibration was fixed. "
    "Finally the committee approved the manuscript for publication without further delay. "
)
CATASTROPHE_TEXT = (_ARC_UNRESOLVED + "\n\n" + _ARC_RESOLVED) * 3


def _post_files(client, sid, files, provenance="verified", assignment="", headers=None):
    return client.post(
        BATCH.format(sid=sid),
        files=[("files", f) for f in files],
        data={"provenance": provenance, "assignment": assignment},
        headers=headers or {},
    )


def _stored_samples(sid):
    """(provenance, auth_weight) per persisted sample — the property the
    provenance-authorization tests must pin, not just the response body."""
    from original.repository import get_repository

    state = get_repository().get(sid)
    return [(s.provenance, s.auth_weight) for s in state.samples]


def _add_baseline(client, sid, text, provenance="verified", **extra):
    payload = {"text": text, "provenance": provenance, "assignment": ""}
    payload.update(extra)
    return client.post(SINGLE.format(sid=sid), json=payload)


class TestUploadBatchBranches:
    def test_unknown_provenance_is_422(self, live_client, store_reset):
        r = _post_files(
            live_client,
            "s-batch-1",
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
            provenance="notarized",
        )
        assert r.status_code == 422
        assert "provenance" in r.json()["detail"]

    @pytest.mark.parametrize("requested", ["proctored", "verified", "canvas"])
    def test_student_self_asserted_trusted_provenance_is_stored_downgraded(
        self, live_client, store_reset, requested
    ):
        """T-67: the BATCH route gates high-trust provenance exactly as the
        single-add route does. A student token self-asserting any trusted
        provenance (no proctor attestation) is downgraded to 'unverified'.

        Asserts the PERSISTED sample, not only the response envelope: a
        regression that keeps the guard call but stores the requested
        provenance would still report a downgrade — the response alone
        cannot distinguish that from the fix (deep review, 2026-09-20)."""
        from original import principal as pr

        sid = f"acme:selfassert-batch-{requested}"
        token = pr.mint_principal_token(sid, "student", "acme")
        r = _post_files(
            live_client,
            sid,
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
            provenance=requested,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 1
        assert body["provenance_downgraded"] is True
        assert body["requested_provenance"] == requested
        assert body["provenance"] == "unverified"
        assert _stored_samples(sid) == [("unverified", 0.5)]

    def test_staff_trusted_provenance_is_not_downgraded(self, live_client, store_reset):
        """The authorized path is byte-identical: a staff principal keeps the
        requested provenance and full weight, both in the response and in
        the stored sample."""
        from original import principal as pr

        sid = "acme:staff-batch"
        token = pr.mint_principal_token("prof_acme", "professor", "acme")
        r = _post_files(
            live_client,
            sid,
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
            provenance="verified",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["provenance_downgraded"] is False
        assert body["provenance"] == "verified"
        assert _stored_samples(sid) == [("verified", 1.0)]

    def test_downgrade_is_audit_logged(self, live_client, store_reset):
        """A downgrade on the batch route leaves the same forensic trace
        add_baseline leaves (deep review, Important #3)."""
        from original import principal as pr
        from original.repository import get_repository

        sid = "acme:audit-batch"
        token = pr.mint_principal_token(sid, "student", "acme")
        r = _post_files(
            live_client,
            sid,
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200, r.text
        rows = get_repository().list_audit(student_id=sid, action="baseline_batch_upload")["items"]
        assert rows, "no baseline_batch_upload audit row written"
        details = rows[0]["details"]
        assert details["provenance"] == "unverified"
        assert details["requested_provenance"] == "verified"
        assert details["provenance_downgraded"] is True
        assert details["imported"] == 1

    def test_txt_import_and_duplicate_skip(self, live_client, store_reset):
        payload = [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")]
        first = _post_files(live_client, "s-batch-2", payload)
        assert first.status_code == 200
        assert first.json()["imported"] == 1

        again = _post_files(
            live_client,
            "s-batch-2",
            [("b.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
        )
        body = again.json()
        assert body["imported"] == 0
        assert body["skipped_duplicates"] == 1

    def test_unsupported_extension_is_reported_not_fatal(self, live_client, store_reset):
        r = _post_files(
            live_client,
            "s-batch-3",
            [
                ("notes.rtf", io.BytesIO(b"whatever"), "application/rtf"),
                ("ok.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain"),
            ],
        )
        body = r.json()
        assert body["imported"] == 1
        assert any("unsupported type" in e for e in body["errors"])

    def test_empty_text_file_is_reported(self, live_client, store_reset):
        r = _post_files(
            live_client,
            "s-batch-4",
            [("empty.txt", io.BytesIO(b"   \n"), "text/plain")],
        )
        assert any("no text extracted" in e for e in r.json()["errors"])

    def test_corrupt_docx_hits_the_extraction_error_arm(self, live_client, store_reset):
        r = _post_files(
            live_client,
            "s-batch-5",
            [("broken.docx", io.BytesIO(b"not a zip archive"), "application/msword")],
        )
        assert any("extraction error" in e for e in r.json()["errors"])

    def test_extensionless_filename_takes_the_no_dot_arm(self, live_client, store_reset):
        r = _post_files(
            live_client,
            "s-batch-6",
            [("README", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
        )
        assert any("unsupported type" in e for e in r.json()["errors"])


# ── Step 3: remaining upload_baseline_batch arms ──────────────────────────────


def _docx_bytes(paragraphs: list[str]) -> bytes:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _blank_pdf_bytes() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class TestUploadBatchRemainingArms:
    def test_pdf_extraction_error_hits_the_pdf_arm(self, live_client, store_reset):
        """Not a real PDF, but enters the ``elif ext == "pdf"`` branch and is
        caught by the same extraction-error path as the corrupt-docx arm."""
        r = _post_files(
            live_client,
            "s-batch-pdf",
            [("broken.pdf", io.BytesIO(b"not a pdf file"), "application/pdf")],
        )
        assert any("extraction error" in e for e in r.json()["errors"])

    def test_valid_docx_is_extracted_and_imported(self, live_client, store_reset):
        """students_baseline.py:375 — the real docx-paragraph-join success
        path. Every other batch docx test uses a corrupt file (the
        extraction-error arm) — no existing test imports a genuine .docx."""
        raw = _docx_bytes([GOOD_TEXT, "A second paragraph, also long enough."])
        r = _post_files(
            live_client,
            "s-batch-docx-valid",
            [
                (
                    "paper.docx",
                    io.BytesIO(raw),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            ],
        )
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 1

    def test_valid_pdf_is_extracted_without_raising(self, live_client, store_reset):
        """students_baseline.py:380 — the real pypdf page-extract success
        line. A blank page yields no extractable text (so the sample is
        reported as "no text extracted", not imported — the batch
        importer's own next arm), but line 380 itself must execute without
        raising, which the corrupt-pdf test above never reaches."""
        raw = _blank_pdf_bytes()
        r = _post_files(
            live_client,
            "s-batch-pdf-valid",
            [("scan.pdf", io.BytesIO(raw), "application/pdf")],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 0
        assert any("no text extracted" in e for e in body["errors"])

    def test_feature_extraction_failure_is_reported_not_fatal(
        self, live_client, store_reset, monkeypatch
    ):
        """students_baseline.py:[403,405] — `except Exception as exc:
        errors.append(...); continue` around feature_vector(). A raising
        extractor must not abort the whole batch."""
        import original.routers.students_baseline as students_baseline_mod

        def _boom(text, **kwargs):
            raise RuntimeError("simulated feature extraction failure")

        monkeypatch.setattr(students_baseline_mod, "feature_vector", _boom)

        r = _post_files(
            live_client,
            "s-batch-featurefail",
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 0
        assert any("feature extraction failed" in e for e in body["errors"])

    def test_check_drift_exception_in_batch_still_admits_the_sample(
        self, live_client, store_reset, monkeypatch
    ):
        """students_baseline.py:[436,438] — the batch importer's own
        `except Exception as exc:` around `state.check_drift(sample)`,
        distinct from the single-add endpoint's equivalent
        (test_drift_check_exception_leaves_drift_result_none above) and
        from imports.py's Canvas-side equivalent — three separate call
        sites, three separate arms."""
        from original.quantum.state import StudentState

        def _boom(self, *args, **kwargs):
            raise RuntimeError("simulated check_drift failure in batch")

        monkeypatch.setattr(StudentState, "check_drift", _boom)

        r = _post_files(
            live_client,
            "s-batch-drift-exc",
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 1
        assert body["drift_holds"] == []

    def test_non_authenticated_provenance_skips_tension_arc_update(self, live_client, store_reset):
        """provenance not in ('proctored', 'verified') must still import the
        sample but skip the tension-arc kappa update (line 436's false arm)."""
        r = _post_files(
            live_client,
            "s-batch-unverified",
            [("a.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain")],
            provenance="unverified",
        )
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 1

    def test_catastrophe_index_positive_updates_baseline_kappa(self, live_client, store_reset):
        """A submission whose tension arc actually resolves/unresolves across
        paragraphs takes the ``catastrophe_index > 0`` arm (line 438 true)."""
        r = _post_files(
            live_client,
            "s-batch-catastrophe",
            [("arc.txt", io.BytesIO(CATASTROPHE_TEXT.encode()), "text/plain")],
        )
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 1

    def test_duplicate_within_the_same_batch_is_skipped(self, live_client, store_reset):
        """Two files with identical text in ONE request must dedup against
        each other too, not just against a student's already-persisted
        samples (test_txt_import_and_duplicate_skip, above) — regression
        pin for the seen_hashes fix: it must grow as files are admitted
        within a single call, not only seed from prior requests."""
        r = _post_files(
            live_client,
            "s-batch-samecall-dup",
            [
                ("x.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain"),
                ("y.txt", io.BytesIO(GOOD_TEXT.encode()), "text/plain"),
            ],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 1
        assert body["skipped_duplicates"] == 1

    def test_drift_outlier_is_held_not_imported(self, live_client, store_reset):
        """Three stylistically-uniform baselines establish a baseline_mean;
        a wildly different fourth file trips check_drift (magnitude > 0.30)
        and is recorded in drift_holds instead of being imported."""
        sid = "s-batch-drift"
        baseline_files = [
            (f"u{i}.txt", io.BytesIO(txt.encode()), "text/plain")
            for i, txt in enumerate([U1, U2, U3])
        ]
        setup = _post_files(live_client, sid, baseline_files)
        assert setup.status_code == 200, setup.text
        assert setup.json()["imported"] == 3

        r = _post_files(
            live_client,
            sid,
            [("outlier.txt", io.BytesIO(OUTLIER_TEXT.encode()), "text/plain")],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 0
        assert len(body["drift_holds"]) == 1
        assert body["drift_holds"][0]["filename"] == "outlier.txt"
        assert body["drift_holds"][0]["drift"]["recommendation"] in (
            "flag_for_review",
            "rebaseline",
        )


# ── Step 3: add_baseline (single-sample endpoint) remaining arms ─────────────


class TestAddBaselineBranches:
    def test_unknown_provenance_is_422(self, live_client, store_reset):
        r = _add_baseline(live_client, "s-addbase-badprov", GOOD_TEXT, provenance="notarized")
        assert r.status_code == 422
        assert "provenance" in r.json()["detail"]

    def test_catastrophe_index_positive_updates_baseline_kappa(self, live_client, store_reset):
        r = _add_baseline(live_client, "s-addbase-catastrophe", CATASTROPHE_TEXT)
        assert r.status_code == 200, r.text

    def test_drift_check_exception_leaves_drift_result_none(
        self, live_client, store_reset, monkeypatch
    ):
        """check_drift is best-effort: if it raises, the sample is still
        admitted and the response simply omits the "drift" key (line 198's
        false arm) instead of failing the request."""
        from original.quantum.state import StudentState

        def _boom(self, *args, **kwargs):
            raise RuntimeError("simulated check_drift failure")

        monkeypatch.setattr(StudentState, "check_drift", _boom)

        r = _add_baseline(live_client, "s-addbase-drift-exc", GOOD_TEXT)
        assert r.status_code == 200, r.text
        assert "drift" not in r.json()

    def test_persist_failure_is_a_503(self, live_client, store_reset, monkeypatch):
        """_shared.py:_persist_or_503 — `except sqlite3.Error:` maps a raised
        storage error to a 503 rather than a 500 or a silently-lost write.
        No existing test in the suite drives this seam (grepped for
        `_persist_or_503`/"storage temporarily unavailable" — no hits), so
        it's covered here in add_baseline's natural home."""
        import sqlite3

        from original.repository import SqliteRepository

        def _boom(self, student_id, change):
            raise sqlite3.OperationalError("simulated disk-full write failure")

        monkeypatch.setattr(SqliteRepository, "update_state", _boom)

        r = _add_baseline(live_client, "s-addbase-persist-503", GOOD_TEXT)

        assert r.status_code == 503, r.text
        assert "storage temporarily unavailable" in r.json()["detail"]

    def test_genre_resolution_failure_is_best_effort(self, live_client, store_reset, monkeypatch):
        """students_baseline.py:[92,93] — `except Exception: pass` around
        resolve_genre(). A raising resolver must not fail ingestion; the
        sample is admitted with no genre label."""
        import original.context.resolvers as resolvers_mod

        def _boom(text):
            raise RuntimeError("simulated genre resolver failure")

        monkeypatch.setattr(resolvers_mod, "resolve_genre", _boom)

        r = _add_baseline(live_client, "s-addbase-genre-exc", GOOD_TEXT)

        assert r.status_code == 200, r.text

    def test_baseline_request_autocomplete_failure_is_best_effort(
        self, live_client, store_reset, monkeypatch
    ):
        """students_baseline.py:[175,176] — `except Exception as e:` around
        baseline_requests.mark_completed_for_student(). A raising
        auto-complete must not fail the add itself."""
        import original.baseline_requests as baseline_requests_mod

        def _boom(student_id):
            raise RuntimeError("simulated auto-complete failure")

        monkeypatch.setattr(baseline_requests_mod, "mark_completed_for_student", _boom)

        r = _add_baseline(live_client, "s-addbase-autocomplete-exc", GOOD_TEXT)

        assert r.status_code == 200, r.text
        assert "completed_baseline_requests" not in r.json()

    def test_authenticated_add_completes_pending_baseline_request(
        self, live_client, store_reset, monkeypatch
    ):
        """An authenticated add must auto-complete any outstanding
        magic-link baseline request for the same student (line 200's true
        arm) — the pending request is created for real through the
        request-baseline endpoint, with Bbook itself stubbed out."""
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = bbook_client.BaselineRequestResult(
            externalRequestId="ext-complete-1",
            examId="exam-complete-1",
            status="pending",
            expiresAt=None,
            emailDelivered=False,
            magicLink="https://bbook.example/magic/complete",
        )
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)

        sid = "s-addbase-complete"
        rb = live_client.post(
            REQUEST_BASELINE.format(sid=sid),
            json={"student_email": "complete@x.edu", "student_name": "Completer"},
        )
        assert rb.status_code == 200, rb.text
        external_id = rb.json()["external_request_id"]

        r = _add_baseline(live_client, sid, GOOD_TEXT)
        assert r.status_code == 200, r.text
        assert r.json().get("completed_baseline_requests") == [external_id]

    def test_seal_replay_guard_returns_duplicate_skip(self, live_client, store_reset):
        """A retried baseline upload carrying the same submission_uuid as a
        prior one must not double-count an identical text as a second
        sample — the seal-replay guard's duplicate-skip return (line 68's
        true arm)."""
        sid = "s-addbase-seal-replay"
        first = _add_baseline(live_client, sid, GOOD_TEXT, submission_uuid="seal-uuid-1")
        assert first.status_code == 200, first.text
        assert first.json().get("skipped") is not True

        again = _add_baseline(live_client, sid, GOOD_TEXT, submission_uuid="seal-uuid-1")
        assert again.status_code == 200, again.text
        body = again.json()
        assert body["skipped"] is True
        assert body["reason"] == "duplicate_text"

    def test_self_asserted_trusted_provenance_flags_downgrade_in_response(
        self, live_client, store_reset
    ):
        """A student token self-asserting a trusted provenance without a
        proctor attestation is downgraded to 'unverified' — the response
        must surface provenance_downgraded/requested_provenance (line 193's
        true arm) so a UI can explain the weaker sample rather than hide it."""
        from original import principal as pr

        sid = "acme:selfassert-addbase"
        token = pr.mint_principal_token(sid, "student", "acme")
        r = live_client.post(
            SINGLE.format(sid=sid),
            json={"text": GOOD_TEXT, "provenance": "verified", "assignment": ""},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["provenance_downgraded"] is True
        assert body["requested_provenance"] == "verified"


class TestAddBaselineDriftHold:
    """Pins the 202 (flag_for_review) / 409 (rebaseline) drift-gate arms on
    the single-add endpoint: three uniform baselines, then an outlier."""

    def _seed_baseline(self, live_client, sid):
        for txt in (U1, U2, U3):
            r = _add_baseline(live_client, sid, txt)
            assert r.status_code == 200, r.text

    def test_first_outlier_returns_202_flag_for_review(self, live_client, store_reset):
        sid = "s-addbase-drift-202"
        self._seed_baseline(live_client, sid)

        r = _add_baseline(live_client, sid, OUTLIER_TEXT)
        assert r.status_code == 202, r.text
        detail = r.json()["detail"]
        assert detail["status"] == "pending_review"
        assert detail["drift"]["recommendation"] == "flag_for_review"

    def test_second_consecutive_outlier_returns_409_rebaseline(self, live_client, store_reset):
        sid = "s-addbase-drift-409"
        self._seed_baseline(live_client, sid)

        first = _add_baseline(live_client, sid, OUTLIER_TEXT)
        assert first.status_code == 202, first.text

        second = _add_baseline(live_client, sid, OUTLIER_TEXT)
        assert second.status_code == 409, second.text
        detail = second.json()["detail"]
        assert detail["status"] == "rebaseline_required"
        assert detail["drift"]["recommendation"] == "rebaseline"

    def test_advisory_gate_admits_the_outlier_and_reports_the_drift(
        self, live_client, store_reset, monkeypatch
    ):
        """DRIFT_GATE=advisory (the alpha pilot): the check still runs and its
        reading comes back on the response, but the paper joins the baseline."""
        monkeypatch.setenv("DRIFT_GATE", "advisory")
        sid = "s-addbase-drift-advisory"
        self._seed_baseline(live_client, sid)

        r = _add_baseline(live_client, sid, OUTLIER_TEXT)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["authenticated_count"] == 4
        assert body["drift"]["recommendation"] == "flag_for_review"

    def test_advisory_gate_admits_the_outlier_in_a_batch(
        self, live_client, store_reset, monkeypatch
    ):
        monkeypatch.setenv("DRIFT_GATE", "advisory")
        sid = "s-batch-drift-advisory"
        setup = _post_files(
            live_client,
            sid,
            [
                (f"u{i}.txt", io.BytesIO(t.encode()), "text/plain")
                for i, t in enumerate([U1, U2, U3])
            ],
        )
        assert setup.json()["imported"] == 3
        r = _post_files(
            live_client, sid, [("outlier.txt", io.BytesIO(OUTLIER_TEXT.encode()), "text/plain")]
        )
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 1
        assert r.json()["drift_holds"] == []

    def test_default_and_unknown_values_keep_the_hold(self, live_client, store_reset, monkeypatch):
        monkeypatch.setenv("DRIFT_GATE", "anything-else")
        sid = "s-addbase-drift-unknown"
        self._seed_baseline(live_client, sid)
        assert _add_baseline(live_client, sid, OUTLIER_TEXT).status_code == 202


# ── Step 3: request_proctored_baseline (Bbook integration) ───────────────────


class TestRequestProctoredBaseline:
    @staticmethod
    def _stub_result(bbook_client, **overrides):
        base = dict(
            externalRequestId="ext-stub",
            examId="exam-stub",
            status="pending",
            expiresAt=None,
            emailDelivered=False,
            magicLink="https://bbook.example/magic/stub",
        )
        base.update(overrides)
        return bbook_client.BaselineRequestResult(**base)

    def test_disabled_returns_503(self, live_client, store_reset, monkeypatch):
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: False)

        r = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-disabled"),
            json={"student_email": "d@x.edu", "student_name": "Dee"},
        )
        assert r.status_code == 503
        assert "not configured" in r.json()["detail"]

    def test_student_token_refused(self, live_client, store_reset, monkeypatch):
        """T-68: a student may not provision a proctored-baseline exam for
        themselves. The staff guard runs before the Bbook-config check, so an
        authenticated student is refused (403) even with Bbook enabled — it is
        an instructor action."""
        import original.bbook_client as bbook_client
        from original import principal as pr

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        sid = "acme:req-student"
        token = pr.mint_principal_token(sid, "student", "acme")
        r = live_client.post(
            REQUEST_BASELINE.format(sid=sid),
            json={"student_email": "s@x.edu", "student_name": "Stu"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 403, r.text

    def test_success_with_expiry_parses_the_date(self, live_client, store_reset, monkeypatch):
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = self._stub_result(bbook_client, expiresAt="2026-05-18T12:00:00Z")
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)

        r = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-expiry"),
            json={"student_email": "e@x.edu", "student_name": "Em"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["bbook_exam_id"] == "exam-stub"
        assert body["expires_at"] is not None
        assert body["expires_at_iso"] is not None

    def test_success_without_expiry_skips_date_parsing(self, live_client, store_reset, monkeypatch):
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = self._stub_result(bbook_client, expiresAt=None)
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)

        r = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-noexpiry"),
            json={"student_email": "n@x.edu", "student_name": "En"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["bbook_exam_id"] == "exam-stub"
        assert body["expires_at"] is None

    def test_malformed_expiry_leaves_expires_at_none(self, live_client, store_reset, monkeypatch):
        """students_baseline.py:[302,303] — `except Exception: pending.
        expires_at = None`, distinct from the "no expiry at all" arm above
        (`expiresAt is None`, skipping the parse attempt entirely): here
        Bbook returns a non-empty but unparseable ISO string, so
        `datetime.fromisoformat` itself raises."""
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = self._stub_result(bbook_client, expiresAt="not-a-real-timestamp")
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)

        r = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-badexpiry"),
            json={"student_email": "b@x.edu", "student_name": "Bea"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["bbook_exam_id"] == "exam-stub"
        assert body["expires_at"] is None

    def test_bbook_call_failure_is_a_502(self, live_client, store_reset, monkeypatch):
        """students_baseline.py:[285,288] — the `except Exception as e:`
        around the `bbook_client.request_baseline` call itself (distinct
        from `test_disabled_returns_503`, which never reaches this call at
        all)."""
        import original.bbook_client as bbook_client

        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)

        def _boom(**kwargs):
            raise RuntimeError("simulated Bbook outage")

        monkeypatch.setattr(bbook_client, "request_baseline", _boom)

        r = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-bbookdown"),
            json={"student_email": "f@x.edu", "student_name": "Fae"},
        )
        assert r.status_code == 502, r.text
        assert "Bbook call failed" in r.json()["detail"]


class TestBaselineRequestsListEndpoints:
    """students_baseline.py:312,321-322 — neither GET endpoint was ever
    called by any existing test in the suite.

    original.baseline_requests keeps a process-wide in-memory cache that
    hydrates from SQLite once and is NOT reset by store_reset (that only
    swaps the DB file) — tests/test_baseline_requests.py's own fixture
    resets it explicitly for the same reason. Every test below does the
    same (`_reset_cache()` before the call — the module's own documented
    test hook) so it isn't reading requests a sibling test in this same
    file (or an earlier test module in the same process) already recorded.
    """

    def test_list_pending_starts_empty(self, live_client, store_reset):
        import original.baseline_requests as baseline_requests_mod

        baseline_requests_mod._reset_cache()
        r = live_client.get("/baseline-requests/pending")
        assert r.status_code == 200, r.text
        assert r.json() == {"requests": []}

    def test_list_all_starts_empty(self, live_client, store_reset):
        import original.baseline_requests as baseline_requests_mod

        baseline_requests_mod._reset_cache()
        r = live_client.get("/baseline-requests")
        assert r.status_code == 200, r.text
        assert r.json() == {"requests": []}

    def test_list_all_includes_a_recorded_request(self, live_client, store_reset, monkeypatch):
        import original.baseline_requests as baseline_requests_mod
        import original.bbook_client as bbook_client

        baseline_requests_mod._reset_cache()
        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = TestRequestProctoredBaseline._stub_result(bbook_client)
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)
        posted = live_client.post(
            REQUEST_BASELINE.format(sid="s-req-listall"),
            json={"student_email": "g@x.edu", "student_name": "Gia"},
        )
        assert posted.status_code == 200, posted.text

        pending = live_client.get("/baseline-requests/pending")
        assert pending.status_code == 200, pending.text
        assert len(pending.json()["requests"]) == 1

        all_r = live_client.get("/baseline-requests")
        assert all_r.status_code == 200, all_r.text
        assert len(all_r.json()["requests"]) == 1

    def test_pending_is_tenant_scoped_and_hides_other_tenants_emails_and_links(
        self, live_client, store_reset, monkeypatch
    ):
        """The unauthenticated, cross-tenant leak this route used to have:
        staff from one institution could read every institution's pending
        requests, including student emails and live magic-link bearer
        credentials. Staff now see only their own tenant."""
        import original.baseline_requests as baseline_requests_mod
        import original.bbook_client as bbook_client
        from original import principal as pr

        baseline_requests_mod._reset_cache()
        monkeypatch.setattr(bbook_client, "is_enabled", lambda: True)
        result = TestRequestProctoredBaseline._stub_result(bbook_client)
        monkeypatch.setattr(bbook_client, "request_baseline", lambda **kw: result)

        acme_token = pr.mint_principal_token("prof-acme", "professor", "acme")
        beta_token = pr.mint_principal_token("prof-beta", "professor", "beta")
        for sid, email, token in (
            ("acme:req-a", "a@acme.edu", acme_token),
            ("beta:req-b", "b@beta.edu", beta_token),
        ):
            posted = live_client.post(
                REQUEST_BASELINE.format(sid=sid),
                json={"student_email": email, "student_name": "Someone"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert posted.status_code == 200, posted.text

        acme_view = live_client.get(
            "/baseline-requests/pending",
            headers={"Authorization": f"Bearer {acme_token}"},
        )
        assert acme_view.status_code == 200, acme_view.text
        acme_requests = acme_view.json()["requests"]
        assert len(acme_requests) == 1
        assert acme_requests[0]["student_id"] == "acme:req-a"
        assert "b@beta.edu" not in str(acme_requests)

        beta_view = live_client.get(
            "/baseline-requests/pending",
            headers={"Authorization": f"Bearer {beta_token}"},
        )
        assert beta_view.status_code == 200, beta_view.text
        beta_requests = beta_view.json()["requests"]
        assert len(beta_requests) == 1
        assert beta_requests[0]["student_id"] == "beta:req-b"
        assert "a@acme.edu" not in str(beta_requests)

        operator_token = pr.mint_principal_token("op-1", "operator", "acme")
        operator_view = live_client.get(
            "/baseline-requests/pending",
            headers={"Authorization": f"Bearer {operator_token}"},
        )
        assert len(operator_view.json()["requests"]) == 2

        student_token = pr.mint_principal_token("acme:req-a", "student", "acme")
        student_view = live_client.get(
            "/baseline-requests/pending",
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert student_view.status_code == 403, student_view.text


# ── Step 3: _existing_text_hashes remaining arms ──────────────────────────────


class TestExistingTextHashesRemainingArms:
    def test_legacy_sample_without_hash_or_text_is_skipped_during_dedup_scan(
        self, live_client, store_reset
    ):
        """A sample added via the single-add endpoint never carries the
        .text_hash attribute the batch importer stamps on — that's the
        "legacy paste-added" case _existing_text_hashes falls back to hashing
        .text for. An *empty*-text sample additionally has no usable .text
        either, so the loop must skip it cleanly (neither computing nor
        recording a hash) rather than erroring, exercising both remaining
        arms of the helper in one pass."""
        sid = "s-hash-legacy"
        first = _add_baseline(
            live_client, sid, "", provenance="unverified", submission_uuid="uuid-empty-1"
        )
        assert first.status_code == 200, first.text

        second = _add_baseline(
            live_client, sid, GOOD_TEXT, provenance="verified", submission_uuid="uuid-real-1"
        )
        assert second.status_code == 200, second.text
        assert second.json()["sample_index"] == 1


# ── The date papers were written, on an import (2026-11-17) ──────────────────


def test_batch_records_the_written_date_on_every_imported_paper(live_client, store_reset):
    """Imported papers used to be stored with no date, so every quote from one
    read "date not recorded". The import now records the date it is given,
    exactly as a single add does; it never changes a weight."""
    from original.repository import get_repository

    sid = "s-batch-written-date"
    r = live_client.post(
        BATCH.format(sid=sid),
        files=[
            ("files", (f"u{i}.txt", io.BytesIO(t.encode()), "text/plain"))
            for i, t in enumerate([U1, U2])
        ],
        data={"provenance": "verified", "submitted_at": "2026-09-08"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 2
    samples = get_repository().get(sid).samples
    assert [s.submitted_at for s in samples] == ["2026-09-08", "2026-09-08"]
    # Without one, nothing is recorded, as before.
    r = _post_files(live_client, sid, [("u3.txt", io.BytesIO(U3.encode()), "text/plain")])
    assert r.status_code == 200 and get_repository().get(sid).samples[-1].submitted_at == ""


@pytest.mark.parametrize("bad", ["yesterday", "08/09/2026", "2026-13-01"])
def test_batch_refuses_a_date_that_is_not_a_date(live_client, store_reset, bad):
    r = live_client.post(
        BATCH.format(sid="s-batch-bad-date"),
        files=[("files", ("u1.txt", io.BytesIO(U1.encode()), "text/plain"))],
        data={"provenance": "verified", "submitted_at": bad},
    )
    assert r.status_code == 422, r.text
    assert "YYYY-MM-DD" in r.text


def test_health_reports_the_drift_gate_mode(live_client, monkeypatch):
    """Voice Baseline words its drift rule from /health: "advisory" admits every
    paper a teacher adds or approves; anything else is the default hold."""
    monkeypatch.delenv("DRIFT_GATE", raising=False)
    assert live_client.get("/health").json()["drift_gate"] == "hold"
    for value in ("advisory", "off", " Advisory "):
        monkeypatch.setenv("DRIFT_GATE", value)
        assert live_client.get("/health").json()["drift_gate"] == "advisory"
    monkeypatch.setenv("DRIFT_GATE", "anything-else")
    assert live_client.get("/health").json()["drift_gate"] == "hold"


def test_readiness_reports_the_drift_gate_mode(live_client, store_reset, monkeypatch):
    """Voice Baseline reads the mode from the readiness answer it already loads:
    on the live pilot a browser blocker refused the page's request to /health."""
    sid = "s-readiness-drift-mode"
    r = _post_files(live_client, sid, [("u1.txt", io.BytesIO(U1.encode()), "text/plain")])
    assert r.status_code == 200, r.text
    monkeypatch.delenv("DRIFT_GATE", raising=False)
    assert live_client.get(f"/students/{sid}/readiness").json()["drift_gate"] == "hold"
    monkeypatch.setenv("DRIFT_GATE", "advisory")
    assert live_client.get(f"/students/{sid}/readiness").json()["drift_gate"] == "advisory"
