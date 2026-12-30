from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models

from apps.core.models import TimeStampedUUIDModel


class PatientAccount(TimeStampedUUIDModel):
    """Strictly isolated Patient Portal identity (Phase 5). Required unique Email + Mobile."""

    class Gender(models.TextChoices):
        MALE = "MALE", "Male"
        FEMALE = "FEMALE", "Female"
        TRANSGENDER = "TRANSGENDER", "Transgender"
        OTHER = "OTHER", "Other"
        NOT_DISCLOSED = "NOT_DISCLOSED", "Prefer not to say"

    email = models.EmailField(unique=True, db_index=True)
    mobile = models.CharField(max_length=16, unique=True, db_index=True)
    is_email_verified = models.BooleanField(default=False)
    is_mobile_verified = models.BooleanField(default=False)

    full_name = models.CharField(max_length=150)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, choices=Gender.choices, blank=True, default="")
    admitted_at = models.DateTimeField(null=True, blank=True)
    password_hash = models.CharField(max_length=255, blank=True, default="")
    is_active = models.BooleanField(default=True)
    failed_login_count = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "patient_portal_account"

    def set_password(self, raw_password: str):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return bool(self.password_hash) and check_password(raw_password, self.password_hash)

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False


class PatientHIMSLink(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Verification"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    patient_account = models.ForeignKey(PatientAccount, on_delete=models.CASCADE, related_name="hims_links")
    hims_uhid = models.CharField(max_length=64, unique=True, db_index=True)
    verification_status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_patient_links",
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "patient_portal_hims_link"


class PatientDischargeRecord(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        FINAL = "FINAL", "Final"

    patient_account = models.ForeignKey(
        PatientAccount,
        on_delete=models.CASCADE,
        related_name="discharge_records",
    )
    hims_uhid = models.CharField(max_length=64, db_index=True)
    discharge_date = models.DateField()
    discharge_time = models.TimeField(null=True, blank=True)
    discharge_type = models.CharField(max_length=80, blank=True, default="")
    summary = models.TextField(blank=True, default="")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_patient_discharges",
    )

    class Meta:
        db_table = "patient_portal_discharge_record"
        ordering = ["-discharge_date", "-created_at"]
