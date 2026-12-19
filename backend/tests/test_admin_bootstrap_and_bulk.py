from datetime import date, timedelta

from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import AdminUser, Scholarship, ScholarshipSource, StudentProfile, User
from app.services.change_detector import compute_content_hash
from app.services.seed import seed_admin_from_env


def _make_student(db, email="student@example.com", password="Password123!"):
    user = User(
        email=email,
        password_hash=hash_password(password),
        is_email_verified=True,
        is_active=True,
        consent_profile_storage=True,
        consent_email_notifications=True,
        unsubscribe_token=f"unsub-{email}",
    )
    db.add(user)
    db.flush()
    db.add(StudentProfile(user_id=user.id, full_name="Test Student"))
    db.commit()
    db.refresh(user)
    return user


def _auth_header(user):
    token = create_access_token(subject=user.id, extra_claims={"email": user.email, "is_admin": user.admin_record is not None})
    return {"Authorization": f"Bearer {token}"}


def test_seed_admin_from_env_creates_and_promotes_without_clobbering_password(db, monkeypatch):
    monkeypatch.setenv("SEED_ADMIN_EMAIL", "admin@scholaralert.test")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "StrongPass!123")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        seed_admin_from_env(db)
        admin = db.query(User).filter(User.email == "admin@scholaralert.test").first()
        assert admin is not None
        assert admin.admin_record is not None
        assert admin.admin_record.role == "SUPER_ADMIN"
        assert verify_password("StrongPass!123", admin.password_hash)

        # Idempotent second run
        seed_admin_from_env(db)
        assert db.query(AdminUser).filter(AdminUser.user_id == admin.id).count() == 1

        # Promoting an existing student preserves their original password
        student = _make_student(db, email="promote@scholaralert.test", password="OriginalStudentPass!")
        monkeypatch.setenv("SEED_ADMIN_EMAIL", "promote@scholaralert.test")
        monkeypatch.setenv("SEED_ADMIN_PASSWORD", "ShouldNotReplacePass!")
        get_settings.cache_clear()
        seed_admin_from_env(db)
        db.refresh(student)
        assert student.admin_record is not None
        assert verify_password("OriginalStudentPass!", student.password_hash)
    finally:
        monkeypatch.delenv("SEED_ADMIN_EMAIL", raising=False)
        monkeypatch.delenv("SEED_ADMIN_PASSWORD", raising=False)
        get_settings.cache_clear()


def test_cleanup_stale_nav_dry_run_and_apply(db, client):
    admin = _make_student(db, email="cleanup-admin@example.com")
    db.add(AdminUser(user_id=admin.id, role="SUPER_ADMIN"))
    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()
    epass = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "telangana_epass").first()

    nav_row = Scholarship(
        source_id=nsp.id,
        source_identifier="nsp-nav-1",
        scholarship_name="Apply For Scholarship",
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "Apply For Scholarship"}),
    )
    epass_nav = Scholarship(
        source_id=epass.id,
        source_identifier="epass-nav-1",
        scholarship_name="Post Matric Scholarship Services",
        official_source_url="https://telanganaepass.cgg.gov.in/",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "Post Matric Scholarship Services"}),
    )
    genuine = Scholarship(
        source_id=nsp.id,
        source_identifier="nsp-pragati-1",
        scholarship_name="AICTE - Pragati Scholarship Scheme For Girl Students (Technical Degree)",
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "AICTE - Pragati"}),
    )
    db.add_all([nav_row, epass_nav, genuine])
    db.commit()

    # Dry run does not mutate DB
    r_dry = client.post("/api/v1/admin/scholarships/cleanup-stale-nav?dry_run=true", headers=_auth_header(admin))
    assert r_dry.status_code == 200
    assert r_dry.json()["flagged_count"] == 2
    assert r_dry.json()["rejected_count"] == 0
    db.refresh(nav_row)
    assert nav_row.is_active is True

    # Apply rejects only generic nav rows
    r_apply = client.post("/api/v1/admin/scholarships/cleanup-stale-nav?dry_run=false", headers=_auth_header(admin))
    assert r_apply.status_code == 200
    assert r_apply.json()["rejected_count"] == 2
    db.refresh(nav_row)
    db.refresh(epass_nav)
    db.refresh(genuine)
    assert nav_row.verification_status == "REJECTED" and nav_row.is_active is False
    assert epass_nav.verification_status == "REJECTED" and epass_nav.is_active is False
    assert genuine.verification_status == "PENDING_REVIEW" and genuine.is_active is True


