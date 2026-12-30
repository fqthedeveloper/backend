import re

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedUUIDModel


def normalize_indian_mobile(raw: str) -> str:
    """Normalize mobile number into E.164 format (+91XXXXXXXXXX when 10 digits)."""
    cleaned = re.sub(r"[\s\-()]", "", (raw or "").strip())
    if re.fullmatch(r"[6-9]\d{9}", cleaned):
        return f"+91{cleaned}"
    if re.fullmatch(r"\+?[1-9]\d{9,14}", cleaned):
        return cleaned if cleaned.startswith("+") else f"+{cleaned}"
    raise ValidationError("Enter a valid mobile number (e.g. +919876543210 or 10-digit Indian mobile).")


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, mobile, full_name="", password=None, **extra_fields):
        if not email:
            raise ValueError("Email is required.")
        if not mobile:
            raise ValueError("Mobile number is required.")
        email = self.normalize_email(email).lower()
        mobile = normalize_indian_mobile(mobile)
        user = self.model(email=email, mobile=mobile, full_name=full_name, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, mobile, full_name="Super Administrator", password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_email_verified", True)
        extra_fields.setdefault("is_mobile_verified", True)
        extra_fields.setdefault("mfa_enabled", True)
        extra_fields.setdefault("account_type", User.AccountType.SYSTEM)
        if not password:
            raise ValueError("Superuser must have a password.")
        return self.create_user(email=email, mobile=mobile, full_name=full_name, password=password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedUUIDModel):
    """Hospital Staff / System account. Both Email AND Mobile Number are required & unique."""

    class AccountType(models.TextChoices):
        STAFF = "STAFF", "Hospital Staff"
        SYSTEM = "SYSTEM", "System / Super Admin"

    class OTPDeliveryPolicy(models.TextChoices):
        SINGLE = "SINGLE", "Single Channel (Email or SMS)"
        BOTH = "BOTH_EMAIL_AND_SMS", "Both Email and SMS OTP"

    email = models.EmailField(unique=True, db_index=True)
    mobile = models.CharField(max_length=16, unique=True, db_index=True)
    is_email_verified = models.BooleanField(default=False)
    is_mobile_verified = models.BooleanField(default=False)

    full_name = models.CharField(max_length=150, blank=True, default="")
    profile_photo_url = models.CharField(max_length=500, blank=True, default="")
    account_type = models.CharField(max_length=16, choices=AccountType.choices, default=AccountType.STAFF)
    otp_delivery_policy = models.CharField(
        max_length=24,
        choices=OTPDeliveryPolicy.choices,
        default=OTPDeliveryPolicy.BOTH,
    )

    is_active = models.BooleanField(default=True)
    account_status_reason = models.CharField(max_length=500, blank=True, default="")
    account_status_changed_at = models.DateTimeField(null=True, blank=True)
    is_staff = models.BooleanField(default=False)  # Controls Django fallback /django-admin/
    mfa_enabled = models.BooleanField(default=False)

    failed_login_count = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_password_change = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["mobile", "full_name"]

    objects = UserManager()

    class Meta:
        db_table = "accounts_user"
        ordering = ["full_name", "email"]

    def __str__(self):
        return f"{self.full_name or self.email} ({self.email})"

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def get_active_roles(self):
        now = timezone.now()
        return (
            Role.objects.filter(
                is_active=True,
                user_assignments__user=self,
            )
            .filter(models.Q(user_assignments__expires_at__isnull=True) | models.Q(user_assignments__expires_at__gt=now))
            .distinct()
        )

    def get_effective_permissions(self) -> dict[str, str]:
        """Return {permission_code: scope} with explicit DENY-wins precedence."""
        now = timezone.now()
        if self.is_superuser:
            return {code: RolePermission.Scope.ALL for code in Permission.objects.values_list("code", flat=True)}

        active_role_ids = list(
            UserRole.objects.filter(user=self, role__is_active=True)
            .filter(models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=now))
            .values_list("role_id", flat=True)
        )

        scope_rank = {
            RolePermission.Scope.OWN_ONLY: 1,
            RolePermission.Scope.ASSIGNED_DEPT: 2,
            RolePermission.Scope.ALL: 3,
        }
        effective: dict[str, str] = {}

        for rp in RolePermission.objects.filter(role_id__in=active_role_ids).select_related("permission"):
            code = rp.permission.code
            if code not in effective or scope_rank[rp.scope] > scope_rank[effective[code]]:
                effective[code] = rp.scope

        overrides = (
            UserPermissionOverride.objects.filter(user=self)
            .filter(models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=now))
            .select_related("permission")
        )
        for ov in overrides:
            if ov.effect == UserPermissionOverride.Effect.ALLOW:
                effective.setdefault(ov.permission.code, RolePermission.Scope.ALL)
            elif ov.effect == UserPermissionOverride.Effect.DENY:
                effective.pop(ov.permission.code, None)

        return effective

    def requires_stepup_mfa(self) -> bool:
        if self.is_superuser or self.mfa_enabled:
            return True
        return self.get_active_roles().filter(
            code__in=["SUPER_ADMIN", "HOSPITAL_ADMIN", "HR_ADMIN"]
        ).exists()


