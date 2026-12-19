from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.adapters.nsp import NSPAdapter
from app.adapters.telangana_epass import OVERSEAS_SCHEMES_URL, TelanganaEPASSAdapter
from app.core.security import hash_password
from app.db.models import (
    AdminUser,
    Scholarship,
    ScholarshipEligibilityRule,
    ScholarshipSource,
    StudentProfile,
    User,
)
from app.schemas import AdminApproveRequest
from app.services.change_detector import compute_content_hash


def _make_admin_headers(client, db, email="disc.admin@scholaralert.org"):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Discovery Admin",
            "email": email,
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    assert reg.status_code == 201, reg.text
    user = db.query(User).filter(User.email == email).first()
    db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


def _make_student_headers(client, db, email="disc.student@student.edu"):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Discovery Student",
            "email": email,
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    assert reg.status_code == 201, reg.text
    user = db.query(User).filter(User.email == email).first()
    user.is_email_verified = True
    db.commit()
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    upd = client.put(
        "/api/v1/profile",
        headers=headers,
        json={
            "course": "B.Tech",
            "cgpa_or_percentage": 8.8,
            "score_type": "CGPA",
            "annual_family_income": 200000,
            "domicile_state": "Telangana",
            "category": "BC",
        },
    )
    assert upd.status_code == 200, upd.text
    return headers, user


# ============================================================
# 1. NSP Structured Scheme Parser Tests
# ============================================================

def test_nsp_structured_extraction_dates_provider_and_no_pdf_collision():
    sample_html = """
    <html><body>
      <nav>
        <a href="https://scholarships.gov.in/ApplicationForm/">Apply For Scholarship</a>
        <a href="https://scholarships.gov.in/scholarshipEligibility">Scholarship Eligibility</a>
      </nav>
      <div class="form-accodion">
        <div class="accordion" id="accordionExample">
          <div class="accordion-item">
            <h7 class="accordion-header">
              <button class="accordion-button collapsed" type="button">Ministry of Home Affairs</button>
            </h7>
            <div class="accordion-collapse collapse">
              <div class="accordion-body">
                <div class="row mb-4 border-1 border-bottom">
                  <div class="col-md-10">
                    <h6>Prime Minister's Scholarship Scheme For Wards Of States/UTs Police (Merit Based Scheme)</h6>
                    <span>Scheme Open from : 01-06-2026</span>
                    <span>Student Application Open till : 31-12-2026</span>
                    <span>Institute Verification Open till:15-01-2027</span>
                    <a href="https://scholarships.gov.in/public/schemeGuidelines/warb/PMSS.pdf">Specifications</a>
                    <a href="https://scholarships.gov.in/public/FAQ/PMSS_FAQ.pdf">FAQ</a>
                  </div>
                </div>
                <div class="row mb-4 border-1 border-bottom">
                  <div class="col-md-10">
                    <h6>Prime Minister's Scholarship Scheme For CAPF And Assam Rifles (Merit Based Scheme)</h6>
                    <span>Scheme Open from : 01-06-2026</span>
                    <span>Student Application Open till : 31-12-2026</span>
                    <a href="https://scholarships.gov.in/public/schemeGuidelines/warb/PMSS.pdf">Specifications</a>
                    <a href="javascript:alert(1)">FAQ</a>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="form-accodion">
        <div class="accordion" id="accordionExample">
          <div class="accordion-item">
            <h7 class="accordion-header">
              <button class="accordion-button collapsed" type="button">UGC</button>
            </h7>
            <div class="accordion-collapse collapse">
              <div class="accordion-body">
                <div class="row mb-4 border-1 border-bottom">
                  <div class="col-md-10">
                    <h6>Ishan Uday Special Scholarship Scheme For NER (Welfare Based Scheme)</h6>
                    <span>Scheme Open from : 16-09-2026</span>
                    <span>Student Application Closed on : 11-12-2026</span>
                    <a href="/public/schemeGuidelines/Guidelines_ISHAN UDAY_2026.pdf">Specifications</a>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </body></html>
    """
    adapter = NSPAdapter("NSP", "https://scholarships.gov.in/All-Scholarships")
    extracted = adapter.extract_information([sample_html])
    normalized = adapter.normalize_data(extracted)
    validated = adapter.validate_data(normalized)

    assert len(validated) == 3
    names = [x["scholarship_name"] for x in validated]
    assert "Apply For Scholarship" not in names
    assert "Scholarship Eligibility" not in names

    # Shared PDF URL must produce DISTINCT source_identifiers
    assert len({x["source_identifier"] for x in validated}) == 3

    by_name = {x["scholarship_name"]: x for x in validated}
    mha_wards = by_name["Prime Minister's Scholarship Scheme For Wards Of States/UTs Police (Merit Based Scheme)"]
    assert mha_wards["provider"] == "Ministry of Home Affairs"
    assert mha_wards["scholarship_type"] == "Merit"
    assert mha_wards["application_start_date"] == "2026-06-01"
    assert mha_wards["application_deadline"] == "2026-12-31"
    assert mha_wards["verification_status"] == "PENDING_REVIEW"
    # Unverified eligibility fields must remain None (never invented)
    assert mha_wards["minimum_cgpa"] is None
    assert mha_wards["maximum_family_income"] is None
    assert mha_wards["eligible_courses"] is None
    assert mha_wards["eligible_states"] is None

    # Dangerous javascript: FAQ link must be dropped
    mha_capf = by_name["Prime Minister's Scholarship Scheme For CAPF And Assam Rifles (Merit Based Scheme)"]
    assert "official_faq_pdf" not in (mha_capf["other_eligibility_conditions"] or {})

    # Relative path with spaces must be resolved & percent-encoded, closed date captured
    ishan = by_name["Ishan Uday Special Scholarship Scheme For NER (Welfare Based Scheme)"]
    assert ishan["provider"] == "UGC"
    assert ishan["scholarship_type"] == "Welfare"
    assert ishan["application_start_date"] == "2026-09-16"
    assert ishan["application_deadline"] == "2026-12-11"
    assert ishan["official_application_url"] == "https://scholarships.gov.in/public/schemeGuidelines/Guidelines_ISHAN%20UDAY_2026.pdf"
    assert ishan["other_eligibility_conditions"]["nsp_window_status"] == "CLOSED"


