from datetime import date, timedelta

from app.core.security import create_access_token, hash_password
from app.db.models import (
    AdminUser,
    Scholarship,
    ScholarshipChangeHistory,
    ScholarshipEligibilityRule,
    ScholarshipSource,
    StudentProfile,
    User,
)


def _create_user(db, email: str, is_admin: bool = False) -> User:
    user = User(
        email=email,
        password_hash=hash_password("StrongPass!123"),
        is_email_verified=True,
        is_active=True,
        consent_profile_storage=True,
        consent_email_notifications=True,
        unsubscribe_token=f"unsub-{email}",
    )
    db.add(user)
    db.flush()
    db.add(
        StudentProfile(
            user_id=user.id,
            full_name="Test User",
            state="Telangana",
            domicile_state="Telangana",
            course="B.Tech",
            academic_year="1st Year",
            cgpa_or_percentage=8.5,
            score_type="CGPA",
        )
    )
    if is_admin:
        db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    db.refresh(user)
    return user


def _headers(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=user.id,
        extra_claims={"email": user.email, "is_admin": user.admin_record is not None},
    )
    return {"Authorization": f"Bearer {token}"}


def test_full_verification_lifecycle_and_accurate_overview_counts(db, client):
    admin = _create_user(db, "verif-admin@example.com", is_admin=True)
    student = _create_user(db, "verif-student@example.com", is_admin=False)
    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()

    # Non-admin cannot access overview or review endpoints
    assert client.get("/api/v1/admin/overview", headers=_headers(student)).status_code == 403

    deadline = (date.today() + timedelta(days=15)).isoformat()

    def import_one(identifier: str, name: str, status_val: str = "PENDING_REVIEW"):
        return client.post(
            "/api/v1/admin/scholarships",
            headers=_headers(admin),
            json={
                "source_id": nsp.id,
                "source_identifier": identifier,
                "scholarship_name": name,
                "provider": "AICTE",
                "eligible_courses": ["B.Tech"],
                "minimum_cgpa": 7.0,
                "application_deadline": deadline,
                "official_source_url": "https://scholarships.gov.in/All-Scholarships",
                "verification_status": status_val,
            },
        )

    r1 = import_one("verif-approve-1", "Valid Scheme To Approve")
    r2 = import_one("verif-reject-1", "Invalid Scheme To Reject")
    r3 = import_one("verif-pending-1", "Scheme Left Pending")
    assert r1.status_code == 201 and r2.status_code == 201 and r3.status_code == 201

    id_approve = r1.json()["id"]
    id_reject = r2.json()["id"]
    id_pending = r3.json()["id"]

    # Duplicate source_identifier rejected with 409 Conflict
    dup = import_one("verif-approve-1", "Duplicate Entry")
    assert dup.status_code == 409

    # Initial overview counts reflect 3 PENDING_REVIEW, 0 VERIFIED_IMPORT, 0 REJECTED
    ov0 = client.get("/api/v1/admin/overview", headers=_headers(admin)).json()
    assert ov0["total_scholarships"] == 3
    assert ov0["pending_review"] == 3
    assert ov0["verified_imports"] == 0
    assert ov0["live_official"] == 0
    assert ov0["rejected"] == 0

    pending_list = client.get(
        "/api/v1/admin/scholarships?verification_status=PENDING_REVIEW",
        headers=_headers(admin),
    ).json()
    assert len(pending_list) == 3
    assert all(row["is_active"] is True for row in pending_list)

    # Approve first scholarship
    rev_ok = client.post(
        f"/api/v1/admin/scholarships/{id_approve}/review",
        headers=_headers(admin),
        json={"decision": "APPROVE"},
    )
    assert rev_ok.status_code == 200
    body_ok = rev_ok.json()
    assert body_ok["verification_status"] == "VERIFIED_IMPORT"
    assert body_ok["is_active"] is True
    assert body_ok["matching_student_pairs"] >= 1

    # Reject second scholarship
    rev_rej = client.post(
        f"/api/v1/admin/scholarships/{id_reject}/review",
        headers=_headers(admin),
        json={"decision": "REJECT"},
    )
    assert rev_rej.status_code == 200
    assert rev_rej.json()["verification_status"] == "REJECTED"
    assert rev_rej.json()["is_active"] is False

    # Verify DB state directly
    sch_ok = db.query(Scholarship).filter(Scholarship.id == id_approve).first()
    sch_rej = db.query(Scholarship).filter(Scholarship.id == id_reject).first()
    sch_pend = db.query(Scholarship).filter(Scholarship.id == id_pending).first()

    assert sch_ok.verification_status == "VERIFIED_IMPORT" and sch_ok.is_active is True
    assert sch_ok.last_verified_at is not None
    assert all(r.is_verified for r in sch_ok.eligibility_rules)

    assert sch_rej.verification_status == "REJECTED" and sch_rej.is_active is False
    assert all(not r.is_verified for r in sch_rej.eligibility_rules)

    assert sch_pend.verification_status == "PENDING_REVIEW" and sch_pend.is_active is True
    assert sch_pend.last_verified_at is None
    assert all(not r.is_verified for r in sch_pend.eligibility_rules)

    # Change history recorded for both status transitions
    hist_ok = (
        db.query(ScholarshipChangeHistory)
        .filter(
            ScholarshipChangeHistory.scholarship_id == id_approve,
            ScholarshipChangeHistory.field_name == "verification_status",
        )
        .first()
    )
    assert hist_ok is not None and hist_ok.old_value == "PENDING_REVIEW" and hist_ok.new_value == "VERIFIED_IMPORT"

    hist_rej = (
        db.query(ScholarshipChangeHistory)
        .filter(
            ScholarshipChangeHistory.scholarship_id == id_reject,
            ScholarshipChangeHistory.field_name == "verification_status",
        )
        .first()
    )
    assert hist_rej is not None and hist_rej.old_value == "PENDING_REVIEW" and hist_rej.new_value == "REJECTED"

    # Refresh overview counts
    ov1 = client.get("/api/v1/admin/overview", headers=_headers(admin)).json()
    assert ov1["total_scholarships"] == 3
    assert ov1["pending_review"] == 1
    assert ov1["verified_imports"] == 1
    assert ov1["rejected"] == 1

    # Student only sees the approved scholarship
    matched = client.get("/api/v1/scholarships/matched", headers=_headers(student)).json()
    assert [m["id"] for m in matched] == [id_approve]

    # Re-approving a rejected scholarship via PUT restores is_active=True and rule verification
    reapprove = client.put(
        f"/api/v1/admin/scholarships/{id_reject}",
        headers=_headers(admin),
        json={"verification_status": "VERIFIED_IMPORT"},
    )
    assert reapprove.status_code == 200
    db.refresh(sch_rej)
    assert sch_rej.is_active is True
    assert sch_rej.verification_status == "VERIFIED_IMPORT"
    assert all(r.is_verified for r in sch_rej.eligibility_rules)

    # Reverting to PENDING_REVIEW marks rules unverified again
    revert = client.put(
        f"/api/v1/admin/scholarships/{id_reject}",
        headers=_headers(admin),
        json={"verification_status": "PENDING_REVIEW"},
    )
    assert revert.status_code == 200
    db.refresh(sch_rej)
    assert sch_rej.verification_status == "PENDING_REVIEW"
    rules_after = (
        db.query(ScholarshipEligibilityRule)
        .filter(ScholarshipEligibilityRule.scholarship_id == id_reject)
        .all()
    )
    assert all(not r.is_verified for r in rules_after)


