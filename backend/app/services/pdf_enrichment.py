"""
Official Guideline / FAQ PDF evidence enrichment service.

Fetches PDFs already linked by official scholarship portals (stored in
`scholarship.other_eligibility_conditions` such as `official_guidelines_pdf`,
`official_faq_pdf`, and `official_guideline_pdfs`) using SSRF-safe HTTP fetching,
extracts text with PyMuPDF/pdfplumber, and records candidate eligibility fields
with exact source snippets.

STRICT INTEGRITY GUARANTEES:
- Never invents eligibility criteria or artificial deadlines.
- Never overwrites already-populated (admin-verified or portal-published) fields.
- Never automatically promotes a `PENDING_REVIEW` scholarship to verified status.
- Records full provenance (`pdf_evidence`) so administrators can review snippets
  before approving records into student dashboards.
"""
import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

import requests
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_http_get,
    validate_public_http_url,
)
from app.db.models import Scholarship
from app.services.change_detector import compute_content_hash
from app.services.gemini_service import (
    GeminiNotConfiguredError,
    GeminiServiceError,
    extract_structured_scholarship_from_text,
)
from app.services.matcher import sync_rules_from_scholarship
from app.services.pdf_extractor import extract_text_from_pdf_bytes, parse_candidate_fields_from_text

logger = logging.getLogger(__name__)

MAX_GUIDELINE_PDF_BYTES = 10 * 1024 * 1024  # 10 MB per official PDF


def collect_official_pdf_urls(scholarship: Scholarship) -> list[str]:
    """Return deduplicated public HTTP(S) official guideline/FAQ PDF URLs for a scholarship."""
    meta = scholarship.other_eligibility_conditions or {}
    candidates: list[str] = []

    for key in ("official_guidelines_pdf", "official_faq_pdf"):
        val = meta.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())

    guideline_list = meta.get("official_guideline_pdfs")
    if isinstance(guideline_list, list):
        for val in guideline_list:
            if isinstance(val, str) and val.strip():
                candidates.append(val.strip())

    app_url = (scholarship.official_application_url or "").strip()
    if app_url.lower().split("?", 1)[0].endswith(".pdf"):
        candidates.append(app_url)

    seen: set[str] = set()
    urls: list[str] = []
    for raw in candidates:
        try:
            safe = validate_public_http_url(raw)
        except UnsafeURLError:
            continue
        if safe not in seen:
            seen.add(safe)
            urls.append(safe)
    return urls