def test_nsp_fallback_rejects_generic_navigation_links():
    html = """
    <a href="https://scholarships.gov.in/ApplicationForm/">Apply For Scholarship</a>
    <a href="https://scholarships.gov.in/scholarshipEligibility">Scholarship Eligibility</a>
    <a href="https://scholarships.gov.in/valid">Central Sector Scholarship Scheme</a>
    """
    adapter = NSPAdapter("NSP", "https://scholarships.gov.in/All-Scholarships")
    items = adapter.extract_information([html])
    assert [i["title"] for i in items] == ["Central Sector Scholarship Scheme"]


# ============================================================
# 2. Telangana ePASS OverseasLinks.do Parser & Fetch Tests
# ============================================================

def test_telangana_epass_overseas_section_extraction_and_filtering():
    overseas_html = """
    <html><body><table>
      <tr><td><h3>Ambedkar Overseas Vidya Nidhi , SC Development</h3></td></tr>
      <tr><td>
        <p>GUIDELINES a. Income Criteria: Family(Student and parent) Income should be less than 5 lakhs per Annum from all sources.</p>
        <a href="https://telanganaepass.cgg.gov.in:443/downloads/GO_54.pdf">GO.Ms.No.54 (Guidelines)</a>
        <a href="https://telanganaepass.cgg.gov.in:443/AOVNPreRequisites.do">Registration</a>
      </td></tr>
      <tr><td><h3>Ambedkar Overseas Vidya Nidhi , ST Welfare</h3></td></tr>
      <tr><td>
        <p>GUIDELINES a. Income Criteria: Family Income should be less than 5 lakhs per Annum from all sources.</p>
        <a href="https://telanganaepass.cgg.gov.in:443/downloads/GO_36.PDF">GO.Ms.No.36 (Guidelines)</a>
        <a href="javascript:alert(1)">Registration</a>
      </td></tr>
      <tr><td><h3>Chief Minister's Overseas Scholarship Scheme for Minorities</h3></td></tr>
      <tr><td>
        <a href="https://telanganaepass.cgg.gov.in:443/OverseasReg.do?dept=7">Registration</a>
      </td></tr>
      <tr><td><h3>Mahatma Jyothiba Phule Overseas Vidya Nidhi for BC and EBC students</h3></td></tr>
      <tr><td><p>Attention: Certificate verification schedule</p></td></tr>
      <tr><td>
        <p>GUIDELINES a. Income Criteria: Family Income should be less than 5 lakhs per Annum from all sources.</p>
        <a href="https://telanganaepass.cgg.gov.in:443/OverseasReg.do?dept=2">Registration</a>
      </td></tr>
    </table></body></html>
    """
    homepage_html = """
    <html><body>
      <a href="https://treasury.telangana.gov.in/main/index.php?service=banktransiddetails">Scholarship Trans ID Details</a>
      <a href="/epassonlinelinks.do">Post Matric Scholarship Services</a>
      <a href="/PrematricLinks.do">Pre Matric Scholarship Services</a>
      <a href="/OverseasLinks.do">Overseas Scholarship Services</a>
      <a href="https://scholarships.gov.in/">National Scholarship Portal</a>
    </body></html>
    """
    adapter = TelanganaEPASSAdapter("Telangana ePASS", "https://telanganaepass.cgg.gov.in/")
    extracted = adapter.extract_information(
        [
            {"url": "https://telanganaepass.cgg.gov.in/", "html": homepage_html},
            {"url": OVERSEAS_SCHEMES_URL, "html": overseas_html},
        ]
    )
    normalized = adapter.normalize_data(extracted)
    validated = adapter.validate_data(normalized)

    assert len(validated) == 4
    by_name = {x["scholarship_name"]: x for x in validated}

    sc = by_name["Ambedkar Overseas Vidya Nidhi, SC Development"]
    assert sc["eligible_states"] == ["Telangana"]
    assert sc["eligible_categories"] == ["SC"]
    assert sc["maximum_family_income"] == 500000.0
    assert sc["scholarship_type"] == "Overseas"
    assert sc["official_application_url"] == "https://telanganaepass.cgg.gov.in/AOVNPreRequisites.do"
    assert sc["official_source_url"] == OVERSEAS_SCHEMES_URL
    assert sc["verification_status"] == "PENDING_REVIEW"
    assert sc["application_deadline"] is None

    # Dangerous javascript: Registration link falls back safely to OverseasLinks.do
    st = by_name["Ambedkar Overseas Vidya Nidhi, ST Welfare"]
    assert st["eligible_categories"] == ["ST"]
    assert st["official_application_url"] == OVERSEAS_SCHEMES_URL

    # No explicit income text in Minority section -> stays None (never fabricated)
    minority = by_name["Chief Minister's Overseas Scholarship Scheme for Minorities"]
    assert minority["eligible_categories"] == ["Minority"]
    assert minority["maximum_family_income"] is None

    # Multi-row section parsed past attention notice row
    bc = by_name["Mahatma Jyothiba Phule Overseas Vidya Nidhi for BC and EBC students"]
    assert bc["eligible_categories"] == ["BC", "EBC"]
    assert bc["maximum_family_income"] == 500000.0
    assert bc["official_application_url"] == "https://telanganaepass.cgg.gov.in/OverseasReg.do?dept=2"

    # Generic homepage links alone yield zero false scholarship entries
    fallback_only = adapter.extract_information([homepage_html])
    assert fallback_only == []


