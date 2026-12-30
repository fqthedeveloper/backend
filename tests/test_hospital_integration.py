from datetime import date, time, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User, UserRole
from apps.audit.models import AuditLog
from apps.audit.views import AuditLogSerializer
from apps.core.models import ConsentRecord, SiteSettings
from apps.hospital.models import (
    Achievement,
    Department,
    Doctor,
    DoctorBlockedDate,
    DoctorSchedule,
    Facility,
    HealthPackage,
    JobVacancy,
    Testimonial,
)


def _staff_client(email: str, mobile: str, role_code: str) -> tuple[APIClient, User]:
    user = User.objects.create_user(
        email=email,
        mobile=mobile,
        full_name=role_code,
        password="StrongPassword!123",
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code=role_code), is_primary=True)
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
def test_content_integrity_hides_unverified_and_private_fields():
    call_command("seed_rbac")
    call_command("seed_taxonomy")

    pub = APIClient()
    res = pub.get("/api/core/settings/")
    assert res.status_code == 200
    assert res.data["figures_verified"] is False
    assert res.data["infrastructure_figures"] is None

    # Create unverified/draft entities
    Department.objects.create(name="Draft Dept", is_published=False)
    Facility.objects.create(name="Draft ICU", facility_type="ICU", capacity_label="12 Beds", capacity_verified=False, is_published=True)
    Achievement.objects.create(title="Unverified Award", is_verified=False, is_published=True)
    HealthPackage.objects.create(name="Hidden Pkg", code="HP01", is_verified=False, is_published=True)

    assert pub.get("/api/hospital/public/departments/").data == []
    facs = pub.get("/api/hospital/public/facilities/").data
    assert len(facs) == 1
    assert facs[0]["display_capacity"] == ""  # hidden until verified!
    assert pub.get("/api/hospital/public/achievements/").data == []
    assert pub.get("/api/hospital/public/health-packages/").data == []

    # Verify site figures via admin settings API
    admin_client, _ = _staff_client("super@suyog.test", "9822000001", "SUPER_ADMIN")
    patch_res = admin_client.patch("/api/core/settings/manage/", {"figures_verified": True}, format="json")
    assert patch_res.status_code == 200
    pub_after = pub.get("/api/core/settings/")
    assert pub_after.data["infrastructure_figures"]["total_beds"] == 75
    assert pub_after.data["infrastructure_figures"]["nicu_beds"] == 35

    # Testimonial moderation & privacy
    sub = pub.post(
        "/api/hospital/public/testimonials/submit/",
        {
            "display_name": "Patient A",
            "contact_info": "9999888877",
            "category": "General Patient Feedback",
            "rating": 5,
            "message": "Kind and prompt nursing care.",
            "consent_publish": True,
        },
        format="json",
    )
    assert sub.status_code == 201
    assert pub.get("/api/hospital/public/testimonials/").data == []

    t_id = sub.data["id"]
    content_client, _ = _staff_client("cm@suyog.test", "9822000002", "CONTENT_MANAGER")
    deny_pub = content_client.patch(f"/api/hospital/admin/testimonials/{t_id}/", {"status": "APPROVED"}, format="json")
    assert deny_pub.status_code == 400

    approve = admin_client.patch(f"/api/hospital/admin/testimonials/{t_id}/", {"status": "APPROVED"}, format="json")
    assert approve.status_code == 200
    public_list = pub.get("/api/hospital/public/testimonials/").data
    assert len(public_list) == 1
    assert "contact_info" not in public_list[0]


@pytest.mark.django_db
def test_appointment_slots_double_booking_prevention_and_tracking():
    call_command("seed_rbac")
    dept = Department.objects.create(name="General Medicine", is_published=True, is_active=True)
    doc = Doctor.objects.create(full_name="Dr Test Consultant", department=dept, is_published=True, is_active=True)

    # Pick tomorrow
    tomorrow = timezone.localdate() + timedelta(days=1)
    DoctorSchedule.objects.create(
        doctor=doc,
        weekday=tomorrow.weekday(),
        start_time=time(10, 0),
        end_time=time(12, 0),
        slot_duration_minutes=30,
        max_bookings_per_day=10,
        break_start=time(11, 0),
        break_end=time(11, 30),
        is_active=True,
    )

    pub = APIClient()
    slots_res = pub.get(f"/api/hospital/public/doctors/{doc.slug}/slots/?date={tomorrow}")
    assert slots_res.status_code == 200
    slot_times = [s["time"] for s in slots_res.data["slots"]]
    assert "10:00" in slot_times
    assert "11:00" not in slot_times  # break excluded

    # Book 10:00 slot
    payload = {
        "patient_name": "Rohan Patil",
        "mobile": "9876501234",
        "department": str(dept.id),
        "doctor": str(doc.id),
        "appointment_date": str(tomorrow),
        "appointment_time": "10:00:00",
        "reason": "Routine consultation",
        "consent_granted": True,
    }
    booked = pub.post("/api/hospital/public/appointments/book/", payload, format="json")
    assert booked.status_code == 201
    ref = booked.data["reference_number"]
    assert ref.startswith("SUY-")
    assert ConsentRecord.objects.filter(subject_ref=ref, consent_type=ConsentRecord.ConsentType.APPOINTMENT).exists()

    # Double-booking same slot must fail with 409 Conflict
    dup = pub.post("/api/hospital/public/appointments/book/", payload, format="json")
    assert dup.status_code == 409

    # Track works with right mobile, rejects wrong mobile
    track_ok = pub.get(f"/api/hospital/public/appointments/track/?ref={ref}&mobile=9876501234")
    assert track_ok.status_code == 200
    assert track_ok.data["patient_name"] == "Rohan Patil"

    track_bad = pub.get(f"/api/hospital/public/appointments/track/?ref={ref}&mobile=1111111111")
    assert track_bad.status_code == 404

    # Blocked date removes slots
    day_after = tomorrow + timedelta(days=7)
    DoctorBlockedDate.objects.create(doctor=doc, blocked_date=day_after, reason="Conference")
    blocked_res = pub.get(f"/api/hospital/public/doctors/{doc.slug}/slots/?date={day_after}")
    assert blocked_res.data["blocked"] is True
    assert blocked_res.data["slots"] == []


