import json
from html import escape
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from rest_framework import generics, serializers

from apps.accounts.permissions import HasRBACPermission
from apps.core.models import SiteSettings

from .models import RedirectRule, SEOMetadata

PUBLIC_STATIC_ROUTES = [
    "/",
    "/about-us",
    "/doctors",
    "/departments",
    "/facilities",
    "/achievements",
    "/patient-corner",
    "/health-packages",
    "/testimonials",
    "/gallery",
    "/health-blog",
    "/careers",
    "/contact-us",
    "/book-appointment",
]


def _build_hospital_jsonld(site: SiteSettings, canonical: str) -> dict:
    data = {
        "@context": "https://schema.org",
        "@type": "Hospital",
        "name": site.hospital_name,
        "url": settings.SITE_BASE_URL,
        "address": {
            "@type": "PostalAddress",
            "streetAddress": site.address_line,
            "addressLocality": site.city,
            "addressRegion": site.state,
            "postalCode": site.postal_code,
            "addressCountry": "IN",
        },
        "openingHours": site.working_hours_text,
    }
    if site.reception_phone:
        data["telephone"] = site.reception_phone
    if site.official_email:
        data["email"] = site.official_email
    if canonical:
        data["mainEntityOfPage"] = canonical
    return data


def robots_txt(request):
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin-app/",
        "Disallow: /django-admin/",
        "Disallow: /patient-portal/",
        "Disallow: /api/",
        f"Sitemap: {settings.SITE_BASE_URL}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    from apps.hospital.models import BlogArticle, Department, Doctor, Facility

    routes = list(PUBLIC_STATIC_ROUTES)
    routes.extend(f"/departments/{s}" for s in Department.objects.filter(is_active=True, is_published=True).values_list("slug", flat=True))
    routes.extend(f"/doctors/{s}" for s in Doctor.objects.filter(is_active=True, is_published=True).values_list("slug", flat=True))
    routes.extend(f"/facilities/{s}" for s in Facility.objects.filter(is_published=True).values_list("slug", flat=True))
    routes.extend(f"/health-blog/{s}" for s in BlogArticle.objects.filter(status=BlogArticle.Status.PUBLISHED).values_list("slug", flat=True))

    urls = [f"  <url><loc>{escape(settings.SITE_BASE_URL + route)}</loc></url>" for route in routes]
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>"
    )
    return HttpResponse(xml, content_type="application/xml; charset=utf-8")


def seo_shell_view(request):
    """SSR-grade shell renderer injecting title, meta, OG, canonical, and JSON-LD into Vite index.html."""
    path = request.path
    site = SiteSettings.get_solo()
    seo = SEOMetadata.objects.filter(path=path, is_active=True).first()

    title = seo.title if seo else f"{site.hospital_name} | Panchavati, Nashik"
    description = (
        seo.description
        if (seo and seo.description)
        else "Official website of Suyog Hospital, Panchavati, Nashik — departments, doctors, facilities, and appointments."
    )
    canonical = seo.canonical_url if (seo and seo.canonical_url) else f"{settings.SITE_BASE_URL}{path}"
    robots = (
        f"{'index' if seo.robots_index else 'noindex'},{'follow' if seo.robots_follow else 'nofollow'}"
        if seo
        else ("noindex,nofollow" if path.startswith(("/admin-app", "/patient-portal")) else "index,follow")
    )
    og_image = seo.og_image_url if seo else ""

    jsonld_obj = seo.json_ld_extra if (seo and seo.json_ld_extra) else _build_hospital_jsonld(site, canonical)
    jsonld_str = json.dumps(jsonld_obj, ensure_ascii=False).replace("</", "<\\/")

    dist_index: Path = settings.PROJECT_ROOT / "frontend" / "dist" / "index.html"
    if dist_index.exists():
        html = dist_index.read_text(encoding="utf-8")
    else:
        html = (
            "<!doctype html><html lang='en-IN'><head><meta charset='UTF-8' />"
            "<meta name='viewport' content='width=device-width, initial-scale=1.0' />"
            "<!--SEO_HEAD--></head><body><div id='root'>"
            f"<noscript><h1>{escape(title)}</h1><p>{escape(description)}</p></noscript>"
            "</div></body></html>"
        )

    head_tags = "\n".join(
        [
            f"<title>{escape(title)}</title>",
            f'<meta name="description" content="{escape(description)}" />',
            f'<meta name="robots" content="{escape(robots)}" />',
            f'<link rel="canonical" href="{escape(canonical)}" />',
            f'<meta property="og:title" content="{escape(title)}" />',
            f'<meta property="og:description" content="{escape(description)}" />',
            f'<meta property="og:type" content="website" />',
            f'<meta property="og:url" content="{escape(canonical)}" />',
            f'<meta property="og:image" content="{escape(og_image)}" />' if og_image else "",
            f'<script type="application/ld+json">{jsonld_str}</script>',
        ]
    )
    html = html.replace("<!--SEO_HEAD-->", head_tags)
    return HttpResponse(html, content_type="text/html; charset=utf-8")


class SEOMetadataSerializer(serializers.ModelSerializer):
    class Meta:
        model = SEOMetadata
        fields = "__all__"


class RedirectRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = RedirectRule
        fields = "__all__"

    def validate_target_path(self, value):
        text = (value or "").strip()
        low = text.lower()
        if low.startswith(("javascript:", "data:", "vbscript:")):
            raise serializers.ValidationError("Unsafe redirect URL scheme is not allowed.")
        if not (text.startswith("/") or low.startswith(("http://", "https://"))):
            raise serializers.ValidationError("Redirect target must start with /, http://, or https://.")
        return text


class SEOMetadataListCreateView(generics.ListCreateAPIView):
    queryset = SEOMetadata.objects.all()
    serializer_class = SEOMetadataSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "seo.manage"
    pagination_class = None


class SEOMetadataDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = SEOMetadata.objects.all()
    serializer_class = SEOMetadataSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "seo.manage"


class RedirectRuleListCreateView(generics.ListCreateAPIView):
    queryset = RedirectRule.objects.all()
    serializer_class = RedirectRuleSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "seo.manage"
    pagination_class = None


class RedirectRuleDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = RedirectRule.objects.all()
    serializer_class = RedirectRuleSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "seo.manage"
