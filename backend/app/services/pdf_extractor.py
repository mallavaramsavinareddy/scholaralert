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


def parse_candidate_fields_from_text(text: str) -> dict[str, Any]:
    """
    Heuristic, non-authoritative extraction of candidate eligibility fields from official PDF text.
    All extracted values MUST be verified by an administrator before activation.
    """
    result: dict[str, Any] = {
        "minimum_cgpa": None,
        "maximum_family_income": None,
        "application_deadline": None,
        "eligible_courses": [],
        "eligible_categories": [],
        "required_documents": [],
    }
    if not text:
        return result

    # Minimum CGPA / Percentage
    cgpa_match = re.search(r"(?:minimum|min\.?)\s*(?:cgpa|gpa)\s*(?:of|:)?\s*(\d+(?:\.\d+)?)", text, re.I)
    if cgpa_match:
        val = float(cgpa_match.group(1))
        if 0 < val <= 10:
            result["minimum_cgpa"] = val

    # Family income (e.g., "Rs. 2,50,000", "INR 300000", "2.5 lakh")
    income_lakh = re.search(r"(?:income|ceiling|limit)[^\n]{0,40}?(\d+(?:\.\d+)?)\s*lakh", text, re.I)
    if income_lakh:
        result["maximum_family_income"] = float(income_lakh.group(1)) * 100000
    else:
        income_num = re.search(r"(?:rs\.?|inr|₹)\s*([\d,]{5,10})", text, re.I)
        if income_num:
            try:
                result["maximum_family_income"] = float(income_num.group(1).replace(",", ""))
            except ValueError:
                pass

    # Date extraction (DD-MM-YYYY or DD/MM/YYYY or DD Month YYYY)
    deadline_match = re.search(
        r"(?:last date|deadline|closing date)[^\n]{0,40}?(\d{1,2}[-/]\d{1,2}[-/]\d{4})",
        text,
        re.I,
    )
    if deadline_match:
        raw_date = deadline_match.group(1).replace("/", "-")
        for fmt in ("%d-%m-%Y", "%Y-%m-%d"):
            try:
                result["application_deadline"] = datetime.strptime(raw_date, fmt).date().isoformat()
                break
            except ValueError:
                continue

    # Courses keywords
    known_courses = ["B.Tech", "B.E", "M.Tech", "B.Sc", "M.Sc", "B.Com", "B.A", "MBA", "MCA", "Ph.D", "Diploma", "MBBS"]
    for c in known_courses:
        if re.search(rf"\b{re.escape(c)}\b", text, re.I):
            result["eligible_courses"].append(c)

    # Categories keywords
    known_cats = ["SC", "ST", "OBC", "BC", "EBC", "EWS", "Minority", "General", "PwD"]
    for cat in known_cats:
        if re.search(rf"\b{re.escape(cat)}\b", text):
            result["eligible_categories"].append(cat)

    # Common documents
    doc_keywords = {
        "income certificate": "Income certificate",
        "caste certificate": "Caste certificate",
        "domicile certificate": "Domicile certificate",
        "bonafide": "Bonafide certificate",
        "marksheet": "Academic marksheets",
        "mark sheet": "Academic marksheets",
        "admission letter": "Admission letter",
    }
    found_docs = set()
    lower_text = text.lower()
    for kw, label in doc_keywords.items():
        if kw in lower_text:
            found_docs.add(label)
    result["required_documents"] = sorted(found_docs)

    return result


def clean_empty(value: Optional[list[str]]) -> Optional[list[str]]:
    if not value:
        return None
    cleaned = [v.strip() for v in value if v and v.strip()]
    return cleaned or None