@pytest.mark.django_db
def test_career_private_resume_vault_and_rbac():
    call_command("seed_rbac")
    vacancy = JobVacancy.objects.create(title="ICU Nurse", status=JobVacancy.Status.OPEN)

    pub = APIClient()
    resume_file = SimpleUploadedFile("candidate.pdf", b"%PDF-1.4 fake pdf", content_type="application/pdf")
    apply_res = pub.post(
        "/api/hospital/public/careers/apply/",
        {
            "vacancy": str(vacancy.id),
            "candidate_name": "Nurse Candidate",
            "mobile": "9822112233",
            "email": "nurse@example.com",
            "consent_granted": "true",
            "resume": resume_file,
        },
        format="multipart",
    )
    assert apply_res.status_code == 201

    receptionist, _ = _staff_client("rec@suyog.test", "9822000010", "RECEPTIONIST")
    assert receptionist.get("/api/hospital/admin/careers/applications/").status_code == 403

    hr, _ = _staff_client("hr@suyog.test", "9822000011", "HR_ADMIN")
    apps_list = hr.get("/api/hospital/admin/careers/applications/").data
    assert len(apps_list) == 1
    app_id = apps_list[0]["id"]
    dl = hr.get(f"/api/hospital/admin/careers/applications/{app_id}/resume/")
    assert dl.status_code == 200
    assert AuditLog.objects.filter(module="careers", action=AuditLog.Action.EXPORT).exists()


@pytest.mark.django_db
def test_patient_portal_realm_isolation_and_sitemap():
    call_command("seed_rbac")
    pub = APIClient()
    st = pub.get("/api/patient-portal/status/")
    assert st.status_code == 200
    assert st.data["hims_connected"] is False

    reg = pub.post(
        "/api/patient-portal/register/",
        {
            "full_name": "Test Patient",
            "email": "patient@example.com",
            "mobile": "9876543299",
            "password": "StrongPassword!123",
            "consent_granted": True,
            "hims_uhid": "SH-REG-1001",
        },
        format="json",
    )
    assert reg.status_code == 201
    assert reg.data["patient"]["hims_links"][0]["hims_uhid"] == "SH-REG-1001"
    assert reg.data["patient"]["hims_links"][0]["verification_status"] == "PENDING"

    patient_audit = AuditLog.objects.filter(actor_patient_id=reg.data["patient"]["id"]).first()
    assert patient_audit is not None
    audit_data = AuditLogSerializer(patient_audit).data
    assert audit_data["actor_patient_name"] == "Test Patient"
    assert audit_data["actor_patient_email"] == "patient@example.com"
    p_token = reg.data["access"]

    # First password login requires one-time Email + SMS verification.
    first_login = pub.post(
        "/api/patient-portal/login/password/",
        {"email": "patient@example.com", "mobile": "9876543299", "password": "StrongPassword!123"},
        format="json",
    )
    assert first_login.status_code == 200
    assert first_login.data["mfa_required"] is True

    verified = pub.post(
        "/api/patient-portal/login/otp/verify/",
        {
            "challenge_group_id": first_login.data["challenge_group_id"],
            "email_otp": first_login.data["dev_otp_codes"]["email"],
            "mobile_otp": first_login.data["dev_otp_codes"]["sms"],
        },
        format="json",
    )
    assert verified.status_code == 200
    assert AuditLog.objects.filter(
        actor_patient_id=reg.data["patient"]["id"],
        action=AuditLog.Action.LOGIN,
        module="patient_portal",
    ).exists()

    # Subsequent password login succeeds without OTP.
    next_login = pub.post(
        "/api/patient-portal/login/password/",
        {"email": "patient@example.com", "mobile": "9876543299", "password": "StrongPassword!123"},
        format="json",
    )
    assert next_login.status_code == 200
    assert "access" in next_login.data
    assert "mfa_required" not in next_login.data

    # Patient token works on patient endpoint
    p_client = APIClient()
    p_client.credentials(HTTP_AUTHORIZATION=f"Bearer {p_token}")
    assert p_client.get("/api/patient-portal/me/").status_code == 200

    # Patient token MUST be rejected on staff endpoints
    assert p_client.get("/api/auth/staff/me/").status_code == 401
    assert p_client.get("/api/core/dashboard/").status_code == 401

    # UHID link request succeeds as PENDING
    link = p_client.post("/api/patient-portal/hims-link/", {"hims_uhid": "SH-1001"}, format="json")
    assert link.status_code == 201
    assert link.data["verification_status"] == "PENDING"

    # Dynamic sitemap includes published department
    Department.objects.create(name="Cardiology", is_published=True, is_active=True)
    sm = pub.get("/sitemap.xml").content.decode()
    assert "/departments/cardiology" in sm


