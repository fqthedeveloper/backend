import csv
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import HasRBACPermission
from apps.audit.models import AuditLog
from apps.audit.services import get_client_ip, log_audit
from apps.core.models import ConsentRecord

from .models import (
    Achievement,
    Appointment,
    BlogArticle,
    BlogCategory,
    Department,
    Doctor,
    DoctorAvailabilityRequest,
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
from .serializers import (
    AchievementAdminSerializer,
    AchievementPublicSerializer,
    AppointmentAdminSerializer,
    AppointmentPublicCreateSerializer,
    AppointmentPublicSummarySerializer,
    BlogArticleAdminSerializer,
    BlogArticlePublicSerializer,
    BlogCategorySerializer,
    DepartmentAdminSerializer,
    DepartmentPublicSerializer,
    DoctorAdminSerializer,
    DoctorAvailabilityRequestSerializer,
    DoctorBlockedDateSerializer,
    DoctorPublicSerializer,
    DoctorScheduleSerializer,
    EnquiryAdminSerializer,
    EnquiryPublicCreateSerializer,
    FacilityAdminSerializer,
    FacilityPublicSerializer,
    GalleryCategorySerializer,
    GalleryItemSerializer,
    HealthPackageAdminSerializer,
    HealthPackagePublicSerializer,
    InsuranceProviderAdminSerializer,
    InsuranceProviderPublicSerializer,
    JobApplicationAdminSerializer,
    JobApplicationPublicCreateSerializer,
    JobVacancyAdminSerializer,
    JobVacancyPublicSerializer,
    PackageEnquiryAdminSerializer,
    PackageEnquiryPublicCreateSerializer,
    PatientInfoAdminSerializer,
    PatientInfoPublicSerializer,
    TestimonialAdminSerializer,
    TestimonialPublicSerializer,
    TestimonialPublicSubmitSerializer,
)

ACTIVE_APPT_STATUSES = [
    Appointment.Status.PENDING,
    Appointment.Status.CONFIRMED,
    Appointment.Status.RESCHEDULED,
    Appointment.Status.CHECKED_IN,
    Appointment.Status.COMPLETED,
]

ALLOWED_RESUME_EXTS = {".pdf", ".doc", ".docx"}
MAX_RESUME_BYTES = 5 * 1024 * 1024


def _safe_csv_cell(val) -> str:
    text = "" if val is None else str(val)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _record_consent(request, subject_ref: str, consent_type: str, granted: bool = True):
    ConsentRecord.objects.create(
        subject_ref=subject_ref[:128],
        consent_type=consent_type,
        granted=granted,
        ip_address=get_client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:300],
    )


def _compute_slots_for_date(doctor: Doctor, target_date) -> dict:
    """Compute available appointment slots for a doctor on a given date."""
    today = timezone.localdate()
    if target_date < today:
        return {"date": str(target_date), "blocked": False, "slots": [], "reason": "Past date cannot be booked."}

    blocked = DoctorBlockedDate.objects.filter(doctor=doctor, blocked_date=target_date).first()
    if blocked:
        return {
            "date": str(target_date),
            "blocked": True,
            "slots": [],
            "reason": blocked.reason or "Doctor is unavailable on this date.",
        }

    weekday = target_date.weekday()
    schedules = list(DoctorSchedule.objects.filter(doctor=doctor, weekday=weekday, is_active=True))
    if not schedules:
        return {
            "date": str(target_date),
            "blocked": False,
            "slots": [],
            "reason": "No consultation schedule configured for this day.",
        }

    booked_times = list(
        Appointment.objects.filter(
            doctor=doctor,
            appointment_date=target_date,
            status__in=ACTIVE_APPT_STATUSES,
        ).values_list("appointment_time", flat=True)
    )
    total_booked = len(booked_times)
    now_time = timezone.localtime().time()

    slots = []
    for sched in schedules:
        if total_booked >= sched.max_bookings_per_day:
            continue
        cur = datetime.combine(target_date, sched.start_time)
        end_dt = datetime.combine(target_date, sched.end_time)
        duration = timedelta(minutes=max(5, sched.slot_duration_minutes))
        while cur + duration <= end_dt:
            slot_t: time = cur.time()
            in_break = bool(
                sched.break_start
                and sched.break_end
                and sched.break_start <= slot_t < sched.break_end
            )
            is_past = target_date == today and slot_t <= now_time
            overlaps_booking = False
            for booked_time in booked_times:
                if isinstance(booked_time, datetime):
                    booked_t = booked_time.time()
                else:
                    booked_t = booked_time
                booked_start = datetime.combine(target_date, booked_t)
                booked_end = booked_start + duration
                if cur < booked_end and cur + duration > booked_start:
                    overlaps_booking = True
                    break
            if not in_break and not is_past and not overlaps_booking:
                slots.append(
                    {
                        "time": slot_t.strftime("%H:%M"),
                        "label": f"{cur.strftime('%I:%M %p')} - {(cur + duration).strftime('%I:%M %p')}",
                        "end_time": (cur + duration).strftime("%H:%M"),
                        "available": True,
                    }
                )
            cur += duration

    return {"date": str(target_date), "blocked": False, "slots": slots, "reason": ""}


