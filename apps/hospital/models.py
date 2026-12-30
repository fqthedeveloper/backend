import random
import string
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedUUIDModel


def make_unique_slug(model_cls, value: str, instance_id=None, max_length: int = 160) -> str:
    base = slugify(value)[: max_length - 10] or "item"
    candidate = base
    idx = 2
    qs = model_cls.objects.all()
    if instance_id:
        qs = qs.exclude(pk=instance_id)
    while qs.filter(slug=candidate).exists():
        suffix = f"-{idx}"
        candidate = f"{base[: max_length - len(suffix)]}{suffix}"
        idx += 1
    return candidate


def generate_reference(prefix: str) -> str:
    stamp = timezone.localdate().strftime("%Y%m%d")
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{prefix}-{stamp}-{code}"


class Department(TimeStampedUUIDModel):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    category = models.CharField(max_length=80, blank=True, default="Clinical")
    short_description = models.CharField(max_length=320, blank=True, default="")
    description = models.TextField(blank=True, default="")
    head_name = models.CharField(max_length=150, blank=True, default="")
    services_text = models.TextField(blank=True, default="", help_text="One service per line")
    equipment_text = models.TextField(blank=True, default="", help_text="One equipment/facility item per line")
    consultation_info = models.CharField(max_length=255, blank=True, default="")
    image_url = models.CharField(max_length=500, blank=True, default="")
    display_order = models.PositiveIntegerField(default=0)
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_department"
        ordering = ["display_order", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(Department, self.name, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Doctor(TimeStampedUUIDModel):
    full_name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="doctors",
    )
    user_account = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="doctor_profiles",
    )
    designation = models.CharField(max_length=150, blank=True, default="")
    qualifications = models.CharField(max_length=255, blank=True, default="")
    specialization = models.CharField(max_length=200, blank=True, default="")
    registration_number = models.CharField(max_length=100, blank=True, default="")
    experience_years = models.PositiveSmallIntegerField(null=True, blank=True)
    languages_spoken = models.CharField(max_length=200, blank=True, default="English")
    bio = models.TextField(blank=True, default="")
    education = models.TextField(blank=True, default="")
    training_experience = models.TextField(blank=True, default="")
    awards_memberships = models.TextField(blank=True, default="")
    clinical_interests = models.TextField(blank=True, default="")
    consultation_days = models.CharField(max_length=200, blank=True, default="")
    consultation_timings = models.CharField(max_length=200, blank=True, default="")
    photo_url = models.CharField(max_length=500, blank=True, default="")
    display_order = models.PositiveIntegerField(default=0)
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_doctor"
        ordering = ["display_order", "full_name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(Doctor, self.full_name, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.full_name


class DoctorSchedule(TimeStampedUUIDModel):
    WEEKDAYS = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name="schedules")
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAYS)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_duration_minutes = models.PositiveSmallIntegerField(default=15)
    max_bookings_per_day = models.PositiveSmallIntegerField(default=20)
    break_start = models.TimeField(null=True, blank=True)
    break_end = models.TimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "hospital_doctor_schedule"
        ordering = ["weekday", "start_time"]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "weekday", "start_time"], name="uq_doctor_schedule_slot")
        ]


class DoctorBlockedDate(TimeStampedUUIDModel):
    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name="blocked_dates")
    blocked_date = models.DateField(db_index=True)
    reason = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        db_table = "hospital_doctor_blocked_date"
        ordering = ["-blocked_date"]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "blocked_date"], name="uq_doctor_blocked_date")
        ]


class DoctorAvailabilityRequest(TimeStampedUUIDModel):
    class RequestType(models.TextChoices):
        LEAVE = "LEAVE", "Leave Request"
        EMERGENCY = "EMERGENCY", "Emergency Request"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name="availability_requests")
    request_type = models.CharField(max_length=12, choices=RequestType.choices)
    start_date = models.DateField(db_index=True)
    end_date = models.DateField(db_index=True)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_availability_requests",
    )
    admin_notes = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "hospital_doctor_availability_request"
        ordering = ["-created_at"]


class Appointment(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        RESCHEDULED = "RESCHEDULED", "Rescheduled"
        CANCELLED = "CANCELLED", "Cancelled"
        CHECKED_IN = "CHECKED_IN", "Checked In"
        COMPLETED = "COMPLETED", "Completed"
        NO_SHOW = "NO_SHOW", "No Show"

    reference_number = models.CharField(max_length=32, unique=True, db_index=True)
    patient_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=20, db_index=True)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appointments",
    )
    doctor = models.ForeignKey(
        Doctor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appointments",
    )
    appointment_date = models.DateField(db_index=True)
    appointment_time = models.TimeField()
    reason = models.TextField(blank=True, default="")
    consent_granted = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    internal_notes = models.TextField(blank=True, default="")
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="handled_appointments",
    )

    class Meta:
        db_table = "hospital_appointment"
        ordering = ["-appointment_date", "-appointment_time", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "appointment_time"],
                condition=models.Q(status__in=["PENDING", "CONFIRMED", "RESCHEDULED", "CHECKED_IN", "COMPLETED"]),
                name="uq_active_doctor_slot",
            )
        ]

    def save(self, *args, **kwargs):
        if not self.reference_number:
            ref = generate_reference("SUY")
            while Appointment.objects.filter(reference_number=ref).exists():
                ref = generate_reference("SUY")
            self.reference_number = ref
        super().save(*args, **kwargs)


