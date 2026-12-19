import hashlib
import logging
import re
from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote, urljoin, urlparse, urlunparse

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

ALL_SCHOLARSHIPS_URL = "https://scholarships.gov.in/All-Scholarships"

_GENERIC_NAV_TITLES = {
    "apply for scholarship",
    "scholarship eligibility",
    "schemes on nsp",
    "track your payment",
    "apply for one time registration (otr)",
    "national scholarship portal",
    "list of applicants processed for scholarships",
    "nodal officers (scheme-wise)",
    "post matric scholarship services",
    "pre matric scholarship services",
    "overseas scholarship services",
    "how to apply",
    "frequently asked questions",
    "student registration",
    "renewal application",
    "track status",
    "helpdesk",
    "announcements",
    "scholarships offered",
}


def _is_generic_nsp_title(title: str) -> bool:
    low = " ".join((title or "").lower().split())
    if not low or len(low) < 10:
        return True
    if low in _GENERIC_NAV_TITLES:
        return True
    if low.endswith("services") or low.endswith("login") or low.endswith("portal"):
        return True
    return False


def _extract_categories_from_title(title: str) -> Optional[list[str]]:
    """Extract only categories explicitly named in the scheme title; never invent criteria."""
    cats: list[str] = []
    if re.search(r"\bSC\b", title):
        cats.append("SC")
    if re.search(r"\bST\b", title):
        cats.append("ST")
    if re.search(r"\bOBC\b", title):
        cats.append("OBC")
    if re.search(r"\bBC\b", title):
        cats.append("BC")
    if re.search(r"\bEBC\b", title):
        cats.append("EBC")
    if re.search(r"\bEWS\b", title):
        cats.append("EWS")
    if re.search(r"\bminorit(?:y|ies)\b", title, re.I):
        cats.append("Minority")
    if re.search(r"\b(?:pwd|divyangjan|disabilit(?:y|ies))\b", title, re.I):
        cats.append("PwD")
    return cats or None

_DATE_START_RE = re.compile(r"scheme\s+open\s+from[^:]*:\s*(\d{2}-\d{2}-\d{4})", re.I)
_DATE_CLOSE_RE = re.compile(
    r"student\s+application\s+(open\s+till|closed\s+on)[^:]*:\s*(\d{2}-\d{2}-\d{4})",
    re.I,
)


def _normalize_nsp_url(raw_href: str, base_url: str) -> Optional[str]:
    """Resolve relative links, percent-encode spaces in path, strip default ports, and validate."""
    if not raw_href:
        return None
    href = raw_href.strip()
    if href.startswith("#"):
        return None
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href):
        href = urljoin(base_url, href)
    try:
        validated = validate_public_http_url(href)
    except UnsafeURLError:
        return None
    parsed = urlparse(validated)
    safe_path = quote(parsed.path, safe="/:@!$&'()*+,;=-._~%")
    netloc = parsed.netloc
    if parsed.scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    elif parsed.scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    rebuilt = urlunparse((parsed.scheme, netloc, safe_path, parsed.params, parsed.query, parsed.fragment))
    try:
        return validate_public_http_url(rebuilt)
    except UnsafeURLError:
        return None


