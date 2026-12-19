from datetime import date
from unittest.mock import patch

from app.core.url_security import UnsafeURLError
from app.db.models import Scholarship, ScholarshipSource
from app.services.change_detector import compute_content_hash
from app.services.monitor import _merge_incoming_with_existing
from app.services.pdf_enrichment import collect_official_pdf_urls, enrich_scholarship_from_official_pdfs
from app.services.pdf_extractor import parse_candidate_fields_from_text


def _make_pdf_bytes(text: str) -> bytes:
    """Create a valid single-page PDF with wrapped extractable text inside page margins."""
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    # Use insert_textbox so long text wraps within page bounds instead of clipping past the right edge
    rect = fitz.Rect(50, 50, page.rect.width - 50, page.rect.height - 50)
    page.insert_textbox(rect, text, fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_parse_candidate_fields_with_evidence_snippets():
    sample = (
        "AICTE Pragati Scholarship Scheme for Girl Students.\n"
        "Only for girl students admitted to first year of Technical Degree course (B.Tech).\n"
        "Family income from all sources should not be more than Rs. 8 lakh per annum.\n"
        "Minimum 60% marks required in qualifying exam.\n"
        "Required documents: income\ncertificate, admission letter, fee receipt, bonafide certificate.\n"
    )
    parsed = parse_candidate_fields_from_text(sample, include_evidence=True)

    assert parsed["maximum_family_income"] == 800000.0
    assert parsed["minimum_cgpa"] is None  # Percentage must NOT be fabricated into CGPA
    assert parsed["minimum_percentage"] == 60.0
    assert "B.Tech" in parsed["eligible_courses"]
    assert "Technical Degree" in parsed["eligible_courses"]
    assert "1st Year" in parsed["eligible_academic_years"]
    assert "Income certificate" in parsed["required_documents"]
    assert "Bonafide certificate" in parsed["required_documents"]
    assert parsed["gender_hint"] == "Female"
    assert "8 lakh" in parsed["evidence_snippets"]["maximum_family_income"].lower()


def test_enrich_scholarship_populates_missing_only_and_stays_pending(db):
    nsp_source = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()
    sch = Scholarship(
        source_id=nsp_source.id,
        source_identifier="nsp-pragati-test",
        scholarship_name="AICTE - Pragati Scholarship Scheme For Girl Students (Technical Degree)",
        provider="All India Council for Technical Education",
        description="Official scheme listing detected on NSP.",
        scholarship_type="Merit",
        eligible_courses=["B.Tech"],  # Already set — must NOT be overwritten
        application_start_date=date(2026, 8, 1),
        application_deadline=date(2026, 10, 31),
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        official_application_url="https://scholarships.gov.in/All-Scholarships",
        other_eligibility_conditions={
            "official_guidelines_pdf": "https://scholarships.gov.in/public/schemeGuidelines/pragati.pdf",
            "official_faq_pdf": "https://scholarships.gov.in/public/FAQ/pragati_faq.pdf",
            "nsp_window_status": "OPEN",
        },
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "AICTE - Pragati"}),
    )
    db.add(sch)
    db.commit()

    assert len(collect_official_pdf_urls(sch)) == 2

    guideline_pdf = _make_pdf_bytes(
        "Family income should not be more than Rs. 8 lakh per annum. "
        "Open for first year Diploma and B.E students. "
        "Documents: income certificate, admission letter."
    )
    faq_pdf = _make_pdf_bytes(
        "Eligible categories: SC, ST, OBC, General. Minimum 60% marks."
    )

    def fake_get(url, **kwargs):
        if "pragati.pdf" in url:
            return (200, guideline_pdf, {"Content-Type": "application/pdf"}, url)
        return (200, faq_pdf, {"Content-Type": "application/pdf"}, url)

    with patch("app.services.pdf_enrichment.safe_http_get", side_effect=fake_get):
        res = enrich_scholarship_from_official_pdfs(db, sch, force=True)

    db.refresh(sch)
    assert res["status"] == "ENRICHED"
    assert res["confidence"] == "HIGH"
    assert sch.verification_status == "PENDING_REVIEW"  # Never auto-verified!
    assert sch.maximum_family_income == 800000.0
    assert sch.eligible_courses == ["B.Tech"]  # Preserved existing non-empty field
    assert sch.eligible_academic_years == ["1st Year"]
    assert "Income certificate" in sch.required_documents
    assert sch.application_deadline == date(2026, 10, 31)  # Unchanged
    assert sch.other_eligibility_conditions["pdf_evidence"]["extracted_fields"]["minimum_percentage"] == 60.0
    assert sch.minimum_cgpa is None
    assert sch.other_eligibility_conditions["nsp_window_status"] == "OPEN"
    # Rules synced as unverified while PENDING_REVIEW
    assert all(not r.is_verified for r in sch.eligibility_rules)


