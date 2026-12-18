import hashlib
from typing import Any

import feedparser
import requests

from app.adapters.base import AdapterFetchResult, ScholarshipSource
from app.core.config import get_settings
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    safe_http_get,
    validate_public_http_url,
)


class RSSAdapter(ScholarshipSource):
    """Standard RSS/Atom feed adapter for official university or foundation scholarship feeds."""

    retrieval_method = "RSS_FEED"
    default_verification_status = "PENDING_REVIEW"

    def fetch_scholarships(self) -> AdapterFetchResult:
        feed_url = self.config.get("feed_url") or self.official_url
        if not feed_url:
            return AdapterFetchResult(ok=False, status="SKIPPED", error="No RSS feed URL configured.")
        settings = get_settings()
        try:
            status_code, body_bytes, _, _ = safe_http_get(
                feed_url,
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=settings.HTTP_TIMEOUT_SECONDS,
                max_bytes=settings.SAFE_FETCH_MAX_BYTES,
                max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
            )
            if status_code != 200:
                return AdapterFetchResult(ok=False, status="FAILED", error=f"RSS feed returned HTTP {status_code}.")
            parsed = feedparser.parse(body_bytes)
            if parsed.bozo and not parsed.entries:
                return AdapterFetchResult(ok=False, status="FAILED", error=str(parsed.bozo_exception))
            return AdapterFetchResult(ok=True, raw_items=list(parsed.entries), status="SUCCESS")
        except (UnsafeURLError, ResponseTooLargeError) as exc:
            return AdapterFetchResult(ok=False, status="FAILED", error=f"Blocked unsafe RSS fetch: {exc}")
        except requests.RequestException as exc:
            return AdapterFetchResult(ok=False, status="FAILED", error=f"Network error fetching RSS feed: {exc}")
        except Exception as exc:
            return AdapterFetchResult(ok=False, status="FAILED", error=str(exc))

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for entry in raw_items:
            raw_link = (entry.get("link") or self.official_url).strip()
            try:
                safe_link = validate_public_http_url(raw_link)
            except UnsafeURLError:
                # Never store dangerous link schemes (javascript:, data:, file:, etc.)
                continue
            items.append(
                {
                    "id": entry.get("id") or safe_link or entry.get("title"),
                    "title": entry.get("title", "").strip(),
                    "summary": entry.get("summary", "").strip(),
                    "link": safe_link,
                }
            )
        return items

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        try:
            safe_source_url = validate_public_http_url(self.official_url)
        except UnsafeURLError:
            return []

        for item in extracted:
            if not item["title"]:
                continue
            ident = "rss-" + hashlib.sha256(str(item["id"]).encode("utf-8")).hexdigest()[:16]
            normalized.append(
                {
                    "source_identifier": ident,
                    "scholarship_name": item["title"],
                    "provider": self.source_name,
                    "description": item["summary"] or None,
                    "scholarship_type": None,
                    "eligible_courses": None,
                    "eligible_academic_years": None,
                    "minimum_cgpa": None,
                    "maximum_family_income": None,
                    "eligible_states": None,
                    "eligible_categories": None,
                    "other_eligibility_conditions": None,
                    "application_start_date": None,
                    "application_deadline": None,
                    "required_documents": None,
                    "official_source_url": safe_source_url,
                    "official_application_url": item["link"],
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return normalized
