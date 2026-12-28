from django.urls import path

from .views import (
    RedirectRuleDetailView,
    RedirectRuleListCreateView,
    SEOMetadataDetailView,
    SEOMetadataListCreateView,
)

urlpatterns = [
    path("metadata/", SEOMetadataListCreateView.as_view(), name="seo-metadata"),
    path("metadata/<uuid:pk>/", SEOMetadataDetailView.as_view(), name="seo-metadata-detail"),
    path("redirects/", RedirectRuleListCreateView.as_view(), name="seo-redirects"),
    path("redirects/<uuid:pk>/", RedirectRuleDetailView.as_view(), name="seo-redirects-detail"),
]
