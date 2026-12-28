from django.core.management.base import BaseCommand

from apps.core.models import SiteSettings
from apps.hospital.models import BlogCategory, GalleryCategory

GALLERY_CATEGORIES = [
    ("Hospital Infrastructure", "Exterior, reception, waiting areas, wards, ICU, NICU, PICU, dialysis, and diagnostics."),
    ("Doctors and Medical Team", "Consultants, nursing staff, critical-care team, and support staff."),
    ("Hospital Events", "Celebrations, meetings, workshops, conferences, and awareness events."),
    ("Medical Camps and Community Activities", "Health checkups, school programmes, and community outreach."),
    ("Awards and Recognitions", "Award ceremonies, certificates, and institutional recognitions."),
]

BLOG_CATEGORIES = [
    "General Health",
    "Heart Health",
    "Respiratory Health",
    "Asthma and COPD",
    "Diabetes",
    "Child Health",
    "Newborn Care",
    "Critical Care Awareness",
    "Kidney Health",
    "Women's Health",
    "Preventive Healthcare",
    "Seasonal Diseases",
    "Vaccination",
    "Nutrition and Lifestyle",
]


class Command(BaseCommand):
    help = "Seed neutral taxonomy categories (no fabricated clinical claims, doctors, awards, or reviews)."

    def handle(self, *args, **options):
        SiteSettings.get_solo()

        for order, (name, desc) in enumerate(GALLERY_CATEGORIES, start=1):
            GalleryCategory.objects.update_or_create(
                name=name,
                defaults={"description": desc, "display_order": order},
            )

        for order, name in enumerate(BLOG_CATEGORIES, start=1):
            BlogCategory.objects.update_or_create(
                name=name,
                defaults={"display_order": order},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(GALLERY_CATEGORIES)} gallery categories, {len(BLOG_CATEGORIES)} blog categories, and default SiteSettings (figures_verified=False)."
            )
        )