class Role(TimeStampedUUIDModel):
    code = models.CharField(max_length=40, unique=True, db_index=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=255, blank=True, default="")
    is_system_role = models.BooleanField(default=False)
    hierarchy_level = models.PositiveSmallIntegerField(default=10)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "accounts_role"
        ordering = ["-hierarchy_level", "name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class Permission(TimeStampedUUIDModel):
    code = models.CharField(max_length=80, unique=True, db_index=True)
    module = models.CharField(max_length=50, db_index=True)
    action = models.CharField(max_length=30)
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        db_table = "accounts_permission"
        ordering = ["module", "action"]

    def __str__(self):
        return self.code


class RolePermission(TimeStampedUUIDModel):
    class Scope(models.TextChoices):
        ALL = "ALL", "All Records"
        ASSIGNED_DEPT = "ASSIGNED_DEPT", "Assigned Department Only"
        OWN_ONLY = "OWN_ONLY", "Own Records Only"

    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="role_mappings")
    scope = models.CharField(max_length=20, choices=Scope.choices, default=Scope.ALL)

    class Meta:
        db_table = "accounts_role_permission"
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uq_role_permission")
        ]


class UserRole(TimeStampedUUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="role_assignments")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="user_assignments")
    # SET_NULL avoids MSSQL multiple cascade path errors
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_roles",
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = "accounts_user_role"
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="uq_user_role")
        ]


class UserPermissionOverride(TimeStampedUUIDModel):
    class Effect(models.TextChoices):
        ALLOW = "ALLOW", "Explicit Allow"
        DENY = "DENY", "Explicit Deny"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="permission_overrides")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="user_overrides")
    effect = models.CharField(max_length=10, choices=Effect.choices)
    reason = models.CharField(max_length=255, blank=True, default="")
    granted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_overrides",
    )
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_user_permission_override"
        constraints = [
            models.UniqueConstraint(fields=["user", "permission"], name="uq_user_perm_override")
        ]


class UserDeptScope(TimeStampedUUIDModel):
    """Portable department scoping (department_id links to Departments module when added in Phase 1)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dept_scopes")
    department_slug = models.SlugField(max_length=100, db_index=True)
    can_view = models.BooleanField(default=True)
    can_manage = models.BooleanField(default=False)

    class Meta:
        db_table = "accounts_user_dept_scope"
        constraints = [
            models.UniqueConstraint(fields=["user", "department_slug"], name="uq_user_dept_scope")
        ]


class UserSession(TimeStampedUUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    refresh_jti = models.CharField(max_length=120, unique=True, db_index=True)
    device_label = models.CharField(max_length=160, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_user_session"
        ordering = ["-created_at"]


class OTPChallenge(TimeStampedUUIDModel):
    """Paired Email + SMS OTP challenge (portable SQLite & MSSQL)."""

    class Realm(models.TextChoices):
        STAFF = "STAFF", "Staff Realm"
        PATIENT = "PATIENT", "Patient Portal Realm"

    class Channel(models.TextChoices):
        EMAIL = "EMAIL", "Email OTP"
        SMS = "SMS", "SMS OTP"

    class Purpose(models.TextChoices):
        LOGIN = "LOGIN", "Passwordless OTP Login"
        DUAL_MFA = "DUAL_MFA", "Step-Up MFA Verification"
        VERIFY_EMAIL = "VERIFY_EMAIL", "Verify Email"
        VERIFY_MOBILE = "VERIFY_MOBILE", "Verify Mobile"
        VERIFY_PROFILE = "VERIFY_PROFILE", "Verify Profile Email and Mobile"
        RESET = "RESET", "Password Reset"

    challenge_group_id = models.UUIDField(db_index=True)
    realm = models.CharField(max_length=16, choices=Realm.choices, db_index=True)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    target_address = models.CharField(max_length=180, db_index=True)
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    code_hash = models.CharField(max_length=128)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_otp_challenge"
        ordering = ["-created_at"]
