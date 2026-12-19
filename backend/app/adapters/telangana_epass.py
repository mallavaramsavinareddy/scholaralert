import hashlib
import logging
import re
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
from app.services.pdf_extractor import parse_candidate_fields_from_text
from app.services.robots import check_robots_txt

logger = logging.getLogger(__name__)

OVERSEAS_SCHEMES_URL = "https://telanganaepass.cgg.gov.in/OverseasLinks.do"

_GENERIC_EPASS_TITLES = {
    "scholarship trans id details",
    "post matric scholarship services",
    "pre matric scholarship services",
    "overseas scholarship services",
    "apply for scholarship",
    "scholarship eligibility",
    "national scholarship portal",
    "kalyana lakshmi shaadi mubarak",
    "marriage incentive awards",
    "scholarships offered",
}


def _is_generic_epass_title(title: str) -> bool:
    low = " ".join((title or "").lower().split())
    if not low or len(low) < 10:
        return True
    return low in _GENERIC_EPASS_TITLES or low.endswith("services")

_EXCLUDED_EPASS_HOSTS = {"treasury.telangana.gov.in", "scholarships.gov.in"}
_INCOME_LAKH_RE = re.compile(
    r"income\s+criteria\s*:?[^.]{0,100}?(?:less\s+than|up\s*to|below|not\s+exceed)\s*(\d+(?:\.\d+)?)\s*lakh",
    re.I,
)


def _normalize_epass_url(raw_href: str, base_url: str) -> Optional[str]:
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


def _extract_categories_from_title(title: str) -> Optional[list[str]]:
    cats: list[str] = []
    if re.search(r"\bSC\b", title):
        cats.append("SC")
    if re.search(r"\bST\b", title):
        cats.append("ST")
    if re.search(r"\bBC\b", title):
        cats.append("BC")
    if re.search(r"\bEBC\b", title):
        cats.append("EBC")
    if re.search(r"\bminorit(?:y|ies)\b", title, re.I):
        cats.append("Minority")
    return cats or None


