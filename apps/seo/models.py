from django.db import models

from apps.core.models import TimeStampedUUIDModel


class SEOMetadata(TimeStampedUUIDModel):
    """Per-route SEO metadata injected server-side into React Vite index.html."""

    path = models.CharField(max_length=255, unique=True, db_index=True)
    title = models.CharField(max_length=120)
    description = models.CharField(max_length=320, blank=True, default="")
    canonical_url = models.URLField(max_length=500, blank=True, default="")
    focus_keyword = models.CharField(max_length=120, blank=True, default="")
    og_image_url = models.URLField(max_length=500, blank=True, default="")
    robots_index = models.BooleanField(default=True)
    robots_follow = models.BooleanField(default=True)
    json_ld_extra = models.JSONField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "seo_metadata"
        ordering = ["path"]

    def __str__(self):
        return f"{self.path} — {self.title}"


class RedirectRule(TimeStampedUUIDModel):
    """Admin-managed 301/302 redirect rules to eliminate broken links after slug edits."""

    source_path = models.CharField(max_length=255, unique=True, db_index=True)
    target_path = models.CharField(max_length=500)
    status_code = models.PositiveSmallIntegerField(choices=[(301, "Permanent (301)"), (302, "Temporary (302)")], default=301)
    hits = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "seo_redirect_rule"

    def __str__(self):
        return f"{self.source_path} -> {self.target_path} ({self.status_code})"
