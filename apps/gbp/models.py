from django.db import models

from apps.core.models import TimeStampedUUIDModel


class GBPLocationProfile(TimeStampedUUIDModel):
    """Google Business Profile master sync record (Dual-Mode: Manual QR + Future OAuth API)."""

    business_name = models.CharField(max_length=150, default="Suyog Hospital")
    google_place_id = models.CharField(max_length=150, blank=True, default="")
    primary_category = models.CharField(max_length=120, default="Hospital")
    review_link = models.URLField(max_length=500, blank=True, default="")
    api_sync_enabled = models.BooleanField(default=False)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "gbp_location_profile"


class GBPPost(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SCHEDULED = "SCHEDULED", "Scheduled"
        PUBLISHED = "PUBLISHED", "Published"

    title = models.CharField(max_length=150)
    summary = models.TextField()
    cta_url = models.URLField(max_length=500, blank=True, default="")
    scheduled_for = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    class Meta:
        db_table = "gbp_post"
        ordering = ["-created_at"]


class CitationDirectory(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUBMITTED = "SUBMITTED", "Submitted"
        VERIFIED = "VERIFIED", "Verified"
        MISMATCH = "MISMATCH", "NAP Mismatch"

    directory_name = models.CharField(max_length=100, unique=True)
    listing_url = models.URLField(max_length=500, blank=True, default="")
    nap_consistent = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "gbp_citation_directory"
        ordering = ["directory_name"]