class TelanganaEPASSAdapter(ScholarshipSource):
    """
    Telangana ePASS (telanganaepass.cgg.gov.in) public scheme monitor.

    IMPORTANT:
    - Telangana ePASS does not provide a public developer API.
    - Legacy Post-Matric / Pre-Matric link pages currently return 404 on the public host,
      and tgepass.cgg.gov.in blocks automated traffic (we never bypass WAF/blocks).
    - This adapter respects robots.txt and reads the publicly accessible OverseasLinks.do
      page (HTTP 200) to extract individual overseas scholarship schemes, flagging all
      records as PENDING_REVIEW for administrator verification.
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
        raw_pages: list[dict[str, str]] = []
        target_urls = [self.official_url]
        if (
            urlparse(self.official_url).hostname == "telanganaepass.cgg.gov.in"
            and "overseaslinks.do" not in self.official_url.lower()
        ):
            target_urls.append(OVERSEAS_SCHEMES_URL)

        last_error: Optional[str] = None
        for target_url in target_urls:
            if target_url != self.official_url:
                sub_allowed, sub_robots = check_robots_txt(target_url)
                if not sub_allowed:
                    logger.info("Skipping %s due to robots.txt: %s", target_url, sub_robots)
                    continue
            try:
                status_code, body_bytes, _, final_url = safe_http_get(
                    target_url,
                    headers={"User-Agent": settings.HTTP_USER_AGENT},
                    timeout=settings.HTTP_TIMEOUT_SECONDS,
                    max_bytes=settings.SAFE_FETCH_MAX_BYTES,
                    max_redirects=settings.SAFE_FETCH_MAX_REDIRECTS,
                )
                if status_code != 200:
                    last_error = f"HTTP {status_code} from {target_url}."
                    continue
                if "errorpagedisplay.do" in (final_url or "").lower():
                    last_error = f"Redirected to error page for {target_url}."
                    continue
                raw_pages.append(
                    {
                        "url": target_url,
                        "html": body_bytes.decode("utf-8", errors="replace"),
                    }
                )
            except (UnsafeURLError, ResponseTooLargeError) as exc:
                last_error = f"Blocked unsafe Telangana ePASS fetch ({target_url}): {exc}"
            except requests.RequestException as exc:
                logger.warning("Telangana ePASS check failed for %s: %s", target_url, exc)
                last_error = f"Network error accessing Telangana ePASS: {exc}"

        if not raw_pages:
            return AdapterFetchResult(
                ok=False,
                robots_txt_status=robots_status,
                status="FAILED",
                error=last_error or "Could not fetch any Telangana ePASS public pages.",
            )

        return AdapterFetchResult(
            ok=True,
            raw_items=raw_pages,
            robots_txt_status=robots_status,
            status="SUCCESS",
        )

    def _extract_overseas_sections(self, html: str, page_url: str) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for h3 in soup.find_all("h3"):
            raw_title = " ".join(" ".join(h3.stripped_strings).split())
            title = re.sub(r"\s+,", ",", raw_title).strip()
            low_title = title.lower()
            if not any(k in low_title for k in ("overseas", "vidya nidhi")):
                continue
            if len(title) < 12 or title in seen:
                continue

            tr = h3.find_parent("tr")
            if not tr:
                continue

            section_texts: list[str] = []
            reg_url: Optional[str] = None
            guideline_urls: list[str] = []

            cur = tr.find_next_sibling("tr")
            steps = 0
            while cur and steps < 60:
                if cur.find("h3"):
                    break
                row_text = " ".join(cur.stripped_strings)
                if row_text:
                    section_texts.append(row_text)
                for a in cur.find_all("a", href=True):
                    label = " ".join(a.stripped_strings).lower()
                    safe_href = _normalize_epass_url(a["href"], page_url)
                    if not safe_href:
                        continue
                    if "registration" in label and not reg_url:
                        reg_url = safe_href
                    elif ("guideline" in label or "go.ms" in label or "g.o.ms" in label) and safe_href.lower().endswith(".pdf"):
                        if safe_href not in guideline_urls:
                            guideline_urls.append(safe_href)
                cur = cur.find_next_sibling("tr")
                steps += 1

            combined_text = " ".join(section_texts)
            parsed_fields = parse_candidate_fields_from_text(combined_text)
            max_income: Optional[float] = None
            m_inc = _INCOME_LAKH_RE.search(combined_text)
            if m_inc:
                try:
                    max_income = float(m_inc.group(1)) * 100000.0
                except ValueError:
                    max_income = None

            seen.add(title)
            results.append(
                {
                    "title": title,
                    "url": reg_url or page_url,
                    "source_url": page_url,
                    "scholarship_type": "Overseas",
                    "eligible_categories": _extract_categories_from_title(title) or parsed_fields.get("eligible_categories") or None,
                    "eligible_courses": parsed_fields.get("eligible_courses") or None,
                    "minimum_cgpa": parsed_fields.get("minimum_cgpa"),
                    "maximum_family_income": max_income,
                    "application_start_date": parsed_fields.get("application_start_date"),
                    "application_deadline": parsed_fields.get("application_deadline"),
                    "required_documents": parsed_fields.get("required_documents") or None,
                    "guideline_pdfs": guideline_urls[:5],
                    "is_structured": True,
                }
            )
        return results

    def extract_information(self, raw_items: list[Any]) -> list[dict[str, Any]]:
        if not raw_items:
            return []

        structured: list[dict[str, Any]] = []
        fallback: list[dict[str, Any]] = []
        seen_fallback: set[str] = set()

        for raw in raw_items:
            if isinstance(raw, dict):
                page_url = raw.get("url") or self.official_url
                html = raw.get("html") or ""
            else:
                page_url = self.official_url
                html = str(raw)
            if not html:
                continue

            section_items = self._extract_overseas_sections(html, page_url)
            if section_items:
                structured.extend(section_items)
                continue

            # Filtered fallback parser for non-OverseasLinks HTML (e.g., homepage or unit tests).
            soup = BeautifulSoup(html, "html.parser")
            for link in soup.find_all("a", href=True):
                text = " ".join(link.get_text(" ", strip=True).split())
                if len(text) < 10 or len(text) > 220:
                    continue
                low = text.lower()
                if _is_generic_epass_title(text):
                    continue
                if not any(k in low for k in ("scholarship", "post matric", "pre matric", "overseas", "vidya nidhi")):
                    continue
                if text in seen_fallback:
                    continue
                safe_href = _normalize_epass_url(link["href"], page_url)
                if not safe_href:
                    continue
                host = (urlparse(safe_href).hostname or "").lower()
                if host in _EXCLUDED_EPASS_HOSTS or "errorpagedisplay.do" in safe_href.lower():
                    continue
                seen_fallback.add(text)
                fallback.append({"title": text, "url": safe_href, "source_url": page_url})

        if structured:
            return structured[:50]
        return fallback[:50]

    def normalize_data(self, extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in extracted:
            title = item["title"]
            app_url = item["url"]
            src_url = item.get("source_url") or self.official_url
            ident = "tgepass-" + hashlib.sha256(f"{title}|{app_url}".encode("utf-8")).hexdigest()[:16]

            desc_parts = ["Official scheme listing detected on Telangana ePASS."]
            if item.get("maximum_family_income"):
                desc_parts.append(
                    f"Published income criteria: family income less than Rs. {item['maximum_family_income']:,.0f} per annum."
                )
            if item.get("guideline_pdfs"):
                desc_parts.append(f"Official guideline PDFs available ({len(item['guideline_pdfs'])} linked).")
            desc_parts.append("Admin verification required before publishing eligibility rules.")

            ref_meta: dict[str, Any] = {}
            if item.get("guideline_pdfs"):
                ref_meta["official_guideline_pdfs"] = item["guideline_pdfs"]

            normalized.append(
                {
                    "source_identifier": ident,
                    "scholarship_name": title,
                    "provider": "Government of Telangana — ePASS",
                    "description": " ".join(desc_parts),
                    "scholarship_type": item.get("scholarship_type"),
                    "eligible_courses": item.get("eligible_courses"),
                    "eligible_academic_years": None,
                    "minimum_cgpa": item.get("minimum_cgpa"),
                    "maximum_family_income": item.get("maximum_family_income"),
                    "eligible_states": ["Telangana"],
                    "eligible_categories": item.get("eligible_categories"),
                    "other_eligibility_conditions": ref_meta or None,
                    "application_start_date": item.get("application_start_date"),
                    "application_deadline": item.get("application_deadline"),
                    "required_documents": item.get("required_documents"),
                    "official_source_url": src_url,
                    "official_application_url": app_url,
                    "retrieval_method": self.retrieval_method,
                    "verification_status": "PENDING_REVIEW",
                }
            )
        return normalized

    def validate_data(self, normalized: list[dict[str, Any]]) -> list[dict[str, Any]]:
        filtered = [item for item in normalized if not _is_generic_epass_title(item.get("scholarship_name", ""))]
        return super().validate_data(filtered)