def test_enrich_scholarship_handles_blocked_and_non_pdf_gracefully(db):
    nsp_source = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()
    sch = Scholarship(
        source_id=nsp_source.id,
        source_identifier="nsp-broken-pdf",
        scholarship_name="Test Scheme With Bad PDF",
        provider="Test Ministry",
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        official_application_url="https://scholarships.gov.in/All-Scholarships",
        other_eligibility_conditions={
            "official_guidelines_pdf": "https://scholarships.gov.in/public/bad.pdf",
            "official_faq_pdf": "https://scholarships.gov.in/public/blocked.pdf",
        },
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "Test Scheme With Bad PDF"}),
    )
    db.add(sch)
    db.commit()

    def fake_get(url, **kwargs):
        if "bad.pdf" in url:
            return (200, b"<html>404</html>", {"Content-Type": "text/html"}, url)
        raise UnsafeURLError("Blocked private IP")

    with patch("app.services.pdf_enrichment.safe_http_get", side_effect=fake_get):
        res = enrich_scholarship_from_official_pdfs(db, sch, force=True)

    assert res["status"] == "FETCH_FAILED"
    assert res["confidence"] == "NONE"
    assert sch.verification_status == "PENDING_REVIEW"


def test_monitor_merge_preserves_enriched_and_verified_fields(db):
    nsp_source = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()
    existing = Scholarship(
        source_id=nsp_source.id,
        source_identifier="nsp-merge-test",
        scholarship_name="AICTE - Pragati Scholarship Scheme",
        provider="AICTE",
        description="Verified description from official guideline PDF.",
        maximum_family_income=800000.0,
        eligible_courses=["B.Tech", "B.E"],
        required_documents=["Income certificate"],
        other_eligibility_conditions={
            "official_guidelines_pdf": "https://scholarships.gov.in/a.pdf",
            "pdf_evidence": {"confidence": "HIGH", "fetched_at": "2026-12-19T00:00:00+00:00"},
            "nsp_window_status": "OPEN",
        },
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        official_application_url="https://scholarships.gov.in/a.pdf",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="VERIFIED_IMPORT",
        content_hash="dummy",
    )

    incoming = {
        "scholarship_name": "AICTE - Pragati Scholarship Scheme",
        "description": "Official scheme listing detected on National Scholarship Portal. Administrator verification required.",
        "maximum_family_income": None,
        "eligible_courses": None,
        "required_documents": None,
        "other_eligibility_conditions": {
            "official_guidelines_pdf": "https://scholarships.gov.in/a.pdf",
            "nsp_window_status": "CLOSED",
        },
    }

    merged = _merge_incoming_with_existing(existing, incoming, nsp_source)

    assert merged["maximum_family_income"] == 800000.0
    assert merged["eligible_courses"] == ["B.Tech", "B.E"]
    assert merged["required_documents"] == ["Income certificate"]
    assert merged["description"] == "Verified description from official guideline PDF."
    assert merged["other_eligibility_conditions"]["pdf_evidence"]["confidence"] == "HIGH"
    assert merged["other_eligibility_conditions"]["nsp_window_status"] == "CLOSED"
