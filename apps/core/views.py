import uuid
from pathlib import Path

import django
from django.conf import settings
from django.db import connection
from rest_framework import generics, permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasRBACPermission
from apps.audit.models import AuditLog
from apps.audit.services import log_audit

from .models import ConsentRecord, SiteSettings
from .serializers import (
    AdminSiteSettingsSerializer,
    ConsentRecordSerializer,
    PublicSiteSettingsSerializer,
)

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def health_check(request):
    """Health check endpoint verifying Django 6, database engine, and auth policy."""
    db_ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        db_ok = False

    return Response(
        {
            "status": "ok" if db_ok else "degraded",
            "service": "Suyog Hospital API",
            "django_version": django.get_version(),
            "database_engine": settings.DATABASES["default"]["ENGINE"],
            "language": "en-IN",
            "auth_policy": {
                "require_both_identifiers": settings.AUTH_REQUIRE_BOTH_IDENTIFIERS,
                "otp_mode": settings.AUTH_OTP_MODE,
            },
        },
        status=status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
    )


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def public_site_settings(request):
    site = SiteSettings.get_solo()
    return Response(PublicSiteSettingsSerializer(site).data)


class AdminSiteSettingsView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = "settings.manage"

    def get(self, request):
        site = SiteSettings.get_solo()
        return Response(AdminSiteSettingsSerializer(site).data)

    def patch(self, request):
        site = SiteSettings.get_solo()
        ser = AdminSiteSettingsSerializer(site, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="core",
            request=request,
            entity_type="SiteSettings",
            entity_id=str(site.pk),
            after_state={"figures_verified": site.figures_verified, "hospital_name": site.hospital_name},
        )
        return Response(ser.data)


class DashboardStatsView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = "dashboard.view"

    def get(self, request):
        from apps.hospital.models import (
            Achievement,
            Appointment,
            BlogArticle,
            Department,
            Doctor,
            Enquiry,
            Facility,
            GalleryItem,
            HealthPackage,
            JobApplication,
            JobVacancy,
            PackageEnquiry,
            Testimonial,
        )

        return Response(
            {
                "departments": Department.objects.filter(is_active=True).count(),
                "departments_published": Department.objects.filter(is_active=True, is_published=True).count(),
                "doctors": Doctor.objects.filter(is_active=True).count(),
                "doctors_published": Doctor.objects.filter(is_active=True, is_published=True).count(),
                "facilities_published": Facility.objects.filter(is_published=True).count(),
                "achievements_verified": Achievement.objects.filter(is_verified=True, is_published=True).count(),
                "appointments_total": Appointment.objects.count(),
                "appointments_pending": Appointment.objects.filter(status=Appointment.Status.PENDING).count(),
                "appointments_confirmed": Appointment.objects.filter(status=Appointment.Status.CONFIRMED).count(),
                "enquiries_new": Enquiry.objects.filter(status=Enquiry.Status.NEW).count(),
                "enquiries_total": Enquiry.objects.count(),
                "package_enquiries_new": PackageEnquiry.objects.filter(status=PackageEnquiry.Status.NEW).count(),
                "health_packages_published": HealthPackage.objects.filter(is_published=True, is_verified=True).count(),
                "testimonials_pending": Testimonial.objects.filter(status=Testimonial.Status.PENDING).count(),
                "testimonials_approved": Testimonial.objects.filter(status=Testimonial.Status.APPROVED).count(),
                "gallery_items": GalleryItem.objects.filter(is_published=True).count(),
                "blog_published": BlogArticle.objects.filter(status=BlogArticle.Status.PUBLISHED).count(),
                "blog_review": BlogArticle.objects.filter(status=BlogArticle.Status.REVIEW).count(),
                "vacancies_open": JobVacancy.objects.filter(status=JobVacancy.Status.OPEN).count(),
                "applications_new": JobApplication.objects.filter(status=JobApplication.Status.NEW).count(),
                "audit_logs_total": AuditLog.objects.count(),
            }
        )


class ConsentRecordListView(generics.ListAPIView):
    queryset = ConsentRecord.objects.all()[:200]
    serializer_class = ConsentRecordSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "audit.view"
    pagination_class = None


class StaffMediaUploadView(APIView):
    """Upload validated images (magic-byte verified via Pillow) to /media/uploads/."""

    permission_classes = [HasRBACPermission]
    required_permission = [
        "gallery.manage",
        "doctors.manage",
        "departments.manage",
        "facilities.manage",
        "achievements.draft",
        "achievements.approve",
        "packages.manage",
        "blog.draft",
        "blog.publish",
        "seo.manage",
        "settings.manage",
    ]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        from PIL import Image, UnidentifiedImageError

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"detail": "No file uploaded."}, status=status.HTTP_400_BAD_REQUEST)
        ext = Path(file_obj.name).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            return Response(
                {"detail": "Only PNG, JPG, JPEG, WEBP, or GIF images are allowed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if file_obj.size > MAX_IMAGE_BYTES:
            return Response({"detail": "Image file must be 5 MB or smaller."}, status=status.HTTP_400_BAD_REQUEST)

        # Verify actual image binary signature via Pillow to reject disguised payloads
        try:
            file_obj.seek(0)
            with Image.open(file_obj) as img:
                img.verify()
            file_obj.seek(0)
        except (UnidentifiedImageError, OSError, SyntaxError):
            return Response(
                {"detail": "Uploaded file is not a valid image."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        upload_dir = Path(settings.MEDIA_ROOT) / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}{ext}"
        with open(upload_dir / filename, "wb") as dest:
            for chunk in file_obj.chunks():
                dest.write(chunk)
        url = f"{settings.MEDIA_URL}uploads/{filename}"
        log_audit(
            action=AuditLog.Action.CREATE,
            module="media",
            request=request,
            after_state={"filename": filename, "size": file_obj.size},
        )
        return Response({"url": url, "filename": filename}, status=status.HTTP_201_CREATED)
