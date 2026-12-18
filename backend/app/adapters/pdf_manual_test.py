from typing import Any

from app.adapters.base import AdapterFetchResult, ScholarshipSource
from app.services.pdf_extractor import extract_text_from_pdf_bytes, parse_candidate_fields_from_text


class PDFAnnouncementAdapter(ScholarshipSource):
    """Adapter for extracting candidate scholarship data from uploaded official PDF circulars."""

    retrieval_method = "PDF_ANNOUNCEMENT"
    default_verification_status = "PENDING_REVIEW"

    def fetch_scholarships(self) -> AdapterFetchResult:
        # PDFs are provided via admin upload (not blind remote crawling)
        return AdapterFetchResult(
            ok=True,
            raw_items=[],
            status="SKIPPED",
            error="PDF Announcement source accepts uploaded official circulars via Admin Dashboard.",
        )

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for item in raw_items:
            pdf_bytes = item.get("bytes", b"")
            text = extract_text_from_pdf_bytes(pdf_bytes)
            fields = parse_candidate_fields_from_text(text)
            fields["filename"] = item.get("filename", "circular.pdf")
            fields["raw_text_preview"] = text[:1500]
            fields["official_source_url"] = item.get("official_source_url", self.official_url)
            fields["scholarship_name"] = item.get("scholarship_name") or fields["filename"]
            results.append(fields)
        return results

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for f in extracted:
            out.append(
                {
                    "source_identifier": f"pdf-{f['filename']}",
                    "scholarship_name": f["scholarship_name"],
                    "provider": self.source_name,
                    "description": f.get("raw_text_preview") or None,
                    "scholarship_type": None,
                    "eligible_courses": f.get("eligible_courses") or None,
                    "eligible_academic_years": None,
                    "minimum_cgpa": f.get("minimum_cgpa"),
                    "maximum_family_income": f.get("maximum_family_income"),
                    "eligible_states": None,
                    "eligible_categories": f.get("eligible_categories") or None,
                    "other_eligibility_conditions": None,
                    "application_start_date": None,
                    "application_deadline": f.get("application_deadline"),
                    "required_documents": f.get("required_documents") or None,
                    "official_source_url": f["official_source_url"],
                    "official_application_url": f["official_source_url"],
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return out


class ManualImportAdapter(ScholarshipSource):
    """Administrator-assisted manual import adapter. Always labeled MANUAL_IMPORT."""

    retrieval_method = "MANUAL_IMPORT"
    default_verification_status = "VERIFIED_IMPORT"

    def fetch_scholarships(self) -> AdapterFetchResult:
        return AdapterFetchResult(
            ok=True,
            raw_items=[],
            status="SKIPPED",
            error="Manual Import source is managed by administrators via Admin Dashboard.",
        )

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        return list(raw_items)

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return list(extracted)


class TestFixtureAdapter(ScholarshipSource):
    """
    Isolated test fixture adapter for automated end-to-end verification and change-detection demos.
    ALL records produced by this adapter are explicitly tagged TEST_FIXTURE and are NEVER
    presented as live government data.
    """

    retrieval_method = "TEST_FIXTURE"
    default_verification_status = "TEST_FIXTURE"

    def fetch_scholarships(self) -> AdapterFetchResult:
        items = self.config.get("fixtures", [])
        return AdapterFetchResult(ok=True, raw_items=items, status="SUCCESS")

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        return [x for x in raw_items if isinstance(x, dict)]

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in extracted:
            rec = dict(item)
            rec["retrieval_method"] = "TEST_FIXTURE"
            rec["verification_status"] = "TEST_FIXTURE"
            normalized.append(rec)
        return normalized