class Facility(TimeStampedUUIDModel):
    class FacilityType(models.TextChoices):
        ICU = "ICU", "ICU — Intensive Care Unit"
        NICU = "NICU", "NICU — Neonatal Intensive Care Unit"
        PICU = "PICU", "PICU — Pediatric Intensive Care Unit"
        DIALYSIS = "DIALYSIS", "Dialysis Unit"
        DIAGNOSTICS = "DIAGNOSTICS", "Diagnostics & Imaging"
        OTHER = "OTHER", "Other Facility"

    name = models.CharField(max_length=150, unique=True)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    facility_type = models.CharField(max_length=20, choices=FacilityType.choices, default=FacilityType.OTHER)
    short_description = models.CharField(max_length=320, blank=True, default="")
    description = models.TextField(blank=True, default="")
    capacity_label = models.CharField(max_length=120, blank=True, default="")
    capacity_verified = models.BooleanField(default=False)
    services_text = models.TextField(blank=True, default="", help_text="One service per line")
    equipment_text = models.TextField(blank=True, default="", help_text="One equipment item per line")
    team_info = models.TextField(blank=True, default="")
    parent_guidance = models.TextField(blank=True, default="")
    contact_info = models.CharField(max_length=255, blank=True, default="")
    faqs = models.JSONField(default=list, blank=True)
    image_url = models.CharField(max_length=500, blank=True, default="")
    related_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="facilities",
    )
    display_order = models.PositiveIntegerField(default=0)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_facility"
        ordering = ["display_order", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(Facility, self.name, self.pk)
        super().save(*args, **kwargs)


class Achievement(TimeStampedUUIDModel):
    class Category(models.TextChoices):
        AWARD = "AWARD", "Award"
        RECOGNITION = "RECOGNITION", "Recognition"
        MILESTONE = "MILESTONE", "Hospital Milestone"
        CERTIFICATION = "CERTIFICATION", "Certification / Accreditation"
        COMMUNITY = "COMMUNITY", "Medical & Community Achievement"

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.AWARD, db_index=True)
    recipient_name = models.CharField(max_length=150, blank=True, default="")
    issuing_organization = models.CharField(max_length=200, blank=True, default="")
    event_date = models.DateField(null=True, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    certificate_number = models.CharField(max_length=100, blank=True, default="")
    expiry_date = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True, default="")
    image_url = models.CharField(max_length=500, blank=True, default="")
    certificate_file_url = models.CharField(max_length=500, blank=True, default="")
    is_verified = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_achievement"
        ordering = ["-year", "-event_date", "-created_at"]


