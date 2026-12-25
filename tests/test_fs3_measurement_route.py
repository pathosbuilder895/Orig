"""FS3 comparison guards through the live FastAPI route and isolated test store."""

from pathlib import Path

from original.features import feature_flags as ff
from original.features import opportunity
from original.features.preprocess import preprocess
from original.features.tier1 import TextDoc

FIXTURES = Path(__file__).parent / "fixtures" / "paper_matter"
MODE = "fs3+matter+quote"


def test_score_checks_body_and_habit_support(live_client, store_reset, monkeypatch):
    from original.routers import students_scoring

    monkeypatch.setenv("FEATURE_SET", "3")
    monkeypatch.setenv("MATTER_SPLITTER_ENABLED", "1")
    monkeypatch.setenv("PARAGRAPH_BREAKS_ENABLED", "0")
    monkeypatch.setenv("QUOTE_STRIP_ENABLED", "1")
    monkeypatch.setenv("UPLOAD_ALSO_MEASURE", MODE)
    sid = "demo:fs3_body_guard"
    for name in ("mla_docx", "apa", "chicago_pdf"):
        text = (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")
        response = live_client.post(
            f"/students/{sid}/baseline",
            json={"text": text, "provenance": "verified", "assignment": name},
        )
        assert response.status_code == 200, response.text[:300]

    seen = []
    score = students_scoring.quantum_score

    def recording(*args, **kwargs):
        seen.append(kwargs["n_tokens"])
        return score(*args, **kwargs)

    def submit(text, label):
        return live_client.post(
            f"/students/{sid}/score", json={"text": text, "submission_id": label}
        )

    monkeypatch.setattr(students_scoring, "quantum_score", recording)
    quote = (
        "“" + "The current passes through the valley and into the sea. " * 25 + "The river falls.”"
    )
    empty = submit(quote, "only_quote")
    assert empty.status_code == 422, empty.text[:300]
    assert empty.json()["detail"]["code"] == "insufficient_prose"
    assert seen == []

    body = (FIXTURES / "mla_variants.txt").read_text(encoding="utf-8")
    with ff.measuring(MODE):
        expected = TextDoc(preprocess(body)[0]).word_count
    assert expected > 0
    for label, text in (("plain", body), ("decorated", quote + "\n\n" + body)):
        response = submit(text, label)
        assert response.status_code == 200, response.text[:300]
        assert response.json()["measurement"]["used"] == MODE
    assert seen == [expected, expected]

    def fail_mask(*args, **kwargs):
        raise RuntimeError("test eligibility failure")

    monkeypatch.setattr(opportunity, "unmeasured_mask", fail_mask)
    unavailable = submit(body, "failed_mask")
    assert unavailable.status_code == 503, unavailable.text[:300]
    assert "eligibility" in unavailable.json()["detail"]
    assert seen == [expected, expected]


def test_sections_keep_the_first_counting(live_client, store_reset, monkeypatch):
    """Short sections leave repaired habits with nothing to measure, which the section
    scores do not leave out, so the mixed-writing check stays on the first counting."""
    monkeypatch.setenv("UPLOAD_ALSO_MEASURE", "fs3")
    sid = "demo:fs3_sections"
    texts = [
        (FIXTURES / f"{n}.txt").read_text(encoding="utf-8")
        for n in ("mla_docx", "apa", "chicago_pdf", "mla_variants")
    ]
    for text in texts[:3]:
        r = live_client.post(
            f"/students/{sid}/baseline", json={"text": text, "provenance": "verified"}
        )
        assert r.status_code == 200, r.text[:300]

    def sections():
        r = live_client.post(f"/students/{sid}/score/blend", json={"text": texts[3]})
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        return body.pop("measurement", None), body

    monkeypatch.setenv("FEATURE_SET", "1")
    _, before = sections()
    monkeypatch.setenv("FEATURE_SET", "3")
    stamp, after = sections()
    assert after == before
    assert stamp["requested"] == "fs3" and stamp["used"] == "v1"
    assert "default way" in stamp["fallback"]


def test_a_students_poem_is_not_reported_as_no_writing_on_file(monkeypatch):
    from types import SimpleNamespace

    import pytest
    from fastapi import HTTPException

    from original.routers import me

    monkeypatch.setattr(me, "_require_student_session", lambda r: {"sid": "s", "name": "A"})
    monkeypatch.setattr(me, "require_language_model", lambda **k: None)
    monkeypatch.setattr(me, "_throttle_score", lambda r: None)
    body = SimpleNamespace(text="a poem", title="t")

    def answer(status, detail):
        def refuse(*a, **k):
            raise HTTPException(status_code=status, detail=detail)

        monkeypatch.setattr(me, "score_submission", refuse)
        return me.my_work(None, body)

    poem = answer(422, {"code": "insufficient_prose", "message": "m"})
    assert poem.headline == "Not enough full sentences to compare."
    assert poem.review_opportunity is False
    assert "full sentences" not in answer(422, "not enough papers").headline
    with pytest.raises(HTTPException) as paused:
        answer(503, "busy")
    assert paused.value.status_code == 503