def _merge_extracted_candidates(per_doc: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    """Combine candidate extractions across guidelines + FAQ PDFs (guidelines win on scalar conflicts)."""
    merged: dict[str, Any] = {
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": None,
        "application_start_date": None,
        "application_deadline": None,
        "eligible_courses": [],
        "eligible_academic_years": [],
        "eligible_categories": [],
        "required_documents": [],
        "gender_hint": None,
    }
    snippets: dict[str, str] = {}

    scalar_fields = (
        "minimum_cgpa",
        "minimum_percentage",
        "maximum_family_income",
        "application_start_date",
        "application_deadline",
        "gender_hint",
    )
    list_fields = (
        "eligible_courses",
        "eligible_academic_years",
        "eligible_categories",
        "required_documents",
    )

    for doc in per_doc:
        doc_snippets = doc.get("evidence_snippets") or {}
        for f in scalar_fields:
            if merged[f] is None and doc.get(f) is not None:
                merged[f] = doc[f]
                if f in doc_snippets:
                    snippets[f] = doc_snippets[f]
        for f in list_fields:
            existing_set = set(merged[f])
            for val in doc.get(f) or []:
                if val not in existing_set:
                    merged[f].append(val)
                    existing_set.add(val)
            if merged[f] and f not in snippets and f in doc_snippets:
                snippets[f] = doc_snippets[f]

    for f in list_fields:
        merged[f] = sorted(merged[f])

    return merged, snippets


def _parse_iso_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        return None


def enrich_scholarship_from_official_pdfs(
    db: Session,
    scholarship: Scholarship,
    *,
    max_pdfs: int = 3,
    force: bool = False,
) -> dict[str, Any]:
    """
    Fetch and parse linked official guideline/FAQ PDFs for one scholarship.

    Fills ONLY missing (NULL/empty) columns with candidate extractions and stores
    full audit metadata + text snippets inside `other_eligibility_conditions["pdf_evidence"]`.
    Never alters `verification_status`.
    """
    settings = get_settings()
    meta = dict(scholarship.other_eligibility_conditions or {})
    existing_evidence = meta.get("pdf_evidence")
    if isinstance(existing_evidence, dict) and existing_evidence.get("fetched_at") and not force:
        return {
            "scholarship_id": scholarship.id,
            "scholarship_name": scholarship.scholarship_name,
            "status": "SKIPPED_ALREADY_ENRICHED",
            "pdf_count": len(existing_evidence.get("sources") or []),
            "fields_populated": existing_evidence.get("fields_populated") or [],
            "confidence": existing_evidence.get("confidence", "NONE"),
        }

    urls = collect_official_pdf_urls(scholarship)[: max(1, max_pdfs)]
    if not urls:
        return {
            "scholarship_id": scholarship.id,
            "scholarship_name": scholarship.scholarship_name,
            "status": "NO_PDF_URLS",
            "pdf_count": 0,
            "fields_populated": [],
            "confidence": "NONE",
        }

    source_logs: list[dict[str, Any]] = []
    per_doc_candidates: list[dict[str, Any]] = []
    combined_doc_texts: list[str] = []
    text_sample = ""

    max_bytes = MAX_GUIDELINE_PDF_BYTES

    for url in urls:
        entry: dict[str, Any] = {"url": url, "status": "FAILED", "bytes": 0, "text_length": 0}
        try:
            status_code, body_bytes, _, final_url = safe_http_get(
                url,
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
                max_bytes=max_bytes,
                max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
            )
            entry["bytes"] = len(body_bytes)
            if final_url and final_url != url:
                entry["final_url"] = final_url
            if status_code != 200:
                entry["error"] = f"HTTP {status_code}"
                source_logs.append(entry)
                continue
            if not body_bytes.startswith(b"%PDF-"):
                entry["error"] = "Response is not a valid PDF (missing %PDF- header)."
                source_logs.append(entry)
                continue

            text = extract_text_from_pdf_bytes(body_bytes)
            entry["text_length"] = len(text)
            if not text:
                entry["status"] = "EMPTY_TEXT"
                entry["error"] = "PDF parsed but contained no extractable text (possibly scanned image)."
                source_logs.append(entry)
                continue

            entry["status"] = "OK"
            if not text_sample:
                text_sample = " ".join(text.split())[:600]
            combined_doc_texts.append(text)
            per_doc_candidates.append(parse_candidate_fields_from_text(text, include_evidence=True))
            source_logs.append(entry)
        except (UnsafeURLError, ResponseTooLargeError) as exc:
            entry["error"] = f"Blocked or oversized PDF: {exc}"
            source_logs.append(entry)
        except requests.RequestException as exc:
            entry["error"] = f"Network error: {exc}"
            source_logs.append(entry)
        except Exception as exc:
            logger.warning("Unexpected PDF enrichment failure for %s (%s): %s", scholarship.id, url, exc)
            entry["error"] = f"Parse error: {exc}"
            source_logs.append(entry)

    merged, snippets = _merge_extracted_candidates(per_doc_candidates)
    fields_populated: list[str] = []

    if per_doc_candidates:
        if scholarship.minimum_cgpa is None and merged.get("minimum_cgpa") is not None:
            scholarship.minimum_cgpa = merged["minimum_cgpa"]
            fields_populated.append("minimum_cgpa")
        if scholarship.maximum_family_income is None and merged.get("maximum_family_income") is not None:
            scholarship.maximum_family_income = merged["maximum_family_income"]
            fields_populated.append("maximum_family_income")
        if not scholarship.eligible_courses and merged.get("eligible_courses"):
            scholarship.eligible_courses = merged["eligible_courses"]
            fields_populated.append("eligible_courses")
        if not scholarship.eligible_academic_years and merged.get("eligible_academic_years"):
            scholarship.eligible_academic_years = merged["eligible_academic_years"]
            fields_populated.append("eligible_academic_years")
        if not scholarship.eligible_categories and merged.get("eligible_categories"):
            scholarship.eligible_categories = merged["eligible_categories"]
            fields_populated.append("eligible_categories")
        if not scholarship.required_documents and merged.get("required_documents"):
            scholarship.required_documents = merged["required_documents"]
            fields_populated.append("required_documents")
        if scholarship.application_start_date is None and merged.get("application_start_date"):
            parsed_start = _parse_iso_date(merged["application_start_date"])
            if parsed_start:
                scholarship.application_start_date = parsed_start
                fields_populated.append("application_start_date")
        if scholarship.application_deadline is None and merged.get("application_deadline"):
            parsed_dl = _parse_iso_date(merged["application_deadline"])
            if parsed_dl:
                scholarship.application_deadline = parsed_dl
                fields_populated.append("application_deadline")

    # Optional Gemini-assisted structured extraction (unverified candidates only; never replaces regex extractor).
    ai_extraction: Optional[dict[str, Any]] = None
    if combined_doc_texts and settings.gemini_configured:
        try:
            ai_extraction = extract_structured_scholarship_from_text(
                "\n\n---\n\n".join(combined_doc_texts),
                hint_name=scholarship.scholarship_name,
                source_url=scholarship.official_source_url,
            )
            ai_fields = ai_extraction.get("fields") or {}
            # Fill only STILL-missing fields as unverified candidates; NEVER overwrite existing or regex-extracted values.
            if scholarship.minimum_cgpa is None and ai_fields.get("minimum_cgpa") is not None:
                scholarship.minimum_cgpa = ai_fields["minimum_cgpa"]
                fields_populated.append("minimum_cgpa")
            if scholarship.maximum_family_income is None and ai_fields.get("income_limit_inr") is not None:
                scholarship.maximum_family_income = ai_fields["income_limit_inr"]
                fields_populated.append("maximum_family_income")
            if not scholarship.eligible_courses and ai_fields.get("eligible_courses"):
                scholarship.eligible_courses = ai_fields["eligible_courses"]
                fields_populated.append("eligible_courses")
            if not scholarship.eligible_categories and ai_fields.get("eligible_categories"):
                scholarship.eligible_categories = ai_fields["eligible_categories"]
                fields_populated.append("eligible_categories")
            if not scholarship.eligible_states and ai_fields.get("eligible_states"):
                scholarship.eligible_states = ai_fields["eligible_states"]
                fields_populated.append("eligible_states")
            if not scholarship.required_documents and ai_fields.get("required_documents"):
                scholarship.required_documents = ai_fields["required_documents"]
                fields_populated.append("required_documents")
            if scholarship.application_deadline is None and ai_fields.get("application_deadline"):
                parsed_ai_dl = _parse_iso_date(ai_fields["application_deadline"])
                if parsed_ai_dl:
                    scholarship.application_deadline = parsed_ai_dl
                    fields_populated.append("application_deadline")
        except (GeminiNotConfiguredError, GeminiServiceError) as exc:
            logger.info("Skipping Gemini PDF enrichment for %s: %s", scholarship.id, exc)
            ai_extraction = {"error": str(exc), "verified": False}

    criteria_found = sum(
        1
        for k in (
            "minimum_cgpa",
            "minimum_percentage",
            "maximum_family_income",
            "eligible_courses",
            "eligible_academic_years",
            "eligible_categories",
            "required_documents",
        )
        if merged.get(k)
    )
    if criteria_found >= 3:
        confidence = "HIGH"
    elif criteria_found >= 1:
        confidence = "PARTIAL"
    else:
        confidence = "NONE"

    meta["pdf_evidence"] = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "sources": source_logs,
        "extracted_fields": merged,
        "evidence_snippets": snippets,
        "fields_populated": fields_populated,
        "confidence": confidence,
        "excerpt": text_sample or None,
    }
    if ai_extraction is not None:
        meta["ai_extracted_candidates"] = ai_extraction
    scholarship.other_eligibility_conditions = meta

    # Rebuild content hash cleanly from current column state
    scholarship.content_hash = compute_content_hash(
        {
            "scholarship_name": scholarship.scholarship_name,
            "provider": scholarship.provider,
            "description": scholarship.description,
            "application_start_date": scholarship.application_start_date,
            "application_deadline": scholarship.application_deadline,
            "minimum_cgpa": scholarship.minimum_cgpa,
            "maximum_family_income": scholarship.maximum_family_income,
            "eligible_courses": scholarship.eligible_courses,
            "eligible_academic_years": scholarship.eligible_academic_years,
            "eligible_states": scholarship.eligible_states,
            "eligible_categories": scholarship.eligible_categories,
            "other_eligibility_conditions": scholarship.other_eligibility_conditions,
            "required_documents": scholarship.required_documents,
            "official_application_url": scholarship.official_application_url,
        }
    )

    is_verified = scholarship.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE")
    sync_rules_from_scholarship(db, scholarship, verified=is_verified)
    db.flush()

    ok_count = sum(1 for s in source_logs if s["status"] == "OK")
    overall = "ENRICHED" if ok_count > 0 else "FETCH_FAILED"
    return {
        "scholarship_id": scholarship.id,
        "scholarship_name": scholarship.scholarship_name,
        "status": overall,
        "pdf_count": len(source_logs),
        "pdfs_parsed": ok_count,
        "fields_populated": fields_populated,
        "confidence": confidence,
        "extracted_fields": merged,
        "evidence_snippets": snippets,
        "sources": source_logs,
    }


def enrich_pending_scholarships(
    db: Session,
    *,
    limit: int = 50,
    only_unenriched: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """Batch-enrich PENDING_REVIEW scholarships from their linked official PDFs with error isolation."""
    rows = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status == "PENDING_REVIEW",
        )
        .order_by(Scholarship.updated_at.desc())
        .all()
    )

    results: list[dict[str, Any]] = []
    processed = 0
    for sch in rows:
        if processed >= limit:
            break
        meta = sch.other_eligibility_conditions or {}
        if only_unenriched and not force and isinstance(meta.get("pdf_evidence"), dict) and meta["pdf_evidence"].get("fetched_at"):
            continue
        if not collect_official_pdf_urls(sch):
            continue
        res = enrich_scholarship_from_official_pdfs(db, sch, force=force)
        db.commit()
        results.append(res)
        processed += 1

    enriched = sum(1 for r in results if r["status"] == "ENRICHED")
    failed = sum(1 for r in results if r["status"] == "FETCH_FAILED")
    return {
        "processed": len(results),
        "enriched": enriched,
        "failed": failed,
        "results": results,
    }
