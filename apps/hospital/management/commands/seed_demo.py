from datetime import time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import Role, User, UserRole
from apps.core.models import SiteSettings
from apps.hospital.models import (
    Achievement,
    Appointment,
    BlogArticle,
    BlogCategory,
    Department,
    Doctor,
    DoctorSchedule,
    Enquiry,
    Facility,
    GalleryCategory,
    GalleryItem,
    HealthPackage,
    JobVacancy,
    PackageEnquiry,
    Testimonial,
)


DEMO_PASSWORD = "Demo@123456"


class Command(BaseCommand):
    help = "Add clearly labeled demo data for all major modules (idempotent)."

    def handle(self, *args, **options):
        def demo_user(email, mobile, name, role_code):
            user, created = User.objects.update_or_create(
                email=email,
                defaults={
                    "mobile": mobile,
                    "full_name": name,
                    "is_active": True,
                    "is_email_verified": True,
                    "is_mobile_verified": True,
                },
            )
            user.set_password(DEMO_PASSWORD)
            user.save()
            role = Role.objects.filter(code=role_code, is_active=True).first()
            if role:
                UserRole.objects.update_or_create(
                    user=user,
                    role=role,
                    defaults={"is_primary": True},
                )
            return user, created

        from django.core.management import call_command
        call_command("seed_rbac")
        call_command("seed_taxonomy")

        settings = SiteSettings.get_solo()
        settings.hospital_name = "Suyog Hospital"
        settings.tagline = "Demo environment"
        settings.save()

        staff_specs = [
            ("demo.hospital@suyog.test", "+919800001001", "Demo Hospital Administrator", "HOSPITAL_ADMIN"),
            ("demo.hr@suyog.test", "+919800001002", "Demo HR Administrator", "HR_ADMIN"),
            ("demo.reception@suyog.test", "+919800001003", "Demo Receptionist", "RECEPTIONIST"),
            ("demo.content@suyog.test", "+919800001004", "Demo Content Manager", "CONTENT_MANAGER"),
        ]
        staff_users = {}
        for email, mobile, name, role_code in staff_specs:
            staff_users[role_code], _ = demo_user(email, mobile, name, role_code)

        department_specs = [
            ("[DEMO] Cardiology", "Clinical", "Demo Cardiology Department"),
            ("[DEMO] Pediatrics", "Clinical", "Demo Pediatrics Department"),
            ("[DEMO] Orthopedics", "Clinical", "Demo Orthopedics Department"),
        ]
        departments = []
        for index, (name, category, description) in enumerate(department_specs, start=1):
            department, _ = Department.objects.update_or_create(
                name=name,
                defaults={
                    "category": category,
                    "short_description": description,
                    "description": f"{description}. This is demonstration content only.",
                    "head_name": "Demo Department Head",
                    "services_text": "Demo Consultation\nDemo Screening",
                    "equipment_text": "Demo Equipment 1\nDemo Equipment 2",
                    "consultation_info": "For demonstration purposes",
                    "display_order": index,
                    "is_featured": True,
                    "is_active": True,
                    "is_published": True,
                },
            )
            departments.append(department)

        doctor_specs = [
            ("Dr. Demo Cardiology", departments[0], "Demo Cardiologist", "+919800002001", "demo.cardiology@suyog.test"),
            ("Dr. Demo Pediatrics", departments[1], "Demo Pediatrician", "+919800002002", "demo.pediatrics@suyog.test"),
            ("Dr. Demo Orthopedics", departments[2], "Demo Orthopedic Consultant", "+919800002003", "demo.orthopedics@suyog.test"),
        ]
        doctors = []
        for index, (name, department, designation, mobile, email) in enumerate(doctor_specs, start=1):
            user, _ = demo_user(email, mobile, name, "DOCTOR")
            doctor, _ = Doctor.objects.update_or_create(
                full_name=name,
                defaults={
                    "department": department,
                    "user_account": user,
                    "designation": designation,
                    "qualifications": "Demo Qualification",
                    "specialization": designation,
                    "registration_number": f"DEMO-{index:04d}",
                    "experience_years": index + 2,
                    "languages_spoken": "English, Hindi, Marathi",
                    "bio": "This profile is demonstration data and is not a real clinical credential.",
                    "education": "Demo education details",
                    "training_experience": "Demo training and experience",
                    "consultation_days": "Monday to Saturday",
                    "consultation_timings": "10:00 AM to 1:00 PM",
                    "display_order": index,
                    "is_featured": True,
                    "is_active": True,
                    "is_published": True,
                },
            )
            doctors.append(doctor)

            DoctorSchedule.objects.update_or_create(
                doctor=doctor,
                weekday=0,
                start_time=time(10, 0),
                defaults={
                    "end_time": time(13, 0),
                    "slot_duration_minutes": 30,
                    "max_bookings_per_day": 6,
                    "is_active": True,
                },
            )
            DoctorSchedule.objects.update_or_create(
                doctor=doctor,
                weekday=2,
                start_time=time(10, 0),
                defaults={
                    "end_time": time(13, 0),
                    "slot_duration_minutes": 30,
                    "max_bookings_per_day": 6,
                    "is_active": True,
                },
            )

        today = timezone.localdate()
        appointment_specs = [
            ("Demo Patient One", "+919700001001", doctors[0], today + timedelta(days=1), time(10, 0), Appointment.Status.PENDING),
            ("Demo Patient Two", "+919700001002", doctors[1], today + timedelta(days=1), time(10, 30), Appointment.Status.CONFIRMED),
            ("Demo Patient Three", "+919700001003", doctors[2], today + timedelta(days=2), time(11, 0), Appointment.Status.PENDING),
        ]
        for name, mobile, doctor, date, appointment_time, status in appointment_specs:
            Appointment.objects.update_or_create(
                doctor=doctor,
                appointment_date=date,
                appointment_time=appointment_time,
                defaults={
                    "patient_name": name,
                    "mobile": mobile,
                    "gender": "Demo",
                    "email": "demo.patient@suyog.test",
                    "department": doctor.department,
                    "reason": "Demo appointment request",
                    "consent_granted": True,
                    "status": status,
                },
            )

        facility_specs = [
            ("[DEMO] ICU", Facility.FacilityType.ICU, "Demo intensive care facility"),
            ("[DEMO] Diagnostics", Facility.FacilityType.DIAGNOSTICS, "Demo imaging and diagnostics"),
            ("[DEMO] Dialysis", Facility.FacilityType.DIALYSIS, "Demo dialysis facility"),
        ]
        for index, (name, facility_type, description) in enumerate(facility_specs, start=1):
            Facility.objects.update_or_create(
                name=name,
                defaults={
                    "facility_type": facility_type,
                    "short_description": description,
                    "description": f"{description}. Demonstration content only.",
                    "services_text": "Demo Service",
                    "equipment_text": "Demo Equipment",
                    "display_order": index,
                    "is_featured": True,
                    "is_published": True,
                },
            )

        package_specs = [
            ("[DEMO] Basic Health Check", "DEMO-BASIC", "Basic screening"),
            ("[DEMO] Diabetes Screening", "DEMO-DIABETES", "Preventive screening"),
            ("[DEMO] Senior Health Check", "DEMO-SENIOR", "Senior wellness screening"),
        ]
        packages = []
        for index, (name, code, description) in enumerate(package_specs, start=1):
            package, _ = HealthPackage.objects.update_or_create(
                code=code,
                defaults={
                    "name": name,
                    "category": "Demo Preventive Healthcare",
                    "description": f"{description}. Demonstration package only.",
                    "included_tests": ["Demo Test 1", "Demo Test 2"],
                    "consultation_included": True,
                    "fasting_instructions": "Follow clinician instructions.",
                    "price_inr": Decimal("1999.00") + Decimal(index * 100),
                    "validity_text": "Demo validity",
                    "is_verified": False,
                    "is_featured": True,
                    "is_published": True,
                },
            )
            packages.append(package)

        for index, package in enumerate(packages, start=1):
            PackageEnquiry.objects.update_or_create(
                patient_name=f"Demo Package Patient {index}",
                mobile=f"+91970000200{index}",
                defaults={
                    "package": package,
                    "package_name_snapshot": package.name,
                    "email": f"demo.package{index}@suyog.test",
                    "preferred_date": today + timedelta(days=index),
                    "notes": "Demo package enquiry",
                    "consent_granted": True,
                    "status": "NEW" if index == 1 else "CONTACTED",
                },
            )

        testimonial_specs = [
            ("Demo Patient Feedback", "General Patient Feedback", "Demo feedback text for interface testing."),
            ("Demo Family Feedback", "Emergency Care", "Demo family feedback text for interface testing."),
        ]
        for index, (name, category, message) in enumerate(testimonial_specs, start=1):
            Testimonial.objects.update_or_create(
                display_name=name,
                defaults={
                    "contact_info": f"+91970000300{index}",
                    "category": category,
                    "department_name": departments[index - 1].name,
                    "rating": 5,
                    "message": message,
                    "consent_publish": True,
                    "consent_media": False,
                    "status": Testimonial.Status.APPROVED,
                    "is_featured": True,
                },
            )

        general_health = BlogCategory.objects.get_or_create(name="General Health")[0]
        BlogArticle.objects.update_or_create(
            title="[DEMO] Preventive Health Awareness",
            defaults={
                "category": general_health,
                "excerpt": "Demonstration health article for interface testing.",
                "content": "This article contains demo content only and must not be used as medical guidance.",
                "author_name": "Demo Editorial Team",
                "author_qualification": "Demo",
                "medical_reviewer_name": "Demo Reviewer",
                "references_text": "Demonstration references",
                "seo_title": "Demo Preventive Health Article",
                "seo_description": "Demo article description",
                "status": BlogArticle.Status.PUBLISHED,
                "is_featured": True,
            },
        )

        vacancy_specs = [
            ("[DEMO] Staff Nurse", "Nursing Staff", "Demo nursing vacancy"),
            ("[DEMO] Reception Executive", "Administration", "Demo reception vacancy"),
        ]
        for index, (title, category, responsibilities) in enumerate(vacancy_specs, start=1):
            JobVacancy.objects.update_or_create(
                title=title,
                defaults={
                    "department_name": "Demo Operations",
                    "category": category,
                    "vacancies_count": 2,
                    "qualifications": "Demo qualification",
                    "experience_required": "1-3 years",
                    "responsibilities": responsibilities,
                    "employment_type": "Full-time",
                    "work_location": "Panchavati, Nashik",
                    "salary_range": "As per role",
                    "deadline": today + timedelta(days=30),
                    "contact_info": "demo.hr@suyog.test",
                    "status": JobVacancy.Status.OPEN,
                },
            )

        gallery_category, _ = GalleryCategory.objects.update_or_create(
            name="[DEMO] Interface Gallery",
            defaults={"description": "Demonstration gallery items", "display_order": 99},
        )
        for index in range(1, 4):
            GalleryItem.objects.update_or_create(
                title=f"[DEMO] Gallery Item {index}",
                defaults={
                    "category": gallery_category,
                    "media_type": GalleryItem.MediaType.PHOTO,
                    "caption": "Demonstration gallery item.",
                    "media_url": f"/demo/gallery-{index}.svg",
                    "event_date": today,
                    "display_order": index,
                    "is_featured": True,
                    "is_published": True,
                },
            )

        Achievement.objects.update_or_create(
            title="[DEMO] Quality Improvement Milestone",
            defaults={
                "category": Achievement.Category.MILESTONE,
                "recipient_name": "Demo Hospital Team",
                "issuing_organization": "Demo Organization",
                "event_date": today,
                "year": today.year,
                "description": "Demonstration milestone. No real award or accreditation claim.",
                "is_verified": False,
                "is_featured": True,
                "is_published": True,
            },
        )

        for index in range(1, 4):
            Enquiry.objects.update_or_create(
                full_name=f"Demo Enquiry Patient {index}",
                mobile=f"+91970000400{index}",
                defaults={
                    "email": f"demo.enquiry{index}@suyog.test",
                    "category": Enquiry.Category.GENERAL if index == 1 else Enquiry.Category.APPOINTMENT,
                    "subject": "[DEMO] Interface enquiry",
                    "department_name": departments[index - 1].name,
                    "message": "This is a demo enquiry created for testing and demonstration.",
                    "consent_granted": True,
                    "status": Enquiry.Status.NEW if index == 1 else Enquiry.Status.IN_PROGRESS,
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data seeded. Login accounts use Demo@123456. "
                "Demo emails use the @suyog.test domain."
            )
        )