def test_telangana_epass_fetch_checks_overseas_and_skips_error_pages():
    adapter = TelanganaEPASSAdapter("Telangana ePASS", "https://telanganaepass.cgg.gov.in/")

    def fake_get(url, **kwargs):
        if "OverseasLinks.do" in url:
            return 200, b"<html><h3>Ambedkar Overseas Vidya Nidhi, SC Development</h3></html>", {}, url
        return 404, b"", {}, "https://telanganaepass.cgg.gov.in/ErrorPageDisplay.do"

    with patch("app.adapters.telangana_epass.check_robots_txt", return_value=(True, "ALLOWED_NO_ROBOTS_TXT")):
        with patch("app.adapters.telangana_epass.safe_http_get", side_effect=fake_get):
            res = adapter.fetch_scholarships()
    assert res.ok is True
    assert res.status == "SUCCESS"
    assert len(res.raw_items) == 1
    assert res.raw_items[0]["url"] == OVERSEAS_SCHEMES_URL


# ============================================================
# 3. Verification-to-Matching Transition & Request Validation
# ============================================================

def test_admin_approve_request_rejects_invalid_status():
    for ok in ("VERIFIED_IMPORT", "LIVE_OFFICIAL", "TEST_FIXTURE", None):
        req = AdminApproveRequest(decision="APPROVE", verification_status=ok)
        assert req.verification_status == ok

    for bad in ("REJECTED", "APPROVED", "INVALID", ""):
        with pytest.raises(ValidationError):
            AdminApproveRequest(decision="APPROVE", verification_status=bad)


