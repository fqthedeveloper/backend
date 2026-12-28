import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserPermissionOverride, UserRole
from apps.audit.models import AuditLog


@pytest.mark.django_db
def test_health_and_seo_shell():
    client = APIClient()
    res = client.get("/api/health/")
    assert res.status_code == 200
    assert res.json()["django_version"].startswith("6.")
    assert res.json()["language"] == "en-IN"
    assert res.json()["auth_policy"]["require_both_identifiers"] is True

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap:" in robots.content.decode()

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "<urlset" in sitemap.content.decode()

    shell = client.get("/doctors")
    assert shell.status_code == 200
    body = shell.content.decode()
    assert "application/ld+json" in body
    assert "Suyog Hospital" in body


@pytest.mark.django_db
def test_rbac_seed_and_deny_override():
    call_command("seed_rbac")
    assert Role.objects.count() == 6
    assert Permission.objects.count() >= 30

    user = User.objects.create_user(
        email="reception@suyog.test",
        mobile="9876543210",
        full_name="Test Receptionist",
        password="StrongPassword!123",
    )
    role = Role.objects.get(code="RECEPTIONIST")
    UserRole.objects.create(user=user, role=role, is_primary=True)

    perms = user.get_effective_permissions()
    assert "appointments.manage" in perms
    assert "careers.resume_download" not in perms
    assert "users.view" not in perms

    # Explicit DENY override must win over role grant
    ap_perm = Permission.objects.get(code="appointments.manage")
    UserPermissionOverride.objects.create(
        user=user,
        permission=ap_perm,
        effect=UserPermissionOverride.Effect.DENY,
        reason="Temporary restriction",
    )
    assert "appointments.manage" not in user.get_effective_permissions()


@pytest.mark.django_db
def test_dual_identifier_password_and_otp_login():
    call_command("seed_rbac")
    user = User.objects.create_user(
        email="content@suyog.test",
        mobile="9822001122",
        full_name="Content Manager",
        password="StrongPassword!123",
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="CONTENT_MANAGER"), is_primary=True)

    client = APIClient()

    # Wrong mobile rejected even with valid email & password
    bad = client.post(
        "/api/auth/staff/login/password/",
        {"email": "content@suyog.test", "mobile": "9999999999", "password": "StrongPassword!123"},
        format="json",
    )
    assert bad.status_code == 401

    # First-time password login requires both email and mobile verification.
    first_login = client.post(
        "/api/auth/staff/login/password/",
        {"email": "content@suyog.test", "mobile": "9822001122", "password": "StrongPassword!123"},
        format="json",
    )
    assert first_login.status_code == 200
    assert first_login.data["mfa_required"] is True
    group_id = first_login.data["challenge_group_id"]
    dev_codes = first_login.data["dev_otp_codes"]

    # Verify both identifiers once.
    otp_verify = client.post(
        "/api/auth/staff/login/otp/verify/",
        {
            "challenge_group_id": group_id,
            "email_otp": dev_codes["email"],
            "mobile_otp": dev_codes["sms"],
        },
        format="json",
    )
    assert otp_verify.status_code == 200
    assert "access" in otp_verify.data

    # Subsequent password login succeeds without OTP.
    ok = client.post(
        "/api/auth/staff/login/password/",
        {"email": "content@suyog.test", "mobile": "9822001122", "password": "StrongPassword!123"},
        format="json",
    )
    assert ok.status_code == 200
    assert "access" in ok.data
    assert "mfa_required" not in ok.data

    # Reusing consumed OTP fails
    reuse = client.post(
        "/api/auth/staff/login/otp/verify/",
        {
            "challenge_group_id": group_id,
            "email_otp": dev_codes["email"],
            "mobile_otp": dev_codes["sms"],
        },
        format="json",
    )
    assert reuse.status_code == 400


@pytest.mark.django_db
def test_privileged_role_does_not_require_repeated_mfa():
    call_command("seed_rbac")
    admin = User.objects.create_user(
        email="admin@suyog.test",
        mobile="9822009999",
        full_name="Hospital Admin",
        password="StrongPassword!123",
        is_email_verified=True,
        is_mobile_verified=True,
    )
    UserRole.objects.create(user=admin, role=Role.objects.get(code="HOSPITAL_ADMIN"), is_primary=True)

    client = APIClient()
    res = client.post(
        "/api/auth/staff/login/password/",
        {"email": "admin@suyog.test", "mobile": "9822009999", "password": "StrongPassword!123"},
        format="json",
    )
    assert res.status_code == 200
    assert "access" in res.data
    assert "mfa_required" not in res.data


@pytest.mark.django_db
def test_wrong_password_requests_otp_and_resets_failure_count():
    call_command("seed_rbac")
    user = User.objects.create_user(
        email="reception@suyog.test",
        mobile="9822003344",
        full_name="Receptionist",
        password="StrongPassword!123",
        is_email_verified=True,
        is_mobile_verified=True,
    )
    UserRole.objects.create(user=user, role=Role.objects.get(code="RECEPTIONIST"), is_primary=True)

    client = APIClient()
    wrong = client.post(
        "/api/auth/staff/login/password/",
        {"email": "reception@suyog.test", "mobile": "9822003344", "password": "WrongPassword!123"},
        format="json",
    )
    assert wrong.status_code == 200
    assert wrong.data["mfa_required"] is True

    verify = client.post(
        "/api/auth/staff/login/otp/verify/",
        {
            "challenge_group_id": wrong.data["challenge_group_id"],
            "email_otp": wrong.data["dev_otp_codes"]["email"],
            "mobile_otp": wrong.data["dev_otp_codes"]["sms"],
        },
        format="json",
    )
    assert verify.status_code == 200

    user.refresh_from_db()
    assert user.failed_login_count == 0
    assert user.locked_until is None


@pytest.mark.django_db
def test_audit_log_immutable_and_redacted():
    entry = AuditLog.objects.create(
        action=AuditLog.Action.LOGIN_FAILED,
        module="accounts",
        after_state={"password": "secret-password", "email_otp": "123456", "reason": "bad"},
    )
    assert entry.after_state["password"] == "[REDACTED]"
    assert entry.after_state["email_otp"] == "[REDACTED]"
    assert entry.after_state["reason"] == "bad"
    with pytest.raises(ValueError):
        entry.delete()
    with pytest.raises(ValueError):
        entry.module = "tampered"
        entry.save()