def test_bulk_review_populates_student_dashboard_and_keeps_unselected_pending(db, client):
    admin = _make_student(db, email="bulk-admin@example.com")
    db.add(AdminUser(user_id=admin.id, role="SUPER_ADMIN"))
    student = _make_student(db, email="bulk-student@example.com")
    db.commit()

    # Student saves full profile
    prof_resp = client.put(
        "/api/v1/profile",
        headers=_auth_header(student),
        json={
            "full_name": "Asha Rao",
            "state": "Telangana",
            "domicile_state": "Telangana",
            "course": "B.Tech",
            "academic_year": "1st Year",
            "college_university": "JNTUH",
            "cgpa_or_percentage": 8.4,
            "score_type": "CGPA",
            "annual_family_income": 250000,
            "category": "BC",
        },
    )
    assert prof_resp.status_code == 200

    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()
    soon = date.today() + timedelta(days=10)

    eligible_sch = Scholarship(
        source_id=nsp.id,
        source_identifier="nsp-elig-1",
        scholarship_name="AICTE Merit Test Scheme",
        provider="AICTE",
        eligible_courses=["B.Tech"],
        maximum_family_income=800000,
        minimum_cgpa=7.0,
        application_deadline=soon,
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "AICTE Merit Test Scheme"}),
    )
    unselected_sch = Scholarship(
        source_id=nsp.id,
        source_identifier="nsp-stay-pending",
        scholarship_name="Unreviewed Scheme",
        provider="Ministry X",
        official_source_url="https://scholarships.gov.in/All-Scholarships",
        retrieval_method="PERMITTED_WEB_MONITOR",
        verification_status="PENDING_REVIEW",
        content_hash=compute_content_hash({"scholarship_name": "Unreviewed Scheme"}),
    )
    db.add_all([eligible_sch, unselected_sch])
    db.commit()

    # Before approval, student dashboard is empty
    summary_before = client.get("/api/v1/scholarships/dashboard/summary", headers=_auth_header(student)).json()
    assert summary_before["total_matching"] == 0

    # Approve ONLY selected scheme
    bulk = client.post(
        "/api/v1/admin/scholarships/bulk-review",
        headers=_auth_header(admin),
        json={"scholarship_ids": [eligible_sch.id], "decision": "APPROVE", "verification_status": "VERIFIED_IMPORT"},
    )
    assert bulk.status_code == 200
    assert bulk.json()["processed_count"] == 1
    assert bulk.json()["matching_student_pairs"] == 1

    db.refresh(unselected_sch)
    assert unselected_sch.verification_status == "PENDING_REVIEW"

    summary_after = client.get("/api/v1/scholarships/dashboard/summary", headers=_auth_header(student)).json()
    assert summary_after["total_matching"] == 1
    assert summary_after["eligible_count"] == 1
    assert summary_after["upcoming_deadlines_count"] == 1
    assert summary_after["upcoming_deadlines"][0]["days_remaining"] == 10

    matched = client.get("/api/v1/scholarships/matched", headers=_auth_header(student)).json()
    assert len(matched) == 1
    assert matched[0]["match_status"] == "ELIGIBLE"

    deadlines = client.get("/api/v1/deadlines", headers=_auth_header(student)).json()
    assert len(deadlines["closing_within_30_days"]) == 1
    assert deadlines["closing_within_30_days"][0]["id"] == eligible_sch.id

    new_opps = client.get("/api/v1/scholarships/new?days=30", headers=_auth_header(student)).json()
    assert len(new_opps) == 1