def test_put_status_transition_pending_to_verified_triggers_matching(client, db):
    admin_h = _make_admin_headers(client, db)
    student_h, student = _make_student_headers(client, db)
    src = db.query(ScholarshipSource).first()

    # Create as PENDING_REVIEW (must NOT appear in matched or new)
    create = client.post(
        "/api/v1/admin/scholarships",
        headers=admin_h,
        json={
            "source_id": src.id,
            "source_identifier": "put-transition-001",
            "scholarship_name": "Telangana Transition Test Scholarship",
            "official_source_url": "https://telanganaepass.cgg.gov.in/OverseasLinks.do",
            "verification_status": "PENDING_REVIEW",
            "minimum_cgpa": 7.5,
            "maximum_family_income": 500000,
            "eligible_states": ["Telangana"],
        },
    )
    assert create.status_code == 201, create.text
    sid = create.json()["id"]

    assert client.get("/api/v1/scholarships/matched", headers=student_h).json() == []
    assert client.get("/api/v1/scholarships/new?days=30", headers=student_h).json() == []

    # Transition ONLY verification_status via PUT (no tracked eligibility fields changed)
    upd = client.put(
        f"/api/v1/admin/scholarships/{sid}",
        headers=admin_h,
        json={"verification_status": "VERIFIED_IMPORT"},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["verification_status"] == "VERIFIED_IMPORT"

    # Rules must now be verified and student matched as ELIGIBLE
    rules = db.query(ScholarshipEligibilityRule).filter(ScholarshipEligibilityRule.scholarship_id == sid).all()
    assert len(rules) == 3
    assert all(r.is_verified for r in rules)

    matched = client.get("/api/v1/scholarships/matched", headers=student_h).json()
    assert len(matched) == 1
    assert matched[0]["id"] == sid
    assert matched[0]["match_status"] == "ELIGIBLE"


# ============================================================
# 4. New Opportunities Uses Publication (last_verified_at) Date
# ============================================================

def test_new_opportunities_shows_recently_verified_even_if_created_earlier(client, db):
    admin_h = _make_admin_headers(client, db, email="newopp.admin@scholaralert.org")
    student_h, _ = _make_student_headers(client, db, email="newopp.student@student.edu")
    src = db.query(ScholarshipSource).first()

    old_created = datetime.now(timezone.utc) - timedelta(days=45)
    data = {
        "source_id": src.id,
        "source_identifier": "old-created-001",
        "scholarship_name": "Older Ingested Pending Scheme",
        "official_source_url": "https://scholarships.gov.in/All-Scholarships",
        "retrieval_method": "PERMITTED_WEB_MONITOR",
        "verification_status": "PENDING_REVIEW",
        "application_deadline": date.today() + timedelta(days=20),
    }
    sch = Scholarship(**data, content_hash=compute_content_hash(data), created_at=old_created)
    db.add(sch)
    db.commit()

    # Still PENDING_REVIEW -> excluded from New Opportunities and dashboard summary
    assert client.get("/api/v1/scholarships/new?days=30", headers=student_h).json() == []
    assert client.get("/api/v1/scholarships/dashboard/summary", headers=student_h).json()["newly_discovered"] == 0

    # Admin approves today -> last_verified_at is NOW, so it MUST appear in New Opportunities
    appr = client.post(
        f"/api/v1/admin/scholarships/{sch.id}/review",
        headers=admin_h,
        json={"decision": "APPROVE"},
    )
    assert appr.status_code == 200, appr.text

    new_items = client.get("/api/v1/scholarships/new?days=30", headers=student_h).json()
    assert [x["id"] for x in new_items] == [sch.id]
    summary = client.get("/api/v1/scholarships/dashboard/summary", headers=student_h).json()
    assert summary["newly_discovered"] == 1
