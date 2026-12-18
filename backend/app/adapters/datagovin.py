import hashlib
import json
import logging
import re
from typing import Any

from app.adapters.base import AdapterFetchResult, ScholarshipSource
from app.core.config import get_settings
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_http_get,
    validate_public_http_url,
)

logger = logging.getLogger(__name__)
_RESOURCE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,128}$")


class DataGovInAPIAdapter(ScholarshipSource):
    """
    Official Open Government Data Platform India (data.gov.in) REST API adapter.
    Requires DATA_GOV_IN_API_KEY and a valid resource_id in source config or env.
    Never fabricates data when credentials are absent.
    """

    retrieval_method = "OFFICIAL_API"
    default_verification_status = "PENDING_REVIEW"

    def fetch_scholarships(self) -> AdapterFetchResult:
        settings = get_settings()
        api_key = self.config.get("api_key") or settings.DATA_GOV_IN_API_KEY
        resource_id = self.config.get("resource_id") or settings.DATA_GOV_IN_SCHOLARSHIP_RESOURCE_ID
        if not api_key or not resource_id:
            return AdapterFetchResult(
                ok=False,
                status="SKIPPED",
                error="DATA_GOV_IN_API_KEY or resource_id not configured. Register at https://data.gov.in to obtain a key.",
            )

        if not _RESOURCE_ID_RE.match(str(resource_id)):
            return AdapterFetchResult(
                ok=False,
                status="FAILED",
                error="Invalid data.gov.in resource_id format.",
            )

        url = f"https://api.data.gov.in/resource/{resource_id}"
        try:
            status_code, body_bytes, _, _ = safe_http_get(
                url,
                params={"api-key": api_key, "format": "json", "limit": 50},
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
                max_bytes=settings.SAFE_FETCH_MAX_BYTES,
                max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
            )
            if status_code != 200:
                return AdapterFetchResult(
                    ok=False,
                    status="FAILED",
                    error=f"data.gov.in HTTP {status_code}: {body_bytes[:200].decode('utf-8', errors='replace')}",
                )
            data = json.loads(body_bytes.decode("utf-8"))
            records = data.get("records") or []
            return AdapterFetchResult(ok=True, raw_items=records, status="SUCCESS")
        except (UnsafeURLError, ResponseTooLargeError) as exc:
            return AdapterFetchResult(ok=False, status="FAILED", error=f"Blocked unsafe data.gov.in fetch: {exc}")
        except Exception as exc:
            logger.warning("data.gov.in API error: %s", exc)
            return AdapterFetchResult(ok=False, status="FAILED", error=str(exc))

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        return [r for r in raw_items if isinstance(r, dict)]

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for row in extracted:
            name = (
                row.get("scheme_name")
                or row.get("scholarship_name")
                or row.get("title")
                or row.get("name")
            )
            if not name:
                continue
            ident = "dgov-" + hashlib.sha256(str(name).encode("utf-8")).hexdigest()[:16]
            app_url = self.official_url
            raw_url = row.get("url")
            if raw_url:
                try:
                    app_url = validate_public_http_url(str(raw_url))
                except UnsafeURLError:
                    app_url = self.official_url

            normalized.append(
                {
                    "source_identifier": ident,
                    "scholarship_name": str(name).strip(),
                    "provider": row.get("ministry") or row.get("department") or "Government of India (data.gov.in)",
                    "description": row.get("description") or "Dataset record retrieved from official data.gov.in API.",
                    "scholarship_type": None,
                    "eligible_courses": None,
                    "eligible_academic_years": None,
                    "minimum_cgpa": None,
                    "maximum_family_income": None,
                    "eligible_states": [row["state"]] if row.get("state") else None,
                    "eligible_categories": None,
                    "other_eligibility_conditions": None,
                    "application_start_date": None,
                    "application_deadline": None,
                    "required_documents": None,
                    "official_source_url": self.official_url,
                    "official_application_url": app_url,
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return normalized
