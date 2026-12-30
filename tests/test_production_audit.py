"""Comprehensive independent production-readiness audit suite for Suyog Hospital."""
from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
import threading
import time as pytime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import OTPChallenge, Permission, Role, User, UserRole, UserSession
from apps.audit.models import AuditLog
from apps.hospital.models import (
    Achievement,
    Appointment,
    BlogArticle,
    BlogCategory,
    Department,
    Doctor,
    DoctorBlockedDate,
    DoctorSchedule,
    Enquiry,
    Facility,
    GalleryCategory,
    GalleryItem,
    HealthPackage,
    InsuranceProvider,
    JobApplication,
    JobVacancy,
    PackageEnquiry,
    PatientInfoItem,
    Testimonial,
)


def _make_user(email: str, mobile: str, role_code: str, is_superuser: bool = False) -> tuple[APIClient, User]:
    user = User.objects.create_user(
        email=email,
        mobile=mobile,
        full_name=f"Audit {role_code}",
        password="StrongPassword!123",
        is_superuser=is_superuser,
        is_staff=is_superuser,
    )
    if role_code:
        UserRole.objects.create(user=user, role=Role.objects.get(code=role_code), is_primary=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
def test_all_six_roles_and_34_permissions_matrix():
    call_command("seed_rbac")
    assert Role.objects.count() == 6
    assert Permission.objects.count() == 34

    expected_roles = {"SUPER_ADMIN", "HOSPITAL_ADMIN", "RECEPTIONIST", "HR_ADMIN", "CONTENT_MANAGER", "DOCTOR"}
    assert set(Role.objects.values_list("code", flat=True)) == expected_roles

    # Ensure least privilege on every role
    _, super_u = _make_user("sa@audit.test", "9822000101", "SUPER_ADMIN")
    _, hosp_u = _make_user("ha@audit.test", "9822000102", "HOSPITAL_ADMIN")
    _, rec_u = _make_user("rec@audit.test", "9822000103", "RECEPTIONIST")
    _, hr_u = _make_user("hr@audit.test", "9822000104", "HR_ADMIN")
    _, cm_u = _make_user("cm@audit.test", "9822000105", "CONTENT_MANAGER")
    _, doc_u = _make_user("doc@audit.test", "9822000106", "DOCTOR")

    assert len(super_u.get_effective_permissions()) == 34
    assert "careers.resume_download" not in hosp_u.get_effective_permissions()
    assert "patient_portal.config" in hosp_u.get_effective_permissions()
    assert "appointments.manage" in rec_u.get_effective_permissions()
    assert "patient_portal.config" in rec_u.get_effective_permissions()
    assert "achievements.approve" not in rec_u.get_effective_permissions()
    assert "users.manage" not in rec_u.get_effective_permissions()
    assert "careers.resume_download" in hr_u.get_effective_permissions()
    assert "appointments.manage" not in hr_u.get_effective_permissions()
    assert "blog.draft" in cm_u.get_effective_permissions()
    assert "blog.publish" not in cm_u.get_effective_permissions()
    assert "achievements.approve" not in cm_u.get_effective_permissions()
    assert "testimonials.approve" not in cm_u.get_effective_permissions()
    assert "doctors.schedule_own" in doc_u.get_effective_permissions()
    assert "blog.medical_review" in doc_u.get_effective_permissions()
    assert "users.view" not in doc_u.get_effective_permissions()


@pytest.mark.django_db
def test_unauthorized_access_blocked_on_protected_endpoints():
    call_command("seed_rbac")
    anon = APIClient()
    protected_gets = [
        "/api/core/settings/manage/",
        "/api/core/dashboard/",
        "/api/core/consents/",
        "/api/auth/staff/me/",
        "/api/auth/staff/roles/",
        "/api/auth/staff/permissions/",
        "/api/auth/staff/users/",
        "/api/audit/logs/",
        "/api/seo/metadata/",
        "/api/seo/redirects/",
        "/api/gbp/profile/",
        "/api/gbp/posts/",
        "/api/gbp/citations/",
        "/api/patient-portal/me/",
        "/api/hospital/admin/departments/",
        "/api/hospital/admin/doctors/",
        "/api/hospital/admin/schedules/",
        "/api/hospital/admin/blocked-dates/",
        "/api/hospital/admin/appointments/",
        "/api/hospital/admin/appointments/export/",
        "/api/hospital/admin/facilities/",
        "/api/hospital/admin/achievements/",
        "/api/hospital/admin/patient-info/",
        "/api/hospital/admin/insurance/",
        "/api/hospital/admin/health-packages/",
        "/api/hospital/admin/package-enquiries/",
        "/api/hospital/admin/package-enquiries/export/",
        "/api/hospital/admin/testimonials/",
        "/api/hospital/admin/gallery/categories/",
        "/api/hospital/admin/gallery/",
        "/api/hospital/admin/blog/categories/",
        "/api/hospital/admin/blog/",
        "/api/hospital/admin/careers/vacancies/",
        "/api/hospital/admin/careers/applications/",
        "/api/hospital/admin/enquiries/",
        "/api/hospital/admin/enquiries/export/",
    ]
    for url in protected_gets:
        res = anon.get(url)
        assert res.status_code == 401, f"Expected 401 on {url}, got {res.status_code}"

    # Unauthenticated upload blocked
    assert anon.post("/api/core/upload/", {}).status_code == 401


@pytest.mark.django_db
def test_bug_doctor_schedule_idor_isolation():
    """BUG-01: Doctor must NOT read, create, update, or delete another doctor's schedule or blocked date."""
    call_command("seed_rbac")
    dept = Department.objects.create(name="Cardiology", is_published=True)
    doc_a_client, doc_a_user = _make_user("doca@audit.test", "9822000201", "DOCTOR")
    _, doc_b_user = _make_user("docb@audit.test", "9822000202", "DOCTOR")
    doc_a = Doctor.objects.create(full_name="Dr A", department=dept, user_account=doc_a_user, is_published=True)
    doc_b = Doctor.objects.create(full_name="Dr B", department=dept, user_account=doc_b_user, is_published=True)

    sched_a = DoctorSchedule.objects.create(doctor=doc_a, weekday=0, start_time=time(10, 0), end_time=time(12, 0))
    sched_b = DoctorSchedule.objects.create(doctor=doc_b, weekday=1, start_time=time(10, 0), end_time=time(12, 0))
    blk_b = DoctorBlockedDate.objects.create(doctor=doc_b, blocked_date=timezone.localdate() + timedelta(days=5))

    # Listing only shows own schedules
    listed = doc_a_client.get("/api/hospital/admin/schedules/")
    assert listed.status_code == 200
    assert [s["id"] for s in listed.data] == [str(sched_a.id)]

    # Cannot delete/modify/view Doc B's schedule
    assert doc_a_client.get(f"/api/hospital/admin/schedules/{sched_b.id}/").status_code in (403, 404)
    assert doc_a_client.delete(f"/api/hospital/admin/schedules/{sched_b.id}/").status_code in (403, 404)
    assert doc_a_client.delete(f"/api/hospital/admin/blocked-dates/{blk_b.id}/").status_code in (403, 404)

    # Cannot create schedule for Doc B
    create_b = doc_a_client.post(
        "/api/hospital/admin/schedules/",
        {"doctor": str(doc_b.id), "weekday": 2, "start_time": "10:00", "end_time": "12:00"},
        format="json",
    )
    assert create_b.status_code == 403


@pytest.mark.django_db
def test_bug_content_manager_cannot_bypass_approval_on_create():
    """BUG-02 & BUG-03: CONTENT_MANAGER must NOT create pre-verified/approved achievements or testimonials or delete."""
    call_command("seed_rbac")
    cm_client, _ = _make_user("cm2@audit.test", "9822000301", "CONTENT_MANAGER")

    ach = cm_client.post(
        "/api/hospital/admin/achievements/",
        {"title": "Fake Award", "category": "AWARD", "is_verified": True, "is_published": True},
        format="json",
    )
    assert ach.status_code == 400

    # Draft creation works
    ach_draft = cm_client.post(
        "/api/hospital/admin/achievements/",
        {"title": "Draft Award", "category": "AWARD", "is_verified": False, "is_published": False},
        format="json",
    )
    assert ach_draft.status_code == 201

    # Direct approved testimonial creation blocked
    t_res = cm_client.post(
        "/api/hospital/admin/testimonials/",
        {"display_name": "Fake", "message": "Great", "status": "APPROVED"},
        format="json",
    )
    assert t_res.status_code == 400


@pytest.mark.django_db
def test_bug_audit_log_own_only_scope_for_hr():
    """BUG-16: HR_ADMIN has audit.view OWN_ONLY and must NOT read other users' audit logs."""
    call_command("seed_rbac")
    _, sa = _make_user("sa2@audit.test", "9822000401", "SUPER_ADMIN")
    hr_client, hr = _make_user("hr2@audit.test", "9822000402", "HR_ADMIN")

    AuditLog.objects.create(actor_user=sa, action=AuditLog.Action.LOGIN, module="accounts")
    AuditLog.objects.create(actor_user=hr, action=AuditLog.Action.EXPORT, module="careers")

    res = hr_client.get("/api/audit/logs/")
    assert res.status_code == 200
    assert len(res.data) == 1
    assert res.data[0]["actor_email"] == "hr2@audit.test"


@pytest.mark.django_db
def test_bug_media_upload_rejects_fake_image_and_unprivileged_roles():
    """BUG-04: Media upload must verify real image bytes and require CMS/media permission."""
    call_command("seed_rbac")
    rec_client, _ = _make_user("rec2@audit.test", "9822000501", "RECEPTIONIST")
    cm_client, _ = _make_user("cm3@audit.test", "9822000502", "CONTENT_MANAGER")

    fake_png = SimpleUploadedFile("shell.png", b"not-a-real-image-php-payload", content_type="image/png")
    assert rec_client.post("/api/core/upload/", {"file": fake_png}, format="multipart").status_code == 403

    fake_png2 = SimpleUploadedFile("shell.png", b"not-a-real-image-php-payload", content_type="image/png")
    assert cm_client.post("/api/core/upload/", {"file": fake_png2}, format="multipart").status_code == 400


@pytest.mark.django_db
def test_bug_booking_outside_schedule_and_invalid_mobile_blocked():
    """BUG-15 & BUG-19: Cannot book on unscheduled day when doctor has schedules, nor with invalid mobile."""
    call_command("seed_rbac")
    dept = Department.objects.create(name="Pediatrics", is_published=True)
    doc = Doctor.objects.create(full_name="Dr Sched", department=dept, is_published=True)
    tomorrow = timezone.localdate() + timedelta(days=1)
    unscheduled_day = tomorrow + timedelta(days=1)
    DoctorSchedule.objects.create(doctor=doc, weekday=tomorrow.weekday(), start_time=time(9, 0), end_time=time(11, 0), slot_duration_minutes=30)

    pub = APIClient()
    # Invalid mobile rejected
    bad_mob = pub.post(
        "/api/hospital/public/appointments/book/",
        {
            "patient_name": "Test",
            "mobile": "abc-invalid",
            "department": str(dept.id),
            "doctor": str(doc.id),
            "appointment_date": str(tomorrow),
            "appointment_time": "09:00:00",
            "consent_granted": True,
        },
        format="json",
    )
    assert bad_mob.status_code == 400

    # Unscheduled day rejected
    off_day = pub.post(
        "/api/hospital/public/appointments/book/",
        {
            "patient_name": "Test",
            "mobile": "9876543210",
            "department": str(dept.id),
            "doctor": str(doc.id),
            "appointment_date": str(unscheduled_day),
            "appointment_time": "09:00:00",
            "consent_granted": True,
        },
        format="json",
    )
    assert off_day.status_code == 400


@pytest.mark.django_db
def test_bug_super_admin_escalation_blocked():
    """BUG-17: Non-superuser with users.manage cannot assign SUPER_ADMIN or disable a superuser."""
    call_command("seed_rbac")
    sa = User.objects.create_superuser("root@audit.test", "9822000600", "Root SA", "StrongPassword!123")
    ha_client, _ = _make_user("ha2@audit.test", "9822000601", "HOSPITAL_ADMIN")

    esc = ha_client.post(
        "/api/auth/staff/users/",
        {
            "email": "evil@audit.test",
            "mobile": "9822000602",
            "full_name": "Evil Admin",
            "password": "StrongPassword!123",
            "role_codes": ["SUPER_ADMIN"],
        },
        format="json",
    )
    assert esc.status_code == 403

    mod_sa = ha_client.patch(f"/api/auth/staff/users/{sa.id}/", {"is_active": False}, format="json")
    assert mod_sa.status_code == 403


@pytest.mark.django_db
def test_bug_dangerous_url_schemes_rejected():
    """BUG-08: Reject javascript: / data: URLs in CMS URL fields."""
    call_command("seed_rbac")
    sa_client, _ = _make_user("sa3@audit.test", "9822000701", "SUPER_ADMIN")
    res = sa_client.post(
        "/api/hospital/admin/facilities/",
        {"name": "XSS Fac", "facility_type": "ICU", "image_url": "javascript:alert(1)"},
        format="json",
    )
    assert res.status_code == 400

    res2 = sa_client.post(
        "/api/seo/redirects/",
        {"source_path": "/bad", "target_path": "javascript:alert(1)", "status_code": 301},
        format="json",
    )
    assert res2.status_code == 400


@pytest.mark.django_db
def test_otp_cooldown_jwt_refresh_and_logout_revocation():
    """BUG-09 & BUG-10: Cooldown on OTP resend + JWT refresh + logout session revocation."""
    call_command("seed_rbac")
    user = User.objects.create_user("cm4@audit.test", "9822000801", "CM4", "StrongPassword!123")
    UserRole.objects.create(user=user, role=Role.objects.get(code="CONTENT_MANAGER"), is_primary=True)

    c = APIClient()
    login = c.post(
        "/api/auth/staff/login/password/",
        {"email": "cm4@audit.test", "mobile": "9822000801", "password": "StrongPassword!123"},
        format="json",
    )
    assert login.status_code == 200
    assert login.data["mfa_required"] is True

    verified = c.post(
        "/api/auth/staff/login/otp/verify/",
        {
            "challenge_group_id": login.data["challenge_group_id"],
            "email_otp": login.data["dev_otp_codes"]["email"],
            "mobile_otp": login.data["dev_otp_codes"]["sms"],
        },
        format="json",
    )
    assert verified.status_code == 200

    login = c.post(
        "/api/auth/staff/login/password/",
        {"email": "cm4@audit.test", "mobile": "9822000801", "password": "StrongPassword!123"},
        format="json",
    )
    assert login.status_code == 200
    assert "mfa_required" not in login.data
    access = login.data["access"]
    refresh = login.data["refresh"]

    # Refresh works before logout
    ref_ok = c.post("/api/auth/staff/token/refresh/", {"refresh": refresh}, format="json")
    assert ref_ok.status_code == 200
    assert "access" in ref_ok.data

    # Logout revokes session
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert c.post("/api/auth/staff/logout/", {"refresh": refresh}, format="json").status_code == 200

    # Refresh rejected after logout
    ref_after = APIClient().post("/api/auth/staff/token/refresh/", {"refresh": refresh}, format="json")
    assert ref_after.status_code == 401

    # Revoked access token rejected
    assert c.get("/api/auth/staff/me/").status_code == 401

    # Second immediate OTP request blocked by cooldown
    otp1 = APIClient().post(
        "/api/auth/staff/login/otp/request/",
        {"email": "cm4@audit.test", "mobile": "9822000801", "channel": "BOTH"},
        format="json",
    )
    assert otp1.status_code == 200
    otp2 = APIClient().post(
        "/api/auth/staff/login/otp/request/",
        {"email": "cm4@audit.test", "mobile": "9822000801", "channel": "BOTH"},
        format="json",
    )
    assert otp2.status_code == 429


@pytest.mark.django_db
def test_csv_exports_injection_safe():
    """CSV formula injection neutralization across all 3 export endpoints."""
    call_command("seed_rbac")
    sa_client, _ = _make_user("sa4@audit.test", "9822000901", "SUPER_ADMIN")
    dept = Department.objects.create(name="General", is_published=True)
    doc = Doctor.objects.create(full_name="Dr CSV", department=dept, is_published=True)
    Appointment.objects.create(
        patient_name="=cmd|' /C calc'!A0",
        mobile="9876543210",
        department=dept,
        doctor=doc,
        appointment_date=timezone.localdate() + timedelta(days=1),
        appointment_time=time(10, 0),
        consent_granted=True,
    )
    Enquiry.objects.create(full_name="@SUM(1+1)", mobile="9876543211", message="+1+2", consent_granted=True)
    pkg = HealthPackage.objects.create(name="Basic", code="CSV01", is_verified=True, is_published=True)
    PackageEnquiry.objects.create(package=pkg, patient_name="-1+1", mobile="9876543212", consent_granted=True)

    for url, needle in [
        ("/api/hospital/admin/appointments/export/", "'=cmd"),
        ("/api/hospital/admin/enquiries/export/", "'@SUM"),
        ("/api/hospital/admin/package-enquiries/export/", "'-1+1"),
    ]:
        res = sa_client.get(url)
        assert res.status_code == 200
        assert "text/csv" in res["Content-Type"]
        assert needle in res.content.decode("utf-8")


@pytest.mark.django_db
def test_sqli_and_xss_payload_safety():
    call_command("seed_rbac")
    pub = APIClient()
    sqli = "' OR 1=1 --"
    xss = "<script>alert('xss')</script>"
    assert pub.get(f"/api/hospital/public/doctors/?search={sqli}").status_code == 200
    assert pub.get(f"/api/hospital/public/blog/?search={xss}").status_code == 200
    enq = pub.post(
        "/api/hospital/public/enquiries/submit/",
        {"full_name": xss, "mobile": "9876543210", "message": sqli, "consent_granted": True},
        format="json",
    )
    assert enq.status_code == 201
    # Verify stored safely as literal text (no SQL errors)
    saved = Enquiry.objects.get(reference_number=enq.data["reference_number"])
    assert saved.message == sqli
