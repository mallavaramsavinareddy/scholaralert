import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import get_settings
from app.core.url_security import UnsafeURLError, validate_public_http_url
from app.db.models import (
    EmailNotification,
    MonitoringLog,
    Scholarship,
    ScholarshipChangeHistory,
    ScholarshipEligibilityRule,
    ScholarshipSource,
    User,
)
from app.db.session import get_db
from app.schemas import (
    AdminApproveRequest,
    AdminScholarshipCreate,
    AdminScholarshipUpdate,
    MonitoringLogPublic,
    SourcePublic,
)
from app.services.change_detector import compute_content_hash, detect_and_record_changes
from app.services.email import send_change_email, send_match_email
from app.services.matcher import run_matching_for_scholarship, sync_rules_from_scholarship
from app.services.monitor import sync_all_enabled_sources, sync_single_source
from app.services.pdf_extractor import extract_text_from_pdf_bytes, parse_candidate_fields_from_text

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get("/overview")
def admin_overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {
        "total_users": db.query(User).count(),
        "verified_users": db.query(User).filter(User.is_email_verified.is_(True)).count(),
        "total_sources": db.query(ScholarshipSource).count(),
        "total_scholarships": db.query(Scholarship).count(),
        "pending_review": db.query(Scholarship).filter(Scholarship.verification_status == "PENDING_REVIEW").count(),
        "verified_imports": db.query(Scholarship).filter(Scholarship.verification_status == "VERIFIED_IMPORT").count(),
        "test_fixtures": db.query(Scholarship).filter(Scholarship.verification_status == "TEST_FIXTURE").count(),
        "emails_sent": db.query(EmailNotification).filter(EmailNotification.status == "SENT").count(),
        "emails_dry_run": db.query(EmailNotification).filter(EmailNotification.status == "DRY_RUN").count(),
        "emails_failed": db.query(EmailNotification).filter(EmailNotification.status == "FAILED").count(),
        "failed_jobs": db.query(MonitoringLog).filter(MonitoringLog.status.in_(["FAILED", "BLOCKED_ROBOTS"])).count(),
    }


@router.get("/users")
def list_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.created_at.desc()).limit(200).all()
    return [
        {
            "id": u.id,
            "email": u.email,
            "full_name": u.profile.full_name if u.profile else None,
            "state": u.profile.state if u.profile else None,
            "course": u.profile.course if u.profile else None,
            "is_email_verified": u.is_email_verified,
            "is_admin": u.admin_record is not None,
            "created_at": u.created_at,
        }
        for u in users
    ]


