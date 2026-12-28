from rest_framework import serializers

from apps.accounts.models import normalize_indian_mobile

from .models import (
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


def _lines_to_list(raw: str) -> list[str]:
    return [line.strip() for line in (raw or "").splitlines() if line.strip()]


def _validate_safe_url(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    low = text.lower()
    if low.startswith(("javascript:", "data:", "vbscript:")):
        raise serializers.ValidationError("Unsafe URL scheme is not allowed.")
    if not (low.startswith(("http://", "https://")) or text.startswith("/")):
        raise serializers.ValidationError("URL must start with https://, http://, or /.")
    return text


def _validate_mobile(value: str) -> str:
    try:
        return normalize_indian_mobile(value)
    except Exception as exc:
        raise serializers.ValidationError(str(exc))


class DepartmentPublicSerializer(serializers.ModelSerializer):
    services = serializers.SerializerMethodField()
    equipment = serializers.SerializerMethodField()
    doctor_count = serializers.IntegerField(source="published_doctor_count", read_only=True, default=0)

    class Meta:
        model = Department
        fields = [
            "id",
            "name",
            "slug",
            "category",
            "short_description",
            "description",
            "head_name",
            "services",
            "equipment",
            "consultation_info",
            "image_url",
            "is_featured",
            "doctor_count",
        ]

    def get_services(self, obj):
        return _lines_to_list(obj.services_text)

    def get_equipment(self, obj):
        return _lines_to_list(obj.equipment_text)


class DepartmentAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}

    def validate_image_url(self, value):
        return _validate_safe_url(value)


class DoctorScheduleSerializer(serializers.ModelSerializer):
    weekday_label = serializers.CharField(source="get_weekday_display", read_only=True)

    class Meta:
        model = DoctorSchedule
        fields = [
            "id",
            "doctor",
            "weekday",
            "weekday_label",
            "start_time",
            "end_time",
            "slot_duration_minutes",
            "max_bookings_per_day",
            "break_start",
            "break_end",
            "is_active",
        ]


class DoctorBlockedDateSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorBlockedDate
        fields = ["id", "doctor", "blocked_date", "reason", "created_at"]


class DoctorPublicSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True, default="")
    department_slug = serializers.CharField(source="department.slug", read_only=True, default="")
    schedules = DoctorScheduleSerializer(many=True, read_only=True)

    class Meta:
        model = Doctor
        fields = [
            "id",
            "full_name",
            "slug",
            "department",
            "department_name",
            "department_slug",
            "designation",
            "qualifications",
            "specialization",
            "registration_number",
            "experience_years",
            "languages_spoken",
            "bio",
            "education",
            "training_experience",
            "awards_memberships",
            "clinical_interests",
            "consultation_days",
            "consultation_timings",
            "photo_url",
            "is_featured",
            "schedules",
        ]


class DoctorAdminSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True, default="")

    class Meta:
        model = Doctor
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}

    def validate_photo_url(self, value):
        return _validate_safe_url(value)


class AppointmentPublicCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Appointment
        fields = [
            "patient_name",
            "mobile",
            "age",
            "date_of_birth",
            "gender",
            "email",
            "department",
            "doctor",
            "appointment_date",
            "appointment_time",
            "reason",
            "consent_granted",
        ]

    def validate_consent_granted(self, value):
        if not value:
            raise serializers.ValidationError("Consent is required to submit an appointment request.")
        return value

    def validate_mobile(self, value):
        return _validate_mobile(value)


class AppointmentPublicSummarySerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True, default="")
    doctor_name = serializers.CharField(source="doctor.full_name", read_only=True, default="")
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "reference_number",
            "patient_name",
            "department_name",
            "doctor_name",
            "appointment_date",
            "appointment_time",
            "status",
            "status_label",
            "created_at",
        ]


class AppointmentAdminSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True, default="")
    doctor_name = serializers.CharField(source="doctor.full_name", read_only=True, default="")
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Appointment
        fields = "__all__"
        read_only_fields = ["reference_number", "created_at", "updated_at"]


class FacilityPublicSerializer(serializers.ModelSerializer):
    services = serializers.SerializerMethodField()
    equipment = serializers.SerializerMethodField()
    related_department_name = serializers.CharField(source="related_department.name", read_only=True, default="")
    related_department_slug = serializers.CharField(source="related_department.slug", read_only=True, default="")
    display_capacity = serializers.SerializerMethodField()

    class Meta:
        model = Facility
        fields = [
            "id",
            "name",
            "slug",
            "facility_type",
            "short_description",
            "description",
            "display_capacity",
            "capacity_verified",
            "services",
            "equipment",
            "team_info",
            "parent_guidance",
            "contact_info",
            "faqs",
            "image_url",
            "related_department_name",
            "related_department_slug",
            "is_featured",
        ]

    def get_services(self, obj):
        return _lines_to_list(obj.services_text)

    def get_equipment(self, obj):
        return _lines_to_list(obj.equipment_text)

    def get_display_capacity(self, obj):
        # Content integrity: hide unverified capacity figures
        return obj.capacity_label if obj.capacity_verified else ""


class FacilityAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Facility
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}

    def validate_image_url(self, value):
        return _validate_safe_url(value)


class AchievementPublicSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = Achievement
        fields = [
            "id",
            "title",
            "category",
            "category_label",
            "recipient_name",
            "issuing_organization",
            "event_date",
            "year",
            "certificate_number",
            "expiry_date",
            "description",
            "image_url",
            "certificate_file_url",
            "is_featured",
        ]


class AchievementAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Achievement
        fields = "__all__"

    def validate_image_url(self, value):
        return _validate_safe_url(value)

    def validate_certificate_file_url(self, value):
        return _validate_safe_url(value)


class PatientInfoPublicSerializer(serializers.ModelSerializer):
    section_label = serializers.CharField(source="get_section_display", read_only=True)

    class Meta:
        model = PatientInfoItem
        fields = ["id", "section", "section_label", "title", "slug", "content", "download_url", "display_order"]


class PatientInfoAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientInfoItem
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}


class InsuranceProviderPublicSerializer(serializers.ModelSerializer):
    provider_type_label = serializers.CharField(source="get_provider_type_display", read_only=True)

    class Meta:
        model = InsuranceProvider
        fields = ["id", "name", "provider_type", "provider_type_label", "cashless_available", "details"]


class InsuranceProviderAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = InsuranceProvider
        fields = "__all__"


class HealthPackagePublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = HealthPackage
        fields = [
            "id",
            "name",
            "code",
            "slug",
            "category",
            "description",
            "target_age_group",
            "included_tests",
            "consultation_included",
            "fasting_instructions",
            "price_inr",
            "discount_note",
            "validity_text",
            "image_url",
            "is_featured",
        ]


class HealthPackageAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = HealthPackage
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}


class PackageEnquiryPublicCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = PackageEnquiry
        fields = ["package", "patient_name", "mobile", "email", "preferred_date", "notes", "consent_granted"]

    def validate_consent_granted(self, value):
        if not value:
            raise serializers.ValidationError("Consent is required to submit a package enquiry.")
        return value

    def validate_mobile(self, value):
        return _validate_mobile(value)


class PackageEnquiryAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = PackageEnquiry
        fields = "__all__"
        read_only_fields = ["reference_number", "created_at", "updated_at"]


class TestimonialPublicSerializer(serializers.ModelSerializer):
    # Strictly omits contact_info and private moderation metadata
    class Meta:
        model = Testimonial
        fields = [
            "id",
            "display_name",
            "category",
            "department_name",
            "visit_date",
            "rating",
            "message",
            "video_url",
            "thumbnail_url",
            "is_featured",
            "created_at",
        ]


class TestimonialPublicSubmitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Testimonial
        fields = [
            "display_name",
            "contact_info",
            "category",
            "department_name",
            "visit_date",
            "rating",
            "message",
            "consent_publish",
            "consent_media",
        ]

    def validate_consent_publish(self, value):
        if not value:
            raise serializers.ValidationError("Consent to publish feedback is required.")
        return value


class TestimonialAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Testimonial
        fields = "__all__"


class GalleryCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GalleryCategory
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}


class GalleryItemSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default="")
    category_slug = serializers.CharField(source="category.slug", read_only=True, default="")

    class Meta:
        model = GalleryItem
        fields = "__all__"

    def validate_media_url(self, value):
        return _validate_safe_url(value)

    def validate_thumbnail_url(self, value):
        return _validate_safe_url(value)


class BlogCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = BlogCategory
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}


class BlogArticlePublicSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default="")
    category_slug = serializers.CharField(source="category.slug", read_only=True, default="")

    class Meta:
        model = BlogArticle
        fields = [
            "id",
            "title",
            "slug",
            "category",
            "category_name",
            "category_slug",
            "excerpt",
            "content",
            "featured_image_url",
            "author_name",
            "author_qualification",
            "medical_reviewer_name",
            "references_text",
            "seo_title",
            "seo_description",
            "is_featured",
            "published_at",
            "updated_at",
        ]


class BlogArticleAdminSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default="")

    class Meta:
        model = BlogArticle
        fields = "__all__"
        extra_kwargs = {"slug": {"required": False, "allow_blank": True}}

    def validate_featured_image_url(self, value):
        return _validate_safe_url(value)


class JobVacancyPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobVacancy
        fields = [
            "id",
            "title",
            "department_name",
            "category",
            "vacancies_count",
            "qualifications",
            "experience_required",
            "responsibilities",
            "employment_type",
            "work_location",
            "salary_range",
            "deadline",
            "contact_info",
            "created_at",
        ]


class JobVacancyAdminSerializer(serializers.ModelSerializer):
    application_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = JobVacancy
        fields = "__all__"


class JobApplicationPublicCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobApplication
        fields = [
            "vacancy",
            "candidate_name",
            "mobile",
            "email",
            "qualification",
            "registration_no",
            "experience_years",
            "current_employer",
            "preferred_department",
            "expected_salary",
            "consent_granted",
        ]

    def validate_consent_granted(self, value):
        if not value:
            raise serializers.ValidationError("Consent is required to process your application.")
        return value

    def validate_mobile(self, value):
        return _validate_mobile(value)


class JobApplicationAdminSerializer(serializers.ModelSerializer):
    has_resume = serializers.SerializerMethodField()

    class Meta:
        model = JobApplication
        fields = [
            "id",
            "reference_number",
            "vacancy",
            "vacancy_title_snapshot",
            "candidate_name",
            "mobile",
            "email",
            "qualification",
            "registration_no",
            "experience_years",
            "current_employer",
            "preferred_department",
            "expected_salary",
            "resume_original_name",
            "has_resume",
            "consent_granted",
            "status",
            "hr_notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["reference_number", "resume_original_name", "has_resume", "created_at", "updated_at"]

    def get_has_resume(self, obj):
        return bool(obj.resume_storage_name)


class EnquiryPublicCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Enquiry
        fields = [
            "full_name",
            "mobile",
            "email",
            "category",
            "subject",
            "department_name",
            "age",
            "preferred_date",
            "message",
            "consent_granted",
        ]

    def validate_consent_granted(self, value):
        if not value:
            raise serializers.ValidationError("Consent is required to submit an enquiry.")
        return value

    def validate_mobile(self, value):
        return _validate_mobile(value)


class EnquiryAdminSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source="get_category_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True, default=None)

    class Meta:
        model = Enquiry
        fields = "__all__"
        read_only_fields = ["reference_number", "created_at", "updated_at"]
