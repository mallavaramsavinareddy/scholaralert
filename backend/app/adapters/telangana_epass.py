import hashlib
import logging
from typing import Any

import requests
from bs4 import BeautifulSoup

from app.adapters.base import AdapterFetchResult, ScholarshipSource
from app.core.config import get_settings
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_http_get,
    validate_public_http_url,
)
from app.services.robots import check_robots_txt

logger = logging.getLogger(__name__)


class TelanganaEPASSAdapter(ScholarshipSource):
    """
    Telangana ePASS (telanganaepass.cgg.gov.in) public announcement monitor.
    Does not assume a government-to-government API exists.
    Checks robots.txt and flags extracted public notices as PENDING_REVIEW.
    """

    retrieval_method = "PERMITTED_WEB_MONITOR"
    default_verification_status = "PENDING_REVIEW"

    def fetch_scholarships(self) -> AdapterFetchResult:
        allowed, robots_status = check_robots_txt(self.official_url)
        if not allowed:
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="BLOCKED_ROBOTS",
                error=f"Automated fetch skipped due to robots.txt policy: {robots_status}. Use Admin PDF/Manual Import.",
            )

        settings = get_settings()
        try:
            status_code, body_bytes, _, _ = safe_http_get(
                self.official_url,
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
                max_bytes=settings.SAFE_FETCH_MAX_BYTES,
                max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
            )
            if status_code != 200:
                return AdapterFetchResult(
                    ok=False,
                    robots_txt_status=robots_status,
                    status="FAILED",
                    error=f"HTTP {status_code} from Telangana ePASS.",
                )
            return AdapterFetchResult(
                ok=True,
                raw_items=[body_bytes.decode("utf-8", errors="replace")],
                robots_txt_status=robots_status,
                status="SUCCESS",
            )
        except (UnsafeURLError, ResponseTooLargeError) as exc:
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="FAILED",
                error=f"Blocked unsafe Telangana ePASS fetch: {exc}",
            )
        except requests.RequestException as exc:
            logger.warning("Telangana ePASS check failed: %s", exc)
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="FAILED",
                error=f"Network error accessing Telangana ePASS: {exc}",
            )

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        if not raw_items:
            return []
        soup = BeautifulSoup(raw_items[0], "html.parser")
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for link in soup.find_all("a", href=True):
            text = " ".join(link.get_text(" ", strip=True).split())
            href = link["href"].strip()
            if len(text) < 10 or len(text) > 220:
                continue
            low = text.lower()
            if not any(k in low for k in ("scholarship", "post matric", "pre matric", "overseas", "epass", "last date")):
                continue
            if text in seen:
                continue
            seen.add(text)
            if href.startswith("/"):
                href = f"https://telanganaepass.cgg.gov.in{href}"
            try:
                href = validate_public_http_url(href)
            except UnsafeURLError:
                continue
            candidates.append({"title": text, "url": href})
        return candidates[:25]

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in extracted:
            ident = "tgepass-" + hashlib.sha256((item["title"] + item["url"]).encode("utf-8")).hexdigest()[:16]
            normalized.append(
                {
                    "source_identifier": ident,
                    "scholarship_name": item["title"],
                    "provider": "Government of Telangana — ePASS",
                    "description": "Public notification detected on Telangana ePASS. Admin verification required before publishing eligibility rules.",
                    "scholarship_type": None,
                    "eligible_courses": None,
                    "eligible_academic_years": None,
                    "minimum_cgpa": None,
                    "maximum_family_income": None,
                    "eligible_states": ["Telangana"],
                    "eligible_categories": None,
                    "other_eligibility_conditions": None,
                    "application_start_date": None,
                    "application_deadline": None,
                    "required_documents": None,
                    "official_source_url": self.official_url,
                    "official_application_url": item["url"],
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return normalized