def _parse_dd_mm_yyyy(raw: str) -> Optional[str]:
    try:
        return datetime.strptime(raw.strip(), "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


class NSPAdapter(ScholarshipSource):
    """
    National Scholarship Portal (scholarships.gov.in) public scheme monitor.

    IMPORTANT:
    - NSP does NOT offer a public scholarship-discovery REST API.
    - NSP's copyright policy restricts reproducing full copyrighted content.
    - This adapter respects robots.txt, never bypasses CAPTCHAs/auth, extracts only
      officially published scheme titles, ministry names, published application dates,
      and official guideline/FAQ links from the public All-Scholarships catalog, and
      always queues records as PENDING_REVIEW for administrator verification.
    """

    retrieval_method = "PERMITTED_WEB_MONITOR"
    default_verification_status = "PENDING_REVIEW"

    def fetch_scholarships(self) -> AdapterFetchResult:
        target_url = self.official_url
        parsed_url = urlparse(target_url)
        # Upgrade bare NSP homepage to the official All-Scholarships catalog automatically.
        if (
            (parsed_url.hostname or "").lower() == "scholarships.gov.in"
            and "all-scholarships" not in (parsed_url.path or "").lower()
        ):
            target_url = ALL_SCHOLARSHIPS_URL

        allowed, robots_status = check_robots_txt(target_url)
        if not allowed:
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="BLOCKED_ROBOTS",
                error=f"Automated fetch skipped due to robots.txt policy: {robots_status}. Use Admin PDF/Manual Import.",
            )

        settings = get_settings()
        try:
            status_code, body_bytes, _, final_url = safe_http_get(
                target_url,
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
                    error=f"HTTP {status_code} from NSP public page ({target_url}).",
                )
            return AdapterFetchResult(
                ok=True,
                raw_items=[{"url": final_url or target_url, "html": body_bytes.decode("utf-8", errors="replace")}],
                robots_txt_status=robots_status,
                status="SUCCESS",
            )
        except (UnsafeURLError, ResponseTooLargeError) as exc:
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="FAILED",
                error=f"Blocked unsafe NSP fetch: {exc}",
            )
        except requests.RequestException as exc:
            logger.warning("NSP public check failed: %s", exc)
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="FAILED",
                error=f"Network error accessing NSP: {exc}",
            )

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        if not raw_items:
            return []
        first = raw_items[0]
        if isinstance(first, dict):
            base_url = first.get("url") or self.official_url
            html = first.get("html") or ""
        else:
            base_url = self.official_url
            html = str(first)
        if not html:
            return []
        soup = BeautifulSoup(html, "html.parser")

        # 1. Primary structured parser: NSP All-Scholarships ministry accordions.
        # Note: NSP duplicates id="accordionExample" in HTML, so select by class instead.
        structured: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for acc_item in soup.select("div.form-accodion div.accordion-item"):
            btn = acc_item.find("button", class_="accordion-button")
            ministry = " ".join(" ".join(btn.stripped_strings).split()) if btn else "National Scholarship Portal (Government of India)"
            for row in acc_item.select("div.accordion-body div.row.border-bottom"):
                h6 = row.find("h6")
                if not h6:
                    continue
                title = " ".join(" ".join(h6.stripped_strings).split())
                if len(title) < 8 or len(title) > 290 or _is_generic_nsp_title(title):
                    continue

                spec_url: Optional[str] = None
                faq_url: Optional[str] = None
                for a in row.find_all("a", href=True):
                    label = " ".join(a.stripped_strings).lower()
                    safe_href = _normalize_nsp_url(a["href"], base_url)
                    if not safe_href:
                        continue
                    if "specification" in label and not spec_url:
                        spec_url = safe_href
                    elif "faq" in label and not faq_url:
                        faq_url = safe_href

                span_text = " | ".join(" ".join(sp.stripped_strings) for sp in row.find_all("span"))
                start_date: Optional[str] = None
                deadline: Optional[str] = None
                window_status: Optional[str] = None

                m_start = _DATE_START_RE.search(span_text)
                if m_start:
                    start_date = _parse_dd_mm_yyyy(m_start.group(1))
                m_close = _DATE_CLOSE_RE.search(span_text)
                if m_close:
                    window_status = "CLOSED" if "closed" in m_close.group(1).lower() else "OPEN"
                    deadline = _parse_dd_mm_yyyy(m_close.group(2))

                low_title = title.lower()
                scholarship_type: Optional[str] = None
                if "merit based" in low_title or "merit" in low_title:
                    scholarship_type = "Merit"
                elif "welfare based" in low_title:
                    scholarship_type = "Welfare"
                elif "fellowship" in low_title:
                    scholarship_type = "Fellowship"
                elif "overseas" in low_title:
                    scholarship_type = "Overseas"

                primary_url = spec_url or faq_url or base_url
                dedup_key = f"{low_title}|{primary_url}"
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                structured.append(
                    {
                        "title": title,
                        "url": primary_url,
                        "source_url": base_url,
                        "provider": ministry,
                        "scholarship_type": scholarship_type,
                        "eligible_categories": _extract_categories_from_title(title),
                        "application_start_date": start_date,
                        "application_deadline": deadline,
                        "window_status": window_status,
                        "specifications_url": spec_url,
                        "faq_url": faq_url,
                    }
                )

        if structured:
            return structured[:100]

        # 2. Fallback link parser for simpler HTML pages/fixtures, filtering generic nav links.
        candidates: list[dict[str, Any]] = []
        seen_titles: set[str] = set()
        for link in soup.find_all("a", href=True):
            text = " ".join(link.get_text(" ", strip=True).split())
            if len(text) < 12 or len(text) > 220:
                continue
            low = text.lower()
            if _is_generic_nsp_title(text):
                continue
            if not any(k in low for k in ("scholarship", "scheme", "guideline", "fellowship")):
                continue
            if text in seen_titles:
                continue
            safe_href = _normalize_nsp_url(link["href"], base_url)
            if not safe_href:
                continue
            seen_titles.add(text)
            candidates.append(
                {
                    "title": text,
                    "url": safe_href,
                    "source_url": base_url,
                    "eligible_categories": _extract_categories_from_title(text),
                }
            )
        return candidates[:50]

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in extracted:
            title = item["title"]
            url = item["url"]
            # Hash both title and URL so schemes sharing one guideline PDF never collide.
            ident = "nsp-" + hashlib.sha256(f"{title}|{url}".encode("utf-8")).hexdigest()[:16]

            provider = item.get("provider") or "National Scholarship Portal (Government of India)"
            window_status = item.get("window_status")
            desc_parts = [f"Official scheme listing detected on National Scholarship Portal ({provider})."]
            if window_status == "OPEN" and item.get("application_deadline"):
                desc_parts.append(f"Published student application window open till {item['application_deadline']}.")
            elif window_status == "CLOSED" and item.get("application_deadline"):
                desc_parts.append(f"Published student application window closed on {item['application_deadline']}.")
            desc_parts.append("Administrator verification required before publishing structured eligibility rules.")

            ref_meta: dict[str, Any] = {}
            if item.get("specifications_url"):
                ref_meta["official_guidelines_pdf"] = item["specifications_url"]
            if item.get("faq_url"):
                ref_meta["official_faq_pdf"] = item["faq_url"]
            if window_status:
                ref_meta["nsp_window_status"] = window_status

            normalized.append(
                {
                    "source_identifier": ident,
                    "scholarship_name": title,
                    "provider": provider,
                    "description": " ".join(desc_parts),
                    "scholarship_type": item.get("scholarship_type"),
                    "eligible_courses": None,
                    "eligible_academic_years": None,
                    "minimum_cgpa": None,
                    "maximum_family_income": None,
                    "eligible_states": None,
                    "eligible_categories": item.get("eligible_categories"),
                    "other_eligibility_conditions": ref_meta or None,
                    "application_start_date": item.get("application_start_date"),
                    "application_deadline": item.get("application_deadline"),
                    "required_documents": None,
                    "official_source_url": item.get("source_url") or self.official_url,
                    "official_application_url": url,
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return normalized

    def validate_data(self, normalized: list[dict[str, Any]]) -> list[dict[str, Any]]:
        filtered = [item for item in normalized if not _is_generic_nsp_title(item.get("scholarship_name", ""))]
        return super().validate_data(filtered)
