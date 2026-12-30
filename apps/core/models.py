import uuid

from django.db import models


class TimeStampedUUIDModel(models.Model):
    """Portable abstract base model for SQLite and Microsoft SQL Server."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SiteSettings(TimeStampedUUIDModel):
    """Master hospital NAP, emergency info, and infrastructure figures (singleton)."""

    hospital_name = models.CharField(max_length=150, default="Suyog Hospital")
    tagline = models.CharField(max_length=255, blank=True, default="")
    address_line = models.CharField(max_length=300, default="Panchavati, Nashik, Maharashtra")
    city = models.CharField(max_length=80, default="Nashik")
    state = models.CharField(max_length=80, default="Maharashtra")
    postal_code = models.CharField(max_length=12, blank=True, default="")
    reception_phone = models.CharField(max_length=20, blank=True, default="")
    emergency_phone = models.CharField(max_length=20, blank=True, default="")
    whatsapp_number = models.CharField(max_length=20, blank=True, default="")
    official_email = models.EmailField(blank=True, default="")
    hospital_image_url = models.URLField(max_length=600, blank=True, default="")
    google_maps_embed_url = models.URLField(max_length=600, blank=True, default="")
    google_review_url = models.URLField(max_length=500, blank=True, default="")
    working_hours_text = models.CharField(max_length=200, default="24x7 Emergency Services")

    # Draft planning figures from PDF Section 1.5 — must be verified by management before public display
    total_beds = models.PositiveIntegerField(default=75)
    nicu_beds = models.PositiveIntegerField(default=35)
    icu_beds = models.PositiveIntegerField(default=12)
    picu_beds = models.PositiveIntegerField(default=7)
    dialysis_units = models.PositiveIntegerField(default=2)
    figures_verified = models.BooleanField(default=False)

    notice_banner_text = models.CharField(max_length=300, blank=True, default="")
    notice_banner_active = models.BooleanField(default=False)

    class Meta:
        db_table = "core_site_settings"
        verbose_name = "Site Settings"
        verbose_name_plural = "Site Settings"

    def __str__(self):
        return self.hospital_name

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(hospital_name="Suyog Hospital")
        return obj


class ConsentRecord(TimeStampedUUIDModel):
    """DPDP Act 2023 immutable consent record across all forms & portals."""

    class ConsentType(models.TextChoices):
        APPOINTMENT = "APPT", "Appointment Booking"
        ENQUIRY = "ENQUIRY", "Contact / Admission Enquiry"
        CAREER = "CAREER", "Career Application"
        TESTIMONIAL_TEXT = "TESTIMONIAL_TEXT", "Testimonial Text Publication"
        TESTIMONIAL_MEDIA = "TESTIMONIAL_MEDIA", "Testimonial Photo/Video Publication"
        PORTAL = "PORTAL", "Patient Portal Registration"
        COOKIES = "COOKIES", "Analytics Cookies"

    subject_ref = models.CharField(max_length=128, db_index=True)
    consent_type = models.CharField(max_length=30, choices=ConsentType.choices, db_index=True)
    policy_version = models.CharField(max_length=20, default="v1.0")
    granted = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "core_consent_record"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.consent_type} ({'Granted' if self.granted else 'Withdrawn'})"
