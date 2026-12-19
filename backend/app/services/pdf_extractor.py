import logging
import re
from datetime import datetime
from typing import Any, Optional

logger = logging.getLogger(__name__)


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract plain text from PDF bytes using PyMuPDF (fitz) with pdfplumber fallback."""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        pages = [page.get_text("text") for page in doc]
        doc.close()
        text = "\n".join(pages).strip()
        if text:
            return text
    except Exception as exc:
        logger.warning("PyMuPDF extraction failed, trying pdfplumber: %s", exc)

    try:
        import io
        import pdfplumber

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            pages = [(p.extract_text() or "") for p in pdf.pages]
        return "\n".join(pages).strip()
    except Exception as exc:
        logger.error("pdfplumber extraction also failed: %s", exc)
        return ""


_MONTH_DATE_RE = r"(\d{1,2}(?:st|nd|rd|th)?\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)[,]?\s+\d{4})"


def _parse_date_string(raw: str) -> Optional[str]:
    """Parse DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD, or DD Month YYYY into ISO YYYY-MM-DD."""
    cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw.strip(), flags=re.I)
    cleaned = cleaned.replace("/", "-").replace(",", "")
    cleaned = re.sub(r"\s+", " ", cleaned)
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _find_snippet(text: str, start: int, end: int, radius: int = 90) -> str:
    """Return a clean single-line excerpt surrounding a regex match for audit/review evidence."""
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    snippet = " ".join(text[left:right].split())
    if left > 0:
        snippet = "..." + snippet
    if right < len(text):
        snippet = snippet + "..."
    return snippet


def parse_candidate_fields_from_text(text: str, include_evidence: bool = False) -> dict[str, Any]:
    """
    Heuristic, non-authoritative extraction of candidate eligibility fields from official PDF/HTML text.
    All extracted values MUST be verified by an administrator before activation.
    Never fabricates missing dates or criteria.
    """
    result: dict[str, Any] = {
        "minimum_cgpa": None,
        "minimum_percentage": None,
        "maximum_family_income": None,
        "application_start_date": None,
        "application_deadline": None,
        "eligible_courses": [],
        "eligible_academic_years": [],
        "eligible_categories": [],
        "required_documents": [],
    }
    evidence: dict[str, str] = {}
    if not text:
        if include_evidence:
            result["evidence_snippets"] = evidence
        return result

    # Minimum CGPA (never equate percentage to CGPA automatically)
    cgpa_match = re.search(
        r"(?:minimum|min\.?|at\s+least)\s*(?:cgpa|gpa)\s*(?:of|:|is)?\s*(\d+(?:\.\d+)?)",
        text,
        re.I,
    )
    if cgpa_match:
        val = float(cgpa_match.group(1))
        if 0 < val <= 10:
            result["minimum_cgpa"] = val
            evidence["minimum_cgpa"] = _find_snippet(text, cgpa_match.start(), cgpa_match.end())

    # Optional percentage mention (kept separate so we never fabricate CGPA conversion)
    pct_match = re.search(
        r"(?:minimum|min\.?|at\s+least|not\s+less\s+than)\s*(\d{2}(?:\.\d+)?)\s*%\s*(?:marks|aggregate|score)?",
        text,
        re.I,
    )
    if pct_match:
        pval = float(pct_match.group(1))
        if 0 < pval <= 100:
            result["minimum_percentage"] = pval
            evidence["minimum_percentage"] = _find_snippet(text, pct_match.start(), pct_match.end())

    # Family income (e.g., "Rs. 8 lakh per annum", "not be more than Rs. 8.00 lakhs", "INR 4,50,000")
    income_lakh = re.search(
        r"(?:family|parental|annual|gross)?\s*(?:income|ceiling|limit)[^\n]{0,90}?(\d+(?:\.\d+)?)\s*lakhs?",
        text,
        re.I,
    )
    if income_lakh:
        lakh_val = float(income_lakh.group(1))
        if 0.1 <= lakh_val <= 100:
            result["maximum_family_income"] = lakh_val * 100000
            evidence["maximum_family_income"] = _find_snippet(text, income_lakh.start(), income_lakh.end())
    else:
        income_num = re.search(
            r"(?:income|ceiling|limit)[^\n]{0,80}?(?:rs\.?|inr|₹)\s*([\d,]{5,10})",
            text,
            re.I,
        )
        if income_num:
            try:
                num_val = float(income_num.group(1).replace(",", ""))
                if 10000 <= num_val <= 10000000:
                    result["maximum_family_income"] = num_val
                    evidence["maximum_family_income"] = _find_snippet(text, income_num.start(), income_num.end())
            except ValueError:
                pass

    # Application start date extraction (only if explicitly labeled)
    start_match = re.search(
        rf"(?:open(?:ing|s)?\s+(?:date|from)|commenc(?:e|es|ing)\s+from|start\s+date)[^\n]{{0,40}}?(?:(\d{{1,2}}[-/]\d{{1,2}}[-/]\d{{4}})|{_MONTH_DATE_RE})",
        text,
        re.I,
    )
    if start_match:
        raw_start = start_match.group(1) or start_match.group(2)
        if raw_start:
            parsed = _parse_date_string(raw_start)
            if parsed:
                result["application_start_date"] = parsed
                evidence["application_start_date"] = _find_snippet(text, start_match.start(), start_match.end())

    # Deadline extraction (DD-MM-YYYY, DD/MM/YYYY, or DD Month YYYY)
    deadline_match = re.search(
        rf"(?:last\s+date|deadline|closing\s+date|open\s+till|apply\s+by|submission\s+date)[^\n]{{0,50}}?(?:(\d{{1,2}}[-/]\d{{1,2}}[-/]\d{{4}})|{_MONTH_DATE_RE})",
        text,
        re.I,
    )
    if deadline_match:
        raw_date = deadline_match.group(1) or deadline_match.group(2)
        if raw_date:
            parsed = _parse_date_string(raw_date)
            if parsed:
                result["application_deadline"] = parsed
                evidence["application_deadline"] = _find_snippet(text, deadline_match.start(), deadline_match.end())

    # Courses keywords (word-boundary matched to avoid false positives)
    known_courses = [
        "B.Tech", "B.E", "M.Tech", "M.E", "B.Sc", "M.Sc", "B.Com", "M.Com",
        "B.A", "M.A", "MBA", "MCA", "Ph.D", "Diploma", "MBBS", "LLB", "BDS", "B.Pharm",
        "Technical Degree", "Technical Diploma",
    ]
    for c in known_courses:
        m = re.search(rf"\b{re.escape(c)}\b", text, re.I)
        if m:
            result["eligible_courses"].append(c)
            evidence.setdefault("eligible_courses", _find_snippet(text, m.start(), m.end()))

    # Academic years keywords
    year_patterns = [
        (r"\b(?:1st|first)\s+year\b", "1st Year"),
        (r"\b(?:2nd|second)\s+year\b", "2nd Year"),
        (r"\b(?:3rd|third)\s+year\b", "3rd Year"),
        (r"\b(?:4th|fourth|final)\s+year\b", "4th Year"),
    ]
    for pat, label in year_patterns:
        m = re.search(pat, text, re.I)
        if m:
            result["eligible_academic_years"].append(label)
            evidence.setdefault("eligible_academic_years", _find_snippet(text, m.start(), m.end()))

    # Categories keywords
    known_cats = ["SC", "ST", "OBC", "BC", "EBC", "EWS", "Minority", "General", "PwD"]
    for cat in known_cats:
        m = re.search(rf"\b{re.escape(cat)}\b", text)
        if m:
            result["eligible_categories"].append(cat)
            evidence.setdefault("eligible_categories", _find_snippet(text, m.start(), m.end()))

    # Common documents (informational only; ScholarAlert never collects Aadhaar/bank credentials)
    doc_keywords = {
        "income certificate": "Income certificate",
        "caste certificate": "Caste certificate",
        "community certificate": "Caste certificate",
        "domicile certificate": "Domicile certificate",
        "bonafide": "Bonafide certificate",
        "marksheet": "Academic marksheets",
        "mark sheet": "Academic marksheets",
        "admission letter": "Admission letter",
        "fee receipt": "Fee receipt",
        "bank passbook": "Bank passbook",
        "disability certificate": "Disability certificate",
        "death certificate": "Death certificate",
    }
    found_docs = set()
    lower_text = text.lower()
    for kw, label in doc_keywords.items():
        # Match across PDF line breaks/multiple spaces (e.g., "income\ncertificate")
        kw_pattern = r"\s+".join(re.escape(part) for part in kw.split())
        m = re.search(kw_pattern, lower_text)
        if m:
            found_docs.add(label)
            evidence.setdefault("required_documents", _find_snippet(text, m.start(), m.end()))
    result["required_documents"] = sorted(found_docs)

    if include_evidence:
        result["evidence_snippets"] = evidence
        # Capture non-binding gender hint (for admin review only — never auto-applied as a hard filter)
        gender_match = re.search(
            r"\b(?:only\s+(?:for\s+)?(?:girl|female|women)\s+students?|girl\s+students?\s+only|for\s+girl\s+students?|exclusively\s+for\s+(?:girls|women|female))\b",
            text,
            re.I,
        )
        if gender_match:
            result["gender_hint"] = "Female"
            evidence["gender_hint"] = _find_snippet(text, gender_match.start(), gender_match.end())

    return result


def clean_empty(value: Optional[list[str]]) -> Optional[list[str]]:
    if not value:
        return None
    cleaned = [v.strip() for v in value if v and v.strip()]
    return cleaned or None