@pytest.mark.django_db
def test_reception_patient_admin_hims_verification_and_discharge():
    call_command("seed_rbac")
    rec_client, _ = _staff_client("rec-patient@audit.test", "9822000811", "RECEPTIONIST")
    hospital_client, _ = _staff_client("ha-patient@audit.test", "9822000812", "HOSPITAL_ADMIN")
    super_client, _ = _staff_client("sa-patient@audit.test", "9822000813", "SUPER_ADMIN")

    created = rec_client.post(
        "/api/patient-portal/admin/patients/",
        {
            "full_name": "Admin Created Patient",
            "email": "admin-created@example.com",
            "mobile": "9822000814",
            "password": "StrongPassword!123",
            "gender": "Female",
        },
        format="json",
    )
    assert created.status_code == 201
    patient_id = created.data["id"]
    assert created.data["hims_links"]
    assert created.data["hims_links"][0]["verification_status"] == "VERIFIED"

    updated = rec_client.patch(
        f"/api/patient-portal/admin/patients/{patient_id}/",
        {"full_name": "Updated Patient Name", "gender": "Other"},
        format="json",
    )
    assert updated.status_code == 200
    assert updated.data["full_name"] == "Updated Patient Name"

    manual_link = rec_client.post(
        "/api/patient-portal/admin/hims-links/",
        {
            "patient_account": patient_id,
            "hims_uhid": "SH-MANUAL-1001",
            "verification_status": "VERIFIED",
        },
        format="json",
    )
    assert manual_link.status_code == 201
    assert manual_link.data["verification_status"] == "VERIFIED"

    pending = APIClient().post(
        "/api/patient-portal/register/",
        {
            "full_name": "Pending UHID Patient",
            "email": "pending-uhid@example.com",
            "mobile": "9822000815",
            "password": "StrongPassword!123",
            "consent_granted": True,
            "hims_uhid": "SH-PENDING-1001",
        },
        format="json",
    )
    assert pending.status_code == 201
    pending_link_id = pending.data["patient"]["hims_links"][0]["id"]

    verify = rec_client.patch(
        f"/api/patient-portal/admin/hims-links/{pending_link_id}/",
        {"verification_status": "VERIFIED"},
        format="json",
    )
    assert verify.status_code == 200
    assert verify.data["verification_status"] == "VERIFIED"

    pending_discharge = rec_client.post(
        "/api/patient-portal/admin/discharges/",
        {
            "patient_account": pending.data["patient"]["id"],
            "hims_uhid": "SH-PENDING-1001",
            "discharge_date": "2026-12-27",
            "discharge_type": "Normal",
            "summary": "Final discharge instructions.",
            "status": "FINAL",
        },
        format="json",
    )
    assert pending_discharge.status_code == 201

    patient_client = APIClient()
    patient_client.credentials(HTTP_AUTHORIZATION=f"Bearer {pending.data['access']}")
    patient_discharges = patient_client.get("/api/patient-portal/discharges/")
    assert patient_discharges.status_code == 200
    assert patient_discharges.data[0]["hims_uhid"] == "SH-PENDING-1001"

    discharge = rec_client.post(
        "/api/patient-portal/admin/discharges/",
        {
            "patient_account": patient_id,
            "hims_uhid": "SH-MANUAL-1001",
            "discharge_date": "2026-12-28",
            "discharge_type": "Normal",
            "summary": "Patient discharged with follow-up instructions.",
            "status": "FINAL",
        },
        format="json",
    )
    assert discharge.status_code == 201

    assert hospital_client.get("/api/patient-portal/admin/patients/").status_code == 200
    assert super_client.get("/api/patient-portal/admin/patients/").status_code == 200
