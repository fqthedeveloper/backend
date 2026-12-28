from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.views import health_check
from apps.seo.views import robots_txt, seo_shell_view, sitemap_xml

urlpatterns = [
    # Emergency Super Admin Django fallback
    path("django-admin/", admin.site.urls),
    # Health & OpenAPI Docs
    path("api/health/", health_check, name="api-health"),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    # Domain APIs
    path("api/core/", include("apps.core.urls")),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/audit/", include("apps.audit.urls")),
    path("api/seo/", include("apps.seo.urls")),
    path("api/gbp/", include("apps.gbp.urls")),
    path("api/patient-portal/", include("apps.patient_portal.urls")),
    path("api/hospital/", include("apps.hospital.urls")),
    # Technical SEO endpoints
    path("robots.txt", robots_txt, name="robots-txt"),
    path("sitemap.xml", sitemap_xml, name="sitemap-xml"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Catch-all SSR-grade SEO shell for React Vite routes (must remain last)
urlpatterns += [
    re_path(r"^(?!api/|django-admin/|static/|media/|assets/|private_vault/).*$", seo_shell_view, name="seo-shell"),
]