class AuditedListCreateAPIView(generics.ListCreateAPIView):
    audit_module = "hospital"

    def perform_create(self, serializer):
        obj = serializer.save()
        log_audit(
            action=AuditLog.Action.CREATE,
            module=self.audit_module,
            request=self.request,
            entity_type=obj.__class__.__name__,
            entity_id=str(obj.pk),
            after_state={"id": str(obj.pk)},
        )


class AuditedRetrieveUpdateDestroyAPIView(generics.RetrieveUpdateDestroyAPIView):
    audit_module = "hospital"

    def perform_update(self, serializer):
        obj = serializer.save()
        log_audit(
            action=AuditLog.Action.UPDATE,
            module=self.audit_module,
            request=self.request,
            entity_type=obj.__class__.__name__,
            entity_id=str(obj.pk),
            after_state={"id": str(obj.pk)},
        )

    def perform_destroy(self, instance):
        eid = str(instance.pk)
        etype = instance.__class__.__name__
        instance.delete()
        log_audit(
            action=AuditLog.Action.DELETE,
            module=self.audit_module,
            request=self.request,
            entity_type=etype,
            entity_id=eid,
        )


# ---------------------------------------------------------------------------
# Public Catalog Views (Strict published/verified filtering)
# ---------------------------------------------------------------------------


class PublicDepartmentListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = DepartmentPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Department.objects.filter(is_active=True, is_published=True).annotate(
            published_doctor_count=Count("doctors", filter=Q(doctors__is_active=True, doctors__is_published=True))
        )
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicDepartmentDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = DepartmentPublicSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return Department.objects.filter(is_active=True, is_published=True).annotate(
            published_doctor_count=Count("doctors", filter=Q(doctors__is_active=True, doctors__is_published=True))
        )


class PublicDoctorListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = DoctorPublicSerializer

    def get_queryset(self):
        qs = (
            Doctor.objects.filter(is_active=True, is_published=True)
            .select_related("department")
            .prefetch_related("schedules")
        )
        search = (self.request.query_params.get("search") or "").strip()
        dept = (self.request.query_params.get("department") or "").strip()
        spec = (self.request.query_params.get("specialization") or "").strip()
        featured = self.request.query_params.get("featured")
        if search:
            qs = qs.filter(
                Q(full_name__icontains=search)
                | Q(specialization__icontains=search)
                | Q(qualifications__icontains=search)
                | Q(department__name__icontains=search)
            )
        if dept:
            qs = qs.filter(Q(department__slug=dept) | Q(department__id=dept) if len(dept) > 30 else Q(department__slug=dept))
        if spec:
            qs = qs.filter(specialization__icontains=spec)
        if featured == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicDoctorDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = DoctorPublicSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return (
            Doctor.objects.filter(is_active=True, is_published=True)
            .select_related("department")
            .prefetch_related("schedules")
        )


class PublicDoctorSlotsView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, slug):
        doctor = get_object_or_404(Doctor, slug=slug, is_active=True, is_published=True)
        date_str = request.query_params.get("date")
        if not date_str:
            target_date = timezone.localdate()
        else:
            try:
                target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_compute_slots_for_date(doctor, target_date))


class PublicFacilityListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = FacilityPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Facility.objects.filter(is_published=True).select_related("related_department")
        ftype = (self.request.query_params.get("type") or "").strip().upper()
        if ftype:
            qs = qs.filter(facility_type=ftype)
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicFacilityDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = FacilityPublicSerializer
    lookup_field = "slug"
    queryset = Facility.objects.filter(is_published=True).select_related("related_department")


class PublicAchievementListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = AchievementPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Achievement.objects.filter(is_published=True, is_verified=True)
        cat = (self.request.query_params.get("category") or "").strip().upper()
        if cat:
            qs = qs.filter(category=cat)
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicPatientInfoListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = PatientInfoPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = PatientInfoItem.objects.filter(is_published=True)
        section = (self.request.query_params.get("section") or "").strip().upper()
        if section:
            qs = qs.filter(section=section)
        return qs


class PublicInsuranceProviderListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = InsuranceProviderPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = InsuranceProvider.objects.filter(is_published=True, is_verified=True)
        ptype = (self.request.query_params.get("type") or "").strip().upper()
        if ptype:
            qs = qs.filter(provider_type=ptype)
        return qs


class PublicHealthPackageListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = HealthPackagePublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = HealthPackage.objects.filter(is_published=True, is_verified=True)
        cat = (self.request.query_params.get("category") or "").strip()
        if cat:
            qs = qs.filter(category__iexact=cat)
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicPackageEnquiryCreateView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = PackageEnquiryPublicCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pkg = ser.validated_data.get("package")
        if pkg and not (pkg.is_published and pkg.is_verified):
            return Response({"detail": "Selected package is not currently available."}, status=status.HTTP_400_BAD_REQUEST)
        obj = ser.save()
        _record_consent(request, obj.reference_number, ConsentRecord.ConsentType.ENQUIRY, True)
        return Response(
            {
                "reference_number": obj.reference_number,
                "package_name": obj.package_name_snapshot,
                "status": obj.status,
                "detail": "Health package enquiry submitted. Our team will contact you to confirm scheduling.",
            },
            status=status.HTTP_201_CREATED,
        )


class PublicTestimonialListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = TestimonialPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Testimonial.objects.filter(status=Testimonial.Status.APPROVED, consent_publish=True)
        cat = (self.request.query_params.get("category") or "").strip()
        if cat:
            qs = qs.filter(category__iexact=cat)
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicTestimonialSubmitView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = TestimonialPublicSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = ser.save(status=Testimonial.Status.PENDING, is_featured=False)
        _record_consent(request, str(obj.id), ConsentRecord.ConsentType.TESTIMONIAL_TEXT, True)
        if obj.consent_media:
            _record_consent(request, str(obj.id), ConsentRecord.ConsentType.TESTIMONIAL_MEDIA, True)
        return Response(
            {
                "id": str(obj.id),
                "status": obj.status,
                "detail": "Thank you for your feedback. All submissions are reviewed before publication.",
            },
            status=status.HTTP_201_CREATED,
        )


class PublicGalleryCategoryListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = GalleryCategorySerializer
    pagination_class = None
    queryset = GalleryCategory.objects.all()


class PublicGalleryItemListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = GalleryItemSerializer
    pagination_class = None

    def get_queryset(self):
        qs = GalleryItem.objects.filter(is_published=True).select_related("category")
        cat = (self.request.query_params.get("category") or "").strip()
        mtype = (self.request.query_params.get("media_type") or "").strip().upper()
        if cat:
            qs = qs.filter(category__slug=cat)
        if mtype:
            qs = qs.filter(media_type=mtype)
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicBlogCategoryListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = BlogCategorySerializer
    pagination_class = None
    queryset = BlogCategory.objects.all()


class PublicBlogArticleListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = BlogArticlePublicSerializer

    def get_queryset(self):
        qs = BlogArticle.objects.filter(status=BlogArticle.Status.PUBLISHED).select_related("category")
        cat = (self.request.query_params.get("category") or "").strip()
        search = (self.request.query_params.get("search") or "").strip()
        if cat:
            qs = qs.filter(category__slug=cat)
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(excerpt__icontains=search) | Q(content__icontains=search))
        if self.request.query_params.get("featured") == "true":
            qs = qs.filter(is_featured=True)
        return qs


class PublicBlogArticleDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = BlogArticlePublicSerializer
    lookup_field = "slug"
    queryset = BlogArticle.objects.filter(status=BlogArticle.Status.PUBLISHED).select_related("category")


class PublicJobVacancyListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = JobVacancyPublicSerializer
    pagination_class = None

    def get_queryset(self):
        qs = JobVacancy.objects.filter(status=JobVacancy.Status.OPEN)
        cat = (self.request.query_params.get("category") or "").strip()
        if cat:
            qs = qs.filter(category__iexact=cat)
        return qs