class PatientInfoItem(TimeStampedUUIDModel):
    class Section(models.TextChoices):
        ADMISSION = "ADMISSION", "Admission"
        DISCHARGE = "DISCHARGE", "Discharge"
        INSURANCE = "INSURANCE", "Insurance & Cashless"
        RIGHTS = "RIGHTS", "Patient Rights & Responsibilities"
        VISITING = "VISITING", "Visiting Hours & Policies"
        FAQ = "FAQ", "Frequently Asked Questions"
        DOCUMENT = "DOCUMENT", "Downloadable Document"

    section = models.CharField(max_length=20, choices=Section.choices, db_index=True)
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    content = models.TextField(blank=True, default="")
    download_url = models.CharField(max_length=500, blank=True, default="")
    display_order = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_patient_info"
        ordering = ["section", "display_order", "title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(PatientInfoItem, self.title, self.pk)
        super().save(*args, **kwargs)


class InsuranceProvider(TimeStampedUUIDModel):
    class ProviderType(models.TextChoices):
        INSURANCE = "INSURANCE", "Insurance Company"
        TPA = "TPA", "Third-Party Administrator (TPA)"
        GOVT_SCHEME = "GOVT_SCHEME", "Government Scheme / PM-JAY"

    name = models.CharField(max_length=180, unique=True)
    provider_type = models.CharField(max_length=20, choices=ProviderType.choices, default=ProviderType.INSURANCE)
    cashless_available = models.BooleanField(default=True)
    details = models.TextField(blank=True, default="")
    is_verified = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_insurance_provider"
        ordering = ["provider_type", "name"]


class HealthPackage(TimeStampedUUIDModel):
    name = models.CharField(max_length=180, unique=True)
    code = models.CharField(max_length=40, unique=True)
    slug = models.SlugField(max_length=160, unique=True, db_index=True)
    category = models.CharField(max_length=100, default="General Health Checkup")
    description = models.TextField(blank=True, default="")
    target_age_group = models.CharField(max_length=120, blank=True, default="")
    included_tests = models.JSONField(default=list, blank=True)
    consultation_included = models.BooleanField(default=True)
    fasting_instructions = models.TextField(blank=True, default="")
    price_inr = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    discount_note = models.CharField(max_length=200, blank=True, default="")
    validity_text = models.CharField(max_length=150, blank=True, default="")
    image_url = models.CharField(max_length=500, blank=True, default="")
    is_verified = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_health_package"
        ordering = ["category", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(HealthPackage, self.name, self.pk)
        super().save(*args, **kwargs)


class PackageEnquiry(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        NEW = "NEW", "New"
        CONTACTED = "CONTACTED", "Contacted"
        SCHEDULED = "SCHEDULED", "Scheduled"
        CLOSED = "CLOSED", "Closed"

    reference_number = models.CharField(max_length=32, unique=True, db_index=True)
    package = models.ForeignKey(
        HealthPackage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enquiries",
    )
    package_name_snapshot = models.CharField(max_length=180, blank=True, default="")
    patient_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=20, db_index=True)
    email = models.EmailField(blank=True, default="")
    preferred_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    consent_granted = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)

    class Meta:
        db_table = "hospital_package_enquiry"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference_number:
            ref = generate_reference("PKG")
            while PackageEnquiry.objects.filter(reference_number=ref).exists():
                ref = generate_reference("PKG")
            self.reference_number = ref
        if self.package and not self.package_name_snapshot:
            self.package_name_snapshot = self.package.name
        super().save(*args, **kwargs)


class Testimonial(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    CATEGORIES = [
        ("General Patient Feedback", "General Patient Feedback"),
        ("ICU Family Feedback", "ICU Family Feedback"),
        ("NICU Parent Feedback", "NICU Parent Feedback"),
        ("PICU Family Feedback", "PICU Family Feedback"),
        ("Emergency Care", "Emergency Care"),
        ("Doctor Appreciation", "Doctor Appreciation"),
        ("Nursing Care", "Nursing Care"),
    ]

    display_name = models.CharField(max_length=150)
    contact_info = models.CharField(max_length=180, blank=True, default="")  # PRIVATE: never expose publicly
    category = models.CharField(max_length=80, default="General Patient Feedback", db_index=True)
    department_name = models.CharField(max_length=120, blank=True, default="")
    visit_date = models.DateField(null=True, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    message = models.TextField()
    video_url = models.CharField(max_length=500, blank=True, default="")
    thumbnail_url = models.CharField(max_length=500, blank=True, default="")
    consent_publish = models.BooleanField(default=False)
    consent_media = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    is_featured = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_testimonials",
    )

    class Meta:
        db_table = "hospital_testimonial"
        ordering = ["-created_at"]


class GalleryCategory(TimeStampedUUIDModel):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    description = models.CharField(max_length=255, blank=True, default="")
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "hospital_gallery_category"
        ordering = ["display_order", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(GalleryCategory, self.name, self.pk)
        super().save(*args, **kwargs)


class GalleryItem(TimeStampedUUIDModel):
    class MediaType(models.TextChoices):
        PHOTO = "PHOTO", "Photo"
        VIDEO = "VIDEO", "Video"

    category = models.ForeignKey(
        GalleryCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items",
    )
    media_type = models.CharField(max_length=10, choices=MediaType.choices, default=MediaType.PHOTO)
    title = models.CharField(max_length=200)
    caption = models.TextField(blank=True, default="")
    media_url = models.CharField(max_length=500)
    thumbnail_url = models.CharField(max_length=500, blank=True, default="")
    event_date = models.DateField(null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)

    class Meta:
        db_table = "hospital_gallery_item"
        ordering = ["display_order", "-event_date", "-created_at"]


class BlogCategory(TimeStampedUUIDModel):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "hospital_blog_category"
        ordering = ["display_order", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(BlogCategory, self.name, self.pk)
        super().save(*args, **kwargs)


class BlogArticle(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        REVIEW = "REVIEW", "Clinical Review"
        PUBLISHED = "PUBLISHED", "Published"
        ARCHIVED = "ARCHIVED", "Archived"

    title = models.CharField(max_length=220)
    slug = models.SlugField(max_length=180, unique=True, db_index=True)
    category = models.ForeignKey(
        BlogCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="articles",
    )
    excerpt = models.TextField(blank=True, default="")
    content = models.TextField()
    featured_image_url = models.CharField(max_length=500, blank=True, default="")
    author_name = models.CharField(max_length=150, blank=True, default="")
    author_qualification = models.CharField(max_length=180, blank=True, default="")
    medical_reviewer_name = models.CharField(max_length=150, blank=True, default="")
    references_text = models.TextField(blank=True, default="")
    seo_title = models.CharField(max_length=150, blank=True, default="")
    seo_description = models.CharField(max_length=320, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    is_featured = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "hospital_blog_article"
        ordering = ["-published_at", "-created_at"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(BlogArticle, self.title, self.pk, max_length=180)
        if self.status == self.Status.PUBLISHED and not self.published_at:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)


class JobVacancy(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"

    title = models.CharField(max_length=200)
    department_name = models.CharField(max_length=120, blank=True, default="")
    category = models.CharField(max_length=100, default="Nursing Staff")
    vacancies_count = models.PositiveSmallIntegerField(default=1)
    qualifications = models.TextField(blank=True, default="")
    experience_required = models.CharField(max_length=150, blank=True, default="")
    responsibilities = models.TextField(blank=True, default="")
    employment_type = models.CharField(max_length=80, default="Full-time")
    work_location = models.CharField(max_length=150, default="Panchavati, Nashik")
    salary_range = models.CharField(max_length=120, blank=True, default="")
    deadline = models.DateField(null=True, blank=True)
    contact_info = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)

    class Meta:
        db_table = "hospital_job_vacancy"
        ordering = ["-created_at"]


class JobApplication(TimeStampedUUIDModel):
    class Status(models.TextChoices):
        NEW = "NEW", "New"
        SHORTLISTED = "SHORTLISTED", "Shortlisted"
        INTERVIEW = "INTERVIEW", "Interview"
        REJECTED = "REJECTED", "Rejected"
        HIRED = "HIRED", "Hired"

    reference_number = models.CharField(max_length=32, unique=True, db_index=True)
    vacancy = models.ForeignKey(
        JobVacancy,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applications",
    )
    vacancy_title_snapshot = models.CharField(max_length=200, blank=True, default="")
    candidate_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=20, db_index=True)
    email = models.EmailField()
    qualification = models.CharField(max_length=200, blank=True, default="")
    registration_no = models.CharField(max_length=100, blank=True, default="")
    experience_years = models.CharField(max_length=60, blank=True, default="")
    current_employer = models.CharField(max_length=150, blank=True, default="")
    preferred_department = models.CharField(max_length=120, blank=True, default="")
    expected_salary = models.CharField(max_length=80, blank=True, default="")
    resume_storage_name = models.CharField(max_length=255, blank=True, default="")  # Stored in PRIVATE_VAULT_ROOT
    resume_original_name = models.CharField(max_length=255, blank=True, default="")
    consent_granted = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    hr_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "hospital_job_application"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference_number:
            ref = generate_reference("CAR")
            while JobApplication.objects.filter(reference_number=ref).exists():
                ref = generate_reference("CAR")
            self.reference_number = ref
        if self.vacancy and not self.vacancy_title_snapshot:
            self.vacancy_title_snapshot = self.vacancy.title
        super().save(*args, **kwargs)


class Enquiry(TimeStampedUUIDModel):
    class Category(models.TextChoices):
        GENERAL = "GENERAL", "General Enquiry"
        APPOINTMENT = "APPOINTMENT", "Appointment Enquiry"
        DOCTOR = "DOCTOR", "Doctor Availability"
        ADMISSION = "ADMISSION", "Admission Enquiry"
        INSURANCE = "INSURANCE", "Insurance and Cashless Enquiry"
        HEALTH_PACKAGE = "HEALTH_PACKAGE", "Health Package Enquiry"
        CAREERS = "CAREERS", "Careers"
        FEEDBACK = "FEEDBACK", "Feedback"
        OTHER = "OTHER", "Other Enquiry"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        RESOLVED = "RESOLVED", "Resolved"
        CLOSED = "CLOSED", "Closed"

    reference_number = models.CharField(max_length=32, unique=True, db_index=True)
    full_name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=20, db_index=True)
    email = models.EmailField(blank=True, default="")
    category = models.CharField(max_length=24, choices=Category.choices, default=Category.GENERAL, db_index=True)
    subject = models.CharField(max_length=200, blank=True, default="")
    department_name = models.CharField(max_length=120, blank=True, default="")
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    preferred_date = models.DateField(null=True, blank=True)
    message = models.TextField()
    consent_granted = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_enquiries",
    )
    internal_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "hospital_enquiry"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference_number:
            ref = generate_reference("ENQ")
            while Enquiry.objects.filter(reference_number=ref).exists():
                ref = generate_reference("ENQ")
            self.reference_number = ref
        super().save(*args, **kwargs)
