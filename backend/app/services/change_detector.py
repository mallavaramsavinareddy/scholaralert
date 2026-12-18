import hashlib
import json
from datetime import date, datetime
from typing import Any, List

from sqlalchemy.orm import Session

from app.db.models import Scholarship, ScholarshipChangeHistory


TRACKED_FIELDS = [
    ("scholarship_name", "INFO_UPDATED"),
    ("provider", "INFO_UPDATED"),
    ("description", "INFO_UPDATED"),
    ("application_start_date", "INFO_UPDATED"),
    ("application_deadline", "DEADLINE_CHANGED"),
    ("minimum_cgpa", "ELIGIBILITY_CHANGED"),
    ("maximum_family_income", "ELIGIBILITY_CHANGED"),
    ("eligible_courses", "ELIGIBILITY_CHANGED"),
    ("eligible_academic_years", "ELIGIBILITY_CHANGED"),
    ("eligible_states", "ELIGIBILITY_CHANGED"),
    ("eligible_categories", "ELIGIBILITY_CHANGED"),
    ("other_eligibility_conditions", "ELIGIBILITY_CHANGED"),
    ("required_documents", "DOCUMENTS_CHANGED"),
    ("official_application_url", "LINK_CHANGED"),
]


def _serialize_for_hash(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return sorted([_serialize_for_hash(v) for v in value], key=lambda x: json.dumps(x, sort_keys=True))
    if isinstance(value, dict):
        return {k: _serialize_for_hash(value[k]) for k in sorted(value.keys())}
    return value


def compute_content_hash(payload: dict[str, Any]) -> str:
    canonical = {field: _serialize_for_hash(payload.get(field)) for field, _ in TRACKED_FIELDS}
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        return date.fromisoformat(value.strip()[:10])
    return None


def detect_and_record_changes(
    db: Session,
    existing: Scholarship,
    incoming: dict[str, Any],
) -> List[ScholarshipChangeHistory]:
    """
    Compare an existing Scholarship row against incoming normalized data.
    Records field-level diffs in scholarship_change_history and returns the new history entries.
    """
    # Build merged snapshot so partial updates (e.g., admin updating only deadline)
    # compute the accurate canonical content hash over the full record state.
    merged: dict[str, Any] = {field: getattr(existing, field) for field, _ in TRACKED_FIELDS}
    for field, _ in TRACKED_FIELDS:
        if field in incoming:
            val = incoming[field]
            if field in ("application_start_date", "application_deadline"):
                val = _normalize_date(val)
            merged[field] = val

    new_hash = compute_content_hash(merged)
    if existing.content_hash == new_hash:
        return []

    changes: List[ScholarshipChangeHistory] = []
    today = date.today()

    for field, default_type in TRACKED_FIELDS:
        if field not in incoming:
            continue
        old_val = getattr(existing, field)
        new_val = incoming[field]
        if field in ("application_start_date", "application_deadline"):
            new_val = _normalize_date(new_val)

        if _serialize_for_hash(old_val) == _serialize_for_hash(new_val):
            continue

        change_type = default_type
        if field == "application_deadline" and isinstance(new_val, date):
            if isinstance(old_val, date):
                if old_val < today <= new_val:
                    change_type = "REOPENED"
                elif new_val > old_val:
                    change_type = "DEADLINE_EXTENDED"
                else:
                    change_type = "DEADLINE_CHANGED"
            else:
                change_type = "DEADLINE_CHANGED"

        entry = ScholarshipChangeHistory(
            scholarship_id=existing.id,
            change_type=change_type,
            field_name=field,
            old_value=_serialize_for_hash(old_val),
            new_value=_serialize_for_hash(new_val),
        )
        db.add(entry)
        changes.append(entry)
        setattr(existing, field, new_val)

    existing.content_hash = new_hash
    db.flush()
    return changes