class PublicJobApplicationCreateView(APIView):
    permission_classes = [permissions.AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = JobApplicationPublicCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vacancy = ser.validated_data.get("vacancy")
        if vacancy and vacancy.status != JobVacancy.Status.OPEN:
            return Response({"detail": "This vacancy is no longer accepting applications."}, status=status.HTTP_400_BAD_REQUEST)

        resume_file = request.FILES.get("resume")
        storage_name = ""
        original_name = ""
        if resume_file:
            ext = Path(resume_file.name).suffix.lower()
            if ext not in ALLOWED_RESUME_EXTS:
                return Response(
                    {"detail": "Only PDF, DOC, or DOCX resume files are accepted."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if resume_file.size > MAX_RESUME_BYTES:
                return Response({"detail": "Resume file must be 5 MB or smaller."}, status=status.HTTP_400_BAD_REQUEST)
            vault_dir = Path(settings.PRIVATE_VAULT_ROOT) / "resumes"
            vault_dir.mkdir(parents=True, exist_ok=True)
            storage_name = f"{uuid.uuid4().hex}{ext}"
            original_name = Path(resume_file.name).name[:255]
            with open(vault_dir / storage_name, "wb") as dest:
                for chunk in resume_file.chunks():
                    dest.write(chunk)

        obj = ser.save(resume_storage_name=storage_name, resume_original_name=original_name)
        _record_consent(request, obj.reference_number, ConsentRecord.ConsentType.CAREER, True)
        return Response(
            {
                "reference_number": obj.reference_number,
                "status": obj.status,
                "detail": "Application received successfully. Our HR team will review your profile.",
            },
            status=status.HTTP_201_CREATED,
        )


class PublicEnquiryCreateView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = EnquiryPublicCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        _record_consent(request, obj.reference_number, ConsentRecord.ConsentType.ENQUIRY, True)
        return Response(
            {
                "reference_number": obj.reference_number,
                "category": obj.category,
                "status": obj.status,
                "detail": "Enquiry submitted successfully. Please keep your reference number for follow-up.",
            },
            status=status.HTTP_201_CREATED,
        )


class PublicAppointmentBookView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = AppointmentPublicCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        doctor = data.get("doctor")
        appt_date = data["appointment_date"]
        appt_time = data["appointment_time"]

        if appt_date < timezone.localdate():
            return Response({"detail": "Past dates cannot be booked."}, status=status.HTTP_400_BAD_REQUEST)

        if not doctor or not (doctor.is_active and doctor.is_published):
            return Response({"detail": "Please select an active doctor."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                # Prevent double-booking of the exact slot (SQLite + MSSQL portable)
                exists = Appointment.objects.select_for_update().filter(
                    doctor=doctor,
                    appointment_date=appt_date,
                    appointment_time=appt_time,
                    status__in=ACTIVE_APPT_STATUSES,
                ).exists()
                if exists:
                    return Response(
                        {"detail": "This time slot has just been booked. Please choose another available slot."},
                        status=status.HTTP_409_CONFLICT,
                    )

                slot_info = _compute_slots_for_date(doctor, appt_date)
                if slot_info["blocked"]:
                    return Response({"detail": slot_info["reason"]}, status=status.HTTP_400_BAD_REQUEST)
                has_any_schedule = DoctorSchedule.objects.filter(doctor=doctor, is_active=True).exists()
                if has_any_schedule:
                    target_hhmm = appt_time.strftime("%H:%M")
                    match = next((s for s in slot_info["slots"] if s["time"] == target_hhmm), None)
                    if not match or not match["available"]:
                        return Response(
                            {"detail": slot_info["reason"] or "Selected time slot is unavailable. Please choose an open slot."},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                dept = data.get("department") or doctor.department
                appt = ser.save(department=dept, status=Appointment.Status.PENDING)
        except IntegrityError:
            return Response(
                {"detail": "This time slot has just been booked. Please choose another available slot."},
                status=status.HTTP_409_CONFLICT,
            )

        _record_consent(request, appt.reference_number, ConsentRecord.ConsentType.APPOINTMENT, True)
        return Response(
            {
                **AppointmentPublicSummarySerializer(appt).data,
                "detail": "Appointment request received. Our reception desk will confirm your slot.",
            },
            status=status.HTTP_201_CREATED,
        )


class PublicAppointmentTrackView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        ref = (request.query_params.get("ref") or "").strip().upper()
        mobile = (request.query_params.get("mobile") or "").strip()
        if not ref or not mobile:
            return Response(
                {"detail": "Provide both reference number and registered mobile number."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        digits = "".join(ch for ch in mobile if ch.isdigit())[-10:]
        appt = Appointment.objects.select_related("department", "doctor").filter(reference_number=ref).first()
        if not appt or ("".join(ch for ch in appt.mobile if ch.isdigit())[-10:] != digits):
            return Response({"detail": "No matching appointment found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(AppointmentPublicSummarySerializer(appt).data)


# ---------------------------------------------------------------------------
# Staff Admin CRUD Views (RBAC Protected + Audit Logged)
# ---------------------------------------------------------------------------


class AdminDepartmentListCreateView(AuditedListCreateAPIView):
    queryset = Department.objects.all()
    serializer_class = DepartmentAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["departments.manage", "departments.view"]
    audit_module = "departments"
    pagination_class = None

    def get_permissions(self):
        if self.request.method in ("POST", "PUT", "PATCH", "DELETE"):
            self.required_permission = "departments.manage"
        else:
            self.required_permission = ["departments.manage", "departments.view"]
        return super().get_permissions()


class AdminDepartmentDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Department.objects.all()
    serializer_class = DepartmentAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "departments.manage"
    audit_module = "departments"


class AdminDoctorListCreateView(AuditedListCreateAPIView):
    queryset = Doctor.objects.select_related("department").all()
    serializer_class = DoctorAdminSerializer
    permission_classes = [HasRBACPermission]
    audit_module = "doctors"
    pagination_class = None

    def get_permissions(self):
        if self.request.method == "POST":
            self.required_permission = "doctors.manage"
        else:
            self.required_permission = ["doctors.manage", "doctors.view"]
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset()
        if not _user_has_perm(self.request.user, "doctors.manage"):
            qs = qs.filter(user_account=self.request.user)
        return qs


class AdminDoctorDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Doctor.objects.all()
    serializer_class = DoctorAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "doctors.manage"
    audit_module = "doctors"


def _user_has_perm(user, code: str) -> bool:
    if user.is_superuser:
        return True
    return code in user.get_effective_permissions()


class AdminDoctorScheduleListCreateView(AuditedListCreateAPIView):
    serializer_class = DoctorScheduleSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = DoctorSchedule.objects.select_related("doctor").all()
        if not _user_has_perm(user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=user)
        doc_id = self.request.query_params.get("doctor")
        if doc_id:
            qs = qs.filter(doctor_id=doc_id)
        return qs

    def perform_create(self, serializer):
        doctor = serializer.validated_data["doctor"]
        if not _user_has_perm(self.request.user, "doctors.manage") and doctor.user_account_id != self.request.user.id:
            raise PermissionDenied("You can only manage your own consultation schedule.")
        super().perform_create(serializer)


class AdminDoctorScheduleDetailView(AuditedRetrieveUpdateDestroyAPIView):
    serializer_class = DoctorScheduleSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"

    def get_queryset(self):
        qs = DoctorSchedule.objects.select_related("doctor").all()
        if not _user_has_perm(self.request.user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=self.request.user)
        return qs


class AdminDoctorBlockedDateListCreateView(AuditedListCreateAPIView):
    serializer_class = DoctorBlockedDateSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = DoctorBlockedDate.objects.select_related("doctor").all()
        if not _user_has_perm(user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=user)
        doc_id = self.request.query_params.get("doctor")
        if doc_id:
            qs = qs.filter(doctor_id=doc_id)
        return qs

    def perform_create(self, serializer):
        doctor = serializer.validated_data["doctor"]
        if not _user_has_perm(self.request.user, "doctors.manage") and doctor.user_account_id != self.request.user.id:
            raise PermissionDenied("You can only block dates on your own schedule.")
        super().perform_create(serializer)


class AdminDoctorBlockedDateDetailView(AuditedRetrieveUpdateDestroyAPIView):
    serializer_class = DoctorBlockedDateSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"

    def get_queryset(self):
        qs = DoctorBlockedDate.objects.select_related("doctor").all()
        if not _user_has_perm(self.request.user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=self.request.user)
        return qs


class AdminDoctorAvailabilityRequestListCreateView(AuditedListCreateAPIView):
    serializer_class = DoctorAvailabilityRequestSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = DoctorAvailabilityRequest.objects.select_related("doctor", "reviewed_by").all()
        if not _user_has_perm(user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=user)
        doc_id = self.request.query_params.get("doctor")
        if doc_id:
            qs = qs.filter(doctor_id=doc_id)
        return qs

    def perform_create(self, serializer):
        doctor = serializer.validated_data["doctor"]
        if not _user_has_perm(self.request.user, "doctors.manage") and doctor.user_account_id != self.request.user.id:
            raise PermissionDenied("You can only submit requests for your own schedule.")
        super().perform_create(serializer)


class AdminDoctorAvailabilityRequestDetailView(AuditedRetrieveUpdateDestroyAPIView):
    serializer_class = DoctorAvailabilityRequestSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["doctors.manage", "doctors.schedule_own"]
    audit_module = "doctors"

    def get_queryset(self):
        qs = DoctorAvailabilityRequest.objects.select_related("doctor", "reviewed_by").all()
        if not _user_has_perm(self.request.user, "doctors.manage"):
            qs = qs.filter(doctor__user_account=self.request.user)
        return qs

    def perform_update(self, serializer):
        instance = serializer.instance
        if _user_has_perm(self.request.user, "doctors.manage") and "status" in serializer.validated_data:
            serializer.validated_data["reviewed_by"] = self.request.user
        elif instance.status != "PENDING" and "status" in serializer.validated_data:
            raise PermissionDenied("A reviewed request cannot be changed.")
        super().perform_update(serializer)


class AdminAppointmentListView(generics.ListAPIView):
    serializer_class = AppointmentAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["appointments.view", "appointments.manage"]
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = Appointment.objects.select_related("department", "doctor").all()
        if not user.is_superuser:
            effective = user.get_effective_permissions()
            scope = effective.get("appointments.manage") or effective.get("appointments.view")
            if scope == "OWN_ONLY":
                qs = qs.filter(doctor__user_account=user)
        search = (self.request.query_params.get("search") or "").strip()
        status_f = (self.request.query_params.get("status") or "").strip().upper()
        date_f = (self.request.query_params.get("date") or "").strip()
        doc_f = (self.request.query_params.get("doctor") or "").strip()
        if search:
            qs = qs.filter(
                Q(patient_name__icontains=search)
                | Q(mobile__icontains=search)
                | Q(reference_number__icontains=search)
            )
        if status_f:
            qs = qs.filter(status=status_f)
        if date_f:
            qs = qs.filter(appointment_date=date_f)
        if doc_f:
            qs = qs.filter(doctor_id=doc_f)
        return qs[:500]


class AdminAppointmentDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Appointment.objects.all()
    serializer_class = AppointmentAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "appointments.manage"
    audit_module = "appointments"

    def perform_update(self, serializer):
        obj = serializer.save(handled_by=self.request.user)
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="appointments",
            request=self.request,
            entity_type="Appointment",
            entity_id=str(obj.pk),
            after_state={"reference_number": obj.reference_number, "status": obj.status},
        )


class AdminAppointmentExportCSVView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = ["appointments.export", "appointments.manage"]

    def get(self, request):
        rows = Appointment.objects.select_related("department", "doctor").all().order_by("-appointment_date")[:2000]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="suyog-appointments.csv"'
        writer = csv.writer(response)
        writer.writerow(["Reference", "Patient Name", "Mobile", "Email", "Department", "Doctor", "Date", "Time", "Status", "Reason"])
        for a in rows:
            writer.writerow(
                [
                    _safe_csv_cell(a.reference_number),
                    _safe_csv_cell(a.patient_name),
                    _safe_csv_cell(a.mobile),
                    _safe_csv_cell(a.email),
                    _safe_csv_cell(a.department.name if a.department else ""),
                    _safe_csv_cell(a.doctor.full_name if a.doctor else ""),
                    _safe_csv_cell(a.appointment_date),
                    _safe_csv_cell(a.appointment_time),
                    _safe_csv_cell(a.status),
                    _safe_csv_cell(a.reason),
                ]
            )
        log_audit(action=AuditLog.Action.EXPORT, module="appointments", request=request, after_state={"count": len(rows)})
        return response


class AdminFacilityListCreateView(AuditedListCreateAPIView):
    queryset = Facility.objects.all()
    serializer_class = FacilityAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "facilities.manage"
    audit_module = "facilities"
    pagination_class = None


class AdminFacilityDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Facility.objects.all()
    serializer_class = FacilityAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "facilities.manage"
    audit_module = "facilities"


class AdminAchievementListCreateView(AuditedListCreateAPIView):
    queryset = Achievement.objects.all()
    serializer_class = AchievementAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["achievements.draft", "achievements.approve"]
    audit_module = "achievements"
    pagination_class = None

    def perform_create(self, serializer):
        if (serializer.validated_data.get("is_verified") or serializer.validated_data.get("is_published")) and not _user_has_perm(self.request.user, "achievements.approve"):
            raise ValidationError({"detail": "Only approvers can create verified or published achievements."})
        super().perform_create(serializer)


class AdminAchievementDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Achievement.objects.all()
    serializer_class = AchievementAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["achievements.draft", "achievements.approve"]
    audit_module = "achievements"

    def perform_update(self, serializer):
        if (serializer.validated_data.get("is_verified") or serializer.validated_data.get("is_published")) and not _user_has_perm(self.request.user, "achievements.approve"):
            raise ValidationError({"detail": "Only approvers can verify or publish achievements."})
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if not _user_has_perm(self.request.user, "achievements.approve"):
            raise PermissionDenied("Only approvers can delete achievements.")
        super().perform_destroy(instance)


class AdminPatientInfoListCreateView(AuditedListCreateAPIView):
    queryset = PatientInfoItem.objects.all()
    serializer_class = PatientInfoAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "patient_corner.manage"
    audit_module = "patient_corner"
    pagination_class = None


class AdminPatientInfoDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = PatientInfoItem.objects.all()
    serializer_class = PatientInfoAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "patient_corner.manage"
    audit_module = "patient_corner"


class AdminInsuranceListCreateView(AuditedListCreateAPIView):
    queryset = InsuranceProvider.objects.all()
    serializer_class = InsuranceProviderAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "patient_corner.manage"
    audit_module = "patient_corner"
    pagination_class = None


class AdminInsuranceDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = InsuranceProvider.objects.all()
    serializer_class = InsuranceProviderAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "patient_corner.manage"
    audit_module = "patient_corner"


class AdminHealthPackageListCreateView(AuditedListCreateAPIView):
    queryset = HealthPackage.objects.all()
    serializer_class = HealthPackageAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "packages.manage"
    audit_module = "packages"
    pagination_class = None


class AdminHealthPackageDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = HealthPackage.objects.all()
    serializer_class = HealthPackageAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "packages.manage"
    audit_module = "packages"


class AdminPackageEnquiryListView(generics.ListAPIView):
    queryset = PackageEnquiry.objects.all()
    serializer_class = PackageEnquiryAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["packages.enquiries", "packages.manage"]
    pagination_class = None


class AdminPackageEnquiryDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = PackageEnquiry.objects.all()
    serializer_class = PackageEnquiryAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["packages.enquiries", "packages.manage"]
    audit_module = "packages"


class AdminPackageEnquiryExportCSVView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = ["packages.enquiries", "packages.manage"]

    def get(self, request):
        rows = PackageEnquiry.objects.all().order_by("-created_at")[:2000]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="suyog-package-enquiries.csv"'
        writer = csv.writer(response)
        writer.writerow(["Reference", "Package", "Patient", "Mobile", "Email", "Preferred Date", "Status", "Notes"])
        for p in rows:
            writer.writerow(
                [
                    _safe_csv_cell(p.reference_number),
                    _safe_csv_cell(p.package_name_snapshot),
                    _safe_csv_cell(p.patient_name),
                    _safe_csv_cell(p.mobile),
                    _safe_csv_cell(p.email),
                    _safe_csv_cell(p.preferred_date),
                    _safe_csv_cell(p.status),
                    _safe_csv_cell(p.notes),
                ]
            )
        log_audit(action=AuditLog.Action.EXPORT, module="packages", request=request, after_state={"count": len(rows)})
        return response


class AdminTestimonialListCreateView(AuditedListCreateAPIView):
    queryset = Testimonial.objects.all()
    serializer_class = TestimonialAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["testimonials.moderate", "testimonials.approve"]
    audit_module = "testimonials"
    pagination_class = None

    def perform_create(self, serializer):
        if serializer.validated_data.get("status") == Testimonial.Status.APPROVED and not _user_has_perm(self.request.user, "testimonials.approve"):
            raise ValidationError({"detail": "Only approvers can publish approved testimonials."})
        super().perform_create(serializer)


class AdminTestimonialDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Testimonial.objects.all()
    serializer_class = TestimonialAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["testimonials.moderate", "testimonials.approve"]
    audit_module = "testimonials"

    def perform_update(self, serializer):
        if serializer.validated_data.get("status") == Testimonial.Status.APPROVED and not _user_has_perm(self.request.user, "testimonials.approve"):
            raise ValidationError({"detail": "Only approvers can publish testimonials."})
        obj = serializer.save(reviewed_by=self.request.user)
        log_audit(
            action=AuditLog.Action.APPROVE if obj.status == Testimonial.Status.APPROVED else AuditLog.Action.UPDATE,
            module="testimonials",
            request=self.request,
            entity_type="Testimonial",
            entity_id=str(obj.pk),
            after_state={"status": obj.status, "is_featured": obj.is_featured},
        )

    def perform_destroy(self, instance):
        if not _user_has_perm(self.request.user, "testimonials.approve"):
            raise PermissionDenied("Only approvers can delete testimonials.")
        super().perform_destroy(instance)


class AdminGalleryCategoryListCreateView(AuditedListCreateAPIView):
    queryset = GalleryCategory.objects.all()
    serializer_class = GalleryCategorySerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gallery.manage"
    audit_module = "gallery"
    pagination_class = None


class AdminGalleryCategoryDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = GalleryCategory.objects.all()
    serializer_class = GalleryCategorySerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gallery.manage"
    audit_module = "gallery"


class AdminGalleryItemListCreateView(AuditedListCreateAPIView):
    queryset = GalleryItem.objects.select_related("category").all()
    serializer_class = GalleryItemSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gallery.manage"
    audit_module = "gallery"
    pagination_class = None


class AdminGalleryItemDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = GalleryItem.objects.all()
    serializer_class = GalleryItemSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gallery.manage"
    audit_module = "gallery"


class AdminBlogCategoryListCreateView(AuditedListCreateAPIView):
    queryset = BlogCategory.objects.all()
    serializer_class = BlogCategorySerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["blog.draft", "blog.publish"]
    audit_module = "blog"
    pagination_class = None


class AdminBlogArticleListCreateView(AuditedListCreateAPIView):
    queryset = BlogArticle.objects.select_related("category").all()
    serializer_class = BlogArticleAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["blog.draft", "blog.medical_review", "blog.publish"]
    audit_module = "blog"
    pagination_class = None

    def perform_create(self, serializer):
        effective = self.request.user.get_effective_permissions() if not self.request.user.is_superuser else {"blog.publish": "ALL"}
        if serializer.validated_data.get("status") == BlogArticle.Status.PUBLISHED and "blog.publish" not in effective:
            raise ValidationError({"detail": "Clinical review and publish permission required to publish articles."})
        super().perform_create(serializer)


class AdminBlogArticleDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = BlogArticle.objects.all()
    serializer_class = BlogArticleAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = ["blog.draft", "blog.medical_review", "blog.publish"]
    audit_module = "blog"

    def perform_update(self, serializer):
        if serializer.validated_data.get("status") == BlogArticle.Status.PUBLISHED and not _user_has_perm(self.request.user, "blog.publish"):
            raise ValidationError({"detail": "Clinical review and publish permission required to publish articles."})
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if not _user_has_perm(self.request.user, "blog.publish"):
            raise PermissionDenied("Only publishers can delete blog articles.")
        super().perform_destroy(instance)


class AdminJobVacancyListCreateView(AuditedListCreateAPIView):
    queryset = JobVacancy.objects.annotate(application_count=Count("applications")).all()
    serializer_class = JobVacancyAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "careers.manage"
    audit_module = "careers"
    pagination_class = None


class AdminJobVacancyDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = JobVacancy.objects.all()
    serializer_class = JobVacancyAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "careers.manage"
    audit_module = "careers"


class AdminJobApplicationListView(generics.ListAPIView):
    queryset = JobApplication.objects.all()
    serializer_class = JobApplicationAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "careers.manage"
    pagination_class = None


class AdminJobApplicationDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = JobApplication.objects.all()
    serializer_class = JobApplicationAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "careers.manage"
    audit_module = "careers"


class AdminResumeDownloadView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = "careers.resume_download"

    def get(self, request, pk):
        app = get_object_or_404(JobApplication, pk=pk)
        if not app.resume_storage_name:
            return Response({"detail": "No resume uploaded for this application."}, status=status.HTTP_404_NOT_FOUND)
        safe_name = Path(app.resume_storage_name).name
        file_path = Path(settings.PRIVATE_VAULT_ROOT) / "resumes" / safe_name
        if not file_path.exists():
            return Response({"detail": "Resume file not found in secure vault."}, status=status.HTTP_404_NOT_FOUND)
        log_audit(
            action=AuditLog.Action.EXPORT,
            module="careers",
            request=request,
            entity_type="JobApplication",
            entity_id=str(app.pk),
            after_state={"reference_number": app.reference_number, "file": app.resume_original_name},
        )
        return FileResponse(open(file_path, "rb"), as_attachment=True, filename=app.resume_original_name or safe_name)


class AdminEnquiryListView(generics.ListAPIView):
    serializer_class = EnquiryAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "enquiries.manage"
    pagination_class = None

    def get_queryset(self):
        qs = Enquiry.objects.select_related("assigned_to").all()
        search = (self.request.query_params.get("search") or "").strip()
        cat = (self.request.query_params.get("category") or "").strip().upper()
        st = (self.request.query_params.get("status") or "").strip().upper()
        if search:
            qs = qs.filter(
                Q(full_name__icontains=search) | Q(mobile__icontains=search) | Q(reference_number__icontains=search) | Q(subject__icontains=search)
            )
        if cat:
            qs = qs.filter(category=cat)
        if st:
            qs = qs.filter(status=st)
        return qs[:500]


class AdminEnquiryDetailView(AuditedRetrieveUpdateDestroyAPIView):
    queryset = Enquiry.objects.all()
    serializer_class = EnquiryAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "enquiries.manage"
    audit_module = "enquiries"


class AdminEnquiryExportCSVView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = ["enquiries.export", "enquiries.manage"]

    def get(self, request):
        rows = Enquiry.objects.all().order_by("-created_at")[:2000]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="suyog-enquiries.csv"'
        writer = csv.writer(response)
        writer.writerow(["Reference", "Name", "Mobile", "Email", "Category", "Department", "Subject", "Status", "Message"])
        for e in rows:
            writer.writerow(
                [
                    _safe_csv_cell(e.reference_number),
                    _safe_csv_cell(e.full_name),
                    _safe_csv_cell(e.mobile),
                    _safe_csv_cell(e.email),
                    _safe_csv_cell(e.category),
                    _safe_csv_cell(e.department_name),
                    _safe_csv_cell(e.subject),
                    _safe_csv_cell(e.status),
                    _safe_csv_cell(e.message),
                ]
            )
        log_audit(action=AuditLog.Action.EXPORT, module="enquiries", request=request, after_state={"count": len(rows)})
        return response