@router.get("/sources", response_model=list[SourcePublic])
def list_sources(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return db.query(ScholarshipSource).order_by(ScholarshipSource.name.asc()).all()


@router.post("/sources/{source_id}/sync", response_model=MonitoringLogPublic)
def trigger_source_sync(source_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    src = db.query(ScholarshipSource).filter(ScholarshipSource.id == source_id).first()
    if not src:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    log = sync_single_source(db, src)
    return MonitoringLogPublic(
        id=log.id,
        source_id=log.source_id,
        source_name=src.name,
        started_at=log.started_at,
        finished_at=log.finished_at,
        status=log.status,
        records_fetched=log.records_fetched,
        records_new=log.records_new,
        records_updated=log.records_updated,
        error_message=log.error_message,
    )


@router.post("/sources/sync-all")
def trigger_sync_all(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    logs = sync_all_enabled_sources(db)
    return {
        "sources_checked": len(logs),
        "results": [
            {
                "source_id": l.source_id,
                "status": l.status,
                "records_fetched": l.records_fetched,
                "records_new": l.records_new,
                "records_updated": l.records_updated,
                "error_message": l.error_message,
            }
            for l in logs
        ],
    }


@router.get("/monitoring-logs", response_model=list[MonitoringLogPublic])
def list_monitoring_logs(
    status_filter: Optional[str] = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(MonitoringLog)
    if status_filter:
        q = q.filter(MonitoringLog.status == status_filter.upper())
    logs = q.order_by(MonitoringLog.started_at.desc()).limit(100).all()
    return [
        MonitoringLogPublic(
            id=l.id,
            source_id=l.source_id,
            source_name=l.source.name if l.source else None,
            started_at=l.started_at,
            finished_at=l.finished_at,
            status=l.status,
            records_fetched=l.records_fetched,
            records_new=l.records_new,
            records_updated=l.records_updated,
            error_message=l.error_message,
        )
        for l in logs
    ]


@router.get("/scholarships")
def admin_list_scholarships(
    verification_status: Optional[str] = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(Scholarship)
    if verification_status:
        q = q.filter(Scholarship.verification_status == verification_status.upper())
    items = q.order_by(Scholarship.updated_at.desc()).limit(200).all()
    return [
        {
            "id": s.id,
            "source_id": s.source_id,
            "source_name": s.source.name if s.source else None,
            "source_identifier": s.source_identifier,
            "scholarship_name": s.scholarship_name,
            "provider": s.provider,
            "minimum_cgpa": s.minimum_cgpa,
            "maximum_family_income": s.maximum_family_income,
            "eligible_courses": s.eligible_courses,
            "eligible_states": s.eligible_states,
            "eligible_categories": s.eligible_categories,
            "application_deadline": s.application_deadline,
            "official_source_url": s.official_source_url,
            "official_application_url": s.official_application_url,
            "retrieval_method": s.retrieval_method,
            "verification_status": s.verification_status,
            "last_verified_at": s.last_verified_at,
            "rules_count": len(s.eligibility_rules),
            "updated_at": s.updated_at,
        }
        for s in items
    ]


@router.post("/scholarships", status_code=status.HTTP_201_CREATED)
def admin_create_scholarship(
    payload: AdminScholarshipCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    src = db.query(ScholarshipSource).filter(ScholarshipSource.id == payload.source_id).first()
    if not src:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")

    dup = (
        db.query(Scholarship)
        .filter(
            Scholarship.source_id == payload.source_id,
            Scholarship.source_identifier == payload.source_identifier,
        )
        .first()
    )
    if dup:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Scholarship with this source identifier already exists.")

    data = payload.model_dump()
    data["retrieval_method"] = src.retrieval_method if src.adapter_type != "manual" else "MANUAL_IMPORT"
    if payload.verification_status == "TEST_FIXTURE":
        data["retrieval_method"] = "TEST_FIXTURE"

    sch = Scholarship(
        **data,
        content_hash=compute_content_hash(data),
        last_verified_at=datetime.now(timezone.utc)
        if payload.verification_status in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE")
        else None,
    )
    db.add(sch)
    db.flush()

    verified_rules = payload.verification_status in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE")
    sync_rules_from_scholarship(db, sch, verified=verified_rules)

    db.add(
        ScholarshipChangeHistory(
            scholarship_id=sch.id,
            change_type="NEW",
            field_name="scholarship",
            old_value=None,
            new_value={"scholarship_name": sch.scholarship_name, "by": admin.email},
        )
    )

    if verified_rules:
        matches = run_matching_for_scholarship(db, sch)
        for m in matches:
            if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE"):
                user = db.query(User).filter(User.id == m.user_id).first()
                if user:
                    notif = send_match_email(db, user, sch, m.status, m.rule_evaluations)
                    if notif and notif.status == "SENT":
                        m.notified_for_hash = sch.content_hash

    db.commit()
    return {"id": sch.id, "scholarship_name": sch.scholarship_name, "verification_status": sch.verification_status}


@router.put("/scholarships/{scholarship_id}")
def admin_update_scholarship(
    scholarship_id: str,
    payload: AdminScholarshipUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    sch = db.query(Scholarship).filter(Scholarship.id == scholarship_id).first()
    if not sch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scholarship not found.")

    updates = payload.model_dump(exclude_unset=True)
    custom_rules = updates.pop("rules", None)
    changes = detect_and_record_changes(db, sch, updates)

    if "verification_status" in updates:
        sch.verification_status = updates["verification_status"]
        if sch.verification_status in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE"):
            sch.last_verified_at = datetime.now(timezone.utc)
    if "is_active" in updates:
        sch.is_active = updates["is_active"]

    if custom_rules is not None:
        db.query(ScholarshipEligibilityRule).filter(
            ScholarshipEligibilityRule.scholarship_id == sch.id,
            ScholarshipEligibilityRule.is_auto_generated.is_(False),
        ).delete()
        for r in custom_rules:
            db.add(
                ScholarshipEligibilityRule(
                    scholarship_id=sch.id,
                    field_name=r["field_name"],
                    operator=r["operator"],
                    expected_value=r["expected_value"],
                    label=r.get("label"),
                    is_mandatory=r.get("is_mandatory", True),
                    is_verified=r.get("is_verified", True),
                    is_auto_generated=False,
                )
            )
    elif any(c.change_type == "ELIGIBILITY_CHANGED" for c in changes):
        sync_rules_from_scholarship(db, sch, verified=sch.verification_status in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE"))

    db.flush()
    if sch.verification_status in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE") and changes:
        matches = run_matching_for_scholarship(db, sch)
        affected_ids = {m.user_id for m in matches if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE")}
        for ch in changes:
            sent = 0
            for uid in affected_ids:
                u = db.query(User).filter(User.id == uid).first()
                if u:
                    n = send_change_email(db, u, sch, ch.id, ch.change_type, ch.field_name, ch.old_value, ch.new_value)
                    if n and n.status == "SENT":
                        sent += 1
            ch.notifications_dispatched = sent

    db.commit()
    return {"id": sch.id, "changes_detected": len(changes), "verification_status": sch.verification_status}


@router.post("/scholarships/{scholarship_id}/review")
def review_scholarship(
    scholarship_id: str,
    payload: AdminApproveRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    sch = db.query(Scholarship).filter(Scholarship.id == scholarship_id).first()
    if not sch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scholarship not found.")

    if payload.decision == "APPROVE":
        sch.verification_status = payload.verification_status or "VERIFIED_IMPORT"
        sch.last_verified_at = datetime.now(timezone.utc)
        for r in sch.eligibility_rules:
            r.is_verified = True
        if not sch.eligibility_rules:
            sync_rules_from_scholarship(db, sch, verified=True)
        matches = run_matching_for_scholarship(db, sch)
        for m in matches:
            if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE") and m.notified_for_hash != sch.content_hash:
                u = db.query(User).filter(User.id == m.user_id).first()
                if u:
                    n = send_match_email(db, u, sch, m.status, m.rule_evaluations)
                    if n and n.status == "SENT":
                        m.notified_for_hash = sch.content_hash
    else:
        sch.verification_status = "REJECTED"
        sch.is_active = False

    db.commit()
    return {"id": sch.id, "verification_status": sch.verification_status}


MAX_PDF_BYTES = 15 * 1024 * 1024
_PDF_HEADER_RE = re.compile(rb"^%PDF-\d\.\d")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _validate_pdf_bytes(pdf_bytes: bytes) -> None:
    """Validate actual PDF signature and basic structural integrity before saving/parsing."""
    if not pdf_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded PDF file is empty.")
    if not pdf_bytes.startswith(b"%PDF-") or not _PDF_HEADER_RE.match(pdf_bytes[:10]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file content: uploaded file is not a valid PDF (missing %PDF- header).",
        )
    if b"%%EOF" not in pdf_bytes[-2048:] and b"%%EOF" not in pdf_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed PDF file: missing %%EOF marker.",
        )
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            if doc.page_count < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Malformed PDF file: document contains no pages.",
                )
        finally:
            doc.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed or unreadable PDF document.",
        ) from exc


@router.post("/scholarships/upload-pdf", status_code=status.HTTP_201_CREATED)
async def upload_official_pdf(
    source_id: str = Form(...),
    scholarship_name: str = Form(...),
    official_source_url: str = Form(...),
    provider: Optional[str] = Form(None),
    file: UploadFile = File(...),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        validated_source_url = validate_public_http_url(official_source_url)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    raw_name = Path(file.filename or "").name
    if not raw_name or not raw_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only PDF files are accepted.")

    src = db.query(ScholarshipSource).filter(ScholarshipSource.id == source_id).first()
    if not src:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")

    # Read in chunks with strict 15 MB limit so oversized uploads are rejected early
    chunks: list[bytes] = []
    total_size = 0
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > MAX_PDF_BYTES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF file exceeds 15 MB limit.")
        chunks.append(chunk)
    pdf_bytes = b"".join(chunks)

    # Reject non-PDF or malformed uploads BEFORE writing to disk or running text extraction
    _validate_pdf_bytes(pdf_bytes)

    settings = get_settings()
    upload_dir = Path(settings.UPLOAD_DIR).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    sanitized_base = _SAFE_FILENAME_RE.sub("_", raw_name).strip("._") or "circular.pdf"
    if not sanitized_base.lower().endswith(".pdf"):
        sanitized_base += ".pdf"
    safe_name = f"{int(datetime.now(timezone.utc).timestamp())}_{sanitized_base}"
    dest = (upload_dir / safe_name).resolve()
    if dest.parent != upload_dir:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid upload filename.")
    dest.write_bytes(pdf_bytes)

    extracted_text = extract_text_from_pdf_bytes(pdf_bytes)
    candidates = parse_candidate_fields_from_text(extracted_text)

    parsed_deadline = None
    if candidates.get("application_deadline"):
        from datetime import date
        try:
            parsed_deadline = date.fromisoformat(candidates["application_deadline"])
        except ValueError:
            parsed_deadline = None

    data = {
        "source_id": src.id,
        "source_identifier": f"pdf-{safe_name}",
        "scholarship_name": scholarship_name.strip(),
        "provider": provider or src.name,
        "description": (extracted_text[:1500] or "Uploaded official PDF circular — please verify extracted eligibility criteria."),
        "minimum_cgpa": candidates.get("minimum_cgpa"),
        "maximum_family_income": candidates.get("maximum_family_income"),
        "eligible_courses": candidates.get("eligible_courses") or None,
        "eligible_categories": candidates.get("eligible_categories") or None,
        "required_documents": candidates.get("required_documents") or None,
        "application_deadline": parsed_deadline,
        "official_source_url": validated_source_url,
        "official_application_url": validated_source_url,
        "retrieval_method": "PDF_ANNOUNCEMENT",
        "verification_status": "PENDING_REVIEW",
    }

    sch = Scholarship(**data, content_hash=compute_content_hash(data))

    db.add(sch)
    db.flush()
    sync_rules_from_scholarship(db, sch, verified=False)
    db.commit()

    return {
        "id": sch.id,
        "scholarship_name": sch.scholarship_name,
        "verification_status": sch.verification_status,
        "extracted_candidates": candidates,
        "message": "PDF parsed and queued as PENDING_REVIEW. Please review and approve extracted rules before notifying students.",
    }


@router.get("/notifications")
def admin_list_notifications(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(EmailNotification).order_by(EmailNotification.created_at.desc()).limit(200).all()
    return [
        {
            "id": n.id,
            "user_email": n.user.email if n.user else None,
            "scholarship_name": n.scholarship.scholarship_name if n.scholarship else None,
            "notification_type": n.notification_type,
            "subject": n.subject,
            "provider": n.provider,
            "status": n.status,
            "last_error": n.last_error,
            "sent_at": n.sent_at,
            "created_at": n.created_at,
        }
        for n in rows
    ]