def test_create_rejected_starts_inactive_and_invalid_record_cannot_be_approved(db, client):
    admin = _create_user(db, "guard-admin@example.com", is_admin=True)
    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()

    # Creating with REJECTED status must store is_active=False
    r_rej = client.post(
        "/api/v1/admin/scholarships",
        headers=_headers(admin),
        json={
            "source_id": nsp.id,
            "source_identifier": "init-rejected-1",
            "scholarship_name": "Created As Rejected",
            "official_source_url": "https://scholarships.gov.in/All-Scholarships",
            "verification_status": "REJECTED",
        },
    )
    assert r_rej.status_code == 201
    rej_row = db.query(Scholarship).filter(Scholarship.id == r_rej.json()["id"]).first()
    assert rej_row.is_active is False

    # Record with invalid URL in DB cannot be approved
    bad = Scholarship(
        source_id=nsp.id,
        source_identifier="bad-url-row",
        scholarship_name="Corrupted URL Scheme",
        official_source_url="javascript:alert(1)",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash="badhash",
    )
    db.add(bad)
    db.commit()

    resp = client.post(
        f"/api/v1/admin/scholarships/{bad.id}/review",
        headers=_headers(admin),
        json={"decision": "APPROVE"},
    )
    assert resp.status_code == 400
    db.refresh(bad)
    assert bad.verification_status == "PENDING_REVIEW"
