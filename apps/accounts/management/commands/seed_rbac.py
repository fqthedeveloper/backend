from django.core.management.base import BaseCommand

from apps.accounts.models import Permission, Role, RolePermission

ROLES = [
    ("SUPER_ADMIN", "Super Administrator", "Full system access & configuration", 100, True),
    ("HOSPITAL_ADMIN", "Hospital Administrator", "Approved website, clinical info & operational control", 80, True),
    ("RECEPTIONIST", "Receptionist", "Appointments, reception slips, health package & contact enquiries", 50, True),
    ("HR_ADMIN", "HR Administrator", "Job vacancies, applications & restricted candidate resumes", 50, True),
    ("CONTENT_MANAGER", "Content Manager", "Website pages, blog drafts, gallery, testimonials & SEO meta", 40, True),
    ("DOCTOR", "Doctor", "Own consultation schedule, own appointments & blog medical review", 30, True),
]

# Complete 19-module English-only permission catalog (PDF Sec 18 + SEO/GBP)
PERMISSIONS = [
    ("dashboard.view", "dashboard", "view"),
    ("settings.manage", "settings", "manage"),
    ("doctors.view", "doctors", "view"),
    ("doctors.manage", "doctors", "manage"),
    ("doctors.schedule_own", "doctors", "schedule_own"),
    ("departments.view", "departments", "view"),
    ("departments.manage", "departments", "manage"),
    ("facilities.manage", "facilities", "manage"),
    ("achievements.draft", "achievements", "draft"),
    ("achievements.approve", "achievements", "approve"),
    ("patient_corner.manage", "patient_corner", "manage"),
    ("packages.manage", "packages", "manage"),
    ("packages.enquiries", "packages", "enquiries"),
    ("testimonials.moderate", "testimonials", "moderate"),
    ("testimonials.approve", "testimonials", "approve"),
    ("gallery.manage", "gallery", "manage"),
    ("blog.draft", "blog", "draft"),
    ("blog.medical_review", "blog", "medical_review"),
    ("blog.publish", "blog", "publish"),
    ("careers.manage", "careers", "manage"),
    ("careers.resume_download", "careers", "resume_download"),
    ("enquiries.manage", "enquiries", "manage"),
    ("enquiries.export", "enquiries", "export"),
    ("appointments.view", "appointments", "view"),
    ("appointments.manage", "appointments", "manage"),
    ("appointments.export", "appointments", "export"),
    ("patient_portal.config", "patient_portal", "config"),
    ("seo.manage", "seo", "manage"),
    ("seo.approve", "seo", "approve"),
    ("gbp.manage", "gbp", "manage"),
    ("gbp.qr_collect", "gbp", "qr_collect"),
    ("users.view", "users", "view"),
    ("users.manage", "users", "manage"),
    ("audit.view", "audit", "view"),
]

ROLE_MATRIX = {
    "SUPER_ADMIN": [(code, "ALL") for code, _, _ in PERMISSIONS],
    "HOSPITAL_ADMIN": [
        (code, "ALL")
        for code, _, _ in PERMISSIONS
        if code != "careers.resume_download"
    ],
    "RECEPTIONIST": [
        ("dashboard.view", "ALL"),
        ("doctors.view", "ALL"),
        ("departments.view", "ALL"),
        ("packages.enquiries", "ALL"),
        ("enquiries.manage", "ALL"),
        ("appointments.view", "ALL"),
        ("appointments.manage", "ALL"),
        ("gbp.qr_collect", "ALL"),
        ("patient_portal.config", "ALL"),
    ],
    "HR_ADMIN": [
        ("dashboard.view", "ALL"),
        ("careers.manage", "ALL"),
        ("careers.resume_download", "ALL"),
        ("audit.view", "OWN_ONLY"),
    ],
    "CONTENT_MANAGER": [
        ("dashboard.view", "ALL"),
        ("doctors.view", "ALL"),
        ("departments.view", "ALL"),
        ("departments.manage", "ALL"),
        ("facilities.manage", "ALL"),
        ("achievements.draft", "ALL"),
        ("patient_corner.manage", "ALL"),
        ("testimonials.moderate", "ALL"),
        ("gallery.manage", "ALL"),
        ("blog.draft", "ALL"),
        ("seo.manage", "ALL"),
        ("gbp.manage", "ALL"),
    ],
    "DOCTOR": [
        ("dashboard.view", "OWN_ONLY"),
        ("doctors.view", "OWN_ONLY"),
        ("doctors.schedule_own", "OWN_ONLY"),
        ("departments.view", "ASSIGNED_DEPT"),
        ("appointments.view", "OWN_ONLY"),
        ("blog.medical_review", "ALL"),
    ],
}


class Command(BaseCommand):
    help = "Seed Suyog Hospital RBAC roles, permissions, and least-privilege mappings."

    def handle(self, *args, **options):
        perm_map = {}
        for code, module, action in PERMISSIONS:
            perm, _ = Permission.objects.update_or_create(
                code=code,
                defaults={"module": module, "action": action, "description": f"{module}: {action}"},
            )
            perm_map[code] = perm

        for code, name, desc, level, is_sys in ROLES:
            role, _ = Role.objects.update_or_create(
                code=code,
                defaults={
                    "name": name,
                    "description": desc,
                    "hierarchy_level": level,
                    "is_system_role": is_sys,
                    "is_active": True,
                },
            )
            for p_code, scope in ROLE_MATRIX[code]:
                RolePermission.objects.update_or_create(
                    role=role,
                    permission=perm_map[p_code],
                    defaults={"scope": scope},
                )

        self.stdout.write(self.style.SUCCESS(f"Seeded {len(ROLES)} roles and {len(PERMISSIONS)} permissions."))
